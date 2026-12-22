/* Core shared state, API client, and Auth/License/Admin workflows */
const escapeHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const formatDuration = s => {
  if (s == null || !Number.isFinite(Number(s))) return 'Chưa đủ dữ liệu';
  s = Math.max(0, Math.round(Number(s)));
  if (s < 60) return s + ' giây';
  const m = Math.floor(s / 60), h = Math.floor(m / 60);
  return h ? `${h} giờ ${m % 60} phút` : `${m} phút`;
};
const stateLabels = {
  stopped: 'Đã dừng', starting: 'Đang khởi động', running: 'Đang chạy',
  ready_to_end: 'Chờ kết thúc', ready_to_submit: 'Chờ nộp bài',
  submitted: 'Đã nộp', finished: 'Hoàn tất', needs_attention: 'Cần kiểm tra',
  submission_unconfirmed: 'Chưa xác nhận', stopping: 'Đang dừng'
};
let latestAccounts = [], activeTab = localStorage.getItem('onluyen.dashboard.tab') || 'overview';
let questionCache = [], statsSubMode = localStorage.getItem('onluyen.dashboard.stats_sub') || 'all';
window._sharedStatePromise = null;
window._sharedStateData = window._sharedStateData || null;
window._sharedStateAt = window._sharedStateAt || 0;
async function fetchSharedState(maxAgeMs = 450) {
  if (!window.currentUserSession || document.body.classList.contains('auth-locked')) return { accounts: [] };
  const now = performance.now();
  if (window._sharedStateData && (now - window._sharedStateAt) < maxAgeMs) return window._sharedStateData;
  if (window._sharedStatePromise) return await window._sharedStatePromise;
  window._sharedStatePromise = api('/api/state').then(d => {
    window._sharedStateData = d;
    window._sharedStateAt = performance.now();
    return d;
  }).finally(() => { window._sharedStatePromise = null; });
  return await window._sharedStatePromise;
}
function syncSlidingPill(navSel, pillId, activeSel, animate = true) {
  const nav = document.querySelector(navSel), pill = document.getElementById(pillId);
  if (!nav || !pill) return;
  const act = nav.querySelector(activeSel);
  if (!act) { pill.style.opacity = '0'; return; }
  if (!animate) pill.style.transition = 'none';
  if (navSel === '#tabs' && window.innerWidth > 900) {
    pill.style.opacity = '1';
    pill.style.setProperty('--y', act.offsetTop + 'px');
  } else if (navSel !== '#authTabsNav') {
    if (act.offsetWidth <= 0) { pill.style.opacity = '0'; return; }
    pill.style.opacity = '1';
    pill.style.setProperty('--x', act.offsetLeft + 'px');
    pill.style.setProperty('--w', act.offsetWidth + 'px');
  }
  if (!animate) requestAnimationFrame(() => { pill.style.transition = ''; });
}
function wireTabKeys(navSel, btnSel, onPick) {
  const nav = document.querySelector(navSel);
  if (!nav) return;
  const btns = [...nav.querySelectorAll(btnSel)];
  btns.forEach((b, i) => {
    b.addEventListener('keydown', e => {
      const isVert = navSel === '#tabs' && window.innerWidth > 900;
      const d = isVert
        ? (e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0)
        : (e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0);
      if (!d) return;
      e.preventDefault();
      const next = btns[(i + d + btns.length) % btns.length];
      onPick(next);
      next.focus();
    });
  });
}

