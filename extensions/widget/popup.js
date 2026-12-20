const DEFAULT_API = 'http://127.0.0.1:8765';
const statusBox = document.getElementById('statusBox');
const keyInput = document.getElementById('keyInput');
const msgEl = document.getElementById('msg');

const extAuthCard = document.getElementById('u062AuthCard');
const extGuestHead = document.getElementById('extAuthGuestHead');
const extGuestStage = document.getElementById('extAuthGuestStage');
const extGoogleWrap = document.getElementById('extGoogleWrap');
const extAuthHi = document.getElementById('extAuthHi');
const extUserAv = document.getElementById('extUserAv');
const extUserWelcome = document.getElementById('extUserWelcome');
const extUserSub = document.getElementById('extUserSub');
const extLogoutBtn = document.getElementById('extLogoutBtn');

const extTabLogin = document.getElementById('extTabLogin');
const extTabRegister = document.getElementById('extTabRegister');
const extLoginPane = document.getElementById('extLoginPane');
const extRegPane = document.getElementById('extRegPane');

const extLoginUserF = document.getElementById('extLoginUserF');
const extLoginPwF = document.getElementById('extLoginPwF');
const extLoginUser = document.getElementById('extLoginUser');
const extLoginPass = document.getElementById('extLoginPass');
const extLoginErr = document.getElementById('extLoginErr');
const extCapsWarn = document.getElementById('extCapsWarn');
const extTogglePw = document.getElementById('extTogglePw');
const extForgotLink = document.getElementById('extForgotLink');
const extForgotHint = document.getElementById('extForgotHint');
const extLoginBtn = document.getElementById('extLoginBtn');

const extRegCard = document.getElementById('extRegCard');
const extRegForm = document.getElementById('extRegForm');
const extRegNextBtn = document.getElementById('extRegNextBtn');
const extRegQs = Array.from(document.querySelectorAll('#extRegCard .u063-q'));
const extRegBars = document.querySelectorAll('#extRegCard .u063-bar i');
const extRegChips = document.querySelector('#extRegCard .u063-chips');
const extRegMeter = document.querySelectorAll('#extRegCard .u063-meter i');
const extRegDone = document.querySelector('#extRegCard .u063-done');
const extRegWho = document.querySelector('#extRegCard .u063-who');

const extGoogleBtn = document.getElementById('extGoogleBtn');
const extGoogleErr = document.getElementById('extGoogleErr');

let extAuthBusy = false;
let extRegPendingDone = false;
let extRegCur = 0;
let extRegVals = {};

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

function renderAuth(user) {
  const ok = Boolean(user && user.username);
  if (extGuestHead) extGuestHead.hidden = ok;
  if (extGuestStage) extGuestStage.hidden = ok;
  if (extGoogleWrap) extGoogleWrap.hidden = ok;
  if (extAuthHi) {
    extAuthHi.hidden = !ok;
    extAuthHi.setAttribute('aria-hidden', String(!ok));
  }
  if (!ok) return;

  if (extUserWelcome) extUserWelcome.textContent = `Xin chào, ${user.name || user.username}`;
  const prov = user.auth_provider === 'google' ? 'Google' : (user.auth_provider === 'hybrid' ? 'Google & Mật khẩu' : 'Tài khoản Widget');
  if (extUserSub) extUserSub.textContent = `${user.email || user.username} · ${prov}`;
  if (extUserAv) {
    extUserAv.textContent = '';
    if (user.picture) {
      const img = document.createElement('img');
      img.src = user.picture;
      img.alt = '';
      img.referrerPolicy = 'no-referrer';
      img.onerror = () => {
        extUserAv.textContent = String(user.name || user.username || 'O').slice(0, 1).toUpperCase();
      };
      extUserAv.appendChild(img);
    } else {
      extUserAv.textContent = String(user.name || user.username || 'O').slice(0, 1).toUpperCase();
    }
  }
}

function setAuthTab(mode) {
  const isReg = mode === 'register';
  extTabLogin?.classList.toggle('is-on', !isReg);
  extTabRegister?.classList.toggle('is-on', isReg);
  extLoginPane?.classList.toggle('is-hidden', isReg);
  extRegPane?.classList.toggle('is-hidden', !isReg);
  extLoginPane?.setAttribute('aria-hidden', String(isReg));
  extRegPane?.setAttribute('aria-hidden', String(!isReg));
  if (extGoogleErr) extGoogleErr.textContent = '';
  if (isReg) {
    setTimeout(() => extRegQs[extRegCur]?.querySelector('input')?.focus({ preventScroll: true }), 120);
  }
}

