"""Recoverable projections of explicit edits, never self-applied matching rules."""
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading

from .collection import atomic_json
from .receipt_review import REASONS

def pattern_summary(events):
    groups=defaultdict(set)
    for e in events: groups[e.get('reason','other')].add(e['id'])
    return [{'reason':reason,'label':REASONS.get(reason,REASONS['other']),'receipts':len(ids),
             'proposal': '회귀 테스트 사례로 추가하고 날짜 추출 규칙을 검토' if len(ids)>=3 else '사례 수집 중 · 자동 규칙 변경 없음'}
            for reason,ids in sorted(groups.items(),key=lambda p:(-len(p[1]),p[0]))]

class ReceiptLearning:
    def __init__(self,dashboard):
        self.dashboard=dashboard;self.root=dashboard.root;self.lock=threading.Lock();self.dirty=False
        self.folder=self.root/'pkm';self.folder.mkdir(exist_ok=True)
        self.status_path=self.folder/'sync-status.json'

    def events(self):
        events={}
        for path in self.dashboard.review.paths():
            state=json.loads(path.read_text())
            for e in state.get('events',[]):
                if e.get('field')!='Date' or not e.get('event_id') or not e.get('id','').startswith('receipt:'):continue
                if e.get('source') not in {'dashboard-date','workbook','explicit'}:continue
                item={**e,'owner_month':e.get('owner_month',path.parent.name)}
                if e['event_id'] in events and events[e['event_id']]!=item:raise ValueError('PKM event identity conflict')
                events[e['event_id']]=item
        return sorted(events.values(),key=lambda e:(e['at'],e['event_id']))

    def status(self):
        state=json.loads(self.status_path.read_text()) if self.status_path.exists() else {'status':'pending'}
        events=self.events()
        return {**state,'events':len(events),'unique_receipts':len({e['id'] for e in events}),
                'patterns':pattern_summary(events),'recent':events[-8:][::-1],
                'running':self.lock.locked(),'configured':(self.folder/'obsidian-config.json').exists()}

    def project(self):
        events=self.events();folder=self.folder/'events';folder.mkdir(exist_ok=True)
        for event in events:
            path=folder/(event['event_id']+'.json')
            if path.exists():
                if json.loads(path.read_text())!=event:raise ValueError('Saved PKM evidence changed; manual review required')
            else:
                # Immutable evidence; review ledger is the durable retry source.
                temporary=path.with_suffix('.pending')
                with temporary.open('w') as f:
                    json.dump(event,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
                try:os.link(temporary,path)
                except FileExistsError:
                    if json.loads(path.read_text())!=event:raise ValueError('PKM evidence collision')
                finally:temporary.unlink()
        dext=self.dashboard.dext_learning.project()
        snapshot={'dext':dext,'version':2,'purpose':'영수증 날짜 및 Dext 수정 이력; 사용자 확정 규칙만 미래 정산 초안에 반영',
                  'authorization':json.loads((self.folder/'authorization.json').read_text()) if (self.folder/'authorization.json').exists() else None,
                  'events':events,'patterns':pattern_summary(events)}
        atomic_json(self.folder/'learning.json',snapshot)
        lines=['# 영수증 날짜 수정 PKM','',f'수정 {len(events)}회 · 서로 다른 영수증 {len({e["id"] for e in events})}개','',
               '사용자가 저장한 날짜 수정이 근거입니다. 반복 패턴은 개선 제안이며 다른 영수증에 자동 적용하지 않습니다.','']
        for item in snapshot['patterns']:lines.append(f'- {item["label"]}: 영수증 {item["receipts"]}개 — {item["proposal"]}')
        lines += ['', f'Dext 수정 {len(dext["events"])}건 · 확정 규칙 {len(dext["rules"])}개 · 별도 DB: data/dext_learning.sqlite3', 'Aside가 저장한 구조화된 작업 파일을 읽습니다. 기록이 없는 변경/이유는 추정하지 않습니다. 기존 수정값과 판단은 규칙보다 우선합니다.', '', '사건별 원문: events/ · 기계 판독용: learning.json · Obsidian 상태: sync-status.json']
        (self.folder/'README.md').write_text('\n'.join(lines)+'\n')
        return snapshot

    def sync(self):
        snapshot=self.project();config_path=self.folder/'obsidian-config.json'
        if not config_path.exists():
            atomic_json(self.status_path,{'status':'local_only','local_events':len(snapshot['events'])});return
        config=json.loads(config_path.read_text())
        atomic_json(self.status_path,{'status':'syncing','local_events':len(snapshot['events'])})
        result=subprocess.run([config['python'],str(self.root/'scripts/sync_receipt_pkm.py'),str(self.root)],capture_output=True,text=True,timeout=240)
        (self.folder/'last-sync.log').write_text(result.stdout+'\n'+result.stderr)
        if result.returncode:raise ValueError('Obsidian 저장이 대기 중입니다. 로컬 수정 기록은 보존되며 다시 시도할 수 있습니다.')
        receipt=json.loads(result.stdout)
        atomic_json(self.status_path,{'status':'synced','synced_at':datetime.now(timezone.utc).isoformat(),'local_events':len(snapshot['events']),**receipt})

    def schedule(self):
        self.dirty=True
        if not self.lock.acquire(blocking=False):return
        def run():
            try:
                while self.dirty:
                    self.dirty=False
                    try:self.sync()
                    except Exception as e:
                        atomic_json(self.status_path,{'status':'pending','error':str(e),'at':datetime.now(timezone.utc).isoformat()})
                        break
            finally:self.lock.release()
        threading.Thread(target=run,daemon=True).start()
