"""Index invoice content by service period; files alone never prove delivery."""
from datetime import date
import calendar
import hashlib
import json
import re
import subprocess
import threading
from xml.dom import minidom
from zipfile import ZipFile

from .collection import atomic_json
from .dashboard import hash_json,validate_month

W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
MONTHS={name:i+1 for i,name in enumerate(['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'])}
MONTH=r'(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'

def periods(value):
    dates=[]
    for match in re.finditer(MONTH+r'[.\s/-]*(\d{1,2})[.\s/-]+(20\d{2})',value,re.I):
        try:dates.append((match.start(),date(int(match[3]),MONTHS[match[1][:3].lower()],int(match[2]))))
        except ValueError:pass
    for match in re.finditer(r'(\d{1,2})[.\s/-]+'+MONTH+r'[.\s/-]+(20\d{2})',value,re.I):
        try:dates.append((match.start(),date(int(match[3]),MONTHS[match[2][:3].lower()],int(match[1]))))
        except ValueError:pass
    if not dates:
        matches=list(re.finditer(r'(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](20\d{2})(?!\d)',value))
        dmy=any(int(m[1])>12 for m in matches);mdy=any(int(m[2])>12 for m in matches)
        if dmy!=mdy:
            for m in matches:
                try:dates.append((m.start(),date(int(m[3]),int(m[2] if dmy else m[1]),int(m[1] if dmy else m[2]))))
                except ValueError:pass
    ordered=[]
    for _,day in sorted(dates):
        if day not in ordered:ordered.append(day)
    return (ordered[0].isoformat(),ordered[1].isoformat() if len(ordered)>1 else ordered[0].isoformat()) if ordered else (None,None)

def invoice_kind(name,body):
    expense=bool(re.search(r'reimbursement|reimburs|\bexpense\b',body,re.I) or re.search(r'_(?:exp|expense|reimbursement)',name,re.I))
    monthly=bool(re.search(r'monthly\s*payment|marketing\s*(?:&|and)?\s*consult',body,re.I) or '_monthly' in name.lower())
    # Old expense files reused the Monthly Payment heading; keep those uncertain.
    if expense and monthly:return 'unknown'
    return 'reimbursement' if expense else 'monthly' if monthly else 'unknown'

def read_docx(path):
    with ZipFile(path) as z:document=minidom.parseString(z.read('word/document.xml'))
    def text(node):return ''.join(c.data for t in node.getElementsByTagNameNS(W,'t') for c in t.childNodes if c.nodeType==c.TEXT_NODE)
    body='\n'.join(text(p) for p in document.getElementsByTagNameNS(W,'p') if not p.getElementsByTagNameNS(W,'p'))
    dates=[];amounts=[]
    tables=document.getElementsByTagNameNS(W,'tbl')
    if tables:
        for row in tables[0].getElementsByTagNameNS(W,'tr')[1:]:
            cells=row.getElementsByTagNameNS(W,'tc')
            if cells:dates.append(text(cells[0]));amounts.append(text(cells[-1]))
    return body,' '.join(dates),' / '.join(amounts)

class InvoiceHistory:
    def __init__(self,builder):
        self.builder=builder;self.lock=threading.Lock();self.cache=builder.store/'history-index.json'

    def scan(self):
        root=self.builder.drive
        if not root.is_dir():return {'signature':None,'items':[],'errors':['invoice 폴더를 읽을 수 없습니다.']}
        files=[]
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',folder.name):continue
            files.extend(p for p in sorted(folder.iterdir()) if p.is_file() and not p.is_symlink() and p.suffix.lower() in {'.docx','.pdf'} and re.match(r'(?:BK\d|Invoice)',p.name,re.I))
        signature=hash_json([(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files])
        with self.lock:
            if self.cache.exists():
                old=json.loads(self.cache.read_text())
                if old.get('signature')==signature:return old
            items=[];errors=[]
            for path in files:
                try:
                    if path.suffix.lower()=='.docx':body,dates,total=read_docx(path)
                    else:
                        helper=self.builder.root/'build/invoice_pdf_text'
                        result=subprocess.run([str(helper),str(path)],capture_output=True,text=True,timeout=15,check=True)
                        body=json.loads(result.stdout)['text'];dates=re.sub(r'Invoice\s+Date:[^\n]*','',body,flags=re.I);total=''
                    numbers=set(re.findall(r'Invoice\s+Number:\s*(?:BK)?(\d{1,4})\b',body,re.I))
                    number=f'{int(next(iter(numbers))):04d}' if len(numbers)==1 else None
                    start,end=periods(dates)
                    if start and end<start:start=end=None
                    item={'id':hash_json(str(path)),'path':str(path),'filename':path.name,'folder':path.parent.name,
                          'number':number,'kind':invoice_kind(path.name,body),'start':start,'end':end,'amount_text':total,
                          'file_type':path.suffix[1:].upper(),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                          'evidence':'Drive 파일 내용 · 발송 여부 미확인'}
                    items.append(item)
                except Exception as exc:errors.append(f'{path.parent.name}/{path.name}: {type(exc).__name__}')
            result={'signature':signature,'items':items,'errors':errors};atomic_json(self.cache,result);return result

    def check(self,month,kind):
        validate_month(month)
        if kind not in {'monthly','reimbursement'}:raise ValueError('Invoice 종류를 선택해 주세요.')
        first=date.fromisoformat(month+'-01');last=first.replace(day=calendar.monthrange(first.year,first.month)[1])
        history=self.scan();matches=[];uncertain=[]
        for item in history['items']:
            if item['kind'] not in {kind,'unknown'}:continue
            if item['start'] and item['start']<=last.isoformat() and item['end']>=first.isoformat():
                (uncertain if item['kind']=='unknown' else matches).append(item)
            elif not item['start'] and item['folder']==month:uncertain.append(item)
        confirmation_path=self.builder.store/'sent-confirmations.json'
        confirmations=json.loads(confirmation_path.read_text()) if confirmation_path.exists() else {}
        sent=confirmations.get(month)
        closeout=self.builder.root/'data/settlements'/f'{month}.json'
        if closeout.exists():sent=json.loads(closeout.read_text()).get('sent') or sent
        return {'month':month,'kind':kind,'matches':matches,'uncertain':uncertain,'errors':history['errors'],
                'sent_confirmation':sent,'blocked':bool(matches or uncertain or history['errors'] or sent),
                'signature':hash_json([history['signature'],confirmations,sent]),
                'basis':'발행 폴더가 아니라 문서 안의 청구 기간 겹침을 확인합니다. Word/PDF 존재만으로 발송을 확정하지 않습니다.'}

    def open_existing(self,month,kind,record_id):
        check=self.check(month,kind)
        item=next((i for i in check['matches']+check['uncertain'] if i['id']==record_id),None)
        if item is None:raise ValueError('현재 중복 확인 목록에 없는 파일입니다.')
        subprocess.run(['/usr/bin/open',item['path']],check=True,timeout=10)
        return {'opened':item['filename']}