extTabLogin?.addEventListener('click', () => setAuthTab('login'));
extTabRegister?.addEventListener('click', () => setAuthTab('register'));

extTogglePw?.addEventListener('click', () => {
  const on = extTogglePw.getAttribute('aria-pressed') !== 'true';
  extTogglePw.setAttribute('aria-pressed', String(on));
  extTogglePw.setAttribute('aria-label', on ? 'Ẩn mật khẩu' : 'Hiện mật khẩu');
  if (extLoginPass) extLoginPass.type = on ? 'text' : 'password';
});

extLoginPass?.addEventListener('keyup', e => {
  if (e.getModifierState) extCapsWarn?.classList.toggle('on', e.getModifierState('CapsLock'));
});
extLoginPass?.addEventListener('input', () => {
  extLoginPwF?.classList.remove('bad');
  extLoginPass.removeAttribute('aria-invalid');
});
extLoginUser?.addEventListener('input', () => extLoginUserF?.classList.remove('bad'));

extForgotLink?.addEventListener('click', e => {
  e.preventDefault();
  if (extForgotHint) extForgotHint.hidden = !extForgotHint.hidden;
});

function shakeCard() {
  if (!extAuthCard) return;
  extAuthCard.classList.remove('shake');
  void extAuthCard.offsetWidth;
  extAuthCard.classList.add('shake');
}

extLoginPane?.addEventListener('submit', e => {
  e.preventDefault();
  if (extAuthBusy) return;
  const username = extLoginUser?.value.trim() || '';
  const password = extLoginPass?.value || '';
  if (!username) {
    extLoginUserF?.classList.add('bad');
    if (extLoginErr) extLoginErr.textContent = 'Hãy nhập email hoặc tên tài khoản.';
    extLoginPwF?.classList.add('bad');
    shakeCard();
    return;
  }
  if (!password) {
    extLoginPwF?.classList.add('bad');
    if (extLoginErr) extLoginErr.textContent = 'Hãy nhập mật khẩu.';
    shakeCard();
    return;
  }
  extAuthBusy = true;
  extLoginBtn?.classList.add('busy');
  chrome.runtime.sendMessage({ type: 'EXT_AUTH_LOGIN', username, password }, res => {
    extLoginBtn?.classList.remove('busy');
    if (res && res.ok) {
      extLoginBtn?.classList.add('ok');
      if (extLoginPass) extLoginPass.value = '';
      setTimeout(() => {
        extLoginBtn?.classList.remove('ok');
        extAuthBusy = false;
        renderAuth(res.user);
      }, 650);
      return;
    }
    extAuthBusy = false;
    if (extLoginErr) extLoginErr.textContent = (res && res.error) || 'Sai tài khoản hoặc mật khẩu.';
    extLoginPwF?.classList.add('bad');
    shakeCard();
    extLoginPass?.select();
  });
});

extRegQs.forEach((q, idx) => {
  q.inert = idx !== 0;
  const msg = q.querySelector('.u063-msg');
  if (msg) q.setAttribute('data-hint', msg.textContent || '');
  q.querySelector('input')?.addEventListener('input', () => {
    if (q.classList.contains('bad')) {
      q.classList.remove('bad');
      if (msg) msg.textContent = q.getAttribute('data-hint') || '';
    }
  });
});

function pwScore(v) {
  let s = 0;
  if (v.length >= 6) s++;
  if (/[0-9]/.test(v)) s++;
  if (/[^A-Za-z0-9]/.test(v)) s++;
  if (v.length >= 10) s++;
  return s;
}

document.querySelector('#extRegCard [data-k="pw"]')?.addEventListener('input', e => {
  const s = pwScore(e.target.value);
  const C = ['var(--ux-danger)', 'var(--ux-warn)', '#3D8BFF', 'var(--ux-mint)'];
  extRegMeter.forEach((m, idx) => { m.style.background = idx < s ? C[s - 1] : ''; });
});

