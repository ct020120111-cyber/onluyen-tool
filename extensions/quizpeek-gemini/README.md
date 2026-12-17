# QuizPeek · Gemini Web (`v1.1.0`)

Phiên bản mở rộng trình duyệt (MV3) giữ nguyên toàn bộ trải nghiệm **QuizPeek** (chụp tab câu hỏi bằng `Alt + Q`, hiện toast đáp án nổi trực tiếp ở góc dưới bên phải, chọn chế độ **Nhanh / Chính xác**, chọn dạng câu hỏi, copy đáp án 1 chạm, bật/tắt bằng `Alt + X`, giao diện Tối/Sáng & song ngữ VI/EN) — **nhưng chạy hoàn toàn miễn phí thông qua tài khoản Gemini Web (`https://gemini.google.com/`) mà bạn đã đăng nhập trên trình duyệt**.

## Tính năng chính
1. **Không cần API Key, không cần nạp Credits / VietQR / PayPal**: gửi trực tiếp ảnh chụp màn hình (`captureVisibleTab` tối ưu `<= 1366px`, JPEG `0.82`) sang tab Gemini Web đang đăng nhập của chính bạn.
2. **Kiểm tra phiên đăng nhập Gemini Web tự động**: hiển thị tên/email/ảnh đại diện Google đang đăng nhập hoặc nút mở thẳng `https://gemini.google.com/` nếu chưa đăng nhập.
3. **Giữ nguyên phím tắt & Toast nổi**:
   - `Alt + Q`: Chụp tab đang xem và dán thẳng ảnh + prompt sang tab Gemini Web nền (không cướp màn hình bài thi) -> trả đáp án nổi ngay ở góc dưới bên phải trang bài thi.
   - `Alt + X`: Bật/tắt nhanh extension.
4. **2 chế độ trả lời & nhận diện loại câu hỏi**:
   - **Nhanh** / **Chính xác** (yêu cầu Gemini rà soát kỹ đáp án trước khi xuất kết quả).
   - Loại câu hỏi: **Tự động** / **Trắc nghiệm** / **Điền ngắn** / **Tự luận**.
   - Tùy chọn **Mở chat mới mỗi câu** nếu muốn tách riêng từng câu hỏi khỏi ngữ cảnh cũ.

## Cách cài đặt (4 bước)
1. Giải nén tệp `QuizPeek-Gemini-Web-1.1.0.zip` (hoặc dùng trực tiếp thư mục `extensions/quizpeek-gemini/`).
2. Mở `chrome://extensions` (hoặc `edge://extensions`), bật **Developer mode (Chế độ dành cho nhà phát triển)**.
3. Nhấn **Load unpacked (Tải tiện ích đã giải nén)** và trỏ tới thư mục chứa `manifest.json`.
4. Đảm bảo trình duyệt đã đăng nhập Google tại [https://gemini.google.com/](https://gemini.google.com/), mở popup Extension để đồng ý thông báo quyền riêng tư lần đầu rồi nhấn **`Alt + Q`** tại trang câu hỏi.
