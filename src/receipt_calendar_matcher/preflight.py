"""Read-only checks before the user reviews a Dext workbook."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from .xlsx_reader import read_workbook
from .xlsx_writer import SheetSpec, write_workbook


def check_month(dashboard, month):
    root = dashboard.root
    folder = root / 'results' / month
    config = root / 'data' / 'preflight' / (month + '.json')
    settings = json.loads(config.read_text()) if config.exists() else {}
    choices = list(folder.glob('Dext*/Dext_' + month + '*.xlsx'))
    warnings = []
    if len(choices) > 1:
        warnings.append('검토표가 여러 개입니다. 기준 파일 확인 필요')
    book = choices[0] if len(choices) == 1 else folder / f'dext_reimbursement_workbook_{month}.xlsx'
    if not book.is_file() or not book.resolve().is_relative_to(folder.resolve()):
        return dict(month=month, warnings=['검토 엑셀 미등록'], rows=[], count=0, files=0)
    tabs = read_workbook(book)
    ready = tabs.get('Dext_Ready', [])
    if not ready:
        warnings.append('Dext_Ready에 제출 항목 없음')
    names = [str(r.get('Receipt') or '') for r in ready]
    packs = [p for p in folder.glob('Dext*') if p.is_dir() and
             (p.name.endswith('_업로드') or p.name.endswith('_확정분'))]
    files = {}
    if len(packs) == 1 and not packs[0].is_symlink():
        files = {p.name:p for p in packs[0].iterdir() if not p.name.startswith('.') and
                 p.is_file() and not p.is_symlink()}
    else:
        warnings.append('업로드 폴더를 하나로 지정해 주세요')
    if len(set(names)) != len(names):
        warnings.append('같은 영수증 이름이 엑셀에 반복됩니다')
    for name in sorted(set(names) ^ set(files)):
        warnings.append(('엑셀에 없음 · ' if name in files else '파일 없음 · ') + name)
    if any(r.get('Decision') in ('Personal','Duplicate','Hold') for r in ready):
        warnings.append('제출 목록에 제외·보류 건이 있습니다')
    digest = {}
    for name, path in files.items():
        if not path.stat().st_size:
            warnings.append('빈 파일 · ' + name)
        with path.open('rb') as stream:
            h = sha256()
            for chunk in iter(lambda:stream.read(65536),b''):
                h.update(chunk)
        digest[name] = h.hexdigest()
    if len(set(digest.values())) < len(files):
        warnings.append('동일한 내용의 파일이 여러 개 있습니다')
    for r in tabs.get('증빙 대조',[]):
        if r.get('업로드 사본 SHA256') and digest.get(r['파일']) != r['업로드 사본 SHA256']:
            warnings.append('보관한 사본과 다름 · ' + r['파일'])
    cal = root / 'data/calendar' / (month + '.json')
    calendar = json.loads(cal.read_text()) if cal.exists() else {}
    if not calendar.get('events'):
        warnings.append('캘린더 자료 없음 · 동기화 확인')
    report = dashboard.review.result(month)['result']
    draft = dashboard.auto.get(month).get('data')
    if not report or report.get('stale') or not draft or draft.get('stale'):
        warnings.append('최신 카드 대조 필요')
    if report and report.get('incomplete'):
        warnings.append(f"전체 보관함 기준 날짜·금액 미확인 {len(report.get('unresolved_receipts',[]))}건 · 읽기 실패 {len(report.get('unreadable',[]))}건 (다른 달 포함)")
    cards = (report or {}).get('rows',[])
    if not cards:
        warnings.append('카드 내역 없음')
    items = {i['id']:i for i in (draft or {}).get('items',[]) if i['kind']=='receipt'}
    links = {g['id']:g.get('links',[]) for g in (draft or {}).get('guide',[])}
    by_name = {i.get('name'):k for k,i in items.items()}
    for r in tabs.get('원본 대조',[]):
        ref = 'receipt:' + str(r.get('SHA256'))
        if ref in items and r.get('사본'):
            by_name[r['사본']] = ref
    linked = set()
    used = set()
    for r in ready:
        name = r['Receipt']
        ref = r.get('Record ID') or by_name.get(name)
        if ref not in items:
            warnings.append('원본 연결 확인 · ' + name)
            continue
        if ref in used:
            warnings.append('중복 원본 · ' + name)
        used.add(ref)
        f = items[ref]['fields']
        if f.get('Decision') in ('Personal','Duplicate','Hold'):
            warnings.append('원장 제외·보류 · ' + name)
        if any(f.get(k) not in (None,'','UNKNOWN') and f.get(k)!=r.get(k)
               for k in ('Net','Date','Currency')):
            warnings.append('원장과 날짜·금액·통화 비교 · ' + name)
        linked.update(links.get(ref,[]))
    for ref,i in items.items():
        if i['fields'].get('Decision')=='Claim' and ref not in used:
            warnings.append('포함 판단 후 미기입 · ' + i['name'])
    counts = Counter(str(r.get('Date'))[:10] for r in ready)
    events = []
    for e in calendar.get('events',[]):
        start = datetime.fromisoformat(e['start'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Seoul'))
        day = start.date().isoformat()
        if day.startswith(month) and day <= settings.get('through',month+'-31'):
            events.append((day, '종일' if e.get('all_day') else start.strftime('%H:%M'), e['title']))
    rows = []
    notes = settings.get('cards',{})
    for card in cards:
        cid = card['id']
        day = card['Card Date']
        if cid in notes:
            status = notes[cid]
        elif card.get('Decision') in ('Personal','Duplicate') or card['Compare Status'] in ('Excluded','Personal','Preauth') or card['Card Net'] <= 0:
            status = '제외·가승인·취소'
        elif cid in linked or (card.get('receipt_id') and 'receipt:'+card['receipt_id'] in used):
            status = '연결 후보'
        else:
            status = '일정일 미연결' if any(day==e[0] for e in events) else '미연결'
        rows.append([day,card['Card Time'],card['Card Merchant'],card['Card Net'],card['Currency'],status,
                     ' / '.join(t+' '+title for date,t,title in events if date==day)])
    agenda = [[day,t,title,counts[day],settings.get('events',{}).get(day+' '+title,'')] for day,t,title in events]
    return dict(month=month,count=len(ready),files=len(files),warnings=warnings,
                rows=rows,agenda=agenda,fetched=calendar.get('fetched_at'),through=settings.get('through',''),
                ready=ready,book=book.name)


def export_check(result):
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'check.xlsx'
        ready = result.get('ready',[])
        sheets = [SheetSpec('대조 결과',['구분','내용'],[
            ['기준 엑셀',result.get('book','')],['제출 행',result['count']],['파일',result['files']],
            ['자료 기준일',result.get('through','')],['캘린더 저장 시각',result.get('fetched','')],
            ['기준','시간과 결제처를 확인하세요. 같은 날의 일정과 결제가 반드시 연결되지는 않습니다.'],
            *[['확인 필요',w] for w in result['warnings']]]),
            SheetSpec('일정별 확인',['날짜','시각','일정','당일 제출 건수','확인 기록'],result.get('agenda',[])),
            SheetSpec('카드별 확인',['날짜','시각','가맹점','금액','통화','처리','같은 날 일정'],result['rows'])]
        if ready:
            headers=list(ready[0])
            sheets.append(SheetSpec('Dext_Ready',headers,[[r.get(k,'') for k in headers] for r in ready]))
        write_workbook(path,sheets)
        return path.read_bytes()
