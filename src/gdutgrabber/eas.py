"""广工教务系统选课协议（复用并适配 gduter-py 的登录与选课请求）。"""

from __future__ import annotations

import asyncio
import contextlib
import json as jsonlib
from collections.abc import Generator
from typing import Any

from gduter.client import AcademicAffairsOfficeClient, LoginClient
from gduter.exception import AcademicLoginError
from httpx import AsyncClient, HTTPStatusError, Response
from pydantic import Field, TypeAdapter, field_validator

from gdutgrabber.models import Course as CourseModel
from gdutgrabber.models import CourseSource, Lesson as LessonModel

_BASE_URL = "https://jxfw.gdut.edu.cn/"
_BASE_HEADER = {
    "Host": "jxfw.gdut.edu.cn",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5",
    "Accept-Encoding": "gzip, deflate",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "X-Requested-With": "XMLHttpRequest",
    "Origin": _BASE_URL,
    "DNT": "1",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}


class AuthorizationFailed(Exception):
    """登录状态失效/未授权。"""


class CourseSelectionFailed(Exception):
    reason: str

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)

    @staticmethod
    def from_reason(reason: str) -> "CourseSelectionFailed":
        if "当前不是选课时间" in reason:
            return NotSelectionTime(reason)
        if "选课人数超出" in reason:
            return CourseIsFull(reason)
        if "上课时间有冲突" in reason:
            return CourseConflict(reason)
        if "您已经选了该门课程" in reason:
            return AlreadySelected(reason)
        if "超出选课要求门数" in reason:
            return RequirementExceeded(reason)
        return CourseSelectionFailed(reason)


class NotSelectionTime(CourseSelectionFailed):
    """当前不是选课时间。"""


class CourseConflict(CourseSelectionFailed):
    """与已有课程冲突。"""


class AlreadySelected(CourseSelectionFailed):
    """已选过这门课。"""


class CourseIsFull(CourseSelectionFailed):
    """课程满员。"""


class RequirementExceeded(CourseSelectionFailed):
    """超出选课要求。"""


class VerifyNeeded(Exception):
    """学校要求额外验证。"""


class _RawCourse(CourseModel):
    id: int = Field(validation_alias="kcrwdm")
    name: str = Field(validation_alias="kcmc")
    teacher: str = Field(default="", validation_alias="teaxm")
    category: str = Field(default="", validation_alias="kcflmc")
    chosen: int = Field(default=0, validation_alias="jxbrs")
    limit: int = Field(default=0, validation_alias="pkrs")
    source: CourseSource = CourseSource.EAS
    note: str = ""


class _RawLesson(LessonModel):
    name: str = Field(validation_alias="jxbmc")
    term: str = Field(default="", validation_alias="xnxqmc")
    content_type: str = Field(default="", validation_alias="jxhjmc")
    location_type: str = Field(default="", validation_alias="zdgnqmc")
    location: str = Field(default="", validation_alias="zdjxcdmc")
    teachers: list[str] = Field(validation_alias="teaxms")
    week: int = Field(validation_alias="zc")
    day: int | None = Field(validation_alias="xq", default=None)
    sessions: list[int] = Field(validation_alias="jcdm2", default_factory=list)

    @field_validator("teachers", mode="before")
    @classmethod
    def split_teachers(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return list(value)

    @field_validator("sessions", mode="before")
    @classmethod
    def split_sessions(cls, value: Any) -> list[int]:
        if value is None:
            return []
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return []
            return [int(item) for item in value.split(",") if item.strip()]
        return list(value)

    @field_validator("day", mode="before")
    @classmethod
    def parse_day(cls, value: Any) -> int | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return int(value)


class EasClient:
    """一个账号对应的教务系统客户端；方法均为异步。"""

    def __init__(self, username: str, password: str) -> None:
        self._username = username
        self._password = password
        self._portal = LoginClient()
        self._base = AcademicAffairsOfficeClient(self._portal)

    def _new_async_client(self) -> AsyncClient:
        base = self._base.client
        return AsyncClient(
            base_url=_BASE_URL,
            headers=_BASE_HEADER,
            cookies=base.cookies,
            follow_redirects=True,
            timeout=20.0,
        )

    @staticmethod
    def _validate(resp: Response) -> Response:
        resp.raise_for_status()
        if resp.content.lstrip().upper().startswith(b"<!DOCTYPE"):
            raise AuthorizationFailed
        return resp

    @staticmethod
    @contextlib.contextmanager
    def _handle_request_error() -> Generator[None, None, None]:
        try:
            yield
        except HTTPStatusError as exc:
            location = exc.response.headers.get("Location", "") if exc.response is not None else ""
            if exc.response is not None and exc.response.is_redirect and "verify" in location:
                raise VerifyNeeded from exc
            raise

    async def _authorize(self) -> None:
        await asyncio.to_thread(self._portal.login, self._username, self._password)
        self._base = AcademicAffairsOfficeClient(self._portal)

    async def login(self) -> None:
        def current_login() -> None:
            self._base.login()

        try:
            await asyncio.to_thread(current_login)
        except AcademicLoginError:
            await self._authorize()
            await asyncio.to_thread(current_login)

    async def select_course(self, course: CourseModel) -> None:
        headers = {"Referer": _BASE_URL + "xskjcjxx!kjcjList.action"}
        data = {"kcrwdm": str(course.id), "kcmc": course.name}

        await self.login()
        with self._handle_request_error():
            async with self._new_async_client() as client:
                resp = await client.post("/xsxklist!getAdd.action", headers=headers, data=data)
            result = self._validate(resp).content.decode(errors="replace").strip()

        if result != "1":
            raise CourseSelectionFailed.from_reason(result)

    async def get_courses(self, count: int, page: int, *, keyword: str = "") -> list[CourseModel]:
        if page < 1 or count < 1:
            raise ValueError("page and count must be positive")

        headers = {"Referer": _BASE_URL + "xsxklist!xsmhxsxk.action"}
        data: dict[str, Any] = {
            "sort": "kcrwdm",
            "order": "asc",
            "page": page,
            "rows": count,
        }
        if keyword:
            data.update({"searchKey": "kcmc", "searchValue": keyword})

        await self.login()
        with self._handle_request_error():
            async with self._new_async_client() as client:
                resp = await client.post("/xsxklist!getDataList.action", headers=headers, data=data)
            payload = jsonlib.loads(self._validate(resp).content)
        rows = payload.get("rows") or []
        raw_courses = TypeAdapter(list[_RawCourse]).validate_python(rows)
        return [CourseModel.model_validate(item.model_dump()) for item in raw_courses]

    async def get_lessons(self, course_id: int) -> list[LessonModel]:
        headers = {"Referer": f"{_BASE_URL}xsxklist!viewJxrl.action?kcrwdm={course_id}"}

        await self.login()
        with self._handle_request_error():
            async with self._new_async_client() as client:
                resp = await client.get(
                    f"/xsxklist!getJxrlDataList.action?kcrwdm={course_id}",
                    headers=headers,
                )
            payload = jsonlib.loads(self._validate(resp).content)
        raw_lessons = TypeAdapter(list[_RawLesson]).validate_python(payload)
        return [LessonModel.model_validate(item.model_dump()) for item in raw_lessons]
