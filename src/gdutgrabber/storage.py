"""轻量 JSON 持久化：原子写 + 损坏文件备份。"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from gdutgrabber.models import AppState, TaskFile

logger = logging.getLogger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


class Storage:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.state_path = self.directory / "state.json"
        self.tasks_path = self.directory / "tasks.json"
        self.state: AppState = self._load(self.state_path, AppState, AppState())
        self.tasks_file: TaskFile = self._load(self.tasks_path, TaskFile, TaskFile())

    def _load(self, path: Path, model: type[ModelT], default: ModelT) -> ModelT:
        if not path.exists():
            return default
        try:
            return model.model_validate_json(path.read_bytes())
        except Exception:
            backup = path.with_name(path.name + ".broken")
            try:
                os.replace(path, backup)
            except OSError:
                pass
            logger.exception("读取 %s 失败，已备份为 %s 并使用默认值", path.name, backup.name)
            return default

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fp:
                fp.write(data)
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def save_state(self) -> None:
        self._write(self.state_path, self.state.model_dump_json(indent=2).encode("utf-8"))

    def save_tasks(self) -> None:
        self._write(self.tasks_path, self.tasks_file.model_dump_json(indent=2).encode("utf-8"))
