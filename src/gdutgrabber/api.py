"""暴露给 pywebview 的 JS 桥接口。

注意：pywebview 会递归暴露 ``js_api`` 对象的所有公开属性。因此这里的内部
对象一律使用下划线前缀，避免把凭据库、存储等内部对象暴露给页面。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from pydantic import ValidationError

from gdutgrabber import __version__
from gdutgrabber.accounts import AccountManager
from gdutgrabber.credentials import CredentialStore
from gdutgrabber.errors import AppError, to_app_error
from gdutgrabber.models import TaskConfig
from gdutgrabber.paths import log_dir
from gdutgrabber.runtime import AsyncRuntime
from gdutgrabber.storage import Storage
from gdutgrabber.tasks import TaskManager

logger = logging.getLogger(__name__)


class DesktopApi:
    """所有公开方法都返回 ``{ok, data}`` 或 ``{ok: false, error}``。"""

    def __init__(self, data_path: Path, runtime: AsyncRuntime) -> None:
        self._runtime = runtime
        self._storage = Storage(data_path)
        self._credentials = CredentialStore()
        self._accounts = AccountManager(self._storage, self._credentials)
        self._tasks = TaskManager(self._storage, self._accounts, self._credentials)

    # ---------- 生命周期（给 Python 主进程调用，不暴露给 JS） ----------

    def _startup(self) -> None:
        self._runtime.submit(self._tasks.startup(), timeout=30)

    def _shutdown(self) -> None:
        try:
            self._runtime.submit(self._tasks.shutdown(), timeout=10)
        except Exception:
            logger.debug("关闭后台任务时出错", exc_info=True)

    # ---------- 返回信封 ----------

    def _submit(self, coroutine, method: str = "") -> dict[str, object]:
        try:
            data = self._runtime.submit(coroutine, timeout=120)
            return {"ok": True, "data": data}
        except Exception as exc:
            error = to_app_error(exc)
            if error.code == "unexpected":
                logger.error("接口 %s 出现未预期错误：%s: %s", method, type(exc).__name__, exc, exc_info=True)
            return {"ok": False, "error": error.to_dict()}

    @staticmethod
    def _sync_envelope(fn) -> dict[str, object]:
        try:
            return {"ok": True, "data": fn()}
        except Exception as exc:
            error = to_app_error(exc)
            if error.code == "unexpected":
                logger.error("同步操作出现未预期错误：%s", type(exc).__name__, exc_info=True)
            return {"ok": False, "error": error.to_dict()}

    # ---------- 引导/状态 ----------

    def bootstrap(self) -> dict[str, object]:
        return self._submit(self._bootstrap_async(), "bootstrap")

    async def _bootstrap_async(self) -> dict[str, object]:
        state = self._storage.state
        selected: dict[str, list[dict]] = {}
        for username in state.accounts:
            selected[username] = [
                course.model_dump(mode="json") for course in state.selected_courses.get(username, [])
            ]
        if sys.platform == "darwin":
            platform = "darwin"
        elif sys.platform.startswith("win"):
            platform = "win32"
        else:
            platform = "linux"
        return {
            "version": __version__,
            "platform": platform,
            "accounts": self._accounts.accounts_info(),
            "last_username": state.last_username,
            "selected_courses": selected,
            "tasks": self._tasks.list_tasks(),
            "guide_enabled": state.guide_enabled,
            "keyring": self._credentials.describe(),
        }

    def set_guide_enabled(self, enabled: bool) -> dict[str, object]:
        return self._submit(self._set_guide_enabled(bool(enabled)), "set_guide_enabled")

    async def _set_guide_enabled(self, enabled: bool) -> bool:
        self._storage.state.guide_enabled = enabled
        self._storage.save_state()
        return enabled

    # ---------- 账号 ----------

    def add_account(self, username: str, password: str, remember: bool) -> dict[str, object]:
        return self._submit(
            self._accounts.add_account(str(username), str(password), bool(remember)),
            "add_account",
        )

    def remove_account(self, username: str) -> dict[str, object]:
        return self._submit(self._remove_account(str(username)), "remove_account")

    async def _remove_account(self, username: str) -> None:
        self._accounts._ensure_account(username)
        await self._tasks.remove_tasks_for(username)
        await self._accounts.remove_account(username)

    def set_last_account(self, username: str | None) -> dict[str, object]:
        return self._submit(self._accounts.set_last_account(username), "set_last_account")

    # ---------- 课程 ----------

    def search_courses(self, username: str, keyword: str, page: int, size: int) -> dict[str, object]:
        return self._submit(
            self._search_courses(str(username), str(keyword or ""), int(page), int(size)),
            "search_courses",
        )

    async def _search_courses(self, username: str, keyword: str, page: int, size: int) -> list[dict]:
        courses = await self._accounts.get_courses(username, keyword, page, size)
        return [course.model_dump(mode="json") for course in courses]

    def get_lessons(self, username: str, course_id: int) -> dict[str, object]:
        return self._submit(self._get_lessons(str(username), int(course_id)), "get_lessons")

    async def _get_lessons(self, username: str, course_id: int) -> list[dict]:
        lessons = await self._accounts.get_lessons(username, course_id)
        return [lesson.model_dump(mode="json") for lesson in lessons]

    def save_selected(self, username: str, courses: list[dict]) -> dict[str, object]:
        return self._submit(self._save_selected(str(username), courses), "save_selected")

    async def _save_selected(self, username: str, courses: list[dict]) -> list[dict]:
        saved = await self._accounts.save_selected(username, courses)
        return [course.model_dump(mode="json") for course in saved]

    # ---------- 任务 ----------

    def create_task(
        self,
        username: str,
        start_at_iso: str,
        priority_mode: bool,
        retry: bool,
        delay: float,
    ) -> dict[str, object]:
        return self._submit(
            self._create_task(str(username), str(start_at_iso), bool(priority_mode), bool(retry), float(delay)),
            "create_task",
        )

    async def _create_task(
        self,
        username: str,
        start_at_iso: str,
        priority_mode: bool,
        retry: bool,
        delay: float,
    ) -> dict[str, object]:
        self._accounts._ensure_account(username)
        courses = self._accounts.selected_courses(username)
        if not courses:
            raise AppError("no_courses", "抢课清单是空的。", "请先在第 2 步把想抢的课程加入清单。")

        try:
            start_at = datetime.fromisoformat(start_at_iso.replace("Z", "+00:00"))
            config = TaskConfig(
                start_at=start_at,
                delay=timedelta(seconds=float(delay)),
                retry=retry,
                priority_mode=priority_mode,
            )
        except (ValidationError, ValueError) as exc:
            raise AppError(
                "validation_error",
                "任务参数不正确。",
                "请检查开始时间（要晚于现在）和每轮间隔（至少 0.5 秒）。",
            ) from exc

        if config.start_at <= datetime.now(timezone.utc):
            raise AppError(
                "start_time_past",
                "开始时间已经过去了。",
                "请回到第 3 步重新选择一个未来时间；如果现在就想开抢，可以创建任务后在任务列表点“立即开始”。",
            )
        if self._credentials.get_password(username) is None:
            raise AppError(
                "password_required",
                f"需要输入账号 {username} 的密码。",
                "密码没有保存在本机系统保险箱里（或你选择过不记住），请输入后继续。",
            )

        record = self._tasks.create_task(username, courses, config)
        return await self._tasks.start_task(record.id)

    def list_tasks(self) -> dict[str, object]:
        return self._submit(self._list_tasks_async(), "list_tasks")

    async def _list_tasks_async(self) -> list[dict]:
        return self._tasks.list_tasks()

    def start_task(self, task_id: str) -> dict[str, object]:
        return self._submit(self._tasks.start_task(str(task_id)), "start_task")

    def stop_task(self, task_id: str) -> dict[str, object]:
        return self._submit(self._tasks.stop_task(str(task_id)), "stop_task")

    def delete_task(self, task_id: str) -> dict[str, object]:
        return self._submit(self._tasks.delete_task(str(task_id)), "delete_task")

    # ---------- 杂项 ----------

    def open_log_dir(self) -> dict[str, object]:
        return self._sync_envelope(self._open_log_dir)

    @staticmethod
    def _open_log_dir() -> str:
        target = log_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as exc:
            raise AppError("open_failed", "无法自动打开日志目录。", f"日志目录位置：{target}") from exc
        return str(target)

    def open_url(self, url: str) -> dict[str, object]:
        return self._sync_envelope(lambda: self._open_url(url))

    @staticmethod
    def _open_url(url: str) -> None:
        parsed = urlparse(str(url))
        allowed_hosts = {"github.com", "www.gnu.org", "jxfw.gdut.edu.cn", "www.gdut.edu.cn"}
        if parsed.scheme != "https" or parsed.hostname not in allowed_hosts:
            raise AppError("validation_error", "这个链接不被支持。", "只能在系统浏览器里打开项目、协议或学校相关链接。")
        webbrowser.open(parsed.geturl())
        return None
