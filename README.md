<p align="center">
  <img src="docs/banner.png" alt="OnLuyen Studio" width="100%">
</p>

<h1 align="center">OnLuyen Studio</h1>

<p align="center">
  Trợ lý làm bài OnLuyen tự động · Quản lý License tập trung · Điều khiển hoàn toàn bằng Discord
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.15-3776AB?logo=python&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/Windows%20%7C%20Termux-111827">
  <img alt="Discord" src="https://img.shields.io/badge/Discord-49%20slash%20commands-5865F2?logo=discord&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-99%20passed-16A34A">
  <img alt="License" src="https://img.shields.io/badge/license-Private-64748B">
</p>

<p align="center">
  <a href="#-giới-thiệu">Giới thiệu</a> ·
  <a href="#-tính-năng">Tính năng</a> ·
  <a href="#-kiến-trúc">Kiến trúc</a> ·
  <a href="#-cài-đặt">Cài đặt</a> ·
  <a href="#-discord">Discord</a> ·
  <a href="#-lệnh">Lệnh</a> ·
  <a href="#-license">License</a> ·
  <a href="#-bảo-mật">Bảo mật</a> ·
  <a href="#-kiểm-thử">Kiểm thử</a> ·
  <a href="#-những-lỗi-đã-sửa">Changelog</a>
</p>

---

## ✨ Giới thiệu

**OnLuyen Studio** là một công cụ Python duy nhất (~13.000 dòng, chỉ dùng thư viện chuẩn) giúp:

- Tự động làm bài trên **OnLuyen.vn** bằng Chrome/Edge điều khiển qua **CDP**.
- Hỏi đáp bằng **Web AI** (Gemini/ChatGPT đang đăng nhập) hoặc **API key**.
- Tự động **KẾT THÚC → Nộp bài** với xác minh trạng thái thật, không báo thành công giả.
- Quản lý **tài khoản đăng nhập**, **key bản quyền**, **thiết bị** ngay trong tool.
- Nhận **lệnh và nút bấm từ Discord**, chạy nền 24/7, không cần mở dashboard local.
- Tự gửi **file TXT** tổng hợp tài khoản / mật khẩu / key / thiết bị về webhook riêng.

Dù điều khiển chính bằng Discord, tool vẫn có **dashboard web** đầy đủ (tuỳ chọn) để xem tiến độ, log, quay màn hình và cấu hình.

> **Phiên bản:** `v2.0` · cập nhật `02/12/2026` · Python `3.15.2` · 99 self-test + 38 parse-test.

---

## 🚀 Tính năng

| Nhóm | Điểm nổi bật |
|---|---|
| 🤖 **Discord-first** | 49 lệnh `/`, nút bấm trên thông báo, hàng đợi lệnh bền vững, tự quét lệnh gửi lúc tool đóng |
| 📚 **Làm bài** | Nhận dạng MCQ / Đúng–Sai / Tự luận / Viết lại câu, bỏ qua câu đã làm, chống kẹt câu |
| 📤 **Nộp bài** | Máy trạng thái mới: nhận đúng nút trong hộp xác nhận, không delay 4 giây cứng, không click trùng, xác minh thật |
| 🧠 **AI** | Chờ phản hồi hoàn chỉnh (`Đáp án:` đang stream không bị coi là lỗi), phát hiện refusal/banner lỗi |
| 🌐 **Chrome/CDP** | Khởi động lại có giới hạn, log stderr, dọn profile lock, nhận diện Chrome “forward”, không chiếm nhầm profile |
| 🔑 **License** | Key ký HMAC, gắn thiết bị, cấp/thu hồi/gia hạn/chuyển quyền, **cấp key tự gắn** — người dùng không phải nhập |
| 👤 **Tài khoản** | Đăng ký/đăng nhập, phiên 7 ngày, hash PBKDF2, tự nhận diện phiên khi mở lại tool |
| 🔔 **Thông báo** | Tin nhắn “tài khoản đăng nhập” (kèm mật khẩu khi tạo/đổi) tách khỏi tin nhắn “làm bài” |
| 🖥️ **Dashboard** | Giao diện sáng/tối, tiến độ, log realtime, quay màn hình, quản lý key — thẻ quản trị chỉ admin thấy |
| 🛡️ **Phân quyền** | Lệnh bot chỉ nhận từ chủ server / ADMINISTRATOR / role admin; mật khẩu admin chỉ lưu hash |

---

## 🏗️ Kiến trúc

