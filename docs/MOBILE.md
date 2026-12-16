# Giao diện Di động & Mini-Dashboard (`/widget`) — OnLuyen Studio v3

Tài liệu này mô tả thiết kế responsive trên điện thoại (`<= 768px`), cách truy cập từ điện thoại qua mạng LAN / Tailscale và sự khác biệt giữa **Tiện ích Widget trên máy tính** với **Mini-Dashboard `/widget` trên điện thoại**.

---

## 1. Bố cục Responsive trên Điện thoại (`<= 768px`)

1. **Thanh điều hướng dưới cố định (Bottom Nav `56px` + Safe Area)**:
   - Hiển thị 5 mục chính dạng lưới 5 cột đều (`1fr`): **Tổng quan**, **Nhật ký**, **Tài khoản**, **Hỏi & đáp**, **Thêm**.
   - Nút **Thêm** mở Bottom Sheet trượt lên chứa: **Thống kê**, **Cài đặt**, nút chuyển **Sáng/Tối** và thu gọn bảng điều khiển.
   - Bù đệm đáy `padding-bottom: calc(var(--bottom-nav-h) + env(safe-area-inset-bottom) + 18px)` để không bị thanh đáy che mất nội dung.
2. **Không tràn ngang (`0px` overflow)**:
   - Không che tràn bằng `body { overflow-x: hidden }`. Mọi thẻ thống kê, thanh tiến độ, luồng xử lý đều dùng `min-width: 0`, `overflow-wrap: anywhere` và cuộn ngang cô lập trên `.statsTableWrap` (`contain: inline-size`).
3. **Header & Banner gọn**:
   - Thông báo bản quyền trên di động thu gọn mặc định dạng accordion (chạm để mở rộng xem key & ngày hết hạn).
   - Thông báo bảo mật & đồng bộ hiển thị nút `×` để ẩn hẳn (nhớ vào `localStorage`).
   - Ảnh hero màn hình đăng nhập ẩn trên `<= 768px` để hiển thị form ngay màn hình đầu tiên.
4. **Thành phần nổi không chồng lấn & cảm ứng chuẩn `44px+`**:
   - Dock điều khiển nổi (`#dock`), nút Trợ giúp (`#supportFab` `48x48px`) và nút Cuộn lên đầu trang (`#backToTopBtn`) tách lớp theo trục Z chuẩn, luôn có khe hở ngang `>= 12px`.
   - Khi bàn phím ảo mở (`visualViewport.height < 0.75 * window.innerHeight`), lớp `html.kb-open` tự ẩn Bottom Nav & Dock để chừa trọn không gian nhập liệu (`font-size >= 16px`, tránh iOS tự zoom).

---

## 2. Phân biệt: Widget Tiện ích (PC) vs Mini-Dashboard (`/widget` trên Điện thoại)

| Tiêu chí | Widget Tiện ích Chrome/Edge (`extensions/widget/`) | Mini-Dashboard `/widget` trên Trình duyệt Điện thoại |
|---|---|---|
| Nền tảng chạy | Google Chrome / Microsoft Edge trên Windows/Linux/macOS | Chrome Android, Safari iOS, Samsung Internet |
| Nơi hiển thị | Góc màn hình ngay trên trang `app.onluyen.vn` (Closed Shadow DOM) | Tab riêng / PWA thêm vào màn hình chính (`http://<IP-LAN>:8765/widget`) |
| Cách kết nối | Ghép đôi nhanh qua `GET /widget/pair` hoặc mã ghép đôi ở **Cài đặt** | Đăng nhập hoặc mở trực tiếp khi bật LAN + nhập PIN truy cập |
| Thao tác nhanh | Xem tiến độ %, câu hiện tại, Bắt đầu / Dừng / Nộp (xác nhận 2 bước 3s) | Chế độ tối giản, nút chạm lớn, kéo làm mới trạng thái gần thời gian thực |

---

## 3. Cách mở trên Điện thoại (LAN / Termux / PWA)

1. Trên máy tính chạy OnLuyen Studio, mở tab **Cài đặt** -> bật **Truy cập từ mạng LAN** và đặt **Mã PIN LAN** (khởi động lại tool nếu vừa đổi từ `127.0.0.1` sang `0.0.0.0`).
2. Xem địa chỉ **Network URL** (hoặc quét trực tiếp **Mã QR SVG** ngay trong trang Cài đặt) trên điện thoại chung Wi-Fi / Tailscale.
3. Nhập **Mã PIN LAN**, đăng nhập tài khoản Tool -> mở Dashboard đầy đủ hoặc thêm `/widget` vào Màn hình chính (**Add to Home Screen**).
