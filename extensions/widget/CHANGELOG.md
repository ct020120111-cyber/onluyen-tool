# Changelog — OnLuyen Studio Widget

## [1.1.0] - 2026-12-16
### Security
- Switched Shadow DOM from `mode: 'open'` to `mode: 'closed'` so page scripts cannot inspect `shadowRoot` or forge clicks.
- Required `event.isTrusted === true` and a two-step 3-second arming confirmation (`Nộp bài` -> `Xác nhận nộp (3s)`) before calling `/api/widget/submit`.
- Scoped `content_scripts` strictly to `app.onluyen.vn`, `*.onluyen.vn`, `127.0.0.1:8765`, and `localhost:8765`; moved broader permissions to `optional_host_permissions` and removed `tabs` permission completely.
- Replaced static hardcoded `onluyen-widget` secret with user-paired random secret stored in `chrome.storage.local` via popup / `/widget/pair`.

### Reliability & UX
- Switched state broadcasting to port connections (`chrome.runtime.connect`) filtered by state hash diff and active visible tabs, backed by `chrome.alarms` keepalive when MV3 service worker suspends.
- Adaptive polling backoff (2s active, 12s idle, exponential network backoff up to 15s, paused when tab hidden).
- Added draggable viewport-clamped floating header with persisted position/collapse state, `prefers-reduced-motion` support, `aria-live`, popup UI, Options page, and 16/32/48/128 icons.
