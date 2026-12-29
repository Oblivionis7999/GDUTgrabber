"""Offline tests for the EAS protocol wrapper (parsing and error mapping)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from gdutgrabber import eas
from gdutgrabber.models import Course, CourseSource


class FakeResponseClient:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.calls: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response

    async def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


@pytest.fixture
def eas_client_factory(monkeypatch):
    created: list[eas.EasClient] = []

    def factory(response: httpx.Response):
        client = eas.EasClient("20240001", "fake-password-not-real")
        fake = FakeResponseClient(response)

        async def fake_login():
            return None

        monkeypatch.setattr(client, "login", fake_login)
        monkeypatch.setattr(client, "_new_async_client", lambda: fake)
        created.append(client)
        return client, fake

    yield factory

    for client in created:
        client._portal.client.close()


def make_response(status: int = 200, *, content: bytes = b"", json_body=None, headers=None):
    request = httpx.Request("POST", "https://jxfw.gdut.edu.cn/xsxklist")
    if json_body is not None:
        return httpx.Response(status, json=json_body, headers=headers, request=request)
    return httpx.Response(status, content=content, headers=headers, request=request)


def make_course():
    return Course(id=1001, name="体育(2)", teacher="沈苗")


def test_select_course_posts_the_expected_form_and_accepts_success(eas_client_factory):
    client, fake = eas_client_factory(make_response(content=b"1"))

    asyncio.run(client.select_course(make_course()))

    assert len(fake.calls) == 1
    url, kwargs = fake.calls[0]
    assert url == "/xsxklist!getAdd.action"
    assert kwargs["data"] == {"kcrwdm": "1001", "kcmc": "体育(2)"}
    assert kwargs["headers"]["Referer"].endswith("xskjcjxx!kjcjList.action")


@pytest.mark.parametrize(
    ("reason", "error_type"),
    [
        ("当前不是选课时间，请在规定时间内选课", eas.NotSelectionTime),
        ("选课人数超出，无法选课", eas.CourseIsFull),
        ("上课时间有冲突，请改选其他课程", eas.CourseConflict),
        ("您已经选了该门课程", eas.AlreadySelected),
        ("超出选课要求门数", eas.RequirementExceeded),
        ("系统繁忙，请稍后再试", eas.CourseSelectionFailed),
    ],
)
def test_select_course_maps_school_rejection_reasons(eas_client_factory, reason, error_type):
    client, _ = eas_client_factory(make_response(content=reason.encode("utf-8")))

    with pytest.raises(error_type) as excinfo:
        asyncio.run(client.select_course(make_course()))

    # Unknown reasons must stay CourseSelectionFailed, not become a subclass.
    assert type(excinfo.value) is error_type


def test_html_response_is_treated_as_authorization_failure(eas_client_factory):
    client, _ = eas_client_factory(
        make_response(content=b"\n<!DOCTYPE html><html>please login</html>")
    )

    with pytest.raises(eas.AuthorizationFailed):
        asyncio.run(client.get_courses(10, 1))


def test_verify_redirect_during_selection_raises_verify_needed(eas_client_factory):
    client, _ = eas_client_factory(
        make_response(
            302,
            headers={"Location": "https://authserver.gdut.edu.cn/authserver/login?verify=1"},
        )
    )

    with pytest.raises(eas.VerifyNeeded):
        asyncio.run(client.select_course(make_course()))


@pytest.mark.parametrize("method", ["get_courses", "get_lessons"])
def test_verify_redirect_during_course_queries_raises_verify_needed(eas_client_factory, method):
    client, _ = eas_client_factory(
        make_response(
            302,
            headers={"Location": "https://authserver.gdut.edu.cn/authserver/login?verify=1"},
        )
    )

    with pytest.raises(eas.VerifyNeeded):
        if method == "get_courses":
            asyncio.run(client.get_courses(10, 1))
        else:
            asyncio.run(client.get_lessons(1))


def test_http_error_status_is_propagated(eas_client_factory):
    client, _ = eas_client_factory(make_response(500))

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(client.get_courses(10, 1))


def test_get_courses_parses_rows_and_sends_paging_and_keyword(eas_client_factory):
    payload = {
        "total": 2,
        "rows": [
            {
                "kcrwdm": "1001",
                "kcmc": "体育(2)",
                "teaxm": "沈苗",
                "kcflmc": "必修",
                "jxbrs": "30",
                "pkrs": 40,
            },
            {
                "kcrwdm": 1002,
                "kcmc": "音乐鉴赏",
                "teaxm": "",
                "kcflmc": "",
                "jxbrs": 0,
                "pkrs": 50,
                "unknown_extra": "ignored",
            },
        ],
    }
    client, fake = eas_client_factory(make_response(json_body=payload))

    courses = asyncio.run(client.get_courses(20, 2, keyword="体育"))

    assert [course.id for course in courses] == [1001, 1002]
    first, second = courses
    assert (first.name, first.teacher, first.category) == ("体育(2)", "沈苗", "必修")
    assert (first.chosen, first.limit) == (30, 40)
    assert first.source is CourseSource.EAS
    assert (second.name, second.teacher, second.category) == ("音乐鉴赏", "", "")
    assert (second.chosen, second.limit) == (0, 50)

    url, kwargs = fake.calls[0]
    assert url == "/xsxklist!getDataList.action"
    assert kwargs["data"] == {
        "sort": "kcrwdm",
        "order": "asc",
        "page": 2,
        "rows": 20,
        "searchKey": "kcmc",
        "searchValue": "体育",
    }

    asyncio.run(client.get_courses(5, 1))
    assert "searchKey" not in fake.calls[-1][1]["data"]
    assert "searchValue" not in fake.calls[-1][1]["data"]


def test_get_courses_rejects_non_positive_page_or_count_without_any_request(eas_client_factory):
    client, fake = eas_client_factory(make_response(json_body={"rows": []}))

    for count, page in ((0, 1), (10, 0), (-5, 1), (10, -1)):
        with pytest.raises(ValueError):
            asyncio.run(client.get_courses(count, page))

    assert fake.calls == []


def test_get_lessons_parses_aliases_and_optional_fields(eas_client_factory):
    payload = [
        {
            "jxbmc": "体育(2)-01",
            "xnxqmc": "2025-2026-1",
            "jxhjmc": "实践",
            "zdgnqmc": "校内",
            "zdjxcdmc": "体育馆",
            "teaxms": "沈苗, 李四",
            "zc": 3,
            "xq": "2",
            "jcdm2": "3,4",
        },
        {
            "jxbmc": "体育(2)-02",
            "xnxqmc": "2025-2026-1",
            "jxhjmc": "",
            "zdgnqmc": "",
            "zdjxcdmc": "",
            "teaxms": None,
            "zc": "4",
            "xq": "",
            "jcdm2": "",
        },
    ]
    client, fake = eas_client_factory(make_response(json_body=payload))

    lessons = asyncio.run(client.get_lessons(1001))

    assert [lesson.name for lesson in lessons] == ["体育(2)-01", "体育(2)-02"]
    first, second = lessons
    assert first.term == "2025-2026-1"
    assert (first.week, first.day) == (3, 2)
    assert first.sessions == [3, 4]
    assert first.teachers == ["沈苗", "李四"]
    assert first.content_type == "实践"
    assert first.location_type == "校内"
    assert first.location == "体育馆"
    assert second.week == 4
    assert second.day is None
    assert second.sessions == []
    assert second.teachers == []

    url, kwargs = fake.calls[0]
    assert url == "/xsxklist!getJxrlDataList.action?kcrwdm=1001"
    assert kwargs["headers"]["Referer"].endswith("viewJxrl.action?kcrwdm=1001")
