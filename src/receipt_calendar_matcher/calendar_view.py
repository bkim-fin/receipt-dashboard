"""Read-only Apple Calendar overlay and evidence-bound business-trip intervals."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import threading

from .collection import atomic_json
from .dashboard import KST, validate_month, hash_json

COUNTRIES={
 'KR':('한국',['한국','대한민국','인천','김포','서울','korea','seoul','ICN','GMP']),
 'JP':('일본',['일본','도쿄','오사카','후쿠오카','japan','tokyo','osaka','NRT','HND','KIX','FUK']),
 'HK':('홍콩',['홍콩','hong kong','HKG']),
 'BG':('불가리아',['불가리아','소피아','bulgaria','sofia','SOF']),
 'IT':('이탈리아',['이탈리아','로마','밀라노','바리','italy','rome','milan','bari','FCO','MXP','BRI']),
 'TR':('튀르키예',['튀르키예','터키','이스탄불','turkey','türkiye','istanbul','IST']),
 'FR':('프랑스',['프랑스','파리','france','paris','CDG','NCE']),
 'GB':('영국',['영국','런던','united kingdom','london','LHR','LGW']),
 'US':('미국',['미국','뉴욕','샌프란시스코','로스앤젤레스','시카고','united states','new york','san francisco','los angeles','chicago','JFK','SFO','LAX','ORD','MDW']),
 'SG':('싱가포르',['싱가포르','singapore','SIN']),
 'TW':('대만',['대만','타이베이','taiwan','taipei','TPE']),
 'CN':('중국',['중국','상하이','베이징','china','shanghai','beijing','PVG','PEK']),
 'AE':('아랍에미리트',['아랍에미리트','두바이','dubai','DXB','abu dhabi','AUH']),
 'DE':('독일',['독일','프랑크푸르트','germany','frankfurt','FRA']),
 'TH':('태국',['태국','방콕','thailand','bangkok','BKK']),
 'VN':('베트남',['베트남','하노이','호치민','vietnam','hanoi','HAN','SGN']),
 'AU':('호주',['호주','시드니','멜버른','australia','sydney','melbourne','SYD','MEL']),
}

def timestamp(value):
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:raise ValueError('Calendar timestamp needs timezone')
    return dt.astimezone(KST)

def country_mentions(text):
    found=[]
    for code,(_,aliases) in COUNTRIES.items():
        for alias in aliases:
            pattern=re.escape(alias)
            if alias.isascii():pattern=r'(?<![A-Za-z])'+pattern+r'(?![A-Za-z])'
            for m in re.finditer(pattern,text,re.I):found.append((m.start(),code))
    ordered=[]
    for _,code in sorted(found):
        if not ordered or ordered[-1]!=code:ordered.append(code)
    return ordered

def classify_boundary(event):
    title=event['title'];location=event.get('location','');countries=country_mentions(title)
    travel=bool(re.search(r'출국|입국|귀국|출발|도착|항공|비행|flight|depart|arriv|return',title,re.I))
    route=bool(re.search(r'→|->|⇒|\s[-–—/]\s|\bto\b|에서',title,re.I))
    parts=re.split(r'→|->|⇒|\s[-–—/]\s|\bto\b|에서',title,flags=re.I)
    if len(parts)==2:
        origins=set(country_mentions(parts[0]));destinations=set(country_mentions(parts[1]))
        if len(origins)==len(destinations)==1:
            return {'from':origins.pop(),'to':destinations.pop(),'basis':'일정에 명시된 이동 경로'}
    if route and len(countries)>=2:return {'from':countries[0],'to':countries[-1],'basis':'일정에 명시된 이동 경로'}
    if not travel:return None
    if re.search(r'flight\s+to\b',title,re.I) and not countries:
        return {'from':None,'to':None,'basis':'항공 일정의 목적 국가 확인 필요'}
    # Imported flight events put the departure airport in Location. Only use
    # that convention for an explicit "Flight to <destination>" title.
    if re.search(r'flight\s+to\b',title,re.I) and len(set(countries))==1:
        origins=list(dict.fromkeys(country_mentions(location)))
        if len(origins)==1:
            return {'from':origins[0],'to':countries[0],'basis':'항공 일정 목적지와 출발 공항'}
    if countries==['KR'] and re.search(r'\bto\b|행|도착|arriv',title,re.I):
        return {'from':None,'to':'KR','basis':'한국 도착 일정'}
    if not countries:countries=country_mentions(location)
    foreign=list(dict.fromkeys(c for c in countries if c!='KR'))
    if re.search(r'귀국|return',title,re.I) or (re.search('입국',title) and not foreign):
        return {'from':foreign[0] if len(foreign)==1 else None,'to':'KR','basis':'귀국 / 한국 입국 일정'}
    if re.search('입국',title) and len(foreign)==1:return {'from':None,'to':foreign[0],'basis':'해당 국가 입국 일정'}
    if len(foreign)==1 and re.search(r'\bto\b|행|도착|arriv',title,re.I):return {'from':None,'to':foreign[0],'basis':'명시된 도착 국가'}
    if re.search('출국',title) and len(foreign)==1 and not re.search(r'에서\s*출국',title):
        return {'from':'KR','to':foreign[0],'basis':'출국 일정에 명시된 목적 국가'}
    return {'from':None,'to':None,'basis':'이동 방향 또는 국가 확인 필요'}

def derive_trips(events):
    trips=[];pending=[];active=None
    def close(active,end,event):
        start=timestamp(active['start']);finish=timestamp(end)
        if finish<=start or finish-start>timedelta(days=180):
            pending.append({'event':event['id'],'title':event['title'],'reason':'기간 순서 또는 장기 출장 범위 확인 필요'});return
        if finish-start<timedelta(hours=24) and active.get('route'):
            pending.append({'event':event['id'],'title':COUNTRIES[active['country']][0],'reason':'24시간 미만 체류 · 경유 여부 확인 필요'});return
        trips.append({'id':hash_json([active['country'],active['start'],end,active['event'],event['id']]),
            'country_code':active['country'],'country':COUNTRIES[active['country']][0],
            'start':start.date().isoformat(),'end':finish.date().isoformat(),
            'classification':'business_trip','basis':'출국·입국/이동 일정에 따른 자동 분류',
            'evidence':[active['event'],event['id']],'evidence_titles':[active['title'],event['title']]})
    for event in sorted(events,key=lambda e:(e['start'],e['end'],e['id'])):
        boundary=classify_boundary(event)
        if not boundary:continue
        origin,destination=boundary['from'],boundary['to']
        if origin is not None and origin==destination:continue
        if destination is None:
            pending.append({'event':event['id'],'title':event['title'],'reason':boundary['basis']})
            if active:
                pending.append({'event':active['event'],'title':active['title'],'reason':'중간 이동 국가가 불명확해 기간 확인 필요'});active=None
            continue
        if destination=='KR':
            if active and (origin is None or origin==active['country']):close(active,event['start'] if event.get('all_day') else event['end'],event);active=None
            elif active:
                pending.append({'event':event['id'],'title':event['title'],'reason':'귀국 출발 국가와 체류 국가가 다름'});active=None
            else:pending.append({'event':event['id'],'title':event['title'],'reason':'짝이 되는 출국/입국 일정 없음'})
            continue
        if active:
            if destination==active['country']:
                continue # a separate arrival record corroborates the same destination
            if origin==active['country']:close(active,event['start'],event)
            else:pending.append({'event':active['event'],'title':active['title'],'reason':'이동 경로가 이어지지 않음'})
        active={'country':destination,'start':event['start'] if event.get('all_day') else event['end'],'event':event['id'],'title':event['title'],'route':origin is not None}
    if active:pending.append({'event':active['event'],'title':active['title'],'reason':'귀국/다음 국가 출국 일정이 없어 종료일 미확인'})
    return trips,pending

def normalize_events(events):
    unique={}
    for event in events:
        if event.get('status') in {'cancelled','canceled',3}:continue
        key=(event.get('uid') or event.get('id') or event['title'],event['start'],event['end'])
        if key in unique:continue
        timestamp(event['start']);timestamp(event['end'])
        item={k:event.get(k,'') for k in ['id','uid','title','location','start','end','calendar']}
        item['all_day']=bool(event.get('all_day'))
        item['id']=hash_json(key)
        unique[key]=item
    return sorted(unique.values(),key=lambda e:(e['start'],e['id']))

def month_overlay(month,events,trips):
    first=date.fromisoformat(month+'-01');last=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
    days={};visible=[]
    for e in events:
        start=timestamp(e['start']);end=timestamp(e['end'])
        # EventKit end is exclusive; midnight-ending all-day events do not spill into the next day.
        stop=(end-timedelta(microseconds=1)).date() if end>start else start.date()
        day=max(first,start.date());end_day=min(last-timedelta(days=1),stop)
        if day>end_day:continue
        visible.append(e)
        while day<=end_day:
            days.setdefault(day.isoformat(),{'events':[],'trips':[]})['events'].append(e['id']);day+=timedelta(days=1)
    relevant=[]
    for trip in trips:
        start=max(first,date.fromisoformat(trip['start']));stop=min(last-timedelta(days=1),date.fromisoformat(trip['end']))
        if start>stop:continue
        relevant.append(trip)
        while start<=stop:
            days.setdefault(start.isoformat(),{'events':[],'trips':[]})['trips'].append(trip['id']);start+=timedelta(days=1)
    return {'days':days,'events':visible,'trips':relevant}

class CalendarView:
    def __init__(self,dashboard):
        self.dashboard=dashboard;self.root=dashboard.root
        self.folder=self.root/'data/calendar';self.folder.mkdir(parents=True,exist_ok=True)
        self.lock=threading.Lock();self.job={'status':'idle'}

    def get(self,month):
        validate_month(month);path=self.folder/f'{month}.json'
        data=json.loads(path.read_text()) if path.exists() else None
        if data:data['stale']=(datetime.now(timezone.utc)-datetime.fromisoformat(data['fetched_at'])).total_seconds()>900
        return {'job':dict(self.job),'data':data}

    def refresh(self,month):
        validate_month(month)
        if not self.lock.acquire(blocking=False):return dict(self.job)
        self.job={'status':'running','month':month}
        def run():
            try:
                first=datetime.fromisoformat(month+'-01').replace(tzinfo=KST)
                after=(first.replace(day=28)+timedelta(days=4)).replace(day=1)
                start=first-timedelta(days=62);end=after+timedelta(days=62)
                helper=self.root/'build/dashboard_calendar'
                if not helper.is_file():raise ValueError('Apple Calendar 조회 도구가 없습니다.')
                result=subprocess.run([str(helper),start.isoformat(),end.isoformat()],capture_output=True,text=True,timeout=55)
                if result.returncode:raise ValueError('Apple Calendar를 읽지 못했습니다. Mac의 캘린더 접근 권한을 확인해 주세요. 기존 일정은 보존됩니다.')
                raw=json.loads(result.stdout);events=normalize_events(raw['events']);trips,pending=derive_trips(events)
                overlay=month_overlay(month,events,trips)
                visible_ids={e['id'] for e in overlay['events']}
                relevant_pending=[p for p in pending if p['event'] in visible_ids]
                # Keep complete boundary evidence even if a trip starts outside the displayed month.
                needed={eid for t in overlay['trips'] for eid in t['evidence']}
                overlay['evidence_events']=[e for e in events if e['id'] in needed]
                payload={**overlay,'month':month,'pending':relevant_pending,'fetched_at':datetime.now(timezone.utc).isoformat(),
                    'range_start':start.isoformat(),'range_end':end.isoformat(),'source':'Apple Calendar / EventKit',
                    'timezone':'Asia/Seoul','classification_note':'일정 기준 자동 출장 분류. 국가 없는 입국/귀국은 한국 복귀로 해석. 경유·국가·종료일 불명확 시 확인 필요. 영수증 청구 판단은 변경하지 않음.'}
                atomic_json(self.folder/f'{month}.json',payload)
                self.job={'status':'complete','month':month,'events':len(overlay['events']),'trips':len(overlay['trips'])}
            except Exception as e:
                self.job={'status':'failed','month':month,'error':str(e)}
            finally:self.lock.release()
        threading.Thread(target=run,daemon=True).start()
        return dict(self.job)
