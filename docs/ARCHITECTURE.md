# Kiến trúc hệ thống OnLuyen Tool v3.0.0 (`docs/ARCHITECTURE.md`)

Tài liệu này mô tả cấu trúc phân tầng, luồng dữ liệu, cơ chế đồng thời và vòng đời chạy của **OnLuyen Tool v3** sau khi tái cấu trúc từ file đơn `v2.0.2` (`18.671` dòng) sang gói Python chuẩn gồm **61 mô-đun `.py`** dưới `onluyen/`.

---

## 1. Mục tiêu thiết kế

1. **Ranh giới mô-đun rõ ràng**: mọi tệp `.py` dưới `onluyen/` đều giữ kích thước `<= 1.337` dòng (ngưỡng trần `1.500`), không import vòng tròn giữa tầng giao diện web, điều phối trình duyệt, Discord và lưu trữ.
2. **Tách biệt tĩnh / mẫu / nghiệp vụ**: HTML (`onluyen/web/templates/`), CSS (`onluyen/web/static/css/`), JavaScript (`onluyen/web/static/js/`) được phục vụ trực tiếp với ETag, nén `gzip` và `asset_manifest.json` có mã băm SHA-256 thay cho khối `_dashboard_page()` 302KB nội tuyến ở `v2.0.2`.
3. **Bền vững & an toàn trạng thái**: ghi cấu hình/trạng thái qua `atomic_write_json` / `atomic_write_text`, dữ liệu xác thực lưu SQLite WAL (`schema_v = 2`), bí mật tách riêng vào `data/secrets.json` (hoặc biến môi trường).
4. **Hiệu năng UI thích ứng phần cứng**: probe GPU đồng bộ trong `<head>` (`fx_probe.js`) tự động bật chế độ `.lite-fx` khi gặp SwiftShader / Microsoft Basic Render Driver / WARP (Windows Sandbox / RDP).

---

## 2. Sơ đồ phân tầng & phụ thuộc (DAG)

```
run.py / auto onluyen 2.0 - Termux.py (shim v2)
        │
        ▼
  onluyen/app.py  ──► AppContext (config, paths, auth_service, registry, update_manager)
   ├──► onluyen/web/server.py (HTTP/1.1 + Keep-Alive + SSE + Gzip)
   │      ├── routes_pages.py   (templates + static assets + CSP)
   │      ├── routes_api.py     (REST JSON RBAC + rate limits + snapshot XLSX)
   │      ├── routes_discord.py (/discord/qa, /discord/create-key, /discord/approve-device, /a/<token>)
   │      └── security.py       (Same-Origin, LAN PIN, Bearer/Cookie, RBAC)
   ├──► onluyen/discord/gateway.py (WebSocket Gateway + 55 Slash Commands)
   │      ├── commands.py       (bảng 55 lệnh `/` + ánh xạ LEGACY_TO_VI)
   │      ├── components.py     (Interaction buttons/embeds & _execute_discord_action)
   │      ├── channels.py       (tự ghép 11 kênh + upsert/chuẩn hóa 1 tin nhắn/mục)
   │      ├── prefix.py         (hàng đợi lệnh `!` bền vững `discord_commands.json`)
   │      └── snapshot.py       (gửi báo cáo tiến độ, Q&A, điểm & file Excel)
   ├──► onluyen/core/account_worker.py (pool worker đa luồng mỗi tài khoản OnLuyen)
   │      ├── browser.py        (Chrome/Edge/Termux Chromium launcher + Win32)
   │      ├── cdp.py            (WebSocket Chrome DevTools Protocol client)
   │      ├── navigation.py     (đăng nhập, chờ bài, vòng lặp làm bài run_assignment)
   │      ├── solvers/          (mcq.py, truefalse.py, essay.py, wrong_answer.py)
   │      ├── selectors.py / selectors_submit.py / question_map.py
   │      ├── listening.py      (trích audio, Gemini / OpenAI / Groq / faster-whisper)
   │      ├── scoring.py        (tính điểm GDPT 2025: TN 0.25đ, Đ/S 0.1–1.0đ, Tự luận)
   │      ├── submit.py         (luồng Kết thúc -> Xác nhận nộp -> lưu ảnh/HTML)
   │      └── recorder.py       (MJPEG AVI writer quay màn hình làm bài)
   ├──► onluyen/auth/users.py (AuthService + RateLimiter + CRUD key/user/device)
   │      ├── db.py             (SQLite schema v2 + migration JSON v1 -> SQLite)
   │      ├── licenses.py       (ONL- HMAC-SHA256, DYN- TOTP 5 phút, VIP keys)
   │      ├── passwords.py      (PBKDF2-HMAC-SHA256 user + Admin PIN + legacy auto-upgrade)
   │      ├── device.py         (fingerprint thiết bị Windows/Linux/Termux)
   │      └── cloud_sync.py     (đồng bộ trạng thái user/license qua Discord thread)
   ├──► onluyen/export/xlsx.py  (xuất Excel OpenXML thuần 2 sheet TK_Tool & TK_OnLuyen)
   ├──► onluyen/update/         (checker.py, installer.py, manifest.py, rollback.py)
   └──► onluyen/config.py + onluyen/utils/* (paths.py, atomic.py, logging_setup.py, net.py, redact.py, qr.py)
```

