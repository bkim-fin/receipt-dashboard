from datetime import timedelta
import json
import time
from types import SimpleNamespace

from receipt_calendar_matcher.calendar_view import CalendarView, classify_boundary, derive_trips, month_overlay, normalize_events, timestamp

def event(title,day,end=None,location='',all_day=False,uid=None):
    return {'id':uid or title,'uid':uid or title,'title':title,'start':day+'T09:00:00+09:00',
            'end':(end or day)+'T11:00:00+09:00','all_day':all_day,'location':location,'calendar':'Test'}

def test_paired_departure_return_country_and_evidence():
    es=normalize_events([event('홍콩 출국','2026-06-01'),event('귀국','2026-06-05')])
    trips,pending=derive_trips(es)
    assert not pending and len(trips)==1
    assert (trips[0]['country_code'],trips[0]['start'],trips[0]['end'])==('HK','2026-06-01','2026-06-05')
    assert trips[0]['evidence']==[e['id'] for e in es]

def test_imported_flights_use_departure_airport_and_separate_foreign_countries():
    es=normalize_events([event('Flight to Bari (W6 4361)','2026-07-26',location='Sofia SOF'),event('Flight to Sofia (W6 4362)','2026-07-30',location='Bari BRI')])
    trips,pending=derive_trips(es)
    assert [(t['country_code'],t['start'],t['end']) for t in trips]==[('IT','2026-07-26','2026-07-30')]
    assert len(pending)==1 and '종료일' in pending[0]['reason']

def test_domestic_flights_never_start_international_trip():
    es=normalize_events([event('Flight to Chicago','2026-05-08',location='San Francisco SFO'),event('Southwest Flight San Francisco to Chicago (Midway)','2026-05-08'),event('Flight to Los Angeles','2026-05-15',location='Chicago ORD')])
    assert derive_trips(es)==([],[])

def test_unpaired_and_unknown_country_remain_pending():
    assert not derive_trips(normalize_events([event('일본 출국','2026-07-01')]))[0]
    es=normalize_events([event('출국','2026-07-01'),event('입국','2026-07-10')])
    trips,pending=derive_trips(es)
    assert not trips and len(pending)==2
    assert classify_boundary(event('Flight to Unknown','2026-07-01',location='Sofia SOF'))['to'] is None

def test_unknown_intermediate_movement_does_not_invent_stay():
    es=normalize_events([event('한국 → 홍콩','2026-07-01'),event('Flight to Unknown','2026-07-04'),event('귀국','2026-07-10')])
    assert not derive_trips(es)[0]

def test_all_day_end_exclusive_timezone_and_cross_month():
    e=event('출장 회의','2026-06-30',all_day=True)
    e.update(start='2026-06-29T15:00:00Z',end='2026-07-01T15:00:00Z')
    es=normalize_events([e])
    assert set(month_overlay('2026-07',es,[])['days'])=={'2026-07-01'}
    assert timestamp(e['start']).date().isoformat()=='2026-06-30'

def test_all_day_boundaries_use_start_not_exclusive_end():
    start=event('일본 출국','2026-06-30',all_day=True);start.update(start='2026-06-29T15:00:00Z',end='2026-06-30T15:00:00Z')
    end=event('귀국','2026-07-02',all_day=True);end.update(start='2026-07-01T15:00:00Z',end='2026-07-02T15:00:00Z')
    trips,_=derive_trips(normalize_events([start,end]))
    assert trips[0]['start']=='2026-06-30' and trips[0]['end']=='2026-07-02'
    assert set(month_overlay('2026-07',[],trips)['days'])=={'2026-07-01','2026-07-02'}

def test_deduplicate_and_cancelled_events():
    e=event('회의','2026-07-01',uid='same')
    cancelled=event('홍콩 출국','2026-07-01');cancelled['status']='cancelled'
    assert len(normalize_events([e,dict(e),cancelled]))==1

def test_short_transit_is_not_confirmed_country_trip():
    es=normalize_events([event('한국 → 홍콩','2026-07-01'),event('홍콩 → 이탈리아','2026-07-01'),event('이탈리아 → 한국','2026-07-05')])
    trips,pending=derive_trips(es)
    assert [t['country_code'] for t in trips]==['IT']
    assert pending

def test_calendar_failure_preserves_cached_data(tmp_path,monkeypatch):
    view=CalendarView(SimpleNamespace(root=tmp_path))
    path=view.folder/'2026-07.json';before={'month':'2026-07','fetched_at':'2026-11-04T00:00:00+00:00','events':[{'title':'retain'}]}
    path.write_text(json.dumps(before));(tmp_path/'build').mkdir();(tmp_path/'build/dashboard_calendar').touch()
    monkeypatch.setattr('receipt_calendar_matcher.calendar_view.subprocess.run',lambda *a,**kw:SimpleNamespace(returncode=2,stdout=''))
    view.refresh('2026-07')
    limit=time.monotonic()+2
    while view.job['status']=='running' and time.monotonic()<limit:time.sleep(.01)
    assert view.job['status']=='failed' and json.loads(path.read_text())==before
