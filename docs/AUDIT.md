# Kiểm toán mã nguồn hiện tại (`v2.0.2`) — `docs/AUDIT.md`

> Đối chiếu trực tiếp trên `legacy/auto onluyen 2.0 - Termux.py` (SHA256: `FABAD6DAB9E386078CB3B9118D8D6977F598C970A2D10122BFCDDB57A1FE4CAF`, 18.671 dòng, 1.766.517 bytes, `TOOL_VERSION = '2.0.2'`).
> Báo cáo tuân thủ nguyên tắc bảo mật: mọi secret/token/hash nhạy cảm chỉ ghi tên biến và vị trí dòng, tuyệt đối không sao chép giá trị thật.

---

## S1. Bản đồ kiến trúc & tài nguyên bên trong file đơn

### 1.1. Các khối lớn theo khoảng dòng

| Khoảng dòng | Kích thước | Vai trò |
|---|---:|---|
| `1–379` | 379L | Boot logger, sys.excepthook, imports stdlib, `_redact_message`, wrappers `print`/`_log_event`, hằng số đường dẫn/URL/secret, `_migrate_storage_layout`, `_DASHBOARD_SETTINGS_DEFAULTS` |
| `381–737` | 357L | Lọc/chuẩn hóa AI & câu hỏi (`_normalize_ai_text`, `_is_refusal_response`, `_clean_ai_answer`, `_clean_rewrite_answer`, `_is_partial_ai_response`, `_looks_like_ai_error`, `_build_ai_prompt`) |
| `739–1025` | 287L | Helper cấu hình, nhận diện mobile, `_stable_host_device_id`, `_get_device_info`, raw Discord webhook POST/PATCH/multipart |
| `1027–3471` | 2.445L | Auth, PBKDF2, SQLite DB (`onluyen_rukya.db`), JSON migration, Cloud sync Discord, License ký số/động/VIP, Session, Pin Admin, trang duyệt key/thiết bị Discord |
| `3473–6033` | 2.561L | Discord Gateway state, tự ghép 11 kênh, upsert/chuẩn hóa tin nhắn Bot, hàng đợi lệnh bền vững (`discord_commands.json`), bảng hành động `_execute_discord_action`, parser lệnh `!`, thu thập snapshot & xuất Excel `.xlsx` 2 sheet |
| `6035–7095` | 1.061L | Chấm điểm GDPT 2025 (`_score_question_entry`, `_compute_account_score`), format Q&A/Stats Discord, **55 Slash Commands** (`_DISCORD_SLASH_COMMANDS`), tương tác nút, Discord Gateway WebSocket client (`_discord_bot_worker`) |
| `7097–7454` | 358L | Lưu JSON (`settings`, `history`, `stats`), GitHub updater (`_check_github_update`, `_apply_github_update`, `_restart_current_process`, `_startup_auto_update`), `_ensure_runtime_ready`, `_local_ipv4_addresses` |
| `7456–8174` | 719L | Client API Gemini/OpenAI, lớp WebSocket `CDP`, tìm Chrome/Edge/Chromium, điều khiển cửa sổ Win32 (`ctypes`), `open_browser` |
| `8177–10445` | 2.269L | Bộ JS DOM injected cho OnLuyen & Web AI (`JS_QUESTION_MAP`, `JS_ANSWERED_MARKER`, `JS_TF_*`, `JS_LOCATE_MCQ`, `JS_AI_*`), solver click/verify, `ask_web_ai`, `ask_ai`, native Windows notify |
| `10447–11404` | 958L | Audio Listening (`listening_transcripts.json`, Gemini audio, OpenAI/Groq Whisper, `faster_whisper` cục bộ), `QuestionLogger`, `wait_for_login`, `wait_for_assignment_forever`, `run_assignment` |
| `11407–12910` | 1.504L | Bộ kiểm thử nội bộ (`run_parse_tests` 38 ca, `run_self_tests` 167 ca với mock HTTP/CDP) |
| `12912–14921` | 2.010L | `AccountSession`, `_MJPEGAVIWriter` quay màn hình AVI/MJPEG, quản lý pool `ACCOUNTS`, `_open_account_browser`, quy trình Kết thúc/Nộp bài (`_submit_account_once`), `_account_worker` |
| `14922–15428` | 507L | Các trang HTML phụ (`/discord/qa`, `/a/<token>`, `/account/<id>/chart`, `/discord/ping-submit`) |
| `15430–17459` | 2.030L | `_dashboard_page()` (302KB HTML+CSS+JS nội tuyến), ảnh hero Base64 (`_ASTRA_HERO_LOGIN_B64`, `_ASTRA_HERO_REGISTER_B64`), Service Worker inline (`DASHBOARD_SERVICE_WORKER`) |
| `17460–18671` | 1.212L | Helper mạng ngoài/Tailscale, `DashboardHandler` (`do_GET`/`do_POST`), `_DashboardHTTPServer`, `main()` |