function checkRegStep(idx) {
  const v = extRegQs[idx]?.querySelector('input')?.value.trim() || '';
  if (idx === 0 && v.length < 2) return 'Nhập tên tài khoản ít nhất 2 ký tự';
  if (idx === 1 && (!v || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v))) return 'Email chưa đúng định dạng · vd: name@example.com';
  if (idx === 2 && v.length < 4) return `Mật khẩu cần ít nhất 4 ký tự · hiện ${v.length}`;
  return '';
}

function showRegStep(idx) {
  extRegQs.forEach((q, k) => {
    q.classList.toggle('out', k < idx);
    q.classList.toggle('wait', k > idx);
    q.inert = k !== idx;
  });
  extRegCur = idx;
  extRegBars.forEach((b, k) => b.classList.toggle('on', k < idx));
  if (idx < 3) {
    setTimeout(() => extRegQs[idx]?.querySelector('input')?.focus({ preventScroll: true }), 220);
  }
}

function renderRegChips() {
  if (!extRegChips) return;
  extRegChips.innerHTML = '';
  ['name', 'mail', 'pw'].forEach((k, i) => {
    if (!(k in extRegVals) || i >= extRegCur) return;
    const c = document.createElement('button');
    c.type = 'button';
    c.className = 'u063-chip';
    c.innerHTML = '<i aria-hidden="true"><svg viewBox="0 0 10 10"><path d="M2 5.2l2 2 4-4.4"/></svg></i><span></span>';
    c.querySelector('span').textContent = k === 'pw' ? '•'.repeat(Math.min(10, extRegVals[k].length)) : extRegVals[k];
    c.addEventListener('click', () => {
      extRegCard?.classList.remove('is-done');
      extRegDone?.setAttribute('aria-hidden', 'true');
      if (extRegNextBtn) {
        extRegNextBtn.hidden = false;
        extRegNextBtn.querySelector('span').textContent = i === 2 ? 'Đăng ký' : 'Tiếp tục';
      }
      showRegStep(i);
      renderRegChips();
    });
    extRegChips.appendChild(c);
  });
}

function advanceRegStep() {
  if (extRegCur > 2) return;
  const q = extRegQs[extRegCur];
  const msg = q.querySelector('.u063-msg');
  const inp = q.querySelector('input');
  const bad = checkRegStep(extRegCur);
  if (bad) {
    q.classList.remove('bad');
    void q.offsetWidth;
    q.classList.add('bad');
    if (msg) msg.textContent = bad;
    inp?.focus({ preventScroll: true });
    return;
  }
  q.classList.remove('bad');
  if (msg) msg.textContent = q.getAttribute('data-hint') || '';
  extRegVals[inp.getAttribute('data-k')] = inp.value.trim();

  if (extRegCur < 2) {
    showRegStep(extRegCur + 1);
    renderRegChips();
    if (extRegNextBtn) extRegNextBtn.querySelector('span').textContent = extRegCur === 2 ? 'Đăng ký' : 'Tiếp tục';
    return;
  }

  if (extRegNextBtn) extRegNextBtn.disabled = true;
  extRegPendingDone = true;
  chrome.runtime.sendMessage(
    { type: 'EXT_AUTH_REGISTER', username: extRegVals.name, email: extRegVals.mail, password: extRegVals.pw },
    res => {
      if (extRegNextBtn) extRegNextBtn.disabled = false;
      if (!res || !res.ok) {
        extRegPendingDone = false;
        q.classList.add('bad');
        if (msg) msg.textContent = (res && res.error) || 'Không tạo được tài khoản.';
        shakeCard();
        return;
      }
      showRegStep(3);
      renderRegChips();
      extRegCard?.classList.add('is-done');
      extRegDone?.setAttribute('aria-hidden', 'false');
      if (extRegWho) extRegWho.textContent = `Xin chào ${res.user.name}. Đã đăng nhập Widget.`;
      if (extRegNextBtn) extRegNextBtn.hidden = true;
      setTimeout(() => {
        extRegPendingDone = false;
        extRegCard?.classList.remove('is-done');
        if (extRegNextBtn) {
          extRegNextBtn.hidden = false;
          extRegNextBtn.querySelector('span').textContent = 'Tiếp tục';
        }
        extRegVals = {};
        extRegQs.forEach(item => { const i = item.querySelector('input'); if (i) i.value = ''; });
        showRegStep(0);
        renderRegChips();
        setAuthTab('login');
        renderAuth(res.user);
      }, 900);
    }
  );
}

