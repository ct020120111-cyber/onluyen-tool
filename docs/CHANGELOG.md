# Nhật ký thay đổi (`CHANGELOG.md`)

## [3.0.0] - 2026-12-15 (`refactor/v3`)

### Kiến trúc & Khởi chạy
- Tách tệp đơn `v2.0.2` (`18.671` dòng) thành gói mô-đun chuẩn `onluyen/` gồm **61 tệp `.py`** thuộc 8 lớp (`utils`, `config`, `auth`, `ai`, `core`, `discord`, `export`, `update`, `web`); không tệp `.py` nào vượt quá `1.337` dòng.
- Thêm điểm vào mới `run.py`, launcher `start.bat` (Windows), `install.sh` + `start.sh` (Linux/Termux), cùng tùy chọn `--doctor`, `--check-update`, `--rollback`.
- Giữ tệp cầu nối `auto onluyen 2.0 - Termux.py` (>10.000 ký tự, có `def main(`, `TOOL_VERSION = "3.0.0"`) tương thích tuyệt đối với trình kiểm tra của bộ cập nhật `v2.0.2`.

### Giao diện Web, Di động & Windows Sandbox
- Tách toàn bộ HTML/CSS/JS/ảnh hero Base64 (302KB ở v2) sang `onluyen/web/templates/` và `onluyen/web/static/` với `ETag`, nén `gzip`, cache thông minh và kênh đẩy thời gian thực **SSE `/api/events`**.
- Thêm engine dò GPU đồng bộ trong `<head>` (`fx_probe.js`): tự kích hoạt `.lite-fx` khi chạy dưới SwiftShader / Microsoft Basic Render Driver / WARP (Windows Sandbox). Trên kiểm thử `--disable-gpu`, đạt **58.5–62.8 FPS** với **0 khung hình >50ms** ở cả Chrome và Edge trên toàn bộ 9 tương tác đo.
- Hỗ trợ chọn chế độ hiệu ứng (`Tự động / Đầy đủ / Nhẹ / 30 FPS / Tắt`), sửa giao diện Edge ẩn mắt kép `::-ms-reveal`, bottom-sheet trên màn hình hẹp `<= 560px`, hoàn toàn không tràn ngang (`0px` overflow từ `360px` đến `1280px`).

### Bảo mật & Phân quyền
- Gỡ hoàn toàn Discord Bot Token nhúng sẵn khỏi mã nguồn; tách bí mật vào `data/secrets.json` (`0o600`) và biến môi trường.
- Nâng cấp Admin PIN lên **PBKDF2 có salt** (vẫn chấp nhận hash SHA-256 cũ từ v2.0.2 và tự động nâng cấp ngay lần xác minh thành công); mật khẩu user tự động rehash lên `210.000` vòng PBKDF2.
- Áp dụng RBAC (`require_licensed_user` / `require_admin`), chặn xuất bí mật mặc định tại `/api/settings/export` (cần Admin + xác nhận lại PIN nếu kèm bí mật), bổ sung `RateLimiter` cho `/api/auth/login` và `/api/verify-access`, bổ sung công tắc che cột `recovery_password` trên sheet `TK_Tool` (`xlsx_mask_recovery_password`).
- Bổ sung nhận diện che key Groq (`gsk_...`) trong `redact_message()`.

### Cập nhật an toàn & Đóng gói
- Thay cơ chế ghi đè trực tiếp không kiểm tra bằng `UpdateManager`: kiểm tra `manifest.json`, `min_python`, `rollout_percent` theo `device_id`, đối chiếu SHA-256, staging atomic, lưu snapshot `releases/` và tự động `--rollback` + blacklist phiên bản lỗi (`data/bad_versions.json`).
- Bổ sung `tools/build_assets.py` (tạo `asset_manifest.json`) và `tools/build_release.py` (đóng gói zip + `SHA256SUMS.txt` + SBOM).

---

## [2.0.2] - Baseline trên nhánh `main` (tag `v2.0.2`)
- Phiên bản monolithic 1 tệp `auto onluyen 2.0 - Termux.py` (18.671 dòng), SQLite + Discord Gateway + 55 lệnh `/` tiếng Việt + chấm điểm GDPT 2025 + UI Astra/Lucian.
