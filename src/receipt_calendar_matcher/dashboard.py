"""Loopback dashboard; sources are immutable, explicit edits use the review ledger."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
from urllib.parse import parse_qs, quote, urlparse
from zoneinfo import ZoneInfo

from .collection import Collection
from .config import load_config

KST = ZoneInfo("Asia/Seoul")
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".heic"}


class Conflict(ValueError):
    pass


def validate_month(value):
    if not isinstance(value, str) or not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", value):
        raise ValueError("올바른 월을 선택해 주세요.")
    return value


def valid_date(value):
    try:
        if isinstance(value, str) and re.fullmatch(r"20\d{2}-\d{2}-\d{2}", value):
            return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        pass
    return None


def filename_date(name):
    match = re.search(r"(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)", name)
    return valid_date("-".join(match.groups())) if match else None


def hash_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Dashboard:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.path = self.root / "data/collection.sqlite3"
        if not self.path.is_file():
            raise ValueError("수집 DB가 없습니다. scripts/collect.sh scan을 먼저 실행해 주세요.")
        self.config = load_config(self.root / "config.yaml")
        self.token = secrets.token_urlsafe(32)
        self.scan_lock = threading.Lock()
        self.scan_state = {"status": "idle"}
        self.thumbnail_limit = threading.Semaphore(3)
        self.thumbnail_lock = threading.Lock()
        self.thumbnail_locks = {}
        with self.connect() as connection:
            exists = connection.execute("SELECT sql FROM sqlite_master WHERE name='dashboard_photo_checks'").fetchone()
        if not exists or "UNIQUE" in exists[0]:
            collection = Collection(self.root)
            try: collection.backup()
            finally: collection.close()
            with self.connect(write=True) as connection:
                connection.execute("BEGIN IMMEDIATE")
                if exists:
                    connection.execute("ALTER TABLE dashboard_photo_checks RENAME TO dashboard_photo_checks_old")
                connection.execute("""CREATE TABLE IF NOT EXISTS dashboard_photo_checks(
                    id INTEGER PRIMARY KEY, month TEXT NOT NULL, revision TEXT NOT NULL,
                    checked_at TEXT NOT NULL, photo_count INTEGER NOT NULL, issue_count INTEGER NOT NULL)""")
                if exists:
                    connection.execute("INSERT INTO dashboard_photo_checks SELECT * FROM dashboard_photo_checks_old")
                    connection.execute("DROP TABLE dashboard_photo_checks_old")
                connection.commit()
        from .receipt_review import ReceiptReview
        from .receipt_learning import ReceiptLearning
        from .calendar_view import CalendarView
        self.review = ReceiptReview(self)
        from .dext_learning import DextLearning
        self.dext_learning = DextLearning(self)
        self.learning = ReceiptLearning(self)
        self.calendar_view = CalendarView(self)
        from .auto_workflow import AutoWorkflow
        self.auto = AutoWorkflow(self)
        from .invoice import InvoiceBuilder
        self.invoice = InvoiceBuilder(self)
        from .settlement import Settlement
        self.settlement = Settlement(self)

    @contextmanager
    def connect(self, write=False):
        uri = self.path.as_uri() + ("?mode=rw" if write else "?mode=ro")
        connection = sqlite3.connect(uri, uri=True, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try: yield connection
        finally: connection.close()

    def review_data(self, month):
        path = self.root / "results" / month / f"dext_reimbursement_workbook_{month}.review.json"
        if not path.exists(): return {}, {}, None, None
        try:
            data = json.loads(path.read_text())
            if not isinstance(data.get("exported"), dict): raise ValueError("Invalid review state")
            return data["exported"], data.get("overrides", {}), datetime.fromtimestamp((path.with_suffix('').with_suffix('.xlsx') if path.with_suffix('').with_suffix('.xlsx').exists() else path).stat().st_mtime, timezone.utc).isoformat(), None
        except (OSError, ValueError):
            return {}, {}, None, "기존 검토 기록을 읽지 못했습니다. 원본과 검토 파일은 그대로 보존됩니다."

    def months(self):
        current = datetime.now(KST).strftime("%Y-%m")
        with self.connect() as con:
            names = {current}
            names.update(r[0] for r in con.execute("SELECT DISTINCT folder_month FROM origins WHERE folder_month IS NOT NULL"))
            names.update(r[0] for r in con.execute("SELECT DISTINCT substr(date,1,7) FROM transactions"))
            names.update(p.stem for p in (self.root/'data/auto_drafts').glob('????-??.json'))
            result = []
            for month in sorted(names, reverse=True):
                if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", month): continue
                total = con.execute("SELECT count(DISTINCT a.sha256) FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' AND o.folder_month=?", (month,)).fetchone()[0]
                result.append({"month": month, "receipts": total, "current": month == current})
        return {"current_month": current, "months": result, "csrf_token": self.token}

    def month(self, month, connection=None):
        validate_month(month)
        if connection is None:
            with self.connect() as con: return self.month(month, con)
        con = connection
        exported, overrides, review_at, review_error = self.review_data(month)
        all_states = self.review.states()
        assets = con.execute("SELECT DISTINCT a.* FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' AND o.folder_month=? ORDER BY a.first_seen DESC,a.original_name", (month,)).fetchall()
        receipts = []
        for asset in assets:
            sha = asset["sha256"]
            origins = [dict(r) for r in con.execute("SELECT origin_key,folder_month,origin_type FROM origins WHERE sha256=? ORDER BY origin_key", (sha,))]
            record = exported.get("receipt:" + sha, {})
            edits = overrides.get("receipt:" + sha, {})
            _, effective, manual = self.review.effective(sha, [o['folder_month'] for o in origins if o['folder_month']], all_states)
            if manual: edits = {**edits, 'Date':effective['Date']}
            receipt_date = valid_date(edits.get("Date", record.get("Date")))
            extracted_date = self.review.cached_date(sha)
            capture_hint = filename_date(asset["original_name"])
            if receipt_date:
                day, basis = receipt_date, "사용자가 수정한 영수증 날짜" if "Date" in edits else "영수증 날짜 · 기존 추출값"
            elif extracted_date:
                day, basis = extracted_date, "영수증 날짜 · 로컬 OCR"
                receipt_date = extracted_date
            elif capture_hint:
                day, basis = capture_hint, "파일명 날짜 · 촬영일 추정"
            else:
                day, basis = None, "날짜 미확인"
            kind = "photo" if Path(asset["original_name"]).suffix.lower() in PHOTO_TYPES else "pdf" if asset["original_name"].lower().endswith(".pdf") else "text"
            duplicate = len(origins) > 1
            mismatch = bool(day and day[:7] != month)
            path = (self.root / asset["archive_path"]).resolve()
            available = any(path.is_relative_to(self.root / folder) for folder in ("archive", "tax_handoff")) and path.is_file()
            receipts.append({"id": sha, "name": asset["original_name"], "kind": kind, "bytes": asset["byte_size"],
                "received_at": asset["first_seen"], "date": day, "date_basis": basis, "receipt_date": receipt_date,
                "capture_date_hint": capture_hint, "folder_month": month, "duplicate": duplicate,
                "origin_count": len(origins), "folder_months": sorted({o["folder_month"] for o in origins if o["folder_month"]}),
                "date_unknown": day is None, "date_unverified": "Date" not in edits, "month_mismatch": mismatch,
                "available": available, "in_workbook": bool(record), "status": record.get("Status"),
                "original_url": f"/asset/{sha}/original", "thumbnail_url": f"/asset/{sha}/thumbnail" if kind == "photo" else None})
        receipts.sort(key=lambda r: (r["date"] or "9999", r["name"]))
        cards = []
        transaction_ids = []
        for source, label in [("Samsung domestic", "삼성 국내"), ("Samsung overseas", "삼성 해외"), ("KB card", "KB"), ("Shinhan card", "신한")]:
            rows = con.execute("SELECT id,date FROM transactions WHERE source=? AND substr(date,1,7)=? ORDER BY date", (source, month)).fetchall()
            files = con.execute("SELECT count(DISTINCT s.sha256) FROM transaction_sources s JOIN transactions t ON t.id=s.transaction_id WHERE t.source=? AND substr(t.date,1,7)=?", (source, month)).fetchone()[0]
            transaction_ids.extend(r["id"] for r in rows)
            cards.append({"source": source, "label": label, "count": len(rows) if rows else None, "files": files,
                          "first_date": rows[0]["date"] if rows else None, "last_date": rows[-1]["date"] if rows else None})
        missing = []
        for record_id, row in exported.items():
            if record_id.startswith("card:") and row.get("Status") in {"Missing", "PDF Needed"}:
                missing.append({"id": record_id, "date": row.get("Date", ""), "merchant": row.get("Merchant", ""),
                                "amount": row.get("Net", ""), "currency": row.get("Currency", ""), "status": row["Status"]})
        missing.sort(key=lambda row: (row["date"], row["merchant"]))
        pending = [dict(r) for r in con.execute("SELECT a.sha256,a.original_name,a.error_code,a.detail FROM assets a WHERE a.status='needs_attention' ORDER BY a.first_seen DESC")]
        # A changing last_seen timestamp is not a material change. New evidence or dates are.
        revision = hash_json({"receipts": [{k: r[k] for k in ("id", "date", "date_basis", "folder_months", "origin_count", "available")} for r in receipts],
                              "cards": sorted(transaction_ids), "missing": missing,
                              "pending": [(p["sha256"], p["error_code"]) for p in pending], "review_error": review_error})
        history = [dict(r) for r in con.execute("SELECT checked_at,revision,photo_count,issue_count FROM dashboard_photo_checks WHERE month=? ORDER BY id DESC LIMIT 10", (month,))]
        check = history[0] if history else None
        revoked = bool(check and check["revision"].startswith("revoked:"))
        state = "unconfirmed" if revoked else "confirmed" if check and check["revision"] == revision else "changed" if check else "unconfirmed"
        counts = {"total": len(receipts), "photos": sum(r["kind"] == "photo" for r in receipts),
                  "pdf": sum(r["kind"] == "pdf" for r in receipts), "text": sum(r["kind"] == "text" for r in receipts),
                  "date_unknown": sum(r["date_unknown"] for r in receipts), "month_mismatch": sum(r["month_mismatch"] for r in receipts),
                  "duplicates": sum(r["duplicate"] for r in receipts), "unavailable": sum(not r["available"] for r in receipts),
                  "not_in_workbook": sum(not r["in_workbook"] for r in receipts)}
        calendar = {}
        for r in receipts:
            if r["kind"] == "photo" and r["date"] and r["date"].startswith(month + "-"):
                calendar.setdefault(r["date"], []).append(r["id"])
        channels = [dict(r) for r in con.execute("SELECT * FROM channels ORDER BY name")]
        last_attempt = con.execute("SELECT started_at,finished_at,status,details FROM runs WHERE kind='local_scan' ORDER BY started_at DESC LIMIT 1").fetchone()
        last_success = con.execute("SELECT finished_at FROM runs WHERE kind='local_scan' AND status='success' ORDER BY started_at DESC LIMIT 1").fetchone()
        result = {"month": month, "counts": counts, "receipts": receipts, "cards": cards, "calendar": calendar,
                "revision": revision, "photo_check": {"state": state, "checked_at": check["checked_at"] if check else None, "history": history},
                "missing_candidates": missing, "comparison_at": review_at, "review_error": review_error, "pending_sources": pending,
                "channels": channels, "last_attempt": dict(last_attempt) if last_attempt else None,
                "last_success_at": last_success[0] if last_success else None, "scan": dict(self.scan_state),
                "unassigned": con.execute("SELECT count(DISTINCT a.sha256) FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' AND o.folder_month IS NULL").fetchone()[0]}
        result['progress'] = self.progress(month, result, exported, overrides)
        result['automatic'] = self.auto.get(month)
        result['delivery'] = self.auto.delivery(month)
        result['dext_audits'] = self.dext_audits()
        from .mobile_inbox import status as mobile_status
        result['mobile_inbox'] = mobile_status(self)
        close=self.settlement.read(month)
        package=self.settlement.package(close['current']) if close.get('current') else None
        result['closeout']={'sent':bool(close.get('sent')),'final':bool(self.settlement.final(month)),
                           'package':bool(package),'cleanup':package['cleanup']['status'] if package else None,
                           'stale':bool(package and self.settlement.status(month,package['months'])['stale'])}
        return result

    def dext_audits(self):
        """Read dated external confirmations without changing ledgers or delivery state."""
        records = []
        for source in sorted((self.root / 'data').glob('dext-reconciliation-*.json'), reverse=True):
            try:
                record = json.loads(source.read_text(encoding='utf-8'))
                if not isinstance(record, dict) or record.get('version') != 1:
                    raise ValueError('Unsupported reconciliation record')
                if not valid_date(record.get('evidence_date')):
                    raise ValueError('Missing evidence date')
                records.append(record)
            except (OSError, ValueError, TypeError):
                records.append({'error': 'Dext 확인 기록을 읽지 못했습니다. 기존 원본과 판단은 변경하지 않았습니다.'})
        return records

    def progress(self, month, data, exported, overrides):
        receipts=data['receipts']; total=len(receipts)
        registered=sum(r['in_workbook'] for r in receipts)
        needs_review=sum(r['in_workbook'] and r.get('status') not in {'Ready','Confirmed'} for r in receipts)
        name_ids={}
        for r in receipts:name_ids.setdefault(r['name'],[]).append(r['id'])
        reviewed=set();uploaded=set()
        for record_id,raw in exported.items():
            row={**raw,**overrides.get(record_id,{})}
            ids=[record_id[8:]] if record_id.startswith('receipt:') else name_ids.get(row.get('Matched Receipt'),[])
            if len(ids)!=1 or ids[0] not in {r['id'] for r in receipts}:continue
            if row.get('Decision') in {'Claim','Personal','Duplicate','Hold'}:reviewed.add(ids[0])
            if row.get('Uploaded')=='☑':uploaded.add(ids[0])
        uber=[r for r in receipts if 'uber' in (r['name']+' '+str(exported.get('receipt:'+r['id'],{}).get('Description',''))).lower() or '우버' in r['name']]
        comparison=self.review.result(month)['result']
        fresh=bool(comparison and not comparison['stale'])
        missing=sum(r['Compare Status'] in {'Missing','PDF Needed'} for r in comparison['rows']) if comparison else None
        stages=[
            {'title':'영수증 수집','state':'진행 중' if self.scan_state['status']=='running' else '자료 있음' if total else '대기',
             'detail':f'{total}개 보관 · 사진 {data["counts"]["photos"]}장','note':'월 전체 완비 여부는 사진을 확인해 주세요.','target':'photos'},
            {'title':'우버 정리','state':'일부 식별' if uber else '확인 필요','detail':f'PDF {sum(r["kind"]=="pdf" for r in uber)}개 · 텍스트 {sum(r["kind"]=="text" for r in uber)}개',
             'note':'파일명·기존 작업표로 식별한 자료입니다. Aside 전체 수신 완료는 미확인입니다.','target':'photos'},
            {'title':'카드내역 정리','state':'자료 있음' if any(c['count'] is not None for c in data['cards']) else '대기',
             'detail':f'{sum(c["count"] or 0 for c in data["cards"])}건 · {sum(c["count"] is not None for c in data["cards"])}/4종',
             'note':'삼성 국내·해외·KB·신한 수집 기준. 한 달치 완비를 뜻하지 않습니다.','target':'collection'},
            {'title':'내역 대조','state':'진행 중' if self.review.job.get('status')=='running' and self.review.job.get('month')==month else '재대조 필요' if comparison and not fresh else '일부 확인 필요' if fresh and comparison['incomplete'] else '대조됨' if fresh else '대기',
             'detail':f'{len(comparison["rows"])}건 비교' if comparison else '최신 대조 실행 전','note':'수정 날짜·금액과 카드 원자료의 일대일 후보를 비교합니다.','target':'reconcile-section'},
            {'title':'부족한 영수증','state':'후보 확인' if fresh and missing else '대조 결과 확인' if fresh else '대조 대기',
             'detail':f'누락/PDF 후보 {missing}건' if fresh else '최신 후보 미확정','note':'후보 추림과 실제 영수증을 추가로 찾은 상태는 다릅니다. 추가 수집 완료는 미확인입니다.','target':'reconcile-section'},
            {'title':'Dext 검토','state':'등록됨' if registered else '대기','detail':f'{registered}/{total}개 작업표 등록',
             'note':'작업표 등록·명시적 판단·업로드 체크를 아래에서 구분합니다.','target':'coverage'}]
        current='영수증 수집' if not total else '카드내역 정리' if not any(c['count'] for c in data['cards']) else '내역 대조' if not fresh or comparison['incomplete'] else '부족한 영수증' if missing else 'Dext 검토'
        if self.review.job.get('status')=='running' and self.review.job.get('month')==month:current='내역 대조'
        delivery=self.auto.delivery(month)
        if delivery['dext_complete']:
            stages[-1].update(state='완료 확인',note='사용자가 해당 자료의 Dext 완료를 확인했습니다.')
            current='Invoice 작성'
        invoice_done=delivery['invoice_current'] and delivery['invoice']['status']=='complete'
        stages.append({'title':'Invoice 작성','state':'작성 완료' if invoice_done else '작성 가능' if delivery['dext_complete'] else 'Dext 완료 대기',
            'detail':'작성 파일 기록됨' if invoice_done else '청구서 작성 · 파일/링크 기록',
            'note':'Dext 완료를 확인한 뒤 Invoice 작성 상태를 기록합니다.','target':'invoice-section'})
        if delivery.get('prior_invoice_sent'):
            stages[-1].update(state='기존 발송 기록',detail='사용자가 발송 기록 확인',note='기존 Invoice 확인 후 중복 신규 작성을 차단합니다.')
        settlement=self.settlement.read(month)
        package=self.settlement.package(settlement['current']) if settlement.get('current') else None
        stale=bool(package and self.settlement.status(month,package['months'])['stale'])
        cleaned=bool(package and not stale and package['cleanup']['status']=='complete')
        stages.append({'title':'정산 완료','state':'자료 변경 · 재확인' if stale else '정리 완료' if cleaned else '전달 폴더 작성됨' if package else '폴더 작성 대기' if settlement.get('sent') else '발송 확인 대기',
            'detail':f'{len(package["rows"])}개 영수증 · 파일 대조표' if package else '발송 확인 → 세무용 폴더 → 검증 → 정리',
            'note':'검증한 사본을 보존하고 정리 버튼에서 선택한 중복 원본만 휴지통으로 이동합니다.','target':'settlement-section'})
        if settlement.get('sent'):current='정산 완료'
        return {'current':current,'stages':stages,'total':total,'registered':registered,'needs_review':needs_review,'reviewed':len(reviewed),'uploaded':len(uploaded),
                'registration_percent':round(registered/total*100,1) if total else None,
                'review_percent':round(len(reviewed)/total*100,1) if total else None,
                'upload_percent':round(len(uploaded)/total*100,1) if total else None,
                'basis':'해시로 중복 제거한 증빙 파일 수 기준. PDF와 텍스트는 각각 1개. 명시적 판단과 업로드 체크는 기존 작업표에서 유일하게 연결된 영수증만 집계.'}

    def confirm_photos(self, month, revision):
        validate_month(month)
        with self.connect(write=True) as con:
            con.execute("BEGIN IMMEDIATE")
            data = self.month(month, con)
            if data["revision"] != revision: raise Conflict("새 자료가 들어왔습니다. 목록을 다시 확인해 주세요.")
            if not data["counts"]["photos"]: raise ValueError("확인할 사진이 없습니다.")
            if data["counts"]["unavailable"]: raise ValueError("열 수 없는 보관 자료가 있습니다. 먼저 수집 상태를 확인해 주세요.")
            for receipt in data["receipts"]:
                self.asset_path(receipt["id"])
            # A repeated click is idempotent; returning to an older revision still
            # creates a new chronological review event.
            if data["photo_check"]["state"] == "confirmed":
                return data["photo_check"]
            con.execute("INSERT INTO dashboard_photo_checks(month,revision,checked_at,photo_count,issue_count) VALUES(?,?,?,?,?)",
                        (month, revision, datetime.now(timezone.utc).isoformat(), data["counts"]["photos"],
                         data["counts"]["date_unknown"] + data["counts"]["month_mismatch"]))
            con.commit()
        return self.month(month)["photo_check"]

    def cancel_photo_check(self, month, revision):
        validate_month(month)
        with self.connect(write=True) as con:
            con.execute("BEGIN IMMEDIATE")
            data = self.month(month, con)
            if data["revision"] != revision: raise Conflict("자료가 바뀌었습니다. 새로 확인해 주세요.")
            if data["photo_check"]["state"] != "unconfirmed":
                con.execute("INSERT INTO dashboard_photo_checks(month,revision,checked_at,photo_count,issue_count) VALUES(?,?,?,?,?)",
                            (month, "revoked:" + revision, datetime.now(timezone.utc).isoformat(), data["counts"]["photos"], 0))
                con.commit()
        return self.month(month)["photo_check"]

    def asset_path(self, sha):
        if not re.fullmatch(r"[a-f0-9]{64}", sha): raise ValueError("올바르지 않은 파일 ID입니다.")
        with self.connect() as con:
            row = con.execute("SELECT archive_path,original_name,kind FROM assets WHERE sha256=?", (sha,)).fetchone()
        if row is None or row["kind"] != "receipt": raise FileNotFoundError("자료를 찾을 수 없습니다.")
        path = (self.root / row["archive_path"]).resolve()
        if not any(path.is_relative_to(self.root / folder) for folder in ("archive", "tax_handoff")) or not path.is_file(): raise FileNotFoundError("보관 파일을 찾을 수 없습니다.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha: raise Conflict("보관 파일의 내용이 달라졌습니다. 원본 확인이 필요합니다.")
        return path, row["original_name"]

    def thumbnail(self, sha):
        source, name = self.asset_path(sha)
        if Path(name).suffix.lower() not in PHOTO_TYPES: raise ValueError("사진 형식이 아닙니다.")
        folder = self.root / "data/dashboard/thumbnails"
        folder.mkdir(parents=True, exist_ok=True)
        if not folder.resolve().is_relative_to(self.root): raise ValueError("Invalid cache path")
        destination = folder / (sha + ".jpg")
        with self.thumbnail_lock: lock = self.thumbnail_locks.setdefault(sha, threading.Lock())
        with lock:
            if not destination.exists():
                temporary = folder / (sha + ".tmp.jpg")
                with self.thumbnail_limit:
                    try:
                        subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", "-Z", "640", str(source), "--out", str(temporary)],
                                       capture_output=True, check=True, timeout=30)
                        os.replace(temporary, destination)
                    finally:
                        if temporary.exists(): temporary.unlink()
        return destination

    def start_scan(self):
        if not self.scan_lock.acquire(blocking=False): return dict(self.scan_state)
        self.scan_state = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}
        def run():
            collection = None
            try:
                collection = Collection(self.root)
                result = collection.scan(self.config)
                collection.snapshot(); collection.backup()
                self.scan_state = {"status": "complete", "finished_at": datetime.now(timezone.utc).isoformat(), "result": result}
            except Exception:
                self.scan_state = {"status": "failed", "message": "파일 수집을 끝내지 못했습니다. 최근 실행 기록을 확인해 주세요."}
                if collection:
                    try: collection.snapshot()
                    except Exception: pass
            finally:
                if collection: collection.close()
                self.scan_lock.release()
        threading.Thread(target=run, daemon=True).start()
        return dict(self.scan_state)


def make_server(dashboard, port):
    static = dashboard.root / "dashboard"
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Avoid putting original filenames or transaction data in HTTP logs.
            pass

        def send(self, body, mime, status=200, extra=None):
            if isinstance(body, str): body = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
            for name, value in (extra or {}).items(): self.send_header(name, value)
            self.end_headers()
            try: self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError): pass

        def json(self, data, status=200):
            self.send(json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8", status)

        def allowed_host(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def do_GET(self):
            if not self.allowed_host(): return self.json({"error": "Local host required"}, 403)
            url = urlparse(self.path)
            try:
                if url.path == "/api/health": return self.json({"app": "receipt-dashboard", "root_id": hash_json(str(dashboard.root)), "pid": os.getpid()})
                if url.path == "/api/settlement":
                    query=parse_qs(url.query);month=query.get('month',[''])[0]
                    months=query.get('months',[month])[0].split(',')
                    return self.json(dashboard.settlement.status(month,months))
                handoff=re.fullmatch(r"/handoff/([a-f0-9]{32})/(\d+)",url.path)
                if handoff:
                    path=dashboard.settlement.file(*handoff.groups())
                    return self.send(path.read_bytes(),mimetypes.guess_type(path.name)[0] or 'application/octet-stream',extra={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(path.name)})
                if url.path == "/api/bootstrap": return self.json(dashboard.months())
                if url.path == "/api/month": return self.json(dashboard.month(parse_qs(url.query).get("month", [""])[0]))
                if url.path == "/api/scan": return self.json(dashboard.scan_state)
                if url.path == "/api/receipt": return self.json(dashboard.review.detail(parse_qs(url.query).get('id',[''])[0],parse_qs(url.query).get('month',[''])[0]))
                if url.path == "/api/reconcile": return self.json(dashboard.review.result(parse_qs(url.query).get('month',[''])[0]))
                if url.path == "/api/dext-learning": return self.json(dashboard.dext_learning.status())
                if url.path == "/api/learning": return self.json(dashboard.learning.status())
                if url.path == "/api/calendar": return self.json(dashboard.calendar_view.get(parse_qs(url.query).get('month',[''])[0]))
                if url.path == "/api/auto-drafts": return self.json(dashboard.auto.get(parse_qs(url.query).get('month',[''])[0]))
                if url.path == "/api/invoice":
                    query=parse_qs(url.query)
                    return self.json(dashboard.invoice.status(query.get('month',[''])[0],query.get('service_month',[None])[0],query.get('kind',['reimbursement'])[0]))
                if url.path in ("/api/preflight","/api/preflight.xlsx"):
                    from .preflight import check_month, export_check
                    month=validate_month(parse_qs(url.query).get('month',[''])[0])
                    result=check_month(dashboard,month)
                    if url.path.endswith('.xlsx'):
                        return self.send(export_check(result),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',extra={'Content-Disposition':f'attachment; filename="preflight-{month}.xlsx"'})
                    result.pop('ready',None)
                    return self.json(result)
                if url.path == "/api/auto-drafts.csv":
                    month=validate_month(parse_qs(url.query).get('month',[''])[0])
                    return self.send(dashboard.auto.csv(month),'text/csv; charset=utf-8',extra={'Content-Disposition':f'attachment; filename="receipt-draft-{month}.csv"'})
                match = re.fullmatch(r"/asset/([a-f0-9]{64})/(original|thumbnail)", url.path)
                if match:
                    sha, kind = match.groups()
                    if kind == "thumbnail": return self.send(dashboard.thumbnail(sha).read_bytes(), "image/jpeg")
                    path, name = dashboard.asset_path(sha)
                    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    inline = mime.startswith("image/") or mime in {"application/pdf", "text/plain"}
                    return self.send(path.read_bytes(), mime, extra={"Content-Disposition": ("inline" if inline else "attachment") + "; filename*=UTF-8''" + quote(name)})
                name = {"/": "index.html", "/app.js": "app.js", "/workflow.js":"workflow.js", "/calendar.js":"calendar.js", "/automatic.js":"automatic.js", "/invoice.js":"invoice.js", "/dext-learning.js":"dext-learning.js", "/settlement.js":"settlement.js", "/action-center.js":"action-center.js", "/style.css": "style.css"}.get(url.path)
                if name: return self.send((static / name).read_bytes(), mimetypes.guess_type(name)[0] + "; charset=utf-8")
                return self.json({"error": "페이지를 찾을 수 없습니다."}, 404)
            except Conflict as error: self.json({"error": str(error)}, 409)
            except ValueError as error: self.json({"error": str(error)}, 400)
            except FileNotFoundError as error: self.json({"error": str(error)}, 404)
            except Exception: self.json({"error": "자료를 읽지 못했습니다. 원본은 변경하지 않았습니다."}, 500)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if not self.allowed_host() or (origin and origin != "http://" + self.headers.get("Host", "")) or not secrets.compare_digest(self.headers.get("X-Receipt-Token", ""), dashboard.token):
                return self.json({"error": "화면을 새로 연 뒤 다시 시도해 주세요."}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit=21*1024*1024 if self.path=='/api/final-dext' else 2*1024*1024 if self.path.startswith('/api/settlement') else 4096
                if length < 0 or length > limit: raise ValueError("요청 크기가 올바르지 않습니다.")
                data = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data, dict): raise ValueError("JSON 객체가 필요합니다.")
                if self.path == '/api/open-mobile-inbox':
                    from .mobile_inbox import folder,paths
                    paths(dashboard.root)
                    location=folder(dashboard.root);location.mkdir(parents=True,exist_ok=True)
                    subprocess.run(['/usr/bin/open',str(location)],check=True,timeout=10)
                    return self.json({'opened':True})
                if self.path == '/api/settlement-sent': return self.json(dashboard.settlement.confirm_sent(data))
                if self.path == '/api/settlement-build': return self.json(dashboard.settlement.build(data))
                if self.path == '/api/settlement-verify': return self.json(dashboard.settlement.verify(data.get('package_id')))
                if self.path == '/api/settlement-cleanup-plan': return self.json(dashboard.settlement.cleanup_plan(data.get('package_id'),data.get('scope')))
                if self.path == '/api/settlement-cleanup': return self.json(dashboard.settlement.cleanup(data))
                if self.path == '/api/settlement-open': return self.json(dashboard.settlement.open_folder(data.get('package_id')))
                if self.path == "/api/photo-check": return self.json(dashboard.confirm_photos(data.get("month"), data.get("revision")))
                if self.path == "/api/photo-check-cancel": return self.json(dashboard.cancel_photo_check(data.get("month"), data.get("revision")))
                if self.path == "/api/scan": return self.json(dashboard.start_scan(), 202)
                if self.path == "/api/receipt-date": return self.json(dashboard.review.save_date(data.get('id'),data.get('month'),data.get('date'),data.get('reason'),data.get('note',''),data.get('revision')))
                if self.path == "/api/reconcile": return self.json(dashboard.review.start(data.get('month')),202)
                if self.path == "/api/dext-learning-scan":
                    dashboard.dext_learning.scan(); dashboard.learning.schedule()
                    return self.json(dashboard.dext_learning.status())
                if self.path == "/api/dext-learning-annotate":
                    dashboard.dext_learning.annotate(data.get('event_id'),data.get('reason'))
                    dashboard.learning.schedule(); return self.json({'saved':True})
                if self.path == "/api/dext-rule-confirm":
                    result=dashboard.dext_learning.confirm_rule(data)
                    dashboard.learning.schedule(); return self.json(result)
                if self.path == "/api/dext-rule-disable":
                    dashboard.dext_learning.disable_rule(data.get('id'),data.get('reason'))
                    dashboard.learning.schedule(); return self.json({'saved':True})
                if self.path == "/api/learning-sync":
                    dashboard.learning.schedule()
                    return self.json({'scheduled':True},202)
                if self.path == "/api/calendar-refresh": return self.json(dashboard.calendar_view.refresh(data.get('month')),202)
                if self.path == "/api/delivery": return self.json(dashboard.auto.save_delivery(data.get('month'),data.get('action'),data.get('revision'),data.get('invoice_status'),data.get('reference','')))
                if self.path == '/api/final-dext': return self.json(dashboard.invoice.register_final(data.get('month'),data.get('filename'),data.get('payload'),data.get('amount'),data.get('currency'),data.get('revision')))
                if self.path == '/api/invoice-generated-open': return self.json(dashboard.invoice.open_generated(data.get('month')))
                if self.path == '/api/invoice-open': return self.json(dashboard.invoice.open_latest())
                if self.path == '/api/invoice-existing-open': return self.json(dashboard.invoice.history.open_existing(data.get('service_month'),data.get('kind'),data.get('id')))
                if self.path == '/api/invoice-create': return self.json(dashboard.invoice.create(data.get('month'),data.get('service_month'),data.get('kind'),data.get('revision')))
                if self.path == "/api/open-kb":
                    path = dashboard.root / "inbox/kb"
                    if not path.is_dir(): raise FileNotFoundError("KB 수신 폴더를 찾을 수 없습니다.")
                    subprocess.run(["/usr/bin/open", str(path)], check=True, timeout=10)
                    return self.json({"opened": True})
                self.json({"error": "지원하지 않는 동작입니다."}, 404)
            except Conflict as error: self.json({"error": str(error)}, 409)
            except (ValueError, TypeError) as error: self.json({"error": str(error)}, 400)
            except Exception: self.json({"error": "저장하지 못했습니다. 다시 시도해 주세요."}, 500)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--port", default=8769, type=int)
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args()
    root = Path(args.config).resolve().parent
    url = f"http://127.0.0.1:{args.port}"
    if args.background:
        from urllib.request import urlopen
        try:
            with urlopen(url + "/api/health", timeout=1) as response: health = json.load(response)
            if health.get("app") == "receipt-dashboard" and health.get("root_id") == hash_json(str(root)):
                print(url); return
            raise SystemExit("다른 서비스가 이 포트를 사용 중입니다. --port로 다른 번호를 선택하세요.")
        except OSError:
            pass
        folder = root / "data/dashboard"; folder.mkdir(parents=True, exist_ok=True)
        with (folder / "server.log").open("a") as log:
            process = subprocess.Popen([sys.executable, "-m", "receipt_calendar_matcher.dashboard", "--config", str(root / "config.yaml"), "--port", str(args.port)],
                                       stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        import time
        for _ in range(40):
            if process.poll() is not None: raise SystemExit("서버 시작 실패. data/dashboard/server.log를 확인하세요.")
            try:
                with urlopen(url + "/api/health", timeout=.5) as response: health = json.load(response)
                if health.get("pid") == process.pid:
                    (folder / "server.json").write_text(json.dumps({"pid": process.pid, "url": url}))
                    print(url); return
            except OSError: pass
            time.sleep(.15)
        process.terminate()
        raise SystemExit("서버가 준비되지 않았습니다.")
    service = Dashboard(root)
    try: service.dext_learning.scan()
    except Exception: pass  # Persisted scan failure remains visible; dashboard still opens.
    service.learning.schedule()
    service.auto.start()
    def retry_learning():
        while True:
            threading.Event().wait(60)
            try:
                changed=service.dext_learning.scan()
                if changed or service.learning.status().get('status') == 'pending': service.learning.schedule()
            except Exception:
                pass
    threading.Thread(target=retry_learning, daemon=True).start()
    server = make_server(service, args.port)
    print(url, flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == "__main__":
    main()
