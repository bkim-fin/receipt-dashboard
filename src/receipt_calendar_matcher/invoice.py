"""Copy the latest numbered Word invoice; never edit a source invoice."""
import base64
import calendar
from datetime import datetime
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import uuid
from xml.dom import minidom
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

from .collection import atomic_json
from .dashboard import Conflict, KST, hash_json, validate_month

W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
TYPES={'monthly':'Marketing & Consulting service','reimbursement':'Reimbursement'}
MONTHS=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
NAME=re.compile(r'^BK(\d{4})_(monthly|reimbursement)\.docx$',re.I)

def today():return datetime.now(KST).date()

def period(month):
    validate_month(month);year,mon=map(int,month.split('-'));last=calendar.monthrange(year,mon)[1]
    return f'{MONTHS[mon-1]}.01.{year}-{MONTHS[mon-1]}.{last:02d}.{year}'

def final_amount(value,currency):
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,12}(?:\.\d{1,2})?',value):raise ValueError('확정 금액은 쉼표 없이 소수점 두 자리까지 입력해 주세요.')
    if currency not in {'USD','KRW','EUR','GBP','JPY','BGN','TRY'}:raise ValueError('지원 통화를 선택해 주세요.')
    try:parsed=Decimal(value)
    except InvalidOperation:raise ValueError('유효한 금액을 입력해 주세요.')
    if parsed<=0:raise ValueError('확정 금액은 0보다 커야 합니다.')
    return format(parsed,'f')

def money(value,currency):
    val=Decimal(value);digits=0 if val==val.to_integral_value() else 2
    sign={'USD':'$','EUR':'€','GBP':'£','KRW':'₩','JPY':'¥'}.get(currency,currency)
    return f'{sign} {val:,.{digits}f}'

def text(node):
    return ''.join(child.data for t in node.getElementsByTagNameNS(W,'t') for child in t.childNodes if child.nodeType==child.TEXT_NODE)

def replace_span(paragraph,start,end,value):
    """Change text across Word runs without replacing run/paragraph formatting."""
    nodes=list(paragraph.getElementsByTagNameNS(W,'t'));cursor=0;inserted=False
    for node in nodes:
        old=''.join(c.data for c in node.childNodes if c.nodeType==c.TEXT_NODE);a,b=cursor,cursor+len(old);cursor=b
        if b<=start or a>=end:continue
        new=old[:max(0,start-a)]+(value if not inserted else '')+old[max(0,end-a):]
        inserted=True
        for child in list(node.childNodes):node.removeChild(child)
        node.appendChild(node.ownerDocument.createTextNode(new));node.setAttribute('xml:space','preserve')
    if not inserted:raise ValueError('양식의 수정 위치를 찾지 못했습니다.')

def leaf_paragraphs(node):
    return [p for p in node.getElementsByTagNameNS(W,'p') if not p.getElementsByTagNameNS(W,'p')]

