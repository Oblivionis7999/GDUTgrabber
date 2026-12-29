"""TaskManager: scheduling rules, persistence, stop/delete and recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from gduter.exception import LoginError

from gdutgrabber import eas
from gdutgrabber.credentials import CredentialStore
from gdutgrabber.errors import AppError
from gdutgrabber.models import Course, TaskConfig, TaskRecord, TaskState
from gdutgrabber.storage import Storage
from gdutgrabber.tasks import TaskManager

NOW = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)
USER = "20240001"
OTHER_USER = "20240002"


class MemoryBackend:
    priority = 1

    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_keyring(self):
        return self

    def get_password(self, service: str, username: str) -> str | None:
        return self.data.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.data[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.data.pop((service, username), None)


class StubAccounts:
    """Fake AccountManager: records attempts and raises queued exceptions."""

    def __init__(self, *known: str) -> None:
        self.known = set(known)
        self.calls: list[int] = []
        self.calls_with_user: list[tuple[str, int]] = []
        self._queues: dict[int, list[BaseException | None]] = {}

    def _ensure_account(self, username: str) -> None:
        if username not in self.known:
            raise AppError("account_not_found", "找不到这个账号。", "")

    def fail_once(self, course_id: int, error: BaseException) -> None:
        self._queues.setdefault(course_id, []).append(error)

    async def select_course(self, username: str, course: Course) -> None:
        self.calls.append(course.id)
        self.calls_with_user.append((username, course.id))
        queue = self._queues.get(course.id)
        if queue:
            item = queue.pop(0)
            if isinstance(item, BaseException):
                raise item


class SleepGate:
    """An awaitable sleep that blocks until the test releases it."""

    def __init__(self) -> None:
        self.calls: list[float] = []
        self._event = asyncio.Event()

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        await self._event.wait()

    def release(self) -> None:
        self._event.set()


def make_course(course_id: int, name: str | None = None, teacher: str = "") -> Course:
    return Course(id=course_id, name=name or f"课程{course_id}", teacher=teacher)


def make_config(
    start_at: datetime = NOW,
    *,
    retry: bool = True,
    priority_mode: bool = True,
    delay: float = 0.5,
) -> TaskConfig:
    return TaskConfig(
        start_at=start_at,
        delay=timedelta(seconds=delay),
        retry=retry,
        priority_mode=priority_mode,
    )


async def yield_sleep(seconds: float) -> None:
    """A sleep that never waits real time but still yields to the event loop."""
    await asyncio.sleep(0)


def make_env(tmp_path, *, known=(USER,), password: str | None = "s3cret", sleep=None, now=NOW):
    credentials = CredentialStore(backend=MemoryBackend())
    if password is not None:
        credentials.save_password(USER, password, remember=True)
    accounts = StubAccounts(*known)
    storage = Storage(tmp_path)
    manager = TaskManager(
        storage,
        accounts,
        credentials,
        now_fn=lambda: now,
        sleep_fn=sleep or yield_sleep,
    )
    return SimpleNamespace(
        manager=manager, storage=storage, accounts=accounts, credentials=credentials
    )


async def finish(manager: TaskManager, task_id: str, timeout: float = 2.0) -> None:
    """Await the background runner, failing loudly if it never finishes."""
    await asyncio.wait_for(manager._running[task_id], timeout=timeout)


async def tick_until(predicate, *, max_ticks: int = 1000) -> None:
    for _ in range(max_ticks):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition was not reached within the tick budget")


async def cleanup(manager: TaskManager) -> None:
    try:
        await manager.shutdown()
    finally:
        pending = [task for task in manager._running.values() if not task.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


def only_task(manager: TaskManager) -> dict:
    tasks = manager.list_tasks()
    assert len(tasks) == 1, tasks
    return tasks[0]


def seed_armed_task(
    tmp_path,
    *,
    task_id: str = "task-1",
    username: str = USER,
    start_at: datetime,
    state: TaskState = TaskState.WAITING,
    armed: bool = True,
) -> None:
    storage = Storage(tmp_path)
    storage.tasks_file.tasks = [
        TaskRecord(
            id=task_id,
            username=username,
            courses=[make_course(1, "体育(2)", "沈苗")],
            config=make_config(start_at),
            armed=armed,
            state=state,
        )
    ]
    storage.save_tasks()


# ---------------------------------------------------------------------------
# Selection rules
# ---------------------------------------------------------------------------


def test_priority_mode_moves_to_next_course_after_full(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        first = make_course(1, "体育(2)", "沈苗")
        second = make_course(2, "音乐鉴赏", "李老师")
        env.accounts.fail_once(first.id, eas.CourseIsFull("选课人数超出"))
        record = env.manager.create_task(USER, [first, second], make_config(NOW))
        try:
            started = await env.manager.start_task(record.id)
            assert started["status"] == "running"
            assert started["armed"] is True

            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert env.accounts.calls == [1, 2]
            assert public["status"] == "done"
            assert public["armed"] is False
            assert public["pending"] == []
            assert public["outcomes"] == [
                {"course_id": 1, "label": "体育(2) · 沈苗", "result": "skipped", "reason": "已满员"},
                {"course_id": 2, "label": "音乐鉴赏 · 李老师", "result": "selected", "reason": ""},
            ]
            assert "成功选上 1 门" in public["message"]
            assert "未成功 1 门" in public["message"]
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.armed is False
            assert stored.state is TaskState.DONE
            assert [outcome.result for outcome in stored.outcomes] == ["skipped", "selected"]
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_priority_mode_only_retries_first_choice_until_resolved(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        first = make_course(1, "第一志愿")
        second = make_course(2, "第二志愿")
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [first, second], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            assert env.accounts.calls == [1, 1, 2]
            public = only_task(env.manager)
            assert [outcome["course_id"] for outcome in public["outcomes"]] == [1, 2]
            assert [outcome["result"] for outcome in public["outcomes"]] == ["selected", "selected"]
            assert public["status"] == "done"
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_non_priority_mode_tries_all_pending_courses_and_skips_conflicts(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        courses = [make_course(1), make_course(2), make_course(3)]
        env.accounts.fail_once(1, eas.CourseIsFull("选课人数超出"))
        env.accounts.fail_once(2, eas.NotSelectionTime("当前不是选课时间"))
        env.accounts.fail_once(3, eas.CourseConflict("上课时间有冲突"))
        record = env.manager.create_task(
            USER, courses, make_config(NOW, priority_mode=False, retry=True)
        )
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            # Round 1: 1 (full, removed), 2 (temporary error, kept), 3 (conflict, removed).
            # Round 2: only course 2 remains and succeeds.
            assert env.accounts.calls == [1, 2, 3, 2]
            public = only_task(env.manager)
            assert public["status"] == "done"
            assert [(o["course_id"], o["result"], o["reason"]) for o in public["outcomes"]] == [
                (1, "skipped", "已满员"),
                (3, "skipped", "上课时间冲突"),
                (2, "selected", ""),
            ]
            assert public["pending"] == []
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_already_selected_counts_as_selected(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        env.accounts.fail_once(1, eas.AlreadySelected("您已经选了该门课程"))
        record = env.manager.create_task(
            USER, [make_course(1, "体育(2)", "沈苗")], make_config(NOW)
        )
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert env.accounts.calls == [1]
            assert public["status"] == "done"
            assert public["outcomes"] == [
                {"course_id": 1, "label": "体育(2) · 沈苗", "result": "selected", "reason": "已选过"}
            ]
            assert "成功选上 1 门" in public["message"]
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_course_conflict_alone_is_skipped_and_recorded(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        env.accounts.fail_once(1, eas.CourseConflict("上课时间有冲突"))
        record = env.manager.create_task(USER, [make_course(1, "冲突课程")], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert public["status"] == "done"
            assert public["outcomes"] == [
                {"course_id": 1, "label": "冲突课程", "result": "skipped", "reason": "上课时间冲突"}
            ]
            assert "没有成功选上的课程" in public["message"]
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "error_factory",
    [
        lambda: eas.NotSelectionTime("当前不是选课时间"),
        lambda: httpx.ConnectError("connection reset"),
    ],
    ids=["not_selection_time", "connect_error"],
)
def test_transient_errors_are_retried_when_enabled(tmp_path, error_factory):
    async def scenario():
        env = make_env(tmp_path)
        env.accounts.fail_once(1, error_factory())
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW, retry=True))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert env.accounts.calls == [1, 1]
            assert public["status"] == "done"
            assert public["outcomes"][0]["result"] == "selected"
            assert public["armed"] is False
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("error_factory", "expected_message"),
    [
        (lambda: eas.NotSelectionTime("当前不是选课时间"), "现在不是选课时间，任务已停止。"),
        (lambda: httpx.ConnectError("connection reset"), "连接学校系统失败。"),
    ],
    ids=["not_selection_time", "connect_error"],
)
def test_transient_errors_fail_task_when_retry_disabled(tmp_path, error_factory, expected_message):
    async def scenario():
        env = make_env(tmp_path)
        env.accounts.fail_once(1, error_factory())
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW, retry=False))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert env.accounts.calls == [1]
            assert public["status"] == "failed"
            assert public["armed"] is False
            assert public["outcomes"] == []
            assert public["pending"] == []
            assert public["message"] == expected_message
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.state is TaskState.FAILED
            assert stored.armed is False
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("error_factory", "expected_message"),
    [
        (lambda: eas.VerifyNeeded(), "学校要求进行额外验证。"),
        (lambda: eas.AuthorizationFailed(), "登录状态失效或未授权。"),
        (lambda: eas.RequirementExceeded("超出选课要求门数"), "超出了选课要求或门数限制。"),
        (lambda: LoginError("bad credentials"), "统一身份认证登录失败。"),
    ],
    ids=["verify_needed", "authorization_failed", "requirement_exceeded", "login_error"],
)
def test_terminal_errors_fail_task_even_when_retry_enabled(tmp_path, error_factory, expected_message):
    async def scenario():
        env = make_env(tmp_path)
        env.accounts.fail_once(1, error_factory())
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW, retry=True))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            public = only_task(env.manager)
            assert env.accounts.calls == [1]
            assert public["status"] == "failed"
            assert public["armed"] is False
            assert public["outcomes"] == []
            assert public["message"] == expected_message
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_attempts_are_spaced_by_the_configured_delay(tmp_path):
    async def scenario():
        sleeps: list[float] = []

        async def recording_sleep(seconds: float) -> None:
            sleeps.append(seconds)
            await asyncio.sleep(0)

        env = make_env(tmp_path, sleep=recording_sleep)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW, delay=0.75))
        try:
            await env.manager.start_task(record.id)
            await finish(env.manager, record.id)

            assert env.accounts.calls == [1, 1]
            assert sleeps == [0.75, 0.75]
            assert only_task(env.manager)["status"] == "done"
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# Create / start / stop / delete
# ---------------------------------------------------------------------------


def test_start_task_requires_a_saved_password(tmp_path):
    async def scenario():
        env = make_env(tmp_path, password=None)
        record = env.manager.create_task(
            USER, [make_course(1)], make_config(NOW + timedelta(minutes=5))
        )
        try:
            with pytest.raises(AppError) as excinfo:
                await env.manager.start_task(record.id)

            assert excinfo.value.code == "password_required"
            public = only_task(env.manager)
            assert public["status"] == "idle"
            assert public["armed"] is False
            assert public["pending"] == []
            assert record.id not in env.manager._running
            assert env.accounts.calls == []
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.armed is False
            assert stored.state is TaskState.IDLE
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_create_task_rejects_empty_course_list_and_unknown_account(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        try:
            with pytest.raises(AppError) as excinfo:
                env.manager.create_task(USER, [], make_config(NOW))
            assert excinfo.value.code == "no_courses"

            with pytest.raises(AppError) as excinfo:
                env.manager.create_task("ghost", [make_course(1)], make_config(NOW))
            assert excinfo.value.code == "account_not_found"

            assert env.manager.list_tasks() == []
            assert Storage(tmp_path).tasks_file.tasks == []
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_create_task_persists_an_idle_task_with_its_config(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        start_at = NOW + timedelta(hours=1)
        record = env.manager.create_task(
            USER,
            [make_course(1, "体育(2)", "沈苗"), make_course(2)],
            make_config(start_at, retry=False, priority_mode=False, delay=0.75),
        )
        try:
            assert len(record.id) == 10
            public = only_task(env.manager)
            assert public["id"] == record.id
            assert public["username"] == USER
            assert [course["id"] for course in public["courses"]] == [1, 2]
            assert public["status"] == "idle"
            assert public["armed"] is False
            assert public["pending"] == []
            assert public["outcomes"] == []
            assert public["config"] == {
                "start_at": start_at.isoformat(),
                "delay_seconds": 0.75,
                "retry": False,
                "priority_mode": False,
            }
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.id == record.id
            assert stored.armed is False
            assert stored.state is TaskState.IDLE
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_stop_task_while_waiting_disarms_and_cancels(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        record = env.manager.create_task(
            USER, [make_course(1)], make_config(NOW + timedelta(hours=1))
        )
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: gate.calls == [3600.0])

            waiting = only_task(env.manager)
            assert waiting["status"] == "waiting"
            assert waiting["armed"] is True
            assert waiting["pending"] == [1]

            with pytest.raises(AppError) as excinfo:
                await env.manager.start_task(record.id)
            assert excinfo.value.code == "task_active"

            stopped = await env.manager.stop_task(record.id)
            assert stopped["status"] == "idle"
            assert stopped["armed"] is False
            assert stopped["pending"] == []
            assert stopped["message"] == "已停止抢课。"
            assert env.manager._active_task(record.id) is None

            gate.release()
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == []
            assert only_task(env.manager)["status"] == "idle"
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_stop_task_while_running_retry_loop_cancels_further_attempts(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)

            running = only_task(env.manager)
            assert running["status"] == "running"
            assert running["armed"] is True
            assert "现在还不是选课时间" in running["message"]

            stopped = await env.manager.stop_task(record.id)
            assert stopped["status"] == "idle"
            assert stopped["armed"] is False

            gate.release()
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == [1]
            assert env.manager._active_task(record.id) is None
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_task_can_be_restarted_after_stop_and_after_completion(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)
            assert (await env.manager.stop_task(record.id))["status"] == "idle"
            gate.release()  # later sleeps return immediately

            restarted = await env.manager.start_task(record.id)
            assert restarted["armed"] is True
            await finish(env.manager, record.id)
            done = only_task(env.manager)
            assert done["status"] == "done"
            assert done["armed"] is False
            assert env.accounts.calls == [1, 1]
            assert done["outcomes"][0]["result"] == "selected"

            again = await env.manager.start_task(record.id)
            assert again["status"] == "running"
            assert again["armed"] is True
            assert again["outcomes"] == []
            await finish(env.manager, record.id)
            final = only_task(env.manager)
            assert final["status"] == "done"
            assert env.accounts.calls == [1, 1, 1]
            assert [outcome["result"] for outcome in final["outcomes"]] == ["selected"]
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_delete_task_stops_active_task_and_removes_the_persisted_record(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)

            await env.manager.delete_task(record.id)

            assert env.manager.list_tasks() == []
            assert env.manager._active_task(record.id) is None
            assert env.manager._running == {}
            assert Storage(tmp_path).tasks_file.tasks == []

            gate.release()
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == [1]
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_remove_tasks_for_only_removes_the_target_accounts_tasks(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, known=(USER, OTHER_USER), sleep=gate)
        env.credentials.save_password(OTHER_USER, "pw2", remember=True)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        active = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        idle = env.manager.create_task(
            USER, [make_course(2)], make_config(NOW + timedelta(hours=1))
        )
        other = env.manager.create_task(
            OTHER_USER, [make_course(3)], make_config(NOW + timedelta(hours=1))
        )
        try:
            await env.manager.start_task(active.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)

            removed = await env.manager.remove_tasks_for(USER)

            assert removed == 2
            assert [task["id"] for task in env.manager.list_tasks()] == [other.id]
            assert active.id not in env.manager._running
            assert idle.id not in env.manager._runtime
            assert [task.id for task in Storage(tmp_path).tasks_file.tasks] == [other.id]
            assert await env.manager.remove_tasks_for("nobody") == 0

            gate.release()
            for _ in range(10):
                await asyncio.sleep(0)
            # The removed account's runner was cancelled and never attempted again.
            assert env.accounts.calls == [1]
            assert env.accounts.calls_with_user == [(USER, 1)]
            assert env.manager.list_tasks()[0]["status"] == "idle"
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# Startup / shutdown recovery
# ---------------------------------------------------------------------------


def test_startup_restores_future_armed_task_with_password(tmp_path):
    async def scenario():
        seed_armed_task(tmp_path, start_at=NOW + timedelta(hours=1))
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        try:
            await env.manager.startup()

            public = only_task(env.manager)
            assert public["status"] == "waiting"
            assert public["armed"] is True
            assert public["pending"] == [1]
            assert public["outcomes"] == []
            assert env.accounts.calls == []
            assert not env.manager._running["task-1"].done()
            await tick_until(lambda: gate.calls == [3600.0])
            assert env.accounts.calls == []

            # shutdown cancels the runner but keeps the task armed
            await env.manager.shutdown()
            assert env.manager._running["task-1"].cancelled()
            public = only_task(env.manager)
            assert public["status"] == "waiting"
            assert public["armed"] is True

            # startup again re-arms the still-future task
            await env.manager.startup()
            assert not env.manager._running["task-1"].done()
            public = only_task(env.manager)
            assert public["status"] == "waiting"
            assert public["armed"] is True
            await tick_until(lambda: len(gate.calls) == 2)
            assert env.accounts.calls == []
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_startup_marks_past_armed_task_expired_without_selecting(tmp_path):
    async def scenario():
        seed_armed_task(tmp_path, start_at=NOW - timedelta(hours=1))
        env = make_env(tmp_path)
        try:
            await env.manager.startup()

            public = only_task(env.manager)
            assert public["status"] == "expired"
            assert public["armed"] is False
            assert "已经超过设定的开始时间" in public["message"]
            assert env.accounts.calls == []
            assert "task-1" not in env.manager._running
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == []
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.state is TaskState.EXPIRED
            assert stored.armed is False

            # The user can still explicitly choose to start it now.
            started = await env.manager.start_task("task-1")
            assert started["status"] == "running"
            assert started["armed"] is True
            await finish(env.manager, "task-1")
            done = only_task(env.manager)
            assert done["status"] == "done"
            assert done["outcomes"][0]["result"] == "selected"
            assert env.accounts.calls == [1]
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_startup_does_not_start_armed_task_without_password(tmp_path):
    async def scenario():
        seed_armed_task(tmp_path, start_at=NOW + timedelta(hours=1))
        env = make_env(tmp_path, password=None)
        try:
            await env.manager.startup()

            public = only_task(env.manager)
            assert public["status"] == "idle"
            assert public["armed"] is False
            assert public["message"] == "需要重新输入密码后才能启动任务。"
            assert "task-1" not in env.manager._running
            assert env.manager._active_task("task-1") is None
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == []
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.state is TaskState.IDLE
            assert stored.armed is False

            # Once the user supplies the password the task can be started.
            env.credentials.save_password(USER, "s3cret", remember=True)
            await env.manager.start_task("task-1")
            await finish(env.manager, "task-1")
            done = only_task(env.manager)
            assert done["status"] == "done"
            assert env.accounts.calls == [1]
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_startup_leaves_unarmed_tasks_untouched(tmp_path):
    async def scenario():
        storage = Storage(tmp_path)
        storage.tasks_file.tasks = [
            TaskRecord(
                id="idle-1",
                username=USER,
                courses=[make_course(1)],
                config=make_config(NOW + timedelta(hours=1)),
                armed=False,
                state=TaskState.IDLE,
            ),
            TaskRecord(
                id="done-1",
                username=USER,
                courses=[make_course(2)],
                config=make_config(NOW - timedelta(hours=1)),
                armed=False,
                state=TaskState.DONE,
            ),
        ]
        storage.save_tasks()
        before = (tmp_path / "tasks.json").read_bytes()
        env = make_env(tmp_path)
        try:
            await env.manager.startup()

            by_id = {task["id"]: task for task in env.manager.list_tasks()}
            assert by_id["idle-1"]["status"] == "idle"
            assert by_id["idle-1"]["armed"] is False
            assert by_id["done-1"]["status"] == "done"
            assert by_id["done-1"]["armed"] is False
            assert env.manager._running == {}
            assert env.accounts.calls == []
            assert (tmp_path / "tasks.json").read_bytes() == before
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_shutdown_keeps_armed_and_a_later_process_marks_the_task_expired(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)
            assert only_task(env.manager)["status"] == "running"

            await env.manager.shutdown()

            public = only_task(env.manager)
            assert public["armed"] is True  # intentionally not disarmed
            assert public["status"] == "running"  # not marked stopped
            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.armed is True
            assert stored.state is TaskState.RUNNING
            gate.release()
            for _ in range(10):
                await asyncio.sleep(0)
            assert env.accounts.calls == [1]
        finally:
            gate.release()
            await cleanup(env.manager)

        # "Reopen the app later": a brand new manager sees the start time has passed.
        later = make_env(tmp_path, sleep=yield_sleep, now=NOW + timedelta(hours=2))
        try:
            await later.manager.startup()
            public = only_task(later.manager)
            assert public["status"] == "expired"
            assert public["armed"] is False
            assert later.accounts.calls == []
        finally:
            await cleanup(later.manager)

    asyncio.run(scenario())


def test_lookup_errors_for_unknown_task_ids(tmp_path):
    async def scenario():
        env = make_env(tmp_path)
        try:
            for method in (env.manager.start_task, env.manager.stop_task, env.manager.delete_task):
                with pytest.raises(AppError) as excinfo:
                    await method("no-such-task")
                assert excinfo.value.code == "task_not_found"
            assert await env.manager.remove_tasks_for("nobody") == 0
        finally:
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_list_tasks_puts_active_tasks_first_and_filters_by_username(tmp_path):
    async def scenario():
        gate = SleepGate()
        storage = Storage(tmp_path)
        storage.tasks_file.tasks = [
            TaskRecord(
                id="idle-user",
                username=USER,
                courses=[make_course(1)],
                config=make_config(NOW - timedelta(minutes=5)),
                created_at=NOW - timedelta(minutes=5),
                armed=False,
                state=TaskState.IDLE,
            ),
            TaskRecord(
                id="active-user",
                username=USER,
                courses=[make_course(2)],
                config=make_config(NOW + timedelta(hours=1)),
                created_at=NOW - timedelta(minutes=10),
                armed=False,
                state=TaskState.IDLE,
            ),
            TaskRecord(
                id="idle-other",
                username=OTHER_USER,
                courses=[make_course(3)],
                config=make_config(NOW - timedelta(minutes=1)),
                created_at=NOW,
                armed=False,
                state=TaskState.IDLE,
            ),
        ]
        storage.save_tasks()
        env = make_env(tmp_path, known=(USER, OTHER_USER), sleep=gate)
        try:
            await env.manager.start_task("active-user")
            await tick_until(lambda: gate.calls == [3600.0])

            # Active tasks first; inactive tasks newest first.
            assert [task["id"] for task in env.manager.list_tasks()] == [
                "active-user",
                "idle-other",
                "idle-user",
            ]
            assert [task["id"] for task in env.manager.list_tasks(USER)] == [
                "active-user",
                "idle-user",
            ]
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# Regressions for previously fixed bugs
# ---------------------------------------------------------------------------


def test_stop_task_persists_disarmed_state_for_an_active_task(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        record = env.manager.create_task(
            USER, [make_course(1)], make_config(NOW + timedelta(hours=1))
        )
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: gate.calls == [3600.0])

            stopped = await env.manager.stop_task(record.id)
            assert stopped["status"] == "idle"
            assert stopped["armed"] is False

            stored = Storage(tmp_path).tasks_file.tasks[0]
            assert stored.armed is False, "a stopped task is still armed on disk"
            assert stored.state is TaskState.IDLE
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())


def test_startup_after_shutdown_does_not_report_stale_runtime_for_expired_task(tmp_path):
    async def scenario():
        gate = SleepGate()
        env = make_env(tmp_path, sleep=gate)
        env.accounts.fail_once(1, eas.NotSelectionTime("当前不是选课时间"))
        record = env.manager.create_task(USER, [make_course(1)], make_config(NOW))
        try:
            await env.manager.start_task(record.id)
            await tick_until(lambda: env.accounts.calls == [1] and len(gate.calls) >= 1)
            await env.manager.shutdown()
            assert only_task(env.manager)["armed"] is True

            # Time passes while the app is closed; the same manager is started again.
            env.manager._now = lambda: NOW + timedelta(hours=2)
            await env.manager.startup()

            stored = env.manager._records[0]
            assert stored.armed is False
            assert stored.state is TaskState.EXPIRED
            public = only_task(env.manager)
            assert public["status"] == "expired"
            assert public["armed"] is False
            assert env.accounts.calls == [1]
        finally:
            gate.release()
            await cleanup(env.manager)

    asyncio.run(scenario())
