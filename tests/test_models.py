"""Pydantic models and their validation rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from gdutgrabber.models import (
    Course,
    CourseSource,
    TaskConfig,
    TaskRecord,
    TaskState,
    course_label,
    utc_now,
)

UTC_START = datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc)


def test_start_at_is_converted_to_utc():
    config = TaskConfig(
        start_at=datetime(2030, 1, 1, 16, 0, tzinfo=timezone(timedelta(hours=8)))
    )

    assert config.start_at == UTC_START
    assert config.start_at.tzinfo is timezone.utc
    assert config.start_at.utcoffset() == timedelta(0)


def test_start_at_accepts_iso_string_with_z_suffix():
    config = TaskConfig(start_at="2030-01-01T08:00:00Z")

    assert config.start_at == UTC_START
    assert config.start_at.tzinfo is timezone.utc


def test_start_at_without_timezone_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        TaskConfig(start_at=datetime(2030, 1, 1, 8, 0))

    assert "开始时间必须包含时区" in str(excinfo.value)


def test_delay_minimum_is_half_a_second():
    assert TaskConfig(start_at=UTC_START).delay == timedelta(seconds=0.5)
    assert TaskConfig(start_at=UTC_START, delay=timedelta(seconds=0.5)).delay == timedelta(seconds=0.5)
    assert TaskConfig(start_at=UTC_START, delay=0.5).delay == timedelta(seconds=0.5)

    for too_small in (timedelta(seconds=0.499), timedelta(seconds=0), timedelta(seconds=-1)):
        with pytest.raises(ValidationError) as excinfo:
            TaskConfig(start_at=UTC_START, delay=too_small)
        assert "每轮间隔不能小于 0.5 秒" in str(excinfo.value)


def test_retry_and_priority_defaults():
    config = TaskConfig(start_at=UTC_START)

    assert config.retry is True
    assert config.priority_mode is True


def test_course_label_includes_teacher_only_when_present():
    assert course_label(Course(id=1, name="体育(2)", teacher="沈苗")) == "体育(2) · 沈苗"
    assert course_label(Course(id=2, name="音乐鉴赏")) == "音乐鉴赏"
    assert course_label(Course(id=3, name="音乐鉴赏", teacher="")) == "音乐鉴赏"


def test_course_defaults_and_unknown_fields_are_ignored():
    course = Course(id=1, name="课程", unexpected_field="ignored")

    assert course.teacher == ""
    assert course.category == ""
    assert course.chosen == 0
    assert course.limit == 0
    assert course.source is CourseSource.EAS
    assert course.note == ""
    assert not hasattr(course, "unexpected_field")


def test_task_record_requires_at_least_one_course():
    with pytest.raises(ValidationError):
        TaskRecord(
            id="t1",
            username="20240001",
            courses=[],
            config=TaskConfig(start_at=UTC_START),
        )


def test_task_record_defaults_are_idle_and_disarmed():
    record = TaskRecord(
        id="t1",
        username="20240001",
        courses=[Course(id=1, name="课程")],
        config=TaskConfig(start_at=UTC_START),
    )

    assert record.armed is False
    assert record.state is TaskState.IDLE
    assert record.created_at.tzinfo is timezone.utc


def test_utc_now_is_timezone_aware_utc():
    now = utc_now()
    assert now.tzinfo is timezone.utc
    assert now.utcoffset() == timedelta(0)