extRegForm?.addEventListener('submit', e => { e.preventDefault(); advanceRegStep(); });
extRegNextBtn?.addEventListener('click', advanceRegStep);

extGoogleBtn?.addEventListener('click', () => {
  if (extGoogleBtn.classList.contains('is-busy')) return;
  if (extGoogleErr) extGoogleErr.textContent = '';
  extGoogleBtn.classList.add('is-busy');
  chrome.runtime.sendMessage({ type: 'EXT_GOOGLE_START' }, res => {
    if (!res || !res.ok || !res.url) {
      extGoogleBtn.classList.remove('is-busy');
      if (extGoogleErr) extGoogleErr.textContent = (res && res.error) || 'Không tạo được liên kết Google.';
      return;
    }
    chrome.tabs.create({ url: res.url }, tab => {
      if (!tab || !tab.id) {
        setTimeout(() => { extGoogleBtn?.classList.remove('is-busy'); }, 15000);
        return;
      }
      let checkTries = 0;
      const watcher = setInterval(() => {
        checkTries += 1;
        if (checkTries > 120 || !extGoogleBtn.classList.contains('is-busy')) {
          clearInterval(watcher);
          extGoogleBtn.classList.remove('is-busy');
          return;
        }
        chrome.storage.local.get({ olwPendingOAuth: null }, st => {
          if (!st || !st.olwPendingOAuth) {
            clearInterval(watcher);
            extGoogleBtn.classList.remove('is-busy');
          }
        });
      }, 1500);
    });
  });
});

extLogoutBtn?.addEventListener('click', () => {
  chrome.runtime.sendMessage({ type: 'EXT_AUTH_LOGOUT' }, () => {
    setAuthTab('login');
    renderAuth(null);
  });
});

chrome.storage?.onChanged?.addListener((changes, area) => {
  if (area === 'local' && changes.olwAuthSession) {
    if (extRegPendingDone || extRegCard?.classList.contains('is-done')) return;
    extGoogleBtn?.classList.remove('is-busy');
    renderAuth(changes.olwAuthSession.newValue || null);
  }
});

chrome.storage.local.get({ apiBase: DEFAULT_API, widgetKey: '' }, cfg => {
  keyInput.value = cfg.widgetKey || '';
});

chrome.runtime.sendMessage({ type: 'EXT_AUTH_STATUS' }, res => {
  if (res) renderAuth(res.authenticated ? res.user : null);
});

function refreshState() {
  chrome.runtime.sendMessage({ type: 'getState', force: true }, data => {
    if (!data || !data.ok) {
      statusBox.textContent = data && data.needPairing
        ? 'Chưa có mã ghép nối. Bấm Ghép nối hoặc dán mã vào ô bên dưới.'
        : (data && data.authError ? 'Mã ghép nối không khớp với Tool.' : `Chưa kết nối được Tool (${(data && data.port) || 8765}).`);
      return;
    }
    const list = data.accounts || [];
    if (!list.length) {
      statusBox.textContent = 'Đã kết nối Tool · chưa có tài khoản nào.';
      return;
    }
    statusBox.innerHTML = list.map(a =>
      `<div class="acc"><b>${esc(a.name)}</b> · ${esc(a.state)} (${Number(a.percent || 0).toFixed(0)}%)</div>`
    ).join('');
  });
}

document.getElementById('saveKeyBtn').addEventListener('click', () => {
  const widgetKey = keyInput.value.trim();
  chrome.storage.local.set({ widgetKey }, () => {
    msgEl.textContent = widgetKey ? 'Đã lưu mã ghép nối!' : 'Đã xóa mã ghép nối.';
    refreshState();
  });
});

document.getElementById('pairBtn').addEventListener('click', () => {
  chrome.storage.local.get({ apiBase: DEFAULT_API }, cfg => {
    const base = String(cfg.apiBase || DEFAULT_API).replace(/\/+$/, '');
    chrome.tabs.create({ url: base + '/widget/pair' });
  });
});

document.getElementById('optBtn').addEventListener('click', () => {
  chrome.runtime.openOptionsPage();
});

refreshState();
