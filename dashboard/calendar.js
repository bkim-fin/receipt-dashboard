'use strict';
window.receiptCalendar=null;
let calendarRequest=0,calendarPolling=false,calendarAttempted=new Set();
const calendarClock=value=>new Date(value).toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hour12:false});
window.renderCalendarAgenda=function(){
 const overlay=window.receiptCalendar?.month===data.month?window.receiptCalendar:null;
 const entry=overlay?.days[day],events=(overlay?.events||[]).filter(e=>entry?.events.includes(e.id));
 const trips=(overlay?.trips||[]).filter(t=>entry?.trips.includes(t.id));
 $('day-agenda').innerHTML=day?`<h3>${esc(day.slice(5).replace('-','월 '))}일 일정</h3>${trips.map(t=>`<span class="badge warn">${esc(t.country)} · 자동 출장</span>`).join('')}${overlay?(events.length?events.map(e=>`<article class="agenda-item"><strong>${esc(e.title||'제목 없음')}</strong><p>${e.all_day?'하루 종일':calendarClock(e.start)+' ~ '+calendarClock(e.end)} · ${esc(e.calendar)}</p>${e.location?`<p>${esc(e.location)}</p>`:''}</article>`).join(''):'<p class="caption">이 날짜에 가져온 일정이 없습니다.</p>'):'<p class="caption">Apple Calendar 조회가 필요합니다.</p>'}`:'<p class="caption">날짜를 선택하면 그날 사진과 Apple Calendar 일정을 함께 확인합니다.</p>';
 $('calendar-trips').innerHTML=overlay?`<h3>이달의 출장 구간 <span class="badge">${overlay.trips.length}건</span></h3>${overlay.trips.length?overlay.trips.map(t=>`<article class="trip-card"><strong>${esc(t.country)} <span class="badge warn">일정 기준 자동</span></strong><p>${esc(t.start)} → ${esc(t.end)}</p><details><summary>분류 근거 보기</summary>${t.evidence_titles.map(title=>`<p>${esc(title)}</p>`).join('')}</details></article>`).join(''):'<p class="caption">출국·입국 또는 국가 간 이동 일정으로 확인된 구간이 없습니다.</p>'}${overlay.pending.length?`<details class="trip-pending"><summary>기간·국가 확인 필요 ${overlay.pending.length}건</summary>${overlay.pending.map(p=>`<article class="agenda-item"><strong>${esc(p.title)}</strong><p>${esc(p.reason)}</p></article>`).join('')}</details>`:''}<p class="caption">${esc(overlay.classification_note)}</p>`:'';
};
async function loadCalendar(){
 if(!data)return;
 const month=data.month,sequence=++calendarRequest;
 try{
  const result=await api(`/api/calendar?month=${encodeURIComponent(month)}`);
  if(sequence!==calendarRequest||data.month!==month)return;
  window.receiptCalendar=result.data;
  const job=result.job,running=job.status==='running',failed=job.status==='failed'&&job.month===month;
  if(result.data&&!result.data.stale&&!running&&!failed)calendarAttempted.delete(month);
  $('refresh-calendar').disabled=running;
  $('calendar-sync').textContent=running?'Apple Calendar를 읽고 있습니다…':failed?job.error:result.data?`${formatTime(result.data.fetched_at)} 동기화 · 일정 ${result.data.events.length}개${result.data.stale?' · 새로고침 필요':''}`:'아직 동기화된 일정이 없습니다.';
  renderCalendar();
  if(running){pollCalendar();return;}
  if((!result.data||result.data.stale)&&!calendarAttempted.has(month))refreshCalendar();
 }catch(e){$('calendar-sync').textContent=e.message;}
}
async function refreshCalendar(){
 if(!data)return;
 const month=data.month;calendarAttempted.add(month);$('refresh-calendar').disabled=true;
 $('calendar-sync').textContent='Apple Calendar를 읽고 있습니다…';
 try{await api('/api/calendar-refresh',{month});pollCalendar();}
 catch(e){$('calendar-sync').textContent=e.message;$('refresh-calendar').disabled=false;}
}
async function pollCalendar(){
 if(calendarPolling)return;calendarPolling=true;
 try{
  let result;
  do{await new Promise(resolve=>setTimeout(resolve,1200));result=await api(`/api/calendar?month=${encodeURIComponent(data.month)}`);}while(result.job.status==='running');
 }catch(e){$('calendar-sync').textContent=e.message;}
 finally{calendarPolling=false;await loadCalendar();}
}
$('refresh-calendar').addEventListener('click',refreshCalendar);
window.addEventListener('receipt-month-rendered',loadCalendar);
