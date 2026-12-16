# Sổ tay Vận hành & Khắc phục sự cố (`docs/RUNBOOK.md`)

---

## 1. Yêu cầu môi trường

- **Python**: `>= 3.10` (đã xác nhận hoạt động trên Python `3.15.2` Windows và Python `3.11+`/`3.12+` trên Linux/Termux).
- **Thư viện Python**: `segno==1.6.6` (`requirements.txt` — chỉ 1 gói nhẹ phục vụ vẽ mã QR LAN SVG thuần).
- **Trình duyệt tự động (tùy chọn nhưng cần khi chạy auto làm bài)**: Google Chrome hoặc Microsoft Edge trên Windows; `chromium` / `google-chrome` trên Linux/Termux.

---

## 2. Cài đặt & Khởi chạy theo hệ điều hành

### 2.1. Windows
Cách nhanh nhất (không cần thao tác thủ công):
- Chạy đúp **`start.bat`** (tự tạo `.venv` nếu chưa có, cài `requirements.txt`, build `asset_manifest.json` nếu thiếu và chạy `python run.py`).

Hoặc qua PowerShell:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\build_assets.py
.\.venv\Scripts\python.exe run.py
```

### 2.2. Linux & Android Termux
Cài đặt tự động:
```bash
bash install.sh
bash start.sh
```
Lưu ý riêng cho **Termux**:
- `install.sh` kiểm tra Python `>= 3.10`; nếu thiếu `chromium`, bạn có thể cài qua repo X11:
  ```bash
  pkg install -y x11-repo && pkg install -y chromium
  ```
- Nếu thiết bị Termux không cài Chromium, **Dashboard Web + Bot Discord + truy cập LAN/PWA vẫn chạy bình thường** (`100%`), nút *Bắt đầu* tự động hiển thị trạng thái hướng dẫn cài Chromium thay vì crash tiến trình.

---

## 3. Các cờ dòng lệnh & biến môi trường hữu ích

| Lệnh / Biến | Tác dụng |
|---|---|
| `python run.py --doctor` | Kiểm tra nhanh Python version, SQLite, đường dẫn lưu trữ, khả năng mở trình duyệt và trạng thái cấu hình (exit `0` khi sẵn sàng). |
| `python run.py --check-update` | Kiểm tra `manifest.json` từ xa xem có phiên bản mới hợp lệ (đạt `min_python`, nằm trong % rollout và không bị blacklist). |
| `python run.py --rollback` | Khôi phục toàn bộ file từ snapshot `releases/v<prev>/` về phiên bản trước đó và đánh dấu bản hiện tại vào `data/bad_versions.json`. |
| `ONLUYEN_HOME` | Ghi đè thư mục gốc lưu `data/`, `logs/`, `backups/`, `releases/` (hữu ích khi chạy test cô lập hoặc nhiều profile). |
| `ONLUYEN_DISABLE_DISCORD=1` | Tắt luồng kết nối Discord Gateway ngay cả khi đã cấu hình Bot Token. |
| `ONLUYEN_DISABLE_CLOUD_SYNC=1` | Tắt đồng bộ cloud Discord định kỳ. |
| `ONLUYEN_DISABLE_AUTO_UPDATE=1` | Bỏ qua bước kiểm tra tự động cập nhật khi khởi động. |
| `PORT` / `HOST` | Đổi cổng (mặc định `8765`) hoặc địa chỉ lắng nghe (`127.0.0.1` / `0.0.0.0`). |

---

## 4. Sao lưu, Khôi phục & Xử lý sự cố thường gặp

### 4.1. Các tệp dữ liệu quan trọng (`data/`)
- `data/onluyen_rukya.db`: CSDL SQLite chính (users, sessions, licenses, license_devices, key_requests, device_change_requests).
- `data/secrets.json`: chứa API key, Discord Bot Token, Admin PIN hash, `lan_access_pin`, `key_sign_secret`. **Không chia sẻ tệp này ra ngoài.**
- `data/dashboard_settings.json`: cấu hình giao diện, kênh Discord, thông tin ô tài khoản OnLuyen.
- `data/onluyen_account_stats.json` & `data/onluyen_question_history.json`: biểu đồ điểm/tiến độ & lịch sử hỏi đáp đã lưu qua các phiên tắt/mở tool.

### 4.2. Sự cố thường gặp
1. **Lỗi `WinError 10053` / `BrokenPipeError` khi trình duyệt đóng tab đột ngột**: đã được chặn sạch trong `DashboardHandler` (`is_client_disconnect_error`).
2. **Trình duyệt trên Windows Sandbox chạy hiệu ứng bị giật**: kiểm tra DevTools -> `window.__fxDebug()`. Nếu người dùng từng ép chế độ `Đầy đủ` trong localStorage, mở tab **Cài đặt** -> mục **Hiệu ứng giao diện** -> chọn lại `Tự động (theo GPU)` hoặc `Nhẹ`.
3. **Khóa bị kẹt sau bản cập nhật lỗi**: chạy `python run.py --rollback` hoặc khôi phục thư mục `releases/v<old>/`.
4. **Hàng loạt lỗi 429 khi thử đăng nhập / PIN LAN**: đợi hết thời gian `Retry-After` (`180s` cho login, `300s` cho PIN) hoặc xóa trạng thái giới hạn bằng cách khởi động lại server (chỉ làm trên máy Admin).

---

## 5. Điều tiết Rollout & Dừng khẩn cấp Cầu nối (`auto onluyen 2.0 - Termux.py`)

- **Dừng khẩn cấp từ xa (Kill Switch)**: Đặt `"paused": true` trong `manifest.json`. Khi đó mọi máy chạy shim chưa nâng cấp (kể cả khi đặt `ONLUYEN_FORCE_V3=1`) đều dừng nâng cấp và tự động chạy bản ổn định `v2.0.2`.
- **Tăng tỷ lệ phát hành từng bước**: Chỉnh `"rollout_percent"` trong `manifest.json` từ `10 -> 50 -> 100`. Cầu nối băm định danh `.onluyen_device_id` theo thuật toán cố định `sha256` để phân nhóm 0..99 nhất quán.
- **Tăng phiên bản cầu nối khi phát hành công khai**: Khi cập nhật `auto onluyen 2.0 - Termux.py` lên nhánh chính thức cho người dùng `v2.0.2`, luôn đảm bảo `TOOL_VERSION` cao hơn bản cũ, tệp >= `10.000` ký tự, có `def main(` và vượt qua `tests/upgrade/test_update_and_rollback.py` + `tests/upgrade/test_shim_v2_to_v3.py`.
- **Kiểm tra nhật ký nâng cấp**: Xem `logs/shim.log` (đã che bí mật và giới hạn quay vòng `2 MB`). Hỗ trợ các cờ `--self-test`, `--parse-test`, `--no-update` (`ONLUYEN_DISABLE_AUTO_UPDATE=1`).