def render_docx(payload,number,issue_date,service_month,kind,amount,currency):
    if kind not in TYPES:raise ValueError('Invoice 종류를 선택해 주세요.')
    if not 1<=number<=9999:raise ValueError('4자리 Invoice 번호 범위를 벗어났습니다.')
    final_amount(amount,currency);new_number=f'{number:04d}'
    output=io.BytesIO();changed={'number':0,'date':0,'service':0,'period':0,'amount':0}
    with ZipFile(io.BytesIO(payload)) as original,ZipFile(output,'w') as destination:
        for entry in original.infolist():
            body=original.read(entry.filename)
            if entry.filename=='word/document.xml':
                doc=minidom.parseString(body)
                for p in leaf_paragraphs(doc):
                    content=text(p)
                    match=re.search(r'Invoice\s+Number:\s*((?:BK)?\d{1,4})\b',content,re.I)
                    if match:replace_span(p,*match.span(1),new_number);changed['number']+=1
                    content=text(p);match=re.search(r'Invoice\s+Date:\s*(\d{1,2}[./-]\d{1,2}[./-]\d{4})',content,re.I)
                    if match:replace_span(p,*match.span(1),issue_date.strftime('%m.%d.%Y'));changed['date']+=1
                    content=text(p)
                    if content.strip() in {'Monthly Payment','Marketing & Consulting service','Reimbursement'}:
                        replace_span(p,0,len(content),TYPES[kind]);changed['service']+=1
                tables=doc.getElementsByTagNameNS(W,'tbl')
                if not tables:raise ValueError('Invoice 금액 표를 찾을 수 없습니다.')
                table=tables[0];rows=[n for n in table.childNodes if n.nodeType==n.ELEMENT_NODE and n.namespaceURI==W and n.localName=='tr']
                if len(rows)!=2:raise ValueError('최신 Invoice 표가 여러 항목입니다. 양식을 먼저 확인해 주세요.')
                cells=[n for n in rows[1].childNodes if n.nodeType==n.ELEMENT_NODE and n.namespaceURI==W and n.localName=='tc']
                if len(cells)!=3:raise ValueError('Invoice Date/Description/Total 표 구조를 확인해 주세요.')
                paragraphs=[p for p in leaf_paragraphs(cells[0]) if text(p)]
                if not paragraphs:raise ValueError('표의 Date 값을 찾을 수 없습니다.')
                for i,p in enumerate(paragraphs):replace_span(p,0,len(text(p)),period(service_month) if i==0 else '')
                changed['period']=1
                for cell in cells[1:]:
                    paragraphs=[p for p in leaf_paragraphs(cell) if text(p).strip()]
                    if len(paragraphs)!=1 or not re.fullmatch(r'\s*(?:[$€£₩¥]|USD|KRW|EUR|GBP|JPY|BGN|TRY)\s*[\d,.]+\s*',text(paragraphs[0])):
                        raise ValueError('금액 칸 형식이 바뀌었습니다. 기존 내용은 수정하지 않았습니다.')
                    p=paragraphs[0];replace_span(p,0,len(text(p)),money(amount,currency));changed['amount']+=1
                body=doc.toxml(encoding='UTF-8')
            destination.writestr(entry,body)
    if not(changed['number'] and changed['date'] and changed['service'] and changed['period'] and changed['amount']==2):
        raise ValueError('Invoice 번호/날짜/서비스/금액 위치를 모두 확인하지 못했습니다.')
    return output.getvalue(),changed