### 1.2. Thống kê tổng quan & chất lượng mã

- Tổng hàm top-level + method: **217 định nghĩa** (8 lớp: `CDPTransportError`, `CDP`, `QuestionLogger`, `_SelfTestAccount`, `_SubmitTestCDP`, `AccountStopped`, `AccountSession`, `_MJPEGAVIWriter`, `DashboardHandler`, `_DashboardHTTPServer`).
- Hàm/khối phình to nhất vượt ngưỡng 1.500 dòng / 120 dòng:
  - `_dashboard_page` (`L15433–L17446`): **2.014 dòng**
  - `run_self_tests` (`L11676–L12909`): **1.234 dòng**
  - `DashboardHandler` (`L17521–L18595`): **1.075 dòng** (`do_POST` = 738L, `do_GET` = 222L)
  - `run_assignment` (`L10948–L11403`): **456 dòng**
  - `_discord_bot_worker` (`L6823–L7093`): **271 dòng**
  - `_execute_discord_action` (`L5092–L5342`): **251 dòng**
  - `_open_account_browser` (`L13611–L13801`), `AccountSession` (`L12959–L13151`), `_account_worker` (`L14637–L14803`).
- Imports: 100% stdlib ở đầu file (`L1–L45`), kèm import lười cho `winreg` (`L904`, Windows), `ctypes`/`wintypes`/`msvcrt` (`L7884–L8030`, Windows), `io`/`zipfile`/`xml.sax.saxutils` (`L5740–L5742`), `faster_whisper` (`L10578`, tùy chọn bên thứ ba — không bắt buộc khi chạy tool).
- Khối xử lý lỗi: `0` bare `except:`, nhưng có **`103` khối `except Exception: pass`** nuốt lỗi hoàn toàn (`L5..L18655`).
- Lưu ý đồng thời & biến toàn cục mutable: 12 biến trạng thái module dùng `global` (`_DASHBOARD_SETTINGS`, `_ACTIVE_SERVER_PORT`, `_ACTIVE_HTTP_SERVER`, `_CLOUD_SYNC_*`, `_BROWSER_HWND`, `_DETECTED_PUBLIC_BASE_URL`, v.v.) bảo vệ bởi **20 khóa `Lock`/`RLock`/`Event`** và khoảng **37 điểm sinh `threading.Thread(..., daemon=True)`**. Khi tắt (`main()` `L18658–L18666`) đặt `_DISCORD_STOP_EVENT` và gọi `_stop_account` nhưng chưa join timeout từng thread phụ hoặc thu hồi lock tệp hệ thống.

### 1.3. Đường dẫn, tệp dữ liệu, biến môi trường và gọi mạng

