# Hướng dẫn Sử dụng OnLuyen Tool v3.0.0 (`docs/USER_GUIDE_VI.md`)

---

## 1. Khởi chạy nhanh

- **Windows**: nhấn đúp `start.bat` -> mở trình duyệt tại `http://127.0.0.1:8765/`.
- **Linux / Termux**: chạy `bash install.sh` (lần đầu) rồi `bash start.sh`.

---

## 2. Đăng nhập & Kích hoạt bản quyền (Key)

1. Ở màn hình chào **OnLuyen Studio**:
   - Người dùng mới chuyển tab **Đăng ký**, nhập tên đăng nhập (`3–64` ký tự), mật khẩu (`4–128` ký tự) và nhập luôn mã Key (nếu đã được Admin cấp) hoặc gửi yêu cầu cấp Key sau khi đăng nhập.
   - Quản trị viên đăng nhập bằng tài khoản `admin`.
2. Nếu tài khoản chưa có Key hoặc Key hết hạn: bấm **Nhập Key / Yêu cầu Key** để dán khóa `ONL-...`, khóa động `DYN-...`, khóa VIP hoặc gửi yêu cầu kèm tin nhắn tới kênh Discord của Admin.
3. Nếu đăng nhập trên thiết bị khác: dùng nút **Yêu cầu chuyển thiết bị**; Admin có thể duyệt trực tiếp trong tab **Cài đặt** hoặc qua trang/nút trên Discord (`/duyet_thiet_bi`).
4. Trường hợp Admin xóa Key kèm lý do, màn hình sẽ hiển thị thông báo lý do rõ ràng cùng nút gửi tin nhắn hỗ trợ thẳng tới Admin qua Discord.

---

## 3. Quản lý & Làm bài Tự động

### 3.1. Tab Tổng quan & Tài khoản
- Thêm nhiều ô tài khoản OnLuyen (`Thêm ô`), đặt tên hiển thị riêng (hiện cả trên Web lẫn Discord), nhập tài khoản/mật khẩu OnLuyen.
- Chọn chế độ AI (`Web AI` / `Gemini API` / `OpenAI API`) và chế độ nộp bài (**Thủ công xác nhận** / **Tự động nộp**).
- Có thể bật chế độ **Cố tình làm sai N câu** cho từng tài khoản (có hộp thoại xác nhận) và chức năng **Treo (giây)** / **Quay màn hình (.avi)**.

### 3.2. Tính điểm chuẩn GDPT 2025 & Biểu đồ Thống kê
- **Trắc nghiệm nhiều lựa chọn**: `0.25đ` / câu đúng.
- **Đúng / Sai (4 ý a-b-c-d)**: đúng 1 ý = `0.10đ`, 2 ý = `0.25đ`, 3 ý = `0.50đ`, 4 ý = `1.00đ`.
- **Tự luận / Trả lời ngắn / Viết lại**: chấm theo thang điểm thực tế, chuẩn hóa tổng điểm không vượt quá `10.00`.
- Dữ liệu biểu đồ đường cong (u047: Tốc độ, Thời gian/câu, Điểm số, Tỷ lệ chính xác) và bộ đếm Trắc nghiệm / Đúng-Sai / Tự luận được lưu bền vững ngay cả khi tắt tool.
- Có nút **Thu gọn** chuyển mượt mà sang thanh điều khiển nổi nhỏ gọn ở góc dưới màn hình.

---

## 4. Quản trị qua Bot Discord (55 lệnh `/` Tiếng Việt)

Trong tab **Cài đặt**, nhập `Discord Bot Token` và bấm **Tự ghép kênh trong server** (`/tu_dong_kenh`) để Bot tự nhận diện 11 kênh theo từng danh mục (`tiendo`, `dangky`, `dangnhap`, `dangxuat`, `danhsach`, `key`, `yeucaukey`, `keydakichhoat`, `chuyenthietbi`, `command`, `hotro`):

