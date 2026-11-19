'use strict';
let dextLearningState=null, dextRenderKey=null;
const dextFields={Date:'거래일',Category:'분류',Class:'Class',Description:'설명',Net:'순금액',Tax:'세액',Total:'총액',Currency:'통화',Decision:'포함·제외 판단','Document reference':'문서 참조',Note:'메모'};
$('rule-field').innerHTML=Object.entries(dextFields).map(([k,v])=>`<option value="${esc(k)}">${v}</option>`).join('');
const nextRuleMonth=new Date();nextRuleMonth.setMonth(nextRuleMonth.getMonth()+1,1);
$('rule-month').value=`${nextRuleMonth.getFullYear()}-${String(nextRuleMonth.getMonth()+1).padStart(2,'0')}`;
$('rule-month').min=$('rule-month').value;
const showDextValue=v=>v===null?'미확인':v===''?'(빈 값)':String(v);
async function refreshDextLearning(){
 try{
  const s=await api('/api/dext-learning');dextLearningState=s;
  $('dext-learning-status').textContent=`원문 ${s.sources}개 · 항목 관측 ${s.observations}건 · 수정 후보 ${s.substantive_events}건 / 관측 차이 ${s.events}건 · 이유 확인 필요 ${s.unknown_reasons}건 · 활성 규칙 ${s.rules.filter(r=>r.active).length}개 · ${s.scan.at?formatTime(s.scan.at)+' 확인':'첫 수집 대기'}${s.issues.length?' · 읽기 확인 필요 '+s.issues.length+'개':''}${s.scan.status==='failed'?' · 수집 실패: '+s.scan.error:''}`;
  const renderKey=JSON.stringify([s.recent,s.rules,s.issues]);
  if(renderKey===dextRenderKey)return;
  if(document.activeElement?.matches('[data-reason-input],[data-stop-input]'))return;
  dextRenderKey=renderKey;
  $('dext-events').innerHTML=`<p>최근 100건 표시. 전체 이력은 로컬 DB와 PKM 원문에 보존됩니다. 화면 전후 차이만 있는 기록은 수정 주체와 이유를 추정하지 않습니다.</p><table><thead><tr><th>시각 / 항목</th><th>필드</th><th>수정 전 → 후</th><th>이유 / 근거</th></tr></thead><tbody>${s.recent.map(e=>`<tr><td>${esc(formatTime(e.at))}<br>${esc(e.merchant||e.item)}<small>${esc(e.item)}</small></td><td>${esc(dextFields[e.field]||e.field)}</td><td>${esc(showDextValue(e.before))} → ${esc(showDextValue(e.after))}</td><td>${esc(e.annotation?.reason||e.reason)}<br><small>${esc(e.observation_only?'표시/누락값 관측 차이 · 실제 수정 미확인':e.kind==='observed_difference'?'화면 관측 차이 · 수정 주체 미확인':'Aside 내보내기 · '+e.actor)}</small><input aria-label="수정 이유 보완" maxlength="2000" data-reason-input="${e.id}" placeholder="실제 수정 이유"><button class="text-button" data-dext-reason="${e.id}">이유 보완</button><button class="text-button" data-dext-rule="${e.id}">규칙 초안</button></td></tr>`).join('')||'<tr><td colspan="4">아직 수정 전후가 확인된 기록이 없습니다.</td></tr>'}</tbody></table>${s.issues.length?'<details><summary>읽기 확인 필요</summary>'+s.issues.map(i=>`<p>${esc(i.path.split('/').pop())} · ${esc(i.error)}</p>`).join('')+'</details>':''}`;
  $('dext-rules').innerHTML=s.rules.map(r=>`<div class="pattern"><strong>${esc(r.match.Merchant)} · ${esc(r.match.Currency)} · ${esc(r.from_month)}부터</strong><p>${esc(dextFields[r.field])} → ${esc(r.value)}<br>${esc(r.reason)}</p><span>${r.active?'사용자 확정 · 미래 초안 적용':'중지됨 · 이력 보존'}</span>${r.active?`<input aria-label="규칙 중지 이유" maxlength="2000" data-stop-input="${r.id}" placeholder="중지 이유"><button class="text-button" data-disable-rule="${r.id}">적용 중지</button>`:''}</div>`).join('')||'<p>확정한 규칙이 없습니다. 수정 횟수가 많아져도 자동 확정하지 않습니다.</p>';
 }catch(e){$('dext-learning-status').textContent=e.message;}
}
$('dext-scan').addEventListener('click',async()=>{const b=$('dext-scan');b.disabled=true;try{await api('/api/dext-learning-scan',{});await refreshDextLearning();}catch(e){$('dext-rule-message').textContent=e.message;}finally{b.disabled=false;}});
$('dext-events').addEventListener('click',async ev=>{
 const reason=ev.target.closest('[data-dext-reason]');const rule=ev.target.closest('[data-dext-rule]');
 if(reason){const value=document.querySelector(`[data-reason-input="${reason.dataset.dextReason}"]`).value;if(!value)return;try{await api('/api/dext-learning-annotate',{event_id:reason.dataset.dextReason,reason:value});await refreshDextLearning();}catch(e){$('dext-rule-message').textContent=e.message;}}
 if(rule){const e=dextLearningState.recent.find(e=>e.id===rule.dataset.dextRule);$('rule-merchant').value=e.merchant;$('rule-currency').value=e.currency;$('rule-field').value=e.field;$('rule-value').value=e.after??'';$('rule-reason').value=e.annotation?.reason||(e.reason.startsWith('미확인')?'':e.reason);$('dext-rule-form').dataset.event=e.id;$('rule-confirm').checked=false;$('dext-rule-form').closest('details').open=true;$('dext-rule-form').scrollIntoView({behavior:'smooth'});}
});
$('dext-rule-form').addEventListener('submit',async ev=>{ev.preventDefault();const form=ev.currentTarget,b=form.querySelector('button');b.disabled=true;try{await api('/api/dext-rule-confirm',{revision:dextLearningState.revision,confirmation:'user_confirmed',event_id:form.dataset.event||null,match:{Merchant:$('rule-merchant').value,Currency:$('rule-currency').value},field:$('rule-field').value,value:$('rule-value').value,from_month:$('rule-month').value,reason:$('rule-reason').value});$('rule-confirm').checked=false;$('dext-rule-message').textContent='확정 규칙을 저장했습니다. 다음 정산 초안에 반영하며 기존 판단과 수정값은 유지합니다.';await refreshDextLearning();}catch(e){$('dext-rule-message').textContent=e.message;}finally{b.disabled=false;}});
$('dext-rules').addEventListener('click',async ev=>{const b=ev.target.closest('[data-disable-rule]');if(!b)return;const reason=document.querySelector(`[data-stop-input="${b.dataset.disableRule}"]`).value;if(!reason)return;try{await api('/api/dext-rule-disable',{id:b.dataset.disableRule,reason});await refreshDextLearning();}catch(e){$('dext-rule-message').textContent=e.message;}});
window.addEventListener('receipt-month-rendered',refreshDextLearning);
setInterval(()=>{if(!document.hidden)refreshDextLearning();},15000);
