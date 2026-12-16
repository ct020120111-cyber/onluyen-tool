# Khắc phục sự cố OnLuyen Studio v3 (`docs/TROUBLESHOOTING.md`)

Tài liệu tổng hợp nhanh lỗi thường gặp khi nâng cấp từ `v2.0.2 -> v3.0.0`, chạy trên Windows Sandbox, Termux hoặc điện thoại qua mạng LAN.

---

## 1. Sự cố khi Khởi chạy & Nâng cấp (Bridge Shim v2 -> v3)

### 1.1. Tool tự lùi về phiên bản `v2.0.2`
- **Nguyên nhân**: Một trong các điều kiện an toàn của cầu nối chưa đạt:
  - Máy hiện tại đang dùng Python `< 3.10`.
  - Mất kết nối Internet khi tải gói `onluyen-v3.x.zip` hoặc sai chữ ký SHA-256.
  - Kênh phát hành đang ở chế độ tạm dừng (`paused: true`) hoặc thiết bị chưa thuộc phần trăm `rollout_percent`.
  - Phiên bản mới vừa cài không trả về `200 OK` tại `/api/health` trong vòng 15 giây nên shim tự rollback để bảo vệ bạn không bị treo.
- **Cách kiểm tra**: Mở tệp `logs/shim.log` xem lý do chi tiết (được ghi bằng tiếng Việt và đã che bí mật). Nếu muốn ép tham gia beta trên máy đã có Python `>= 3.10`, đặt `ONLUYEN_FORCE_V3=1` trước khi chạy `python "auto onluyen 2.0 - Termux.py"`.

### 1.2. Muốn khôi phục lại hoàn toàn dữ liệu cũ trước nâng cấp
- Cầu nối luôn sao lưu toàn bộ `data/` và các tệp JSON/DB cũ vào `backups/pre-v3-<UTC>/` (kèm `backup_manifest.json` kiểm tra SHA-256) trước khi giải nén v3 lần đầu.
- Để hoàn tác code v3 vừa cài về bản trước đó: chạy `python run.py --rollback`.

---

## 2. Sự cố trên Windows Sandbox & Máy không GPU

### 2.1. Hiệu ứng chuyển cảnh bị giật hoặc khựng
- Mở DevTools Console (`F12`) kiểm tra:
  ```js
  document.documentElement.classList.contains('lite-fx') // kỳ vọng true trong Sandbox
  window.__fxDebug()
  ```
- Nếu bạn từng chọn thủ công chế độ **Đầy đủ** trong Cài đặt, hệ thống sẽ nhớ lựa chọn đó trong `localStorage`. Hãy vào **Cài đặt -> Hiệu ứng giao diện** và chọn lại **Tự động (theo GPU)** hoặc **Nhẹ**.

### 2.2. Ô mật khẩu Edge hiện 2 nút con mắt
- Đã ẩn icon mặc định `::-ms-reveal` / `::-ms-clear` của Edge trong `auth.css` & `base.css`. Hãy bấm `Ctrl + F5` để tải lại CSS mới từ `/static/`.

---

## 3. Sự cố Điện thoại, Mạng LAN & Widget Extension

### 3.1. Điện thoại không truy cập được địa chỉ LAN (`http://192.168.x.x:8765`)
1. Đảm bảo đã bật **Truy cập qua mạng LAN** trong Cài đặt và đặt **Mã PIN LAN**, sau đó tắt hẳn và bật lại tool để bind sang `0.0.0.0:8765`.
2. Kiểm tra Windows Defender Firewall cho phép cổng `8765` trên mạng Private.
3. Đảm bảo điện thoại và máy tính đang cùng Wi-Fi hoặc cùng mạng Tailscale (`100.x.y.z`).

### 3.2. Tiện ích Chrome/Edge Widget báo `401 / 403` hoặc không thấy trạng thái
1. Mở trang OnLuyen Studio trên cùng máy tính tại `http://127.0.0.1:8765/`.
2. Vào **Cài đặt -> Tiện ích Widget trình duyệt** -> bấm **Mở trang ghép đôi nhanh (`/widget/pair`)** hoặc bấm **Tạo khóa mới**, sau đó dán **Mã ghép đôi Widget (`X-Widget-Key`)** vào phần Tùy chọn (`Options`) của Extension.
3. Lưu ý vì bảo mật, API `/api/widget/*` chỉ phục vụ yêu cầu nội bộ (`127.0.0.1` / `localhost`).

### 3.3. Lỗi Termux thiếu Chromium khi bấm Bắt đầu
- Cài Chromium bằng lệnh:
  ```bash
  pkg update && pkg install -y x11-repo && pkg install -y chromium
  ```
- Kiểm tra lại bằng `python run.py --doctor`.
