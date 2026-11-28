"""Dedicated Android transfer inbox; never removes files while collecting."""
from datetime import datetime
from pathlib import Path
import re
from zoneinfo import ZoneInfo
from .collection import RECEIPT_EXTENSIONS, digest


def folder(root):
    return root / 'inbox' / 'android'


def paths(root):
    base=folder(root)
    if base.is_symlink() or base.resolve()!=base:raise ValueError('Android 수집함 경로가 변경되었습니다.')
    if not base.exists():return []
    # Only root files and explicit monthly folders. Never recurse into generated trees.
    result=[]
    for p in base.iterdir():
        if p.is_symlink() or p.name.startswith('.'):continue
        if p.is_file():result.append(p)
        elif p.is_dir() and re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',p.name):
            result.extend(q for q in p.iterdir() if q.is_file() and not q.is_symlink() and not q.name.startswith('.'))
    return sorted(p for p in result if p.suffix.lower() in RECEIPT_EXTENSIONS)


def month_hint(path,received):
    if re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])',path.parent.name):return path.parent.name,'수집 폴더 월'
    m=re.search(r'(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)',path.name)
    if m:
        try:return datetime.strptime('-'.join(m.groups()),'%Y-%m-%d').strftime('%Y-%m'),'파일명 날짜 추정 · 거래월 확인 필요'
        except ValueError:pass
    return received,'최초 수집월 · 거래월 확인 필요'


def scan(collection):
    base=folder(collection.root)
    if base.is_symlink() or base.resolve()!=base:raise ValueError('Android 수집함 경로가 변경되었습니다.')
    base.mkdir(parents=True,exist_ok=True)
    result={'scanned':0,'deferred':0,'issues':[]}
    for p in paths(collection.root):
        try:
            before=p.stat()
            if datetime.now().timestamp()-before.st_mtime<5:
                result['deferred']+=1;continue
            payload=p.read_bytes();after=p.stat()
            if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
                result['issues'].append({'file':str(p),'code':'file_changing'});continue
            sha=digest(payload)
            known=collection.db.execute('SELECT folder_month FROM origins WHERE sha256=? AND origin_key=?',(sha,str(p))).fetchone()
            month,basis=month_hint(p,datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m'))
            if known and known['folder_month']:month=known['folder_month']
            collection.asset(payload,p.name,'receipt',str(p),month=month)
            collection.mark(sha,'inventoried',detail='Android transfer inbox; collection month is not verified transaction date')
            result['scanned']+=1
        except OSError:
            result['issues'].append({'file':str(p),'code':'mobile_read_failed'})
    return result


def status(dashboard):
    result={'path':str(folder(dashboard.root)),'files':0,'collected':0,'pending':0,'changed':0,'errors':[],
            'connection':'폰 연결 미확인 · Mac에서 보이는 파일 기준',
            'cleanup_policy':'Invoice 발송·최종 Excel 등록 → 세무용 사본 검증 → 보관 승인에서 정리',
            'month_basis':'폴더 월 또는 파일명 날짜를 우선 사용하며, 없으면 최초 수집월로 분류합니다. 거래일은 별도 확인합니다.'}
    try:
        for p in paths(dashboard.root):
            result['files']+=1
            try:
                sha=digest(p.read_bytes())
                with dashboard.connect() as con:
                    row=con.execute('SELECT a.archive_path FROM origins o JOIN assets a USING(sha256) WHERE o.origin_key=? AND o.sha256=?',(str(p),sha)).fetchone()
                if row:
                    saved=dashboard.root/row['archive_path']
                    if saved.is_file() and digest(saved.read_bytes())==sha:result['collected']+=1
                    else:result['changed']+=1
                else:result['pending']+=1
            except OSError:result['errors'].append(p.name+' · 파일 읽기 대기')
    except ValueError as e:result['errors'].append(str(e))
    return result
