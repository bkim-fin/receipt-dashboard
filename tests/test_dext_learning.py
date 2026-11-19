import hashlib
import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from test_receipt_review import context
from receipt_calendar_matcher.dext_learning import DextLearning,parse_artifact,UNKNOWN


def packet(**changes):
    return {'schema':'receipt-dext-corrections/v1','events':[{'claim_id':'claim1','item_id':'item1','at':'2026-11-01T10:00:00Z','field':'Description','before':'old','after':'new','merchant':'Cafe A','currency':'USD','reason':'user explained business purpose','actor':'aside',**changes}]}
def write(tmp_path,content,name='dext-corrections-test.json'):
    p=tmp_path/name;p.write_text(json.dumps(content));return p

def rule(db,**values):
    return db.confirm_rule({'confirmation':'user_confirmed','revision':db.revision(),'match':{'Merchant':'Cafe A','Currency':'USD'},'field':'Description','value':'Business meal','from_month':'2099-01','reason':'explicit future scope',**values})
def item(**values):return {'id':'receipt:one','fields':{'Merchant':'Cafe A','Currency':'USD',**values},'sources':{},'bucket':'complete','reason':'matched'}

def test_idempotent_immutable_raw_and_full_fields(context,tmp_path):
    d,*_=context;db=d.dext_learning
    events=[]
    for field,a,b in [('Date','2026-10-01','2026-10-02'),('Category','x','y'),('Class','x','y'),('Description','x','y'),('Net','100.00','110'),('Tax',None,'10'),('Total','100','120'),('Decision','Undecided','Claim')]:
        events+=packet(field=field,before=a,after=b)['events']
    p=write(tmp_path,{'schema':'receipt-dext-corrections/v1','events':events});before=p.read_bytes()
    assert db.import_file(p)==8 and db.import_file(p)==0
    other=write(tmp_path,{'schema':'receipt-dext-corrections/v1','events':events,'comment':'reexport'},'dext-corrections-copy.json')
    assert db.import_file(other)==0
    assert p.read_bytes()==before
    assert (db.folder/'sources'/(hashlib.sha256(before).hexdigest()+'.json')).read_bytes()==before
    with db.connect() as con:
        with pytest.raises(sqlite3.IntegrityError):con.execute('DELETE FROM events')
    assert db.rules()==[]

def test_bad_packet_rolls_back_entire_file(context,tmp_path):
    d,*_=context;db=d.dext_learning;data=packet();data['events']+=packet(field='Net',after='NaN')['events']
    with pytest.raises(ValueError):db.import_file(write(tmp_path,data))
    assert not db.events()

def test_unknown_reason_annotation_does_not_rewrite_event(context,tmp_path):
    db=context[0].dext_learning;p=write(tmp_path,packet(reason=None));db.import_file(p);e=db.events()[0]
    assert e['reason']==UNKNOWN
    db.annotate(e['id'],'actual reason');after=db.events()[0]
    assert after['reason']==UNKNOWN and after['annotation']['reason']=='actual reason'
    assert db.import_file(p)==0

