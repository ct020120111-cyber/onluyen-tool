# Bảo mật & Quản lý Bí mật (`docs/SECURITY.md`)

Tài liệu này mô tả mô hình bảo mật của **OnLuyen Tool v3.0.0**, các điểm yếu từ `v2.0.2` đã được khắc phục trong đợt tái cấu trúc này, và các rủi ro tồn đọng cần lưu ý cho quản trị viên.

---

## 1. Bí mật & Phân tách lưu trữ (`data/secrets.json`)

- **Đã gỡ token khỏi mã nguồn**: Hằng số `_DISCORD_BOT_TOKEN_EMBEDDED_B64` trong `v2.0.2` đã được loại bỏ hoàn toàn khỏi toàn bộ repo `v3`. Nếu repository từng được công khai trước bản `v3.0.0`, hãy **đặt lại (Regenerate)** Discord Bot Token trong Discord Developer Portal.
- **Lưu trữ cục bộ an toàn**: Các trường nhạy cảm (`gemini_api_key`, `openai_api_key`, `groq_api_key`, `discord_bot_token`, `discord_webhook_url`, `lan_access_pin`, `admin_pin_hash`, `dynamic_key_secret`, `key_sign_secret`, `vip_keys`) được lưu riêng trong `data/secrets.json` (tự động đặt quyền `0o600` trên POSIX) và luôn hỗ trợ ghi đè qua biến môi trường (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `DISCORD_BOT_TOKEN`, `ONLUYEN_KEY_SIGN_SECRET`, `ONLUYEN_ADMIN_PIN_HASH`, `ONLUYEN_DYNAMIC_KEY_SECRET`).
- **Tự động di trú từ `dashboard_settings.json`**: Ở lần chạy v3 đầu tiên, `ConfigStore` chuyển các khóa bí mật từ `dashboard_settings.json` sang `data/secrets.json` và xóa bản plaintext khỏi tệp cấu hình công khai.

---

## 2. Xác thực mật khẩu, Admin PIN & Khóa bản quyền

### 2.1. Mật khẩu người dùng (`onluyen/auth/passwords.py`)
- Sử dụng **PBKDF2-HMAC-SHA256** với salt ngẫu nhiên 16 byte (`LEGACY_PBKDF2_ITERATIONS = 120_000` tương thích ngược `salt:dk`, và `MODERN_PBKDF2_ITERATIONS = 210_000` định dạng `pbkdf2_sha256$210000$salt$dk`).
- Tự động nâng cấp hash lên 210.000 vòng lặp khi người dùng đăng nhập thành công (`needs_password_rehash`).

### 2.2. Admin PIN (`hash_admin_pin` / `verify_admin_pin`)
- Hỗ trợ xác minh Admin PIN dạng **PBKDF2 có salt** mới VÀ vẫn chấp nhận **SHA-256 legacy không salt** từ bản `v2.0.2` để không làm gián đoạn cấu hình cũ.
- Ngay sau khi Admin xác minh PIN cũ thành công, `AuthService.verify_admin_pin()` tự động nâng cấp `admin_pin_hash` lên định dạng PBKDF2 có salt mới và lưu lại vào `data/secrets.json`.

### 2.3. Rủi ro tồn đọng đã chấp nhận có lộ trình (`KEY_SIGN_SECRET` & `recovery_password`)

| Hạng mục | Trạng thái ở v3.0.0 | Rủi ro tồn đọng | Lộ trình xử lý khuyến nghị (v3.1+) |
|---|---|---|---|
| `KEY_SIGN_SECRET_LEGACY_FALLBACK` (`onluyen/config.py`, `onluyen/auth/licenses.py`) | **Giữ nguyên làm khóa dự phòng** khi kiểm tra chữ ký HMAC-SHA256 cho key `ONL-...` cũ từ v2.0.2. Khóa mới có thể đặt qua `ONLUYEN_KEY_SIGN_SECRET` hoặc `data/secrets.json`. | Do chuỗi legacy từng xuất hiện trong mã nguồn v2.0.2, bất kỳ ai sở hữu mã cũ có thể tạo key `ONL-...` giả nếu server không tắt fallback. | Phát hành key mới theo khóa riêng của từng triển khai trong `secrets.json`; sang v3.1+ bổ sung tùy chọn tắt `allow_legacy_key_fallback = false` sau khi hết hạn chu kỳ key cũ. |
| `recovery_password` trên sheet `TK_Tool` (`onluyen/export/xlsx.py`) | Mặc định giữ nguyên hành vi v2.0.2 (hiển thị mật khẩu khôi phục user non-admin để hỗ trợ khôi phục tài khoản khi admin xuất Excel; tài khoản Admin luôn ẩn `(đã mã hóa bảo mật)`). Đã thêm công tắc cấu hình **`xlsx_mask_recovery_password`** (chuyển sang `true` để che dạng `ab***yz`). | Nếu tệp `.xlsx` xuất ra bị rò rỉ khi `xlsx_mask_recovery_password = false`, kẻ xấu có thể đọc mật khẩu người dùng thông thường. | Khuyến khích Admin bật `xlsx_mask_recovery_password = true` trong cấu hình nếu không cần khôi phục mật khẩu hàng loạt, và bảo mật tệp Excel xuất ra khỏi máy chung. |

