# QuizPeek · Gemini Web (`v1.1.0`)

Phiên bản mở rộng trình duyệt (MV3) giữ nguyên toàn bộ trải nghiệm **QuizPeek** (chụp tab câu hỏi bằng `Alt + Q`, hiện toast đáp án nổi trực tiếp ở góc dưới bên phải, chọn chế độ **Nhanh / Chính xác**, chọn dạng câu hỏi, copy đáp án 1 chạm, bật/tắt bằng `Alt + X`, giao diện Tối/Sáng & song ngữ VI/EN) — **nhưng chạy hoàn toàn miễn phí thông qua tài khoản Gemini Web (`https://gemini.google.com/`) mà bạn đã đăng nhập trên trình duyệt**.

## Tính năng chính
1. **Không cần API Key, không cần nạp Credits / VietQR / PayPal**: gửi trực tiếp ảnh chụp màn hình (`captureVisibleTab` tối ưu `<= 1366px`, JPEG `0.82`) sang tab Gemini Web đang đăng nhập của chính bạn.
2. **Kiểm tra phiên đăng nhập Gemini Web tự động**: hiển thị tên/email/ảnh đại diện Google đang đăng nhập hoặc nút mở thẳng `https://gemini.google.com/` nếu chưa đăng nhập.
3. **Giữ nguyên phím tắt & Toast nổi góc màn hình**:
   - `Alt + Q`: Chụp tab đang xem và dán thẳng ảnh + prompt sang tab Gemini Web nền (không cướp màn hình bài thi) -> hiển thị **số câu đang làm** (tự nhận diện từ đề hoặc trên trang) + đáp án nổi ở góc dưới bên phải.
   - `Alt + X`: Bật/tắt nhanh extension.
4. **Chuẩn hóa định dạng đáp án & Bộ nhớ tạm thông minh**:
   - **Trắc nghiệm**: chỉ trả chữ cái `A`, `B`, `C`, `D`.
   - **Đúng / Sai (`a,b,c,d`)**: trả đủ 4 ý dạng lưới `a) Đ  b) S  c) Đ  d) S` gọn đẹp, không bị cắt chữ.
   - **Tự luận / Điền ngắn**: tự động sao chép vào bộ nhớ tạm, chỉ việc bấm `Ctrl + V` để dán thẳng vào bài.
5. **Chặn mọi website quay video / chụp luồng / WebRTC (`block_capture_main.js`)**:
   - Khóa cứng `navigator.mediaDevices.getDisplayMedia`, `getUserMedia`, `enumerateDevices`, `MediaRecorder`, `ImageCapture`, `Canvas/Video.captureStream`, `RTCPeerConnection` (`MAIN` world `document_start`, mọi frame) cùng quyền Camera/Micro mức trình duyệt qua `chrome.contentSettings`.

## Cách cài đặt (4 bước)
1. Giải nén tệp `QuizPeek-Gemini-Web-1.1.0.zip` (hoặc dùng trực tiếp thư mục `extensions/quizpeek-gemini/`).
2. Mở `chrome://extensions` (hoặc `edge://extensions`), bật **Developer mode (Chế độ dành cho nhà phát triển)**.
3. Nhấn **Load unpacked (Tải tiện ích đã giải nén)** và trỏ tới thư mục chứa `manifest.json`.
4. Đảm bảo trình duyệt đã đăng nhập Google tại [https://gemini.google.com/](https://gemini.google.com/), mở popup Extension để đồng ý thông báo quyền riêng tư lần đầu rồi nhấn **`Alt + Q`** tại trang câu hỏi.
