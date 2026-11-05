"""Called with the existing Kernel runtime. No direct writes to canonical Markdown."""
import hashlib
import json
from pathlib import Path
import sys
from datetime import date

root=Path(sys.argv[1]).resolve()
settings=json.loads((root/'pkm/obsidian-config.json').read_text())
sys.path.insert(0,settings['kernel_src'])
from bora_kernel.config import Config, Conflict
from bora_kernel.mutate import capture
from bora_kernel.ingest import ingest
from bora_kernel.parser import template, parse, render

config=Config(Path(settings['vault']),Path(settings['runtime']))
config.check()
source=root/'pkm/learning.json'
snapshot=json.loads(source.read_text())
files,expected=capture(config)
relative='projects/receipt-date-learning.md'
sha=hashlib.sha256(source.read_bytes()).hexdigest()
old=parse(relative,files[relative]) if relative in files else None
if old and old.metadata.get('receipt_snapshot_sha256')==sha:
    print(json.dumps({'document':str(config.knowledge/relative),'snapshot_sha256':sha,'duplicate':True}));sys.exit(0)

def safe(value):
    # User notes stay evidence, never become Markdown headings or links.
    return str(value or '미확인').replace('\n',' ').replace('|',' / ').replace('[','(').replace(']',')').replace('<','(').replace('>',')')

events=snapshot['events'];patterns=snapshot['patterns']
block='<!-- receipt-learning:start -->\n'
block+=f'사용자가 저장한 날짜 수정 {len(events)}회, 서로 다른 영수증 {len({e["id"] for e in events})}개.\n\n'
block+='## 관찰된 수정 패턴\n\n'
block+='\n'.join(f'- {safe(p["label"])}: 서로 다른 영수증 {p["receipts"]}개. 개선 제안: {safe(p["proposal"])}.' for p in patterns) if patterns else '아직 날짜 수정 사례가 없습니다. 연결 설정만 완료한 상태입니다.'
block+='\n\n## 최근 사용자 수정\n\n| 시각 | 영수증 ID | 이전 날짜 | 수정 날짜 | 사용자가 선택한 이유 | 메모 |\n|---|---|---|---|---|---|\n'
for e in events[-30:][::-1]:block+='| '+' | '.join(safe(v) for v in [e['at'],e['id'],e.get('before'),e.get('value'),e.get('reason','other'),e.get('note','')])+' |\n'
block+='\n전체 사건은 연결된 불변 원문 JSON과 text/pkm/events에 보존됩니다. 자동 날짜 보정이나 청구 판단 규칙으로 승격하지 않습니다.\n<!-- receipt-learning:end -->'

if old:
    begin=old.body.find('<!-- receipt-learning:start -->');end=old.body.find('<!-- receipt-learning:end -->')
    if begin<0 or end<begin:raise Conflict('Receipt learning managed block is missing; preserve manual changes')
    end+=len('<!-- receipt-learning:end -->')
    oldblock=old.body[begin:end]
    if hashlib.sha256(oldblock.encode()).hexdigest()!=old.metadata.get('receipt_block_sha256'):
        raise Conflict('Receipt learning block was manually changed; preserve and review before syncing')
    body=old.body[:begin]+block+old.body[end:];meta=dict(old.metadata)
else:
    initial=template('Project','영수증 날짜 수정 · 학습 기록',{
        'Goal':'원본을 보존하면서 사용자의 날짜 수정 패턴을 추적하고 후속 개선의 근거로 사용한다.',
        'Success Criteria':'수정 이력과 원문이 연결되고, 사용자의 판단·금액·업로드 상태가 보존된다.',
        'Current State':block,
        'Recent Decisions':'대시보드에서 저장한 수정은 사용자 입력으로 기록한다. 모델이 제안한 규칙은 사용자 결정으로 취급하지 않는다.',
        'Active Assumptions':'같은 영수증의 반복 수정 횟수와 서로 다른 영수증 수를 구분한다.',
        'Active Theses':'반복되는 날짜 오류는 회귀 테스트와 파서 개선 후보이며 자동 적용 대상은 아니다.',
        'Open Questions':'개선 후보는 별도 테스트에서 정확도와 오대조율을 확인해야 한다.',
        'Next Actions':'최소 3개의 서로 다른 영수증에서 반복되는 패턴을 회귀 테스트 후보로 검토한다.',
        'Related Entities':'[[Bora_Knowledge/projects/expenses|업무 운영 · 영수증과 정산]]',
        'Sources':'제한된 접근의 원문 스냅샷에 실제 사용자 수정과 시스템 집계의 구분이 기록된다.'
    },access='restricted',tags=['receipt-learning','user-corrections'])
    doc=parse(relative,initial);body=doc.body;meta=doc.metadata
meta.update(updated=date.today().isoformat(),receipt_snapshot_sha256=sha,receipt_block_sha256=hashlib.sha256(block.encode()).hexdigest())
changes={relative:render(meta,body)}
expenses='projects/expenses.md'
if expenses in files and '[[Bora_Knowledge/projects/receipt-date-learning' not in files[expenses]:
    doc=parse(expenses,files[expenses]);doc.body+='\n\n## 날짜 수정 피드백\n\n[[Bora_Knowledge/projects/receipt-date-learning|영수증 날짜 수정 · 학습 기록]]에서 대시보드 수정 패턴과 개선 후보를 확인한다.\n'
    changes[expenses]=render(doc.metadata,doc.body)
result=ingest(config,source,{'expected':expected,'changes':changes,'message':'update(receipts): record explicit date correction evidence'},access='restricted',role='document',category='documents')
# A successful write is verified against the canonical document, not inferred from process exit.
saved=parse(relative,(config.knowledge/relative).read_text())
assert saved.metadata['receipt_snapshot_sha256']==sha
assert any(s['sha256']==sha and s['access']=='restricted' for s in saved.metadata['sources'])
print(json.dumps({'document':str(config.knowledge/relative),'snapshot_sha256':sha,'duplicate':False,'commit':result.get('commit')}))