const isClientMobile=()=>/Android|iPhone|iPad|iPod|Mobile|Windows Phone|webOS|BlackBerry|Opera Mini|IEMobile/i.test(navigator.userAgent||'');
// Termux mode: running on Android phone — mobile browser is allowed
function getWebClientDeviceId(){let d=localStorage.getItem('onluyen.dashboard.device_id');if(!d){d='PC-'+(crypto.randomUUID?crypto.randomUUID().replace(/-/g,'').slice(0,12):Math.random().toString(36).slice(2,14)).toUpperCase();localStorage.setItem('onluyen.dashboard.device_id',d)}return d}
window._isWebHosted=(location.hostname!=='127.0.0.1'&&location.hostname!=='localhost'&&location.hostname!=='::1');
async function api(path,data){const headers=data?{'Content-Type':'application/json'}:{};const accessKey=sessionStorage.getItem('onluyen.dashboard.lan_key');if(accessKey)headers['X-Dashboard-Key']=accessKey;const authToken=localStorage.getItem('onluyen.dashboard.auth_token');if(authToken)headers['Authorization']='Bearer '+authToken;if(window._isWebHosted)headers['X-Device-Id']=getWebClientDeviceId();if(isClientMobile())headers['X-Client-Mobile']='1';const r=await fetch(path,{method:data?'POST':'GET',headers,body:data?JSON.stringify(data):undefined,cache:'no-store'});return await r.json()}
var currentUserSession=null,adminKeyInfo=null,authMode='login',pendingCreateKeyReqId='',discordStateCache={accounts:[],done_accounts:[],lambai_requests:[],requests:[]};
const formatCountdownHMS=sec=>{if(sec==null)return 'VĨNH VIỄN [VIP]';const s=Math.max(0,Math.floor(sec));const d=Math.floor(s/86400),h=Math.floor((s%86400)/3600),m=Math.floor((s%3600)/60),ss=s%60;const pad=n=>String(n).padStart(2,'0');return (d?`${d} ngày `:'')+`${pad(h)}:${pad(m)}:${pad(ss)}`};
function updateUserKeyCard(){const box=document.getElementById('userOwnKeyBox'),act=document.getElementById('userKeyActivatedDisplay'),exp=document.getElementById('userKeyExpiresDisplay'),dev=document.getElementById('userKeyDeviceDisplay'),st=document.getElementById('userDeviceChangeStatus'),reqDevBtn=document.getElementById('requestDeviceChangeBtn'),licReqDevBtn=document.getElementById('licenseReqDeviceBtn'),createdBox=document.getElementById('licenseCreatedKeyNotice'),mStatus=document.getElementById('licenseModalStatus');if(!box)return;const lic=currentUserSession?.license||{};box.value=lic.key||'';act.textContent=lic.activated_at_str||'Chưa kích hoạt';exp.textContent=lic.expires_at_str||'—';dev.textContent=lic.bound_device_summary||(lic.paused?'Đã tách thiết bị cũ · chờ máy mới':'Chưa gắn thiết bị');if(lic.paused&&lic.device_change_status==='confirmed'){st.textContent='Đã xác nhận chuyển thiết bị (Thời gian đang tạm dừng)';if(reqDevBtn)reqDevBtn.disabled=true}else if(lic.device_change_status==='pending'){st.textContent='Đang chờ xác nhận thay đổi thiết bị…';if(reqDevBtn)reqDevBtn.disabled=true}else if(lic.device_mismatch){st.textContent='⚠️ Key đang gắn thiết bị khác (1 key chỉ dùng 1 thiết bị)';if(reqDevBtn)reqDevBtn.disabled=false}else{st.textContent=lic.key?'Đang gắn 1 thiết bị PC':'Chưa có khóa';if(reqDevBtn)reqDevBtn.disabled=!lic.key||!!currentUserSession?.is_admin}if(licReqDevBtn)licReqDevBtn.hidden=!(lic.device_mismatch&&lic.device_change_status!=='confirmed');if(mStatus){if(lic.device_mismatch&&lic.key){mStatus.textContent=`Key của bạn (${lic.key}) vẫn còn trên tài khoản nhưng đang gắn với thiết bị khác (${lic.bound_device_summary||'—'}). Hãy bấm "Yêu cầu thay đổi thiết bị" để chuyển sang máy này.`}else{mStatus.textContent='Nhập Khóa thay đổi liên tục hoặc Khóa cố định [VIP] từ Admin để sử dụng công cụ. Thời gian đếm ngược tính liên tục theo đồng hồ thực kể cả khi tắt tool.'}}const lkr=currentUserSession?.latest_key_request;if(createdBox){if(lkr&&lkr.issued_key&&lkr.status==='created'){const h=lkr.hours===0?'Vĩnh viễn [VIP]':`${lkr.hours} giờ`;createdBox.hidden=false;createdBox.innerHTML=`✅ <b>Admin đã tạo key cho bạn:</b> <code>${escapeHtml(lkr.issued_key)}</code> (Thời hạn: <b>${escapeHtml(h)}</b>)`}else{createdBox.hidden=true}}}
function positionModalCard(modalEl,isSheet){if(!modalEl)return;const card=modalEl.querySelector('.modalCard');if(!card)return;const apply=()=>{const vh=Math.max(320,window.innerHeight||document.documentElement.clientHeight||640);const ch=Math.ceil(card.scrollHeight||card.getBoundingClientRect().height||0);if(isSheet){const top=Math.max(24,vh-ch);card.style.marginTop=top+'px';card.style.marginBottom='0px'}else{const top=Math.max(16,Math.round((vh-ch)/2)-20);card.style.marginTop=top+'px';card.style.marginBottom='28px'}};apply();requestAnimationFrame(apply)}
window.positionModalCard=positionModalCard;
function syncBodyModalLock(){const anyOpen=Boolean(document.querySelector('.modalGate.open:not(#authGate)'));document.body.classList.toggle('modal-open',anyOpen)}
function openLicenseModal(){const m=document.getElementById('licenseModal');if(!m)return;const err=document.getElementById('licenseModalError');if(err)err.textContent='';const st=document.getElementById('licenseModalStatus'),lic=currentUserSession?.license||{};if(st&&!currentUserSession?.is_admin&&lic.active&&!lic.deleted_by_admin&&!lic.device_mismatch&&lic.key){st.textContent=`✅ Key hiện tại đang hoạt động: ${lic.key}${lic.permanent?' (Vĩnh viễn [VIP])':(lic.expires_at_str?` · Hết hạn: ${lic.expires_at_str}`:'')}. Bạn có thể đóng bảng này hoặc nhập key mới để gia hạn.`}m.classList.add('open');m.scrollTop=0;positionModalCard(m,false);syncBodyModalLock()}
function closeLicenseModal(){document.getElementById('licenseModal')?.classList.remove('open');syncBodyModalLock()}
function syncKeyDeletedGate(){const gate=document.getElementById('keyDeletedGate');if(!gate)return;const lic=currentUserSession?.license||{};if(currentUserSession&&!currentUserSession.is_admin&&lic.deleted_by_admin){const rEl=document.getElementById('keyDeletedReasonText'),mEl=document.getElementById('keyDeletedMeta');if(rEl)rEl.textContent=lic.delete_reason||'Không có lý do cụ thể.';if(mEl)mEl.textContent=`Tài khoản "${currentUserSession.username}" đã bị Admin xóa key${lic.deleted_at_str?' lúc '+lic.deleted_at_str:''}.`;gate.classList.add('open');document.getElementById('licenseModal')?.classList.remove('open');syncBodyModalLock();return}gate.classList.remove('open');syncBodyModalLock()}
function syncLicenseMobSummary(txt){const el=document.getElementById('licenseMobSummary');if(el)el.textContent=txt||'Khóa bản quyền'}
function updateLicenseBanner(){const banner=document.getElementById('licenseBanner'),pill=document.getElementById('headerUserPill');if(!currentUserSession){banner.hidden=true;pill.hidden=true;pill.classList.remove('is-open');updateUserKeyCard();syncKeyDeletedGate();return}pill.hidden=false;banner.hidden=false;const uname=currentUserSession.username||'User',init=(uname[0]||'O').toUpperCase(),roleTxt=currentUserSession.is_admin?'ADMIN':'USER';document.getElementById('headerUsername').textContent=uname;const av=document.getElementById('headerUserAvatar');if(av)av.textContent=init;const rInit=document.getElementById('railUserInit'),rName=document.getElementById('railUserName'),rRole=document.getElementById('railUserRole');if(rInit)rInit.textContent=init;if(rName)rName.textContent=uname;if(rRole)rRole.textContent=currentUserSession.is_admin?'Admin Studio':'Thành viên';const rt=document.getElementById('headerRoleTag');rt.textContent=roleTxt;rt.classList.toggle('admin',!!currentUserSession.is_admin);const mHint=document.getElementById('menuLicenseHint');const lic=currentUserSession.license||{};const title=document.getElementById('licenseTitle'),sub=document.getElementById('licenseSubtitle'),cd=document.getElementById('licenseCountdown'),badge=document.getElementById('licenseTypeBadge');banner.classList.remove('expired','vip');if(currentUserSession.is_admin){banner.classList.add('vip');title.textContent='Tài khoản Quản trị viên (Admin)';sub.textContent='Toàn quyền quản lý Bot Discord, xuất Excel, xóa/tạo key và duyệt đổi thiết bị.';cd.textContent='ADMIN';badge.textContent='ADMIN';syncLicenseMobSummary('Quản trị viên · Toàn quyền [ADMIN]');if(mHint)mHint.textContent='Quản trị viên · Toàn quyền';updateUserKeyCard();syncKeyDeletedGate();return}if(lic.deleted_by_admin){banner.classList.add('expired');title.textContent='Key của bạn đã bị xóa bởi Admin';sub.textContent='Lý do: '+(lic.delete_reason||'Không có lý do cụ thể.');cd.textContent='BỊ XÓA';badge.textContent='Đã xóa bởi Admin';syncLicenseMobSummary('Key đã bị Admin xóa · chạm để xem');if(mHint)mHint.textContent='Key đã bị xóa';updateUserKeyCard();syncKeyDeletedGate();return}if(lic.paused&&lic.device_change_status==='confirmed'){banner.classList.add('vip');title.textContent='Đã xác nhận chuyển thiết bị · Thời gian đã dừng';sub.textContent='Key đã được tách khỏi máy cũ. Đăng nhập trên thiết bị mới để tiếp tục tính thời gian.';cd.textContent=lic.permanent?'TẠM DỪNG [VIP]':formatCountdownHMS(lic.paused_remaining_seconds);badge.textContent='Đã xác nhận · Đang dừng';syncLicenseMobSummary('Tạm dừng chuyển thiết bị');if(mHint)mHint.textContent='Đang tạm dừng chuyển thiết bị';updateUserKeyCard();syncKeyDeletedGate();return}if(lic.device_mismatch){banner.classList.add('expired');title.textContent='Key chỉ sử dụng trên 1 thiết bị';sub.textContent=lic.device_change_status==='pending'?'Chờ xác nhận thay đổi thiết bị từ Admin…':'Khóa này đã kích hoạt trên thiết bị khác. Hãy bấm "Thay đổi thiết bị" trong Cài đặt.';cd.textContent='KHÓA THIẾT BỊ';badge.textContent=lic.device_change_status==='pending'?'Chờ xác nhận':'Khác thiết bị';syncLicenseMobSummary('Khác thiết bị · cần xác nhận');if(mHint)mHint.textContent='Cần xác nhận thiết bị';updateUserKeyCard();syncKeyDeletedGate();return}if(lic.permanent){banner.classList.add('vip');title.textContent='Bản quyền VIP đang hoạt động';sub.textContent=`Khóa: ${lic.key||'VIP'} · Đã kích hoạt: ${lic.activated_at_str||'—'}`;cd.textContent='VĨNH VIỄN [VIP]';badge.textContent='[VIP] Cố định';syncLicenseMobSummary('Bản quyền VIP · Vĩnh viễn');if(mHint)mHint.textContent='VIP Vĩnh viễn';updateUserKeyCard();syncKeyDeletedGate();return}const now=Date.now()/1000,rem=(lic.expires_at||0)-now;if(lic.active&&rem>0){if(lic.key_type==='vip'||lic.key_type==='issued')banner.classList.add('vip');title.textContent='Thời gian sử dụng còn lại (đếm ngay cả khi tắt tool)';sub.textContent=`Khóa: ${lic.key||'—'} · Hết hạn lúc: ${lic.expires_at_str||'—'}`;const hms=formatCountdownHMS(rem);cd.textContent=hms;badge.textContent=lic.device_change_status==='pending'?'Chờ xác nhận đổi TB':'1 Thiết bị · Hoạt động';syncLicenseMobSummary('Key còn '+hms);if(mHint)mHint.textContent='Còn '+hms}else{banner.classList.add('expired');title.textContent='Chưa kích hoạt khóa hoặc khóa đã hết hạn';sub.textContent='Vui lòng nhập khóa từ Admin hoặc bấm Yêu cầu khóa (chỉ dùng 1 thiết bị PC).';cd.textContent='00:00:00';badge.textContent='Hết hạn / Chưa kích hoạt';syncLicenseMobSummary('Chưa kích hoạt key · chạm để nhập');if(mHint)mHint.textContent='Chưa kích hoạt khóa'}updateUserKeyCard();syncKeyDeletedGate()}
function updateAdminKeyUI(){const isAdm=!!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin');for(const id of ['discordSettingsCard','discordControlCard','adminKeySection','openAdminKeysBtn']){const el=document.getElementById(id);if(el)el.hidden=!isAdm}if(isAdm&&adminKeyInfo?.dynamic){const now=Math.floor(Date.now()/1000),interval=Math.max(15,Number(adminKeyInfo.dynamic.interval)||300),rem=interval-(now%interval);const el=document.getElementById('adminLiveDynKey'),rc=document.getElementById('adminDynRotateCountdown');if(el)el.textContent=adminKeyInfo.dynamic.key||'—';if(rc)rc.textContent=`Tự đổi sau: ${rem}s`;if(rem===interval&&Date.now()-Number(window._lastAdminKeyFetch||0)>1200)loadAdminKeyInfo()}}
setInterval(()=>{updateLicenseBanner();updateAdminKeyUI()},1000);
let _sessionPollTimer=0;
function scheduleSessionPoll(){
  clearTimeout(_sessionPollTimer);
  if(!currentUserSession||currentUserSession.is_admin){_sessionPollTimer=setTimeout(scheduleSessionPoll,8000);return}
  const waitMs=currentUserSession.license?.active?8000:4000;
  _sessionPollTimer=setTimeout(async()=>{await refreshUserSession();scheduleSessionPoll()},waitMs);
}
scheduleSessionPoll();
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&currentUserSession)refreshUserSession()});
window.addEventListener('focus',()=>{if(currentUserSession)refreshUserSession()});
let _inFlightAuth=false,_inFlightAdminKeys=false,_inFlightDiscord=false,_inFlightRefresh=false,_inFlightOps=false,_inFlightWorkflow=false,_silentUpdateChecked=false;
async function checkGithubUpdateSilently(){
  if(_silentUpdateChecked)return;_silentUpdateChecked=true;
  try{
    const r=await api('/api/update/check',{});
    const badge=document.getElementById('toolVersionBadge');
    if(badge&&r?.current_version)badge.textContent='v'+r.current_version+(r.current_build_code?` · B${r.current_build_code}`:'');
    const btn=document.getElementById('checkUpdateBtn');
    if(r?.ok&&r.has_update&&btn){
      btn.classList.add('hasUpdate');
      const bLbl=(r.remote_build_code&&r.remote_build_code!==r.current_build_code)?` (Build ${r.remote_build_code})`:'';
      const rv=(r.remote_version?('v'+r.remote_version):'mới')+bLbl;
      const isApk=Boolean(r.is_android||window.OnLuyenAndroid);
      btn.textContent=(isApk?'⬇️ Tải APK ':'⬆️ Cập nhật ')+rv;
      if(typeof showUxToast==='function')showUxToast(`Đã có bản cập nhật mới ${rv} trên GitHub!`,'ok',5000);
    }
  }catch(_){}
}
async function refreshUserSession(){if(_inFlightAuth)return !!currentUserSession;_inFlightAuth=true;try{const prevActive=!!(currentUserSession?.license?.active),prevDel=!!(currentUserSession?.license?.deleted_by_admin);const r=await api('/api/auth/me');if(r&&r.authenticated&&r.user){if(r.user.token)localStorage.setItem('onluyen.dashboard.auth_token',r.user.token);currentUserSession=r.user;const nowActive=!!(r.user.license?.active),nowDel=!!(r.user.license?.deleted_by_admin);updateLicenseBanner();updateAdminKeyUI();if(!r.user.is_admin&&(!prevActive||prevDel)&&nowActive&&!nowDel){closeLicenseModal();document.getElementById('keyDeletedGate')?.classList.remove('open');syncBodyModalLock();if(typeof showUxToast==='function')showUxToast('🎉 Key của bạn đã được cấp và kích hoạt tự động!','ok',4500)}return true}if(r&&r.authenticated===false){currentUserSession=null;localStorage.removeItem('onluyen.dashboard.auth_token');updateLicenseBanner();updateAdminKeyUI();return false}}catch(_){return !!currentUserSession}finally{_inFlightAuth=false}return !!currentUserSession}
function setAuthGateOpen(open){const gate=document.getElementById('authGate');if(!gate)return;gate.classList.toggle('open',!!open);document.body.classList.toggle('auth-locked',!!open);if(open)requestAnimationFrame(()=>{syncSlidingPill('#authTabsNav','authTabsPill','.active',false);if(typeof window._syncAuthKnob==='function')window._syncAuthKnob(0);if(typeof window._replayAstraHero==='function')window._replayAstraHero()})}
async function ensureUserAuth(){if(location.hash&&location.hash.includes('google_token=')){const m=location.hash.match(/google_token=([^&]+)/);if(m&&m[1]){localStorage.setItem('onluyen.dashboard.auth_token',decodeURIComponent(m[1]));try{history.replaceState(null,'',location.pathname+location.search)}catch(_){location.hash=''}}}if(await refreshUserSession()){setAuthGateOpen(false);setTimeout(checkGithubUpdateSilently,1800);if(currentUserSession.license?.deleted_by_admin&&!currentUserSession.is_admin){syncKeyDeletedGate()}else if(!currentUserSession.license?.active&&!currentUserSession.is_admin){openLicenseModal()}return true}setAuthGateOpen(true);return await new Promise(resolve=>{window._authResolve=resolve})}
function handleAuthOrLicenseError(res){if(!res)return false;if(res.code==='auth_required'){setAuthGateOpen(true);return true}if(res.code==='key_deleted'){refreshUserSession();const rEl=document.getElementById('keyDeletedReasonText');if(rEl&&res.delete_reason)rEl.textContent=res.delete_reason;document.getElementById('keyDeletedGate')?.classList.add('open');syncBodyModalLock();return true}if(res.code==='license_required'){openLicenseModal();return true}return false}
async function loadAdminKeyInfo(){if(!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin')||_inFlightAdminKeys)return;_inFlightAdminKeys=true;try{window._lastAdminKeyFetch=Date.now();const r=await api('/api/admin/keys');if(r.ok){adminKeyInfo=r;document.getElementById('dynKeySecret').value=r.secret||'';document.getElementById('dynRotateSeconds').value=r.rotate_seconds||300;document.getElementById('dynGrantSeconds').value=r.dynamic_grant_seconds||86400;document.getElementById('vipGrantSeconds').value=r.vip_grant_seconds??0;document.getElementById('vipKeysInput').value=(r.vip_keys||[]).join('\n');const krs=r.key_requests||[],drs=r.device_change_requests||[],users=r.users||[];document.getElementById('adminKeyReqCount').textContent=String(krs.length);document.getElementById('adminKeyReqList').innerHTML=krs.length?krs.map(x=>{const st=x.status==='activated'?'✅ Key đã kích hoạt':(x.status==='created'?`🗝️ Đã tạo: ${x.issued_key} (${x.hours===0?'Vĩnh viễn':x.hours+'h'})`:'⏳ Chờ tạo key');return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.username)} · ${escapeHtml(st)}</strong><small>Lúc: ${escapeHtml(x.created_at_str||'')} · TB: ${escapeHtml(x.device?.hostname||'?')}</small></div><div class="reqBtns">${x.status==='pending'?`<button type="button" class="vipBtn" data-open-create-key="${escapeHtml(x.id)}" data-req-user="${escapeHtml(x.username)}">Tạo key</button>`:''}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu khóa nào.</div>';document.getElementById('adminDevReqCount').textContent=String(drs.length);document.getElementById('adminDevReqList').innerHTML=drs.length?drs.map(x=>{const isC=x.status==='confirmed';return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.username)} · Key: ${escapeHtml(x.key)}</strong><small>${escapeHtml(x.old_device_summary||'')} · Còn: ${x.permanent?'VIP':formatCountdownHMS(x.remaining_seconds)}</small></div><div class="reqBtns">${isC?'<span class="state" data-state="submitted">Đã xác nhận</span>':`<button type="button" class="vipBtn" data-approve-device="${escapeHtml(x.id)}">Xác nhận</button>`}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu đổi thiết bị nào.</div>';const uc=document.getElementById('adminUsersCount'),ul=document.getElementById('adminUserList');if(uc)uc.textContent=String(users.length);if(ul){ul.innerHTML=users.length?users.map(u=>{const lic=u.license||{},stTxt=lic.deleted_by_admin?`🗑️ Đã xóa (${lic.delete_reason||''})`:(lic.revoked?'⛔ Đã thu hồi':(lic.permanent?'👑 VIP Vĩnh viễn':(lic.key?`🔑 ${lic.key}`:'Chưa có key')));return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(u.username)} · ${escapeHtml(stTxt)}</strong><small>Kích hoạt: ${escapeHtml(lic.activated_at_str||'—')} · Kết thúc: ${escapeHtml(lic.permanent?'Vĩnh viễn':(lic.expires_at_str||'—'))} · TB: ${escapeHtml(lic.bound_device_summary||'—')}</small></div><div class="reqBtns"><button type="button" class="danger" data-pick-delete-key="${escapeHtml(u.username)}">Chọn xóa Key</button></div></div>`}).join(''):'<div class="emptyQueue">Chưa có user nào ngoài Admin.</div>'}updateAdminKeyUI()}}catch(_){}finally{_inFlightAdminKeys=false}}
async function refreshDiscordState(){if(!(currentUserSession?.is_admin&&currentUserSession?.username_key==='admin')||_inFlightDiscord)return;_inFlightDiscord=true;try{const r=await api('/api/discord/state');if(!r.ok)return;discordStateCache=r;if(r.bot_status&&typeof window.renderDiscordBotStatus==='function')window.renderDiscordBotStatus(r.bot_status);const doneList=r.done_accounts||[],lambais=r.lambai_requests||[],reqs=r.requests||[];document.getElementById('discordDoneCount').textContent=String(doneList.length);document.getElementById('discordDoneList').innerHTML=doneList.length?doneList.map(a=>`<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(a.display_name||('Tài khoản '+a.id))} ${a.discord_confirmed?'<span class="state" data-state="submitted">Đã xác nhận</span>':''}</strong><small>${escapeHtml(a.username||'Chưa có Gmail')} · ${escapeHtml(a.current_section||'Chưa rõ mục')} · ${a.completed_questions}/${a.total_questions||'?'} câu</small></div><div class="reqBtns"><a href="/discord/qa?account=${a.id}" target="_blank"><button type="button" class="soft">Hỏi &amp; đáp</button></a><button type="button" class="primary" data-ping-submit="${a.id}">Mở để nộp bài</button></div></div>`).join(''):'<div class="emptyQueue">Chưa có tài khoản nào xong.</div>';document.getElementById('discordLambaiCount').textContent=String(lambais.length);document.getElementById('discordLambaiList').innerHTML=lambais.length?lambais.map(x=>{const isConf=x.status==='confirmed';return `<div class="reqItem"><div class="reqMeta"><strong>${escapeHtml(x.note||'!lambai')} → ${escapeHtml(x.account_name||('TK #'+x.account_id))}</strong><small>${escapeHtml(x.gmail||'')} · Bởi: ${escapeHtml(x.requested_by||'Người dùng')} (${escapeHtml(x.source||'web')}) · ${escapeHtml(x.created_at||'')}</small></div><div class="reqBtns"><span class="state" data-state="${isConf?'submitted':'ready_to_end'}">${isConf?'Đã xác nhận':'Chờ xử lý'}</span></div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu !lambai nào.</div>';const adminBadge=document.getElementById('discordAdminReqCount');if(adminBadge)adminBadge.textContent=String(reqs.length);const adminBox=document.getElementById('discordAdminReqList');if(adminBox){adminBox.innerHTML=reqs.length?reqs.map(x=>{const isConf=x.status==='confirmed',tag=x.type==='do_homework'?'Yêu cầu làm bài (!lambai)':'Tài khoản đã xong / Ping nộp bài';return `<div class="reqItem"><div class="reqMeta"><strong>[${escapeHtml(tag)}] ${escapeHtml(x.account_name||('TK #'+x.account_id))}</strong><small>${escapeHtml(x.gmail||'')} · ${escapeHtml(x.note||'')} · Từ: ${escapeHtml(x.source||'web')} (${escapeHtml(x.requested_by||'—')}) · ${escapeHtml(x.created_at||'')}</small></div><div class="reqBtns">${isConf?`<span class="state" data-state="submitted">Đã xác nhận (${escapeHtml(x.confirmed_at||'')})</span>`:`<button type="button" class="vipBtn" data-confirm-req="${escapeHtml(x.id)}">Xác nhận</button>`}</div></div>`}).join(''):'<div class="emptyQueue">Chưa có yêu cầu nào gửi về @rukya_ria.</div>'}}catch(_){}finally{_inFlightDiscord=false}}
async function ensureAccess(){const message=document.getElementById('phoneAccessMessage'),error=document.getElementById('phoneAccessError'),pinInput=document.getElementById('phoneAccessPin'),submit=document.getElementById('phoneAccessSubmit');let info;try{info=await api('/api/access-info')}catch(_){return true}if(info.web_hosted)window._isWebHosted=true;if(!info.remote||(info.web_hosted&&!info.lan_enabled))return true;const refreshMessage=()=>{if(!info.lan_enabled||!info.pin_configured){message.textContent='Hãy bật truy cập từ xa và đặt PIN trên máy tính, sau đó khởi động lại dashboard.';pinInput.disabled=true;submit.textContent='Thử lại'}else{message.textContent='Nhập mã PIN đã đặt trong phần Cài đặt trên máy tính để mở bảng điều khiển.';pinInput.disabled=false;submit.textContent='Mở bảng điều khiển'}};refreshMessage();if(info.lan_enabled&&info.pin_configured&&sessionStorage.getItem('onluyen.dashboard.lan_key')){try{const state=await api('/api/state');if(state.accounts)return true}catch(_){sessionStorage.removeItem('onluyen.dashboard.lan_key')}}setActiveTab('settings');setTimeout(()=>pinInput?.focus(),120);return await new Promise(resolve=>{const handler=async()=>{error.textContent='';submit.disabled=true;try{info=await api('/api/access-info');if(!info.lan_enabled||!info.pin_configured){refreshMessage();error.textContent='Truy cập LAN chưa được bật hoặc chưa có PIN.';return}const pin=pinInput.value;const result=await api('/api/verify-access',{pin});if(!result.ok){error.textContent=result.message||'Mã PIN chưa đúng.';pinInput.select();return}sessionStorage.setItem('onluyen.dashboard.lan_key',pin);error.textContent='Đã mở bảng điều khiển!';submit.removeEventListener('click',handler);pinInput.removeEventListener('keydown',keyHandler);resolve(true)}catch(_){error.textContent='Không kết nối được với dashboard.'}finally{submit.disabled=false}};const keyHandler=e=>{if(e.key==='Enter')handler()};submit.addEventListener('click',handler);pinInput.addEventListener('keydown',keyHandler)})}
(function(){
  const hero=document.getElementById('astraHero'),loginForm=document.getElementById('loginForm'),registerForm=document.getElementById('registerForm');
  const tabL=document.getElementById('authTabLogin'),tabR=document.getElementById('authTabRegister');
  const langSel=document.getElementById('authLangSelect'),heading=document.getElementById('authHeadingText'),sub=document.getElementById('authSubtitle');
  let lang=localStorage.getItem('onluyen.auth.lang')||'vi';
  if(langSel)langSel.value=lang;
  const I18N={
    vi:{eyebrow:'HỌC TẬP THÔNG MINH HƠN',heroTitle:'Chào mừng đến với <span>OnLuyen.</span>',heroDesc:'Không gian học tập và quản lý nhiều tài khoản gọn gàng, tích hợp chấm điểm GDPT 2025, đồng bộ Discord Bot & bản quyền theo thời gian thực.',p1:'⚡ Điều khiển đa tài khoản',p2:'🎯 Chấm điểm chuẩn GDPT 2025',p3:'🔐 Bảo mật & Đồng bộ 1 tin',status:'Sẵn sàng xác thực',login:'Đăng nhập',register:'Đăng ký',hLogin:'Chào mừng trở lại!',hReg:'Tạo tài khoản mới',iLogin:'Đăng nhập để tiếp tục quản lý và sử dụng OnLuyen Tool.',iReg:'Đăng ký tài khoản để bắt đầu sử dụng OnLuyen Tool và sao lưu khôi phục.',uLbl:'Tên tài khoản',pLbl:'Mật khẩu',rem:'Ghi nhớ tài khoản',forgot:'Quên mật khẩu?',sLogin:'Đăng nhập',sReg:'Tạo tài khoản',gLogin:'Tiếp tục với Google',gReg:'Đăng ký nhanh bằng Google',gBusy:'Đang kết nối…',gOk:'Đã đăng nhập',orTxt:'HOẶC',savedPrefix:'Tài khoản đã nhớ:',quickFill:'Điền nhanh',capsWarn:'Caps Lock đang bật',showPw:'Hiện mật khẩu',hidePw:'Ẩn mật khẩu',eLbl:'Email khôi phục',cLbl:'Xác nhận mật khẩu',kLbl:'Mã khóa (tùy chọn — nếu Admin đã cấp sẵn)',div:'HỖ TRỢ',spPrompt:'Bạn cần trợ giúp hoặc cấp khóa?',spDc:'Tham gia Discord Admin',spMsg:'Gửi tin nhắn hỗ trợ',pwStr:'Độ mạnh mật khẩu',lv:['Chưa nhập','Yếu','Trung bình','Khá','Mạnh'],mismatch:'Mật khẩu xác nhận không khớp.',badEmail:'Địa chỉ email không hợp lệ.',emptyReg:'Vui lòng nhập đầy đủ tên tài khoản và mật khẩu.',rLen:'8+ ký tự',rUp:'Chữ viết hoa',rNum:'Có chữ số',rSym:'Ký tự đặc biệt',regUserPrompt:'Bạn muốn gọi tài khoản là gì?',regEmailPrompt:'Email khôi phục của bạn?',regPassPrompt:'Chọn mật khẩu cho tài khoản'},
    en:{eyebrow:'LEARN SMARTER',heroTitle:'Welcome to <span>OnLuyen.</span>',heroDesc:'Streamlined workspace for multi-account study automation, real-time GDPT 2025 scoring, Discord Bot sync & license management.',p1:'⚡ Multi-account runner',p2:'🎯 GDPT 2025 Live Scoring',p3:'🔐 Encrypted & Bot Sync',status:'Auth gateway ready',login:'Sign in',register:'Create account',hLogin:'Welcome back!',hReg:'Create your account',iLogin:'Sign in to continue managing your OnLuyen Tool workspace.',iReg:'Create an account to access OnLuyen Tool with backup recovery.',uLbl:'Username',pLbl:'Password',rem:'Remember username',forgot:'Forgot password?',sLogin:'Sign in',sReg:'Create account',gLogin:'Continue with Google',gReg:'Sign up with Google',gBusy:'Connecting…',gOk:'Signed in',orTxt:'OR',savedPrefix:'Saved account:',quickFill:'Quick fill',capsWarn:'Caps Lock is on',showPw:'Show password',hidePw:'Hide password',eLbl:'Recovery email',cLbl:'Confirm password',kLbl:'License key (optional — if already issued)',div:'SUPPORT',spPrompt:'Need help or a license key?',spDc:'Join Admin Discord',spMsg:'Send support message',pwStr:'Password strength',lv:['Not entered','Weak','Fair','Good','Strong'],mismatch:'Confirmation password does not match.',badEmail:'Please enter a valid email address.',emptyReg:'Please fill in username and password.',rLen:'8+ characters',rUp:'Uppercase letter',rNum:'Number',rSym:'Special character',regUserPrompt:'Choose your username',regEmailPrompt:'Your recovery email?',regPassPrompt:'Choose a password'}
  };
  const authTabs=document.getElementById('authTabsNav'),authKnob=document.getElementById('authTabsPill'),authStage=document.getElementById('astraFormStage'),authWrap=document.getElementById('authCard');
  function syncAuthKnob(){
    if(!authKnob)return;
    authKnob.style.setProperty('--tx',authMode==='register'?'100%':'0%');
  }
  window._syncAuthKnob=syncAuthKnob;
  function replayAstraHero(){
    if(!hero)return;
    const ht=document.getElementById('astraHeroTitle');
    if(ht&&!ht.dataset.wordWrapped){
      const raw=(I18N[lang]||I18N.vi).heroTitle||'';
      const words=raw.replace(/<span>|<\/span>|<span class="astraGrad">/g,'').trim().split(/\s+/);
      let d=120;
      ht.innerHTML=words.map((w,idx)=>{const isBrand=idx===words.length-1;d+=45;return `<span class="u216-w"><span style="--d:${d}" class="${isBrand?'astraGrad':''}">${escapeHtml(w)}</span></span>`}).join(' ');
      ht.dataset.wordWrapped='1';
    }
    if(!hero.classList.contains('u216-in'))requestAnimationFrame(()=>hero.classList.add('u216-in'));
  }
  window._replayAstraHero=replayAstraHero;
  function applyAuthLang(){
    const t=I18N[lang]||I18N.vi;
    const setTxt=(id,val)=>{const el=document.getElementById(id);if(el)el.textContent=val};
    setTxt('astraEyebrowTxt',t.eyebrow);
    const ht=document.getElementById('astraHeroTitle');if(ht){delete ht.dataset.wordWrapped;ht.innerHTML=t.heroTitle;replayAstraHero()}
    setTxt('astraHeroDesc',t.heroDesc);setTxt('astraPerk1',t.p1);setTxt('astraPerk2',t.p2);setTxt('astraPerk3',t.p3);setTxt('astraHeroStatus',t.status);
    if(tabL)tabL.textContent=t.login;if(tabR)tabR.textContent=t.register;
    if(heading)heading.textContent=authMode==='login'?t.hLogin:t.hReg;
    if(sub)sub.textContent=authMode==='login'?t.iLogin:t.iReg;
    setTxt('lblLoginUser',t.uLbl);setTxt('lblLoginPass',t.pLbl);setTxt('lblRemember',t.rem);setTxt('authForgotLink',t.forgot);
    const uIn=document.getElementById('authUsername'),pIn=document.getElementById('authPassword');
    if(uIn)uIn.placeholder=lang==='en'?'Enter username (3–64 chars)':'Nhập tên tài khoản (3–64 ký tự)';
    if(pIn)pIn.placeholder=lang==='en'?'Enter password':'Nhập mật khẩu';
    setTxt('lblRegUser',t.regUserPrompt||t.uLbl);setTxt('lblRegEmail',t.regEmailPrompt||t.eLbl);setTxt('lblRegPass',t.regPassPrompt||t.pLbl);setTxt('lblRegConfirm',t.cLbl);setTxt('lblRegKey',t.kLbl);
    setTxt('lblSavedPrefix',t.savedPrefix);setTxt('authFillSavedBtn',t.quickFill);setTxt('authCapsWarn',t.capsWarn);
    setTxt('lblOrGoogleLogin',t.orTxt);setTxt('lblOrGoogleReg',t.orTxt);
    document.querySelectorAll('.u401-lb .s1').forEach(el=>{el.textContent=t.gBusy});
    document.querySelectorAll('.u401-lb .s2').forEach(el=>{el.textContent=t.gOk});
    ['authTogglePw','regTogglePw'].forEach(id=>{const el=document.getElementById(id);if(el)el.setAttribute('aria-label',el.getAttribute('aria-pressed')==='true'?t.hidePw:t.showPw)});
    const rMap={len:t.rLen,up:t.rUp,num:t.rNum,sym:t.rSym};
    document.querySelectorAll('#regPwRules .u036-r').forEach(li=>{const sp=li.querySelector('span');if(sp&&rMap[li.dataset.r])sp.textContent=rMap[li.dataset.r]});
    setTxt('authSupportDivider',t.div);setTxt('authSupportPrompt',t.spPrompt);setTxt('authDiscordLink',t.spDc);setTxt('authOpenSupportBtn',t.spMsg);setTxt('lblPwStrength',t.pwStr);
    const sb=document.getElementById('authSubmitBtn'),rb=document.getElementById('regBtnText');
    if(sb)sb.innerHTML=`<span>${escapeHtml(t.sLogin)} →</span><i aria-hidden="true"></i><svg viewBox="0 0 26 26" aria-hidden="true"><path d="M6 13.5l4.5 4.5L20 8.5"/></svg>`;
    if(rb)rb.textContent=(window._u063Step===2?t.sReg:(lang==='en'?'Next':'Tiếp tục'));
    setTxt('lblGoogleLogin',t.gLogin);setTxt('lblGoogleReg',t.gReg);
    syncAuthKnob();
  }
  function setAuthMode(mode){
    const next=mode==='register'?'register':'login';
    if(next===authMode&&(loginForm?.classList.contains('is-active')||registerForm?.classList.contains('is-active'))){syncAuthKnob();return}
    markUiTransition(380);
    const prev=authMode;
    authMode=next;
    const isL=authMode==='login';
    if(loginForm&&registerForm){
      loginForm.classList.toggle('is-active',isL);loginForm.classList.toggle('is-left',!isL);
      registerForm.classList.toggle('is-active',!isL);registerForm.classList.toggle('is-left',false);
      loginForm.setAttribute('aria-hidden',String(!isL));registerForm.setAttribute('aria-hidden',String(isL));
      if('inert'in loginForm){loginForm.inert=!isL;registerForm.inert=isL}
    }
    hero?.classList.toggle('register-mode',!isL);
    tabL?.classList.toggle('active',isL);tabL?.setAttribute('aria-selected',String(isL));
    tabR?.classList.toggle('active',!isL);tabR?.setAttribute('aria-selected',String(!isL));
    document.getElementById('authError').textContent='';
    document.getElementById('registerError').textContent='';
    document.getElementById('authPwF')?.classList.remove('bad');
    document.getElementById('authPwBox')?.classList.remove('bad');
    document.getElementById('authUserF')?.classList.remove('bad');
    syncAuthKnob();
    if(authWrap&&prev!==next&&!document.documentElement.classList.contains('lite-fx')){
      authWrap.classList.add('astraHeadSwap');
      requestAnimationFrame(()=>{
        const t=I18N[lang]||I18N.vi;
        if(heading)heading.textContent=isL?t.hLogin:t.hReg;
        if(sub)sub.textContent=isL?t.iLogin:t.iReg;
        setTimeout(()=>authWrap.classList.remove('astraHeadSwap'),90);
      });
    }else{
      const t=I18N[lang]||I18N.vi;
      if(heading)heading.textContent=isL?t.hLogin:t.hReg;
      if(sub)sub.textContent=isL?t.iLogin:t.iReg;
    }
  }
  if(tabL)tabL.onclick=()=>setAuthMode('login');
  if(tabR)tabR.onclick=()=>setAuthMode('register');
  wireTabKeys('#authTabsNav','button[role="tab"]',b=>setAuthMode(b.id==='authTabRegister'?'register':'login'));
  langSel?.addEventListener('change',()=>{lang=langSel.value;localStorage.setItem('onluyen.auth.lang',lang);applyAuthLang();updatePwStrength()});
  document.getElementById('authThemeToggle')?.addEventListener('click',()=>document.getElementById('themeToggle')?.click());
  const savedRem=localStorage.getItem('onluyen.auth.remember_user')||'';
  const hintBox=document.getElementById('authSavedHint'),hintName=document.getElementById('authSavedName');
  if(savedRem&&hintBox&&hintName){hintName.textContent=savedRem;hintBox.hidden=false;const uIn=document.getElementById('authUsername');if(uIn&&!uIn.value)uIn.value=savedRem}
  document.getElementById('authFillSavedBtn')?.addEventListener('click',()=>{const uIn=document.getElementById('authUsername');if(uIn){uIn.value=localStorage.getItem('onluyen.auth.remember_user')||'';document.getElementById('authPassword')?.focus()}});
  function bindEye(btnId,inputId){const btn=document.getElementById(btnId),inp=document.getElementById(inputId);if(!btn||!inp)return;btn.addEventListener('click',()=>{const t=I18N[lang]||I18N.vi;const on=btn.getAttribute('aria-pressed')!=='true';btn.setAttribute('aria-pressed',String(on));btn.setAttribute('aria-label',on?t.hidePw:t.showPw);inp.type=on?'text':'password'})}
  bindEye('authTogglePw','authPassword');bindEye('regTogglePw','regPassword');
  const pw=document.getElementById('authPassword'),caps=document.getElementById('authCapsWarn'),pwBox=document.getElementById('authPwBox'),uBox=document.getElementById('authUserBox'),pwF=document.getElementById('authPwF'),uF=document.getElementById('authUserF');
  if(pw&&caps){pw.addEventListener('keyup',e=>{if(e.getModifierState)caps.classList.toggle('on',e.getModifierState('CapsLock'))});pw.addEventListener('input',()=>{pwBox?.classList.remove('bad');pwF?.classList.remove('bad');pw.removeAttribute('aria-invalid')})}
  document.getElementById('authUsername')?.addEventListener('input',()=>{uBox?.classList.remove('bad');uF?.classList.remove('bad')});
  /* #036 Password strength meter */
  const regPw=document.getElementById('regPassword'),regCf=document.getElementById('regConfirmPassword'),regWrap=document.getElementById('regPwStrength'),regWord=document.getElementById('regPwWord');
  const TESTS={len:v=>v.length>=8,up:v=>/[A-Z]/.test(v),num:v=>/\d/.test(v),sym:v=>/[^A-Za-z0-9]/.test(v)};
  const COLORS=['var(--ux-line-2)','#E5484D','#F07A3E','#EAB308','var(--ux-mint)'];
  function updatePwStrength(){if(!regPw||!regWrap)return;const v=regPw.value||'';let n=0;regWrap.querySelectorAll('.u036-r').forEach(r=>{const ok=!!TESTS[r.dataset.r]?.(v);r.classList.toggle('ok',ok);if(ok)n++});const lv=v?Math.max(1,n):0;regWrap.style.setProperty('--lv',COLORS[lv]);regWrap.querySelectorAll('.u036-meter i').forEach((s,i)=>s.classList.toggle('on',i<lv));if(regWord)regWord.textContent=(I18N[lang]||I18N.vi).lv[lv]}
  regPw?.addEventListener('input',()=>{updatePwStrength();document.getElementById('regPwBox')?.classList.remove('bad')});
  regCf?.addEventListener('input',()=>document.getElementById('regConfirmBox')?.classList.remove('bad'));
  document.getElementById('authForgotLink')?.addEventListener('click',e=>{e.preventDefault();const fb=document.getElementById('authForgotBox');if(fb){fb.hidden=!fb.hidden;if(!fb.hidden){const fi=document.getElementById('authForgotInput');if(fi&&!fi.value)fi.value=document.getElementById('authUsername')?.value.trim()||'';fi?.focus()}}});
  document.getElementById('authForgotCloseBtn')?.addEventListener('click',()=>{const fb=document.getElementById('authForgotBox');if(fb)fb.hidden=true});
  document.getElementById('authForgotSendBtn')?.addEventListener('click',()=>submitSupportRequest(document.getElementById('authForgotInput'),document.getElementById('authForgotMsg'),'forgot_password'));
  document.getElementById('authOpenSupportBtn')?.addEventListener('click',()=>{const box=document.getElementById('supportBox');if(box){box.classList.add('open');setTimeout(()=>document.getElementById('supportIssueInput')?.focus({preventScroll:true}),120)}});
  window._completeAuthSuccess=function(user,u){
    if(typeof markUiTransition==='function')markUiTransition(520);
    localStorage.setItem('onluyen.dashboard.auth_token',user.token);
    if(document.getElementById('authRemember')?.checked&&u){localStorage.setItem('onluyen.auth.remember_user',u)}
    else if(!document.getElementById('authRemember')?.checked){localStorage.removeItem('onluyen.auth.remember_user')}
    currentUserSession=user;
    document.getElementById('authPassword').value='';
    if(regPw)regPw.value='';if(regCf)regCf.value='';
    setAuthGateOpen(false);
    showUxToast(`Xin chào ${user?.username||u}!`,'ok',2800);
    updateLicenseBanner();updateAdminKeyUI();
    setTimeout(()=>{loadDashboardSettings();loadAdminKeyInfo();refreshDiscordState();checkGithubUpdateSilently()},380);
    if(!currentUserSession.license?.active&&!currentUserSession.is_admin){openLicenseModal()}
    if(typeof window.connectDashboardSSE==='function')window.connectDashboardSSE();if(window._authResolve){const res=window._authResolve;window._authResolve=null;res(true)}
  };
  function shakeAuthCard(){const c=document.getElementById('authCard');if(!c)return;c.classList.remove('shake');void c.offsetWidth;c.classList.add('shake')}
  window._shakeAuthCard=shakeAuthCard;
  function setGoogleBtnState(btn,state){
    if(!btn)return;
    const lb=btn.querySelector('.u401-lb'),sp=lb?.querySelectorAll('span')||[];
    const fit=k=>{if(lb&&sp[k]){const w=sp[k].offsetWidth;lb.style.width=w?w+'px':''}};
    btn.classList.remove('is-busy','is-ok');btn.removeAttribute('aria-busy');
    if(state==='busy'){fit(0);void lb?.offsetWidth;btn.classList.add('is-busy');btn.setAttribute('aria-busy','true');fit(1)}
    else if(state==='ok'){btn.classList.add('is-ok');fit(2)}
    else{fit(0);setTimeout(()=>{if(!btn.classList.contains('is-busy'))lb&&(lb.style.width='')},400)}
  }
  async function startGoogleLogin(btn,errEl){
    if(btn&&(btn.classList.contains('is-busy')||btn.classList.contains('is-ok')))return;
    if(errEl)errEl.textContent='';
    setGoogleBtnState(btn,'busy');
    try{
      const isAndroid=Boolean(window.OnLuyenAndroid);
      const usePopup=!isAndroid;
      const ticket=(isAndroid?'and_':'web_')+(Math.random().toString(36).slice(2)+Date.now().toString(36));
      const src=isAndroid?'android':(usePopup?'web_popup':'web');
      const r=await api(`/api/auth/google/url?source=${src}&ticket=${encodeURIComponent(ticket)}`);
      if(!r.ok||!r.url){if(errEl)errEl.textContent=r.message||'Không tạo được liên kết đăng nhập Google.';setGoogleBtnState(btn,'idle');return}
      let openedWin=null;
      if(isAndroid&&window.OnLuyenAndroid?.openExternalAuth){
        window.OnLuyenAndroid.openExternalAuth(r.url,ticket);
      }else{
        openedWin=window.open(r.url,'onluyen_google_oauth','width=520,height=680,menubar=no,toolbar=no');
        if(!openedWin){
          window.location.href=r.url;
          return;
        }
      }
      let tries=0;
      let closedGrace=0;
      const pt=setInterval(async()=>{
        tries++;
        if(tries>150){clearInterval(pt);setGoogleBtnState(btn,'idle');return}
        const popupClosed=Boolean(openedWin&&openedWin.closed);
        if(popupClosed)closedGrace++;
        try{
          const pr=await api('/api/auth/google/poll?ticket='+encodeURIComponent(ticket));
          if(pr&&pr.ready&&pr.token){
            clearInterval(pt);
            setGoogleBtnState(btn,'ok');
            localStorage.setItem('onluyen.dashboard.auth_token',pr.token);
            setTimeout(()=>{
              setGoogleBtnState(btn,'idle');
              if(pr.user)window._completeAuthSuccess(pr.user,pr.user.username||'');
              else location.reload();
            },450);
            return;
          }
        }catch(_){}
        if(popupClosed&&closedGrace>=2){
          clearInterval(pt);
          setGoogleBtnState(btn,'idle');
        }
      },900);
    }catch(_){
      if(errEl)errEl.textContent='Không kết nối được với máy chủ dashboard.';
      setGoogleBtnState(btn,'idle');
    }
  }
  document.getElementById('googleAuthLoginBtn')?.addEventListener('click',()=>startGoogleLogin(document.getElementById('googleAuthLoginBtn'),document.getElementById('authError')));
  document.getElementById('googleAuthRegBtn')?.addEventListener('click',()=>startGoogleLogin(document.getElementById('googleAuthRegBtn'),document.getElementById('registerError')));
  window.addEventListener('message',e=>{
    const d=e?.data;
    if(!d||d.type!=='onluyen_google_auth')return;
    const gb=document.getElementById('googleAuthLoginBtn'),gr=document.getElementById('googleAuthRegBtn');
    if(d.ok&&d.user){
      setGoogleBtnState(gb,'ok');setGoogleBtnState(gr,'ok');
      setTimeout(()=>{setGoogleBtnState(gb,'idle');setGoogleBtnState(gr,'idle');window._completeAuthSuccess(d.user,d.user.username||'')},350);
    }else if(d.message){
      setGoogleBtnState(gb,'idle');setGoogleBtnState(gr,'idle');
      const el=document.getElementById('authError');if(el)el.textContent=d.message;
    }
  });
  loginForm?.addEventListener('submit',async e=>{
    e.preventDefault();
    const btn=document.getElementById('authSubmitBtn'),err=document.getElementById('authError'),u=document.getElementById('authUsername').value.trim(),p=document.getElementById('authPassword').value;
    err.textContent='';pwBox?.classList.remove('bad');uBox?.classList.remove('bad');pwF?.classList.remove('bad');uF?.classList.remove('bad');
    if(!u||!p){err.textContent='Vui lòng nhập đầy đủ tên tài khoản và mật khẩu.';if(!u){uBox?.classList.add('bad');uF?.classList.add('bad')}if(!p){pwBox?.classList.add('bad');pwF?.classList.add('bad')}else{pwF?.classList.add('bad')}shakeAuthCard();return}
    btn.disabled=true;btn.classList.add('busy');btn.setAttribute('aria-label','Đang kiểm tra');
    try{
      const r=await api('/api/auth/login',{username:u,password:p});
      btn.classList.remove('busy');
      if(!r.ok){
        btn.disabled=false;btn.removeAttribute('aria-label');
        err.textContent=r.message||'Đăng nhập thất bại.';pwBox?.classList.add('bad');pwF?.classList.add('bad');shakeAuthCard();return;
      }
      btn.classList.add('ok');btn.setAttribute('aria-label','Đã đăng nhập');
      setTimeout(()=>{
        btn.classList.remove('ok');btn.removeAttribute('aria-label');btn.disabled=false;
        window._completeAuthSuccess(r.user||{...r.user,token:r.token},u);
      },320);
    }catch(_){btn.classList.remove('busy');btn.disabled=false;err.textContent='Không kết nối được với máy chủ dashboard.';pwF?.classList.add('bad');shakeAuthCard()}
  });
  /* Lucian #063 3-Step Registration Stage */
  const u063Card=document.getElementById('u063Card'),u063Bars=document.querySelectorAll('#u063Bar i'),u063Chips=document.getElementById('u063Chips');
  const u063Qs=Array.from(document.querySelectorAll('#u063Stage .u063-q')),u063Done=document.getElementById('u063Done'),u063Who=document.getElementById('u063DoneWho');
  let u063Cur=0,u063Vals={};
  window._u063Step=0;
  function u063Show(idx){
    u063Qs.forEach((q,k)=>{q.classList.toggle('out',k<idx);q.classList.toggle('wait',k>idx);q.inert=k!==idx});
    u063Cur=idx;window._u063Step=idx;
    u063Bars.forEach((b,k)=>b.classList.toggle('on',k<idx));
    const t=I18N[lang]||I18N.vi,rb=document.getElementById('regBtnText');
    if(rb)rb.textContent=idx===2?t.sReg:(lang==='en'?'Next':'Tiếp tục');
    if(idx<3&&authMode==='register')setTimeout(()=>u063Qs[idx]?.querySelector('input')?.focus({preventScroll:true}),220);
  }
  function u063RenderChips(){
    if(!u063Chips)return;
    u063Chips.innerHTML='';
    ['name','mail','pw'].forEach((k,i)=>{
      if(!(k in u063Vals)||i>=u063Cur)return;
      const c=document.createElement('button');c.type='button';c.className='u063-chip';
      c.innerHTML='<i aria-hidden="true"><svg viewBox="0 0 10 10"><path d="M2 5.2l2 2 4-4.4"/></svg></i><span></span>';
      c.querySelector('span').textContent=k==='pw'?'•'.repeat(Math.min(10,u063Vals[k].length)):(u063Vals[k]||(k==='mail'?'Không email':''));
      c.addEventListener('click',()=>{u063Card?.classList.remove('is-done');u063Done?.setAttribute('aria-hidden','true');const sb=document.getElementById('registerSubmitBtn');if(sb)sb.hidden=false;u063Show(i);u063RenderChips()});
      u063Chips.appendChild(c);
    });
  }
  u063Qs.forEach((q,k)=>{
    q.inert=k!==0;
    const m=q.querySelector('.u063-msg');if(m)q.setAttribute('data-hint',m.textContent||'');
    q.querySelectorAll('input').forEach(inp=>inp.addEventListener('input',()=>{q.classList.remove('bad');if(m)m.textContent=q.getAttribute('data-hint')||''}));
  });
  registerForm?.addEventListener('submit',async e=>{
    e.preventDefault();
    const t=I18N[lang]||I18N.vi;
    const btn=document.getElementById('registerSubmitBtn'),err=document.getElementById('registerError');
    err.textContent='';
    if(u063Cur===0){
      const q=u063Qs[0],m=q?.querySelector('.u063-msg'),uInp=document.getElementById('regUsername'),u=uInp?.value.trim()||'';
      if(u.length<3||/\s/.test(u)){q?.classList.add('bad');if(m)m.textContent='Tên tài khoản 3–64 ký tự và không chứa dấu cách.';uInp?.focus();shakeAuthCard();return}
      u063Vals.name=u;u063Show(1);u063RenderChips();return;
    }
    if(u063Cur===1){
      const q=u063Qs[1],m=q?.querySelector('.u063-msg'),eInp=document.getElementById('regEmail'),em=eInp?.value.trim()||'';
      if(em&&!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(em)){q?.classList.add('bad');if(m)m.textContent=t.badEmail;eInp?.focus();shakeAuthCard();return}
      u063Vals.mail=em;u063Show(2);u063RenderChips();return;
    }
    const u=document.getElementById('regUsername').value.trim(),em=document.getElementById('regEmail').value.trim(),p=document.getElementById('regPassword').value,cf=document.getElementById('regConfirmPassword').value,initKey=document.getElementById('regInitialKey')?.value.trim()||'';
    if(!u||!p){err.textContent=t.emptyReg;u063Qs[2]?.classList.add('bad');shakeAuthCard();return}
    if(p!==cf){err.textContent=t.mismatch;document.getElementById('regConfirmBox')?.classList.add('bad');shakeAuthCard();return}
    u063Vals.pw=p;
    btn.disabled=true;btn.classList.add('ux-btn-spin');
    try{
      const r=await api('/api/auth/register',{username:u,password:p,email:em});
      if(!r.ok){err.textContent=r.message||'Đăng ký thất bại.';shakeAuthCard();return}
      const userObj=r.user||{};if(!userObj.token&&r.token)userObj.token=r.token;
      localStorage.setItem('onluyen.dashboard.auth_token',userObj.token||r.token||'');
      if(initKey){
        try{const act=await api('/api/license/activate',{key:initKey});if(act.ok){userObj.license=act.license||userObj.license;showUxToast('Đã đăng ký và kích hoạt khóa thành công!','ok',3600)}else{showUxToast(act.message||'Đã tạo tài khoản nhưng key chưa hợp lệ.','warn',4200)}}catch(_){}
      }
      u063Show(3);u063RenderChips();u063Card?.classList.add('is-done');u063Done?.setAttribute('aria-hidden','false');
      if(u063Who)u063Who.textContent=`Chào mừng ${u}! Đang vào OnLuyen Studio…`;
      btn.hidden=true;
      setTimeout(()=>{
        u063Card?.classList.remove('is-done');btn.hidden=false;u063Vals={};u063Show(0);u063RenderChips();
        window._completeAuthSuccess(userObj,u);
      },550);
    }catch(_){err.textContent='Không kết nối được với máy chủ dashboard.';shakeAuthCard()}
    finally{btn.disabled=false;btn.classList.remove('ux-btn-spin')}
  });
  applyAuthLang();updatePwStrength();
})();
document.getElementById('logoutBtn').onclick=async()=>{await api('/api/auth/logout',{}).catch(()=>{});localStorage.removeItem('onluyen.dashboard.auth_token');currentUserSession=null;adminKeyInfo=null;updateLicenseBanner();updateAdminKeyUI();if(typeof window.disconnectDashboardSSE==='function')window.disconnectDashboardSSE();ensureUserAuth()};
document.getElementById('openLicenseModalBtn').onclick=()=>openLicenseModal();
document.getElementById('licenseCloseBtn').onclick=()=>closeLicenseModal();
document.getElementById('licenseCloseXBtn')?.addEventListener('click',()=>closeLicenseModal());
document.getElementById('licenseModal')?.addEventListener('click',e=>{if(e.target.id==='licenseModal')closeLicenseModal()});
document.getElementById('closeCreateKeyXBtn')?.addEventListener('click',()=>{document.getElementById('adminCreateKeyModal')?.classList.remove('open');syncBodyModalLock()});
document.getElementById('adminCreateKeyModal')?.addEventListener('click',e=>{if(e.target.id==='adminCreateKeyModal'){document.getElementById('adminCreateKeyModal')?.classList.remove('open');syncBodyModalLock()}});
document.getElementById('licenseActivateBtn').onclick=async()=>{const btn=document.getElementById('licenseActivateBtn'),err=document.getElementById('licenseModalError'),key=document.getElementById('licenseKeyInput').value.trim();err.style.color='var(--red)';err.textContent='';if(!key){err.textContent='Hãy nhập mã khóa.';return}btn.disabled=true;try{const r=await api('/api/license/activate',{key});if(!r.ok){err.textContent=r.message||'Khóa không hợp lệ hoặc đã hết hạn.';return}err.style.color='var(--green)';err.textContent=r.message||'Kích hoạt thành công!';document.getElementById('licenseKeyInput').value='';await refreshUserSession();setTimeout(()=>closeLicenseModal(),900)}catch(_){err.textContent='Lỗi kết nối khi kích hoạt khóa.'}finally{btn.disabled=false}};
document.getElementById('licenseKeyInput').addEventListener('keydown',e=>{if(e.key==='Enter')document.getElementById('licenseActivateBtn').click()});
async function sendKeyRequestToAdmin(msgEl,btnEl){const targets=[msgEl,document.getElementById('licenseModalError'),document.getElementById('userKeyActionMsg')].filter(Boolean);const setMsg=(color,txt)=>{for(const el of targets){el.style.color=color;el.textContent=txt}};if(btnEl)btnEl.disabled=true;setMsg('var(--ux-ink-2)','Đang gửi yêu cầu khóa tới Admin & Discord…');try{const r=await api('/api/license/request',{});const ok=Boolean(r&&r.ok);const txt=r?.message||(ok?'Đã gửi yêu cầu khóa tới Admin & Discord!':'Không gửi được yêu cầu khóa.');setMsg(ok?'var(--green)':'var(--red)',txt);if(typeof showUxToast==='function')showUxToast(txt,ok?'ok':'err',4500);if(msgEl?.scrollIntoView)msgEl.scrollIntoView({behavior:'smooth',block:'nearest'});await refreshUserSession();if(ok&&currentUserSession?.is_admin&&typeof loadAdminKeyInfo==='function')loadAdminKeyInfo()}catch(_){setMsg('var(--red)','Lỗi kết nối khi gửi yêu cầu khóa.');if(typeof showUxToast==='function')showUxToast('Lỗi kết nối khi gửi yêu cầu khóa.','err')}finally{if(btnEl)btnEl.disabled=false}}
document.getElementById('requestKeyWebhookBtn')?.addEventListener('click',e=>sendKeyRequestToAdmin(document.getElementById('licenseModalError'),e.currentTarget));
document.getElementById('settingsRequestKeyBtn')?.addEventListener('click',e=>sendKeyRequestToAdmin(document.getElementById('userKeyActionMsg'),e.currentTarget));
document.getElementById('requestKeyDiscordBtn').onclick=()=>{window.open('https://discord.gg/QnC3xJ8UHM','_blank','noopener')};
document.getElementById('copyUserOwnKeyBtn').onclick=async()=>{const btn=document.getElementById('copyUserOwnKeyBtn'),v=document.getElementById('userOwnKeyBox').value.trim(),msg=document.getElementById('userKeyActionMsg');if(!v){msg.textContent='Bạn chưa có khóa.';showUxToast('Bạn chưa có khóa để sao chép.','warn');return}try{await navigator.clipboard.writeText(v);msg.textContent='Đã sao chép khóa!';flashCopySuccess(btn,'Đã sao chép mã khóa!')}catch(_){alert(v)}};
async function sendDeviceChangeReq(msgEl){if(!confirm('Gửi yêu cầu thay đổi thiết bị? Sau khi Admin xác nhận, thời gian key sẽ tạm dừng để bạn đăng nhập trên máy mới.'))return;if(msgEl)msgEl.textContent='Đang gửi yêu cầu chuyển thiết bị…';try{const r=await api('/api/license/request-device-change',{});if(msgEl){msgEl.style.color=r.ok?'var(--green)':'var(--red)';msgEl.textContent=r.message||(r.ok?'Chờ xác nhận…':'Lỗi')}await refreshUserSession()}catch(_){if(msgEl)msgEl.textContent='Lỗi kết nối.'}}
document.getElementById('requestDeviceChangeBtn').onclick=()=>sendDeviceChangeReq(document.getElementById('userKeyActionMsg'));
document.getElementById('licenseReqDeviceBtn').onclick=()=>sendDeviceChangeReq(document.getElementById('licenseModalError'));
document.getElementById('openAdminKeysBtn').onclick=()=>{setActiveTab('settings');setTimeout(()=>document.getElementById('adminKeySection')?.scrollIntoView({behavior:'smooth',block:'center'}),120)};
document.getElementById('closeCreateKeyModalBtn').onclick=()=>{document.getElementById('adminCreateKeyModal').classList.remove('open');syncBodyModalLock()};
document.getElementById('confirmCreateKeyBtn').onclick=async()=>{const btn=document.getElementById('confirmCreateKeyBtn'),err=document.getElementById('adminCreateKeyError'),hours=Number(document.getElementById('adminCreateKeyHours').value);err.textContent='';btn.disabled=true;try{const r=await api('/api/admin/create-key',{req_id:pendingCreateKeyReqId,hours});if(!r.ok){err.textContent=r.message||'Không thể tạo key.';return}document.getElementById('adminCreateKeyModal').classList.remove('open');syncBodyModalLock();const resBox=document.getElementById('adminCreatedKeyResult');if(resBox){const h=r.entry.hours===0?'Vĩnh viễn [VIP]':`${r.entry.hours} giờ`;resBox.hidden=false;resBox.innerHTML=`✅ <b>Đã tạo key thành công!</b> Tài khoản: <b>${escapeHtml(r.entry.username)}</b> · Key: <code>${escapeHtml(r.entry.issued_key)}</code> · Thời gian hoạt động: <b>${escapeHtml(h)}</b>`}loadAdminKeyInfo()}catch(_){err.textContent='Lỗi kết nối.'}finally{btn.disabled=false}};
document.addEventListener('click',async e=>{const ck=e.target.closest('[data-open-create-key]');if(ck){pendingCreateKeyReqId=ck.dataset.openCreateKey;document.getElementById('adminCreateKeySubtitle').textContent=`Tài khoản yêu cầu: ${ck.dataset.reqUser||''} (Mã: ${pendingCreateKeyReqId})`;document.getElementById('adminCreateKeyError').textContent='';document.getElementById('adminCreateKeyModal').classList.add('open');return}const ad=e.target.closest('[data-approve-device]');if(ad){ad.disabled=true;try{const r=await api('/api/admin/approve-device',{req_id:ad.dataset.approveDevice});alert(r.message||(r.ok?'Đã xác nhận!':'Lỗi'));loadAdminKeyInfo()}finally{ad.disabled=false}}});
document.getElementById('copyDynKeyBtn').onclick=async()=>{const btn=document.getElementById('copyDynKeyBtn'),k=document.getElementById('adminLiveDynKey').textContent.trim();if(!k||k.includes('..'))return;try{await navigator.clipboard.writeText(k);document.getElementById('adminKeysMsg').textContent='Đã sao chép khóa xoay vòng: '+k;flashCopySuccess(btn,'Đã sao chép khóa xoay vòng!')}catch(_){alert(k)}};
document.getElementById('rotateDynSecretBtn').onclick=async()=>{if(!confirm('Đổi khóa gốc xoay vòng mới? Khóa động cũ sẽ ngừng hiệu lực.'))return;const r=await api('/api/admin/keys',{rotate_secret:true});if(r.ok){adminKeyInfo=r;loadAdminKeyInfo();document.getElementById('adminKeysMsg').textContent='Đã tạo khóa xoay vòng mới.'}};
document.getElementById('saveAdminKeysBtn').onclick=async()=>{const vipKeys=document.getElementById('vipKeysInput').value.split(/[\n,]+/).map(x=>x.trim()).filter(Boolean);const r=await api('/api/admin/keys',{secret:document.getElementById('dynKeySecret').value.trim(),rotate_seconds:Number(document.getElementById('dynRotateSeconds').value),dynamic_grant_seconds:Number(document.getElementById('dynGrantSeconds').value),vip_grant_seconds:Number(document.getElementById('vipGrantSeconds').value),vip_keys:vipKeys});document.getElementById('adminKeysMsg').textContent=r.ok?'Đã lưu cấu hình Khóa!':(r.message||'Không lưu được.');if(r.ok)loadAdminKeyInfo()};
document.getElementById('runLambaiBtn').onclick=async()=>{const inp=document.getElementById('lambaiCommandInput'),msg=document.getElementById('discordTestMessage');let cmd=inp.value.trim();if(!cmd){msg.textContent='Hãy nhập lệnh !lambai + tên ngắn.';return}if(!cmd.toLowerCase().startsWith('!lambai'))cmd='!lambai '+cmd;const r=await api('/api/discord/lambai',{command:cmd,requested_by:currentUserSession?.username||'Admin Web',source:'web'});msg.textContent=r.message||(r.ok?'Đã gửi !lambai.':'Không tìm thấy tài khoản.');if(r.ok)inp.value='';refreshDiscordState()};
document.getElementById('refreshDiscordStateBtn').onclick=()=>refreshDiscordState();
document.addEventListener('click',e=>{const pk=e.target.closest('[data-pick-delete-key]');if(pk){const tgt=document.getElementById('adminDeleteKeyTarget'),rs=document.getElementById('adminDeleteKeyReason');if(tgt)tgt.value=pk.dataset.pickDeleteKey||'';if(rs)rs.focus()}});
document.getElementById('adminDeleteKeyBtn')?.addEventListener('click',async()=>{const tgt=document.getElementById('adminDeleteKeyTarget')?.value.trim(),rs=document.getElementById('adminDeleteKeyReason')?.value.trim(),msg=document.getElementById('adminKeysMsg');if(!tgt){alert('Hãy nhập tên tài khoản hoặc mã Key cần xóa.');return}if(!confirm(`Xóa key của "${tgt}"?\nLý do: ${rs||'Admin đã xóa key này.'}`))return;const r=await api('/api/admin/delete-key',{username:tgt,reason:rs});if(msg)msg.textContent=r.message||(r.ok?'Đã xóa key!':'Không xóa được.');if(r.ok){if(document.getElementById('adminDeleteKeyTarget'))document.getElementById('adminDeleteKeyTarget').value='';if(document.getElementById('adminDeleteKeyReason'))document.getElementById('adminDeleteKeyReason').value='';loadAdminKeyInfo()}});
document.getElementById('sendExcelDiscordBtn')?.addEventListener('click',async()=>{const msg=document.getElementById('adminKeysMsg');if(msg)msg.textContent='Đang xuất và gửi file Excel về Discord…';const r=await api('/api/admin/send-excel',{});if(msg)msg.textContent=r.message||(r.ok?'Đã gửi file Excel!':'Không gửi được file Excel.')});
document.getElementById('deletedActivateNewKeyBtn')?.addEventListener('click',async()=>{const key=document.getElementById('deletedNewKeyInput')?.value.trim(),msg=document.getElementById('keyDeletedActionMsg');if(!key){if(msg)msg.textContent='Hãy nhập mã key mới.';return}const r=await api('/api/license/activate',{key});if(msg){msg.style.color=r.ok?'var(--green)':'var(--red)';msg.textContent=r.message||(r.ok?'Đã kích hoạt lại!':'Key không hợp lệ.')}if(r.ok){document.getElementById('deletedNewKeyInput').value='';await refreshUserSession()}});
async function submitSupportRequest(inputEl,msgEl,source){const text=(inputEl?.value||'').trim();if(text.length<3){if(msgEl){msgEl.style.color='var(--red)';msgEl.textContent='Vui lòng mô tả ngắn gọn vấn đề (ít nhất 3 ký tự).'}return}try{const r=await api('/api/support',{message:text,source,username:currentUserSession?.username||''});if(msgEl){msgEl.style.color=r.ok?'var(--green)':'var(--red)';msgEl.textContent=r.message||(r.ok?'Đã gửi qua Discord!':'Không gửi được.')}if(r.ok&&inputEl)inputEl.value=''}catch(_){if(msgEl){msgEl.style.color='var(--red)';msgEl.textContent='Lỗi kết nối tới server.'}}}
document.getElementById('deletedSendIssueBtn')?.addEventListener('click',()=>submitSupportRequest(document.getElementById('deletedIssueInput'),document.getElementById('keyDeletedActionMsg'),'deleted_key_gate'));
document.getElementById('deletedLogoutBtn')?.addEventListener('click',()=>document.getElementById('logoutBtn')?.click());
document.getElementById('supportFab')?.addEventListener('click',()=>{const box=document.getElementById('supportBox'),fab=document.getElementById('supportFab');if(!box)return;const open=box.classList.toggle('open');fab?.setAttribute('aria-expanded',open?'true':'false');if(open)setTimeout(()=>document.getElementById('supportIssueInput')?.focus({preventScroll:true}),120)});
document.getElementById('supportCloseBtn')?.addEventListener('click',()=>{document.getElementById('supportBox')?.classList.remove('open');document.getElementById('supportFab')?.setAttribute('aria-expanded','false');document.getElementById('supportFab')?.focus({preventScroll:true})});
document.getElementById('supportBox')?.addEventListener('keydown',e=>{if(e.key==='Escape'){e.stopPropagation();document.getElementById('supportCloseBtn')?.click()}});
document.getElementById('supportSendBtn')?.addEventListener('click',()=>submitSupportRequest(document.getElementById('supportIssueInput'),document.getElementById('supportStatusMsg'),'support_widget'));
async function applyGithubUpdateFlow(btn){if(!btn)return;if(window.OnLuyenAndroid?.triggerInAppUpdate){const started=window.OnLuyenAndroid.triggerInAppUpdate();if(started){showUxToast('Đang tải & thay code OTA trực tiếp (không cần cài APK)…','ok',4000);btn.disabled=false;btn.textContent='⬇️ Đang cập nhật OTA…';return}}btn.disabled=true;btn.textContent='⏳ Đang tải bản mới…';try{const r=await api('/api/update/apply',{});if(!r.ok){showUxToast(r.message||'Cập nhật thất bại.','err');btn.disabled=false;btn.textContent='🔄 Kiểm tra bản cập nhật';return}if(r.mode==='android_ota'&&r.restart_required){btn.textContent='✅ Đang khởi động lại…';showUxToast(r.message||'Đã thay code OTA! Đang khởi động lại app…','ok',4500);setTimeout(()=>{if(window.OnLuyenAndroid?.restartAfterOtaUpdate)window.OnLuyenAndroid.restartAfterOtaUpdate();else location.reload()},900);return}if(r.mode==='android_apk'&&r.download_url){try{if(window.OnLuyenAndroid?.openExternalUrl){window.OnLuyenAndroid.openExternalUrl(r.download_url)}else{window.open(r.download_url,'_blank','noopener')}}catch(_){}showUxToast(r.message||('Đang mở link tải APK v'+(r.version||'mới')+'…'),'ok',4500);btn.disabled=false;btn.textContent='⬇️ Tải APK v'+(r.version||'mới');return}btn.textContent='✅ Đang khởi động lại…';showUxToast(r.message||'Đã cập nhật xong! Đang khởi động lại…','ok',4500);setTimeout(()=>location.reload(),3200)}catch(_){showUxToast('Không kết nối được server để cập nhật.','err');btn.disabled=false;btn.textContent='🔄 Kiểm tra bản cập nhật'}}
document.getElementById('checkUpdateBtn')?.addEventListener('click',async()=>{const btn=document.getElementById('checkUpdateBtn');if(!btn||btn.disabled)return;btn.disabled=true;btn.textContent='⏳ Đang kiểm tra…';try{const r=await api('/api/update/check',{});const badge=document.getElementById('toolVersionBadge');if(badge&&r.current_version)badge.textContent='v'+r.current_version+(r.current_build_code?` · B${r.current_build_code}`:'');if(!r.ok){showUxToast(r.message||'Không kiểm tra được bản cập nhật từ GitHub.','err');btn.textContent='🔄 Kiểm tra bản cập nhật';return}if(r.has_update){btn.classList.add('hasUpdate');const bLbl=(r.remote_build_code&&r.remote_build_code!==r.current_build_code)?` (Build ${r.remote_build_code})`:'';const rv=(r.remote_version?('v'+r.remote_version):'mới')+bLbl;const isApk=Boolean(r.is_android||window.OnLuyenAndroid);btn.textContent=(isApk?'⬇️ Cập nhật OTA ':'⬆️ Cập nhật ')+rv;const curLbl='v'+r.current_version+(r.current_build_code?` (Build ${r.current_build_code})`:'');const promptTxt=isApk?`Đã có bản cập nhật code OTA mới (${rv}) trên GitHub (bản hiện tại: ${curLbl}).\n\nTải và thay code trực tiếp bên trong app ngay (KHÔNG cần cài file APK)?`:`Đã có bản cập nhật mới (${rv}) trên GitHub (bản hiện tại: ${curLbl}).\n\nBạn có muốn tải về và tự khởi động lại ngay không?`;if(confirm(promptTxt)){await applyGithubUpdateFlow(btn);return}}else{btn.classList.remove('hasUpdate');const curLbl='v'+(r.current_version||'?')+(r.current_build_code?` · B${r.current_build_code}`:'');btn.textContent=`✅ Đã mới nhất (${curLbl})`;showUxToast(r.message||`Đang ở phiên bản mới nhất (${curLbl})`,'ok',3000);setTimeout(()=>{btn.textContent='🔄 Kiểm tra bản cập nhật'},3500)}}catch(_){showUxToast('Không kết nối được tới máy chủ kiểm tra cập nhật.','err');btn.textContent='🔄 Kiểm tra bản cập nhật'}finally{btn.disabled=false}});
