"""应用目录与资源路径。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import platformdirs

from gdutgrabber import APP_NAME


def resource_path(relative: str | Path = "") -> Path:
    """返回打包/源码运行时的资源路径（如 web 目录）。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    else:
        base = Path(__file__).resolve().parents[2]
    return base / relative


def data_dir() -> Path:
    """返回应用数据目录；允许用环境变量覆盖，方便测试。"""
    override = os.environ.get("GDUTGRABBER_DATA_DIR")
    if override:
        path = Path(override).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path
    return Path(platformdirs.user_data_path(APP_NAME, appauthor=False, ensure_exists=True))


def log_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
