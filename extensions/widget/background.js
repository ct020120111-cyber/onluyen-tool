importScripts('auth_local.js');

const DEFAULT_API = 'http://127.0.0.1:8765';
const extAuth = createExtensionAuth({
  prefix: 'olwext_',
  ruleId: 9201,
  accountsKey: 'olwAuthAccounts',
  sessionKey: 'olwAuthSession',
  oauthKey: 'olwPendingOAuth'
});
extAuth.ensureDnrRule();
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

chrome.runtime.onInstalled.addListener(() => {
  extAuth.ensureDnrRule();
});
chrome.runtime.onStartup.addListener(() => {
  extAuth.ensureDnrRule();
});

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
  if (msg.type === 'EXT_AUTH_LOGIN') {
    extAuth.login(msg).then(sendResponse).catch(() => sendResponse({ ok: false, error: 'Lỗi đăng nhập.' }));
    return true;
  }
  if (msg.type === 'EXT_AUTH_REGISTER') {
    extAuth.register(msg).then(sendResponse).catch(() => sendResponse({ ok: false, error: 'Lỗi đăng ký.' }));
    return true;
  }
  if (msg.type === 'EXT_GOOGLE_START') {
    extAuth.beginGoogleOAuth().then(sendResponse).catch(() => sendResponse({ ok: false, error: 'Lỗi Google OAuth.' }));
    return true;
  }
  if (msg.type === 'EXT_GOOGLE_FINISH') {
    extAuth.finishGoogleOAuth(msg).then(sendResponse).catch(() => sendResponse({ ok: false, error: 'Lỗi xác thực Google.' }));
    return true;
  }
  if (msg.type === 'EXT_AUTH_STATUS') {
    extAuth.getStatus().then(sendResponse).catch(() => sendResponse({ ok: false, authenticated: false, user: null }));
    return true;
  }
  if (msg.type === 'EXT_AUTH_LOGOUT') {
    extAuth.logout().then(sendResponse).catch(() => sendResponse({ ok: false }));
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