---

## 3. Phân quyền API (RBAC), Giới hạn tốc độ & Bảo vệ HTTP

1. **Khóa quyền chặt chẽ (`onluyen/web/security.py`, `routes_api.py`)**:
   - Mọi route trạng thái/điều khiển (`/api/state`, `/api/credentials`, `/api/add-account`, `/api/delete-accounts`, `/api/start`, `/api/stop`, `/api/submit`, `/api/hold`, `/api/record-start`, `/api/questions/*`, v.v.) bắt buộc kiểm tra `require_licensed_user()` (trả HTTP `401` nếu chưa đăng nhập hoặc `403` nếu chưa kích hoạt key / key đã bị Admin xóa).
   - Các route quản trị (`/api/admin/*`, `/api/settings/export`, `/api/discord-standardize`, `/api/discord-automap`, `/api/update/check`, `/api/update/apply`, `/api/export/xlsx`) bắt buộc kiểm tra `require_admin()` (`403` nếu không phải Admin).
2. **Bảo vệ `/api/settings/export`**:
   - Chỉ Admin đã đăng nhập mới truy cập được (`require_admin`).
   - Mặc định **KHÔNG kèm bí mật** (`gemini_api_key`, `openai_api_key`, `groq_api_key`, `discord_bot_token`, `discord_webhook_url`, `lan_access_pin`, `admin_pin_hash`, `account_credentials` mật khẩu được lược bỏ).
   - Muốn xuất kèm bí mật (`?include_secrets=1&pin=...`), Admin bắt buộc phải gửi kèm đúng Admin PIN để xác thực lại (`verify_admin_pin`).
3. **Giới hạn tốc độ chống dò mật khẩu / PIN (`RateLimiter` trong `onluyen/auth/users.py`)**:
   - `POST /api/auth/login` (`login_limiter`): tối đa `10` lần sai trong cửa sổ `300s` -> tạm khóa `180s` (trả `429 Too Many Requests` + header `Retry-After`).
   - `POST /api/verify-access` (`pin_limiter`): tối đa `6` lần sai PIN LAN trong cửa sổ `300s` -> tạm khóa `300s` (`429` + `Retry-After`).
4. **Header HTTP & Origin (`onluyen/web/security.py`)**:
   - Kiểm tra `Same-Origin` (`Origin`/`Referer`) cho mọi `POST` từ trình duyệt.
   - Bật `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy` (`default-src 'self'`, trang tĩnh không inline dùng `strict_script=True` với `script-src 'self'`).
   - Cookie phiên `onluyen_session` đặt cờ `HttpOnly; SameSite=Lax; Path=/`.

---

## 4. Che bí mật trong log (`onluyen/utils/redact.py`)

`redact_message()` tự động che trước khi ghi log hoặc đẩy SSE/Discord:
- Gemini API key (`AIza[0-9A-Za-z_-]{20,}`)
- OpenAI / token prefix (`sk-...`)
- Groq API key (`gsk_[A-Za-z0-9]{16,}`)
- Discord Bot Token (`Bot <token>`)
- URL query / JSON chứa `token=`, `password=`, `api_key=`, `secret=`, `authorization`

---

## 5. Bảo mật quy trình tự cập nhật (`onluyen/update/`)

- Chỉ tải bản cập nhật có `bundle_url` HTTP/HTTPS đi kèm `bundle_sha256` đủ 64 ký tự hex (`validate_manifest`).
- Kiểm tra băm SHA-256 của gói tải về **trước khi** giải nén và ghi đè qua thư mục tạm `staging/`.
- Lưu ảnh chụp bản trước trong `releases/v<old>/`. Nếu phiên bản mới lỗi khi khởi động lại, hệ thống tự phục hồi về bản cũ qua `rollback_to_previous()` và đưa phiên bản lỗi vào danh sách đen `data/bad_versions.json`.