def test_untrusted_export_never_activates_rule(context,tmp_path):
    db=context[0].dext_learning;p=packet();p.update(confirmed_by='user',rules=[{'field':'Decision','value':'Claim'}]);db.import_file(write(tmp_path,p))
    assert not db.rules()
    with pytest.raises(ValueError):rule(db,confirmation='aside')
    with pytest.raises(ValueError):rule(db,from_month=datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m'))
    with pytest.raises(ValueError):rule(db,match={'Merchant':'Cafe A'})

def test_rules_future_only_and_manual_fields_win(context):
    db=context[0].dext_learning;rule(db)
    old=item();db.apply('2098-12',old,set());assert 'Description' not in old['fields']
    edited=item(Description='');db.apply('2099-01',edited,{'Description'})
    assert edited['fields']['Description']=='' and edited['rule_applications'][0]['status']=='protected'
    fresh=item();db.apply('2099-01',fresh,set());assert fresh['fields']['Description']=='Business meal' and fresh['bucket']=='review'
    db.apply('2099-01',item(),set());assert db.status()['applications']==2
    mismatched=item(Currency='KRW');db.apply('2099-01',mismatched,set());assert 'Description' not in mismatched['fields']

def test_conflicting_rules_hold_and_disable_preserves_history(context):
    db=context[0].dext_learning;a=rule(db);rule(db,value='other')
    i=item(Description='baseline');db.apply('2099-01',i,set());assert i['fields']['Description']=='baseline'
    assert all(x['status']=='conflict' for x in i['rule_applications'])
    db.disable_rule(a['id'],'superseded');i=item();db.apply('2099-01',i,set());assert i['fields']['Description']=='other'
    assert len(db.rules())==2

def test_duplicate_scans_skip_outputs_and_surface_unsupported(context,tmp_path):
    db=context[0].dext_learning;source=write(db.inbox,packet());assert db.scan();assert not db.scan()
    write(db.inbox,{'bad':'format'},'dext-corrections-bad.json');assert db.scan();assert len(db.status()['issues'])==1
    source.write_text(json.dumps(packet(after='latest')));assert db.scan();assert len(db.events())==2
    assert db.scan() is False
    assert not any(db.folder in p.parents for p in db.paths())

def test_detail_snapshots_compare_only_known_fields_no_deleted_row_exclusion(context,tmp_path):
    db=context[0].dext_learning
    def obs(day,description):return [{'url':'https://app.dext.com/delta/expense-reports/approvals/C/details/items/I/details','capturedAt':f'2026-11-0{day}T10:00:00Z','fields':{'Date':'01 Nov 2026','Supplier':'Cafe A','Description':description,'AmountCurrency':'USD — US Dollar','Net amount':'100.00'}}]
    db.import_file(write(tmp_path,obs(1,'old'),'one.json'));db.import_file(write(tmp_path,obs(2,'new'),'two.json'))
    assert len(db.events())==1
    e=db.events()[0];assert e['before']=='old' and e['after']=='new' and e['actor']=='unknown' and e['reason']==UNKNOWN
    assert e['field']=='Description'

def test_table_parser_original_currency_not_converted_amount():
    header=['Supplier','Date','Category','Description','Net (USD)','Tax (USD)','Total (USD)']
    row={'cells':['Cafe A','01 Nov 2026','expense','meal','1.00\nKRW 1,300.00','0.10\nKRW 130.00','1.10\nKRW 1,430.00'],'links':[{'href':'/delta/expense-reports/inbox/C/details/items/I/details'}]}
    obs,events=parse_artifact({'capturedAt':'2026-11-01T00:00:00Z','rows':[{'cells':header},row]})
    assert obs[0]['fields']['Net']=='1300' and obs[0]['fields']['Currency']=='KRW' and not events
    row['cells'][-1]='1.10\nJPY 100'
    with pytest.raises(ValueError):parse_artifact({'capturedAt':'2026-11-01T00:00:00Z','rows':[{'cells':header},row]})

def test_new_rule_invalidates_draft_without_modifying_review(context):
    d,sha,out,source,*_=context;original=source.read_bytes();ledger=out.with_suffix('.review.json');before=json.loads(ledger.read_text())['overrides']
    assert d.auto.run_once();assert not d.auto.get('2026-07')['data']['stale']
    rule(d.dext_learning);assert d.auto.get('2026-07')['data']['stale']
    assert d.auto.run_once();assert not d.auto.get('2026-07')['data']['stale']
    assert source.read_bytes()==original and json.loads(ledger.read_text())['overrides']==before
    assert d.learning.project()['dext']['rules']


def test_late_snapshot_and_missing_amount_are_observations_not_user_edits(context,tmp_path):
    db=context[0].dext_learning
    def obs(day,amount):return [{'url':'https://app.dext.com/delta/expense-reports/inbox/C/details/items/I/details','capturedAt':f'2026-11-0{day}T10:00:00Z','fields':{'Supplier':'Cafe A','Net amount':amount}}]
    db.import_file(write(tmp_path,obs(2,'0'),'late.json'))
    db.import_file(write(tmp_path,obs(1,'-'),'early.json'))
    assert len(db.events())==1 and db.events()[0]['before'] is None
    assert db.events()[0]['observation_only'] and db.status()['substantive_events']==0
    assert not db.rules()

def test_confirmed_rule_reaches_future_draft_and_csv_only(context,monkeypatch):
    from receipt_calendar_matcher.collection import Collection
    d,sha,out,source,*_=context
    c=Collection(d.root);future=c.asset(b'future receipt','future.txt','receipt','/test/future.txt',month='2099-01');c.close()
    monkeypatch.setattr(d.review,'extract',lambda a:{'date':'2099-01-02' if a['sha256']==future else '2026-07-02','merchant':'Cafe A','currency':'USD','amount':100,'confidence':1})
    original=out.read_bytes();rule(d.dext_learning)
    assert d.auto.run_once()
    draft=d.auto.get('2099-01')['data'];row=next(i for i in draft['items'] if i['id']=='receipt:'+future)
    assert row['fields']['Description']=='Business meal' and row['bucket']=='review'
    assert row['sources']['Description'].startswith('사용자 확정 규칙')
    assert 'Business meal' in d.auto.csv('2099-01')
    assert out.read_bytes()==original
