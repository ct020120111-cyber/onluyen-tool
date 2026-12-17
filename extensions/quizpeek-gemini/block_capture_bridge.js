(() => {
  if (window.__quizPeekBlockBridgeLoaded) return;
  window.__quizPeekBlockBridgeLoaded = true;

  let pendingCount = 0;
  let lastApi = "";
  let flushTimer = null;

  function flushBlocked() {
    flushTimer = null;
    if (pendingCount <= 0) return;
    const count = pendingCount;
    const api = lastApi;
    pendingCount = 0;
    try {
      chrome.runtime.sendMessage({ type: "REPORT_BLOCKED_CAPTURE", count, api }).catch(() => {});
    } catch {}
  }

  document.addEventListener(
    "__qp_media_blocked",
    (evt) => {
      pendingCount += 1;
      lastApi = String(evt?.detail?.api || "");
      if (!flushTimer) {
        flushTimer = setTimeout(flushBlocked, 250);
      }
    },
    true
  );
})();
