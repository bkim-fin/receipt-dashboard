"""Run the existing monthly review workflow for new mobile receipts."""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import zipfile
from pathlib import Path


def state_path(root, month):
    return root / 'data/mobile_pipeline' / (month + '.json')


def read(root, month):
    path = state_path(root, month)
    return json.loads(path.read_text()) if path.is_file() else {}


def save(root, month, payload):
    path = state_path(root, month)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False))
    os.replace(temp, path)


def workbook(root, month):
    return root / 'results' / month / ('dext_reimbursement_workbook_' + month + '.xlsx')


def process(root, folder):
    month = folder.name
    uploads = sorted(p.stem for p in folder.iterdir() if re.fullmatch(r'[0-9a-f]{64}\.(jpg|png|pdf)', p.name))
    if not uploads:
        return
    with sqlite3.connect((root/'data/collection.sqlite3').as_uri()+'?mode=ro', uri=True) as db:
        cards = db.execute('SELECT id FROM transactions WHERE substr(date,1,7)=? ORDER BY id', (month,)).fetchall()
    revision = hashlib.sha256(json.dumps([uploads, cards]).encode()).hexdigest()
    last = read(root, month)
    output = workbook(root, month)
    if last.get('revision') == revision:
        if last.get('ok') and output.is_file():
            return
        if time.time() < last.get('retry_after', 0):
            return
    progress = {'revision':revision, 'stage':'로컬 OCR · 캘린더 대조 · 검토표 작성 중'}
    save(root, month, progress)
    try:
        result = subprocess.run(['bash','scripts/run_month.sh',month,'--from-collection'],cwd=root, capture_output=True, timeout=900)
        if result.returncode:
            raise RuntimeError('workbook command failed')
        with zipfile.ZipFile(output) as book:
            if book.testzip():
                raise ValueError('unreadable workbook')
        ledger = json.loads(output.with_suffix('.review.json').read_text())
        if not all('receipt:'+h in ledger['exported'] for h in uploads):
            raise ValueError('missing upload in review ledger')
        cal_error = any(marker in result.stderr for marker in [b'Calendar lookup failed', b'Failed to fetch calendar events'])
        progress.update(ok=True, stage='검토표 생성 완료' + (' · 캘린더 조회 일부 실패' if cal_error else ''), card_count=len(cards))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired, zipfile.BadZipFile) as exc:
        progress.update(ok=False, stage='작업표 생성 실패 · 재시도 대기', error=str(exc)[:120], retry_after=time.time()+300)
    save(root, month, progress)


def start(root, drop):
    def run():
        while True:
            for folder in sorted(drop.glob('20??-??')):
                if folder.is_dir() and re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', folder.name):
                    try:
                        process(root, folder)
                    except (OSError, ValueError, sqlite3.Error):
                        continue
            time.sleep(10)
    threading.Thread(target=run, daemon=True).start()