| Nhóm lệnh | Các lệnh tiêu biểu |
|---|---|
| Điều khiển làm bài | `/bat_dau`, `/dung`, `/khoi_dong_lai`, `/nop_bai`, `/ket_thuc`, `/bat_dau_tat_ca`, `/dung_tat_ca`, `/nop_tat_ca`, `/treo`, `/bo_treo`, `/quay_man_hinh`, `/dung_quay` |
| Theo dõi & Thống kê | `/trang_thai`, `/thong_ke`, `/hoi_dap`, `/nhat_ky`, `/o_lam_bai`, `/luong_chay` |
| Quản lý tài khoản OnLuyen | `/them_o`, `/xoa_o`, `/doi_ten`, `/doi_tai_khoan_ol`, `/xoa_log`, `/xoa_lich_su` |
| Quản lý User & Key (Admin) | `/cap_key`, `/cap_vip`, `/gia_han_key`, `/thu_hoi_key`, `/xoa_key`, `/kiem_tra_key`, `/kho_key`, `/yeu_cau_key`, `/danh_sach_user`, `/them_user`, `/xoa_user`, `/doi_mat_khau`, `/khoa_user`, `/mo_khoa_user`, `/duyet_thiet_bi` |
| Xuất Excel & Hệ thống Bot | `/xuat_excel` (file `.xlsx` 2 sheet `TK_Tool` & `TK_OnLuyen`), `/dat_kenh`, `/tu_dong_kenh`, `/xem_kenh`, `/chuan_hoa`, `/kiem_tra_bot`, `/cai_dat`, `/tro_giup` |

- Mỗi tài khoản tự động giữ **duy nhất 1 tin nhắn** trong kênh Tiến độ (tự động sửa lại thay vì spam nhiều tin nhắn mới); lệnh `/chuan_hoa` giúp gộp và dọn các tin nhắn trùng cũ.

---

## 5. Cập nhật từ xa & Hoàn tác (`Rollback`)

- Tool kiểm tra `manifest.json` từ GitHub, chỉ tải bản mới khi đạt `min_python >= 3.10`, đối chiếu mã **SHA-256** trước khi cài đặt qua thư mục `staging/` và lưu snapshot bản cũ tại `releases/`.
- Nếu gặp sự cố sau cập nhật, chạy:
  ```bash
  python run.py --rollback
  ```
  để quay lại phiên bản ổn định trước đó ngay lập tức.

---

## 6. Sử dụng trên Điện thoại (`/widget`) & Tiện ích Widget Trình duyệt PC (4 bước)

### 6.1. Giao diện Điện thoại & Mini-Dashboard (`/widget`)
- Khi mở `http://<IP-LAN>:8765/` trên điện thoại (`<= 768px`), giao diện tự chuyển sang thanh điều hướng đáy 5 mục (**Tổng quan / Nhật ký / Tài khoản / Hỏi & đáp / Thêm**), không bị tràn ngang.
- Có thể mở trực tiếp `http://<IP-LAN>:8765/widget` và chọn **Thêm vào màn hình chính** để theo dõi nhanh tiến độ từng tài khoản với nút chạm lớn.

### 6.2. Cài đặt Extension Widget v1.1.0 trên Chrome / Edge (4 bước)
1. Tải gói `OnLuyen-Studio-Widget-1.1.0.zip` tại tab **Cài đặt -> Tiện ích Widget trình duyệt** (hoặc tải trực tiếp thư mục `extensions/widget/`), giải nén nếu tải file `.zip`.
2. Mở `chrome://extensions` (hoặc `edge://extensions`), bật **Developer mode (Chế độ dành cho nhà phát triển)**.
3. Chọn **Load unpacked (Tải tiện ích đã giải nén)** và trỏ tới thư mục chứa `manifest.json`.
4. Quay lại **Cài đặt -> Tiện ích Widget trình duyệt** -> bấm **Mở trang ghép đôi nhanh (`/widget/pair`)** (hoặc sao chép **Mã ghép đôi Widget**) để tự động ghép khóa bảo mật cho Extension. Khi dùng trên `app.onluyen.vn`, nút **Nộp bài** yêu cầu bấm xác nhận 2 lần trong 3 giây để tránh bấm nhầm.
