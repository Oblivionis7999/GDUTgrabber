"""共享数据模型。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum, IntEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CourseSource(IntEnum):
    EAS = 0
    CUSTOM = 1


class Course(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    teacher: str = ""
    category: str = ""
    chosen: int = 0
    limit: int = 0
    source: CourseSource = CourseSource.EAS
    note: str = ""


class Lesson(BaseModel):
    name: str
    term: str = ""
    week: int
    day: int | None = None
    content_type: str = ""
    location_type: str = ""
    location: str = ""
    teachers: list[str] = Field(default_factory=list)
    sessions: list[int] = Field(default_factory=list)


class TaskConfig(BaseModel):
    delay: timedelta = timedelta(seconds=0.5)
    start_at: datetime
    retry: bool = True
    priority_mode: bool = True

    @field_validator("start_at", mode="after")
    @classmethod
    def normalize_start_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("开始时间必须包含时区")
        return value.astimezone(timezone.utc)

    @field_validator("delay", mode="after")
    @classmethod
    def validate_delay(cls, value: timedelta) -> timedelta:
        if value < timedelta(seconds=0.5):
            raise ValueError("每轮间隔不能小于 0.5 秒")
        return value


class TaskState(str, Enum):
    IDLE = "idle"
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    EXPIRED = "expired"


class TaskOutcome(BaseModel):
    course_id: int
    label: str
    result: Literal["selected", "skipped"]
    reason: str = ""


class TaskRecord(BaseModel):
    id: str
    username: str
    courses: list[Course] = Field(min_length=1)
    config: TaskConfig
    created_at: datetime = Field(default_factory=utc_now)
    armed: bool = False
    state: TaskState = TaskState.IDLE
    message: str = ""
    outcomes: list[TaskOutcome] = Field(default_factory=list)


class AppState(BaseModel):
    version: int = 1
    accounts: list[str] = Field(default_factory=list)
    selected_courses: dict[str, list[Course]] = Field(default_factory=dict)
    guide_enabled: bool = True
    last_username: str | None = None


class TaskFile(BaseModel):
    version: int = 1
    tasks: list[TaskRecord] = Field(default_factory=list)


def course_label(course: Course) -> str:
    return f"{course.name} · {course.teacher}" if course.teacher else course.name
