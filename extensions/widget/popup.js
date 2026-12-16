const DEFAULT_API = 'http://127.0.0.1:8765';
const statusBox = document.getElementById('statusBox');
const keyInput = document.getElementById('keyInput');
const msgEl = document.getElementById('msg');

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

chrome.storage.local.get({ apiBase: DEFAULT_API, widgetKey: '' }, cfg => {
  keyInput.value = cfg.widgetKey || '';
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
