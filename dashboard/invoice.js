'use strict';
let invoiceBuilderState=null,invoiceBuilderMonth=null,invoiceRequest=0,invoiceBuildBusy=false;
function invoicePeriod(month){const [y,m]=month.split('-').map(Number);if(!y||!m)return '청구 대상 월을 선택해 주세요.';const mon=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][m-1],last=new Date(y,m,0).getDate();return `${mon}.01.${y}-${mon}.${String(last).padStart(2,'0')}.${y}`;}
function renderInvoiceBuilder(){
 const state=invoiceBuilderState;if(!state)return;
 const latest=state.latest,final=state.final_dext,kind=$('invoice-kind').value,month=$('invoice-service-month').value;
 const history=state.history;
 $('invoice-history').innerHTML=history?`<strong>${history.blocked?'기존 Invoice 확인 필요 · 신규 작성 차단':'동일 청구 기간의 기존 Invoice 없음'}</strong><p>${esc(history.basis)}</p>${history.sent_confirmation?'<p class="sent-evidence">사용자 확인: 이 청구 월의 Invoice를 이미 보낸 기록이 있습니다.</p>':''}${[...history.matches,...history.uncertain].map(i=>`<div class="existing-invoice"><button type="button" class="text-button" data-existing-invoice="${esc(i.id)}">${esc(i.folder+'/'+i.filename)} ↗</button><p>내부 번호 ${esc(i.number||'미확인')} · ${esc(i.start||'기간 미확인')} ~ ${esc(i.end||'미확인')} · ${esc(i.kind==='unknown'?'종류 확인 필요':i.kind)}</p><p>Drive 파일 존재 확인 · 개별 발송 상태 미확인</p></div>`).join('')}${history.errors.length?`<p>읽지 못한 Invoice ${history.errors.length}개 · 확인 전 신규 작성 보류</p>`:''}`:'';
 $('invoice-history').classList.toggle('blocked',Boolean(history?.blocked));
 $('final-dext-status').textContent=final?`${final.filename} · 확정 ${final.amount} ${final.currency} · 시트 ${final.sheets.join(', ')}`:'아직 최종 Dext Excel과 확정 금액이 등록되지 않았습니다.';
 $('invoice-template').textContent=latest?`기준 폴더: ${latest.folder} · 최신 양식: ${latest.source_name}`:state.error;
 $('open-invoice-template').disabled=!latest||invoiceBuildBusy;
 const number=latest?String(latest.number).padStart(4,'0'):null;
 $('invoice-create-preview').innerHTML=latest?`<strong>BK${number}_${esc(kind)}.docx</strong><dl><dt>Invoice number</dt><dd>${number}</dd><dt>Invoice Date</dt><dd>${esc(state.today.slice(5,7)+'.'+state.today.slice(8)+'.'+state.today.slice(0,4))} · 오늘</dd><dt>표의 Date</dt><dd>${esc(invoicePeriod(month))}</dd><dt>Service(s) for</dt><dd>${kind==='monthly'?'Marketing &amp; Consulting service':'Reimbursement'}</dd><dt>금액</dt><dd>${final?esc(final.amount+' '+final.currency):'최종 금액 등록 필요'}</dd><dt>새 파일 저장 폴더 · 작성일 기준</dt><dd>invoice/${esc(state.today.slice(0,7))}</dd></dl>`:'';
 $('create-invoice').disabled=!state.can_create||invoiceBuildBusy||!/^20\d{2}-(0[1-9]|1[0-2])$/.test(month);
 $('reopen-invoice').hidden=!state.generated;$('reopen-invoice').disabled=invoiceBuildBusy;
 $('register-final').disabled=invoiceBuildBusy;
}
async function refreshInvoiceBuilder(){
 if(!data)return;const month=data.month,sequence=++invoiceRequest;
 if(invoiceBuilderMonth!==month){invoiceBuilderMonth=month;invoiceBuilderState=null;$('invoice-service-month').value=month;$('invoice-create-status').textContent='';$('final-dext-file').value='';$('final-dext-amount').value='';}
 const serviceMonth=$('invoice-service-month').value,kind=$('invoice-kind').value;$('create-invoice').disabled=true;if(!/^20\d{2}-(0[1-9]|1[0-2])$/.test(serviceMonth))return;
 try{const state=await api(`/api/invoice?month=${month}&service_month=${serviceMonth}&kind=${kind}`);if(sequence!==invoiceRequest||data.month!==month)return;invoiceBuilderState=state;renderInvoiceBuilder();}
 catch(e){$('invoice-template').textContent=e.message;}
}
window.addEventListener('receipt-month-rendered',refreshInvoiceBuilder);
$('invoice-kind').addEventListener('change',refreshInvoiceBuilder);
$('invoice-service-month').addEventListener('input',refreshInvoiceBuilder);
$('invoice-history').addEventListener('click',async e=>{const b=e.target.closest('[data-existing-invoice]');if(!b)return;try{await api('/api/invoice-existing-open',{service_month:$('invoice-service-month').value,kind:$('invoice-kind').value,id:b.dataset.existingInvoice});}catch(error){$('invoice-create-status').textContent=error.message;}});
$('open-invoice-template').addEventListener('click',async()=>{try{await api('/api/invoice-open',{});$('invoice-create-status').textContent='최신 월 폴더와 Word 양식을 열었습니다. 새 파일의 번호·기간·금액을 확인해 주세요.';await refreshInvoiceBuilder();}catch(e){$('invoice-create-status').textContent=e.message;}});
$('final-dext-form').addEventListener('submit',async e=>{
 e.preventDefault();const file=$('final-dext-file').files[0],state=invoiceBuilderState,month=data.month;
 if(!file||!state)return;if(file.size>15*1024*1024){$('invoice-create-status').textContent='최종 Excel은 15MB 이하로 선택해 주세요.';return;}
 invoiceBuildBusy=true;renderInvoiceBuilder();
 try{
  const payload=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
  await api('/api/final-dext',{month,filename:file.name,payload,amount:$('final-dext-amount').value,currency:$('final-dext-currency').value,revision:state.delivery_revision});
  $('invoice-create-status').textContent='최종 Excel과 확정 금액을 보관했습니다. 아래에서 Dext 완료를 확인하면 Word를 저장할 수 있습니다.';
  await loadMonth(false);await refreshInvoiceBuilder();
 }catch(error){$('invoice-create-status').textContent=error.message||'파일을 읽지 못했습니다.';}
 finally{invoiceBuildBusy=false;renderInvoiceBuilder();}
});
$('create-invoice').addEventListener('click',async()=>{
 const state=invoiceBuilderState;if(!state?.can_create)return;const month=data.month;
 invoiceBuildBusy=true;renderInvoiceBuilder();
 try{const result=await api('/api/invoice-create',{month,service_month:$('invoice-service-month').value,kind:$('invoice-kind').value,revision:state.revision});$('invoice-create-status').textContent=`저장 위치: ${result.path} · ${result.word_open.message}`;await loadMonth(false);await refreshInvoiceBuilder();}
 catch(e){$('invoice-create-status').textContent=e.message;await refreshInvoiceBuilder();}
 finally{invoiceBuildBusy=false;renderInvoiceBuilder();}
});

$('reopen-invoice').addEventListener('click',async()=>{
 try{const result=await api('/api/invoice-generated-open',{month:data.month});$('invoice-create-status').textContent=`${result.word_open.message} · ${result.path}`;}
 catch(error){$('invoice-create-status').textContent=error.message;}
});