```mermaid
flowchart LR
    U[Admin trên Discord] -->|"/commands + nút bấm"| G[Discord Bot Gateway]
    G --> Q[(discord_commands.json<br/>hàng đợi bền vững)]
    Q --> E[Bộ thực thi lệnh<br/>kiểm tra role admin]
    E --> W[Worker tài khoản]
    W --> C[Chrome / Edge qua CDP]
    W --> AI[Web AI hoặc API]
    E --> DB[(SQLite<br/>users · sessions · licenses)]
    W --> N[Thông báo Discord<br/>embed + nút]
    W --> F[Snapshot .txt] --> WH[Webhook tài khoản]
    D[Dashboard web<br/>tuỳ chọn] --- DB
```

**Luồng một câu hỏi**

```text
Lấy câu hỏi → Gửi AI → Chuẩn hoá đáp án → Bấm đáp án → Xác minh trạng thái
      → Bấm "Trả lời" → Câu tiếp theo → ... → KẾT THÚC → Xác nhận → Nộp bài
```

---

## 📦 Cài đặt

### Yêu cầu

- **Python 3.10+** (đã kiểm thử trên 3.15.2)
- **Chrome** hoặc **Edge** (Windows), **Chromium** (Termux/Linux)
- Không cần `pip install` gói nào — toàn bộ dùng thư viện chuẩn.

### Chạy trên Windows

```bat
git clone <https://github.com/e9d4d373-daf2-4a69-be09-46e444a40c49> onluyen-studio
cd onluyen-studio

python "auto onluyen 2.0 - Termux.py"
```

Mở dashboard: **http://127.0.0.1:8765**

### Chạy trên Termux (Android)

```bash
pkg update && pkg install python chromium
termux-setup-storage
python "auto onluyen 2.0 - Termux.py"
```

Tool tự bật `--headless=new` khi không có `DISPLAY`, và bind `0.0.0.0` để điện thoại mở dashboard qua Wi-Fi.

### Kiểm tra nhanh (không mở trình duyệt, không gọi webhook)

```bash
python "auto onluyen 2.0 - Termux.py" --self-test
```

---

## 🤖 Discord

### 1. Tạo bot

1. Vào <https://discord.com/developers/applications> → **New Application**.
2. Tab **Bot** → **Reset Token** → copy token.
3. (Tuỳ chọn) bật **MESSAGE CONTENT INTENT** nếu muốn dùng lệnh `!` cũ; lệnh `/` **không cần** intent này.
4. **OAuth2 → URL Generator**: scope `bot` + `applications.commands`; quyền `Send Messages`, `Read Message History`, `Embed Links`, `Attach Files`.
5. Mời bot vào server bằng link tạo được.

### 2. Cấu hình trong tool

Mở **Cài đặt → Discord**, nhập:

| Trường | Ghi chú |
|---|---|
| Bot Token | Bắt buộc để nhận lệnh và nút bấm |
| Channel ID | Kênh bot gửi/nhận; có thể để trống nếu dùng webhook làm kênh lệnh |
| Webhook #1 | Kênh nhận thông báo & lệnh (tool tự suy ra channel id) |
| Webhook #2 | Kênh nhận **file TXT** tổng hợp tài khoản |

Lưu → khởi động lại tool → gõ `/help` trong kênh.

> **Mẹo:** khi bot được mời vào server, tool bắt sự kiện `GUILD_CREATE` và đăng ký lệnh riêng cho guild ngay, không phải chờ Discord lan truyền toàn cầu.

---

## 💬 Lệnh

Tất cả lệnh chỉ dành cho **admin** (chủ server, ADMINISTRATOR, role `admin`, hoặc ID cấu hình trong `discord_admin_role_ids` / `discord_admin_user_ids`).

### Tài khoản & ô làm bài

| Lệnh | Mô tả | Ví dụ |
|---|---|---|
| `/start` | Bắt đầu làm bài | `/start username:hocsinh1@gmail.com` |
| `/stop` | Dừng tài khoản | `/stop username:hocsinh1@gmail.com` |
| `/restart` | Khởi động lại | `/restart username:hocsinh1@gmail.com` |
| `/submit` | Nộp bài đang chờ | `/submit username:hocsinh1@gmail.com` |
| `/end` | Mở hộp KẾT THÚC | `/end username:hocsinh1@gmail.com` |
| `/status` | Trạng thái tổng quan | `/status` |
| `/accounts` | Danh sách **tài khoản đăng nhập** | `/accounts` |
| `/slots` | Danh sách **ô làm bài** | `/slots` |
| `/hold` | Treo tài khoản N giây | `/hold username:... seconds:60` |
| `/resume` | Bỏ treo | `/resume username:...` |
| `/start_all` `/stop_all` `/restart_all` `/submit_all` `/end_all` | Hàng loạt | `/start_all` |

