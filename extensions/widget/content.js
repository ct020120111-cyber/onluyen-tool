(() => {
  if (window.top !== window.self) return;
  if (document.getElementById('onluyen-widget-host')) return;

  const host = document.createElement('div');
  host.id = 'onluyen-widget-host';
  const shadow = host.attachShadow({ mode: 'closed' });

  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      .card {
        position: fixed; right: 16px; bottom: 16px; width: 310px; z-index: 2147483646;
        background: #111c33; color: #e2e8f0; border: 1px solid #2b3d63; border-radius: 16px;
        box-shadow: 0 14px 36px rgba(0,0,0,.42); font: 12.5px/1.45 Segoe UI, system-ui, sans-serif;
        overflow: hidden; user-select: none;
      }
      @media (prefers-reduced-motion: reduce) {
        .card, .submit, .bar i { transition: none !important; animation: none !important; }
      }
      .head { display: flex; align-items: center; gap: 8px; padding: 9px 11px; background: #152340; cursor: grab; }
      .head:active { cursor: grabbing; }
      .dot { width: 8px; height: 8px; border-radius: 50%; background: #22c55e; box-shadow: 0 0 0 3px rgba(34,197,94,.18); }
      .dot.off { background: #ef4444; box-shadow: 0 0 0 3px rgba(239,68,68,.18); }
      .title { font-weight: 700; font-size: 12px; letter-spacing: .2px; flex: 1; }
      .count { color: #93a4c3; font-size: 11px; }
      .toggleBtn { border: 0; background: transparent; color: #93a4c3; font-size: 13px; cursor: pointer; padding: 2px 6px; border-radius: 6px; }
      .body { padding: 9px 11px 11px; max-height: 330px; overflow: auto; }
      .body.hidden { display: none; }
      .row { padding: 7px 0; border-top: 1px solid #1e2d4d; }
      .row:first-child { border-top: 0; }
      .rowHead { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
      .name { font-weight: 600; color: #fff; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .state { font-size: 10px; padding: 1px 6px; border-radius: 999px; background: #1e3a5f; color: #93c5fd; white-space: nowrap; }
      .state.ready { background: #3b2f14; color: #fbbf24; }
      .state.run { background: #14351f; color: #4ade80; }
      .bar { height: 6px; background: #1e293b; border-radius: 4px; overflow: hidden; }
      .bar i { display: block; height: 100%; background: linear-gradient(90deg, #3158c8, #22d3ee); transition: width .25s ease; }
      .meta { display: flex; justify-content: space-between; color: #93a4c3; font-size: 10.5px; margin-top: 3px; }
      .submit {
        margin-top: 6px; width: 100%; border: 0; border-radius: 8px; padding: 7px 9px;
        background: #3158c8; color: #fff; font-weight: 700; font-size: 11.5px; cursor: pointer;
      }
      .submit.armed { background: #dc2626; }
      .submit:disabled { opacity: .5; cursor: default; }
      .empty { color: #93a4c3; text-align: center; padding: 10px 0; font-size: 11.5px; }
      .msg { color: #fbbf24; font-size: 10.5px; min-height: 14px; padding-top: 4px; }
      .offline { color: #f87171; }
    </style>
    <div class="card" id="card">
      <div class="head" id="head">
        <span class="dot off" id="dot"></span>
        <span class="title">OnLuyen Studio</span>
        <span class="count" id="count">0</span>
        <button type="button" class="toggleBtn" id="toggleBtn" aria-label="Thu gọn/Mở rộng">▾</button>
      </div>
      <div class="body" id="body">
        <div class="empty">Đang kết nối tool…</div>
        <div class="msg" id="msg" aria-live="polite"></div>
      </div>
    </div>`;

  document.documentElement.appendChild(host);

  const card = shadow.getElementById('card');
  const head = shadow.getElementById('head');
  const body = shadow.getElementById('body');
  const count = shadow.getElementById('count');
  const dot = shadow.getElementById('dot');
  const chev = shadow.getElementById('toggleBtn');

  let collapsed = false;
  let lastData = null;
  let port = null;
  const armedUntil = new Map();

  const labels = {
    starting: 'Đang khởi động', running: 'Đang làm', ready_to_end: 'Chờ kết thúc',
    ready_to_submit: 'Chờ nộp', submission_unconfirmed: 'Chưa xác nhận',
    needs_attention: 'Cần kiểm tra', stopping: 'Đang dừng'
  };
  const activeStates = new Set(Object.keys(labels));

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[ch]));
  }

  function applyPos(left, top) {
    if (typeof left === 'number' && typeof top === 'number') {
      const maxX = Math.max(8, window.innerWidth - card.offsetWidth - 8);
      const maxY = Math.max(8, window.innerHeight - card.offsetHeight - 8);
      card.style.left = Math.min(maxX, Math.max(8, left)) + 'px';
      card.style.top = Math.min(maxY, Math.max(8, top)) + 'px';
      card.style.right = 'auto';
      card.style.bottom = 'auto';
    }
  }

  chrome.storage.local.get({ widgetCollapsed: false, widgetPos: null }, res => {
    collapsed = !!res.widgetCollapsed;
    body.classList.toggle('hidden', collapsed);
    chev.textContent = collapsed ? '▸' : '▾';
    if (res.widgetPos) applyPos(res.widgetPos.x, res.widgetPos.y);
  });

  chev.addEventListener('click', event => {
    if (!event.isTrusted) return;
    event.stopPropagation();
    collapsed = !collapsed;
    body.classList.toggle('hidden', collapsed);
    chev.textContent = collapsed ? '▸' : '▾';
    chrome.storage.local.set({ widgetCollapsed: collapsed });
  });

  let drag = null;
  head.addEventListener('pointerdown', e => {
    if (!e.isTrusted || e.target === chev) return;
    const rect = card.getBoundingClientRect();
    drag = { ox: e.clientX - rect.left, oy: e.clientY - rect.top };
    head.setPointerCapture(e.pointerId);
  });
  head.addEventListener('pointermove', e => {
    if (!drag) return;
    applyPos(e.clientX - drag.ox, e.clientY - drag.oy);
  });
  head.addEventListener('pointerup', () => {
    if (!drag) return;
    drag = null;
    const rect = card.getBoundingClientRect();
    chrome.storage.local.set({ widgetPos: { x: Math.round(rect.left), y: Math.round(rect.top) } });
  });

  function render(data) {
    lastData = data;
    const accounts = (data && data.accounts) || [];
    const active = accounts.filter(a => activeStates.has(a.state));
    dot.classList.toggle('off', !(data && data.ok));
    count.textContent = active.length ? active.length + ' đang làm' : 'trống';
    if (data && data.needPairing) {
      body.innerHTML = '<div class="empty offline">Chưa ghép nối Extension. Bấm icon Extension ở thanh công cụ để nhập mã.</div><div class="msg" id="msg" aria-live="polite"></div>';
      return;
    }
    if (data && data.authError) {
      body.innerHTML = '<div class="empty offline">Mã ghép nối không hợp lệ. Vui lòng ghép nối lại trong popup.</div><div class="msg" id="msg" aria-live="polite"></div>';
      return;
    }
    if (!data || !data.ok) {
      const p = (data && data.port) || 8765;
      body.innerHTML = `<div class="empty offline">Không kết nối được tool (${p}).</div><div class="msg" id="msg" aria-live="polite"></div>`;
      return;
    }
    if (!active.length) {
      body.innerHTML = '<div class="empty">Chưa có tài khoản đang làm bài.</div><div class="msg" id="msg" aria-live="polite"></div>';
      return;
    }
    const now = Date.now();
    body.innerHTML = active.map(a => {
      const percent = Math.max(0, Math.min(100, Number(a.percent) || 0));
      const ready = !!a.can_submit;
      const stateClass = ready ? 'ready' : (a.state === 'running' ? 'run' : '');
      const armed = (armedUntil.get(String(a.id)) || 0) > now;
      return `<div class="row">
        <div class="rowHead">
          <span class="name" title="${esc(a.name)}">${esc(a.name)}</span>
          <span class="state ${stateClass}">${esc(labels[a.state] || a.state)}</span>
        </div>
        <div class="bar"><i style="width:${percent}%"></i></div>
        <div class="meta"><span>${a.completed || 0}/${a.total || 0} câu</span><span>${percent.toFixed(0)}%</span></div>
        ${ready ? `<button type="button" class="submit ${armed ? 'armed' : ''}" data-submit="${esc(a.id)}">${armed ? 'Xác nhận nộp (3s)' : 'Nộp bài'}</button>` : ''}
      </div>`;
    }).join('') + '<div class="msg" id="msg" aria-live="polite"></div>';
  }

  shadow.addEventListener('click', event => {
    if (!event.isTrusted) return;
    const button = event.target.closest('button[data-submit]');
    if (!button) return;
    const id = String(button.getAttribute('data-submit') || '');
    const now = Date.now();
    if ((armedUntil.get(id) || 0) <= now) {
      armedUntil.set(id, now + 3000);
      button.classList.add('armed');
      button.textContent = 'Xác nhận nộp (3s)';
      setTimeout(() => {
        if ((armedUntil.get(id) || 0) <= Date.now() && lastData) render(lastData);
      }, 3100);
      return;
    }
    armedUntil.delete(id);
    button.disabled = true;
    button.textContent = 'Đang nộp…';
    chrome.runtime.sendMessage({ type: 'submit', id }, response => {
      const box = shadow.getElementById('msg');
      if (box) box.textContent = (response && response.message) || 'Đã gửi lệnh nộp.';
      button.disabled = false;
      button.textContent = 'Nộp bài';
    });
  });

  function connectPort() {
    try {
      port = chrome.runtime.connect({ name: 'ol-widget' });
      port.onMessage.addListener(msg => {
        if (msg && msg.type === 'state') render(msg.data);
      });
      port.onDisconnect.addListener(() => {
        port = null;
        if (!document.hidden) setTimeout(connectPort, 2000);
      });
    } catch (_) {
      port = null;
    }
  }

  connectPort();
  setInterval(() => {
    if (document.hidden) return;
    if (!port) connectPort();
    if (port) {
      try { port.postMessage({ type: 'tick' }); } catch (_) {}
    }
  }, 2000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      if (!port) connectPort();
      try { port?.postMessage({ type: 'tick', force: true }); } catch (_) {}
    }
  });
})();