class InvoiceBuilder:
    def __init__(self,dashboard):
        self.dashboard=dashboard;self.root=dashboard.root
        self.drive=dashboard.config.archive_root_folder.parent/'invoice'
        self.store=self.root/'data/invoices';self.store.mkdir(parents=True,exist_ok=True)
        from .invoice_history import InvoiceHistory
        self.history=InvoiceHistory(self)

    def latest(self):
        if not self.drive.is_dir():raise ValueError('Google Drive invoice 폴더를 찾을 수 없습니다.')
        folders=sorted(p for p in self.drive.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',p.name))
        if not folders:raise ValueError('invoice 폴더에 YYYY-MM 월 폴더가 없습니다.')
        latest=folders[-1];files=[p for p in latest.iterdir() if p.is_file() and not p.is_symlink() and NAME.fullmatch(p.name)]
        if not files:raise ValueError(f'{latest.name} 폴더에 BK0000_monthly 또는 reimbursement Word 파일이 없습니다.')
        maximum=max(int(NAME.fullmatch(p.name)[1]) for p in files);candidates=[p for p in files if int(NAME.fullmatch(p.name)[1])==maximum]
        if len(candidates)!=1:raise Conflict('가장 높은 Invoice 번호의 Word 파일이 여러 개입니다. 폴더를 확인해 주세요.')
        source=candidates[0];number=maximum+1
        if number>9999:raise ValueError('Invoice 번호가 4자리 범위를 벗어났습니다.')
        # A number is shared by monthly and reimbursement, including old naming variants.
        used={int(match[1]) for folder in folders for p in folder.iterdir()
              if (match:=re.match(r'^BK(\d{4})(?:_|\.)',p.name,re.I))}
        while number in used:number+=1
        if number>9999:raise ValueError('사용 가능한 4자리 Invoice 번호가 없습니다.')
        return {'folder':str(latest),'source':str(source),'source_name':source.name,'number':number,
                'skipped_used_numbers':number!=maximum+1,'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}

    def status(self,month,service_month=None,kind='reimbursement'):
        validate_month(month)
        service_month=service_month or month
        try:latest=self.latest();error=None
        except ValueError as exc:latest=None;error=str(exc)
        state=self.dashboard.auto.delivery(month)
        path=self.dashboard.auto.milestones/f'{month}.json'
        saved=json.loads(path.read_text()) if path.exists() else {}
        final=saved.get('final_dext')
        history=self.history.check(service_month,kind)
        return {'latest':latest,'error':error,'today':today().isoformat(),'final_dext':final,'history':history,'generated':saved.get('invoice',{}).get('generated'),
                'can_create':bool(latest and final and state['dext_complete'] and not history['blocked']),
                'revision':hash_json([latest,state['revision'],today().isoformat(),history['signature']]),'delivery_revision':state['revision']}

    def register_final(self,month,filename,encoded,amount,currency,revision):
        validate_month(month);amount=final_amount(amount,currency)
        if not isinstance(filename,str) or Path(filename).name!=filename or not filename.lower().endswith('.xlsx'):raise ValueError('최종 Excel은 .xlsx 파일을 선택해 주세요.')
        try:payload=base64.b64decode(encoded,validate=True)
        except Exception:raise ValueError('Excel 업로드 내용을 읽지 못했습니다.')
        if not 0<len(payload)<=15*1024*1024:raise ValueError('최종 Excel은 15MB 이하여야 합니다.')
        try:
            with ZipFile(io.BytesIO(payload)) as z:
                if sum(e.file_size for e in z.infolist())>100*1024*1024 or len(z.infolist())>5000:raise ValueError('Excel 파일의 압축 크기가 너무 큽니다.')
                if any('vbaProject' in n for n in z.namelist()):raise ValueError('매크로 없는 .xlsx 파일을 선택해 주세요.')
                workbook=ET.fromstring(z.read('xl/workbook.xml'))
                sheets=[s.attrib['name'] for s in workbook.findall('{*}sheets/{*}sheet')]
                if not sheets:raise ValueError('최종 Excel에 시트가 없습니다.')
        except (BadZipFile,KeyError,ET.ParseError):raise ValueError('유효한 .xlsx 파일이 아닙니다.')
        auto=self.dashboard.auto
        with (auto.milestones/f'{month}.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if auto.delivery(month)['revision']!=revision:raise Conflict('자료가 바뀌었습니다. 최신 상태에서 최종 Excel을 등록해 주세요.')
            sha=hashlib.sha256(payload).hexdigest();blobs=self.store/'final_dext';blobs.mkdir(exist_ok=True);dest=blobs/f'{sha}.xlsx'
            if dest.exists():
                if hashlib.sha256(dest.read_bytes()).hexdigest()!=sha:raise Conflict('최종 Excel 보관본 무결성 오류')
            else:
                with dest.open('xb') as handle:handle.write(payload);handle.flush();os.fsync(handle.fileno())
            path=auto.milestones/f'{month}.json';saved=json.loads(path.read_text()) if path.exists() else {'events':[]}
            saved['final_dext']={'filename':filename,'sha256':sha,'amount':amount,'currency':currency,'sheets':sheets,'at':datetime.now(KST).isoformat(),'amount_basis':'user_confirmed'}
            saved['dext']={'complete':False,'at':datetime.now(KST).isoformat()}
            saved['events'].append({'action':'final_dext_registered',**saved['final_dext']})
            atomic_json(path,saved)
        return self.status(month)

    def open_latest(self):
        latest=self.latest()
        subprocess.run(['/usr/bin/open',latest['folder']],check=True,timeout=10)
        subprocess.run(['/usr/bin/open',latest['source']],check=True,timeout=10)
        return latest

    @staticmethod
    def open_word(path):
        # Opening is separate from saving: failure must never recreate an invoice.
        try:
            result=subprocess.run(['/usr/bin/open','-a','Microsoft Word',str(path)],capture_output=True,text=True,timeout=15)
            if result.returncode == 0:
                return {'status':'requested','message':'Word에 파일 열기를 요청했습니다. 내용을 검토·수정한 뒤 작성 완료로 표시하세요.'}
        except (OSError,subprocess.TimeoutExpired):
            pass
        return {'status':'failed','message':'파일은 저장됐지만 Word를 열지 못했습니다. Microsoft Word 설치 상태를 확인하고 저장된 Word 다시 열기를 누르세요.'}

    def open_generated(self,month):
        validate_month(month)
        ledger=self.dashboard.auto.milestones/f'{month}.json'
        saved=json.loads(ledger.read_text()) if ledger.exists() else {}
        record=saved.get('invoice',{}).get('generated')
        if not record:raise ValueError('이달에 작성한 Invoice가 없습니다.')
        output_month=record.get('output_month');validate_month(output_month)
        filename=record.get('filename','')
        if not NAME.fullmatch(filename):raise ValueError('저장된 Invoice 파일명이 올바르지 않습니다.')
        folder=self.drive/output_month;path=folder/filename
        if folder.is_symlink() or path.is_symlink() or not path.is_file():raise ValueError('저장된 Invoice 파일을 찾을 수 없습니다.')
        # User edits in Word are allowed; never regenerate or overwrite this file.
        return {'path':str(path),'word_open':self.open_word(path)}

    def create(self,month,service_month,kind,revision):
        validate_month(month);validate_month(service_month)
        if kind not in TYPES:raise ValueError('Invoice 종류를 선택해 주세요.')
        with (self.store/'number.lock').open('a') as numbering:
            fcntl.flock(numbering,fcntl.LOCK_EX)
            auto=self.dashboard.auto
            with (auto.milestones/f'{month}.lock').open('a') as ledger_lock:
                fcntl.flock(ledger_lock,fcntl.LOCK_EX)
                state=self.status(month,service_month,kind)
                if state['revision']!=revision:raise Conflict('최신 Invoice 번호 또는 확정 자료가 바뀌었습니다. 다시 확인해 주세요.')
                if state['history']['blocked']:raise Conflict('같은 청구 기간의 기존 Invoice 또는 발송 기록이 있습니다. 신규 작성을 중단했습니다.')
                if not state['can_create']:raise Conflict('최종 Excel·금액 등록과 Dext 완료 확인이 필요합니다.')
                latest=state['latest'];final=state['final_dext'];source=Path(latest['source']);payload=source.read_bytes()
                issue_date=datetime.fromisoformat(state['today']).date()
                final_path=self.store/'final_dext'/f'{final["sha256"]}.xlsx'
                if hashlib.sha256(final_path.read_bytes()).hexdigest()!=final['sha256']:raise Conflict('최종 Excel 보관본이 변경되었습니다.')
                if hashlib.sha256(payload).hexdigest()!=latest['sha256']:raise Conflict('원본 Invoice가 변경되었습니다. 다시 확인해 주세요.')
                document,edits=render_docx(payload,latest['number'],issue_date,service_month,kind,final['amount'],final['currency'])
                # All reviewable content is prepared before a new Drive file is published.
                filename=f'BK{latest["number"]:04d}_{kind}.docx';folder=self.drive/issue_date.strftime('%Y-%m')
                if folder.is_symlink():raise ValueError('Invoice 저장 폴더의 심볼릭 링크는 지원하지 않습니다.')
                if self.status(month,service_month,kind)['revision']!=revision:raise Conflict('작성 중 자료가 바뀌었습니다. 다시 확인해 주세요.')
                folder.mkdir(exist_ok=True);destination=folder/filename
                temporary=folder/('.'+filename+'.'+uuid.uuid4().hex+'.tmp')
                try:
                    with temporary.open('xb') as handle:handle.write(document);handle.flush();os.fsync(handle.fileno())
                    try:os.link(temporary,destination)
                    except FileExistsError:raise Conflict('같은 Invoice 파일이 이미 있습니다. 덮어쓰지 않았습니다.')
                finally:
                    if temporary.exists():temporary.unlink()
                record={'filename':filename,'path':str(destination),'sha256':hashlib.sha256(document).hexdigest(),
                    'number':f'{latest["number"]:04d}','kind':kind,'service_month':service_month,'period':period(service_month),
                    'invoice_date':issue_date.isoformat(),'output_month':issue_date.strftime('%Y-%m'),'amount':final['amount'],'currency':final['currency'],
                    'final_excel_sha256':final['sha256'],'template':latest,'edits':edits,'at':datetime.now(KST).isoformat()}
                atomic_json(self.store/f'{filename}.json',record)
                path=auto.milestones/f'{month}.json';saved=json.loads(path.read_text())
                saved['invoice']={'status':'in_progress','reference':str(destination),'material':auto.delivery(month)['material'],'at':record['at'],'generated':record}
                saved['events'].append({'action':'invoice_created','at':record['at'],'filename':filename,'sha256':record['sha256']})
                atomic_json(path,saved)
        return {**record,'word_open':self.open_word(destination)}