### Theo dõi & ghi hình

| Lệnh | Mô tả |
|---|---|
| `/logs` | Log gần nhất của ô làm bài (`lines:` tuỳ chọn) |
| `/qa` | Danh sách câu hỏi & đáp án |
| `/clear_log` / `/clear_history` | Xoá log hiển thị / lịch sử câu hỏi |
| `/workers` | Worker đang chạy |
| `/record_start` / `/record_stop` | Quay / dừng quay màn hình |

### Quản lý ô làm bài

| Lệnh | Mô tả |
|---|---|
| `/add_account` | Thêm ô tài khoản mới |
| `/delete_account` | Xoá hẳn ô |
| `/set_name` | Đổi tên hiển thị |
| `/set_credentials` | Cập nhật tên đăng nhập / mật khẩu OnLuyen |

### Key & tài khoản đăng nhập

| Lệnh | Mô tả | Ví dụ |
|---|---|---|
| `/key` | Xác minh key của tài khoản đăng nhập | `/key username:khach1` |
| `/capkey` | Cấp key và gắn thẳng | `/capkey username:khach1 hours:24` |
| `/revoke` | Thu hồi key | `/revoke username:khach1` |
| `/renew` | Gia hạn key | `/renew username:khach1 hours:72` |
| `/grant_vip` | Cấp key vĩnh viễn | `/grant_vip username:khach1` |
| `/keys` | Tổng quan kho key | `/keys` |
| `/key_requests` | Yêu cầu cấp key gần đây | `/key_requests` |
| `/users` | Danh sách tài khoản đăng nhập | `/users` |
| `/add_user` | Tạo tài khoản đăng nhập | `/add_user username:khach1 password:...` |
| `/del_user` | Xoá tài khoản đăng nhập | `/del_user username:khach1` |
| `/reset_password` | Đổi mật khẩu | `/reset_password username:khach1 password:...` |
| `/user_info` | Chi tiết key/thiết bị | `/user_info username:khach1` |
| `/user_lock` / `/user_unlock` | Khoá / mở khoá tài khoản | `/user_lock username:khach1` |
| `/approve_device` | Duyệt chuyển thiết bị | `/approve_device username:khach1` |

### Hệ thống

| Lệnh | Mô tả |
|---|---|
| `/help` | Danh sách lệnh (một embed) |
| `/help command:<tên>` | Hướng dẫn chi tiết một lệnh |
| `/ping` | Kiểm tra tool còn sống |
| `/backup` | Gửi file TXT tài khoản ngay |
| `/invite` | Link mời bot |
| `/settings` | Cấu hình AI / nộp bài / thông báo |
| `/logs_system` | Log hệ thống gần nhất |
| `/bot_info` | Thông tin bot / server / kênh |
| `/discord_test` | Gửi thông báo thử |

> Lệnh `!...` kiểu cũ vẫn được hỗ trợ để tương thích, nhưng `/` là chuẩn và không cần MESSAGE CONTENT INTENT.

---

## 🔔 Thông báo & nút bấm

Tool tách **hai loại thông báo** để tránh nhầm lẫn:

| Loại | Đối tượng | Có gì |
|---|---|---|
| **Tài khoản đăng nhập** | Tool user (`khach1`, `admin`…) | Tên đăng nhập, **mật khẩu** (khi vừa tạo/đổi, dạng spoiler), key, trạng thái, thiết bị, ngày dùng/hết hạn. Nút: Xác minh key · Thu hồi key · Khoá · Mở khoá + menu **Cấp key** |
| **Làm bài** | Ô OnLuyen | Tên hiển thị, Gmail, tiến độ, câu hiện tại, 10 dòng log, trạng thái. Nút: Hỏi & Đáp · Mở để nộp bài · Xác nhận · Bắt đầu/Dừng/Khởi động lại/Nộp bài |

Mỗi thông báo được **sửa tại chỗ** (không spam tin mới). Nút bấm trả lời trong 3 giây bằng tin nhắn tạm, sau đó cập nhật kết quả thật.

---

## 🔑 License

### Mô hình

- Key ký **HMAC-SHA256**, gắn với **username** và **thiết bị** (1 key = 1 thiết bị).
- Hỗ trợ key xoay vòng (`DYN-...`), key VIP cố định, key ký `ONL-...`.
- Thu hồi / gia hạn / chuyển thiết bị / khoá tài khoản đều thực hiện được từ Discord.
- Trạng thái lưu trong **SQLite** (`onluyen_rukya.db`), có backup JSON khi migrate.

