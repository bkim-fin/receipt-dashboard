import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.collection_backup import SLOTS


def test_repeated_scans_and_check_times_do_not_create_backups(tmp_path):
    c=Collection(tmp_path);sha=c.asset(b'original','receipt.txt','receipt','/input/receipt.txt',month='2026-11')
    first=c.backup();contents=first.read_bytes()
    for i in range(5):
        c.asset(b'original','receipt.txt','receipt','/input/receipt.txt',month='2026-11')
        with c.db:c.db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?)',(str(i),'local_scan',str(i),str(i),'success','{}'))
        c.channel('samsung_gmail','checked','poll '+str(i))
        second=c.backup()
        if i==0:
            # A new channel status is meaningful; its polling times/details are not.
            first=second;contents=first.read_bytes()
        else:assert second==first and second.read_bytes()==contents
    assert len(list((tmp_path/'data/backups/managed').glob('collection-*.sqlite3')))==2
    assert c.db.execute('SELECT count(*) FROM runs').fetchone()[0]==5
    c.close()


def test_ring_is_bounded_and_preserves_legacy_and_current_database(tmp_path):
    c=Collection(tmp_path);legacy=tmp_path/'data/backups/collection-20260101.sqlite3';legacy.parent.mkdir();legacy.write_bytes(b'legacy copy')
    for i in range(SLOTS+5):
        c.asset(str(i).encode(),'receipt.txt','receipt','/input/'+str(i),month='2026-11');latest=c.backup()
    assert len(list(latest.parent.glob('collection-*.sqlite3')))==SLOTS
    assert legacy.read_bytes()==b'legacy copy'
    with sqlite3.connect(latest) as con:
        assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert con.execute('SELECT count(*) FROM assets').fetchone()[0]==SLOTS+5
    assert c.db.execute('SELECT count(*) FROM assets').fetchone()[0]==SLOTS+5
    c.close()


def test_failed_or_corrupted_backup_is_not_treated_as_current(tmp_path):
    c=Collection(tmp_path);path=c.backup();path.write_bytes(b'corrupt')
    repaired=c.backup();assert repaired!=path
    with sqlite3.connect(repaired) as con:assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    state=json.loads((repaired.parent/'state.json').read_text());assert state['latest']==repaired.name
    c.close()


def test_parallel_callers_share_one_backup(tmp_path):
    c=Collection(tmp_path);c.close()
    def run(_):
        c=Collection(tmp_path)
        try:return c.backup()
        finally:c.close()
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(run,range(8)))
    assert len(set(results))==1
    assert len(list(results[0].parent.glob('collection-*.sqlite3')))==1


def test_manual_confirmation_is_a_meaningful_change(tmp_path):
    c=Collection(tmp_path);first=c.backup()
    with c.db:
        c.db.execute('CREATE TABLE dashboard_photo_checks(id INTEGER PRIMARY KEY, checked_at TEXT)')
        c.db.execute("INSERT INTO dashboard_photo_checks VALUES(1,'2026-11-29')")
    assert c.backup()!=first
    c.close()
