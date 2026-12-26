import json
from pathlib import Path
from types import SimpleNamespace
from receipt_calendar_matcher.preflight import check_month, export_check
from receipt_calendar_matcher.xlsx_writer import SheetSpec, write_workbook


def test_preflight(tmp_path):
    month = '2020-01'
    folder = tmp_path / 'results' / month / 'Dext_test'
    folder.mkdir(parents=True)
    write_workbook(folder / 'Dext_2020-01.xlsx', [SheetSpec('Dext_Ready',
        ['Receipt','Record ID','Net'], [['a.pdf','receipt:a',5]])])
    files = folder.parent / 'Dext_확정분'
    files.mkdir()
    (files/'a.pdf').write_bytes(b'test')
    cal = tmp_path / 'data/calendar'
    cal.mkdir(parents=True)
    (cal/'2020-01.json').write_text(json.dumps({'events':[
        {'title':'Meeting','start':'2020-01-01T20:00:00Z'}]}))
    card = {'id':'a','Card Date':'2020-01-02','Card Merchant':'Cafe',
            'Card Net':5,'Card Time':'05:00','Currency':'KRW','Compare Status':'Decide'}
    d = SimpleNamespace(root=tmp_path,
        review=SimpleNamespace(result=lambda m:{'result':{'rows':[card]}}),
        auto=SimpleNamespace(get=lambda m:{'data':{'items':[
            {'kind':'receipt','id':'receipt:a','fields':{'Net':5}}]}}))
    result = check_month(d,month)
    assert not result['warnings']
    assert result['rows'][0][5]=='일정일 미연결'
    assert export_check(result).startswith(b'PK')
    card['Decision']='Personal'
    (files/'a.pdf').unlink()
    result=check_month(d,month)
    assert result['rows'][0][5].startswith('제외')
    assert any('파일 없음' in w for w in result['warnings'])