- **Thư mục cố định dưới `ROOT`** (`L183–L206`): `data/`, `logs/`, `logs/answers/`, `backups/`, `OnLuyen_Submitted/`, `browser_sessions/`, `OnLuyen_Recordings/`.
- **Biến môi trường đang đọc**: `WEB_MODE`, `PORT` (mặc định `8765`), `HOST` (`127.0.0.1` hoặc `0.0.0.0` khi LAN/Termux/web-hosted), `TERMUX_VERSION`, `ANDROID_ROOT`, `PREFIX`, `USER`/`USERNAME`, `DISPLAY`, `WAYLAND_DISPLAY`, `HEADLESS_BROWSER`, `CHROME_BIN`, `BROWSER_BIN`, `LOCALAPPDATA`, `PROGRAMFILES`, `PROGRAMFILES(X86)`, `ONLUYEN_DISABLE_CLOUD_SYNC`, `ONLUYEN_JUST_UPDATED`, `ONLUYEN_DISABLE_AUTO_UPDATE`. *(Lưu ý: `ONLUYEN_DISABLE_DISCORD` có trong checklist v3 nhưng bản v2.0.2 chưa hỗ trợ biến env này ở `_discord_bot_worker` — cần bổ sung trong v3).*
- **Gọi mạng ra ngoài**:
  - `app.onluyen.vn` (qua CDP Chrome/Edge)
  - `generativelanguage.googleapis.com` (`timeout=45s` text, `180s` audio)
  - `api.openai.com/v1/responses` (`timeout=45s`), `api.groq.com/openai/v1/audio/transcriptions` (`timeout=180s`)
  - `discord.com/api/v10/*` & `gateway.discord.gg:443` (raw WebSocket + REST `timeout=8–15s`)
  - `raw.githubusercontent.com` & `api.github.com` (`timeout=6–15s`)
- **Subprocess / OS**: `subprocess.Popen` khởi chạy trình duyệt & self-restart, `os.execvpe` (POSIX), `taskkill /PID /T /F` (Windows `L13569, L13642, L14352, L14626`), `powershell.exe` native toast (`L10256`), `tailscale status --json` (`L17492`).

---

## S2. Khảo sát giao diện (`_dashboard_page` và các trang phụ)

- **Kích thước `_dashboard_page`** (`L15433–L17446`): **302.591 ký tự** (~2.014 dòng) gồm HTML + CSS + JS inline một khối.
  - CSS: `91.915` ký tự, ~`795` rules, `13` `@keyframes` (`uxPulse`, `u047-p`, `u201-sp`, `u454-sh`, `u021-tw`, `u229-bl`, `uxViewIn`, `pulseFocus`, `u435-draw`, `u435-pb`, `u459-eq`, `u062-no`, `u450-fly`), `73` rule `box-shadow`, `2` rule `backdrop-filter`, `0` rule `transition: all`, **`29` rule phụ thuộc `:hover`**.
  - JS: `158.294` ký tự, `7` `setInterval`, `20` `setTimeout`, `106` `addEventListener`.
  - Ảnh nhúng Base64: `_ASTRA_HERO_LOGIN_B64` (~267KB base64), `_ASTRA_HERO_REGISTER_B64` (~286KB base64).
  - Service Worker inline (`DASHBOARD_SERVICE_WORKER`, `L17458`): 422 ký tự (hiện tối thiểu/rỗng chiến lược offline).
