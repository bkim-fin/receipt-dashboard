'use strict';
let autoLimit=20,autoMonth=null,deliveryRevision=null,deliveryDirty=false,deliveryBusy=false;
const autoLabels={complete:'자동 작성 완료',review:'내가 확인할 것',missing:'자료 부족'};
function renderAutomatic(){
 const state=data.automatic||{},draft=state.data,job=state.job||{};
 if(autoMonth!==data.month){autoMonth=data.month;autoLimit=20;deliveryDirty=false;$('auto-filter').value='action';$('dext-confirm-check').checked=false;$('delivery-message').textContent='';}
 $('auto-state').textContent=job.status==='running'?'자동 작성 중':job.status==='failed'?'자동 작성 보류':draft?.stale?'새 자료 반영 대기':draft?'작성값 저장됨':'자동 작성 대기';
 const notes={complete:'기본값 작성 완료 · 청구 승인과 별개',review:'연결 후보·날짜·업무 여부 확인',missing:'영수증·카드내역·필수값 보완'};
 $('auto-summary').innerHTML=Object.entries(autoLabels).map(([key,label])=>{const count=draft?.counts[key],pct=draft?.total?Math.round(count/draft.total*100):null;return `<button class="auto-card ${key}" data-auto-filter="${key}"><span>${label}</span><strong>${count??'—'}<small>건 ${pct===null?'':`· ${pct}%`}</small></strong><p>${notes[key]}</p></button>`;}).join('');
 $('auto-status').textContent=[job.status==='running'?`${monthName(job.month)} 처리 중`:job.status==='failed'?job.error:'서버 실행 중 로컬 폴더는 1분마다, 수집 DB 변경은 10초마다 확인합니다.',draft?`${formatTime(draft.at)} 작성${draft.stale?' · 아래 수치는 이전 결과입니다.':''}`:'자료를 읽고 기본값을 작성하면 건수가 표시됩니다.',draft?.basis||'기존 수정값·판단·업로드 체크를 유지합니다.'].join(' ');
 $('auto-csv').hidden=!draft||draft.stale;$('auto-csv').href=`/api/auto-drafts.csv?month=${data.month}`;
 renderAutoRows();renderDelivery();
}
function renderAutoRows(){
 const draft=data.automatic?.data,filter=$('auto-filter').value,items=(draft?.items||[]).filter(i=>filter==='all'||filter==='action'&&i.bucket!=='complete'||i.bucket===filter);
 $('auto-item-count').textContent=draft?`${items.length}항목 · ${Math.min(items.length,autoLimit)}개 표시`:'';
 $('auto-more').hidden=items.length<=autoLimit;
 $('auto-rows').innerHTML=items.slice(0,autoLimit).map(i=>{const f=i.fields;return `<tr><td>${i.kind==='receipt'?`<button class="text-button auto-receipt" data-receipt="${esc(i.id.slice(8))}">${esc(i.name)} ↗</button>`:esc(i.name)}<br><span class="badge ${i.bucket==='complete'?'':'warn'}">${autoLabels[i.bucket]}</span><small>${i.kind==='receipt'?' 영수증':' 카드 거래'}</small></td><td>${esc(f.Date||'날짜 미확인')}<br>${esc(f.Merchant||'거래처 미확인')}<br><b>${esc(f.Net??'금액 미확인')} ${esc(f.Currency||'')}</b></td><td>${esc(f.Category||'')}<br>${esc(f.Class||'미분류')}<br>${esc(f.Description||'설명 미작성')}<details><summary>값의 출처</summary>${Object.entries(i.sources).filter(([k])=>['Date','Merchant','Net','Tax','Total','Currency','Category','Class','Description','Decision'].includes(k)).map(([k,v])=>`<p>${esc(k)} · ${esc(v)}</p>`).join('')}${Object.keys(i.saved_card_fields||{}).length?`<p>연결 카드의 기존 수정값 보존</p><pre>${esc(JSON.stringify(i.saved_card_fields,null,2))}</pre>`:''}</details></td><td>${esc(decisionLabels[f.Decision]||f.Decision||'미판단')} · ${esc(f.Uploaded||'☐')}${f.Note?`<p>${esc(f.Note)}</p>`:''}</td><td>${esc(i.reason)}</td></tr>`;}).join('')||`<tr><td colspan="5">${draft?'이 상태의 항목이 없습니다.':'자동 작성 결과를 기다리고 있습니다.'}</td></tr>`;
}
function renderDelivery(){
 const state=data.delivery;if(!state)return;
 if(!deliveryDirty&&!deliveryBusy){deliveryRevision=state.revision;$('invoice-state').value=state.invoice.status;$('invoice-reference').value=state.invoice.reference||'';}
 $('invoice-fields').disabled=!state.dext_complete||deliveryBusy;
 $('dext-done').disabled=!state.can_confirm||state.dext_complete||!$('dext-confirm-check').checked||deliveryBusy;
 $('dext-reopen').hidden=!state.dext_complete;
 $('dext-confirm-check').disabled=state.dext_complete||deliveryBusy;
 const done=state.invoice_current&&state.invoice.status==='complete';
 $('invoice-badge').textContent=state.prior_invoice_sent?'기존 발송 기록 확인':done?'Invoice 작성 완료':state.dext_complete?'Invoice 작성 가능':'Dext 완료 대기';
 $('delivery-status').textContent=state.dext_complete?'Dext 완료를 확인했습니다. 작성한 Invoice의 상태와 파일·링크를 기록하세요.':state.dext_recorded?'완료 확인 이후 자료가 바뀌었습니다. 기존 Invoice 기록은 보존됩니다. Dext를 다시 확인해 주세요.':'Dext 처리를 완료한 뒤 확인란을 체크하면 Invoice 단계를 진행할 수 있습니다.';
}
async function saveDelivery(action){
 const month=data.month;deliveryBusy=true;renderDelivery();
 try{await api('/api/delivery',{month,action,revision:deliveryRevision,invoice_status:$('invoice-state').value,reference:$('invoice-reference').value});deliveryDirty=false;$('dext-confirm-check').checked=false;$('delivery-message').textContent='완료 기록을 저장했습니다. 원본과 기존 판단은 유지됩니다.';await loadMonth(false);}
 catch(e){$('delivery-message').textContent=e.message;}
 finally{deliveryBusy=false;renderDelivery();}
}
window.addEventListener('receipt-month-rendered',renderAutomatic);
$('auto-summary').addEventListener('click',e=>{const b=e.target.closest('[data-auto-filter]');if(!b)return;$('auto-filter').value=b.dataset.autoFilter;autoLimit=20;renderAutoRows();if($('action-stage-2'))$('action-stage-2').open=true;$('auto-items-section').scrollIntoView({behavior:'smooth'});});
$('auto-filter').addEventListener('change',()=>{autoLimit=20;renderAutoRows();});
$('auto-more').addEventListener('click',()=>{autoLimit+=40;renderAutoRows();});
$('auto-rows').addEventListener('click',e=>{const b=e.target.closest('[data-receipt]');if(b)openReceiptById(b.dataset.receipt);});
$('dext-confirm-check').addEventListener('change',renderDelivery);
$('dext-done').addEventListener('click',()=>saveDelivery('confirm_dext'));
$('dext-reopen').addEventListener('click',()=>saveDelivery('reopen_dext'));
$('invoice-state').addEventListener('change',()=>{deliveryDirty=true;});
$('invoice-reference').addEventListener('input',()=>{deliveryDirty=true;});
$('invoice-form').addEventListener('submit',e=>{e.preventDefault();saveDelivery('invoice');});
