# OnLuyen Studio Widget (`v1.1.0` — Chrome/Edge MV3)

Khung nổi gọn nhẹ đồng bộ với **OnLuyen Tool v3** qua `http://127.0.0.1:8765`, theo dõi tiến độ làm bài và xác nhận nộp hai bước an toàn.

> **Lưu ý thiết bị:** Extension chỉ chạy trên **Chrome / Microsoft Edge máy tính**. Trên **điện thoại Android / iPhone**, hãy mở trực tiếp mini dashboard `/widget` (hoặc dùng nút **Điều khiển** ở thanh nổi trên Web).

---

## Cài đặt (4 bước)

1. Tải gói `.zip` từ mục **Cài đặt → Extension Widget** trên Dashboard (hoặc giải nén `OnLuyen-Studio-Widget-1.1.0.zip`) ra một thư mục — **thư mục `extension` chính là thư mục vừa giải nén**.
2. Mở `chrome://extensions` (Chrome) hoặc `edge://extensions` (Edge).
3. Bật **Developer mode** (Chế độ nhà phát triển).
4. Bấm **Load unpacked** → chọn thư mục vừa giải nén.

---

## Ghép nối bảo mật (`v1.1.0`)

- Mở popup từ biểu tượng Extension trên thanh công cụ trình duyệt, bấm **Ghép nối** (mở `/widget/pair`) để sao chép `X-Widget-Key` ngẫu nhiên của máy bạn và dán vào popup rồi bấm **Lưu mã**.
- Nút **Nộp bài** yêu cầu bấm xác nhận **2 lần trong 3 giây** (`isTrusted === true`), Shadow DOM chuyển sang `mode: 'closed'` để trang web bên dưới không thể đọc dữ liệu hay tự bấm thay bạn.
- Nếu đổi cổng tool (khác `8765`), mở **Tùy chọn (Options)** của Extension để cập nhật cổng.
