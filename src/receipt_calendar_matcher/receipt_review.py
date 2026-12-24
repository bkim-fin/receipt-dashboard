"""Receipt date edits share the workbook ledger; reconciliation is a derived view."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import threading

from .card_compare import CardTransaction, compare_cards_to_receipts, transaction_id, _candidate_receipts, _receipt_key, _is_excluded_transaction
from .collection import atomic_json
from .dashboard import Conflict, valid_date, validate_month, filename_date, hash_json
from .dext import CARD_COMPARE_DISPLAY_HEADERS
from .parser import parse_receipt
from .review_state import review_session

REASONS = {'ocr': '숫자 인식 오류', 'date_order': '일·월 순서 오류', 'wrong_date': '다른 날짜를 선택함',
           'capture_date': '촬영일과 거래일이 다름', 'missing': '날짜 누락 보완', 'other': '기타 / 이유 미지정'}

def digest_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

def backup_state(review):
    if review.path.exists():
        folder = review.output.parent / '.history'; folder.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        shutil.copy2(review.path, folder / f'{review.output.stem}-edit-{stamp}.review.json')

class ReceiptReview:
    def __init__(self, dashboard):
        self.dashboard = dashboard
        self.root = dashboard.root
        self.edit_lock = threading.RLock()
        self.job_lock = threading.Lock()
        self.job = {'status': 'idle'}
        self.folder = self.root / 'data/reconciliation'
        self.folder.mkdir(parents=True, exist_ok=True)

    def paths(self):
        return sorted((self.root / 'results').glob('????-??/dext_reimbursement_workbook_????-??.review.json'))

    def states(self):
        result = {}
        for path in self.paths():
            month = validate_month(path.parent.name)
            if path.is_symlink(): raise ValueError('검토 기록의 심볼릭 링크는 편집할 수 없습니다.')
            state = json.loads(path.read_text())
            if not isinstance(state.get('overrides'), dict) or not isinstance(state.get('exported'), dict):
                raise ValueError(f'{month} 검토 기록을 확인해 주세요.')
            result[month] = state
        return result

    def fingerprint(self):
        with self.dashboard.connect() as con:
            transactions = [list(r) for r in con.execute('SELECT * FROM transactions ORDER BY id')]
            receipts = [list(r) for r in con.execute("SELECT a.sha256,a.original_name,o.origin_key,o.folder_month FROM assets a JOIN origins o USING(sha256) WHERE a.kind='receipt' ORDER BY a.sha256,o.origin_key")]
        reviews = [(str(p.relative_to(self.root)), digest_file(p), digest_file(p.with_suffix('').with_suffix('.xlsx'))) for p in self.paths()]
        return hash_json({'version': 1, 'transactions': transactions, 'receipts': receipts, 'reviews': reviews})

    def effective(self, sha, months, states):
        record_id = 'receipt:' + sha
        candidates = [m for m,s in states.items() if record_id in s['overrides'] or record_id in s['exported']]
        candidates.sort(key=lambda m: (record_id not in states[m]['overrides'], m))
        owner = candidates[0] if candidates else min(months) if months else None
        state = states.get(owner, {'exported':{}, 'overrides':{}})
        row = {**state['exported'].get(record_id, {}), **state['overrides'].get(record_id, {})}
        dates = {str(s['overrides'][record_id]['Date']) for s in states.values() if 'Date' in s['overrides'].get(record_id, {})}
        if len(dates) > 1: raise Conflict('같은 영수증에 서로 다른 날짜 수정이 있습니다. 기존 검토 기록을 먼저 확인해 주세요.')
        if dates: row['Date'] = next(iter(dates))
        return owner, row, bool(dates)

    def inventory(self):
        with self.dashboard.connect() as con:
            assets = [dict(r) for r in con.execute("SELECT * FROM assets WHERE kind='receipt' ORDER BY sha256")]
            for a in assets:
                a['months'] = [r[0] for r in con.execute('SELECT DISTINCT folder_month FROM origins WHERE sha256=? AND folder_month IS NOT NULL ORDER BY folder_month',(a['sha256'],))]
        return assets

    def cached_date(self, sha):
        cache=self.root/'data/extraction'/f'{sha}.json'
        if cache.exists():
            parsed=json.loads(cache.read_text())
            if parsed.get('sha256')==sha and parsed.get('version')==1:return valid_date(parsed.get('date'))
        return None

    def detail(self, sha, month):
        validate_month(month)
        self.dashboard.asset_path(sha)
        asset = next(a for a in self.inventory() if a['sha256'] == sha)
        states = self.states()
        owner, row, manual = self.effective(sha, asset['months'], states)
        if owner is None: owner = month
        displayed = valid_date(row.get('Date')) or self.cached_date(sha) or filename_date(asset['original_name'])
        events = [e for s in states.values() for e in s.get('events',[]) if e.get('id')=='receipt:'+sha and e.get('field')=='Date']
        return {'id':sha, 'name':asset['original_name'], 'owner_month':owner, 'date':displayed,
                'ocr_date':self.cached_date(sha),'filename_date':filename_date(asset['original_name']),
                'date_basis':'manual' if manual else 'workbook' if valid_date(row.get('Date')) else 'ocr' if self.cached_date(sha) else 'filename_hint',
                'manual':manual, 'revision':self.fingerprint(), 'reasons':REASONS,
                'history':sorted(events,key=lambda e:e['at'],reverse=True)[:12]}

    def save_date(self, sha, month, value, reason, note, revision):
        if not valid_date(value): raise ValueError('유효한 날짜를 입력해 주세요 (YYYY-MM-DD).')
        if reason not in REASONS: raise ValueError('수정 이유를 선택해 주세요.')
        if not isinstance(note,str) or len(note)>500: raise ValueError('메모는 500자 이내로 입력해 주세요.')
        with self.edit_lock:
            detail = self.detail(sha, month)
            if revision != detail['revision']: raise Conflict('다른 수정이나 수집이 반영됐습니다. 사진을 다시 열어 확인해 주세요.')
            owner = detail['owner_month']
            output = self.root/'results'/owner/f'dext_reimbursement_workbook_{owner}.xlsx'
            with review_session(output) as review:
                if revision != self.fingerprint(): raise Conflict('검토 기록이 변경됐습니다. 다시 열어주세요.')
                record_id = 'receipt:'+sha
                existing = review.data['overrides'].get(record_id,{}).get('Date')
                if existing != value:
                    review.set(record_id,'Date',value,'dashboard-date')
                    review.data['events'][-1].update(before=detail['date'],reason=reason,note=note,
                        filename=detail['name'],owner_month=owner,actor='user',before_basis=detail['date_basis'],
                        ocr_date=detail['ocr_date'],filename_date=detail['filename_date'])
                    backup_state(review)
                    review.save()
        self.dashboard.learning.schedule()
        return {'saved':True,'date':value,'owner_month':owner,'compare_month':value[:7],
                'pkm':self.dashboard.learning.status()}

    def ingest_saved_workbooks(self):
        # Read saved Excel edits into the same ledger, never write the workbook.
        for path in self.paths():
            output = path.with_suffix('').with_suffix('.xlsx')
            before = digest_file(path)
            with review_session(output) as review:
                encoded_before = json.loads(path.read_text())
                from .review_state import _encode
                if _encode(review.data) != encoded_before:
                    if digest_file(path) != before: raise Conflict('검토 기록이 바뀌었습니다.')
                    backup_state(review); review.save()

    def extract(self, asset):
        sha = asset['sha256']; path,_ = self.dashboard.asset_path(sha)
        cache = self.root/'data/extraction'/f'{sha}.json'
        if cache.exists():
            data=json.loads(cache.read_text())
            if data.get('version')==1 and data.get('sha256')==sha:
                if data.get('grab_version') == 1 or 'Booking ID' not in data.get('text',''):
                    return data
        if path.suffix.lower()=='.txt': text,confidence=path.read_text(encoding='utf-8'),1.0
        else:
            result=subprocess.run([str(self.dashboard.config.path_from_root('ocr_helper')),str(path)],check=True,capture_output=True,text=True,timeout=120)
            payload=json.loads(result.stdout);text=payload.get('text','');confidence=float(payload.get('average_confidence',0))
        fields=parse_receipt(text,ocr_confidence=confidence)
        data={'version':1,'sha256':sha,'text':text,'confidence':confidence,'date':fields.receipt_date.isoformat() if fields.receipt_date else None,
              'merchant':fields.merchant,'amount':fields.amount,'currency':fields.currency}
        if 'Booking ID' in text:
            data['grab_version']=1
            if fields.merchant=='Grab':
                data['ride_card']=fields.card_name
                data['ride_time']=fields.receipt_time.strftime('%H:%M') if fields.receipt_time else None
        cache.parent.mkdir(parents=True,exist_ok=True);atomic_json(cache,data)
        return data

    def reconcile(self, month):
        validate_month(month)
        with self.edit_lock: self.ingest_saved_workbooks()
        fingerprint=self.fingerprint();states=self.states();assets=self.inventory()
        rows=[];unreadable=[];considered=0
        self.job.update(total=len(assets),processed=0)
        for i,asset in enumerate(assets):
            sha=asset['sha256'];owner,baseline,manual=self.effective(sha,asset['months'],states)
            known=valid_date(baseline.get('Date')) or filename_date(asset['original_name'])
            # Unknown dates outside this folder are parsed too: no hidden cross-month omissions.
            if manual and known and known[:7]!=month:
                self.job['processed']=i+1;continue
            considered+=1
            try: parsed=self.extract(asset)
            except Exception as exc:
                unreadable.append({'id':sha,'name':asset['original_name'],'error':type(exc).__name__})
                self.job['processed']=i+1;continue
            date_value=valid_date(baseline.get('Date')) or parsed['date']
            if not date_value or date_value[:7]==month:
                row={'Receipt':asset['original_name'],'Date':date_value or '', 'Currency':parsed['currency'] or '',
                     'Net':parsed['amount'],'Class':'','Description':'','Calendar Match':'',**baseline}
                row.update(_receipt_id='receipt:'+sha,_merchant=baseline.get('Merchant') or parsed['merchant'],_sheet='Needs_Review')
                rows.append(row)
            self.job['processed']=i+1
        with self.dashboard.connect() as con:
            dbrows=con.execute('SELECT * FROM transactions WHERE substr(date,1,7)=? ORDER BY date,time,id',(month,)).fetchall()
        txns=[CardTransaction(r['source'],r['date'],r['time'],r['merchant'],float(r['amount']),r['currency'],r['status'],r['approval_no']) for r in dbrows]
        if len({transaction_id(t) for t in txns})!=len(txns): raise ValueError('카드 거래 ID가 중복되어 재대조를 중단했습니다. 원본 내역 확인이 필요합니다.')
        compared=compare_cards_to_receipts(txns,rows,float(self.dashboard.config.data.get('tax',{}).get('rate',.22)))
        groups=[_candidate_receipts(t,rows) if not _is_excluded_transaction(t) else [] for t in txns]
        usage=Counter(_receipt_key(r) for group in groups for r in group)
        results=[];state=states.get(month,{'exported':{},'overrides':{}})
        for txn,values,group in zip(txns,compared,groups):
            record_id=transaction_id(txn)
            saved={**state['exported'].get(record_id,{}),**state['overrides'].get(record_id,{})}
            result=dict(zip(CARD_COMPARE_DISPLAY_HEADERS,values))
            unique=group[0] if len(group)==1 and usage[_receipt_key(group[0])]==1 else None
            result.update(id=record_id,receipt_id=unique['_receipt_id'][8:] if unique else None,
                candidates=[r['_receipt_id'][8:] for r in group],Decision=saved.get('Decision','Undecided'),Uploaded=saved.get('Uploaded','☐'),Note=saved.get('Note',''))
            results.append(result)
        if self.fingerprint()!=fingerprint: raise Conflict('대조 중 자료나 수정값이 바뀌었습니다. 최신 값으로 다시 대조해 주세요.')
        unresolved=[r['_receipt_id'][8:] for r in rows if not r.get('Date') or r.get('Net') in (None,'') or not r.get('Currency')]
        report={'month':month,'at':datetime.now(timezone.utc).isoformat(),'fingerprint':fingerprint,
                'rows':results,'receipts_considered':considered,'receipt_rows':len(rows),'unreadable':unreadable,
                'unresolved_receipts':unresolved,'incomplete':bool(unreadable or unresolved) or not txns,'counts':dict(Counter(r['Compare Status'] for r in results)),
                'scope':'거래월 기준 · 다른 폴더의 해당 날짜 영수증 포함 · 기존 엑셀은 그대로 보존'}
        with self.edit_lock:
            if self.fingerprint()!=fingerprint: raise Conflict('대조 결과 저장 직전에 수정값이 바뀌었습니다. 다시 대조해 주세요.')
            target=self.folder/f'{month}.json'
            if target.exists():
                history=self.folder/'history';history.mkdir(exist_ok=True)
                shutil.copy2(target,history/f'{month}-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")}.json')
            atomic_json(target,report)
        self.dashboard.learning.schedule()
        return report

    def start(self, month):
        validate_month(month)
        if not self.job_lock.acquire(blocking=False): raise Conflict('다른 재대조가 진행 중입니다. 완료 후 다시 실행해 주세요.')
        self.job={'status':'running','month':month,'processed':0,'total':0}
        def run():
            try:
                report=self.reconcile(month)
                self.job.update(status='complete',at=report['at'],incomplete=report['incomplete'])
            except Exception as error:
                self.job.update(status='failed',error=str(error) if isinstance(error,(ValueError,Conflict)) else '재대조하지 못했습니다. 기존 결과와 수정 기록은 보존됩니다.')
                (self.folder/'last-error.txt').write_text(type(error).__name__+': '+str(error))
            finally:self.job_lock.release()
        threading.Thread(target=run,daemon=True).start()
        return dict(self.job)

    def result(self, month):
        validate_month(month);path=self.folder/f'{month}.json'
        result=json.loads(path.read_text()) if path.exists() else None
        if result: result['stale']=result['fingerprint']!=self.fingerprint()
        return {'job':dict(self.job),'result':result}