### Cấp key “không cần nhập”

```text
Admin bấm "Cấp key" (hoặc /capkey username:khach1 hours:24)
        │
        ▼
Tạo key ký + gắn vào hồ sơ tài khoản đăng nhập (pending_activation)
        │
        ▼
Khách đăng nhập tool trên máy của họ
        │
        ▼
Tự kích hoạt, gắn thiết bị — KHÔNG hiện ô nhập key
```

---

## 🖥️ Dashboard (tuỳ chọn)

- Mở `http://127.0.0.1:8765` — đăng nhập bằng tài khoản tool.
- Xem tiến độ, ETA, log realtime, video quay màn hình, quản lý key, cấu hình AI.
- Thẻ **“Điều khiển bằng Discord”** và **quản lý key admin** chỉ hiển thị với tài khoản admin.
- Giao diện sáng/tối, dính header, nút lớn, tối ưu cả điện thoại.

---

## 🗂️ Dữ liệu & log

| File / thư mục | Nội dung |
|---|---|
| `onluyen_rukya.db` | SQLite: users, sessions, licenses, key requests |
| `tool_users.json` | Bản backup không chứa token phiên |
| `dashboard_settings.json` | Cấu hình dashboard, webhook, admin |
| `discord_state.json` | Message ID các thông báo, yêu cầu |
| `discord_commands.json` | Hàng đợi lệnh + mốc tin nhắn cuối |
| `onluyen_question_history.json` | Lịch sử câu hỏi / đáp án |
| `logs/account_<N>_chrome.log` | stderr của Chromium khi khởi động |
| `rukya_system.log` | Log hệ thống theo category |
| `browser_sessions/` | Profile Chrome riêng từng tài khoản |
| `OnLuyen_Recordings/` | Video quay màn hình |

---

## 🛡️ Bảo mật

- Mật khẩu tool lưu **PBKDF2-HMAC-SHA256** (120.000 vòng, salt 16 byte), không plaintext.
- **Mật khẩu admin không nằm trong source**: chỉ lưu hash PBKDF2; username admin lưu base64.
- Lệnh/nút Discord chỉ nhận từ **admin** (chủ server / ADMINISTRATOR / role admin / ID cấu hình).
- Dashboard ẩn toàn bộ mục quản trị với tài khoản thường.
- Token phiên lưu **hash SHA-256**, đăng xuất xoá phiên thật trong DB.
- Log có redaction: mật khẩu, API key, webhook token, key ONL.

> ⚠️ **Trước khi public repo**, hãy chắc chắn:
> 1. Không commit `dashboard_settings.json`, `tool_users.json`, `onluyen_rukya.db`, `discord_state.json` (đã có `.gitignore`).
> 2. **Xoay lại Bot Token và webhook** nếu chúng từng bị đưa vào source công khai.
> 3. Cân nhắc chuyển token/webhook sang biến môi trường hoặc file cấu hình riêng.

---

## ✅ Kiểm thử

```bash
# 99 kiểm tra offline: nộp bài, AI, queue, auth, license, admin, slash
python "auto onluyen 2.0 - Termux.py" --self-test

# 38 kiểm tra parser cũ (MCQ, TF, rewrite, skip...)
python "auto onluyen 2.0 - Termux.py" --parse-test
```

Kết quả gần nhất:

| Hạng mục | Kết quả |
|---|---|
| Self-test | **99/99 PASS** |
| Parse-test | **38/38 PASS** |
| JS nhúng hợp lệ | 28/28 |
| Đăng ký slash command | 49/49 (API xác nhận) |
| Boot smoke | `/healthz` 200, gateway READY |

Các luồng cần trình duyệt/đăng nhập OnLuyen (làm bài, nộp bài thật) không chạy được offline — phần logic đã được kiểm thử, phần site cần chạy thực tế.

---

## 🧾 Những lỗi đã sửa