- **Trang HTML phụ tách biệt**: `_mobile_blocked_page` (`L864–L881`), `_discord_create_key_page` (`L3408–L3438`), `_discord_approve_device_page` (`L3441–L3470`), `_discord_qa_page` (`L14922–L14967`), `_public_account_page` (`L15090–L15188`), `_account_chart_page` (`L15191–L15390`), `_discord_ping_submit_page` (`L15393–L15427`).
- **Endpoint frontend gọi** (54 route): `/api/access-info`, `/api/account-names`, `/api/add-account`, `/api/admin/*`, `/api/auth/*`, `/api/clear-log`, `/api/credentials`, `/api/delete-accounts`, `/api/discord*`, `/api/end-*`, `/api/hold*`, `/api/license/*`, `/api/public-link`, `/api/questions/*`, `/api/record-*`, `/api/restart*`, `/api/resume*`, `/api/settings*`, `/api/start`, `/api/state`, `/api/stop*`, `/api/submit-*`, `/api/support`, `/api/update/*`, `/api/verify-access`, `/discord/qa`.
- **Điểm yếu Mobile/Sandbox**: Sidebar `.u040-rail` chưa có bottom nav tối ưu cho `<= 480px`; nhiều modal (`#licenseModal`, `#adminCreateKeyModal`, `#keyDeletedGate`, `#supportBox`) chưa ở dạng bottom sheet; 29 rule `:hover` (nhất là `.u037-hl`, tooltip) cần nhánh cảm ứng `@media (hover: hover)`; ô mật khẩu cần CSS `::-ms-reveal { display: none; }` chống 2 icon mắt trên Edge; `lite-fx` trên Windows Sandbox trước đây bị người dùng ghi nhận trả về `false` ở bản cũ trước khi cập nhật lên phiên bản mới nhất trên máy dev — trong v3 cần thêm `/api/version` + micro-benchmark GPU đáng tin ngay từ `<head>`.

---

## S3. Khảo sát dữ liệu & lược đồ hiện tại

### 3.1. SQLite (`data/onluyen_rukya.db`, WAL + `busy_timeout=10000`, `L1045–L1140`)
Hiện có **7 bảng**, chưa đặt `PRAGMA user_version` (chỉ có cờ `'migrated_json_v1'` trong `kv_meta`):
1. `users` (`username_key` PK, `username`, `password_hash`, `role`, `status`, `created_at`, `created_at_str`, `updated_at`, `last_login_at`, `last_login_at_str`, `device_json`, `license_json`, `meta_json`)
2. `sessions` (`token_hash` PK, `username_key`, `device_id`, `is_admin`, `created_at`, `expires_at`, `last_seen_at`)
3. `licenses` (`license_key` PK, `key_type`, `owner_username_key`, `status`, `permanent`, `duration_seconds`, `activated_at`, `expires_at`, `paused`, `paused_remaining_seconds`, `max_devices`, `revoked`, `revoke_reason`, `updated_at`, `meta_json`)
4. `license_devices` (`id` AUTOINCREMENT PK, `license_key`, `device_id`, `device_name`, `device_os`, `device_summary`, `added_at`, `last_seen_at`, `status`, `UNIQUE(license_key, device_id)`)
5. `key_requests` (`id` PK, `username_key`, `username`, `status`, `issued_key`, `hours`, `created_at`, `updated_at`, `meta_json`)
6. `device_change_requests` (`id` PK, `username_key`, `username`, `license_key`, `status`, `remaining_seconds`, `permanent`, `created_at`, `updated_at`, `meta_json`)
7. `kv_meta` (`k` PK, `v`)

### 3.2. Các tệp JSON & cấu hình (`data/`)
- **Bắt buộc giữ nguyên khi nâng cấp**: `onluyen_rukya.db`, `tool_users.json` (chứa `recovery_password` dạng plaintext phục vụ xuất Excel cho non-admin), `dashboard_settings.json` (chứa thông số AI, credentials OnLuyen, `dynamic_key_secret`, `vip_keys`, `discord_channels`), `.onluyen_device_id`, `onluyen_account_stats.json`, `onluyen_question_history.json`, `discord_state.json`, `discord_commands.json`, `listening_transcripts.json`, các tệp key `.txt` (`api_key.txt`, `openai_api_key.txt`, `groq_api_key.txt`, `model.txt`, `openai_model.txt`, `ai_config.txt`).
- **Cache có thể tái tạo/xóa an toàn**: `_DASHBOARD_HTML_CACHE`, `_ASTRA_ASSET_CACHE`, `logs/`, `OnLuyen_Recordings/` cũ.

---

## S4. Khảo sát bảo mật & danh sách lỗi / rủi ro phát hiện trong code cũ

