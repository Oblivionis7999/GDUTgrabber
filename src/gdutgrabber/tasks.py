"""任务持久化、等待/抢课调度与状态输出。"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from gduter.exception import (
    AcademicLoginError,
    AccountNotActivatedError,
    GetUserConfigError,
    HTMLExtractionError,
    LoginError,
)

from gdutgrabber import eas
from gdutgrabber.accounts import AccountManager
from gdutgrabber.credentials import CredentialStore
from gdutgrabber.errors import AppError, to_app_error
from gdutgrabber.models import (
    Course,
    TaskConfig,
    TaskOutcome,
    TaskRecord,
    TaskState,
    course_label,
    utc_now,
)
from gdutgrabber.storage import Storage

logger = logging.getLogger(__name__)


@dataclass
class RuntimeInfo:
    status: TaskState
    message: str = ""
    pending: list[Course] = field(default_factory=list)
    outcomes: list[TaskOutcome] = field(default_factory=list)


class TaskManager:
    def __init__(
        self,
        storage: Storage,
        accounts: AccountManager,
        credentials: CredentialStore,
        *,
        now_fn: Callable[[], datetime] = utc_now,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._storage = storage
        self._accounts = accounts
        self._credentials = credentials
        self._now = now_fn
        self._sleep = sleep_fn
        self._records: list[TaskRecord] = storage.tasks_file.tasks
        self._runtime: dict[str, RuntimeInfo] = {}
        self._running: dict[str, asyncio.Task[None]] = {}

    # ---------- 查询 ----------

    def _find(self, task_id: str) -> TaskRecord:
        for record in self._records:
            if record.id == task_id:
                return record
        raise AppError("task_not_found", "找不到这个任务，它可能已经被删除。", "刷新任务列表后再试。")

    def _active_task(self, task_id: str) -> asyncio.Task[None] | None:
        task = self._running.get(task_id)
        if task is not None and not task.done():
            return task
        return None

    def _public(self, record: TaskRecord) -> dict[str, object]:
        runtime = self._runtime.get(record.id)
        status = runtime.status if runtime is not None else record.state
        message = runtime.message if runtime is not None else record.message
        pending = [course.id for course in runtime.pending] if runtime is not None else []
        outcomes = runtime.outcomes if runtime is not None else record.outcomes
        return {
            "id": record.id,
            "username": record.username,
            "courses": [course.model_dump(mode="json") for course in record.courses],
            "config": {
                "start_at": record.config.start_at.isoformat(),
                "delay_seconds": record.config.delay.total_seconds(),
                "retry": record.config.retry,
                "priority_mode": record.config.priority_mode,
            },
            "created_at": record.created_at.isoformat(),
            "armed": record.armed,
            "status": status.value,
            "message": message,
            "outcomes": [outcome.model_dump(mode="json") for outcome in outcomes],
            "pending": pending,
        }

    def list_tasks(self, username: str | None = None) -> list[dict[str, object]]:
        records = [record for record in self._records if username is None or record.username == username]

        def sort_key(record: TaskRecord) -> tuple[int, float]:
            status = self._runtime[record.id].status if record.id in self._runtime else record.state
            active = status in (TaskState.WAITING, TaskState.RUNNING)
            return (0 if active else 1, -record.created_at.timestamp())

        return [self._public(record) for record in sorted(records, key=sort_key)]

    # ---------- 生命周期 ----------

    async def startup(self) -> None:
        """应用启动时调用：只自动恢复“未来开始且已保存密码”的已启动任务。"""
        changed = False
        now = self._now()
        for record in self._records:
            if not record.armed:
                continue
            if record.config.start_at > now and self._credentials.get_password(record.username) is not None:
                self._arm(record)
                continue

            record.armed = False
            # 同一个 manager 上 shutdown() 后再次 startup() 时，清掉上次的运行时快照
            self._runtime.pop(record.id, None)
            self._running.pop(record.id, None)
            if record.config.start_at > now:
                record.state = TaskState.IDLE
                record.message = "需要重新输入密码后才能启动任务。"
            else:
                record.state = TaskState.EXPIRED
                record.message = (
                    "应用重新打开时已经超过设定的开始时间，任务没有自动开始。"
                    "如果仍要尝试，请点击“立即开始”。"
                )
            changed = True
        if changed:
            self._save()

    async def shutdown(self) -> None:
        """退出应用：取消后台任务但保留 armed，等下次启动按开始时间恢复或标记过期。"""
        tasks = [task for task in self._running.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ---------- 创建 / 启动 / 停止 / 删除 ----------

    def create_task(self, username: str, courses: list[Course], config: TaskConfig) -> TaskRecord:
        if not courses:
            raise AppError("no_courses", "抢课清单是空的。", "请先在第 2 步把想抢的课程加入清单。")
        self._accounts._ensure_account(username)
        record = TaskRecord(
            id=uuid.uuid4().hex[:10],
            username=username,
            courses=list(courses),
            config=config,
        )
        self._records.append(record)
        self._save()
        return record

    def _arm(self, record: TaskRecord) -> None:
        if self._active_task(record.id) is not None:
            raise AppError("task_active", "这个任务已经在等待或进行中。", "如果要重新开始，请先停止它。")

        future = record.config.start_at > self._now()
        record.armed = True
        record.outcomes = []
        record.state = TaskState.WAITING if future else TaskState.RUNNING
        record.message = "等待开始…" if future else "正在准备抢课…"
        runtime = RuntimeInfo(
            status=record.state,
            message=record.message,
            pending=list(record.courses),
            outcomes=[],
        )
        self._runtime[record.id] = runtime
        self._running[record.id] = asyncio.create_task(
            self._runner(record.id), name=f"gdutgrabber-task-{record.id}"
        )
        self._save()

    async def start_task(self, task_id: str) -> dict[str, object]:
        record = self._find(task_id)
        if self._active_task(task_id) is not None:
            raise AppError("task_active", "这个任务已经在等待或进行中。", "如果要重新开始，请先停止它。")
        if self._credentials.get_password(record.username) is None:
            raise AppError(
                "password_required",
                f"需要输入账号 {record.username} 的密码后才能启动任务。",
                "密码没有保存在本机系统保险箱里（或你选择过不记住），请输入后继续。",
            )
        self._arm(record)
        return self._public(record)

    async def stop_task(self, task_id: str) -> dict[str, object]:
        record = self._find(task_id)
        task = self._active_task(task_id)
        runtime = self._runtime.get(task_id)
        if task is None:
            self._running.pop(task_id, None)
            self._runtime.pop(task_id, None)
            if record.armed:
                record.armed = False
                record.state = TaskState.IDLE
                record.message = "已停止抢课。"
                self._save()
            return self._public(record)

        record.armed = False
        record.state = TaskState.IDLE
        record.message = "已停止抢课。"
        if runtime is not None:
            runtime.status = TaskState.IDLE
            runtime.message = record.message
            runtime.pending = []
        # 先落盘再取消，避免已经保存成等待/运行中的任务被重启后“复活”
        self._save()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return self._public(record)

    async def delete_task(self, task_id: str) -> None:
        record = self._find(task_id)
        if self._active_task(task_id) is not None:
            await self.stop_task(task_id)
        self._running.pop(task_id, None)
        self._runtime.pop(task_id, None)
        self._records.remove(record)
        self._save()

    async def remove_tasks_for(self, username: str) -> int:
        targets = [record for record in self._records if record.username == username]
        for record in targets:
            if self._active_task(record.id) is not None:
                await self.stop_task(record.id)
            self._running.pop(record.id, None)
            self._runtime.pop(record.id, None)
            self._records.remove(record)
        if targets:
            self._save()
        return len(targets)

    # ---------- 后台执行 ----------

    async def _runner(self, task_id: str) -> None:
        try:
            record = self._find(task_id)
        except AppError:
            return
        runtime = self._runtime[task_id]

        try:
            delay = (record.config.start_at - self._now()).total_seconds()
            if delay > 0:
                await self._sleep(delay)
            runtime.status = TaskState.RUNNING
            runtime.message = "正在抢课…"
            record.state = TaskState.RUNNING
            record.message = runtime.message
            self._save()

            await self._select_loop(record, runtime)

            record.armed = False
            record.state = TaskState.DONE
            record.outcomes = list(runtime.outcomes)
            summary = self._summary(runtime.outcomes)
            record.message = summary
            runtime.status = TaskState.DONE
            runtime.message = summary
            self._save()
            logger.info("任务 %s 完成：%s", task_id, summary)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 统一转成任务失败信息
            error = exc if isinstance(exc, AppError) else to_app_error(exc)
            record.armed = False
            record.state = TaskState.FAILED
            record.outcomes = list(runtime.outcomes)
            record.message = error.message
            runtime.status = TaskState.FAILED
            runtime.message = error.message
            runtime.pending = []
            self._save()
            logger.warning("任务 %s 失败：%s", task_id, error.message)

    async def _select_loop(self, record: TaskRecord, runtime: RuntimeInfo) -> None:
        pending = runtime.pending
        delay_seconds = record.config.delay.total_seconds()
        retry = record.config.retry
        priority_mode = record.config.priority_mode

        while pending:
            targets = pending[:1] if priority_mode else list(pending)
            for course in targets:
                if course not in pending:
                    continue
                label = course_label(course)
                try:
                    try:
                        await self._accounts.select_course(record.username, course)
                    except eas.AlreadySelected:
                        pending.remove(course)
                        runtime.outcomes.append(
                            TaskOutcome(course_id=course.id, label=label, result="selected", reason="已选过")
                        )
                        runtime.message = f"你已经选过：{label}"
                    except eas.CourseIsFull:
                        pending.remove(course)
                        runtime.outcomes.append(
                            TaskOutcome(course_id=course.id, label=label, result="skipped", reason="已满员")
                        )
                        runtime.message = f"{label} 已满员，继续尝试下一门…"
                    except eas.CourseConflict:
                        pending.remove(course)
                        runtime.outcomes.append(
                            TaskOutcome(course_id=course.id, label=label, result="skipped", reason="上课时间冲突")
                        )
                        runtime.message = f"{label} 与已有课程冲突，继续尝试下一门…"
                    except eas.NotSelectionTime as exc:
                        if not retry:
                            raise AppError(
                                "not_selection_time",
                                "现在不是选课时间，任务已停止。",
                                "请确认开始时间是否填对，或稍后在任务列表里点“立即开始”。",
                            ) from exc
                        runtime.message = "现在还不是选课时间，继续等待并重试…"
                    except (
                        eas.RequirementExceeded,
                        eas.VerifyNeeded,
                        eas.AuthorizationFailed,
                    ) as exc:
                        raise to_app_error(exc) from exc
                    except (
                        LoginError,
                        AcademicLoginError,
                        HTMLExtractionError,
                        AccountNotActivatedError,
                        GetUserConfigError,
                    ) as exc:
                        raise to_app_error(exc) from exc
                    except eas.CourseSelectionFailed as exc:
                        if not retry:
                            raise to_app_error(exc) from exc
                        runtime.message = f"这次没有选上（{exc.reason or '未知原因'}），稍后继续重试…"
                    except AppError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - 网络等临时错误按重试设置处理
                        if not retry:
                            raise to_app_error(exc) from exc
                        runtime.message = "网络或系统暂时不稳定，稍后继续重试…"
                    else:
                        pending.remove(course)
                        runtime.outcomes.append(
                            TaskOutcome(course_id=course.id, label=label, result="selected")
                        )
                        runtime.message = f"成功选上：{label}"
                        logger.info("任务 %s 选上课程 %s（%s）", record.id, course.id, course.name)
                finally:
                    await self._sleep(delay_seconds)
                if priority_mode:
                    break

    @staticmethod
    def _summary(outcomes: list[TaskOutcome]) -> str:
        selected = [item.label for item in outcomes if item.result == "selected"]
        skipped = [f"{item.label}（{item.reason}）" for item in outcomes if item.result == "skipped"]
        parts: list[str] = []
        if selected:
            parts.append(f"成功选上 {len(selected)} 门：{'、'.join(selected)}")
        else:
            parts.append("没有成功选上的课程")
        if skipped:
            parts.append(f"未成功 {len(skipped)} 门：{'、'.join(skipped)}")
        return "任务完成：" + "；".join(parts) + "。"

    def _save(self) -> None:
        self._storage.save_tasks()
