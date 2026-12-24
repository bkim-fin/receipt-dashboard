"""Read-only receipt evidence for settlement review."""
import re
from collections import Counter
from itertools import combinations


def guide(items, rows, parsed):
    receipts = [i for i in items if i['kind'] == 'receipt']
    def key(f):
        return f.get('Date'), f.get('Currency'), str(f.get('Net'))
    counts = Counter(key(i['fields']) for i in receipts)
    result = []
    for item in receipts:
        f, name = item['fields'], item['name']
        date, currency, _ = key(f)
        amount = f.get('Net')
        raw = parsed.get(item['id'], {})
        status, note = '확인', '업무 목적과 증빙 확인'
        links = []
        if f.get('Decision') in ('Personal', 'Duplicate', 'Hold'):
            status, note = '기존 판단', f['Decision']
        elif re.match(r'BK\d{4}_(monthly|reimbursement)\b', name, re.I):
            status, note = '발행 문서', '청구 후보와 분리 · 발행 인보이스'
        elif isinstance(amount, (float, int)) and amount == 0:
            status, note = '무상', '결제액 0 · 청구액 없음'
        elif raw.get('amount') and amount and str(raw['amount']) != str(amount) and str(raw['amount']).removesuffix('.0') != str(amount).removesuffix('.0'):
            note = f"작업표와 원본 인식액 {raw['amount']:,} {raw.get('currency')} 비교 · 기존 값 유지"
        elif not date or not isinstance(amount, (float, int)) or currency in (None, '', 'UNKNOWN'):
            note = '원본에서 날짜·통화·금액 확인'
        elif counts[key(f)] > 1:
            note = '같은 날 같은 금액의 증빙 여러 장 · 중복 청구 확인'
        else:
            grab = name.lower().startswith('grab_')
            cash = re.search(r'Uber Cash\s*₩([\d,]+)', raw.get('text','')) if name.startswith('Uber_') else None
            credit = int(cash[1].replace(',','')) if cash and currency == 'KRW' else 0
            pool = [r for r in rows if r['Card Date']==date and r['Currency']==currency
                    and r['Compare Status'] not in ('Personal','Preauth','Excluded')
                    and r.get('Decision') not in ('Personal','Duplicate','Hold')
                    and r['Card Net'] > 0 and (not grab or 'GRAB' in r['Card Merchant'].upper())
                    and r.get('receipt_id') in (None,'',item['id'][8:])]
            matches = [[r] for r in pool if abs(r['Card Net']+credit-amount)<.005]
            if grab:
                matches += [list(pair) for pair in combinations(pool,2)
                            if abs(sum(r['Card Net'] for r in pair)-amount)<.005]
            if credit and credit==amount:
                status, note = '잔액 결제', 'Uber Cash 전액 · 카드 불필요'
            elif len(matches)==1:
                links = matches[0]
                status = '분할 후보' if credit or len(links)>1 else '일치 후보'
                note = ' + '.join(f"{r['Card Source']} {r['Card Net']:g}" if r['Card Net']<100000 else f"{r['Card Source']} {r['Card Net']:,}" for r in links)
                if credit:
                    note += f' + Uber Cash {credit:,}'
                if any(r['Compare Status']=='PDF Needed' for r in links):
                    note += ' · PDF 보완 필요'
                    status = '확인'
            elif matches:
                note = '카드 후보 여러 건 · 거래 시각 대조'
            else:
                note = '같은 날 일치 내역 없음 · 시차·결제수단 확인'
                if grab or 'intercontinental' in str(f.get('Merchant')).lower():
                    token = 'GRAB' if grab else 'INTERCONTINENTAL'
                    near = [r for r in rows if token in r['Card Merchant'].upper() and r['Currency']==currency and r['Card Net']>0]
                    if near:
                        closest = min(near,key=lambda r:abs(r['Card Net']-amount))
                        note += f" · 월내 근접액 {closest['Card Date']} {closest['Card Net']:,} {currency} (미연결)"
        result.append(dict(id=item['id'],status=status,note=note,links=[r['id'] for r in links]))
    used = Counter(k for g in result for k in g['links'])
    for g in result:
        if any(used[k]>1 for k in g['links']):
            g.update(status='확인',note='카드 거래 중복 후보 · 증빙 비교',links=[])
    return result