| # | Lỗi | Cách sửa |
|---|---|---|
| 1 | Nộp bài bấm lặp đúng một nút (header), không bao giờ tới nút trong phiếu trả lời | Liệt kê **mọi** control theo vùng (page/panel/dialog), mỗi nút bấm một lần, chờ thay đổi thật |
| 2 | Delay cứng 4 giây trước khi kiểm tra modal | Chờ điều kiện `enabled` + `hitOk`, trả về ngay khi sẵn sàng |
| 3 | Báo “đã nộp” giả khi `submit_lock` bận | Trả `False` + `submission_already_in_progress` |
| 4 | 6 thread nộp trùng khi mở dashboard | Kiểm tra `submit_lock` trước khi spawn; không đổi state trong lúc nộp |
| 5 | Chromium thoát ngay, không rõ lý do | Log stderr, retry 3 lần, dọn lock stale, nhận diện “forward”, trả port |
| 6 | AI stream “Đáp án:” bị coi là lỗi, retry 8 lần | Nhận diện phản hồi đang stream, chờ giá trị; phát hiện banner lỗi |
| 7 | Đăng xuất không xoá phiên trong SQLite | Xoá thật hàng `sessions` khi logout |
| 8 | Migration JSON hỏng xoá sạch DB | Abort nếu JSON lỗi, backup timestamp, không ghi đè DB có user |
| 9 | Mật khẩu gửi plaintext lên webhook đăng ký | Mặc định ẩn, bật bằng `ONLUYEN_WEBHOOK_SEND_PASSWORD=1` |
| 10 | Lệnh/nút Discord cho tất cả mọi người | Chỉ admin (owner/ADMINISTRATOR/role admin) |
| 11 | Mật khẩu admin nằm plaintext trong source | Chỉ lưu hash PBKDF2, username base64 |
| 12 | Mục quản trị lộ với user thường | Ẩn bằng `updateAdminKeyUI`, thẻ `hidden` |

---

## ❓ FAQ

<details>
<summary><b>Bot không trả lời / lệnh / không hiện?</b></summary>

1. Bot đã được mời vào server chưa? (`/bot_info` hoặc `/invite`)
2. Tool đang chạy bản mới chưa? Khởi động lại sau khi cập nhật.
3. Bạn có role admin / là chủ server / có ADMINISTRATOR?
4. Thử `/help` — nếu chưa thấy lệnh, đợi tool bắt `GUILD_CREATE` hoặc khởi động lại.
5. Xem `rukya_system.log` mục `[DISCORD]`.
</details>

<details>
<summary><b>Key đã cấp nhưng khách vẫn phải nhập?</b></summary>

Key được gắn ở trạng thái `pending_activation`; khi khách **đăng nhập tool** trên thiết bị, tool tự kích hoạt. Nếu khách dùng máy khác hoặc DB không dùng chung, cần `/approve_device` hoặc cấu hình `central_server_url`.
</details>

<details>
<summary><b>Nộp bài xong nhưng báo “chưa xác minh”?</b></summary>

Xem dòng `[SUBMIT-DIAG]` trong log tài khoản: nó ghi control nào đã bấm và lý do. Gửi log này kèm ảnh chụp để chỉnh selector theo DOM thực tế.
</details>

<details>
<summary><b>Chromium tự thoát?</b></summary>

Xem `logs/account_<N>_chrome.log`. Tool đã tự retry 3 lần và dọn profile lock; nếu vẫn lỗi, kiểm tra profile trong `browser_sessions/` có bị process khác giữ.
</details>

<details>
<summary><b>Webhook báo 404?</b></summary>

Tin nhắn cũ bị xoá — tool tự tạo lại tin mới và lưu message id mới.
</details>

---

## 🗺️ Roadmap

- [ ] Web dashboard dạng PWA cho điện thoại.
- [ ] Nhiều key / nhiều thiết bị cho một tài khoản.
- [ ] Đa ngôn ngữ (VI/EN) cho thông báo.
- [ ] Xuất báo cáo PDF/CSV theo tuần.
- [ ] Tự động cập nhật (auto-update) bản mới.

---

## 🤝 Đóng góp

1. Fork repo, tạo nhánh `feature/ten-tinh-nang`.
2. Giữ code trong **một file** hoặc tách module có kiểm thử.
3. Chạy `--self-test` trước khi gửi PR.
4. Mô tả rõ lỗi/tính năng + ảnh chụp log.

---

## 📄 License & miễn trừ

Dự án **private / nội bộ**. Không phân phối lại khi chưa có sự đồng ý của tác giả.

Công cụ hỗ trợ học tập, tự động hoá thao tác trên tài khoản **bạn sở hữu**. Người dùng chịu trách nhiệm tuân thủ điều khoản của OnLuyen.vn và pháp luật hiện hành. Tác giả không chịu trách nhiệm cho việc sử dụng sai mục đích.

---

<p align="center">
  <sub>Built with ☕ + Python · OnLuyen Studio v2.0 · 2026</sub>
</p>
