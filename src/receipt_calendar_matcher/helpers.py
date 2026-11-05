from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

from .models import CalendarEvent


def run_ocr(helper_path: Path, receipt_path: Path) -> tuple[str, float]:
    result = subprocess.run(
        [str(helper_path), str(receipt_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    return payload.get("text", ""), float(payload.get("average_confidence", 0))


def fetch_calendar_events(helper_path: Path, day) -> list[CalendarEvent]:
    result = subprocess.run(
        [str(helper_path), day.isoformat()],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    return [
        CalendarEvent(
            id=item.get("id", ""),
            title=item.get("title", ""),
            location=item.get("location", ""),
            notes=item.get("notes", ""),
            start=datetime.fromisoformat(item["start"].replace("Z", "+00:00")),
            end=datetime.fromisoformat(item["end"].replace("Z", "+00:00")),
            calendar=item.get("calendar", ""),
        )
        for item in payload
    ]
