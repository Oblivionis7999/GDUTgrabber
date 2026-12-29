"""pywebview 桌面窗口入口。"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from gdutgrabber import APP_NAME
from gdutgrabber.api import DesktopApi
from gdutgrabber.logging_setup import setup_logging
from gdutgrabber.paths import data_dir, log_dir, resource_path
from gdutgrabber.proxy import normalize_proxy_env
from gdutgrabber.runtime import AsyncRuntime

logger = logging.getLogger(__name__)


class _InstanceLock:
    """同一个数据目录只允许一个 GDUTgrabber 实例在跑，避免任务互相踩。"""

    def __init__(self, path: Path) -> None:
        self._fp = open(path, "a+b")
        self.acquired = False
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0, os.SEEK_END)
                if self._fp.tell() == 0:
                    self._fp.write(b"\0")
                    self._fp.flush()
                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.acquired = True
        except OSError:
            self.acquired = False

    def close(self) -> None:
        try:
            if self.acquired:
                if os.name == "nt":
                    import msvcrt

                    self._fp.seek(0)
                    msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                self._fp.close()
            except OSError:
                pass


def _show_native_error(title: str, text: str) -> None:
    """在窗口还没创建/创建失败时用系统对话提示，避免双击 exe 后毫无反应。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
        elif sys.platform == "darwin":
            safe_title = title.replace('"', '\\"')
            safe_text = text.replace('"', '\\"').replace("\\", "\\\\")
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'display dialog "{safe_text}" with title "{safe_title}" buttons {{"好"}} with icon stop',
                ],
                check=False,
            )
        else:
            for cmd in (["zenity", "--error", f"--title={title}", f"--text={text}"], ["kdialog", "--error", text, "--title", title]):
                try:
                    subprocess.run(cmd, check=False)
                    break
                except FileNotFoundError:
                    continue
    except Exception:
        logger.debug("无法显示系统对话", exc_info=True)


def _find_icon() -> str | None:
    candidates: list[Path]
    if sys.platform.startswith("win"):
        candidates = [
            resource_path("web/assets/icon.ico"),
            resource_path("packaging/icons/gdutgrabber.ico"),
        ]
    elif sys.platform == "darwin":
        candidates = [
            resource_path("web/assets/icon.png"),
            resource_path("packaging/icons/gdutgrabber.png"),
        ]
    else:
        candidates = [
            resource_path("web/assets/icon.png"),
            resource_path("packaging/icons/gdutgrabber.png"),
        ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def run(*, debug: bool = False) -> None:
    normalize_proxy_env()
    setup_logging(log_dir(), debug=debug)

    lock = _InstanceLock(data_dir() / "instance.lock")
    if not lock.acquired:
        logger.info("检测到另一个 GDUTgrabber 实例正在运行，退出本次启动。")
        _show_native_error(
            APP_NAME,
            "GDUTgrabber 已经在运行了。\n\n请切换到已经打开的窗口；如果没看到窗口，"
            "请先在任务管理器里结束旧的 GDUTgrabber 进程再重试。",
        )
        lock.close()
        return

    try:
        import webview
    except Exception as exc:  # pragma: no cover - 依赖/运行环境异常
        logger.exception("导入 pywebview 失败")
        _show_native_error(APP_NAME, f"启动失败：无法加载桌面窗口组件。\n\n{exc}")
        lock.close()
        return

    runtime = AsyncRuntime()
    api = DesktopApi(data_dir(), runtime)
    api._startup()

    web_dir = resource_path("web")
    index = web_dir / "index.html"
    if not index.exists():
        message = f"找不到界面文件：{index}\n请确认安装包完整，或重新安装。"
        logger.error(message)
        _show_native_error(APP_NAME, message)
        api._shutdown()
        runtime.stop()
        lock.close()
        return

    webview.settings["ALLOW_FILE_URLS"] = True
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

    icon = _find_icon()
    window = webview.create_window(
        APP_NAME,
        url=index.as_uri(),
        js_api=api,
        width=1200,
        height=840,
        min_size=(980, 700),
        resizable=True,
        text_select=True,
        background_color="#F6F4FB",
    )
    # 保持引用，防止被垃圾回收
    _ = window

    try:
        webview.start(debug=debug, icon=icon)
    except Exception as exc:  # pragma: no cover - 运行时/显示环境异常
        logger.exception("桌面窗口启动失败")
        hint = ""
        if "webview2" in str(exc).lower() or "edge" in str(exc).lower():
            hint = "\n\n请安装 Microsoft Edge WebView2 Runtime 后重试：https://developer.microsoft.com/microsoft-edge/webview2/"
        _show_native_error(APP_NAME, f"桌面窗口启动失败。\n\n{exc}{hint}")
    finally:
        api._shutdown()
        runtime.stop()
        lock.close()
        logger.info("GDUTgrabber 已退出")