---

## 3. Cây mô-đun & trách nhiệm chính

| Gói | Tệp tiêu biểu | Trách nhiệm |
|---|---|---|
| `onluyen/utils` | `paths.py`, `atomic.py`, `redact.py`, `logging_setup.py`, `net.py`, `qr.py` | Phân giải đường dẫn Windows/Linux/Termux (`ONLUYEN_HOME` / `ONLUYEN_DATA_DIR`), ghi nguyên tử (temp + fsync + replace), che bí mật (`AIza`, `sk-`, `gsk_`, `Bot ...`, `token=`, `password=`), HTTP/SSL helper, QR SVG LAN. |
| `onluyen/config.py` | `ConfigStore` | Quản lý cấu hình công khai (`data/dashboard_settings.json`), cấu hình bí mật (`data/secrets.json` chmod `0600`) và đọc biến môi trường (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `DISCORD_BOT_TOKEN`, `ONLUYEN_KEY_SIGN_SECRET`, `ONLUYEN_ADMIN_PIN_HASH`, ...). |
| `onluyen/auth` | `db.py`, `passwords.py`, `licenses.py`, `device.py`, `users.py`, `cloud_sync.py` | Quản lý tài khoản Tool, phiên đăng nhập (`sessions`), khóa bản quyền (`ONL-`, `DYN-`, VIP), thiết bị & yêu cầu đổi thiết bị trong SQLite WAL. |
| `onluyen/ai` | `filters.py`, `clients.py`, `web_ai.py`, `whisper_local.py` | Làm sạch đầu ra AI, phát hiện câu từ chối/cụt, gọi Gemini/OpenAI/Groq REST, cầu nối Web AI trên tab trình duyệt, fallback `faster_whisper` cục bộ. |
| `onluyen/core` | `browser.py`, `cdp.py`, `navigation.py`, `account_worker.py`, `scoring.py`, `submit.py`, `listening.py`, `recorder.py`, `question_map.py`, `solvers/*` | Điều khiển trình duyệt qua CDP, ánh xạ danh sách câu hỏi, nhận diện dạng bài & điền đáp án, chấm điểm tạm tính theo quy chế GDPT 2025, treo/bỏ treo có kiểm soát, quay video AVI, nộp bài hai bước. |
| `onluyen/discord` | `commands.py`, `gateway.py`, `channels.py`, `components.py`, `prefix.py`, `snapshot.py` | Kết nối Gateway v10, đăng ký 55 slash commands tiếng Việt, tự ghép 11 kênh thông báo theo danh mục, upsert đúng 1 tin nhắn trạng thái mỗi tài khoản, xử lý nút bấm & hàng đợi lệnh bền vững. |
| `onluyen/web` | `server.py`, `routes_api.py`, `routes_pages.py`, `routes_discord.py`, `security.py`, `static/*`, `templates/*` | HTTP/1.1 multi-threaded server với SSE đẩy state theo thời gian thực (`/api/events`), kiểm tra sức khỏe (`/api/health`), giao diện di động + mini-dashboard (`/widget`, `/widget/pair`), cổng đăng nhập Astra trượt mượt, biểu đồ đường cong u047, thanh dock u459, quản trị key/user/Discord. |
| `onluyen/update` | `manifest.py`, `checker.py`, `installer.py`, `rollback.py` | Kiểm tra `manifest.json` từ xa, kiểm tra `min_python`, `rollout_percent` định danh theo device ID, tải zip & đối chiếu SHA-256 trước khi ghi đè qua `staging/`, lưu snapshot tại `releases/v<ver>/`, tự động blacklist phiên bản lỗi và `--rollback` nếu boot thất bại. |

