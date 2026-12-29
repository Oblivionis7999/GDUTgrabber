"""DesktopApi JS-bridge envelope contract, with a fake runtime/keyring/client."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from gduter.exception import InvalidCredentialsError

from gdutgrabber import __version__
from gdutgrabber import api as api_module
from gdutgrabber.accounts import AccountManager
from gdutgrabber.credentials import SERVICE_NAME, CredentialStore
from gdutgrabber.models import Course
from gdutgrabber.storage import Storage


class ApiFakeBackend:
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


class FakeEasClient:
    """Offline EAS client; ``fail`` lets a test make the login check fail."""

    fail: BaseException | None = None

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        self.courses = [Course(id=1, name="课程A", teacher="张老师")]
        self.select_calls: list[Course] = []

    async def get_courses(self, count, page, *, keyword=""):
        if FakeEasClient.fail is not None:
            raise FakeEasClient.fail
        return list(self.courses)

    async def get_lessons(self, course_id):
        return []

    async def select_course(self, course):
        self.select_calls.append(course)
        raise AssertionError("task runners must not reach select_course in these tests")


class FakeRuntime:
    """Runs submitted coroutines on one persistent loop, like AsyncRuntime does."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()

    def submit(self, coroutine, timeout=None):
        return self.loop.run_until_complete(coroutine)

    def close(self) -> None:
        pending = [task for task in asyncio.all_tasks(self.loop) if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self.loop.close()


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    backend = ApiFakeBackend()
    FakeEasClient.fail = None
    # Replace the collaborators created inside DesktopApi.__init__ so that no
    # real system keyring, network or account can ever be reached.
    monkeypatch.setattr(
        api_module,
        "CredentialStore",
        lambda *args, **kwargs: CredentialStore(backend=backend),
    )
    monkeypatch.setattr(
        api_module,
        "AccountManager",
        lambda storage, credentials: AccountManager(
            storage, credentials, client_factory=FakeEasClient
        ),
    )
    runtime = FakeRuntime()
    desktop = api_module.DesktopApi(tmp_path / "data", runtime)
    try:
        yield SimpleNamespace(
            api=desktop, runtime=runtime, backend=backend, data_dir=tmp_path / "data"
        )
    finally:
        runtime.close()
        FakeEasClient.fail = None


def future_iso(hours: int = 1) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def past_iso(hours: int = 1) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def test_bootstrap_returns_the_contract_envelope(api_env):
    result = api_env.api.bootstrap()

    assert result["ok"] is True
    data = result["data"]
    assert set(data) == {
        "version",
        "platform",
        "accounts",
        "last_username",
        "selected_courses",
        "tasks",
        "guide_enabled",
        "keyring",
    }
    assert data["version"] == __version__
    assert data["platform"] in {"win32", "darwin", "linux"}
    assert data["accounts"] == []
    assert data["last_username"] is None
    assert data["selected_courses"] == {}
    assert data["tasks"] == []
    assert data["guide_enabled"] is True
    assert data["keyring"] == {"available": True, "backend": "ApiFakeBackend"}


def test_add_account_success_and_failure_envelopes(api_env):
    api = api_env.api

    success = api.add_account("20240001", "s3cret", True)

    assert success == {"ok": True, "data": {"username": "20240001", "persisted": True}}
    assert api_env.backend.data == {(SERVICE_NAME, "20240001"): "s3cret"}
    state = Storage(api_env.data_dir).state
    assert state.accounts == ["20240001"]
    assert state.last_username == "20240001"
    assert "s3cret" not in (api_env.data_dir / "state.json").read_text(encoding="utf-8")

    found = api.search_courses("20240001", "", 1, 10)
    assert found["ok"] is True
    assert [course["id"] for course in found["data"]] == [1]

    FakeEasClient.fail = InvalidCredentialsError("bad password")
    failure = api.add_account("20240001", "wrong-password", True)

    assert failure["ok"] is False
    assert failure["error"]["code"] == "invalid_credentials"
    assert failure["error"]["message"]
    assert failure["error"]["hint"]
    assert api_env.backend.data == {(SERVICE_NAME, "20240001"): "s3cret"}
    assert Storage(api_env.data_dir).state.accounts == ["20240001"]
    assert (api_env.data_dir / "state.json").exists()


def test_create_task_validation_errors_use_error_envelopes(api_env):
    api = api_env.api
    assert api.add_account("20240001", "s3cret", True)["ok"] is True

    empty = api.create_task("20240001", future_iso(), True, True, 0.5)
    assert empty["ok"] is False
    assert empty["error"]["code"] == "no_courses"

    saved = api.save_selected("20240001", [{"id": 1, "name": "课程A"}])
    assert saved["ok"] is True
    assert [course["id"] for course in saved["data"]] == [1]

    for delay in (0.1, 0.0, -1):
        result = api.create_task("20240001", future_iso(), True, True, delay)
        assert result["ok"] is False
        assert result["error"]["code"] == "validation_error"

    naive = api.create_task("20240001", "2030-01-01T08:00:00", True, True, 0.5)
    assert naive["ok"] is False
    assert naive["error"]["code"] == "validation_error"

    past = api.create_task("20240001", past_iso(), True, True, 0.5)
    assert past["ok"] is False
    assert past["error"]["code"] == "start_time_past"

    # An existing account whose password was not remembered this session.
    assert api.add_account("20240002", "pw2", False)["ok"] is True
    api._credentials.delete_password("20240002")
    assert api.save_selected("20240002", [{"id": 2, "name": "课程B"}])["ok"] is True
    missing = api.create_task("20240002", future_iso(), True, True, 0.5)
    assert missing["ok"] is False
    assert missing["error"]["code"] == "password_required"

    assert api.list_tasks() == {"ok": True, "data": []}
    assert Storage(api_env.data_dir).tasks_file.tasks == []


def test_task_lifecycle_through_api_envelopes(api_env):
    api = api_env.api
    assert api.add_account("20240001", "s3cret", True)["ok"] is True
    assert api.save_selected(
        "20240001", [{"id": 1, "name": "课程A"}, {"id": 2, "name": "课程B"}]
    )["ok"] is True

    created = api.create_task("20240001", future_iso(), False, True, 0.5)

    assert created["ok"] is True
    task = created["data"]
    task_id = task["id"]
    assert len(task_id) == 10
    assert task["status"] == "waiting"
    assert task["armed"] is True
    assert task["pending"] == [1, 2]
    assert task["outcomes"] == []
    assert task["config"]["delay_seconds"] == 0.5
    assert task["config"]["priority_mode"] is False
    assert task["config"]["retry"] is True

    listed = api.list_tasks()
    assert listed["ok"] is True
    assert [item["id"] for item in listed["data"]] == [task_id]

    duplicate = api.start_task(task_id)
    assert duplicate["ok"] is False
    assert duplicate["error"]["code"] == "task_active"

    stopped = api.stop_task(task_id)
    assert stopped["ok"] is True
    assert stopped["data"]["status"] == "idle"
    assert stopped["data"]["armed"] is False
    assert stopped["data"]["pending"] == []
    assert api.list_tasks()["data"][0]["status"] == "idle"

    deleted = api.delete_task(task_id)
    assert deleted == {"ok": True, "data": None}
    assert api.list_tasks()["data"] == []
    assert Storage(api_env.data_dir).tasks_file.tasks == []


def test_set_guide_enabled_persists(api_env):
    api = api_env.api

    assert api.set_guide_enabled(False) == {"ok": True, "data": False}

    assert api.bootstrap()["data"]["guide_enabled"] is False
    assert Storage(api_env.data_dir).state.guide_enabled is False


def test_open_url_only_allows_known_https_hosts(api_env, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(api_module.webbrowser, "open", lambda url: opened.append(url) or True)
    api = api_env.api

    allowed = [
        "https://github.com/Oblivionis7999/GDUTgrabber",
        "https://www.gnu.org/licenses/agpl-3.0.html",
        "https://jxfw.gdut.edu.cn/",
        "https://www.gdut.edu.cn/",
    ]
    for url in allowed:
        assert api.open_url(url) == {"ok": True, "data": None}
    assert opened == allowed

    rejected = [
        "http://github.com/Oblivionis7999/GDUTgrabber",
        "https://github.com.evil.example/x",
        "https://evil.example/?next=https://github.com",
        "https://user@evil.example/",
        "javascript:alert(1)",
        "ftp://github.com/x",
        "//github.com/x",
        "",
        "not-a-url",
    ]
    for url in rejected:
        result = api.open_url(url)
        assert result["ok"] is False, url
        assert result["error"]["code"] == "validation_error", url
        assert result["error"]["message"] == "这个链接不被支持。"
    assert opened == allowed
