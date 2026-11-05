"""Durable review overrides; the workbook is an editable view, not the database."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

from .xlsx_reader import read_workbook
from .xlsx_writer import Formula, SheetSpec, write_workbook

DECISIONS = ["Undecided", "Claim", "Personal", "Duplicate", "Hold"]
EDITABLE = {"Uploaded", "Date", "Merchant", "Class", "Description", "Currency", "Total", "Tax", "Net",
            "Calendar Match", "Decision", "Note", "USD Rate"}
REVIEW_SHEETS = {"Dext_Ready", "Needs_Review", "Dext Update", "FX_Rates"}


def _encode(value):
    if isinstance(value, Formula):
        return {"formula": value.text}
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    return value


def _decode(value):
    if isinstance(value, dict):
        if set(value) == {"formula"}:
            return Formula(value["formula"])
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def _atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(_encode(data), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


@contextmanager
def review_session(output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.is_symlink():
        raise ValueError("Refusing to overwrite a symlink workbook")
    if output.with_name("~$" + output.name).exists():
        raise ValueError("Workbook is open in Excel; save and close it before regenerating")
    with output.with_suffix(".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        state = ReviewState(output)
        state.ingest()
        yield state


class ReviewState:
    def __init__(self, output: Path):
        self.output = output
        self.path = output.with_suffix(".review.json")
        self.pending = output.with_suffix(".pending.json")
        if self.pending.exists():
            pending = _decode(json.loads(self.pending.read_text()))
            current = _digest(output)
            if current == pending["new_hash"]:
                _atomic_json(self.path, pending["state"])
            elif current != pending["old_hash"]:
                raise ValueError("Interrupted export and workbook changed; keep files and recover manually")
            self.pending.unlink()
        self.data = (_decode(json.loads(self.path.read_text())) if self.path.exists()
                     else {"version": 1, "overrides": {}, "exported": {}, "events": []})
        if self.data.get("version") != 1:
            raise ValueError("Unsupported review state version")
        self.original_hash = _digest(output)
        self.warnings = []

    def ingest(self) -> None:
        if not self.output.exists():
            return
        if not self.data["exported"]:
            raise ValueError("Existing workbook has no review state; use --import-review with a new output")
        seen = set()
        observed = {}
        for name, rows in read_workbook(self.output).items():
            if name not in REVIEW_SHEETS:
                continue
            for row in rows:
                record_id = row.get("Record ID")
                if not record_id:
                    if row.get("Receipt") or row.get("Date") or (name == "FX_Rates" and row.get("Currency")):
                        raise ValueError("Missing Record ID on a data row; restore its identity before regenerating")
                    continue
                if record_id in seen or record_id not in self.data["exported"]:
                    raise ValueError("Duplicate or unknown Record ID; restore IDs before regenerating")
                seen.add(record_id)
                previous = self.data["exported"][record_id]
                last_observed = self.data.get("observed_workbook", {}).get(record_id, previous)
                observed[record_id] = row
                for field in EDITABLE & row.keys() & previous.keys():
                    if name == "FX_Rates" and field == "Currency":
                        if row[field] != previous[field]:
                            raise ValueError("FX currency identity cannot be edited; change USD Rate instead")
                        continue
                    if row[field] != last_observed.get(field, previous[field]):
                        self.set(record_id, field, row[field], "workbook")
        missing = set(self.data["exported"]) - seen
        if missing:
            self.warnings.append(f"{len(missing)} rows removed from the view; deletion is not an exclusion decision.")
        self.data["observed_workbook"] = observed

    def set(self, record_id: str, field: str, value, source: str = "explicit") -> None:
        if field not in EDITABLE:
            raise ValueError(f"Not an editable field: {field}")
        if field == "Decision" and value not in DECISIONS:
            raise ValueError(f"Decision must be one of {DECISIONS}")
        if field == "Uploaded" and value not in {"☐", "☑", ""}:
            raise ValueError("Uploaded must be ☐ or ☑")
        overrides = self.data["overrides"].get(record_id, {})
        if field in overrides and overrides[field] == value:
            return
        before = overrides.get(field, self.data["exported"].get(record_id, {}).get(field))
        self.data["overrides"].setdefault(record_id, {})[field] = value
        self.data["events"].append({"at": datetime.now(timezone.utc).isoformat(), "id": record_id,
                                    "field": field, "value": value, "before": before,
                                    "event_id": uuid.uuid4().hex, "source": source})

    def apply(self, record_id: str, row: dict) -> dict:
        return {**row, **{k: v for k, v in self.data["overrides"].get(record_id, {}).items() if k in row}}

    def import_legacy(self, path: Path, sheets: list[SheetSpec]) -> list[SheetSpec]:
        if self.data.get("legacy_import"):
            raise ValueError("Legacy feedback already imported; omit --import-review on subsequent runs")
        legacy = read_workbook(path)
        unmatched = []
        imported = 0
        for sheet in sheets:
            if sheet.name not in REVIEW_SHEETS:
                continue
            records = [dict(zip(sheet.headers, row)) for row in sheet.rows if row]
            def key(row):
                if sheet.name == "FX_Rates":
                    return (str(row.get("Currency", "")),)
                if sheet.name == "Dext Update":
                    return tuple(str(row.get(k, "")) for k in ("Card Source", "Date", "Merchant"))
                return (str(row.get("Receipt", "")),)
            by_key = {}
            for row in records:
                if row.get("Record ID"):
                    by_key.setdefault(key(row), []).append(row)
            old_rows = legacy.get(sheet.name, [])
            counts = {}
            for row in old_rows:
                counts[key(row)] = counts.get(key(row), 0) + 1
            for old in old_rows:
                if sheet.name == "Dext Update" and (not old.get("Date") or str(old.get("Uploaded", "")).startswith("Checked")):
                    continue  # summary rows
                if sheet.name != "Dext Update" and not any(key(old)):
                    continue
                candidates = by_key.get(key(old), [])
                if len(candidates) != 1 or counts[key(old)] != 1:
                    unmatched.append([sheet.name, json.dumps(_encode(old), ensure_ascii=False), "No unique identity; review manually"])
                    continue
                target = candidates[0]
                for field in EDITABLE & old.keys() & target.keys():
                    if old[field] != target[field]:
                        self.set(target["Record ID"], field, old[field], "legacy workbook")
                imported += 1
        self.data["legacy_import"] = {"file": str(path), "sha256": _digest(path), "mapped": imported,
                                      "unmatched": unmatched}
        self.warnings.append(f"Legacy import: {imported} mapped rows, {len(unmatched)} unmapped rows. Deleted rows were not inferred as exclusions.")
        return sheets

    def publish(self, sheets: list[SheetSpec]) -> None:
        exported = {}
        for sheet in sheets:
            if sheet.name not in REVIEW_SHEETS:
                continue
            for index, values in enumerate(sheet.rows):
                row = dict(zip(sheet.headers, values))
                record_id = row.get("Record ID")
                if not record_id:
                    continue
                if record_id in exported:
                    raise ValueError("Duplicate identity; export aborted to preserve existing review")
                row = self.apply(record_id, row)
                sheet.rows[index] = [row.get(k, "") for k in sheet.headers]
                exported[record_id] = row
        absent = [[record_id, json.dumps(_encode(values), ensure_ascii=False), "Input absent; saved decisions retained"]
                  for record_id, values in self.data["overrides"].items() if record_id not in exported]
        if absent:
            sheets.append(SheetSpec("Saved_Reviews", ["Record ID", "Saved Values", "Reason"], absent))
        legacy_unmatched = self.data.get("legacy_import", {}).get("unmatched", [])
        if legacy_unmatched:
            sheets.append(SheetSpec("Legacy_Unmatched", ["Sheet", "Original Values", "Reason"], legacy_unmatched))
        sheets.append(SheetSpec("Review_Guide", ["Topic", "Instructions"], [
            ["Decisions", "Edit Decision: Undecided / Claim / Personal / Duplicate / Hold. Applies to this record only."],
            ["Preservation", "Uploaded, classification, amounts, notes and FX edits are retained on regeneration."],
            ["Deleting rows", "Use Decision instead. Deleted rows return; source receipts are never deleted."],
            ["Record ID", "Hidden identity column: do not edit. Original card values remain in Card_Compare."],
            ["Uploaded", "A user-maintained checkbox, not proof of Dext receipt or company reimbursement."],
            ["Originals", "All receipt originals remain in place, including personal/excluded items for your tax accountant."],
            *[["Notice", warning] for warning in self.warnings],
        ]))
        self.data["exported"] = exported
        self.data["observed_workbook"] = exported
        # Stage both artifacts. The journal repairs a crash between workbook and state replacement.
        temporary = self.output.with_suffix(".new.xlsx")
        write_workbook(temporary, sheets)
        if _digest(self.output) != self.original_hash:
            temporary.unlink()
            raise ValueError("Workbook changed during processing; save and retry. Your edits were not overwritten.")
        if self.output.exists():
            backup = self.output.parent / ".history"
            backup.mkdir(exist_ok=True)
            suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            shutil.copy2(self.output, backup / f"{self.output.stem}-{suffix}.xlsx")
            if self.path.exists():
                shutil.copy2(self.path, backup / f"{self.output.stem}-{suffix}.review.json")
        _atomic_json(self.pending, {"old_hash": self.original_hash, "new_hash": _digest(temporary), "state": self.data})
        os.replace(temporary, self.output)
        _atomic_json(self.path, self.data)
        self.pending.unlink()

    def save(self) -> None:
        _atomic_json(self.path, self.data)
