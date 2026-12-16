/* Live Server-Sent Events (/api/events) with transition deferral and polling fallback */
(function () {
  window._sseConnected = false;
  var source = null;
  var retryMs = 1500;
  var retryTimer = 0;

  function canConnect() {
    if (document.body.classList.contains('auth-locked')) return false;
    if (!window.currentUserSession) return false;
    return typeof EventSource !== 'undefined';
  }

  function applyIncomingState(payload) {
    if (!payload || !Array.isArray(payload.accounts)) return;
    window._sharedStateData = payload;
    window._sharedStateAt = performance.now();
    if (document.hidden) return;
    if (performance.now() < (window._uxTransitionUntil || 0)) {
      clearTimeout(window._sseDeferTimer);
      var wait = Math.max(40, (window._uxTransitionUntil || 0) - performance.now() + 16);
      window._sseDeferTimer = setTimeout(function () {
        applyIncomingState(window._sharedStateData);
      }, wait);
      return;
    }
    if (typeof window.refresh === 'function') window.refresh();
    if (typeof window.refreshOperations === 'function') window.refreshOperations();
    if (typeof window.workflowRefresh === 'function') window.workflowRefresh();
  }

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && window._sharedStateData) {
      applyIncomingState(window._sharedStateData);
    }
  });

  window.connectDashboardSSE = function () {
    if (source || !canConnect()) return;
    try {
      var token = '';
      try {
        token = localStorage.getItem('onluyen.dashboard.auth_token') || '';
      } catch (_) {}
      var url = '/api/events' + (token ? '?token=' + encodeURIComponent(token) : '');
      source = new EventSource(url);
      source.addEventListener('open', function () {
        window._sseConnected = true;
        retryMs = 1500;
      });
      source.addEventListener('state', function (ev) {
        try {
          applyIncomingState(JSON.parse(ev.data));
        } catch (_) {}
      });
      source.addEventListener('error', function () {
        window._sseConnected = false;
        if (source) {
          source.close();
          source = null;
        }
        clearTimeout(retryTimer);
        if (canConnect()) {
          retryTimer = setTimeout(window.connectDashboardSSE, retryMs);
          retryMs = Math.min(15000, Math.round(retryMs * 1.6));
        }
      });
    } catch (_) {
      window._sseConnected = false;
      source = null;
    }
  };

  window.disconnectDashboardSSE = function () {
    window._sseConnected = false;
    clearTimeout(retryTimer);
    if (source) {
      source.close();
      source = null;
    }
  };

  window.addEventListener('DOMContentLoaded', function () {
    setTimeout(window.connectDashboardSSE, 900);
  });
})();
