from __future__ import annotations

import shutil
import time
from datetime import date
from pathlib import Path


def iter_supported_files(folder: Path, extensions: list[str], recursive: bool = False) -> list[Path]:
    allowed = {extension.lower() for extension in extensions}
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(
        path for path in iterator
        if path.is_file() and path.suffix.lower() in allowed and not path.name.startswith(".")
    )


def wait_until_stable(path: Path, checks: int, interval_seconds: float) -> bool:
    previous: tuple[int, int] | None = None
    stable_count = 0
    while stable_count < checks:
        if not path.exists():
            return False
        stat = path.stat()
        current = (stat.st_size, stat.st_mtime_ns)
        if current == previous and stat.st_size > 0:
            stable_count += 1
        else:
            stable_count = 0
            previous = current
        time.sleep(interval_seconds)
    return True


def archive_file(path: Path, archive_root: Path, status: str, receipt_date: date | None) -> Path:
    if status == "Ready":
        folder = archive_root / "Processed"
    else:
        folder = archive_root / "Need_Review"
    if receipt_date:
        folder = folder / f"{receipt_date:%Y-%m}"
    folder.mkdir(parents=True, exist_ok=True)

    target = folder / path.name
    if target.exists():
        stem = path.stem
        suffix = path.suffix
        counter = 2
        while target.exists():
            target = folder / f"{stem}-{counter}{suffix}"
            counter += 1
    # Archival operations are copies only. The original is retained for tax use.
    shutil.copy2(path, target)
    return target
