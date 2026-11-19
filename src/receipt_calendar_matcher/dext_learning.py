"""Append-only local correction evidence; only explicit UI confirmations become rules.

Aside is a read-only artifact source, not a live Dext API. Unknown provenance and
missing values are retained as unknown. No review ledger or source is written.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
from zoneinfo import ZoneInfo

from .collection import atomic_json

FIELDS = ('Date', 'Category', 'Class', 'Description', 'Net', 'Tax', 'Total', 'Currency', 'Decision', 'Document reference', 'Note')
MONEY = {'Net', 'Tax', 'Total'}
UNKNOWN = '미확인 · 원문에 기록 없음'

def dump(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
def digest(value): return hashlib.sha256(dump(value).encode()).hexdigest()
def now(): return datetime.now(timezone.utc).isoformat()
def timestamp(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None: raise ValueError('시간대가 포함된 시각이 필요합니다.')
    return parsed.astimezone(timezone.utc).isoformat()

def value_for(field, value):
    if value is None: return None
    if not isinstance(value, (str, int, float)) or isinstance(value, bool): raise ValueError('지원하지 않는 수정값입니다.')
    value = str(value).strip()
    if len(value) > 2000: raise ValueError('수정값이 너무 깁니다.')
    if field in MONEY:
        try: number = Decimal(value.replace(',', ''))
        except InvalidOperation: raise ValueError('금액 형식을 확인해 주세요.')
        if not number.is_finite(): raise ValueError('유한한 금액이 필요합니다.')
        return format(number.normalize(), 'f')
    if field == 'Date':
        for fmt in ('%Y-%m-%d', '%d %b %Y'):
            try: return datetime.strptime(value, fmt).date().isoformat()
            except ValueError: pass
        raise ValueError('거래일 형식을 확인해 주세요.')
    if field == 'Currency' and not re.fullmatch('[A-Z]{3}', value): raise ValueError('통화 코드가 필요합니다.')
    if field == 'Decision' and value not in {'Claim','Personal','Duplicate','Hold','Undecided'}: raise ValueError('판단 값을 확인해 주세요.')
    return value

def identity(url):
    match = re.search(r'/expense-reports/(?:inbox|approvals|archive)/([^/?]+)/details/items/([^/?]+)', str(url))
    if not match: raise ValueError('Dext 청구/항목 ID가 없습니다.')
    return match.groups()

def parse_artifact(data):
    """Only observed, schema-checked exports. List absence never means exclusion."""
    if isinstance(data, dict) and data.get('schema') == 'receipt-dext-corrections/v1':
        events = []
        for item in data.get('events', []):
            if item.get('field') not in FIELDS: raise ValueError('알 수 없는 수정 필드')
            for key in ('claim_id','item_id','before','after','at'):
                if key not in item: raise ValueError('수정 전후/항목/시각 필수 항목 누락')
            if not all(isinstance(item[k], str) and item[k] for k in ('claim_id','item_id')): raise ValueError('항목 ID 누락')
            field = item['field']
            events.append({'claim':item['claim_id'], 'item':item['item_id'], 'at':timestamp(item['at']),
                'field':field, 'before':value_for(field,item['before']), 'after':value_for(field,item['after']),
                'reason':str(item.get('reason') or UNKNOWN)[:2000], 'actor':str(item.get('actor') or 'unknown')[:100],
                'merchant':str(item.get('merchant') or ''), 'currency':str(item.get('currency') or ''),
                'kind':'reported_edit', 'external_id':str(item.get('event_id') or '')})
        if not events: raise ValueError('수정 사건이 비어 있습니다.')
        return [], events
    observations = []
    if isinstance(data, list) and data and isinstance(data[0],dict) and 'fields' in data[0]:
        aliases = {'Supplier':'Merchant','AmountCurrency':'Currency','Net amount':'Net','Tax amount':'Tax','Total amount':'Total'}
        for row in data:
            claim, item = identity(row.get('url')); raw = row['fields']; fields = {}
            for key, value in raw.items():
                key = aliases.get(key,key)
                if key not in (*FIELDS,'Merchant'): continue
                if key == 'Currency': value = str(value).split(' ')[0]
                # A dash is a displayed blank, not an invented value.
                if value == '-': value = None if key in MONEY or key == 'Date' else ''
                fields[key] = value_for(key,value)
            observations.append({'claim':claim,'item':item,'at':timestamp(row['capturedAt']),'fields':fields})
    elif isinstance(data, dict) and 'capturedAt' in data and isinstance(data.get('rows'),list):
        header = next((r['cells'] for r in data['rows'] if 'Supplier' in r.get('cells',[]) and 'Description' in r['cells']),None)
        required = ['Supplier','Date','Category','Description','Net (USD)','Tax (USD)','Total (USD)']
        if header is None or not all(k in header for k in required): raise ValueError('Dext 표 형식 변경: 확인 필요')
        for row in data['rows']:
            links = [l.get('href') for l in row.get('links',[]) if '/items/' in str(l.get('href'))]
            if not links: continue
            claim,item = identity(links[0]); cells = row['cells']
            if len(cells)!=len(header): raise ValueError('Dext 표 열 개수 불일치')
            fields = {k:value_for(k,cells[header.index(h)]) for k,h in [('Merchant','Supplier'),('Date','Date'),('Category','Category'),('Description','Description')]}
            currencies = set()
            for key in ('Net','Tax','Total'):
                displayed = cells[header.index(key+' (USD)')].strip().splitlines()
                if len(displayed)==2:
                    match=re.fullmatch(r'([A-Z]{3})\s+([\d,.-]+)', displayed[1].strip())
                    if not match: raise ValueError('원통화 금액 형식 변경')
                    currency, number=match.groups()
                elif len(displayed)==1: currency,number='USD',displayed[0]
                else: raise ValueError('통화/금액 확인 필요')
                currencies.add(currency);fields[key]=value_for(key,number)
            if len(currencies)!=1: raise ValueError('원통화 불일치')
            fields['Currency']=currencies.pop()
            observations.append({'claim':claim,'item':item,'at':timestamp(data['capturedAt']),'fields':fields})
    else: raise ValueError('지원하지 않는 기록 형식 · 구조화된 수정 내보내기 필요')
    if not observations: raise ValueError('읽을 수 있는 Dext 항목이 없습니다.')
    return observations, []

class DextLearning:
    def __init__(self, dashboard):
        self.dashboard=dashboard;self.root=dashboard.root
        self.folder=self.root/'pkm/dext';self.folder.mkdir(parents=True,exist_ok=True)
        self.inbox=self.root/'inbox/aside';self.inbox.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'data/dext_learning.sqlite3';self.scan_lock=threading.Lock()
        with self.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS sources(hash TEXT PRIMARY KEY, path TEXT, imported_at TEXT);
                CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY, claim TEXT, item TEXT, at TEXT, payload TEXT, source_hash TEXT);
                CREATE INDEX IF NOT EXISTS obs_item ON observations(claim,item,at);
                CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS annotations(id INTEGER PRIMARY KEY, event_id TEXT, reason TEXT, at TEXT);
                CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS rule_actions(id INTEGER PRIMARY KEY, rule_id TEXT, action TEXT, reason TEXT, at TEXT);
                CREATE TABLE IF NOT EXISTS applications(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempts(path TEXT PRIMARY KEY, hash TEXT, status TEXT, error TEXT);
            ''')
            for table in ('sources','observations','events','annotations','rules','rule_actions','applications'):
                for op in ('UPDATE','DELETE'):
                    con.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'immutable evidence'); END")
    @contextmanager
    def connect(self):
        con=sqlite3.connect(self.path,timeout=30);con.row_factory=sqlite3.Row
        try:
            with con: yield con
        finally: con.close()
    def _event(self,con,event):
        event['id']=digest(event)
        con.execute('INSERT OR IGNORE INTO events VALUES(?,?)',(event['id'],dump(event)))
    def import_file(self,path):
        raw=path.read_bytes()
        if len(raw)>20*1024*1024: raise ValueError('기록이 너무 큽니다.')
        sha=hashlib.sha256(raw).hexdigest()
        with self.connect() as con:
            if con.execute('SELECT 1 FROM sources WHERE hash=?',(sha,)).fetchone(): return 0
        observations,events=parse_artifact(json.loads(raw))
        archive=self.folder/'sources';archive.mkdir(exist_ok=True);destination=archive/(sha+'.json')
        try:
            with destination.open('xb') as out: out.write(raw)
        except FileExistsError:
            if destination.read_bytes()!=raw: raise ValueError('보존 원문 해시 충돌')
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            if con.execute('SELECT 1 FROM sources WHERE hash=?',(sha,)).fetchone():return 0
            count=con.execute('SELECT count(*) FROM events').fetchone()[0]
            for obs in sorted(observations,key=lambda o:o['at']):
                oid=digest(obs)
                if con.execute('SELECT 1 FROM observations WHERE id=?',(oid,)).fetchone():continue
                previous=con.execute('SELECT * FROM observations WHERE claim=? AND item=? AND at<? ORDER BY at DESC,id DESC LIMIT 1',(obs['claim'],obs['item'],obs['at'])).fetchone()
                con.execute('INSERT INTO observations VALUES(?,?,?,?,?,?)',(oid,obs['claim'],obs['item'],obs['at'],dump(obs),sha))
                pairs=[]
                if previous: pairs.append((dict(previous),{'id':oid,'payload':dump(obs),'source_hash':sha}))
                following=con.execute('SELECT * FROM observations WHERE claim=? AND item=? AND at>? ORDER BY at,id LIMIT 1',(obs['claim'],obs['item'],obs['at'])).fetchone()
                if following:pairs.append(({'id':oid,'payload':dump(obs),'source_hash':sha},dict(following)))
                for prior,later in pairs:
                    before=json.loads(prior['payload'])['fields'];after=json.loads(later['payload'])
                    for field in FIELDS:
                        if field in before and field in after['fields'] and before[field]!=after['fields'][field]:
                            self._event(con,{'claim':after['claim'],'item':after['item'],'at':after['at'],'field':field,
                                'before':before[field],'after':after['fields'][field],'reason':UNKNOWN,'actor':'unknown',
                                'merchant':after['fields'].get('Merchant',''),'currency':after['fields'].get('Currency',''),
                                'kind':'observed_difference','source_hash':later['source_hash'],'before_source_hash':prior['source_hash'],
                                'before_observation':prior['id'],'after_observation':later['id']})
            for event in events:
                # Semantic identity avoids duplicate records in re-exported files.
                event['evidence_key']=digest(event);event['source_hash']=sha
                prior=con.execute("SELECT 1 FROM events WHERE json_extract(payload,'$.evidence_key')=?",(event['evidence_key'],)).fetchone()
                if not prior:self._event(con,event)
            con.execute('INSERT INTO sources VALUES(?,?,?)',(sha,str(path),now()))
            return con.execute('SELECT count(*) FROM events').fetchone()[0]-count
    def paths(self):
        result=list(self.inbox.glob('dext-corrections*.json'))
        config=self.folder/'aside-config.json'
        if config.exists():
            sessions=Path(json.loads(config.read_text())['sessions_root']).expanduser().resolve()
            if sessions==self.root or self.root in sessions.parents: raise ValueError('수집 산출물을 입력 폴더로 지정할 수 없습니다.')
            for session in sessions.iterdir():
                if not session.is_dir() or session.is_symlink():continue
                tmp=session/'tmp'
                for pattern in ('*claim*list*.json','*claim*details*.json','dext-corrections*.json'):
                    result.extend(tmp.glob(pattern))
        return sorted(set(p for p in result if p.is_file() and not p.is_symlink()),key=lambda p:(p.stat().st_mtime,str(p)))
    def scan(self):
        if not self.scan_lock.acquire(False):return False
        changed=False;added=0
        try:
            for path in self.paths():
                sha='v2:'+hashlib.sha256(path.read_bytes()).hexdigest()
                with self.connect() as con:previous=con.execute('SELECT * FROM attempts WHERE path=?',(str(path),)).fetchone()
                if previous and previous['hash']==sha:continue
                try:added+=self.import_file(path);status,error='ok',''
                except (ValueError,KeyError,TypeError,IndexError) as exc:status,error='needs_review',str(exc)
                with self.connect() as con:con.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?,?)',(str(path),sha,status,error))
                changed=True
            atomic_json(self.folder/'scan-status.json',{'at':now(),'added_events':added,'status':'checked'})
            return changed
        except Exception as exc:
            atomic_json(self.folder/'scan-status.json',{'at':now(),'status':'failed','error':str(exc)})
            raise
        finally:self.scan_lock.release()
    def events(self):
        with self.connect() as con:
            events=[json.loads(r[0]) for r in con.execute('SELECT payload FROM events')]
            annotations={r['event_id']:dict(r) for r in con.execute('SELECT * FROM annotations ORDER BY id')}
        for e in events:
            e['observation_only']=e['kind']=='observed_difference' and (e['before'] is None or e['after'] is None or ' '.join(str(e['before']).split())==' '.join(str(e['after']).split()))
            if e['id'] in annotations:e['annotation']=annotations[e['id']]
        return sorted(events,key=lambda e:(e['at'],e['id']))
    def rules(self):
        with self.connect() as con:
            rules=[json.loads(r[0]) for r in con.execute('SELECT payload FROM rules ORDER BY rowid')]
            actions={r['rule_id']:dict(r) for r in con.execute('SELECT * FROM rule_actions ORDER BY id')}
        for rule in rules:rule['active']=actions.get(rule['id'],{}).get('action')!='disable'
        return rules
    def revision(self):return digest(self.rules())
    def status(self):
        events=self.events();rules=self.rules()
        with self.connect() as con:
            counts={t:con.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('sources','observations','applications')}
            issues=[dict(r) for r in con.execute("SELECT path,error FROM attempts WHERE status!='ok'")]
        scan=self.folder/'scan-status.json'
        return {**counts,'events':len(events),'recent':events[-100:][::-1], 'rules':rules,'revision':self.revision(),
                'substantive_events':sum(not e['observation_only'] for e in events),
                'unknown_reasons':sum(e['reason']==UNKNOWN and not e.get('annotation') for e in events),'issues':issues,
                'scan':json.loads(scan.read_text()) if scan.exists() else {},'configured':(self.folder/'aside-config.json').exists()}
    def annotate(self,event_id,reason):
        if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValueError('수정 이유를 입력해 주세요.')
        with self.connect() as con:
            if not con.execute('SELECT 1 FROM events WHERE id=?',(event_id,)).fetchone():raise ValueError('수정 사건이 없습니다.')
            con.execute('INSERT INTO annotations(event_id,reason,at) VALUES(?,?,?)',(event_id,reason.strip(),now()))
    def confirm_rule(self,data):
        from .dashboard import validate_month
        if data.get('confirmation')!='user_confirmed':raise ValueError('사용자의 명시적 확정이 필요합니다.')
        if data.get('revision')!=self.revision():raise ValueError('규칙이 변경됐습니다. 다시 확인해 주세요.')
        field=data.get('field');match=data.get('match');reason=data.get('reason');month=validate_month(data.get('from_month'))
        if field not in FIELDS:raise ValueError('지원하지 않는 필드입니다.')
        if not isinstance(match,dict) or set(match)!={'Merchant','Currency'} or not str(match['Merchant']).strip():raise ValueError('거래처와 통화의 정확한 일치 조건이 필요합니다.')
        match={'Merchant':str(match['Merchant']).strip(),'Currency':value_for('Currency',match['Currency'])}
        if not match['Currency']:raise ValueError('통화가 필요합니다.')
        if month<=datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m'):raise ValueError('다음 달 이후 정산부터 적용해 주세요. 과거 정산은 보존합니다.')
        if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValueError('확정 이유가 필요합니다.')
        value=value_for(field,data.get('value'))
        if value is None:raise ValueError('규칙의 수정값이 필요합니다.')
        evidence=data.get('event_id')
        if evidence and not any(e['id']==evidence for e in self.events()):raise ValueError('근거 사건이 없습니다.')
        rule={'field':field,'value':value,'match':match,'from_month':month,'reason':reason.strip(),'event_id':evidence,
              'confirmed_at':now(),'confirmed_by':'dashboard_user','scope':'future_drafts_only'}
        rule['id']=digest(rule)
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            if data.get('revision')!=self.revision():raise ValueError('규칙이 변경됐습니다. 다시 확인해 주세요.')
            con.execute('INSERT INTO rules VALUES(?,?)',(rule['id'],dump(rule)))
        return rule
    def disable_rule(self,rule_id,reason):
        if not isinstance(reason,str) or not reason.strip():raise ValueError('중지 이유가 필요합니다.')
        with self.connect() as con:
            if not con.execute('SELECT 1 FROM rules WHERE id=?',(rule_id,)).fetchone():raise ValueError('규칙이 없습니다.')
            con.execute('INSERT INTO rule_actions(rule_id,action,reason,at) VALUES(?,?,?,?)',(rule_id,'disable',reason[:2000],now()))
    def apply(self,month,item,protected):
        """Only derived drafts; every applicable rule has a durable outcome record."""
        fields=item['fields'];groups={}
        for rule in self.rules():
            if rule['active'] and month>=rule['from_month'] and all(str(fields.get(k,''))==v for k,v in rule['match'].items()):
                groups.setdefault(rule['field'],[]).append(rule)
        outcomes=[]
        for field,rules in groups.items():
            before=fields.get(field);values={dump(r['value']) for r in rules}
            status='protected' if field in protected else 'conflict' if len(values)>1 else 'applied'
            if status=='applied':
                fields[field]=rules[0]['value'];item['sources'][field]='사용자 확정 규칙 '+rules[0]['id'][:8]
            for rule in rules:
                outcome={'month':month,'record_id':item['id'],'rule_id':rule['id'],'field':field,'before':before,'after':fields.get(field),
                         'status':status,'reason':rule['reason']}
                oid=digest(outcome)
                with self.connect() as con:con.execute('INSERT OR IGNORE INTO applications VALUES(?,?)',(oid,dump(outcome)))
                outcomes.append(outcome)
        if outcomes:
            item['rule_applications']=outcomes;item['bucket']='review'
            item['reason']+=' · 확정 규칙 반영/기존값 보호 결과 확인'
        return item
    def project(self):
        snapshot={'version':1,'events':self.events(),'rules':self.rules()}
        with self.connect() as con:snapshot['applications']=[json.loads(r[0]) for r in con.execute('SELECT payload FROM applications ORDER BY id')]
        atomic_json(self.folder/'learning.json',snapshot)
        return snapshot