| Mức độ | Vị trí (`file:dòng`) | Phát hiện thực tế trong code v2.0.2 | Đề xuất xử lý ở v3 |
|---|---|---|---|
| **Nghiêm trọng** | `L240-L242` (`_DISCORD_BOT_TOKEN_EMBEDDED_B64`) | Token Discord Bot được nhúng trực tiếp dạng Base64 trong mã nguồn công khai. | Gỡ bỏ khỏi mã nguồn; chỉ đọc từ `data/secrets.*` hoặc env; nhắc người dùng đổi token Bot mới nếu repo từng public. |
| **Cao** | `L17830-L17856` (`GET /api/settings/export`) | Trả về plaintext `gemini_api_key`, `openai_api_key`, `account_credentials`, `discord_webhook_url`, `lan_access_pin` **không kiểm tra `_current_user()` / Admin**. | Yêu cầu phiên Admin hợp lệ + tách secret khỏi "Xuất JSON thông số" trừ khi chọn rõ ràng. |
| **Cao** | `L17782-L17800`, `L17971-L17981`, `L18128-L18145` | Các route `GET /api/state`, `GET /api/credentials`, `POST /api/delete-accounts`, `POST /api/add-account`, `POST /api/update/*` không kiểm tra `_require_licensed_user()` (trên localhost bất kỳ trang/process nội bộ vượt Origin hoặc cùng mạng LAN khi đã nhập PIN đều gọi được). | Áp dụng `_require_licensed_user()` / CSRF token chuẩn cho mọi route thay đổi trạng thái & đọc credentials. |
| **Cao** | `L217`, `L353-L357` | `KEY_SIGN_SECRET`, `dynamic_key_secret`, `vip_keys` mặc định và `admin_pin_hash` (SHA-256 không salt) hardcoded trong code nguồn. | Dời cấu hình khóa bí mật ra `data/secrets.*` (tạo mới khi cài sạch; giữ migration/tương thích key cũ nếu người dùng yêu cầu). |
| **Trung bình** | `L17891-L17897` (`POST /api/verify-access`) & `POST /api/auth/login` | Không có rate limiting / khóa tạm khi thử sai PIN LAN hoặc mật khẩu liên tục. | Thêm rate-limit & cooldown theo IP/tài khoản (SE7). |
| **Trung bình** | `L64-L90` (`_redact_message`) | Chưa có rule che riêng Groq key (`gsk_...`), chuỗi decoded của bot token nếu lọt ra log ngoài `_ACCOUNT_CONTEXT`, hoặc tham số `password` trong JSON lỗi. | Bổ sung pattern & test fuzz ở `onluyen/utils/redact.py`. |
| **Trung bình** | `L221` vs `Prompt/README` | Số lượng Slash Command thực tế là **55** (`L6384-L6490`), trong khi README ghi 49 và tài liệu cũ ghi 37. | Dùng 55 lệnh thực tế làm chuẩn đối chiếu (D7). |
| **Trung bình** | `L1045-L1050` | SQLite chưa có `PRAGMA user_version` / bảng migration đánh số. | Thêm `schema_version` + backup trước migration ở Giai đoạn 2. |
| **Thấp** | `L1649` / `L1767` | Khi `REGISTRATION_WEBHOOK_URL` rỗng mà cấu hình bot chưa đủ, `_sync_auth_with_cloud` đã vá lỗi `unknown url type`, nhưng vẫn còn 103 khối `except Exception: pass` dễ che giấu lỗi thật. | Thay dần bằng logging có ngữ cảnh (Q3). |
| **Lưu ý nghiệp vụ** | `L5606-L5806` & `L1184` | `tool_users.json` và cột `Mật khẩu (Khôi phục)` trong sheet `TK_Tool` lưu và hiển thị mật khẩu khôi phục dạng đọc được cho user non-admin (theo yêu cầu cũ). | Giữ nguyên hành vi theo ràng buộc `SE4` / `5.6`, ghi rõ trong `docs/SECURITY.md` và hỏi user có muốn giữ hay che bớt ở Cài đặt. |
