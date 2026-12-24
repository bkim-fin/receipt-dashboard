"""Derived autofill drafts and explicit monthly delivery milestones.

No inferred value is written into the user's review ledger or existing Excel.
"""
from collections import Counter
from datetime import datetime, timezone
import csv
import fcntl
import io
import json
import math
import re
import threading
import time

from .card_compare import CardTransaction, _merchant_agrees, _class_for_merchant
from .collection import atomic_json
from .settlement_guide import guide
from .dashboard import Conflict, hash_json, validate_month, valid_date, filename_date

LABELS={'complete':'자동 작성 완료','review':'내가 확인할 것','missing':'자료 부족'}

def now():return datetime.now(timezone.utc).isoformat()

def amount(value):
    try:return value not in ('',None) and math.isfinite(float(value)) and float(value)>0
    except (TypeError,ValueError):return False

def saved_record(state,record_id):
    return {**state.get('exported',{}).get(record_id,{}),**state.get('overrides',{}).get(record_id,{})}

class AutoWorkflow:
    def __init__(self,dashboard):
        self.dashboard=dashboard;self.root=dashboard.root
        self.folder=self.root/'data/auto_drafts';self.folder.mkdir(parents=True,exist_ok=True)
        self.job={'status':'waiting'};self.lock=threading.Lock();self.last_key=None;self.last_attempt=0
        self.milestones=self.root/'data/workflow';self.milestones.mkdir(parents=True,exist_ok=True)

    def build(self,month,report):
        """Fill only absent values; retain explicit blanks as deliberate user edits."""
        review=self.dashboard.review;states=review.states();state=states.get(month,{})
        assets=review.inventory();items=[];rows=report['rows'];candidates={}
        for card in rows:
            for sha in card['candidates']:candidates.setdefault(sha,[]).append(card)
        evidence={}
        for asset in assets:
            sha=asset['sha256'];rid='receipt:'+sha
            owner,baseline,_=review.effective(sha,asset['months'],states)
            parsed={};error=None
            try:parsed=review.extract(asset)
            except Exception as exc:error=type(exc).__name__
            overrides=states.get(owner,{}).get('overrides',{}).get(rid,{})
            # effective() includes global Date edits from another month owner.
            if any('Date' in s.get('overrides',{}).get(rid,{}) for s in states.values()):
                overrides={**overrides,'Date':baseline.get('Date')}
            values=dict(baseline);sources={k:'사용자 수정' if k in overrides else '기존 작업표' for k in baseline}
            defaults={'Date':parsed.get('date'),'Merchant':parsed.get('merchant'),'Currency':parsed.get('currency'),'Net':parsed.get('amount')}
            for key,value in defaults.items():
                if key not in overrides and values.get(key) in (None,'') and value not in (None,''):
                    values[key]=value;sources[key]='로컬 OCR'
            if month not in asset['months'] and str(values.get('Date',''))[:7]!=month and sha not in candidates:continue
            related=candidates.get(sha,[]);card=related[0] if len(related)==1 and related[0]['receipt_id']==sha else None
            card_saved=saved_record(state,card['id']) if card else {}
            # Description is a factual merchant label, never an invented business purpose.
            merchant=values.get('Merchant') or ''
            description=str(merchant)
            if merchant=='Grab' and parsed.get('grab_version'):
                description='Grab ride'
                if parsed.get('ride_time'): description+=' · '+parsed['ride_time']
                if parsed.get('ride_card') and 'Note' not in values and 'Note' not in overrides:
                    values['Note']=parsed['ride_card']
                    sources['Note']='Grab'
            for key,value in {'Class':_class_for_merchant(str(merchant)),'Description':description}.items():
                if key not in overrides and values.get(key) in (None,'') and value:
                    values[key]=value;sources[key]='거래처 기준 제안' if key=='Class' else '거래처 이름'
            decision=baseline.get('Decision',card_saved.get('Decision','Undecided'))
            uploaded=baseline.get('Uploaded',card_saved.get('Uploaded','☐'))
            values.setdefault('Decision',decision);values.setdefault('Uploaded',uploaded)
            missing=[key for key in ('Date','Merchant','Currency','Net') if not values.get(key)]
            if not valid_date(values.get('Date')) and 'Date' not in missing:missing.append('Date')
            if not re.fullmatch(r'[A-Z]{3}',str(values.get('Currency',''))) and 'Currency' not in missing:missing.append('Currency')
            if not amount(values.get('Net')) and 'Net' not in missing:missing.append('Net')
            bucket='review';reason='카드 연결 또는 작성값 확인 필요'
            if error:bucket='missing';reason='원본을 읽지 못함 · '+error
            elif missing:bucket='missing';reason='필수값 확인 필요: '+', '.join(missing)
            elif related and card is None:reason='영수증·카드 연결 후보가 여러 개'
            elif card:
                txn=CardTransaction(card['Card Source'],card['Card Date'],card['Card Time'],card['Card Merchant'],float(card['Card Net']),card['Currency'],'')
                exact=values['Date']==txn.date and values['Currency']==txn.currency and abs(float(values['Net'])-txn.amount)<.005
                merchant_ok=_merchant_agrees(txn,{'_merchant':merchant})
                # A user's edited card amounts/dates are never silently flattened into OCR.
                conflict=any(k in card_saved and card_saved[k] not in (None,'') and str(card_saved[k])!=str(values.get(k)) for k in ('Date','Currency'))
                if amount(card_saved.get('Net')) and abs(float(card_saved['Net'])-float(values['Net']))>=.005:conflict=True
                trusted=all(sources.get(k)!='로컬 OCR' for k in ('Date','Merchant','Currency','Net')) or float(parsed.get('confidence') or 0)>=.85
                if exact and merchant_ok and trusted and not conflict:
                    bucket='complete';reason='기본값 작성 · 날짜/통화/금액/거래처 일대일 연결'
                else:reason='환산·거래처·인식 신뢰도 또는 기존 수정값 확인 필요'
                if card['Compare Status']=='PDF Needed':bucket='missing';reason='텍스트 확보 · 원본 PDF 필요'
            elif not rows:bucket='missing';reason='영수증 기본값 작성 · 해당 월 카드내역 필요'
            if valid_date(values.get('Date')) and values['Date'][:7]!=month:
                bucket='review';reason='수집 월과 거래월이 다름 · 수정값 유지'
            hint=filename_date(asset['original_name'])
            if bucket=='complete' and hint and hint!=values.get('Date') and 'Date' not in overrides:
                bucket='review';reason='영수증 날짜와 파일명 날짜가 다름 · 날짜 확인 필요'
            if decision in {'Personal','Duplicate'} and not error:
                bucket='complete';reason='기존 제외 판단 유지 · 청구 대상 아님'
            if decision=='Hold':bucket='review';reason='사용자가 보류한 항목'
            item={'id':rid,'kind':'receipt','name':asset['original_name'],'bucket':bucket,'reason':reason,
                'fields':values,'sources':sources,'card_id':card['id'] if card else None,'saved_card_fields':card_saved,
                'candidate_cards':[r['id'] for r in related],'owner_month':owner,'missing_fields':missing}
            evidence[rid]=parsed
            protected=set(baseline)|set(overrides)|set(card_saved)
            self.dashboard.dext_learning.apply(month,item,protected)
            items.append(item)
        for card in rows:
            if card['candidates']:continue
            saved=saved_record(state,card['id'])
            fields={'Date':card['Card Date'],'Merchant':card['Card Merchant'],'Currency':card['Currency'],'Net':card['Card Net'],
                    'Class':card['Class'],'Description':card['Card Merchant'],'Decision':'Undecided','Uploaded':'☐',**saved}
            bucket='missing' if card['Compare Status'] in {'Missing','PDF Needed'} or fields['Decision']=='Claim' else 'review'
            reason='연결된 영수증 필요' if bucket=='missing' else '업무·개인 여부 또는 영수증 연결 확인'
            if fields['Decision'] in {'Personal','Duplicate'}:bucket='complete';reason='기존 제외 판단 유지 · 청구 대상 아님'
            if fields['Decision']=='Hold':bucket='review';reason='사용자가 보류한 항목'
            item={'id':card['id'],'kind':'card','name':card['Card Merchant'],'bucket':bucket,'reason':reason,
                'fields':fields,'sources':{k:'기존 판단·수정' if k in saved else '카드내역' for k in fields},'candidate_cards':[]}
            self.dashboard.dext_learning.apply(month,item,set(saved))
            items.append(item)
        counts={key:sum(i['bucket']==key for i in items) for key in LABELS}
        return {'version':1,'month':month,'at':now(),'fingerprint':report['fingerprint'],'rules_revision':self.dashboard.dext_learning.revision(),'items':items,'counts':counts,'guide':guide(items,rows,evidence),
                'total':len(items),'basis':'영수증 파일과 후보 연결이 없는 카드 거래를 각각 1항목으로 집계. 자동 작성 완료는 기본값 작성이며 청구 승인·Dext 업로드 완료가 아닙니다.'}

    def run_once(self,force=False):
        if self.dashboard.scan_state.get('status')=='running':return False
        if not self.lock.acquire(False):return False
        review=self.dashboard.review
        try:
            with (self.folder/'worker.lock').open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return False
                key=review.fingerprint();rules_revision=self.dashboard.dext_learning.revision()
                cache_key=hash_json([key,rules_revision])
                if not force and cache_key==self.last_key:return False
                if not force and cache_key==getattr(self,'attempt_key',None) and time.monotonic()-self.last_attempt<60:return False
                if not review.job_lock.acquire(False):return False
                self.attempt_key=cache_key;self.last_attempt=time.monotonic()
                try:
                    with review.edit_lock:review.ingest_saved_workbooks()
                    key=review.fingerprint()
                    with self.dashboard.connect() as con:
                        months={r[0] for r in con.execute('SELECT DISTINCT substr(date,1,7) FROM transactions')}
                    for a in review.inventory():
                        months.update(a['months'])
                        # Receipt_Drop may contain files outside a month folder.
                        # Derive a month without moving or relabeling their origins.
                        try:
                            parsed=review.extract(a)
                            if valid_date(parsed.get('date')):months.add(parsed['date'][:7])
                        except Exception:pass # individual failures stay visible in month drafts
                    for state in review.states().values():
                        for group in ('exported','overrides'):
                            months.update(r['Date'][:7] for rid,r in state[group].items() if rid.startswith('receipt:') and valid_date(r.get('Date')))
                    for month in sorted(months):
                        validate_month(month);self.job={'status':'running','month':month,'started_at':now()}
                        review.job={'status':'running','month':month,'processed':0,'total':0,'automatic':True}
                        report=review.reconcile(month);draft=self.build(month,report)
                        with review.edit_lock:
                            if review.fingerprint()!=key or self.dashboard.dext_learning.revision()!=rules_revision:raise Conflict('작성 중 자료나 수정값이 바뀌었습니다. 다음 확인 때 다시 작성합니다.')
                            atomic_json(self.folder/f'{month}.json',draft)
                        review.job.update(status='complete',at=report['at'])
                    self.last_key=hash_json([key,rules_revision]);self.dashboard.learning.schedule();self.job={'status':'complete','at':now()}
                    return True
                except Exception as exc:
                    self.job={'status':'failed','error':str(exc),'at':now()}
                    review.job.update(status='failed',error='자동 작성 보류 · 기존 결과와 수정값은 보존됩니다.')
                    return False
                finally:review.job_lock.release()
        finally:self.lock.release()

    def start(self):
        def loop():
            last_scan=0
            while True:
                try:
                    if time.monotonic()-last_scan>=60:
                        self.dashboard.start_scan();last_scan=time.monotonic()
                    self.run_once()
                except Exception as exc:self.job={'status':'failed','error':str(exc),'at':now()}
                threading.Event().wait(10)
        threading.Thread(target=loop,daemon=True).start()

    def get(self,month):
        validate_month(month);path=self.folder/f'{month}.json'
        draft=json.loads(path.read_text()) if path.exists() else None
        if draft:draft['stale']=draft['fingerprint']!=self.dashboard.review.fingerprint() or draft.get('rules_revision')!=self.dashboard.dext_learning.revision()
        return {'job':dict(self.job),'data':draft}

    def csv(self,month):
        draft=self.get(month)['data']
        if not draft or draft['stale']:raise Conflict('최신 자동 작성을 기다려 주세요.')
        output=io.StringIO();writer=csv.writer(output)
        keys=['Date','Merchant','Category','Class','Description','Currency','Net','Total','Tax','Decision','Uploaded','Note']
        writer.writerow(['상태','Record ID','자료',*keys,'연결 카드의 기존 값','확인할 내용'])
        for item in draft['items']:
            values=[LABELS[item['bucket']],item['id'],item['name'],*[item['fields'].get(k,'') for k in keys],json.dumps(item.get('saved_card_fields',{}),ensure_ascii=False),item['reason']]
            writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in values])
        return '\ufeff'+output.getvalue()

    def delivery(self,month):
        validate_month(month);path=self.milestones/f'{month}.json'
        saved=json.loads(path.read_text()) if path.exists() else {'events':[]}
        draft=self.get(month)['data'];final=saved.get('final_dext')
        # Once supplied, the final Dext workbook and explicitly confirmed total
        # become the invoice basis, including months with no local OCR draft.
        material=hash_json({k:final[k] for k in ('sha256','amount','currency')}) if final else hash_json(draft['items']) if draft else None
        ready=bool(final or (draft and draft['items'] and not draft['stale']))
        done=bool(ready and saved.get('dext',{}).get('complete') and saved['dext'].get('material')==material)
        invoice=saved.get('invoice',{'status':'not_started','reference':''})
        sent_path=self.root/'data/invoices/sent-confirmations.json'
        prior_sent=json.loads(sent_path.read_text()).get(month) if sent_path.exists() else None
        closeout_path=self.root/'data/settlements'/f'{month}.json'
        if closeout_path.exists():prior_sent=json.loads(closeout_path.read_text()).get('sent') or prior_sent
        return {'dext_complete':done,'dext_recorded':bool(saved.get('dext',{}).get('complete')),
                'prior_invoice_sent':prior_sent,
                'can_confirm':ready,'invoice':invoice,'invoice_current':done and invoice.get('material')==material,
                'revision':hash_json([saved,material,self.dashboard.review.fingerprint()]),'material':material,'events':saved['events'][-10:]}

    def save_delivery(self,month,action,revision,invoice_status=None,reference=''):
        validate_month(month)
        with (self.milestones/f'{month}.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            current=self.delivery(month)
            if revision!=current['revision']:raise Conflict('자료나 완료 기록이 바뀌었습니다. 새로 확인해 주세요.')
            path=self.milestones/f'{month}.json';saved=json.loads(path.read_text()) if path.exists() else {'events':[]}
            if action=='confirm_dext':
                if not current['can_confirm']:raise Conflict('자료의 최신 자동 작성을 먼저 기다려 주세요.')
                saved['dext']={'complete':True,'material':current['material'],'at':now(),'source':'user_confirmation'}
            elif action=='reopen_dext':saved['dext']={'complete':False,'at':now()}
            elif action=='invoice':
                if not current['dext_complete']:raise Conflict('Dext 완료 확인 후 Invoice 단계를 진행해 주세요.')
                if invoice_status not in {'not_started','in_progress','complete'}:raise ValueError('Invoice 상태를 선택해 주세요.')
                if not isinstance(reference,str) or len(reference)>1000:raise ValueError('기록은 1000자 이내로 작성해 주세요.')
                if invoice_status=='complete' and not reference.strip():raise ValueError('작성한 Invoice의 파일명 또는 링크를 남겨 주세요.')
                saved['invoice']={'status':invoice_status,'reference':reference.strip(),'material':current['material'],'at':now()}
            else:raise ValueError('지원하지 않는 단계입니다.')
            saved['events'].append({'at':now(),'action':action,'invoice_status':invoice_status,'reference':reference,'material':current['material']})
            atomic_json(path,saved)
            return self.delivery(month)