---

## 4. Vòng đời khởi động & tắt an toàn

1. **Khởi động (`run.py` -> `onluyen/app.py:main`)**:
   - Kiểm tra phiên bản Python (`>= 3.10`), thiết lập `AppPaths`, log có che bí mật, ghi nhận `ONLUYEN_JUST_UPDATED=1` hoặc kích hoạt rollback tự động nếu bản mới cài không vượt qua self-check boot.
   - Tạo `AppContext`: nạp `ConfigStore`, khởi tạo SQLite `AuthService` (tự động migrate JSON cũ nếu có), tạo `AccountRegistry` và `UpdateManager`.
   - Hỗ trợ `--doctor` (chẩn đoán môi trường Windows/Termux, SQLite, trình duyệt, quyền ghi) và `--rollback` trước khi mở server HTTP.
2. **Vận hành**:
   - `DashboardServer` lắng nghe `HOST:PORT` (mặc định `127.0.0.1:8765`, hoặc `0.0.0.0:8765` khi bật LAN/Termux/web-hosted).
   - Nếu có Bot Token (trong `data/secrets.json` hoặc env) và không đặt `ONLUYEN_DISABLE_DISCORD=1`, chạy luồng Gateway Discord và đồng bộ Cloud Sync định kỳ.
   - Luồng worker cho từng tài khoản chỉ chạy khi gọi `/api/start` (đã xác thực session & bản quyền hợp lệ).
3. **Tắt sạch (`Ctrl+C` / SIGTERM / API Shutdown)**:
   - `stop_all_accounts()`, đặt cờ dừng Discord Gateway, lưu điểm & lịch sử câu hỏi mới nhất, đóng HTTP server có timeout.

---

## 5. Kênh cập nhật Web (SSE + Fallback Polling)

- Client đăng ký `EventSource('/api/events?token=...')` (`onluyen/web/static/js/sse.js`).
- `DashboardServer` chỉ phát gói `state` mới khi dữ liệu tài khoản thay đổi hoặc theo nhịp keep-alive, giúp loại bỏ polling 1.5s dày đặc ở chế độ thường.
- Nếu trình duyệt/proxy ngắt SSE (`window._sseConnected = false`), `app.js` tự động fallback sang polling `/api/state` mỗi 1.5s và bỏ qua frame trong lúc đang có `markUiTransition(...)` để không gây giật chuyển tab.

---

## 6. Hệ thống phân tầng `z-index` Giao diện Web & Di động (`tokens.css`)

| Token CSS | Giá trị | Thành phần áp dụng |
|---|---:|---|
| `--z-content` | `10` | Nội dung chính, card thống kê, bảng cuộn ngang `.statsTableWrap` |
| `--z-bottom-nav` | `99990` | Thanh điều hướng dưới cố định trên màn hình `<= 768px` |
| `--z-dock` | `99998` | Thanh điều khiển nổi (`#dock.u459-dock`) |
| `--z-fab` | `100004` | Nút Trợ giúp nổi (`#supportFab`) & nút Cuộn lên đầu (`#backToTopBtn`) |
| `--z-toast` | `100020` | Cụm thông báo nổi (`.ux-toast-stack`, đẩy lên góc trên ở mobile) |
| `--z-modal` | `200000` | Hộp thoại & Bottom Sheet trên di động |
| `--z-popover` | `260000` | Menu/Popover ưu tiên cao nhất phía trên modal |
