'use strict';
function actionModel(d){
 const c=d.counts,p=d.progress||{},draft=d.automatic?.data,latest=draft&&!draft.stale,close=d.closeout||{},delivery=d.delivery||{};
 const missing=latest?draft.counts.missing:null,review=latest?draft.counts.review:null;
 const cards=d.cards.filter(x=>x.count===null&&x.label!=='삼성 해외').map(x=>x.label),tasks=[];
 if(c.unavailable)tasks.push({stage:1,text:`보관 파일 ${c.unavailable}개 확인 필요`,target:'photos'});
 if(d.mobile_inbox?.pending)tasks.push({stage:1,text:`Android 수집함 ${d.mobile_inbox.pending}개 수집 대기`,target:'mobile-inbox'});
 if(d.mobile_inbox?.changed||d.mobile_inbox?.errors?.length)tasks.push({stage:1,text:'Android 수집함 파일 검증 확인 필요',target:'mobile-inbox'});
 if(cards.length)tasks.push({stage:1,text:`${cards.join(' · ')} 내역 유무 확인·보완`,target:'collection'});
 if(d.photo_check.state!=='confirmed')tasks.push({stage:1,text:c.photos?`이달 사진 ${c.photos}장 확인`:'이달 영수증 사진 수집 여부 확인',target:'photos'});
 if(missing)tasks.push({stage:1,text:`자료 부족 ${missing}항목 보완`,target:'auto-items-section',filter:'missing'});
 if(review)tasks.push({stage:2,text:`업무 여부·연결 후보 ${review}항목 판단`,target:'auto-items-section',filter:'review'});
 if(c.date_unknown+c.month_mismatch)tasks.push({stage:2,text:`날짜 미확인·월 불일치 ${c.date_unknown+c.month_mismatch}개 확인`,target:'photos'});
 if(latest&&p.total>p.reviewed)tasks.push({stage:2,text:`명시적 판단 미기록 ${p.total-p.reviewed}개 확인`,target:'auto-items-section',filter:'all'});
 if(!latest)tasks.push({stage:2,text:d.automatic?.job?.status==='failed'?'자동 작성 실패 · 원인 확인':'최신 자동 작성 대기 · 완료 여부 미확정',target:'auto-items-section',waiting:true});
 const ready=Boolean(c.total||close.final);
 if(!close.final)tasks.push({stage:3,text:'최종 Dext Excel·확정 금액 등록',target:'invoice-section',waiting:!ready});
 else if(!delivery.dext_complete&&!close.sent)tasks.push({stage:3,text:'최종 Dext 검토 완료 확인',target:'invoice-section'});
 if(!close.sent)tasks.push({stage:3,text:'Invoice 검토·발송 후 실제 발송 확인',target:'settlement-sent-form',waiting:!close.final});
 if(!close.package||close.stale)tasks.push({stage:4,text:close.stale?'변경된 자료로 전달 폴더 다시 작성':'영수증 연결·세무사 전달 폴더 작성',target:'settlement-section',waiting:!close.final||!close.sent});
 else if(close.cleanup!=='complete')tasks.push({stage:4,text:'세무용 사본 검증·정리 대상 승인',target:'settlement-controls'});
 const titles=['자료 보완','예외 판단','정산 확정','보관 승인'];
 const stages=titles.map((title,i)=>{const own=tasks.filter(t=>t.stage===i+1);return {number:i+1,title,tasks:own,state:own.some(t=>!t.waiting)?'확인 필요':own.length?'앞 단계 대기':'현재 확인 항목 없음'};});
 return {stages,tasks:tasks.filter(t=>!t.waiting),waiting:tasks.filter(t=>t.waiting),automatic:latest?draft.counts.complete:null};
}
if(typeof module!=='undefined')module.exports={actionModel};
if(typeof document!=='undefined'){
 const main=document.querySelector('main');
 const panel=document.createElement('section');panel.className='panel action-center';panel.id='action-center';panel.innerHTML='<div class="eyebrow">YOUR NEXT ACTION</div><h2>지금 내가 할 일</h2><p>네 번의 확인으로 정산을 마칩니다. 자동 처리 내역은 아래에 접어두었습니다.</p><div id="action-cards" class="action-cards"></div><div id="preflight" aria-live="polite"></div><div id="settlement-guide" style="overflow-wrap:anywhere"></div><div id="action-next" aria-live="polite"></div>';
 document.querySelector('.heading').after(panel);
 const selectors=[['.review-banner','#metrics','#mobile-inbox','#collection','#photos','#attention','#missing-section'],['#auto-items-section','#reconcile-section','#dext-learning-section'],['#invoice-section','#settlement-sent-form','#settlement-sent-status'],['#settlement-section']];
 const titles=['자료 보완','예외 판단','정산 확정','보관 승인'];
 selectors.forEach((list,i)=>{const group=document.createElement('details');group.id=`action-stage-${i+1}`;group.className='action-group';group.innerHTML=`<summary><span>0${i+1}</span> ${titles[i]} <small id="action-status-${i+1}"></small></summary>`;main.append(group);list.forEach(selector=>{const node=document.querySelector(selector);if(node)group.append(node);});});
 const auto=document.createElement('details');auto.id='automatic-details';auto.className='action-group';auto.innerHTML='<summary>자동 처리·전체 진행·지난 확인 기록 <small id="action-auto-count"></small></summary>';main.append(auto);
 for(const selector of ['.auto-panel','.flow-panel','#dext-audit-section','#learning-section']){const n=document.querySelector(selector);if(n)auto.append(n);}
 const footer=main.querySelector('footer');if(footer)main.append(footer);
 let displayedMonth=null;
 function renderActions(){if(!data)return;const model=actionModel(data);$('action-cards').innerHTML=model.stages.map(s=>`<a href="#action-stage-${s.number}" class="action-card ${s.state==='확인 필요'?'needs-action':''}"><span>0${s.number}</span><strong>${s.title}</strong><b>${s.state}</b><small>${s.tasks.filter(t=>!t.waiting).length}가지 확인 항목</small></a>`).join('');
 $('settlement-guide').innerHTML=settlementGuide(data);
 $('action-next').innerHTML='<h3>먼저 확인할 것</h3>'+(model.tasks.length?'<ul>'+model.tasks.map(t=>`<li><a href="#${t.target}" ${t.filter?`data-action-filter="${t.filter}"`:''}><span>${titles[t.stage-1]}</span> ${esc(t.text)}</a></li>`).join('')+'</ul>':'<p>현재 데이터에서 확인할 항목이 없습니다. 한 달치 자료의 완비를 자동 보증하는 것은 아닙니다.</p>');
 model.stages.forEach(s=>$(`action-status-${s.number}`).textContent=s.state);
 $('action-auto-count').textContent=model.automatic===null?'최신 결과 대기':`기본값 자동 작성 ${model.automatic}항목 · 청구 승인과 별개`;
 if(displayedMonth!==data.month){displayedMonth=data.month;model.stages.forEach(s=>$(`action-stage-${s.number}`).open=false);$('automatic-details').open=false;const first=model.tasks[0];if(first)$(`action-stage-${first.stage}`).open=true;}
 renderMobileInbox(data.mobile_inbox);
 }
 function reveal(target){let n=target;while(n){if(n.tagName==='DETAILS')n.open=true;n=n.parentElement;}target.scrollIntoView({behavior:'smooth',block:'start'});}
 document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(!a)return;const target=document.getElementById(a.getAttribute('href').slice(1));if(!target)return;e.preventDefault();if(a.dataset.actionFilter){$('auto-filter').value=a.dataset.actionFilter;renderAutoRows();}reveal(target);});
