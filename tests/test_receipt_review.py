import os
from dataclasses import asdict
from datetime import date
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from receipt_calendar_matcher.card_compare import CardTransaction, transaction_id
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.dashboard import Dashboard, Conflict
from receipt_calendar_matcher.models import ProcessedReceipt,ReceiptFields,MatchResult
from receipt_calendar_matcher.receipt_learning import pattern_summary
from receipt_calendar_matcher.review_state import review_session
from receipt_calendar_matcher.workbook import write_monthly_workbook
from receipt_calendar_matcher.xlsx_reader import read_workbook
from receipt_calendar_matcher.xlsx_writer import SheetSpec,write_workbook

def edit(path, callback):
    book=read_workbook(path);callback(book)
    sheets=[]
    for name,records in book.items():
        if records:
            headers=list(records[0]);sheets.append(SheetSpec(name,headers,[[r.get(k,'') for k in headers] for r in records]))
    write_workbook(path,sheets)

def insert_card(dashboard, day='2026-07-01', approval='one'):
    txn=CardTransaction('Samsung domestic',day,'12:00','Cafe A',100,'USD','approved',approval)
    key=transaction_id(txn)
    with dashboard.connect(write=True) as con:
        con.execute('INSERT INTO transactions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,key,'samsung',txn.source,txn.date,txn.time,txn.merchant,'100',txn.currency,txn.status,txn.approval_no,'masked','verified_fields',json.dumps(asdict(txn))))
        con.commit()
    return txn

@pytest.fixture
def context(tmp_path,monkeypatch):
    root=tmp_path/'text';collection=Collection(root)
    source=tmp_path/'receipt.txt';source.write_text('Cafe A\n2026-07-02\nTotal USD 100')
    sha=collection.asset(source.read_bytes(),source.name,'receipt',str(source),month='2026-07');collection.close()
    (root/'config.yaml').write_text('receipt_drop_folder: /unused\narchive_root_folder: /unused\nprocessing:\n  local_state_file: .state/state.json\ntax:\n  rate: 0.22\n')
    dashboard=Dashboard(root);txn=insert_card(dashboard)
    receipt=ProcessedReceipt(source,sha,'',1,ReceiptFields(date(2026,7,2),None,'Cafe A',None,100,'USD',100,[]),MatchResult(None,90,[]),100,22,122,'Ready')
    output=root/'results/2026-07/dext_reimbursement_workbook_2026-07.xlsx'
    write_monthly_workbook(output,[receipt],None,'2026-07',.22,card_transactions=[txn])
    with review_session(output) as state:
        state.set(transaction_id(txn),'Decision','Personal')
        state.set(transaction_id(txn),'Uploaded','☑')
        state.set(transaction_id(txn),'Note','retain for tax')
        state.set('receipt:'+sha,'Description','user description')
        state.set('fx:KRW','USD Rate',.001)
        state.save()
    monkeypatch.setattr(dashboard.learning,'schedule',lambda:None)
    monkeypatch.setattr(dashboard.review,'extract',lambda asset:{'date':'2026-07-02','merchant':'Cafe A','amount':100,'currency':'USD'})
    return dashboard,sha,output,source,txn

def save(context,value='2026-07-01',reason='ocr'):
    d,sha,*_=context;detail=d.review.detail(sha,'2026-07')
    return d.review.save_date(sha,'2026-07',value,reason,'printed receipt date',detail['revision'])

def test_date_edit_reconcile_preserves_source_workbook_and_all_other_overrides(context):
    d,sha,output,source,txn=context
    before=output.read_bytes();source_before=source.read_bytes();old=json.loads(output.with_suffix('.review.json').read_text())['overrides']
    save(context);report=d.review.reconcile('2026-07')
    assert report['rows'][0]['receipt_id']==sha
    assert report['rows'][0]['Decision']=='Personal' and report['rows'][0]['Uploaded']=='☑'
    state=json.loads(output.with_suffix('.review.json').read_text())
    for key,values in old.items():
        for field,value in values.items():assert state['overrides'][key][field]==value
    assert state['overrides']['receipt:'+sha]['Date']=='2026-07-01'
    assert output.read_bytes()==before and source.read_bytes()==source_before
    assert d.review.result('2026-07')['result']['stale'] is False
    snapshot=d.learning.project()
    assert len(snapshot['events'])==1 and snapshot['events'][0]['before']=='2026-07-02'
    assert len(list((d.root/'pkm/events').glob('*.json')))==1
    d.learning.project()
    assert len(list((d.root/'pkm/events').glob('*.json')))==1

def test_same_date_save_is_idempotent_and_stale_revision_rejected(context):
    d,sha,*_=context;stale=d.review.detail(sha,'2026-07')['revision'];save(context);save(context)
    assert len(d.learning.events())==1
    with pytest.raises(Conflict):d.review.save_date(sha,'2026-07','2026-07-03','ocr','',stale)
    with pytest.raises(ValueError):save(context,'2026-02-30')

def test_dashboard_date_and_decisions_survive_workbook_regeneration(context):
    d,sha,output,source,txn=context;save(context)
    receipt=ProcessedReceipt(source,sha,'',1,ReceiptFields(date(2026,7,2),None,'Cafe A',None,100,'USD',100,[]),MatchResult(None,90,[]),100,22,122,'Ready')
    write_monthly_workbook(output,[receipt],None,'2026-07',.22,card_transactions=[txn])
    book=read_workbook(output)
    assert book['Dext_Ready'][0]['Date']=='2026-07-01'
    card=next(r for r in book['Dext Update'] if r.get('Record ID')==transaction_id(txn))
    assert card['Uploaded']=='☑' and card['Decision']=='Personal' and card['Note']=='retain for tax'

def test_saved_excel_date_does_not_undo_newer_dashboard_edit(context):
    d,sha,output,*_=context
    edit(output,lambda book:book['Dext_Ready'][0].update(Date='2026-07-03',Net=200))
    save(context,'2026-07-01')
    d.review.reconcile('2026-07')
    state=json.loads(output.with_suffix('.review.json').read_text())
    assert state['overrides']['receipt:'+sha]['Date']=='2026-07-01'
    assert state['overrides']['receipt:'+sha]['Net']==200
    edit(output,lambda book:book['Dext_Ready'][0].update(Date='2026-07-04'))
    d.review.reconcile('2026-07')
    state=json.loads(output.with_suffix('.review.json').read_text())
    assert state['overrides']['receipt:'+sha]['Date']=='2026-07-04'

def test_open_excel_and_workbook_changed_after_editor_block_edit(context):
    d,sha,output,*_=context;revision=d.review.detail(sha,'2026-07')['revision']
    edit(output,lambda book:book['Dext_Ready'][0].update(Date='2026-07-04'))
    with pytest.raises(Conflict):d.review.save_date(sha,'2026-07','2026-07-01','ocr','',revision)
    output.with_name('~$'+output.name).touch()
    with pytest.raises(ValueError,match='open in Excel'):save(context)

def test_cross_month_correction_matches_target_cards_without_moving_source(context):
    d,sha,output,source,_=context
    june=insert_card(d,'2026-06-30','june');save(context,'2026-06-30')
    report=d.review.reconcile('2026-06')
    assert report['rows'][0]['id']==transaction_id(june) and report['rows'][0]['receipt_id']==sha
    assert d.month('2026-07')['receipts'][0]['date']=='2026-06-30'
    assert not (d.root/'results/2026-06').exists() and source.exists()

def test_result_becomes_stale_and_mid_run_change_does_not_publish(context,monkeypatch):
    d,sha,*_=context;save(context);d.review.reconcile('2026-07');save(context,'2026-07-02')
    assert d.review.result('2026-07')['result']['stale']
    old=(d.root/'data/reconciliation/2026-07.json').read_bytes()
    def change(asset):
        save(context,'2026-07-03')
        return {'date':'2026-07-02','merchant':'Cafe A','amount':100,'currency':'USD'}
    monkeypatch.setattr(d.review,'extract',change)
    with pytest.raises(Conflict):d.review.reconcile('2026-07')
    assert (d.root/'data/reconciliation/2026-07.json').read_bytes()==old

def test_unreadable_receipt_makes_result_incomplete(context,monkeypatch):
    d,*_=context
    def fail(asset):raise ValueError('unreadable')
    monkeypatch.setattr(d.review,'extract',fail)
    report=d.review.reconcile('2026-07')
    assert report['incomplete'] and len(report['unreadable'])==1

def test_pattern_counts_distinct_receipts_not_repeat_edits(context):
    d,*_=context;save(context);save(context,'2026-07-03');save(context,'2026-07-04')
    patterns=pattern_summary(d.learning.events())
    assert patterns[0]['receipts']==1 and '사례 수집 중' in patterns[0]['proposal']

def test_progress_separates_registration_from_review_and_upload(context):
    d,*_=context;p=d.month('2026-07')['progress']
    assert p['registered']==1 and p['registration_percent']==100
    assert p['reviewed']==0 and p['uploaded']==0 # unmatched card cannot imply this receipt was reviewed
    empty=d.month('2026-11')['progress']
    assert empty['registration_percent'] is None and empty['review_percent'] is None

def test_new_receipt_without_workbook_can_save_date(context):
    d,*_=context;c=Collection(d.root)
    sha=c.asset(b'new text','new.txt','receipt','/new.txt',month='2026-06');c.close()
    detail=d.review.detail(sha,'2026-06')
    d.review.save_date(sha,'2026-06','2026-06-01','missing','',detail['revision'])
    assert d.month('2026-06')['receipts'][0]['date']=='2026-06-01'
    assert not (d.root/'results/2026-06/dext_reimbursement_workbook_2026-06.xlsx').exists()

def test_obsidian_projection_preserves_user_text_and_is_idempotent(context,tmp_path):
    d,*_=context
    kernel=Path(os.environ.get('RECEIPT_KERNEL_ROOT', '/nonexistent/optional-knowledge-kernel'))
    if not (kernel/'.venv/bin/python').exists():pytest.skip('Local Knowledge Kernel runtime unavailable')
    vault=tmp_path/'vault';(vault/'.obsidian').mkdir(parents=True)
    runtime=tmp_path/'runtime'
    settings={'python':str(kernel/'.venv/bin/python'),'kernel_src':str(kernel/'src'),'vault':str(vault),'runtime':str(runtime)}
    (d.root/'pkm/obsidian-config.json').write_text(json.dumps(settings))
    (d.root/'scripts').mkdir()
    shutil.copy2(Path(__file__).resolve().parents[1]/'scripts/sync_receipt_pkm.py',d.root/'scripts/sync_receipt_pkm.py')
    bootstrap='''import sys\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[1])\nfrom bora_kernel.config import Config\nfrom bora_kernel.bootstrap import init\nfrom bora_kernel.mutate import apply,capture\nfrom bora_kernel.parser import template\nc=Config(Path(sys.argv[2]),Path(sys.argv[3]));init(c)\napply(c,{'projects/expenses.md':template('Project','Expenses')},capture(c)[1],'test(receipts): add fixture project')\n'''
    subprocess.run([settings['python'],'-c',bootstrap,settings['kernel_src'],str(vault),str(runtime)],check=True,capture_output=True)
    save(context);d.learning.sync()
    page=vault/'Bora_Knowledge/projects/receipt-date-learning.md'
    first=page.read_text();assert '수정 1회' in first and '2026-07-01' in first
    d.learning.sync();assert page.read_text()==first
    assert d.learning.status()['status']=='synced'
    # A manual edit inside the generated area is a conflict, not permission to erase it.
    page.write_text(first.replace('수정 1회','사용자가 직접 쓴 메모: 수정 1회'))
    save(context,'2026-07-03')
    with pytest.raises(ValueError,match='대기'):d.learning.sync()
    assert '사용자가 직접 쓴 메모' in page.read_text()
