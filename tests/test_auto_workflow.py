import hashlib
import json

import pytest

from test_receipt_review import context, save
from receipt_calendar_matcher.card_compare import transaction_id
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.dashboard import Conflict
from receipt_calendar_matcher.review_state import review_session

def ready(context,monkeypatch):
    d,sha,output,source,txn=context
    save(context)
    monkeypatch.setattr(d.review,'extract',lambda asset:{'date':'2026-07-02','merchant':'Cafe A','amount':100,'currency':'USD','confidence':.99})
    with review_session(output) as state:
        state.set(transaction_id(txn),'Decision','Claim');state.save()
    return d,sha,output,source,txn

def test_incremental_fill_preserves_original_workbook_and_all_manual_values(context,monkeypatch):
    d,sha,out,source,txn=ready(context,monkeypatch)
    before=out.read_bytes();source_before=source.read_bytes();overrides=json.loads(out.with_suffix('.review.json').read_text())['overrides']
    assert d.auto.run_once()
    draft=d.auto.get('2026-07')['data'];item=next(i for i in draft['items'] if i['id']=='receipt:'+sha)
    assert item['fields']['Date']=='2026-07-01' and item['fields']['Description']=='user description'
    assert item['saved_card_fields']['Uploaded']=='☑' and item['saved_card_fields']['Note']=='retain for tax'
    assert item['bucket']=='complete' and item['sources']['Date']=='사용자 수정'
    assert sum(draft['counts'].values())==draft['total']
    assert out.read_bytes()==before and source.read_bytes()==source_before
    assert json.loads(out.with_suffix('.review.json').read_text())['overrides']==overrides
    assert not d.auto.run_once()

def test_incomplete_receipt_does_not_block_complete_items_and_new_arrival_rebuilds(context,monkeypatch):
    d,sha,*_=ready(context,monkeypatch);assert d.auto.run_once()
    collection=Collection(d.root)
    other=collection.asset(b'no printed date','new.txt','receipt','/new.txt',month='2026-07');collection.close()
    def extract(asset):
        return {'date':None,'merchant':None,'amount':None,'currency':None,'confidence':1} if asset['sha256']==other else {'date':'2026-07-02','merchant':'Cafe A','amount':100,'currency':'USD','confidence':1}
    monkeypatch.setattr(d.review,'extract',extract)
    assert d.auto.get('2026-07')['data']['stale']
    assert d.auto.run_once()
    draft=d.auto.get('2026-07')['data']
    assert draft['counts']['complete']==1 and draft['counts']['missing']==1

def test_explicit_blank_and_hold_are_never_filled_or_cleared(context,monkeypatch):
    d,sha,out,source,txn=ready(context,monkeypatch)
    with review_session(out) as state:
        state.set('receipt:'+sha,'Description','');state.set('receipt:'+sha,'Merchant','');state.set('receipt:'+sha,'Decision','Hold');state.save()
    assert d.auto.run_once()
    item=next(i for i in d.auto.get('2026-07')['data']['items'] if i['id']=='receipt:'+sha)
    assert item['fields']['Description']==item['fields']['Merchant']==''
    assert item['fields']['Decision']=='Hold' and item['bucket']=='review'

def test_ambiguous_receipts_are_not_marked_automatic_complete(context,monkeypatch):
    d,sha,*_=ready(context,monkeypatch)
    collection=Collection(d.root);collection.asset(b'duplicate evidence','another.txt','receipt','/another.txt',month='2026-07');collection.close()
    monkeypatch.setattr(d.review,'extract',lambda a:{'date':'2026-07-01','merchant':'Cafe A','amount':100,'currency':'USD','confidence':1})
    assert d.auto.run_once()
    draft=d.auto.get('2026-07')['data'];assert draft['counts']['complete']==0
    assert all(i['bucket']=='review' for i in draft['items'])

def test_existing_card_amount_conflict_keeps_both_values_for_review(context,monkeypatch):
    d,sha,out,source,txn=ready(context,monkeypatch)
    with review_session(out) as state:state.set(transaction_id(txn),'Net',200);state.save()
    assert d.auto.run_once()
    item=d.auto.get('2026-07')['data']['items'][0]
    assert item['fields']['Net']==100 and item['saved_card_fields']['Net']==200 and item['bucket']=='review'

