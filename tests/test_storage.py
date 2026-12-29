"""JSON persistence: round-trips, corruption recovery and atomic writes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from gdutgrabber.models import (
    AppState,
    Course,
    TaskConfig,
    TaskFile,
    TaskOutcome,
    TaskRecord,
    TaskState,
)
from gdutgrabber.storage import Storage


def make_record() -> TaskRecord:
    return TaskRecord(
        id="abcd123456",
        username="20240001",
        courses=[
            Course(id=1001, name="体育(2)", teacher="沈苗", chosen=30, limit=40),
            Course(id=1002, name="音乐鉴赏", category="公选"),
        ],
        config=TaskConfig(
            start_at=datetime(2030, 1, 1, 8, 0, tzinfo=timezone.utc),
            delay=timedelta(seconds=0.75),
            retry=False,
            priority_mode=False,
        ),
        created_at=datetime(2029, 12, 31, 23, 59, tzinfo=timezone.utc),
        armed=True,
        state=TaskState.DONE,
        message="任务完成",
        outcomes=[
            TaskOutcome(course_id=1001, label="体育(2) · 沈苗", result="skipped", reason="已满员"),
            TaskOutcome(course_id=1002, label="音乐鉴赏", result="selected"),
        ],
    )


def test_missing_files_yield_defaults_without_creating_files(tmp_path):
    directory = tmp_path / "fresh"

    storage = Storage(directory)

    assert storage.state == AppState()
    assert storage.tasks_file == TaskFile()
    assert directory.is_dir()
    assert list(directory.iterdir()) == []


def test_state_and_tasks_round_trip_through_disk(tmp_path):
    directory = tmp_path / "nested" / "data"
    storage = Storage(directory)
    storage.state.accounts.append("20240001")
    storage.state.selected_courses["20240001"] = [
        Course(id=1001, name="体育(2)", teacher="沈苗")
    ]
    storage.state.last_username = "20240001"
    storage.state.guide_enabled = False
    storage.save_state()
    record = make_record()
    storage.tasks_file.tasks.append(record)
    storage.save_tasks()

    reloaded = Storage(directory)

    assert reloaded.state == storage.state
    assert reloaded.tasks_file == storage.tasks_file
    loaded = reloaded.tasks_file.tasks[0]
    assert loaded == record
    assert loaded.config.start_at.tzinfo is timezone.utc
    assert loaded.config.delay == timedelta(seconds=0.75)


def test_atomic_writes_leave_only_the_two_json_files(tmp_path):
    storage = Storage(tmp_path)
    storage.save_state()
    storage.save_tasks()

    names = sorted(entry.name for entry in tmp_path.iterdir())

    assert names == ["state.json", "tasks.json"]
    assert not [name for name in names if name.endswith(".tmp")]


def test_corrupt_state_json_is_backed_up_and_defaults_are_loaded(tmp_path):
    corrupt = b'{"accounts": ["20240001", '
    (tmp_path / "state.json").write_bytes(corrupt)

    storage = Storage(tmp_path)

    assert storage.state == AppState()
    backup = tmp_path / "state.json.broken"
    assert backup.read_bytes() == corrupt
    assert not (tmp_path / "state.json").exists()

    storage.save_state()
    assert Storage(tmp_path).state == AppState()
    assert backup.read_bytes() == corrupt


def test_corrupt_tasks_json_is_backed_up_and_defaults_are_loaded(tmp_path):
    corrupt = b"this is not json"
    (tmp_path / "tasks.json").write_bytes(corrupt)

    storage = Storage(tmp_path)

    assert storage.tasks_file == TaskFile()
    assert (tmp_path / "tasks.json.broken").read_bytes() == corrupt
    assert not (tmp_path / "tasks.json").exists()


@pytest.mark.parametrize(
    "bad_json",
    [b'{"accounts": 123}', b'{"version": "not-an-integer"}', b"[]"],
)
def test_schema_invalid_json_is_treated_as_corrupt(tmp_path, bad_json):
    (tmp_path / "state.json").write_bytes(bad_json)

    storage = Storage(tmp_path)

    assert storage.state == AppState()
    assert (tmp_path / "state.json.broken").read_bytes() == bad_json


def test_failed_atomic_write_cleans_temp_file_and_keeps_old_content(tmp_path, monkeypatch):
    storage = Storage(tmp_path)
    storage.state.accounts.append("old-account")
    storage.save_state()
    before = (tmp_path / "state.json").read_bytes()
    storage.state.accounts.append("new-account")

    def failing_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("gdutgrabber.storage.os.replace", failing_replace)
    with pytest.raises(OSError, match="disk full"):
        storage.save_state()

    assert (tmp_path / "state.json").read_bytes() == before
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["state.json"]
