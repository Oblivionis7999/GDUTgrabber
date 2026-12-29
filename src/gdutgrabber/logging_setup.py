"""日志初始化：滚动文件 + 控制台（如果可用）+ 统一脱敏。"""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "gdutgrabber.log"

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [redacted]"),
    (
        re.compile(
            r"""(?i)(["'](?:password|passwd|pwd|token|secret|ticket|execution|authorization|username)["']\s*[:=]\s*["'])([^"']*)(["'])"""
        ),
        r"\1[redacted]\3",
    ),
    (
        re.compile(
            r"""(?i)\b(password|passwd|pwd|token|secret|ticket|execution|authorization|username)=(["'])(.*?)\2"""
        ),
        r"\1=[redacted]",
    ),
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|token|secret|ticket|execution|authorization|username)=([^&\s\"']+)"
        ),
        r"\1=[redacted]",
    ),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{10,})\b"), "[redacted]"),
    (re.compile(r"\bST-\d+-[A-Za-z0-9.-]+"), "ST-[redacted]"),
)


def redact_text(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """在最终格式化结果（含异常堆栈）上做脱敏。"""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def setup_logging(log_directory: Path, *, debug: bool = False) -> Path:
    log_directory.mkdir(parents=True, exist_ok=True)
    log_path = log_directory / LOG_FILE_NAME

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    try:
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        # 日志目录不可写不应该阻止应用启动
        pass

    if sys.stderr is not None:
        try:
            stream_handler = logging.StreamHandler(sys.stderr)
            stream_handler.setFormatter(formatter)
            root.addHandler(stream_handler)
        except (OSError, ValueError):
            pass

    # httpx/httpcore 默认会记录完整请求 URL（统一认证会带上参数），必须压住
    for name in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("webview").setLevel(logging.INFO)

    return log_path
