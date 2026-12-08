"""应用私有文件存储：随机存储键、固定根目录、路径不可由客户端构造。"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

_STORAGE_KEY_RE = re.compile(r"^[0-9a-f]{32}\.pdf$")


class Storage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def ensure_ready(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def new_key(self) -> str:
        return f"{uuid.uuid4().hex}.pdf"

    def path_for(self, key: str) -> Path:
        if not _STORAGE_KEY_RE.fullmatch(key):
            raise ValueError("invalid storage key")
        return self.root / key

    def save(self, key: str, data: bytes) -> None:
        self.ensure_ready()
        target = self.path_for(key)
        tmp = target.with_suffix(".tmp")
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)

    def read(self, key: str) -> bytes:
        return self.path_for(key).read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self.path_for(key).is_file()
        except ValueError:
            return False

    def delete(self, key: str) -> None:
        try:
            self.path_for(key).unlink(missing_ok=True)
        except ValueError:
            return
