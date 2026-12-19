const DEFAULT_API = 'http://127.0.0.1:8765';
const statusBox = document.getElementById('statusBox');
const keyInput = document.getElementById('keyInput');
const msgEl = document.getElementById('msg');

const authStatusBadge = document.getElementById('authStatusBadge');
const authSignedInView = document.getElementById('authSignedInView');
const authGuestView = document.getElementById('authGuestView');
const authUserName = document.getElementById('authUserName');
const authUserEmail = document.getElementById('authUserEmail');
const authLogoutBtn = document.getElementById('authLogoutBtn');
const tabLogin = document.getElementById('tabLogin');
const tabRegister = document.getElementById('tabRegister');
const authEmailWrap = document.getElementById('authEmailWrap');
const authUser = document.getElementById('authUser');
const authEmail = document.getElementById('authEmail');
const authPass = document.getElementById('authPass');
const authSubmitBtn = document.getElementById('authSubmitBtn');
const authGoogleBtn = document.getElementById('authGoogleBtn');
const authMsg = document.getElementById('authMsg');

let authMode = 'login';
let pollTimer = null;

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

function setAuthMode(mode) {
  authMode = mode === 'register' ? 'register' : 'login';
  const isReg = authMode === 'register';
  tabLogin.classList.toggle('active', !isReg);
  tabRegister.classList.toggle('active', isReg);
  authEmailWrap.hidden = !isReg;
  authSubmitBtn.textContent = isReg ? 'Tạo tài khoản' : 'Đăng nhập';
  authMsg.textContent = '';
}

function renderAuth(user) {
  const ok = Boolean(user && user.username);
  authStatusBadge.hidden = !ok;
  authSignedInView.hidden = !ok;
  authGuestView.hidden = ok;
  if (ok) {
    authUserName.textContent = user.username;
    const providerTxt = user.auth_provider === 'google' ? 'Google' : 'Tài khoản thường';
    authUserEmail.textContent = (user.email ? user.email + ' · ' : '') + providerTxt;
  }
}

tabLogin.addEventListener('click', () => setAuthMode('login'));
tabRegister.addEventListener('click', () => setAuthMode('register'));

authSubmitBtn.addEventListener('click', () => {
  const u = authUser.value.trim();
  const p = authPass.value;
  const em = authEmail.value.trim();
  authMsg.textContent = '';
  if (!u || !p) {
    authMsg.textContent = 'Nhập đầy đủ tên tài khoản và mật khẩu.';
    return;
  }
  authSubmitBtn.disabled = true;
  chrome.runtime.sendMessage(
    { type: authMode === 'register' ? 'authRegister' : 'authLogin', username: u, password: p, email: em },
    res => {
      authSubmitBtn.disabled = false;
      if (res && res.ok) {
        authPass.value = '';
        authMsg.textContent = res.message || 'Thành công!';
        renderAuth(res.user);
      } else {
        authMsg.textContent = (res && res.message) || 'Đăng nhập thất bại.';
      }
    }
  );
});

authGoogleBtn.addEventListener('click', () => {
  const ticket = 'w_' + Math.random().toString(36).slice(2) + Date.now().toString(36);
  authGoogleBtn.disabled = true;
  authMsg.textContent = 'Đang mở trang đăng nhập Google…';
  chrome.runtime.sendMessage({ type: 'authGoogleUrl', ticket }, res => {
    if (!res || !res.ok || !res.url) {
      authGoogleBtn.disabled = false;
      authMsg.textContent = (res && res.message) || 'Không tạo được link Google.';
      return;
    }
    chrome.tabs.create({ url: res.url });
    clearInterval(pollTimer);
    let tries = 0;
    pollTimer = setInterval(() => {
      tries += 1;
      if (tries > 90) {
        clearInterval(pollTimer);
        authGoogleBtn.disabled = false;
        return;
      }
      chrome.runtime.sendMessage({ type: 'authGooglePoll', ticket }, pr => {
        if (pr && pr.ready) {
          clearInterval(pollTimer);
          authGoogleBtn.disabled = false;
          authMsg.textContent = 'Đăng nhập Google thành công!';
          renderAuth(pr.user);
        }
      });
    }, 1000);
  });
});

authLogoutBtn.addEventListener('click', () => {
  chrome.runtime.sendMessage({ type: 'authLogout' }, () => {
    renderAuth(null);
    authMsg.textContent = 'Đã đăng xuất.';
  });
});

chrome.storage.local.get({ apiBase: DEFAULT_API, widgetKey: '', authUser: null }, cfg => {
  keyInput.value = cfg.widgetKey || '';
  renderAuth(cfg.authUser);
});

chrome.runtime.sendMessage({ type: 'authStatus' }, res => {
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
