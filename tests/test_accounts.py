"""AccountManager: login verification, credential persistence and course lists."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from gduter.exception import InvalidCredentialsError

from gdutgrabber import eas
from gdutgrabber.accounts import AccountManager
from gdutgrabber.credentials import CredentialStore
from gdutgrabber.errors import AppError
from gdutgrabber.models import Course, Lesson
from gdutgrabber.storage import Storage


class MemoryBackend:
    priority = 1

    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}
        self.set_calls: list[tuple[str, str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []

    def get_keyring(self):
        return self

    def get_password(self, service: str, username: str) -> str | None:
        return self.data.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.set_calls.append((service, username, password))
        self.data[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.delete_calls.append((service, username))
        self.data.pop((service, username), None)


class FakeEasClient:
    """Offline stand-in for eas.EasClient; the factory in the fixture creates it."""

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        self.get_courses_calls: list[tuple[int, int, str]] = []
        self.lessons_calls: list[int] = []
        self.select_calls: list[Course] = []
        self.courses = [Course(id=1, name="课程A", teacher="张老师")]
        self.lessons: list[Lesson] = []
        self.get_courses_error: BaseException | None = None
        self.get_lessons_error: BaseException | None = None
        self.select_error: BaseException | None = None

    async def get_courses(self, count, page, *, keyword=""):
        self.get_courses_calls.append((count, page, keyword))
        if self.get_courses_error is not None:
            raise self.get_courses_error
        return list(self.courses)

    async def get_lessons(self, course_id):
        self.lessons_calls.append(course_id)
        if self.get_lessons_error is not None:
            raise self.get_lessons_error
        return list(self.lessons)

    async def select_course(self, course):
        self.select_calls.append(course)
        if self.select_error is not None:
            raise self.select_error


@pytest.fixture
def env(tmp_path):
    backend = MemoryBackend()
    credentials = CredentialStore(backend=backend)
    created: list[FakeEasClient] = []
    errors: dict[str, BaseException] = {}

    def factory(username: str, password: str) -> FakeEasClient:
        client = FakeEasClient(username, password)
        client.get_courses_error = errors.get("get_courses")
        created.append(client)
        return client

    manager = AccountManager(Storage(tmp_path), credentials, client_factory=factory)
    return SimpleNamespace(
        manager=manager,
        credentials=credentials,
        backend=backend,
        created=created,
        errors=errors,
        tmp_path=tmp_path,
    )


def test_add_account_logs_in_persists_state_and_reuses_session(env):
    async def scenario():
        result = await env.manager.add_account(" 20240001 ", "s3cret", remember=True)

        assert result == {"username": "20240001", "persisted": True}
        assert env.manager.state.accounts == ["20240001"]
        assert env.manager.state.last_username == "20240001"
        assert env.credentials.get_password("20240001") == "s3cret"
        assert env.backend.data == {("GDUTgrabber", "20240001"): "s3cret"}
        assert len(env.created) == 1
        candidate = env.created[0]
        assert candidate.username == "20240001"
        assert candidate.get_courses_calls == [(1, 1, "")]  # real login verification

        # Later calls reuse the verified session instead of creating a new client.
        courses = await env.manager.get_courses("20240001", "", 1, 10)
        assert [course.id for course in courses] == [1]
        assert len(env.created) == 1
        assert candidate.get_courses_calls[-1] == (10, 1, "")

        reloaded = Storage(env.tmp_path)
        assert reloaded.state.accounts == ["20240001"]
        assert reloaded.state.last_username == "20240001"
        assert "s3cret" not in (env.tmp_path / "state.json").read_text(encoding="utf-8")

    asyncio.run(scenario())


def test_add_account_failure_does_not_persist_or_overwrite_old_credentials(env):
    async def scenario():
        await env.manager.add_account("20240001", "old-password", remember=True)
        original_session = env.created[0]
        state_before = (env.tmp_path / "state.json").read_bytes()
        env.errors["get_courses"] = InvalidCredentialsError("bad password")

        with pytest.raises(AppError) as excinfo:
            await env.manager.add_account("20240001", "new-password", remember=True)

        assert excinfo.value.code == "invalid_credentials"
        assert env.credentials.get_password("20240001") == "old-password"
        assert env.backend.data == {("GDUTgrabber", "20240001"): "old-password"}
        assert env.manager.state.accounts == ["20240001"]
        assert env.manager.state.last_username == "20240001"
        assert env.manager._sessions["20240001"] is original_session
        assert (env.tmp_path / "state.json").read_bytes() == state_before

        # A failed brand-new account leaves no trace either.
        with pytest.raises(AppError) as excinfo:
            await env.manager.add_account("20249999", "whatever", remember=False)

        assert excinfo.value.code == "invalid_credentials"
        assert "20249999" not in env.manager.state.accounts
        assert env.credentials.get_password("20249999") is None
        assert env.backend.data == {("GDUTgrabber", "20240001"): "old-password"}
        assert (env.tmp_path / "state.json").read_bytes() == state_before

    asyncio.run(scenario())


def test_add_account_with_remember_false_keeps_password_in_memory_only(env):
    async def scenario():
        result = await env.manager.add_account("20240001", "s3cret", remember=False)

        assert result == {"username": "20240001", "persisted": False}
        assert env.credentials.get_password("20240001") == "s3cret"
        assert env.backend.data == {}
        assert env.backend.set_calls == []
        assert env.manager.accounts_info() == [{"username": "20240001", "has_password": True}]
        assert "s3cret" not in (env.tmp_path / "state.json").read_text(encoding="utf-8")

    asyncio.run(scenario())


@pytest.mark.parametrize(("username", "password"), [("  ", "pw"), ("20240001", "")])
def test_add_account_validates_input_before_contacting_school(env, username, password):
    with pytest.raises(AppError) as excinfo:
        asyncio.run(env.manager.add_account(username, password, remember=True))

    assert excinfo.value.code == "validation_error"
    assert env.created == []
    assert env.manager.state.accounts == []


def test_save_selected_dedupes_by_id_and_persists(env):
    async def scenario():
        await env.manager.add_account("20240001", "s3cret", remember=False)

        saved = await env.manager.save_selected(
            "20240001",
            [
                {"id": 2, "name": "课程B", "teacher": "李老师"},
                {"id": 1, "name": "课程A"},
                {"id": 2, "name": "课程B（重复）", "teacher": "李老师"},
            ],
        )

        assert [course.id for course in saved] == [2, 1]
        assert [course.name for course in saved] == ["课程B", "课程A"]
        assert [course.id for course in env.manager.selected_courses("20240001")] == [2, 1]
        reloaded = Storage(env.tmp_path)
        assert [course.id for course in reloaded.state.selected_courses["20240001"]] == [2, 1]

        # Model instances are accepted too and replace the whole list.
        saved = await env.manager.save_selected("20240001", [Course(id=3, name="课程C")])
        assert [course.id for course in saved] == [3]

        with pytest.raises(AppError) as excinfo:
            await env.manager.save_selected("20240001", [{"name": "缺少 id"}])
        assert excinfo.value.code == "validation_error"
        assert [course.id for course in env.manager.state.selected_courses["20240001"]] == [3]

        with pytest.raises(AppError) as excinfo:
            await env.manager.save_selected("nobody", [])
        assert excinfo.value.code == "account_not_found"

    asyncio.run(scenario())


def test_remove_account_clears_session_credentials_and_selected_courses(env):
    async def scenario():
        await env.manager.add_account("20240001", "pw1", remember=True)
        await env.manager.add_account("20240002", "pw2", remember=True)
        await env.manager.save_selected("20240001", [{"id": 1, "name": "A"}])
        await env.manager.save_selected("20240002", [{"id": 2, "name": "B"}])

        await env.manager.remove_account("20240002")

        assert env.manager.state.accounts == ["20240001"]
        assert env.manager.state.last_username == "20240001"
        assert "20240002" not in env.manager.state.selected_courses
        assert env.credentials.get_password("20240002") is None
        assert env.backend.data == {("GDUTgrabber", "20240001"): "pw1"}
        assert "20240002" not in env.manager._sessions

        await env.manager.remove_account("20240001")

        assert env.manager.state.accounts == []
        assert env.manager.state.last_username is None
        assert env.manager.state.selected_courses == {}
        assert env.credentials.get_password("20240001") is None
        assert env.backend.data == {}
        assert env.manager._sessions == {}
        assert Storage(env.tmp_path).state.accounts == []

        with pytest.raises(AppError) as excinfo:
            await env.manager.remove_account("20240001")
        assert excinfo.value.code == "account_not_found"

    asyncio.run(scenario())


def test_set_last_account_persists_and_validates(env):
    async def scenario():
        await env.manager.add_account("20240001", "pw1", remember=False)
        await env.manager.add_account("20240002", "pw2", remember=False)

        await env.manager.set_last_account("20240001")
        assert env.manager.state.last_username == "20240001"
        assert Storage(env.tmp_path).state.last_username == "20240001"

        await env.manager.set_last_account(None)
        assert env.manager.state.last_username == "20240001"  # first remaining account

        with pytest.raises(AppError) as excinfo:
            await env.manager.set_last_account("nobody")
        assert excinfo.value.code == "account_not_found"

    asyncio.run(scenario())


def test_operations_that_need_a_login_report_password_required(env):
    async def scenario():
        await env.manager.add_account("20240001", "s3cret", remember=False)
        # Simulate a new process: the account is on disk, but there is no
        # saved password and no in-memory session carrying the login.
        credentials = CredentialStore(backend=MemoryBackend())
        accounts = AccountManager(env.manager._storage, credentials)

        calls = [
            lambda: accounts.get_courses("20240001", "", 1, 10),
            lambda: accounts.get_lessons("20240001", 1),
            lambda: accounts.select_course("20240001", Course(id=1, name="A")),
        ]
        for call in calls:
            with pytest.raises(AppError) as excinfo:
                await call()
            assert excinfo.value.code == "password_required"

        assert accounts.accounts_info() == [{"username": "20240001", "has_password": False}]

        # Saving the wish list does not require a login.
        saved = await accounts.save_selected("20240001", [{"id": 1, "name": "A"}])
        assert [course.id for course in saved] == [1]

        with pytest.raises(AppError) as excinfo:
            await accounts.get_courses("ghost", "", 1, 10)
        assert excinfo.value.code == "account_not_found"

    asyncio.run(scenario())


def test_get_courses_and_lessons_clamp_arguments_and_map_errors(env):
    async def scenario():
        await env.manager.add_account("20240001", "s3cret", remember=False)
        client = env.created[0]
        client.courses = [Course(id=7, name="数学"), Course(id=8, name="物理")]

        result = await env.manager.get_courses("20240001", "  数学  ", 0, 500)

        assert [course.id for course in result] == [7, 8]
        assert client.get_courses_calls[-1] == (100, 1, "数学")

        client.get_courses_error = httpx.ConnectError("boom")
        with pytest.raises(AppError) as excinfo:
            await env.manager.get_courses("20240001", "", 1, 10)
        assert excinfo.value.code == "network_error"

        client.lessons = [
            Lesson(name="体育(2)-01", term="2025-2026-1", week=3, day=2, sessions=[3, 4])
        ]
        got = await env.manager.get_lessons("20240001", "9")
        assert [lesson.name for lesson in got] == ["体育(2)-01"]
        assert client.lessons_calls == [9]

        client.get_lessons_error = httpx.TimeoutException("slow")
        with pytest.raises(AppError) as excinfo:
            await env.manager.get_lessons("20240001", 9)
        assert excinfo.value.code == "network_error"

    asyncio.run(scenario())


def test_select_course_lets_business_exceptions_reach_the_scheduler(env):
    async def scenario():
        await env.manager.add_account("20240001", "s3cret", remember=False)
        client = env.created[0]
        client.select_error = eas.CourseIsFull("选课人数超出")

        with pytest.raises(eas.CourseIsFull):
            await env.manager.select_course("20240001", Course(id=5, name="A"))

        assert [course.id for course in client.select_calls] == [5]

    asyncio.run(scenario())
