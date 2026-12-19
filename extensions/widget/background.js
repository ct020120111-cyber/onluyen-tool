const DEFAULT_API = 'http://127.0.0.1:8765';
const ACTIVE_STATES = new Set([
  'starting', 'running', 'ready_to_end', 'ready_to_submit',
  'submission_unconfirmed', 'needs_attention', 'stopping'
]);

const ports = new Set();
let latest = { ok: false, offline: true, port: 8765, accounts: [], updated: '' };
let lastHash = '';
let backoffMs = 2000;
let nextAllowedAt = 0;

function extractPort(apiUrl) {
  try {
    const u = new URL(apiUrl || DEFAULT_API);
    return Number(u.port) || 8765;
  } catch (_) {
    return 8765;
  }
}

async function getConfig() {
  const res = await chrome.storage.local.get({ apiBase: DEFAULT_API, widgetKey: '', authToken: '', authUser: null });
  return {
    apiBase: String(res.apiBase || DEFAULT_API).replace(/\/+$/, ''),
    widgetKey: String(res.widgetKey || '').trim(),
    authToken: String(res.authToken || '').trim(),
    authUser: res.authUser || null
  };
}

function broadcastIfChanged(force = false) {
  const sig = JSON.stringify(latest);
  if (!force && sig === lastHash) return;
  lastHash = sig;
  for (const p of ports) {
    try {
      p.postMessage({ type: 'state', data: latest });
    } catch (_) {
      ports.delete(p);
    }
  }
}

async function poll(force = false) {
  const now = Date.now();
  if (!force && now < nextAllowedAt) return latest;
  const cfg = await getConfig();
  const portNum = extractPort(cfg.apiBase);
  if (!cfg.widgetKey) {
    latest = { ok: false, needPairing: true, port: portNum, accounts: [], updated: '' };
    broadcastIfChanged(force);
    return latest;
  }
  try {
    const controller = new AbortController();
    const t = setTimeout(() => controller.abort(), 3500);
    const resp = await fetch(cfg.apiBase + '/api/widget/state', {
      headers: { 'X-Widget-Key': cfg.widgetKey },
      cache: 'no-store',
      signal: controller.signal
    });
    clearTimeout(t);
    if (!resp.ok) {
      latest = {
        ok: false,
        offline: resp.status !== 403,
        authError: resp.status === 403,
        port: portNum,
        accounts: [],
        updated: ''
      };
      backoffMs = Math.min(15000, backoffMs * 2);
      nextAllowedAt = Date.now() + backoffMs;
    } else {
      const json = await resp.json();
      latest = { ...json, port: portNum };
      const hasActive = (latest.accounts || []).some(a => ACTIVE_STATES.has(a.state));
      backoffMs = hasActive ? 2000 : 12000;
      nextAllowedAt = Date.now() + backoffMs;
    }
  } catch (_) {
    latest = { ok: false, offline: true, port: portNum, accounts: [], updated: '' };
    backoffMs = Math.min(15000, backoffMs * 2);
    nextAllowedAt = Date.now() + backoffMs;
  }
  broadcastIfChanged(force);
  return latest;
}

async function submitAccount(id) {
  const cfg = await getConfig();
  if (!cfg.widgetKey) return { ok: false, message: 'Chưa ghép nối Extension với Tool.' };
  try {
    const resp = await fetch(cfg.apiBase + '/api/widget/submit', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Widget-Key': cfg.widgetKey
      },
      body: JSON.stringify({ id: Number(id) })
    });
    const data = await resp.json();
    poll(true).catch(() => {});
    return data;
  } catch (_) {
    return { ok: false, message: `Không kết nối được tool (${extractPort(cfg.apiBase)}).` };
  }
}

