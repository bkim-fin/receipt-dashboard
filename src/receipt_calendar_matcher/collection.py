"""Local monthly collection database with immutable sources and idempotent imports."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from .card_compare import CardTransaction, transaction_id
from .card_import import ImportIssue, PARSER_VERSION, parse_statement

RECEIPT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".pdf", ".txt"}
STATEMENT_EXTENSIONS = {".xlsx", ".xls", ".csv", ".html", ".htm", ".pdf"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS assets(
 sha256 TEXT PRIMARY KEY, kind TEXT NOT NULL, original_name TEXT NOT NULL,
 archive_path TEXT NOT NULL, byte_size INTEGER NOT NULL, first_seen TEXT NOT NULL,
 status TEXT NOT NULL, error_code TEXT, detail TEXT, parser_version TEXT);
CREATE TABLE IF NOT EXISTS origins(
 sha256 TEXT NOT NULL REFERENCES assets(sha256), origin_key TEXT NOT NULL,
 origin_type TEXT NOT NULL, folder_month TEXT, last_seen TEXT NOT NULL,
 PRIMARY KEY(sha256,origin_key));
CREATE TABLE IF NOT EXISTS transactions(
 id TEXT PRIMARY KEY, legacy_id TEXT NOT NULL, issuer TEXT NOT NULL,
 source TEXT NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL,
 merchant TEXT NOT NULL, amount TEXT NOT NULL, currency TEXT NOT NULL,
 status TEXT NOT NULL, approval_no TEXT NOT NULL, account_hash TEXT NOT NULL,
 quality TEXT NOT NULL, record_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transaction_sources(
 transaction_id TEXT NOT NULL REFERENCES transactions(id), sha256 TEXT NOT NULL REFERENCES assets(sha256),
 row_number INTEGER NOT NULL, PRIMARY KEY(transaction_id,sha256,row_number));
CREATE TABLE IF NOT EXISTS emails(
 gmail_id TEXT PRIMARY KEY, raw_sha256 TEXT NOT NULL REFERENCES assets(sha256),
 account TEXT NOT NULL, sender TEXT NOT NULL, subject TEXT NOT NULL, received_date TEXT,
 status TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mail_parts(
 gmail_id TEXT NOT NULL REFERENCES emails(gmail_id), part_number INTEGER NOT NULL,
 sha256 TEXT NOT NULL REFERENCES assets(sha256), PRIMARY KEY(gmail_id,part_number));
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
 status TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channels(
 name TEXT PRIMARY KEY, checked_at TEXT, status TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS txn_month ON transactions(date,issuer);
CREATE INDEX IF NOT EXISTS receipt_month ON origins(folder_month);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(payload: bytes):
    return hashlib.sha256(payload).hexdigest()


def atomic_json(path: Path, payload):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.flush(); os.fsync(handle.fileno())
    os.replace(temporary, path)


class Collection:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.data = self.root / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        if self.data.resolve().parent != self.root:
            raise ValueError("Data directory must stay inside the working copy")
        self.path = self.data / "collection.sqlite3"
        if self.path.is_symlink(): raise ValueError("Database symlink is not allowed")
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in {0, 1}: raise ValueError("Unsupported database version")
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA user_version=1")
        self.db.commit()

    def close(self):
        self.db.close()

    def asset(self, payload: bytes, filename: str, kind: str, origin: str,
              origin_type="file", month=None):
        sha = digest(payload)
        suffix = Path(filename).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix): suffix = ".bin"
        existing = self.db.execute('SELECT archive_path FROM assets WHERE sha256=?',(sha,)).fetchone()
        saved = self.root / existing['archive_path'] if existing else self.root / "archive" / sha[:2] / (sha + suffix)
        if saved.is_symlink(): raise ValueError('Archive symlink is not allowed')
        saved.parent.mkdir(parents=True, exist_ok=True)
        if not any(saved.resolve().is_relative_to(self.root / folder) for folder in ("archive", "tax_handoff")):
            raise ValueError("Archive path escaped working folder")
        if saved.exists():
            if digest(saved.read_bytes()) != sha:
                raise ValueError("Archive hash mismatch; original copy must not be overwritten")
        else:
            if existing and Path(existing['archive_path']).parts[0]=='tax_handoff': raise ValueError('Final handoff receipt is missing; do not silently recreate it')
            temp = saved.with_name(saved.name + "." + uuid.uuid4().hex + ".tmp")
            with temp.open("xb") as handle:
                handle.write(payload); handle.flush(); os.fsync(handle.fileno())
            try: os.link(temp, saved)
            except FileExistsError:
                if digest(saved.read_bytes()) != sha: raise ValueError("Archive collision")
            finally: temp.unlink()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO assets VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)",
                            (sha, kind, filename, str(saved.relative_to(self.root)), len(payload), now(), "received"))
            self.db.execute("INSERT INTO origins VALUES(?,?,?,?,?) ON CONFLICT(sha256,origin_key) DO UPDATE SET last_seen=excluded.last_seen",
                            (sha, origin, origin_type, month, now()))
        return sha

    def mark(self, sha, status, code=None, detail=None):
        with self.db:
            self.db.execute("UPDATE assets SET status=?,error_code=?,detail=?,parser_version=? WHERE sha256=?",
                            (status, code, detail, PARSER_VERSION, sha))

    def import_statement(self, path: Path, issuer: str, month=None, origin=None, origin_type="file"):
        payload = path.read_bytes()
        sha = self.asset(payload, path.name, "statement", origin or str(path.resolve()), origin_type, month)
        record = self.db.execute("SELECT * FROM assets WHERE sha256=?", (sha,)).fetchone()
        if record["status"] == "imported" and record["parser_version"] == PARSER_VERSION:
            return {"sha256": sha, "status": "already_imported", "new_transactions": 0}
        try:
            rows = parse_statement(self.root / record["archive_path"], issuer)
            added = 0
            # Every validated row commits together; failures never leave a half-imported statement.
            with self.db:
                for row in rows:
                    txn = row.transaction
                    legacy = transaction_id(txn)
                    account = digest(row.account.encode()) if row.account else "unknown"
                    quality = "verified_fields" if txn.approval_no else "missing_approval"
                    # Approval + account + full immutable charge identity deduplicates overlapping statements.
                    # No approval => retain distinct source rows, do not guess they are duplicates.
                    key = digest((legacy + account).encode()) if txn.approval_no else digest((sha + ":" + str(row.row_number)).encode())
                    record_json = json.dumps(asdict(txn), ensure_ascii=False, sort_keys=True)
                    existing = self.db.execute("SELECT record_json FROM transactions WHERE id=?", (key,)).fetchone()
                    if existing and existing[0] != record_json:
                        raise ImportIssue("identity_conflict", "Existing approval has different details; both source files preserved")
                    cursor = self.db.execute("INSERT OR IGNORE INTO transactions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (key, legacy, issuer, txn.source, txn.date, txn.time, txn.merchant, row.amount_text,
                         txn.currency, txn.status, txn.approval_no, account, quality, record_json))
                    added += cursor.rowcount
                    self.db.execute("INSERT OR IGNORE INTO transaction_sources VALUES(?,?,?)", (key, sha, row.row_number))
                self.db.execute("UPDATE assets SET status='imported',error_code=NULL,detail=?,parser_version=? WHERE sha256=?",
                                (f"{len(rows)} validated rows", PARSER_VERSION, sha))
            return {"sha256": sha, "status": "imported", "rows": len(rows), "new_transactions": added}
        except ImportIssue as error:
            self.mark(sha, "needs_attention", error.code, str(error))
            return {"sha256": sha, "status": "needs_attention", "error": error.code, "new_transactions": 0}

    def ingest_mail(self, raw: bytes, gmail_id: str, account=None, retry=False):
        expected_account = os.environ.get("RECEIPT_GMAIL_ACCOUNT", "").strip()
        if not expected_account: raise ValueError("Set RECEIPT_GMAIL_ACCOUNT before importing mail")
        account = account or expected_account
        if account != expected_account: raise ValueError("Unexpected Gmail account")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", gmail_id): raise ValueError("Invalid Gmail message ID")
        existing = self.db.execute("SELECT * FROM emails WHERE gmail_id=?", (gmail_id,)).fetchone()
        if existing and existing["raw_sha256"] != digest(raw):
            raise ValueError("Same Gmail ID returned different original bytes")
        if existing and not retry and existing["status"] in {"imported", "ignored_notice", "needs_attention"}:
            return {"gmail_id": gmail_id, "status": "already_recorded", "previous_status": existing["status"]}
        message = BytesParser(policy=policy.default).parsebytes(raw)
        sha = self.asset(raw, gmail_id + ".eml", "email", "gmail:" + account + ":" + gmail_id, "gmail")
        sender = parseaddr(str(message.get("From", "")))[1].casefold()
        subject = str(message.get("Subject", ""))
        auth = str(message.get("Authentication-Results", ""))
        recipients = " ".join(str(message.get(key, "")) for key in ["Delivered-To", "To", "X-Original-To"]).casefold()
        trusted = (sender.endswith("@samsungcard.com") or sender.endswith("@samsungcard.co.kr")) and account in recipients
        trusted = trusted and "mx.google.com" in auth and bool(re.search(r"dmarc=pass.*?header\.from=samsungcard\.(?:com|co\.kr)", auth, re.S))
        is_statement = bool(re.search(r"이용\s*내역|이용대금|명세서|카드이용", subject))
        status = "processing" if trusted and is_statement else "ignored_notice" if trusted else "needs_attention"
        detail = "Statement attachments pending" if status == "processing" else "Not a card statement" if trusted else "Verify sender/account authentication"
        with self.db:
            self.db.execute("INSERT INTO emails VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(gmail_id) DO UPDATE SET status=excluded.status,detail=excluded.detail",
                            (gmail_id, sha, account, sender, subject, str(message.get("Date", "")), status, detail))
        if status != "processing":
            self.mark(sha, status, None if trusted else "verify_sender", detail)
            return {"gmail_id": gmail_id, "status": status, "new_transactions": 0}
        parts = []
        for index, part in enumerate(message.walk()):
            filename = part.get_filename()
            if not filename or part.get_content_disposition() == "inline": continue
            payload = part.get_payload(decode=True)
            if not payload: continue
            part_sha = self.asset(payload, filename, "statement", f"gmail:{gmail_id}:part:{index}", "gmail_attachment")
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO mail_parts VALUES(?,?,?)", (gmail_id, index, part_sha))
            saved = self.db.execute("SELECT archive_path FROM assets WHERE sha256=?", (part_sha,)).fetchone()[0]
            parts.append(self.import_statement(self.root / saved, "samsung", origin=f"gmail:{gmail_id}:part:{index}", origin_type="gmail_attachment"))
        if not parts:
            # Preserve message body as a derived copy for deterministic HTML-table parsing, never execute it.
            body = message.get_body(preferencelist=("html",))
            if body:
                payload = body.get_payload(decode=True) or b""
                body_sha = self.asset(payload, "message-body.html", "statement", f"gmail:{gmail_id}:body", "gmail_body")
                with self.db: self.db.execute("INSERT OR IGNORE INTO mail_parts VALUES(?,?,?)", (gmail_id, -1, body_sha))
                saved = self.db.execute("SELECT archive_path FROM assets WHERE sha256=?", (body_sha,)).fetchone()[0]
                parts.append(self.import_statement(self.root / saved, "samsung", origin=f"gmail:{gmail_id}:body", origin_type="gmail_body"))
        status = "imported" if parts and all(p["status"] in {"imported", "already_imported"} for p in parts) else "needs_attention"
        with self.db:
            self.db.execute("UPDATE emails SET status=?,detail=? WHERE gmail_id=?", (status, json.dumps(parts), gmail_id))
        self.mark(sha, status, None if status == "imported" else "statement_not_fully_parsed", "Original message and available attachments preserved")
        return {"gmail_id": gmail_id, "status": status, "new_transactions": sum(p.get("new_transactions", 0) for p in parts), "parts": parts}

    def scan(self, config):
        run_id = uuid.uuid4().hex
        with self.db: self.db.execute("INSERT INTO runs VALUES(?,?,?,NULL,?,?)", (run_id, "local_scan", now(), "running", "{}"))
        scanned = imported = deferred = 0
        issues = []
        drive = config.archive_root_folder.parent
        roots = []
        if drive.is_dir():
            roots.extend((child, child.name.replace("_", "-")) for child in drive.iterdir()
                         if child.is_dir() and re.fullmatch(r"20\d{2}[-_](0[1-9]|1[0-2])", child.name))
        else:
            issues.append({"file": str(drive), "code": "input_root_missing"})
        for configured in getattr(config, "data", {}).get("additional_receipt_months", []):
            folder = Path(configured).expanduser()
            if not folder.is_dir() or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", folder.name):
                issues.append({"file": str(folder), "code": "invalid_month_folder"})
                continue
            if (folder, folder.name) not in roots:
                roots.append((folder, folder.name))
        if config.receipt_drop_folder.is_dir():
            roots.append((config.receipt_drop_folder, None))
        else:
            issues.append({"file": str(config.receipt_drop_folder), "code": "receipt_drop_missing"})
        # The upload inbox is a folder boundary, not a filename guess about the card issuer.
        for issuer in ["samsung", "kb", "shinhan"]:
            folder = self.root / "inbox" / issuer
            folder.mkdir(parents=True, exist_ok=True)
            roots.append((folder, None))
        try:
            from .mobile_inbox import scan as scan_mobile
            mobile=scan_mobile(self)
            scanned+=mobile['scanned'];deferred+=mobile['deferred'];issues.extend(mobile['issues'])
            for folder, month in roots:
                for path in sorted(folder.rglob("*")):
                    if not path.is_file() or path.is_symlink() or path.name.startswith((".", "~$")): continue
                    relative = path.relative_to(folder)
                    file_month = month or next((p.replace("_", "-") for p in relative.parts[:-1]
                                               if re.fullmatch(r"20\d{2}[-_](0[1-9]|1[0-2])", p)), None)
                    if any(part.startswith(".") for part in relative.parts): continue
                    if path.name.startswith("dext_reimbursement_workbook_"): continue
                    suffix = path.suffix.lower()
                    is_inbox = folder.parent == self.root / "inbox"
                    is_card = "카드내역" in path.parts or is_inbox
                    if is_card and suffix in STATEMENT_EXTENSIONS:
                        issuer = folder.name if is_inbox else "kb" if suffix == ".xls" else "samsung"
                        before = path.stat()
                        if (datetime.now().timestamp() - before.st_mtime) < 5:
                            deferred += 1
                            continue  # let a newly downloaded file settle; next scan will include it
                        outcome = self.import_statement(path, issuer, file_month)
                        imported += outcome.get("new_transactions", 0)
                        if outcome["status"] == "needs_attention": issues.append({"file": str(path), "code": outcome["error"]})
                        scanned += 1
                    elif not is_card and suffix in RECEIPT_EXTENSIONS:
                        before = path.stat(); payload = path.read_bytes(); after = path.stat()
                        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                            issues.append({"file": str(path), "code": "file_changing"}); continue
                        sha = self.asset(payload, path.name, "receipt", str(path.resolve()), month=file_month)
                        self.mark(sha, "inventoried", detail="Folder month is an observation, not proof of complete collection")
                        scanned += 1
            status = "needs_attention" if issues else "success"
            result = {"scanned_files": scanned, "new_transactions": imported, "deferred_files": deferred, "issues": issues}
            with self.db: self.db.execute("UPDATE runs SET finished_at=?,status=?,details=? WHERE id=?", (now(), status, json.dumps(result, ensure_ascii=False), run_id))
            return result
        except Exception as error:
            with self.db: self.db.execute("UPDATE runs SET finished_at=?,status='failed',details=? WHERE id=?", (now(), type(error).__name__, run_id))
            raise

    def channel(self, name, status, detail):
        with self.db:
            self.db.execute("INSERT INTO channels VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET checked_at=excluded.checked_at,status=excluded.status,detail=excluded.detail",
                            (name, now(), status, detail))

    def transactions_for_month(self, month):
        rows = self.db.execute("SELECT * FROM transactions WHERE substr(date,1,7)=? ORDER BY date,time,id", (month,)).fetchall()
        legacy_ids = [r["legacy_id"] for r in rows]
        if len(legacy_ids) != len(set(legacy_ids)):
            raise ValueError("Ambiguous duplicate card identities; review sources before exporting workbook")
        return [CardTransaction(r["source"], r["date"], r["time"], r["merchant"], float(r["amount"]), r["currency"], r["status"], r["approval_no"]) for r in rows]

    def snapshot(self):
        from zoneinfo import ZoneInfo
        months = {r[0] for r in self.db.execute("SELECT DISTINCT substr(date,1,7) FROM transactions")}
        months |= {r[0] for r in self.db.execute("SELECT DISTINCT folder_month FROM origins WHERE folder_month IS NOT NULL")}
        months.add(datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m"))
        summary = []
        for month in sorted(months):
            receipt_count = self.db.execute("SELECT count(DISTINCT a.sha256) FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' AND o.folder_month=?", (month,)).fetchone()[0]
            card_counts = {r[0]: r[1] for r in self.db.execute("SELECT issuer,count(*) FROM transactions WHERE substr(date,1,7)=? GROUP BY issuer", (month,))}
            totals = {}
            from decimal import Decimal
            for row in self.db.execute("SELECT currency,amount FROM transactions WHERE substr(date,1,7)=?", (month,)):
                totals[row[0]] = totals.get(row[0], Decimal(0)) + Decimal(row[1])
            summary.append({"month": month, "unique_receipts": receipt_count,
                            "card_transactions": {"samsung": card_counts.get("samsung"), "kb": card_counts.get("kb"), "shinhan": card_counts.get("shinhan")},
                            "raw_card_totals_by_currency": {k: str(v) for k,v in totals.items()},
                            "collection_status": "needs_user_confirmation", "complete": None})
        data = {"updated_at": now(), "months": summary,
                "unassigned_receipts": self.db.execute("SELECT count(DISTINCT a.sha256) FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' AND o.folder_month IS NULL").fetchone()[0],
                "duplicate_card_candidates": [dict(r) for r in self.db.execute("SELECT legacy_id,count(*) AS count FROM transactions GROUP BY legacy_id HAVING count(*)>1")],
                "channels": [dict(r) for r in self.db.execute("SELECT * FROM channels ORDER BY name")],
                "pending_sources": [dict(r) for r in self.db.execute("SELECT sha256,kind,original_name,status,error_code,detail FROM assets WHERE status IN ('received','needs_attention')")],
                "recent_runs": [dict(r) for r in self.db.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 10")],
                "email_statuses": {r[0]: r[1] for r in self.db.execute("SELECT status,count(*) FROM emails GROUP BY status")}}
        atomic_json(self.data / "collection_status.json", data)
        return data

    def backup(self):
        from .collection_backup import backup
        return backup(self)
