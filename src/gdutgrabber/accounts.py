"""账号、凭据会话与已选课程清单管理。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from pydantic import TypeAdapter

from gdutgrabber import eas
from gdutgrabber.credentials import CredentialStore
from gdutgrabber.errors import AppError, to_app_error
from gdutgrabber.models import Course
from gdutgrabber.storage import Storage

logger = logging.getLogger(__name__)

_client_adapter = TypeAdapter(list[Course])


class AccountManager:
    def __init__(
        self,
        storage: Storage,
        credentials: CredentialStore,
        client_factory: Callable[[str, str], eas.EasClient] = eas.EasClient,
    ) -> None:
        self._storage = storage
        self._credentials = credentials
        self._client_factory = client_factory
        self._sessions: dict[str, eas.EasClient] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @property
    def state(self):
        return self._storage.state

    def _lock_for(self, username: str) -> asyncio.Lock:
        lock = self._locks.get(username)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[username] = lock
        return lock

    def _ensure_account(self, username: str) -> None:
        if username not in self.state.accounts:
            raise AppError("account_not_found", "找不到这个账号。", "请在上方重新选择或添加账号。")

    def _password_for(self, username: str) -> str:
        password = self._credentials.get_password(username)
        if password is None:
            raise AppError(
                "password_required",
                f"需要输入账号 {username} 的密码。",
                "密码没有保存在本机系统保险箱里（或你选择过不记住），请输入后继续。",
            )
        return password

    def _client_for(self, username: str) -> eas.EasClient:
        self._ensure_account(username)
        client = self._sessions.get(username)
        if client is not None:
            return client
        client = self._client_factory(username, self._password_for(username))
        self._sessions[username] = client
        return client

    def accounts_info(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for username in self.state.accounts:
            result.append(
                {
                    "username": username,
                    "has_password": self._credentials.get_password(username) is not None,
                }
            )
        return result

    def selected_courses(self, username: str) -> list[Course]:
        self._ensure_account(username)
        return list(self.state.selected_courses.get(username, []))

    async def add_account(self, username: str, password: str, remember: bool) -> dict[str, object]:
        username = str(username or "").strip()
        if not username:
            raise AppError("validation_error", "请输入学号。", "")
        if not password:
            raise AppError("validation_error", "请输入统一身份认证密码。", "")

        candidate = self._client_factory(username, password)
        async with self._lock_for(username):
            try:
                # 实际登录并拉一门课作为验证，失败则不修改任何已保存凭据
                await candidate.get_courses(count=1, page=1)
            except Exception as exc:
                raise to_app_error(exc) from exc

            persisted = self._credentials.save_password(username, password, remember)
            if username not in self.state.accounts:
                self.state.accounts.append(username)
            self.state.last_username = username
            self._sessions[username] = candidate
            self._storage.save_state()

        return {"username": username, "persisted": persisted}

    async def remove_account(self, username: str) -> None:
        self._ensure_account(username)
        async with self._lock_for(username):
            self._sessions.pop(username, None)
            self._credentials.delete_password(username)
            self.state.accounts = [item for item in self.state.accounts if item != username]
            self.state.selected_courses.pop(username, None)
            if self.state.last_username == username:
                self.state.last_username = self.state.accounts[0] if self.state.accounts else None
            self._storage.save_state()
        self._locks.pop(username, None)

    async def set_last_account(self, username: str | None) -> None:
        if username is not None:
            self._ensure_account(username)
        else:
            username = self.state.accounts[0] if self.state.accounts else None
        self.state.last_username = username
        self._storage.save_state()

    async def get_courses(
        self, username: str, keyword: str, page: int, size: int
    ) -> list[Course]:
        self._ensure_account(username)
        page = max(1, int(page))
        size = max(1, min(int(size), 100))
        keyword = (keyword or "").strip()
        async with self._lock_for(username):
            client = self._client_for(username)
            try:
                return await client.get_courses(size, page, keyword=keyword)
            except Exception as exc:
                raise to_app_error(exc) from exc

    async def get_lessons(self, username: str, course_id: int) -> list:
        self._ensure_account(username)
        async with self._lock_for(username):
            client = self._client_for(username)
            try:
                return await client.get_lessons(int(course_id))
            except Exception as exc:
                raise to_app_error(exc) from exc

    async def select_course(self, username: str, course: Course) -> None:
        """供任务调度使用：原始业务异常交给任务调度区分处理。"""
        async with self._lock_for(username):
            client = self._client_for(username)
            await client.select_course(course)

    async def save_selected(self, username: str, courses: list[dict] | list[Course]) -> list[Course]:
        self._ensure_account(username)
        try:
            parsed = _client_adapter.validate_python(courses)
        except Exception as exc:
            raise to_app_error(exc) from exc

        deduped: list[Course] = []
        seen: set[int] = set()
        for course in parsed:
            if course.id in seen:
                continue
            seen.add(course.id)
            deduped.append(course)

        self.state.selected_courses[username] = deduped
        self._storage.save_state()
        return deduped
