"""Explicit settlement handoff with verified copies and recoverable cleanup.

Never infers invoice sending, Dext inclusion or approval from a file's presence.
"""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import uuid
from zipfile import ZipFile
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from .collection import atomic_json
from .dashboard import Conflict, hash_json, valid_date, validate_month
from .xlsx_writer import Formula, SheetSpec, write_workbook

KST=ZoneInfo('Asia/Seoul')
NS={'a':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
RID='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'

def now():return datetime.now(KST).isoformat()
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def inventory_key(items):
    return hash_json([{k:i[k] for k in ('id','original_name','month','date','merchant','decision','origins','bytes')} for i in items])

def safe_file(root,relative):
    p=root/relative
    if not p.resolve().is_relative_to(root.resolve()):raise Conflict('파일 경로가 보관 폴더를 벗어났습니다.')
    if any(q.is_symlink() for q in [p,*p.parents] if q!=root and q.is_relative_to(root)):raise Conflict('심볼릭 링크 파일은 사용할 수 없습니다.')
    if not p.is_file():raise Conflict('파일이 없습니다: '+p.name)
    return p

def excel_rows(path):
    """Preserve real sheet/row addresses; no guessed headers or inclusion rules."""
    result=[]
    with ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist())>100*1024*1024:raise ValueError('Excel 압축 크기가 너무 큽니다.')
        shared=[]
        if 'xl/sharedStrings.xml' in z.namelist():shared=[''.join(t.text or '' for t in e.findall('.//a:t',NS)) for e in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        rels={e.attrib['Id']:e.attrib['Target'] for e in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        for index,sheet in enumerate(ET.fromstring(z.read('xl/workbook.xml')).findall('a:sheets/a:sheet',NS)):
            target=rels[sheet.attrib[RID]];target=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
            for row in ET.fromstring(z.read(target)).findall('a:sheetData/a:row',NS):
                cells=[]
                for cell in row.findall('a:c',NS):
                    raw=cell.findtext('a:v',default='',namespaces=NS);kind=cell.get('t')
                    if kind=='s':value=shared[int(raw)] if raw else ''
                    elif kind=='inlineStr':value=''.join(t.text or '' for t in cell.findall('.//a:t',NS))
                    else:value=raw
                    if not value and cell.find('a:f',NS) is not None:value='(계산식 · Excel에서 확인)'
                    if value:cells.append(str(value))
                if cells:
                    result.append({'key':f'{index}:{row.attrib["r"]}','sheet':sheet.attrib['name'],'row':int(row.attrib['r']),'cells':cells,'label':sheet.attrib['name']+'!'+row.attrib['r']+' · '+' / '.join(cells)[:240]})
                if len(result)>5000:raise ValueError('Excel 행이 5,000개를 넘습니다. 청구 단위로 파일을 나눠 주세요.')
    return result

class Settlement:
    def __init__(self,dashboard):
        self.dashboard=dashboard;self.root=dashboard.root
        self.store=self.root/'data/settlements';self.store.mkdir(parents=True,exist_ok=True)
        self.folder=self.root/'tax_handoff';self.folder.mkdir(exist_ok=True)
    def read(self,month):
        validate_month(month);p=self.store/(month+'.json')
        return json.loads(p.read_text()) if p.exists() else {'events':[],'packages':[]}
    def write(self,month,state):atomic_json(self.store/(month+'.json'),state)
    @contextmanager
    def lock(self):
        with (self.store/'operation.lock').open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX);yield
    def final(self,month):
        p=self.root/'data/workflow'/(month+'.json')
        return json.loads(p.read_text()).get('final_dext') if p.exists() else None
    def package(self,package_id):
        if not isinstance(package_id,str) or not re.fullmatch(r'[a-f0-9]{32}',package_id):raise ValueError('올바르지 않은 정산 ID')
        p=self.store/'packages'/(package_id+'.json')
        if not p.is_file():raise ValueError('정산 기록이 없습니다.')
        return json.loads(p.read_text())
    def save_package(self,p):
        (self.store/'packages').mkdir(exist_ok=True)
        atomic_json(self.store/'packages'/(p['id']+'.json'),p)
    def inventory(self,months):
        months=sorted(set(validate_month(m) for m in months));states=self.dashboard.review.states();items=[]
        for asset in self.dashboard.review.inventory():
            owner,values,_=self.dashboard.review.effective(asset['sha256'],asset['months'],states)
            date=valid_date(values.get('Date')) if 'Date' in values else self.dashboard.review.cached_date(asset['sha256'])
            if not (set(months)&set(asset['months']) or date and date[:7] in months):continue
            month=date[:7] if date else next((m for m in months if m in asset['months']),None)
            with self.dashboard.connect() as con:
                origins=[dict(r) for r in con.execute('SELECT origin_key,origin_type,folder_month FROM origins WHERE sha256=? ORDER BY origin_key',(asset['sha256'],))]
            items.append({'id':asset['sha256'],'original_name':asset['original_name'],'archive_path':asset['archive_path'],
                'month':month,'date':date,'date_basis':'기존 수정/추출 거래일' if date else '수집 폴더 월 · 거래일 미확인',
                'merchant':str(values.get('Merchant') or ''),'decision':values.get('Decision','Undecided'),
                'origins':origins,'bytes':asset['byte_size']})
        return sorted(items,key=lambda x:(x['month'] or '',x['date'] or '',x['id']))
    def status(self,month,months=None):
        validate_month(month);months=months or [month];items=self.inventory(months);state=self.read(month);final=self.final(month)
        rows=[];error=None
        if final:
            try:
                path=safe_file(self.root/'data/invoices/final_dext',final['sha256']+'.xlsx')
                if sha(path)!=final['sha256']:raise Conflict('최종 Dext Excel 무결성 오류')
                rows=excel_rows(path)
            except Exception as exc:error=str(exc)
        names={x['original_name']:sum(i['original_name']==x['original_name'] for i in items) for x in items}
        for item in items:
            matching=[r['key'] for r in rows if item['id'] in r['cells'] or ('receipt:'+item['id']) in r['cells'] or names[item['original_name']]==1 and item['original_name'] in r['cells']]
            item['suggested_ref']=matching[0] if len(matching)==1 else ''
        package=self.package(state['current']) if state.get('current') else None
        stale=bool(package and (error or not final or package['final']['sha256']!=final['sha256'] or package['sent']!=state.get('sent') or package['final'].get('amount')!=final.get('amount') or package['final'].get('currency')!=final.get('currency') or inventory_key(package['rows'])!=inventory_key(items)))
        return {'month':month,'months':months,'items':items,'final':final,'final_rows':rows,'error':error,'sent':state.get('sent'),
                'package':package,'stale':stale,'can_build':bool(final and state.get('sent') and items and not error),
                'revision':hash_json([state,final,items,self.dashboard.review.fingerprint()])}
    def confirm_sent(self,data):
        month=validate_month(data.get('month'));reference=data.get('reference');date=data.get('sent_date')
        if data.get('confirmed') is not True or not isinstance(reference,str) or not reference.strip() or len(reference)>1000:raise ValueError('발송한 Invoice 번호/파일명과 발송 확인이 필요합니다.')
        if not valid_date(date) or date>datetime.now(KST).date().isoformat():raise ValueError('실제 발송일을 확인해 주세요.')
        with self.lock():
            state=self.read(month);state['sent']={'reference':reference.strip(),'sent_date':date,'confirmed_at':now(),'source':'user_confirmation'}
            state['events'].append({'action':'invoice_sent_confirmed',**state['sent']});self.write(month,state)
        return self.status(month)
    def source_roots(self):
        config=self.dashboard.config;drive=config.archive_root_folder.parent
        roots=[p.resolve() for p in drive.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(r'20\d{2}[-_](0[1-9]|1[0-2])',p.name)] if drive.is_dir() else []
        if config.receipt_drop_folder.is_dir():roots.append(config.receipt_drop_folder.resolve())
        mobile=self.root/'inbox/android'
        if mobile.is_dir() and not mobile.is_symlink():roots.append(mobile.resolve())
        return roots
    def eligible_origin(self,path):
        p=Path(path)
        if not p.is_absolute() or p.is_symlink() or not p.is_file() or p!=p.resolve():return False
        resolved=p.resolve()
        if resolved.is_relative_to(self.root) and not resolved.is_relative_to(self.root/'inbox/android'):return False
        for root in self.source_roots():
            if resolved.is_relative_to(root) and not any(q.is_symlink() for q in [p,*p.parents] if q!=root and q.is_relative_to(root)):
                return True
        return False
    def build(self,data):
        month=validate_month(data.get('month'));months=data.get('months') or [month]
        if data.get('confirmed') is not True:raise ValueError('원본 목록과 Dext 연결 내용을 확인해 주세요.')
        supplied=data.get('items')
        if not isinstance(supplied,list):raise ValueError('영수증 대조표가 필요합니다.')
        with self.lock(),self.dashboard.review.edit_lock:
            current=self.status(month,months)
            if data.get('revision')!=current['revision']:raise Conflict('자료가 바뀌었습니다. 목록을 다시 확인해 주세요.')
            if not current['can_build']:raise Conflict('Invoice 발송 확인, 최종 Excel, 영수증이 모두 필요합니다.')
            ids=[r.get('id') for r in supplied]
            if len(set(ids))!=len(ids) or set(ids)!={i['id'] for i in current['items']}:raise Conflict('원본 목록에 빠진 항목 또는 중복 항목이 있습니다.')
            refs={r['key']:r for r in current['final_rows']};choices={i['id']:i for i in supplied};rows=[]
            for n,item in enumerate(current['items'],1):
                choice=choices[item['id']];ref=choice.get('dext_ref','');note=choice.get('note','')
                if not isinstance(note,str) or len(note)>1000:raise ValueError('보관 이유는 1000자 이내로 작성해 주세요.')
                if ref!='archive_only' and ref not in refs:raise ValueError('각 영수증의 최종 Excel 행 또는 미제출 보관을 지정해 주세요.')
                if ref=='archive_only' and not note.strip():raise ValueError('미제출 영수증의 보관 이유가 필요합니다.')
                source=safe_file(self.root,item['archive_path'])
                if sha(source)!=item['id']:raise Conflict('보관 원문 해시가 다릅니다: '+item['original_name'])
                suffix=Path(item['original_name']).suffix.lower()
                if suffix not in {'.jpg','.jpeg','.png','.heic','.pdf','.txt'}:raise ValueError('지원하지 않는 영수증 파일 형식')
                label=f'R{n:04d}';newname=f'{label}_{item["date"] or item["month"]+"_날짜미확인"}_{item["id"][:8]}{suffix}'
                dext=refs.get(ref)
                rows.append({**item,'number':label,'renamed_name':newname,'file':'01_영수증원본/'+item['month']+'/'+newname,
                    'dext_ref':ref,'dext_address':f'{dext["sheet"]}!{dext["row"]}' if dext else '미제출 · 원본 보관', 'note':note.strip()})
            linked={r['dext_ref'] for r in rows if r['dext_ref']!='archive_only'}
            unlinked=[r for r in current['final_rows'] if r['key'] not in linked]
            explanation=data.get('unlinked_reason','')
            if unlinked and (data.get('unlinked_confirmed') is not True or not isinstance(explanation,str) or not explanation.strip() or len(explanation)>1000):
                raise ValueError('최종 Excel의 미연결 행을 확인해 주세요. 실제 지출 행에 증빙이 빠졌다면 영수증을 먼저 보완해야 합니다.')
            coverage=[{'address':f'{r["sheet"]}!{r["row"]}','receipts':[i['number'] for i in rows if i['dext_ref']==r['key']],
                       'reason':'' if r['key'] in linked else explanation.strip(),'preview':' / '.join(r['cells'])[:1000]} for r in current['final_rows']]
            package_id=uuid.uuid4().hex;relative=month+'/'+package_id;dest=self.folder/relative
            dest.mkdir(parents=True,exist_ok=False)
            package={'id':package_id,'month':month,'months':months,'folder':relative,'created_at':now(),'sent':current['sent'],
                'final':current['final'],'rows':rows,'dext_coverage':coverage,'files':[],'cleanup':{'status':'not_started','actions':[]}}
            # Only disposable incomplete output is created until all copies validate.
            try:
                for row in rows:
                    target=dest/row['file'];target.parent.mkdir(parents=True,exist_ok=True)
                    with target.open('xb') as out, safe_file(self.root,row['archive_path']).open('rb') as source:shutil.copyfileobj(source,out)
                    if sha(target)!=row['id']:raise Conflict('영수증 사본 검증 실패')
                    package['files'].append({'path':row['file'],'sha256':row['id']})
                final_source=self.root/'data/invoices/final_dext'/(current['final']['sha256']+'.xlsx')
                final_target=dest/'02_Dext최종제출목록.xlsx';shutil.copyfile(final_source,final_target)
                if sha(final_target)!=current['final']['sha256']:raise Conflict('최종 Excel 사본 검증 실패')
                package['files'].append({'path':final_target.name,'sha256':sha(final_target)})
                headers=['영수증 번호','거래월/분류월','거래일','날짜 기준','거래처','원래 파일명','같은 내용의 다른 원본 이름','변경 파일명','상대 경로','영수증 열기','최종 Dext 위치','기존 판단','보관 이유','SHA256']
                table=[[r['number'],r['month'],r['date'] or '',r['date_basis'],r['merchant'],r['original_name'],', '.join(sorted({Path(o['origin_key']).name for o in r['origins'] if o['origin_type']=='file'})),r['renamed_name'],r['file'],Formula('HYPERLINK("'+r['file']+'","영수증 열기")'),r['dext_address'],r['decision'],r['note'],r['id']] for r in rows]
                index=dest/'03_영수증파일대조표.xlsx'
                write_workbook(index,[SheetSpec('원본-변경이름 대조',headers,table),SheetSpec('Dext 전체 행 대조',['Dext 위치','영수증 번호','사용자 확인 예외 사유','행 내용'],[[r['address'],', '.join(r['receipts']),r['reason'],r['preview']] for r in coverage])])
                package['files'].append({'path':index.name,'sha256':sha(index)})
                # Recheck originals and shared inputs before publishing the package.
                if self.status(month,months)['revision']!=current['revision']:raise Conflict('폴더 작성 중 자료가 바뀌었습니다. 미완성 폴더는 정리에 사용하지 않습니다.')
                self.save_package(package)
                result=self.verify(package_id)
                if not result['ok']:raise Conflict('전달 폴더 검증 실패')
                state=self.read(month);state['current']=package_id;state['packages'].append(package_id)
                state['events'].append({'action':'handoff_built','id':package_id,'at':now(),'receipts':len(rows)});self.write(month,state)
            except Exception:
                atomic_json(dest/'작성실패.json',{'status':'incomplete','at':now()});raise
            return self.status(month,months)
    def verify(self,package_id):
        package=self.package(package_id);folder=self.folder/package['folder'];issues=[]
        expected={f['path'] for f in package['files']}
        for item in package['files']:
            try:
                if sha(safe_file(folder,item['path']))!=item['sha256']:issues.append(item['path']+' · 내용 변경')
            except Exception:issues.append(item['path']+' · 누락/경로 오류')
        actual={str(p.relative_to(folder)) for p in folder.rglob('*') if p.is_file() and p.name!='.DS_Store'}
        if actual!=expected:issues.append('폴더 파일 목록이 확정 목록과 다릅니다.')
        return {'ok':not issues,'issues':issues,'receipt_count':len(package['rows']),'file_count':len(expected),'checked_at':now()}
    def cleanup_plan(self,package_id,scope):
        if scope not in {'sources_only','sources_and_archive'}:raise ValueError('정리 범위를 선택해 주세요.')
        package=self.package(package_id);current=self.status(package['month'],package['months'])
        if current['stale'] or (current.get('package') or {}).get('id')!=package_id:raise Conflict('현재 확정된 정산 폴더만 정리할 수 있습니다.')
        verification=self.verify(package_id)
        if not verification['ok']:raise Conflict('세무용 파일 검증 실패: '+'; '.join(verification['issues']))
        actions={};issues=[];absent=[]
        completed={a['path'] for a in package['cleanup']['actions'] if a['status']=='trashed'}
        for row in package['rows']:
            for origin in row['origins']:
                name=origin['origin_key'];p=Path(name)
                if origin['origin_type']!='file' or not p.is_absolute():continue
                if name in completed:continue
                if not p.exists():absent.append(name);continue
                if not self.eligible_origin(name):continue
                if sha(p)!=row['id']:issues.append(p.name+' · 수집 원본이 변경됨');continue
                st=p.stat();actions[name]={'path':name,'id':row['id'],'kind':'source','size':st.st_size,'mtime_ns':st.st_mtime_ns,'inode':st.st_ino}
            if scope=='sources_and_archive':
                # Previous handoff packages are never cleanup targets.
                relative=row['archive_path'];p=self.root/relative
                if Path(relative).parts[0]!='archive' or str(p) in completed:continue
                if not p.exists():absent.append(str(p));continue
                if p.is_symlink() or not p.resolve().is_relative_to((self.root/'archive').resolve()) or sha(p)!=row['id']:issues.append('내부 보관본 변경/경로 오류');continue
                st=p.stat();actions[str(p)]={'path':str(p),'id':row['id'],'kind':'archive','size':st.st_size,'mtime_ns':st.st_mtime_ns,'inode':st.st_ino}
        unresolved=[a['path'] for a in package['cleanup']['actions'] if a['status']=='moving' and a['path'] not in completed and not Path(a['path']).exists()]
        if unresolved:issues.append('이전 정리 결과 확인 필요 · 중간 종료된 이동 기록')
        if issues:raise Conflict('; '.join(issues))
        actions=sorted(actions.values(),key=lambda x:x['path'])
        return {'package_id':package_id,'scope':scope,'actions':actions,'count':len(actions),'bytes':sum(a['size'] for a in actions),
                'already_absent':absent,'verification':verification,'revision':hash_json([package,current['revision'],scope,actions,absent]),
                'retains':'세무용 영수증 사본, 최종 Dext Excel, 파일 대조표, 기존 판단과 수정 이력'}
    def cleanup(self,data):
        if data.get('confirmed') is not True:raise ValueError('검증한 중복 원본을 휴지통으로 옮기는 확인이 필요합니다.')
        package_id=data.get('package_id');scope=data.get('scope')
        with self.lock():
            if not self.dashboard.scan_lock.acquire(False):raise Conflict('파일 수집 중입니다. 완료 후 다시 시도해 주세요.')
            try:
                if not self.dashboard.review.job_lock.acquire(False):raise Conflict('대조 작업 중입니다. 완료 후 다시 시도해 주세요.')
                try:
                    with self.dashboard.review.edit_lock:return self._cleanup(data,package_id,scope)
                finally:self.dashboard.review.job_lock.release()
            finally:self.dashboard.scan_lock.release()
    def _cleanup(self,data,package_id,scope):
        from send2trash import send2trash
        plan=self.cleanup_plan(package_id,scope)
        if data.get('revision')!=plan['revision']:raise Conflict('정리 대상이 바뀌었습니다. 다시 검증해 주세요.')
        package=self.package(package_id);by_sha={r['id']:r for r in package['rows']}
        if scope=='sources_and_archive':
            with self.dashboard.connect(write=True) as con:
                con.execute('BEGIN IMMEDIATE')
                for row in package['rows']:
                    new=str((self.folder/package['folder']/row['file']).relative_to(self.root))
                    con.execute("UPDATE assets SET archive_path=? WHERE sha256=? AND kind='receipt'",(new,row['id']))
                con.commit()
        package['cleanup'].update(status='in_progress',scope=scope,at=now());self.save_package(package)
        try:
            for action in plan['actions']:
                p=Path(action['path']);st=p.stat()
                if p.is_symlink() or (st.st_size,st.st_mtime_ns,st.st_ino)!=(action['size'],action['mtime_ns'],action['inode']) or sha(p)!=action['id']:raise Conflict('정리 직전 원본이 변경됐습니다. 나머지 파일은 보존합니다.')
                row=by_sha[action['id']];copy=safe_file(self.folder/package['folder'],row['file'])
                if sha(copy)!=action['id']:raise Conflict('세무용 사본이 변경돼 정리를 중단했습니다.')
                event={**action,'status':'moving','at':now()};package['cleanup']['actions'].append(event);self.save_package(package)
                send2trash(str(p))
                if p.exists():raise Conflict('휴지통 이동을 확인하지 못했습니다.')
                event['status']='trashed';event['finished_at']=now();self.save_package(package)
            verification=self.verify(package_id)
            if not verification['ok']:raise Conflict('정리 후 세무용 파일 확인이 필요합니다.')
            package['cleanup'].update(status='complete',finished_at=now(),verification=verification)
        except Exception as exc:
            package['cleanup'].update(status='needs_attention',error=str(exc));self.save_package(package);raise
        self.save_package(package)
        from .collection import Collection
        collection=Collection(self.root)
        try:collection.backup();collection.snapshot()
        finally:collection.close()
        return {'package':package,'verification':verification}
    def open_folder(self,package_id):
        p=self.package(package_id);folder=self.folder/p['folder']
        if not folder.is_dir():raise ValueError('전달 폴더가 없습니다.')
        subprocess.run(['/usr/bin/open',str(folder)],check=True,timeout=10)
        return {'opened':str(folder)}
    def file(self,package_id,index):
        package=self.package(package_id)
        try:record=package['files'][int(index)]
        except (ValueError,IndexError):raise ValueError('파일을 찾을 수 없습니다.')
        path=safe_file(self.folder/package['folder'],record['path'])
        if sha(path)!=record['sha256']:raise Conflict('전달 파일의 내용이 바뀌었습니다.')
        return path
