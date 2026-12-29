"""系统凭据保险箱封装。

- Windows：凭据管理器
- macOS：钥匙串
- Linux：Secret Service / KWallet（不可用时不落盘）
- 用户选择“不记住”时只保留在进程内存
"""

from __future__ import annotations

import logging

import keyring

logger = logging.getLogger(__name__)

SERVICE_NAME = "GDUTgrabber"


def _is_insecure_backend(backend: object) -> bool:
    module = type(backend).__module__.lower()
    name = type(backend).__name__.lower()
    if "fail" in module or "fail" in name or "null" in module or "null" in name:
        return True
    if "plaintext" in module or "plaintext" in name:
        return True
    if getattr(backend, "priority", 1) <= 0:
        return True
    return False


class CredentialStore:
    def __init__(self, backend: object | None = None, service: str = SERVICE_NAME) -> None:
        self._backend = backend if backend is not None else keyring
        self._service = service
        self._memory: dict[str, str] = {}
        self._checked = False
        self._available = False
        self._backend_label = ""

    def _check_backend(self) -> bool:
        if self._checked:
            return self._available
        self._checked = True
        try:
            active = self._backend.get_keyring()
            self._backend_label = type(active).__name__
            # Chainer 可能包着不可用/明文后端，逐个检查
            inner = getattr(active, "backends", None)
            if inner:
                usable = [b for b in inner if not _is_insecure_backend(b)]
                self._available = any(not _is_insecure_backend(b) for b in usable)
            else:
                self._available = not _is_insecure_backend(active)
        except Exception:
            logger.warning("检测系统凭据保险箱失败，将不保存密码。", exc_info=False)
            self._available = False
        return self._available

    @property
    def available(self) -> bool:
        return self._check_backend()

    def describe(self) -> dict[str, object]:
        self._check_backend()
        return {"available": self._available, "backend": self._backend_label or "未检测到"}

    def get_password(self, username: str) -> str | None:
        if username in self._memory:
            return self._memory[username]
        if not self.available:
            return None
        try:
            password = self._backend.get_password(self._service, username)
        except Exception:
            logger.warning("读取系统保险箱失败，本次会话不会使用已保存的密码。")
            self._available = False
            return None
        if password is not None:
            self._memory[username] = password
        return password

    def save_password(self, username: str, password: str, remember: bool) -> bool:
        self._memory[username] = password
        if not remember:
            self._delete_from_backend(username)
            return False
        if not self.available:
            return False
        try:
            self._backend.set_password(self._service, username, password)
            return True
        except Exception:
            logger.warning("写入系统保险箱失败，密码只在本次运行期间有效。")
            self._available = False
            return False

    def _delete_from_backend(self, username: str) -> None:
        if not self.available:
            return
        try:
            self._backend.delete_password(self._service, username)
        except Exception:
            # 凭据本来就不存在等情况无需打扰用户
            pass

    def delete_password(self, username: str) -> None:
        self._memory.pop(username, None)
        self._delete_from_backend(username)