def test_concurrent_edit_does_not_publish_wrong_snapshot(context,monkeypatch):
    d,*_=ready(context,monkeypatch);assert d.auto.run_once();path=d.auto.folder/'2026-07.json';old=path.read_bytes()
    original=d.auto.build
    def changed(month,report):
        result=original(month,report)
        with d.connect(write=True) as con:con.execute("UPDATE transactions SET merchant='changed'");con.commit()
        return result
    monkeypatch.setattr(d.auto,'build',changed)
    assert not d.auto.run_once(force=True) and d.auto.job['status']=='failed'
    assert path.read_bytes()==old

def test_dext_confirmation_gates_invoice_and_material_changes_keep_history(context,monkeypatch):
    d,sha,out,*_=ready(context,monkeypatch)
    before=d.auto.delivery('2026-07')
    with pytest.raises(Conflict):d.auto.save_delivery('2026-07','confirm_dext',before['revision'])
    assert d.auto.run_once();state=d.auto.delivery('2026-07')
    with pytest.raises(Conflict):d.auto.save_delivery('2026-07','invoice',state['revision'],'complete','x.pdf')
    state=d.auto.save_delivery('2026-07','confirm_dext',state['revision'])
    with pytest.raises(ValueError):d.auto.save_delivery('2026-07','invoice',state['revision'],'complete','')
    state=d.auto.save_delivery('2026-07','invoice',state['revision'],'in_progress','draft.pdf')
    state=d.auto.save_delivery('2026-07','invoice',state['revision'],'complete','Invoice July.pdf')
    assert state['invoice_current'] and state['invoice']['status']=='complete' and len(state['events'])==3
    with review_session(out) as ledger:ledger.set('receipt:'+sha,'Net',200);ledger.save()
    changed=d.auto.delivery('2026-07')
    assert not changed['dext_complete'] and changed['invoice']['reference']=='Invoice July.pdf'
    with pytest.raises(Conflict):d.auto.save_delivery('2026-07','invoice',state['revision'],'complete','different.pdf')
    assert d.auto.run_once()
    assert not d.auto.delivery('2026-07')['dext_complete']

def test_scan_timestamp_does_not_invalidate_completed_invoice(context,monkeypatch):
    d,*_=ready(context,monkeypatch);d.auto.run_once()
    state=d.auto.delivery('2026-07');state=d.auto.save_delivery('2026-07','confirm_dext',state['revision'])
    with d.connect(write=True) as con:con.execute("UPDATE origins SET last_seen='2099-01-01'");con.commit()
    assert d.auto.delivery('2026-07')['dext_complete']

def test_csv_is_separate_and_escapes_formula_text(context,monkeypatch):
    d,sha,out,*_=ready(context,monkeypatch)
    with review_session(out) as state:state.set('receipt:'+sha,'Description','=HYPERLINK("https://invalid")');state.save()
    d.auto.run_once();text=d.auto.csv('2026-07')
    assert "'=HYPERLINK" in text and '자동 작성 완료' in text

def test_unfiled_receipt_with_readable_date_is_processed_without_moving_origin(context,monkeypatch):
    d,sha,*_=ready(context,monkeypatch)
    collection=Collection(d.root);unfiled=collection.asset(b'September','loose.txt','receipt','/drop/loose.txt');collection.close()
    monkeypatch.setattr(d.review,'extract',lambda a:{'date':'2026-09-01' if a['sha256']==unfiled else '2026-07-01','merchant':'Cafe A','amount':100,'currency':'USD','confidence':1})
    assert d.auto.run_once()
    draft=d.auto.get('2026-09')['data'];assert any(i['id']=='receipt:'+unfiled for i in draft['items'])
    assert '2026-09' in [m['month'] for m in d.months()['months']]
    with d.connect() as con:assert con.execute('SELECT folder_month FROM origins WHERE sha256=?',(unfiled,)).fetchone()[0] is None
