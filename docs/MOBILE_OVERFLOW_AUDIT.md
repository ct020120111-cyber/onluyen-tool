# Kiểm toán Tràn/Cắt Giao diện Mobile (`docs/MOBILE_OVERFLOW_AUDIT.md`)

> Kết quả đo trực tiếp trên phiên bản trước khi sửa (`refactor/v3` tại commit `6118dec`) bằng Playwright Chromium headless ở viewport `320`, `360`, `375`, `390`, `412`, `430`px ([`tests/mobile/before_audit.json`](../tests/mobile/before_audit.json) và ảnh chụp tại [`tests/mobile/screenshots/before/`](../tests/mobile/screenshots/before/)).

---

## 1. Vì sao bài kiểm thử cũ bỏ sót lỗi

1. **`body { overflow-x: hidden; }` che lỗi tràn** tại [`onluyen/web/static/css/base.css:16`](../onluyen/web/static/css/base.css#L16) (kèm `.wrap { overflow-x: clip; }` tại [`base.css:18`](../onluyen/web/static/css/base.css#L18)).
2. Khi `body` đặt `overflow-x: hidden`, trình duyệt cắt phăng nội dung tràn sang phải thay vì mở rộng tài liệu, nên `document.documentElement.scrollWidth` luôn bằng `window.innerWidth` (`390 === 390` ở mọi độ rộng `320–430px`)!
3. Vì bài test cũ (`test_desktop_responsive_workflows_and_zero_console_errors`) chỉ kiểm tra `scrollWidth - innerWidth <= 1`, nó báo `0px tràn ngang` trong khi thực tế có **242 đến 307 phần tử** có `getBoundingClientRect().right > clientWidth` hoặc `left < 0` bị cắt cụt trên màn hình!

---

## 2. Số liệu đo Trước khi sửa (`tests/mobile/before_audit.json`)

| Viewport | `scrollWidth` / `clientWidth` | `body.overflowX` | Số phần tử vượt khung | `#dock` & `#supportFab` chồng lấp? | Tọa độ `#dock` vs `#supportFab` |
|---:|---:|---|---:|---|---|
| `320×640` | `320 / 320` | `hidden` | **307** | **Có (`True`)** | dock `l=70..250`, fab `l=10..93` |
| `360×780` | `360 / 360` | `hidden` | **264** | **Có (`True`)** | dock `l=70..290`, fab `l=10..93` |
| `375×667` | `375 / 375` | `hidden` | **260** | **Có (`True`)** | dock `l=70..305`, fab `l=10..93` |
| `390×844` | `390 / 390` | `hidden` | **254** | **Có (`True`)** | dock `l=70..320`, fab `l=10..93` |
| `412×915` | `412 / 412` | `hidden` | **247** | **Có (`True`)** | dock `l=70..342`, fab `l=10..93` |
| `430×932` | `430 / 430` | `hidden` | **242** | **Có (`True`)** | dock `l=70..360`, fab `l=10..93` |

Theo từng tab tại `390×844`:
- `overview`: **254 phần tử tràn** (`DIV.appMain` giãn rộng tới **`680px`**, `right = 690px`).
- `stats`: **195 phần tử tràn** (`DIV.appMain` giãn rộng **`680px`**, `NAV#statsSubNav` **`536px`**).
- `logs`, `accounts`, `questions`, `settings` & các modal: **22–26 phần tử tràn** (chủ yếu từ `tabBtn` cuộn vượt khung ở top rail và `#compactPanel` khi ẩn bị `translate3d(-90px, ...)` đẩy sang `left: -30px`).

---

## 3. Bảng truy nguyên từng phần tử gây lỗi

| Mã | Selector gây lỗi | File CSS & Dòng | Thuộc tính / Nguyên nhân gốc | Cách sửa triệt để ở v3.0.1-mobile |
|---|---|---|---|---|
| **L8** | `body` | `base.css:16` | `overflow-x: hidden` che mọi lỗi tràn khỏi `scrollWidth`, cắt chữ thay vì để lộ tràn khi debug. | Gỡ `overflow-x: hidden` khỏi `body`; sửa mọi container gốc về `<= 100%` trước rồi chỉ giữ `overflow-x: clip` ở `html` làm lưới an toàn sau cùng. |
| **L2, L3, L6** | `.appShell`, `.appMain`, `.statsSection`, `.statsTable` | `base.css:138-139`, `dashboard.css:269,277-278,470` | Ở `<=900px`, `.appShell` chuyển sang `flex-direction: column`; `.statsSection` không có `min-width: 0; width: 100%`, còn `.statsTable { min-width: 640px }` (trực tiếp trong `#overviewScoreSection` & `#statsSubCounts`) làm phình toàn bộ `.appMain`, `#view-overview`, `#summaryCards`, `.quickActions`, `.u388-banner`, `#statsChartsGrid` lên **`680px`**! | Ép `width: 100%; max-width: 100%; min-width: 0` cho `.appShell`, `.appMain`, `.view`, `.statsSection`; đánh dấu `data-scroll-x="1"` và giữ `overflow-x: auto; max-width: 100%; contain: inline-size` cho `.statsTableWrap` để bảng cuộn nội bộ 100% không kéo rộng cha. |
| **L1** | `#tabs.u040-rail`, `.u040-nav`, `.tabBtn` | `base.css:141-201`, `dashboard.css:471-483,506-508` | Trên mobile giữ thành thanh ngang trên cùng (`overflow-x: auto`) nên các nút `.tabBtn` (đặc biệt "Hỏi & đáp") vượt mép phải (`right: 549px`) hoặc trôi sang trái (`left: -248px`), chưa chuyển sang bottom nav 5 mục. | Ở `<= 768px`, chuyển `#tabs` sang **bottom navigation cố định ở đáy** 5 mục (`Tổng quan`, `Nhật ký`, `Tài khoản`, `Hỏi & đáp`, `Thêm` mở bottom sheet chứa `Thống kê` + `Cài đặt`), vùng chạm `>= 48px`, `aria-current="page"`. |
| **L4** | `#dock.u459-dock`, `.u459-bs`, `.dockCount` | `base.css:365-396`, `dashboard.css:486,518` | `.dock.u459-dock` (specificity `(0,2,0)`) thắng `.dock` (`(0,1,0)`) giữ `white-space: nowrap`, `max-width: calc(100vw - 140px)` và nằm ngang 3 nút + chữ đè lên nội dung/KPI ở đáy. | Đặt dock ngay trên bottom nav (`bottom: calc(var(--bottom-nav-h) + 8px + env(safe-area-inset-bottom))`), mặc định **thu gọn thành pill nhỏ** (tiến độ + nút mở), chạm để mở bottom sheet nhỏ chứa đầy đủ *Kết thúc / Nộp đã chọn / Thu gọn*. |
| **L5** | `#supportFab` & `#backToTopBtn` | `dashboard.css:426-455,519-521` | `#supportFab` (`left: 10px; bottom: 12px`, `r=93`) đâm thẳng vào vùng của `#dock` (`l=70`, `bottom: 66px`), còn `#backToTopBtn` nằm góc phải dưới. | Chuyển `#supportFab` thành **FAB tròn chỉ icon (`48×48`)** đặt góc phải phía trên dock/bottom-nav; xếp `#backToTopBtn` thẳng cột ngay phía trên FAB (`gap >= 12px`); ẩn khi bàn phím ảo mở. |
| **L3 (banner)** | `.u388-banner`, `.scoreBreakdownLine` | `dashboard.css:153-162,261` | Kéo dãn theo `.appMain` 680px; hàng dot + 2 nút `< >` + text cạnh nhau thiếu `flex-wrap`. | Cho `.u388-banner` xuống dòng gọn trên mobile, chấm/nút điều hướng đặt dòng dưới gọn, text GDPT cho phép wrap tự nhiên (`overflow-wrap: anywhere`). |
| **L7 (header)** | `.pageHead`, `.licenseBanner`, `.notice` | `base.css:20-85`, `dashboard.css:501-505` | Chiếm ~`700px` từ đỉnh trước mới tới `Tổng quan tài khoản`; `.liveBadge` + `#themeToggle` bị đẩy xuống hàng thứ 3. | Mobile Header chỉ 1–2 hàng gọn (logo + tên + ver + nút `⋯` gom Kiểm tra cập nhật/Đăng xuất/Theme, chấm live gộp cạnh tên); `#licenseBanner` mặc định thu gọn dạng accordion 1 dòng; `.notice` rút gọn kèm nút `×` (nhớ trong `localStorage`). |
| **Khác (Tabs & Panel ẩn)** | `.statsSubNav`, `.statsSubBtn`, `#compactPanel` | `base.css:121`, `dashboard.css:264-268,402-415` | `statsSubNav` dài `536px` vì `white-space: nowrap`; `#compactPanel` lúc ẩn đặt `transform: translate3d(-90px, 28px, 0)` tạo `left = -30px`. | `.statsSubNav` bọc `flex-wrap` hoặc cuộn ngang `data-scroll-x="1"` nằm trọn trong `100%`; `#compactPanel` dùng `translate3d(0, 24px, 0) scale(.94)` khi đóng để bounding rect luôn `>= 0`. |