let checkVersion=0;
async function renderPreflight(){
 const month=data.month,version=++checkVersion,box=$('preflight');
 box.textContent='일정·카드·영수증·엑셀 대조 중…';
 try{
  const report=await api('/api/preflight?month='+month);
  if(version!==checkVersion||month!==data.month)return;
  const rows=report.rows.filter(r=>r[5].startsWith('확인')||r[5]==='일정일 미연결');
  rows.sort((a,b)=>Number(b[5].startsWith('확인'))-Number(a[5].startsWith('확인')));
  const gaps=(report.agenda||[]).filter(r=>!r[3]&&!r[4]&&!/포커스 시간|weekly call|broker report call|ringle lesson/i.test(r[2]));
  const line=r=>'<li>'+esc(r[0]+' '+r[1]+' · '+r[2]+' · '+r[3].toLocaleString()+' '+r[4]+' · '+r[5])+'</li>';
  box.innerHTML='<h3>엑셀 최종 검토 전 대조</h3><p>'+esc(report.through||month)+' 기준 · 일정 '+(report.agenda||[]).length+'개 · 카드 '+report.rows.length+'건 · 제출 '+report.count+'행 · 파일 '+report.files+'개</p>'+
   report.warnings.map(w=>'<p class="warn">'+esc(w)+'</p>').join('')+
   '<ul>'+rows.filter(r=>r[5].startsWith('확인')).map(line).join('')+'</ul>'+
   '<details><summary>같은 날 일정이 있는 미연결 거래 '+rows.filter(r=>r[5]==='일정일 미연결').length+'건</summary><p>업무 관련성은 별도 판단이 필요합니다.</p><ul>'+rows.filter(r=>r[5]==='일정일 미연결').map(line).join('')+'</ul></details>'+
   '<details><summary>제출 내역이 없는 날의 일정 보기</summary><p>지출이 없는 일정도 포함됩니다.</p><ul>'+gaps.map(r=>'<li>'+esc(r.slice(0,3).join(' '))+'</li>').join('')+'</ul></details>'+
   '<a class="text-button" href="/api/preflight.xlsx?month='+encodeURIComponent(month)+'">다시 대조하고 검토 엑셀 받기</a>';
 }catch(e){if(version===checkVersion)box.textContent='사전 대조 실패 · '+e.message;}
}
window.addEventListener('receipt-month-rendered',renderPreflight);
 window.addEventListener('receipt-month-rendered',renderActions);
 window.addEventListener('receipt-closeout-rendered',renderActions);
 function renderMobileInbox(s){if(!s)return;$('mobile-inbox-status').textContent=`수집함 ${s.files}개 · 보존본 검증 ${s.collected}개 · 수집 대기 ${s.pending}개 · 확인 필요 ${s.changed+s.errors.length}개`;$('mobile-inbox-path').textContent=s.path;$('mobile-inbox-note').textContent=s.connection+' / '+s.month_basis;$('mobile-inbox-errors').textContent=s.errors.join(' · ');}
 $('open-mobile-inbox').addEventListener('click',async()=>{try{await api('/api/open-mobile-inbox',{});}catch(e){notice(e.message,true);}});
}
function settlementGuide(d){
 const a=d.automatic?.data,p=d.progress||{};
 const cards=d.cards.map(x=>esc(x.label)+' '+(x.count==null?'미등록':x.count+'건')).join(' · ');
 const head='<h3>'+esc(d.month)+' 정산 현황</h3><p>'+cards+'</p>';
 if(!a||a.stale||!a.guide)return head+'<a href="#reconcile-section">최신 대조 결과 확인하기</a>';
 const byId=new Map(a.items.map(i=>[i.id,i]));
 const pending=a.guide.filter(g=>g.status==='확인');
 const rest=a.guide.filter(g=>g.status!=='확인');
 const list=rows=>'<ul>'+rows.map(g=>{
   const i=byId.get(g.id),f=i.fields;
   return '<li><b>'+esc(g.status)+'</b> '+esc(f.Date||'날짜 미확인')+' · '+esc(i.name)+' · '+esc(String(f.Net?.toLocaleString()??'미확인'))+' '+esc(f.Currency||'')+'<br>'+esc(g.note)+'</li>';
 }).join('')+'</ul>';
 const next=pending.length?'증빙 '+pending.length+'건을 먼저 확인하세요':'카드별 미연결 거래와 업무 여부를 검토하세요';
 return head+'<strong>영수증·문서 '+a.guide.length+'개 · 판단 기록 '+(p.reviewed??'–')+' / '+(p.total??'–')+' · 업로드 표시 '+(p.uploaded??'–')+'</strong><p><a href="#reconcile-section">'+next+' →</a></p>'+
 list(pending.slice(0,3))+(pending.length>3?'<details><summary>추가 확인 '+(pending.length-3)+'건</summary>'+list(pending.slice(3))+'</details>':'')+
 '<details><summary>일치 후보와 분리 항목 '+rest.length+'건 보기</summary>'+list(rest)+'</details><small>날짜·통화·금액 기준 후보입니다. 청구와 제출은 별도 확인이 필요합니다. 삼성 해외 결제분이 빠졌다면 해외 내역을 추가하세요.</small>';
}
