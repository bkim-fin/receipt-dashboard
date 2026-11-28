'use strict';
let settlementState=null,settlementMonth=null,settlementPlan=null,settlementDirty=false,settlementBusy=false;
const settlementMessage=m=>{$('settlement-message').textContent=m;};
function settlementButtons(){
 $('settlement-build').disabled=settlementBusy||!settlementState?.can_build||!$('settlement-map-check').checked;
 $('settlement-clean').disabled=settlementBusy||!settlementPlan||!$('settlement-clean-check').checked;
 for(const id of ['settlement-load','settlement-plan','settlement-open','settlement-verify'])$(id).disabled=settlementBusy;
 $('settlement-sent-form').querySelector('button').disabled=settlementBusy;
}
function clearSettlementPlan(){settlementPlan=null;$('settlement-clean-check').checked=false;$('settlement-clean-check').disabled=true;$('settlement-clean-plan').innerHTML='';settlementButtons();}
function renderSettlement(s){
 if(data&&data.month===s.month){data.closeout={sent:!!s.sent,final:!!s.final,package:!!s.package,cleanup:s.package?.cleanup.status,stale:s.stale};window.dispatchEvent(new CustomEvent('receipt-closeout-rendered'));}
 $('settlement-sent-status').textContent=s.sent?`사용자 발송 확인: ${s.sent.reference} · ${s.sent.sent_date}`:'Invoice 작성 완료와 발송 완료는 별개입니다. 실제 발송 후 위에 확인을 남겨주세요.';
 $('settlement-input-status').textContent=s.error||`${s.items.length}개 원본 · ${s.final?s.final.filename+' 등록됨':'최종 Dext Excel을 위 Invoice 단계에서 등록해 주세요.'} · ${s.sent?'발송 확인됨':'발송 확인 필요'}`;
 $('settlement-map-check').checked=false;
 const addresses=new Map(s.final_rows.map(r=>[r.key,`${r.sheet}!${r.row}`]));
 $('settlement-edit-table').innerHTML=`<datalist id="settlement-dext-addresses"><option value="미제출 보관"></option>${s.final_rows.map(r=>`<option value="${esc(r.sheet+'!'+r.row)}" label="${esc(r.label)}"></option>`).join('')}</datalist><table><thead><tr><th>원본 파일</th><th>월 · 날짜 / 기존 판단</th><th>최종 Dext 시트!행</th><th>보관 이유 · 메모</th></tr></thead><tbody>${s.items.map(i=>`<tr data-closeout-id="${i.id}"><td><button class="text-button" type="button" data-closeout-receipt="${i.id}">${esc(i.original_name)} ↗</button></td><td>${esc(i.month)}<br>${esc(i.date||'거래일 미확인')}<br><small>${esc(decisionLabels[i.decision]||i.decision)}</small></td><td><input data-closeout-ref aria-label="${esc(i.original_name)}의 Dext 행" list="settlement-dext-addresses" value="${esc(addresses.get(i.suggested_ref)||'')}" placeholder="시트!행 또는 미제출 보관"></td><td><input data-closeout-note maxlength="1000" aria-label="${esc(i.original_name)} 보관 이유" placeholder="미제출 보관일 때 필수"></td></tr>`).join('')||'<tr><td colspan="4">선택한 월의 영수증이 없습니다.</td></tr>'}</tbody></table>`;
 renderSettlementUnlinked();
 const p=s.package;$('settlement-controls').hidden=!p;
 $('settlement-badge').textContent=s.stale?'자료 변경 · 새 폴더 필요':p?.cleanup.status==='complete'?'정리 완료':p?'전달 폴더 작성됨':'폴더 작성 대기';
 if(!p){$('settlement-package').innerHTML='';return;}
 const fileIndex=new Map(p.files.map((f,index)=>[f.path,index]));
 $('settlement-package').innerHTML=`<h3>세무사용 영수증 대조표 · ${p.rows.length}개</h3><p>${esc(p.folder)}${s.stale?' · 최종 자료가 바뀌어 이 폴더로 정리할 수 없습니다.':''}</p><p><a href="/handoff/${p.id}/${fileIndex.get('02_Dext최종제출목록.xlsx')}">최종 Dext Excel 받기</a> · <a href="/handoff/${p.id}/${fileIndex.get('03_영수증파일대조표.xlsx')}">영수증 이름 대조표 받기</a></p><div class="table-scroll"><table><thead><tr><th>번호 · 월</th><th>원래 파일명</th><th>바뀐 파일명</th><th>최종 Dext 위치 · 보관 이유</th></tr></thead><tbody>${p.rows.map(r=>`<tr><td>${esc(r.number)}<br>${esc(r.month)}</td><td>${esc(r.original_name)}</td><td><a href="/handoff/${p.id}/${fileIndex.get(r.file)}">${esc(r.renamed_name)}</a></td><td>${esc(r.dext_address)}<br>${esc(r.note)}</td></tr>`).join('')}</tbody></table></div><p>${p.cleanup.status==='complete'?'정리 완료 · 세무용 사본과 대조표는 보존됩니다.':p.cleanup.status==='needs_attention'?'정리 중 확인 필요: '+esc(p.cleanup.error):'원본은 아직 정리하지 않았습니다. 사본을 검증한 뒤 정리 대상을 확인하세요.'}</p>`;
}
function renderSettlementUnlinked(){
 if(!settlementState)return;
 const linked=new Set([...$('settlement-edit-table').querySelectorAll('[data-closeout-ref]')].map(e=>e.value.trim()));
 const missing=settlementState.final_rows.filter(r=>!linked.has(`${r.sheet}!${r.row}`));
 $('settlement-unlinked').innerHTML=`<p>미연결 ${missing.length}행 · 실제 영수증이 필요한 지출 행은 위 표에서 연결하세요.</p>${missing.map(r=>`<p>${esc(r.label)}</p>`).join('')}`;
 $('settlement-unlinked-check').checked=false;
}
async function loadSettlement(force=false){
 if(settlementBusy||!data)return;
 const month=data.month;
 if(settlementMonth!==month){settlementMonth=month;settlementDirty=false;settlementState=null;$('settlement-months').value=month;$('settlement-invoice').value='';$('settlement-sent-date').value=new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'});$('settlement-sent-check').checked=false;}
 if(settlementDirty&&!force){$('settlement-input-status').textContent='입력한 연결은 유지했습니다. 최종 자료를 바꿨다면 목록을 다시 불러와 주세요.';return;}
 const months=$('settlement-months').value.split(',').map(m=>m.trim()).filter(Boolean);
 try{const s=await api(`/api/settlement?month=${month}&months=${encodeURIComponent(months.join(','))}`);if(data.month!==month)return;settlementState=s;settlementDirty=false;clearSettlementPlan();renderSettlement(s);settlementButtons();}
 catch(e){settlementMessage(e.message);}
}
window.addEventListener('receipt-month-rendered',()=>loadSettlement());
$('settlement-load').addEventListener('click',()=>{if(settlementDirty&&!confirm('입력 중인 연결을 다시 불러오시겠어요? 확정된 전달 폴더는 유지됩니다.'))return;loadSettlement(true);});
$('settlement-edit-table').addEventListener('input',()=>{settlementDirty=true;renderSettlementUnlinked();});
$('settlement-edit-table').addEventListener('click',e=>{const b=e.target.closest('[data-closeout-receipt]');if(b)openReceiptById(b.dataset.closeoutReceipt);});
$('settlement-map-check').addEventListener('change',settlementButtons);
$('settlement-clean-check').addEventListener('change',settlementButtons);
$('settlement-clean-scope').addEventListener('change',clearSettlementPlan);
$('settlement-months').addEventListener('input',()=>{settlementDirty=true;if(settlementState)settlementState.can_build=false;clearSettlementPlan();});
$('settlement-sent-form').addEventListener('submit',async e=>{
 e.preventDefault();const month=data.month;settlementBusy=true;settlementButtons();
 try{await api('/api/settlement-sent',{month,confirmed:$('settlement-sent-check').checked,reference:$('settlement-invoice').value,sent_date:$('settlement-sent-date').value});$('settlement-sent-check').checked=false;settlementMessage('실제 발송에 대한 사용자 확인을 기록했습니다. 이메일을 발송한 것은 아닙니다.');settlementDirty=false;}
 catch(error){settlementMessage(error.message);}finally{settlementBusy=false;await loadSettlement(true);settlementButtons();}
});
$('settlement-build').addEventListener('click',async()=>{
 const s=settlementState;if(!s)return;
 const addressMap=new Map(s.final_rows.map(r=>[`${r.sheet}!${r.row}`,r.key]));
 const items=[...$('settlement-edit-table').querySelectorAll('[data-closeout-id]')].map(tr=>{const text=tr.querySelector('[data-closeout-ref]').value.trim();return {id:tr.dataset.closeoutId,dext_ref:text==='미제출 보관'?'archive_only':addressMap.get(text)||'',note:tr.querySelector('[data-closeout-note]').value};});
 settlementBusy=true;settlementButtons();
 try{await api('/api/settlement-build',{month:s.month,months:s.months,revision:s.revision,items,confirmed:$('settlement-map-check').checked,unlinked_confirmed:$('settlement-unlinked-check').checked,unlinked_reason:$('settlement-unlinked-reason').value});settlementDirty=false;settlementMessage('세무용 사본과 원본 이름 대조표를 만들고 모든 사본의 해시를 검증했습니다. 기존 원본은 그대로 있습니다.');}
 catch(e){settlementMessage(e.message);}finally{settlementBusy=false;if(!settlementDirty)await loadSettlement(true);settlementButtons();}
});
$('settlement-open').addEventListener('click',async()=>{try{await api('/api/settlement-open',{package_id:settlementState.package.id});}catch(e){settlementMessage(e.message);}});
$('settlement-verify').addEventListener('click',async()=>{
 settlementBusy=true;settlementButtons();clearSettlementPlan();
 try{const r=await api('/api/settlement-verify',{package_id:settlementState.package.id});$('settlement-verification').textContent=r.ok?`검증 완료 · 영수증 ${r.receipt_count}개와 Excel 2개 모두 존재하며 내용이 일치합니다.`:`검증 실패: ${r.issues.join(' / ')}`;}
 catch(e){$('settlement-verification').textContent=e.message;}finally{settlementBusy=false;settlementButtons();}
});
$('settlement-plan').addEventListener('click',async()=>{
 settlementBusy=true;clearSettlementPlan();
 try{const p=await api('/api/settlement-cleanup-plan',{package_id:settlementState.package.id,scope:$('settlement-clean-scope').value});settlementPlan=p;$('settlement-clean-check').disabled=false;$('settlement-clean-plan').innerHTML=`<p><strong>사본 검증 통과 · 휴지통 대상 ${p.count}개 / ${(p.bytes/1000000).toFixed(1)}MB</strong></p><p>${esc(p.retains)} 보존 · 기존 위치에 이미 없는 파일 ${p.already_absent.length}개는 이동 대상이 아닙니다.</p><details><summary>휴지통 대상 경로 전부 확인</summary>${p.actions.map(a=>`<p>${esc(a.path)}</p>`).join('')||'<p>옮길 중복 원본이 없습니다.</p>'}</details>`;}
 catch(e){settlementMessage(e.message);}finally{settlementBusy=false;settlementButtons();}
});
$('settlement-clean').addEventListener('click',async()=>{
 const p=settlementPlan;if(!p||!$('settlement-clean-check').checked)return;
 settlementBusy=true;settlementButtons();
 try{const result=await api('/api/settlement-cleanup',{package_id:p.package_id,scope:p.scope,revision:p.revision,confirmed:true});settlementMessage(`정리 완료 · ${result.verification.receipt_count}개 세무용 영수증과 Excel 2개를 보존했습니다. 선택한 중복 원본은 Mac 휴지통으로 옮겼고 휴지통은 비우지 않았습니다.`);settlementDirty=false;}
 catch(e){settlementMessage('정리 중 확인 필요: '+e.message);}finally{settlementBusy=false;await loadSettlement(true);settlementButtons();}
});