async function handlePasswordAuth(kind, msg) {
  const cfg = await getConfig();
  const path = kind === 'authRegister' ? '/api/auth/register' : '/api/auth/login';
  try {
    const body = { username: String(msg.username || ''), password: String(msg.password || '') };
    if (kind === 'authRegister' && msg.email) body.email = String(msg.email || '');
    const resp = await fetch(cfg.apiBase + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const data = await resp.json();
    if (!data || !data.ok) return { ok: false, message: (data && data.message) || 'Xác thực thất bại.' };
    const tok = data.token || (data.user && data.user.token) || '';
    const user = data.user || null;
    await chrome.storage.local.set({ authToken: tok, authUser: user });
    return { ok: true, message: data.message || 'Thành công.', token: tok, user };
  } catch (_) {
    return { ok: false, message: `Không kết nối được OnLuyen Tool (${extractPort(cfg.apiBase)}).` };
  }
}

async function handleGoogleUrl(ticket) {
  const cfg = await getConfig();
  try {
    const resp = await fetch(`${cfg.apiBase}/api/auth/google/url?source=widget&ticket=${encodeURIComponent(ticket)}`, { cache: 'no-store' });
    return await resp.json();
  } catch (_) {
    return { ok: false, message: `Hãy mở OnLuyen Tool (${extractPort(cfg.apiBase)}) trước khi đăng nhập Google.` };
  }
}

async function handleGooglePoll(ticket) {
  const cfg = await getConfig();
  try {
    const resp = await fetch(`${cfg.apiBase}/api/auth/google/poll?ticket=${encodeURIComponent(ticket)}`, { cache: 'no-store' });
    const data = await resp.json();
    if (data && data.ready && data.token) {
      await chrome.storage.local.set({ authToken: data.token, authUser: data.user || null });
    }
    return data;
  } catch (_) {
    return { ok: false, ready: false };
  }
}

async function handleAuthStatus() {
  const cfg = await getConfig();
  if (!cfg.authToken) return { ok: true, authenticated: false, user: null };
  try {
    const resp = await fetch(`${cfg.apiBase}/api/auth/me`, {
      headers: { Authorization: 'Bearer ' + cfg.authToken },
      cache: 'no-store'
    });
    const data = await resp.json();
    if (data && data.authenticated && data.user) {
      await chrome.storage.local.set({ authUser: data.user });
      return { ok: true, authenticated: true, user: data.user };
    }
    if (data && data.authenticated === false) {
      await chrome.storage.local.set({ authToken: '', authUser: null });
      return { ok: true, authenticated: false, user: null };
    }
  } catch (_) {}
  return { ok: true, authenticated: Boolean(cfg.authToken && cfg.authUser), user: cfg.authUser, offline: true };
}

async function handleAuthLogout() {
  const cfg = await getConfig();
  if (cfg.authToken) {
    try {
      await fetch(`${cfg.apiBase}/api/auth/logout`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + cfg.authToken },
        body: '{}'
      });
    } catch (_) {}
  }
  await chrome.storage.local.set({ authToken: '', authUser: null });
  return { ok: true };
}

chrome.runtime.onConnect.addListener(port => {
  if (port.name !== 'ol-widget') return;
  ports.add(port);
  port.onMessage.addListener(msg => {
    if (msg && msg.type === 'tick') {
      poll(!!msg.force).catch(() => {});
    } else if (msg && msg.type === 'getState') {
      port.postMessage({ type: 'state', data: latest });
    }
  });
  port.onDisconnect.addListener(() => ports.delete(port));
  poll(false).then(data => {
    try {
      port.postMessage({ type: 'state', data });
    } catch (_) {}
  }).catch(() => {});
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return false;
  if (msg.type === 'getState') {
    poll(!!msg.force).then(sendResponse).catch(() => sendResponse(latest));
    return true;
  }
  if (msg.type === 'submit') {
    submitAccount(msg.id).then(sendResponse).catch(() => sendResponse({ ok: false, message: 'Lỗi gửi lệnh nộp.' }));
    return true;
  }
  if (msg.type === 'authLogin' || msg.type === 'authRegister') {
    handlePasswordAuth(msg.type, msg).then(sendResponse);
    return true;
  }
  if (msg.type === 'authGoogleUrl') {
    handleGoogleUrl(msg.ticket).then(sendResponse);
    return true;
  }
  if (msg.type === 'authGooglePoll') {
    handleGooglePoll(msg.ticket).then(sendResponse);
    return true;
  }
  if (msg.type === 'authStatus') {
    handleAuthStatus().then(sendResponse);
    return true;
  }
  if (msg.type === 'authLogout') {
    handleAuthLogout().then(sendResponse);
    return true;
  }
  return false;
});

chrome.alarms.create('ol_widget_keepalive', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm && alarm.name === 'ol_widget_keepalive') {
    poll(true).catch(() => {});
  }
});

poll(true).catch(() => {});
