/* Charts (#047), Breakdown (#472), and Tips (#388) */
const formatAccountScoreHtml=a=>{const sc=a?.score||{};if(sc.score_10==null)return{short:'Chưa có',raw:'0.00đ',line:'Chưa có câu được chấm · TN 0.25đ · Đ/S 0.1–1.0đ'};return{short:`${Number(sc.score_10).toFixed(2)}/10`,raw:`${Number(sc.earned_points||0).toFixed(2)}/${Number(sc.max_points||0).toFixed(2)}đ`,line:sc.breakdown_text||'Chưa có dữ liệu'}};
function buildSplinePath(pts){
 if(!pts||pts.length<2)return '';
 let d=`M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
 for(let i=0;i<pts.length-1;i++){
  const a=pts[i-1]||pts[i],b=pts[i],c=pts[i+1],e=pts[i+2]||c;
  d+=`C${(b[0]+(c[0]-a[0])/6).toFixed(1)},${(b[1]+(c[1]-a[1])/6).toFixed(1)} ${(c[0]-(e[0]-b[0])/6).toFixed(1)},${(c[1]-(e[1]-b[1])/6).toFixed(1)} ${c[0].toFixed(1)},${c[1].toFixed(1)}`;
 }
 return d;
}
function getAccountChartSeries(a,metric){
 const times=(Array.isArray(a.question_times)?a.question_times:[]).slice(-14);
 const sc=a?.score||{},perQ=(Array.isArray(sc.per_question)?sc.per_question:[]).slice(-14);
 const ans=times.map(t=>Math.max(0.2,Number(t.answer_seconds??t.seconds??0)||0.2));
 const spd=ans.map(v=>Math.max(0.2,60/Math.max(1,v)));
 const avgSpd=(Number(a.speed_per_minute)||(spd.length?spd.reduce((s,v)=>s+v,0)/spd.length:0));
 const avgSec=ans.length?ans.reduce((s,v)=>s+v,0)/ans.length:0;
 const score10=sc.score_10!=null?Number(sc.score_10):0;
 const mcq=sc.mcq||{},tf=sc.truefalse||{},sh=sc.short||{};
 const totC=(Number(mcq.count)||0)+(Number(tf.count)||0)+(Number(sh.count)||0);
 const okC=(Number(mcq.correct)||0)+(Number(tf.correct_full)||0)+(Number(sh.correct)||0);
 const acc=totC?Math.round((okC/totC)*100):0;
 if(metric==='time'){
  const base=ans.length>=2?ans:[0.1,Math.max(0.1,avgSec)];
  const mx=Math.max(5,...base);
  const delta=base.length>=2?((base[base.length-1]-base[0])/Math.max(1,base[0])*100):0;
  return {label:'Thời gian trung bình / câu',valText:avgSec.toFixed(1)+'s',numVal:avgSec,unit:'s',delta:-delta,pts:base.map(v=>Math.max(0.08,Math.min(0.95,v/mx)))};
 }
 if(metric==='score'){
  let cumPts=[],sum=0,mxP=0;
  if(perQ.length>=2){
   perQ.forEach((pq,idx)=>{sum+=Number(pq.points)||0;mxP+=Number(pq.max_points)||0.25;cumPts.push(mxP?Math.min(10,(sum/mxP)*10):0)});
  }else{cumPts=[Math.max(0,score10*0.65),Math.max(0.2,score10)]}
  const delta=cumPts.length>=2?((cumPts[cumPts.length-1]-cumPts[0])/Math.max(0.5,cumPts[0]||1)*100):0;
  return {label:'Điểm quy đổi thang 10 (GDPT 2025)',valText:score10.toFixed(2)+'/10',numVal:score10,unit:'/10',delta:delta,pts:cumPts.map(v=>Math.max(0.08,Math.min(0.95,v/10)))};
 }
 if(metric==='acc'){
  let cumAcc=[],ok=0;
  if(perQ.length>=2){
   perQ.forEach((pq,idx)=>{if(pq.status==='correct'||(Number(pq.points)||0)>0)ok++;cumAcc.push((ok/(idx+1))*100)});
  }else{cumAcc=[Math.max(10,acc*0.8),Math.max(12,acc)]}
  const delta=cumAcc.length>=2?(cumAcc[cumAcc.length-1]-cumAcc[0]):0;
  return {label:'Tỷ lệ câu có điểm (%)',valText:acc+'%',numVal:acc,unit:'%',delta:delta,pts:cumAcc.map(v=>Math.max(0.08,Math.min(0.95,v/100)))};
 }
 const base=spd.length>=2?spd:[0.2,Math.max(0.4,avgSpd)];
 const mx=Math.max(2,...base);
 const delta=base.length>=2?((base[base.length-1]-base[0])/Math.max(0.5,base[0])*100):0;
 return {label:'Tốc độ làm bài (câu/phút)',valText:avgSpd.toFixed(1),numVal:avgSpd,unit:' c/p',delta:delta,pts:base.map(v=>Math.max(0.08,Math.min(0.95,v/mx)))};
}
function buildAccountChartSvg(a,metric='speed',gid='u047fg'){
 const series=getAccountChartSeries(a,metric),ptsRaw=series.pts||[0.2,0.4];
 const W=350,H=150;
 const pts=ptsRaw.map((v,i)=>[ptsRaw.length>1?(i*W/(ptsRaw.length-1)):W/2,138-Math.max(0.06,Math.min(0.94,v))*116]);
 const d=buildSplinePath(pts),last=pts[pts.length-1];
 const area=d?`${d}L${W},${H}L0,${H}Z`:'';
 return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(series.label)}"><defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--ux-accent);stop-opacity:.3"/><stop offset="1" style="stop-color:var(--ux-accent);stop-opacity:0"/></linearGradient></defs><g class="u047-grid"><line x1="0" x2="${W}" y1="36" y2="36"/><line x1="0" x2="${W}" y1="84" y2="84"/><line x1="0" x2="${W}" y1="130" y2="130"/></g><path class="u047-area" d="${area}" fill="url(#${gid})"/><path class="u047-line" d="${d}"/><circle class="u047-halo" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="9"/><circle class="u047-dot" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="5"/></svg>`;
}
window._u047ChartState=window._u047ChartState||{};
function syncU047Card(card,a,metric,dir=0,animate=true){
 if(!card||!a)return;
 window._u047ChartState[a.id]=metric;
 const seg=card.querySelector('.u047-seg'),knob=card.querySelector('.u047-knob'),opts=[...card.querySelectorAll('.u047-opt')];
 const metrics=['speed','time','score','acc'],idx=Math.max(0,metrics.indexOf(metric));
 opts.forEach((o,k)=>{const on=k===idx;o.setAttribute('aria-checked',String(on));o.tabIndex=on?0:-1});
 const act=opts[idx];
 if(knob&&act)knob.style.setProperty('--idx',String(idx));
 const s=getAccountChartSeries(a,metric);
 const lab=card.querySelector('.u047-lab'),num=card.querySelector('.u047-num'),chg=card.querySelector('.u047-chg'),pct=chg?.querySelector('span'),chartBox=card.querySelector('.u047-chart');
 if(lab)lab.textContent=s.label;
 if(chg){chg.classList.toggle('down',s.delta<0);if(pct)pct.textContent=Math.abs(s.delta).toFixed(1)+'%'}
 if(chartBox)chartBox.innerHTML=buildAccountChartSvg(a,metric,'u047f_'+a.id);
 if(num){
  const rm=window.matchMedia('(prefers-reduced-motion:reduce)').matches||document.documentElement.classList.contains('lite-fx');
  if(!animate||rm){num.textContent=s.valText}
  else{
   const from=Number(num.dataset.val||0),to=Number(s.numVal||0),t0=performance.now(),dur=520;
   cancelAnimationFrame(num._raf);
   const step=now=>{const k=Math.min(1,(now-t0)/dur),e=1-Math.pow(1-k,4),v=from+(to-from)*e;num.textContent=(metric==='acc'?Math.round(v)+'%':(metric==='score'?v.toFixed(2)+'/10':(metric==='time'?v.toFixed(1)+'s':v.toFixed(1)+' c/p')));if(k<1)num._raf=requestAnimationFrame(step);else num.textContent=s.valText};
   num._raf=requestAnimationFrame(step);
  }
  num.dataset.val=String(s.numVal);
 }
}
function buildScoreTableRowsHtml(list){
 if(!list||!list.length)return '<tr><td colspan="8" class="emptyQueue">Chưa có dữ liệu.</td></tr>';
 return list.map(a=>{
  const lbl=accountLabel(a),sc=a.score||{},mcq=sc.mcq||{count:0,correct:0,points:0},tf=sc.truefalse||{count:0,correct_full:0,items_correct:0,points:0},sh=sc.short||{count:0,correct:0,points:0},scFmt=formatAccountScoreHtml(a),done=Number(a.completed_questions)||0,total=Number(sc.total_questions||a.total_questions)||0;
  return `<tr><td><strong>${escapeHtml(lbl)}</strong> <span class="idBadge">#${a.id}</span><br><small class="small">${escapeHtml(accountMail(a)||'')}</small></td><td><span class="state" data-state="${escapeHtml(a.state)}">${escapeHtml(stateLabels[a.state]||a.state)}</span></td><td><b>${mcq.count}</b> (đúng ${mcq.correct} · ${Number(mcq.points||0).toFixed(2)}đ)</td><td><b>${tf.count}</b> (${tf.items_correct}/${tf.count*4} ý · ${Number(tf.points||0).toFixed(2)}đ)</td><td><b>${sh.count}</b> (đúng ${sh.correct} · ${Number(sh.points||0).toFixed(2)}đ)</td><td>${sc.skipped_count||0}</td><td><b>${done}/${total||'?'}</b></td><td><strong>${escapeHtml(scFmt.short)}</strong><br><small class="small">${escapeHtml(scFmt.raw)}</small></td></tr>`;
 }).join('');
}
function renderStats(accounts){
 const sel=document.getElementById('statsAccountFilter'),chartsEl=document.getElementById('statsChartsGrid'),cardsEl=document.getElementById('statsCountCards'),tbody=document.getElementById('statsCountTableBody');
 if(!chartsEl||!cardsEl||!tbody)return;
 if(sel){
  const prior=sel.value||localStorage.getItem('onluyen.dashboard.stats_account')||'all';
  const sig=accounts.map(a=>`${a.id}:${accountLabel(a)}:${accountMail(a)}`).join('|');
  if(sel.dataset.sig!==sig){
   sel.innerHTML='<option value="all">Tất cả tài khoản</option>'+accounts.map(a=>`<option value="${a.id}">${escapeHtml(accountLabel(a))}${accountMail(a)?' · '+escapeHtml(accountMail(a)):''} (#${a.id})</option>`).join('');
   sel.dataset.sig=sig;
  }
  sel.value=(prior==='all'||accounts.some(a=>String(a.id)===String(prior)))?String(prior):'all';
 }
 const selectedVal=sel?sel.value:'all';
 const list=selectedVal==='all'?accounts:accounts.filter(a=>String(a.id)===String(selectedVal));
 const statsSig=selectedVal+'#'+list.map(a=>`${a.id}:${a.state}:${accountLabel(a)}:${a.completed_questions}/${a.total_questions}:${a.speed_per_minute}:${a.score?.score_10??''}:${a.score?.mcq?.count||0}:${a.score?.truefalse?.count||0}:${a.score?.short?.count||0}:${window._u047ChartState[a.id]||'speed'}`).join('|');
 if(chartsEl.dataset.statsSig===statsSig)return;
 chartsEl.dataset.statsSig=statsSig;
 const cc=document.getElementById('statsChartCaption'),cntCap=document.getElementById('statsCountCaption');
 if(cc)cc.textContent=`${list.length} tài khoản`;if(cntCap)cntCap.textContent=`Phân tách TN · Đúng/Sai · Tự luận cho ${list.length} tài khoản`;
 if(!list.length){
  chartsEl.innerHTML='<div class="emptyQueue">Chưa có tài khoản.</div>';
  cardsEl.innerHTML='<div class="emptyQueue">Chưa có tài khoản.</div>';
  tbody.innerHTML='<tr><td colspan="8" class="emptyQueue">Chưa có dữ liệu.</td></tr>';
  return;
 }
 chartsEl.innerHTML=list.map(a=>{
  const lbl=accountLabel(a),mail=accountMail(a),scFmt=formatAccountScoreHtml(a),done=Number(a.completed_questions)||0,total=Number(a.total_questions)||0;
  const metric=window._u047ChartState[a.id]||'speed';
  const items=(a.question_map?.items||[]).slice(0,45).map(it=>{const st=it.state||'unanswered',bg=st==='done'?'#16A34A':(st==='current'?'#F59E0B':'#64748B');return `<span class="statsChip" style="background:${bg}">${escapeHtml(it.n)}</span>`}).join('');
  return `<article class="statsChartCard u047-card u228-card" data-u047-account="${a.id}"><div class="statsChartHead"><div><strong>${escapeHtml(lbl)} <span class="idBadge">#${a.id}</span></strong><div class="small">${escapeHtml(mail||'Chưa có Gmail')} · ${done}/${total||'?'} câu</div></div><div style="display:flex;gap:6px;align-items:center"><span class="state" data-state="${escapeHtml(a.state)}">${escapeHtml(scFmt.short)}</span><a href="/account/${a.id}/chart" target="_blank"><button type="button" class="soft" style="padding:5px 9px;font-size:11px">Mở to</button></a></div></div><div class="u047-seg" role="radiogroup" aria-label="Chỉ số biểu đồ"><span class="u047-knob" aria-hidden="true"></span><button type="button" class="u047-opt" role="radio" data-u047-m="speed" aria-checked="${metric==='speed'}">Tốc độ</button><button type="button" class="u047-opt" role="radio" data-u047-m="time" aria-checked="${metric==='time'}">Thời gian</button><button type="button" class="u047-opt" role="radio" data-u047-m="score" aria-checked="${metric==='score'}">Điểm số</button><button type="button" class="u047-opt" role="radio" data-u047-m="acc" aria-checked="${metric==='acc'}">Chính xác</button></div><div class="u047-lab"></div><div class="u047-row"><span class="u047-num">0</span><span class="u047-chg"><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 7.5L6 4l3.5 3.5"/></svg><span>0%</span></span></div><div class="u047-chart"></div><div class="small" style="padding:10px 0 ${items?'4px':'12px'}">${escapeHtml(scFmt.line)}</div>${items?`<div class="statsMapRow" style="padding-bottom:12px">${items}</div>`:''}</article>`;
 }).join('');
 chartsEl.querySelectorAll('.u047-card').forEach(card=>{const id=Number(card.dataset.u047Account),acc=list.find(x=>x.id===id);if(acc)syncU047Card(card,acc,window._u047ChartState[id]||'speed',0,false)});
 cardsEl.innerHTML=list.map(a=>{
  const lbl=accountLabel(a),mail=accountMail(a),sc=a.score||{},mcq=sc.mcq||{count:0,correct:0,wrong:0,points:0},tf=sc.truefalse||{count:0,correct_full:0,items_correct:0,points:0},sh=sc.short||{count:0,correct:0,wrong:0,points:0},scFmt=formatAccountScoreHtml(a),done=Number(a.completed_questions)||0,total=Number(sc.total_questions||a.total_questions)||0;
  return `<article class="statsCountCard u228-card"><div class="statsChartHead"><div><strong>${escapeHtml(lbl)} <span class="idBadge">#${a.id}</span></strong><div class="small">${escapeHtml(mail||'Chưa có Gmail')} · Đã làm ${done}/${total||'?'} câu${sc.skipped_count?` · Bỏ qua ${sc.skipped_count}`:''}</div></div><span class="state" data-state="${escapeHtml(a.state)}">🎯 ${escapeHtml(scFmt.short)}</span></div><div class="typePills"><div class="typePill"><small>Trắc nghiệm (0.25đ)</small><strong>${mcq.count} câu</strong><div class="small">Đúng ${mcq.correct} · Sai ${mcq.wrong} · ${Number(mcq.points||0).toFixed(2)}đ</div></div><div class="typePill"><small>Đúng / Sai (0.1–1.0đ)</small><strong>${tf.count} câu</strong><div class="small">Đủ 4 ý: ${tf.correct_full} · ${tf.items_correct}/${tf.count*4} ý · ${Number(tf.points||0).toFixed(2)}đ</div></div><div class="typePill"><small>Tự luận / Viết lại</small><strong>${sh.count} câu</strong><div class="small">Đúng ${sh.correct} · Sai ${sh.wrong} · ${Number(sh.points||0).toFixed(2)}đ</div></div></div></article>`;
 }).join('');
 tbody.innerHTML=buildScoreTableRowsHtml(list);
}
document.getElementById('statsChartsGrid')?.addEventListener('click',e=>{
  const opt=e.target.closest('.u047-opt');if(!opt)return;
  const card=opt.closest('.u047-card');if(!card)return;
  const id=Number(card.dataset.u047Account),acc=latestAccounts.find(x=>x.id===id);
  const metrics=['speed','time','score','acc'],prevM=window._u047ChartState[id]||'speed',nextM=opt.dataset.u047M||'speed';
  const dir=metrics.indexOf(nextM)-metrics.indexOf(prevM);
  if(acc)syncU047Card(card,acc,nextM,dir,true);
});
/* #472 Segmented Progress Meter Hover/Focus */
(function(){
  const m=document.getElementById('overviewBreakdownMeter');if(!m)return;
  const bar=m.querySelector('#u472Bar'),segs=m.querySelectorAll('.u472-s'),btns=m.querySelectorAll('#u472Legend button');
  const dot=m.querySelector('#u472HoverInfo i'),lbl=document.getElementById('u472HoverLbl'),val=document.getElementById('u472HoverVal'),pct=document.getElementById('u472HoverPct');
  const show=idx=>{
    segs.forEach((s,k)=>s.classList.toggle('is-on',k===idx));
    btns.forEach((b,k)=>b.classList.toggle('is-on',k===idx));
    m.classList.toggle('is-hl',idx>=0);
    if(idx<0)return;
    const b=btns[idx];if(!b)return;
    if(dot)dot.style.background=getComputedStyle(b.querySelector('i')).backgroundColor;
    if(lbl)lbl.textContent=b.querySelector('.u472-nm')?.textContent||'';
    if(val)val.textContent=b.dataset.v||'0';
    if(pct)pct.textContent=' · '+(b.dataset.p||'0%');
  };
  segs.forEach((s,k)=>s.addEventListener('pointerenter',()=>show(k)));
  bar?.addEventListener('pointerleave',()=>show(-1));
  btns.forEach((b,k)=>{b.addEventListener('pointerenter',()=>show(k));b.addEventListener('focus',()=>show(k));b.addEventListener('blur',()=>show(-1));b.addEventListener('click',()=>show(k))});
})();
/* #228 uses zero-jank GPU CSS border transitions (no per-pixel mask repaints) */
/* #388 Word Blur-Reveal Status Banner */
(function(){
  const qEl=document.getElementById('u388QuoteEl'),dotsEl=document.getElementById('u388Dots'),pv=document.getElementById('u388Prev'),nx=document.getElementById('u388Next');
  if(!qEl||!dotsEl)return;
  const TIPS=['Mỗi tài khoản đồng bộ đúng 1 tin nhắn Bot Discord & tự động sửa theo tiến độ.','Hệ thống tự chấm điểm GDPT 2025: Trắc nghiệm 0.25đ · Đúng/Sai tối đa 1.0đ · Tự luận.','Bật Chế độ Sáng / Tối trong Cài đặt để đổi bảng màu theo từng không gian làm việc.','Dữ liệu biểu đồ và bộ đếm câu hỏi được lưu lại tự động kể cả khi khởi động lại tool.'];
  let cur=0,timer=0;
  dotsEl.innerHTML=TIPS.map((_,i)=>`<button type="button" class="u388-dot ${i===0?'on':''}" data-u388-i="${i}" aria-label="Thông điệp ${i+1}"></button>`).join('');
  const render=i=>{
    cur=(i+TIPS.length)%TIPS.length;
    qEl.classList.remove('in');
    qEl.innerHTML=TIPS[cur].split(' ').map((w,k)=>`<span class="u388-w" style="--i:${k}">${escapeHtml(w)}</span>`).join(' ');
    dotsEl.querySelectorAll('.u388-dot').forEach((d,k)=>d.classList.toggle('on',k===cur));
    requestAnimationFrame(()=>qEl.classList.add('in'));
    clearTimeout(timer);timer=setTimeout(()=>render(cur+1),6200);
  };
  dotsEl.addEventListener('click',e=>{const b=e.target.closest('[data-u388-i]');if(b)render(Number(b.dataset.u388I))});
  pv?.addEventListener('click',()=>render(cur-1));
  nx?.addEventListener('click',()=>render(cur+1));
  render(0);
})();
