"""Log redaction and log-file setup."""

from __future__ import annotations

import io
import logging
import sys

import pytest

from gdutgrabber.logging_setup import RedactingFormatter, redact_text, setup_logging


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("password=hunter2", "password=[redacted]"),
        ("PASSWD=abc&Token=tok123&Secret=s3", "PASSWD=[redacted]&Token=[redacted]&Secret=[redacted]"),
        ("pwd=abc&username=abc", "pwd=[redacted]&username=[redacted]"),
        (
            "GET /login?username=20240001&password=hunter2&execution=e1s1&ticket=ST-123-abc HTTP/1.1",
            "GET /login?username=[redacted]&password=[redacted]&execution=[redacted]&ticket=[redacted] HTTP/1.1",
        ),
        ("Authorization: Bearer abcdefgh123456", "Authorization: Bearer [redacted]"),
        ("Authorization: bearer abcdefgh", "Authorization: bearer [redacted]"),
        ("token Bearer eyJhbGciOi.J9", "token Bearer [redacted]"),
        (
            "leaked ghp_abcdefghijklmnopqrstuvwxyz0123456789 end",
            "leaked [redacted] end",
        ),
        ("gho_abcdefghij", "[redacted]"),
        ("CASTGC=abc; ST-1234567890-abcdef-ghi; next", "CASTGC=abc; ST-[redacted]; next"),
        ("GET /course?id=123&name=math", "GET /course?id=123&name=math"),
        ("short Bearer abc", "short Bearer abc"),
    ],
)
def test_redact_text(raw, expected):
    assert redact_text(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('password="hunter2"', "password=[redacted]"),
        ("{'password': 'hunter2'}", "{'password': '[redacted]'}"),
        ('{"password": "hunter2"}', '{"password": "[redacted]"}'),
        ("Authorization: Basic dXNlcjpwYXNz", "Authorization: Basic [redacted]"),
        ('username="20240001"', "username=[redacted]"),
    ],
)
def test_redact_text_extended_shapes(raw, expected):
    assert redact_text(raw) == expected


def test_redact_text_authorization_header_with_scheme_is_fully_redacted():
    text = redact_text("authorization=Bearer abcdefgh1234")
    assert "abcdefgh1234" not in text
    assert "Bearer" not in text or "[redacted]" in text


def test_formatter_redacts_message_and_exception_traceback():
    formatter = RedactingFormatter("%(levelname)s %(message)s")
    try:
        raise RuntimeError(
            "login failed: password=hunter2 ticket=ST-123-abcdef username=20240001"
        )
    except RuntimeError:
        record = logging.LogRecord(
            "gdutgrabber.tests",
            logging.ERROR,
            __file__,
            1,
            "request failed: token=abc123 Bearer abcdefgh123456",
            None,
            sys.exc_info(),
        )
        text = formatter.format(record)

    assert "RuntimeError" in text
    assert "Traceback" in text
    for secret in ("hunter2", "ST-123-abcdef", "20240001", "abc123", "abcdefgh123456"):
        assert secret not in text
    assert "password=[redacted]" in text
    assert "username=[redacted]" in text
    assert "Bearer [redacted]" in text


def test_logger_using_redacting_formatter_never_emits_secrets():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter("%(message)s"))
    logger = logging.getLogger("gdutgrabber.tests.redacting-handler")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        logger.info("password=hunter2 Bearer abcdefgh1234 ticket=ST-9-xyz")
    finally:
        logger.removeHandler(handler)
        logger.propagate = True

    emitted = stream.getvalue()
    assert "hunter2" not in emitted
    assert "abcdefgh1234" not in emitted
    assert "ST-9-xyz" not in emitted
    assert emitted.strip() == "password=[redacted] Bearer [redacted] ticket=[redacted]"


def test_setup_logging_writes_redacted_messages_to_file(tmp_path):
    root = logging.getLogger()
    old_handlers = root.handlers[:]
    old_root_level = root.level
    throttled = ("httpx", "httpcore", "urllib3", "webview")
    old_levels = {name: logging.getLogger(name).level for name in throttled}
    try:
        log_path = setup_logging(tmp_path / "logs", debug=False)

        assert log_path == tmp_path / "logs" / "gdutgrabber.log"
        logging.getLogger("gdutgrabber.tests.file").info(
            "login password=hunter2 ticket=ST-123-abcdef Bearer abcdefgh123456"
        )
        for handler in root.handlers:
            handler.flush()

        content = log_path.read_text(encoding="utf-8")
        assert "gdutgrabber.tests.file" in content
        assert "password=[redacted]" in content
        for secret in ("hunter2", "ST-123-abcdef", "abcdefgh123456"):
            assert secret not in content
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
        assert logging.getLogger("webview").level == logging.INFO
    finally:
        for handler in list(root.handlers):
            if handler not in old_handlers:
                root.removeHandler(handler)
                handler.close()
        root.handlers[:] = old_handlers
        root.setLevel(old_root_level)
        for name, level in old_levels.items():
            logging.getLogger(name).setLevel(level)
