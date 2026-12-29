"""to_app_error: stable error codes and human-readable text."""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest
from gduter.exception import (
    AcademicLoginError,
    AccountNotActivatedError,
    GetUserConfigError,
    HTMLExtractionError,
    InvalidCredentialsError,
    LoginError,
)
from pydantic import ValidationError

from gdutgrabber import eas
from gdutgrabber.errors import AppError, to_app_error
from gdutgrabber.models import TaskConfig


def http_status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://jxfw.gdut.edu.cn/")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


@pytest.mark.parametrize(
    ("error_factory", "code"),
    [
        # gduter authentication errors
        (lambda: InvalidCredentialsError("x"), "invalid_credentials"),
        (lambda: AccountNotActivatedError("x"), "login_failed"),
        (lambda: GetUserConfigError("x"), "login_failed"),
        (lambda: HTMLExtractionError("x"), "login_failed"),
        (lambda: LoginError("x"), "login_failed"),
        (lambda: AcademicLoginError("x"), "login_failed"),
        # course selection business errors
        (lambda: eas.AlreadySelected("x"), "already_selected"),
        (lambda: eas.CourseIsFull("x"), "course_full"),
        (lambda: eas.CourseConflict("x"), "course_conflict"),
        (lambda: eas.NotSelectionTime("x"), "not_selection_time"),
        (lambda: eas.RequirementExceeded("x"), "requirement_exceeded"),
        (lambda: eas.VerifyNeeded(), "verify_needed"),
        (lambda: eas.AuthorizationFailed(), "authorization_failed"),
        (lambda: eas.CourseSelectionFailed("x"), "course_selection_failed"),
        # network errors
        (lambda: httpx.ConnectError("x"), "network_error"),
        (lambda: httpx.TimeoutException("x"), "network_error"),
        (lambda: httpx.ReadError("x"), "network_error"),
        (lambda: http_status_error(503), "network_error"),
        (lambda: httpx.ProxyError("x"), "proxy_error"),
        (lambda: httpx.InvalidURL("x"), "proxy_error"),
        # unknown errors
        (lambda: ValueError("x"), "unexpected"),
        (lambda: KeyError("x"), "unexpected"),
    ],
)
def test_known_exceptions_map_to_stable_codes(error_factory, code):
    error = to_app_error(error_factory())

    assert isinstance(error, AppError)
    assert error.code == code
    assert error.message
    assert error.hint


def test_app_error_is_returned_unchanged():
    original = AppError("custom_code", "message", "hint")

    assert to_app_error(original) is original
    assert original.to_dict() == {"code": "custom_code", "message": "message", "hint": "hint"}
    assert str(original) == "message"


def test_validation_error_becomes_a_readable_error():
    with pytest.raises(ValidationError) as excinfo:
        TaskConfig(start_at=datetime(2030, 1, 1, 8, 0))

    error = to_app_error(excinfo.value)

    assert error.code == "validation_error"
    assert error.message == "填写的信息不符合要求。"
    assert "start_at" in error.hint
    assert "开始时间必须包含时区" in error.hint


def test_http_status_error_message_includes_the_status_code():
    error = to_app_error(http_status_error(503))

    assert error.code == "network_error"
    assert "503" in error.message


def test_course_selection_failure_keeps_the_school_reason():
    error = to_app_error(eas.CourseSelectionFailed("系统繁忙"))

    assert error.code == "course_selection_failed"
    assert "系统繁忙" in error.message


def test_course_selection_failure_without_reason_uses_generic_text():
    error = to_app_error(eas.CourseSelectionFailed(""))

    assert error.code == "course_selection_failed"
    assert "学校系统没有给出原因" in error.message
