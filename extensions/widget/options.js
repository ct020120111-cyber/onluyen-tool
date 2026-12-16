const DEFAULT_API = 'http://127.0.0.1:8765';
const apiEl = document.getElementById('apiBase');
const keyEl = document.getElementById('widgetKey');
const allEl = document.getElementById('allowAllSites');
const msgEl = document.getElementById('msg');

chrome.storage.local.get({ apiBase: DEFAULT_API, widgetKey: '', allowAllSites: false }, cfg => {
  apiEl.value = cfg.apiBase || DEFAULT_API;
  keyEl.value = cfg.widgetKey || '';
  allEl.checked = !!cfg.allowAllSites;
});

document.getElementById('saveBtn').addEventListener('click', async () => {
  let rawUrl = apiEl.value.trim() || DEFAULT_API;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch (_) {
    msgEl.textContent = 'Địa chỉ URL không hợp lệ.';
    return;
  }
  if (!['127.0.0.1', 'localhost'].includes(parsed.hostname) || parsed.protocol !== 'http:') {
    msgEl.textContent = 'Chỉ cho phép http://127.0.0.1:<cổng> hoặc http://localhost:<cổng>.';
    return;
  }
  const cleanOrigin = `${parsed.protocol}//${parsed.host}`;
  if (parsed.port && parsed.port !== '8765') {
    try {
      await chrome.permissions.request({ origins: [cleanOrigin + '/*'] });
    } catch (_) {}
  }
  if (allEl.checked) {
    try {
      await chrome.permissions.request({ origins: ['https://*/*', 'http://*/*'] });
    } catch (_) {}
  }
  chrome.storage.local.set({
    apiBase: cleanOrigin,
    widgetKey: keyEl.value.trim(),
    allowAllSites: !!allEl.checked
  }, () => {
    msgEl.textContent = 'Đã lưu cấu hình Widget!';
  });
});
