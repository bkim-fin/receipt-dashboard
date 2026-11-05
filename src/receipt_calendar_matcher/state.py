from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class ProcessedState:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, Any] = {"files": {}}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))

    def has_hash(self, file_hash: str) -> bool:
        return file_hash in self.data.get("files", {})

    def mark(self, file_hash: str, record: dict[str, Any]) -> None:
        self.data.setdefault("files", {})[file_hash] = record
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
