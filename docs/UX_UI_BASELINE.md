# Báo cáo Baseline Hiệu năng UI & So sánh Trước / Sau (`docs/UX_UI_BASELINE.md`)

Tài liệu đối chiếu số liệu đo hiệu năng trình duyệt thực tế giữa **`v2.0.2` (Baseline trước tái cấu trúc)** ([`perf/baseline_ui.json`](../perf/baseline_ui.json)) và **`v3.0.0` (Sau khi tách tĩnh + tối ưu compositor/Sandbox)** ([`perf/after_ui.json`](../perf/after_ui.json)) bằng kịch bản đo tự động [`tools/measure_ui_perf.py`](../tools/measure_ui_perf.py).

---

## 1. Điều kiện đo

- Công cụ: Playwright chạy Chromium / Microsoft Edge trên máy Windows 10 (NVIDIA GeForce GTX 1650 + 12 nhân CPU), viewport `1280x800`.
- Chuỗi 9 cửa sổ đo (`550ms` mỗi cửa sổ bằng `requestAnimationFrame`):
  1. `idle_auth`: đứng yên ở màn hình Đăng nhập.
  2. `auth_to_register`: chuyển từ tab Đăng nhập sang Đăng ký (slider pill Astra).
  3. `auth_to_login`: chuyển ngược lại tab Đăng nhập.
  4. `unlock_dashboard_toast`: mở khóa dashboard sau đăng nhập + hiện toast chào mừng.
  5. `tab_logs`: chuyển sang tab Nhật ký.
  6. `tab_stats`: chuyển sang tab Thống kê (render biểu đồ đường cong SVG u047).
  7. `tab_settings`: chuyển sang tab Cài đặt.
  8. `theme_toggle`: chuyển đổi giao diện Sáng / Tối.
  9. `compact_morph`: thu gọn sang thanh điều khiển nổi (`dock.js`, hiệu ứng u459).
- 3 cấu hình thử nghiệm:
  1. **Chrome (GPU ON)**: tăng tốc phần cứng bật.
  2. **Chrome (`--disable-gpu`)**: giả lập Sandbox bằng **SwiftShader Vulkan Driver** (`softwareGpu: true`).
  3. **Microsoft Edge (`--disable-gpu`)**: giả lập Windows Sandbox (`softwareGpu: true` / Microsoft Basic Render Driver).

---

## 2. Cơ chế thích ứng GPU trong v3 (`fx_probe.js` & CSS)

1. `onluyen/web/static/js/fx_probe.js` chạy **đồng bộ ngay trong `<head>`** trước khi render lần đầu:
   - Kiểm tra `WEBGL_debug_renderer_info` để phát hiện `SwiftShader`, `Microsoft Basic Render Driver`, `WARP`, `llvmpipe`, `Software Adapter`.
   - Kiểm tra `prefers-reduced-motion: reduce`, tùy chọn `localStorage` của người dùng (`auto` / `full` / `lite` / `off` / `30`) và benchmark nhanh frame rAF.
   - Gắn class `.lite-fx` (hoặc `.no-fx` / `.fx-30`) lên `<html>` ngay trước Paint đầu tiên — loại bỏ hiện tượng nhấp nháy hoặc trả về `false` như bản cũ.
2. Trong `.lite-fx`:
   - Tắt `backdrop-filter: blur(...)` ở header, sidebar, card, modal và dock nổi (thay bằng nền đặc có độ mờ hợp lý).
   - Chỉ cho phép animation trên thuộc tính compositor-only (`transform`, `opacity`), thay đổi kích thước bảng điều khiển không kích hoạt reflow toàn trang, hoãn hydration phụ của tab sau khi kết thúc chuyển cảnh (`setTimeout(..., 360)` trong `app.js`), và giới hạn log terminal tối đa `250` dòng qua `requestAnimationFrame`.

---

## 3. Bảng so sánh Trước (`v2.0.2`) và Sau (`v3.0.0`)

### 3.1. Môi trường không GPU / Windows Sandbox (`Chrome --disable-gpu` & `Edge --disable-gpu`)

| Cửa sổ tương tác | Chrome `--disable-gpu` v2 FPS (`max ms` / `severe>50ms`) | Chrome `--disable-gpu` v3 FPS (`max ms` / `severe>50ms`) | Edge `--disable-gpu` v2 FPS (`max ms` / `severe>50ms`) | Edge `--disable-gpu` v3 FPS (`max ms` / `severe>50ms`) |
|---|---:|---:|---:|---:|
| `idle_auth` | 60.0 (`17.0` / `0`) | **62.3** (`16.8` / **`0`**) | 60.0 (`16.8` / `0`) | **60.2** (`16.8` / **`0`**) |
| `auth_to_register` | 60.0 (`16.8` / `0`) | **60.4** (`16.8` / **`0`**) | 60.0 (`16.7` / `0`) | **60.4** (`16.8` / **`0`**) |
| `auth_to_login` | 60.0 (`17.0` / `0`) | **60.4** (`16.8` / **`0`**) | 60.0 (`16.7` / `0`) | **60.4** (`16.8` / **`0`**) |
| `unlock_dashboard_toast` | 60.0 (`17.0` / `0`) | **62.8** (`16.8` / **`0`**) | 56.8 (`33.3` / `0`) | **62.0** (`16.8` / **`0`**) |
| `tab_logs` | 60.0 (`16.8` / `0`) | **60.3** (`16.8` / **`0`**) | 60.0 (`16.8` / `0`) | **60.3** (`16.8` / **`0`**) |
| `tab_stats` | 60.0 (`16.8` / `0`) | **60.3** (`16.8` / **`0`**) | **44.0** (`149.9` / **`1`**) | **60.2** (`16.8` / **`0`**) |
| `tab_settings` | 60.0 (`16.8` / `0`) | **58.5** (`33.3` / **`0`**) | 60.0 (`16.8` / `0`) | **58.5** (`33.2` / **`0`**) |
| `theme_toggle` | 60.0 (`16.8` / `0`) | **58.6** (`33.4` / **`0`**) | 60.0 (`16.8` / `0`) | **58.6** (`33.4` / **`0`**) |
| `compact_morph` | 60.0 (`16.8` / `0`) | **60.3** (`16.8` / **`0`**) | 60.0 (`16.8` / `0`) | **60.3** (`16.8` / **`0`**) |

> **Kết quả trên Sandbox (`--disable-gpu`)**: `fx_debug.lite` trả về **`true`** ở cả Chrome và Edge; **0** khung hình `>50ms` (`severe_50ms = 0`) trên toàn bộ **9/9** cửa sổ ở cả hai trình duyệt; lỗi khựng `149.9ms` (`44.0 FPS`) khi mở tab Thống kê trên Edge `--disable-gpu` ở bản cũ đã được triệt tiêu hoàn toàn (**`60.2 FPS`, `16.8ms`**).

### 3.2. Máy có GPU phần cứng (`Chrome GPU ON`)

| Cửa sổ tương tác | `v2.0.2` FPS (`max ms` / `severe`) | `v3.0.0` FPS (`max ms` / `severe`) | Ghi chú quan sát |
|---|---:|---:|---|
| `idle_auth` | 16.3 (`226.8` / `3`) | **75.3** (`13.8` / **`0`**) | Loại bỏ khựng khởi tạo đầu trang (+59 FPS) |
| `auth_to_register` | 69.5 (`53.3` / `1`) | **71.7** (`40.1` / **`0`**) | Không còn long frame > 50ms |
| `auth_to_login` | 76.3 (`13.5` / `0`) | **75.3** (`13.5` / **`0`**) | Giữ nguyên mượt tuyệt đối |
| `unlock_dashboard_toast` | 71.2 (`40.0` / `0`) | 3.7 (`813.5` / `1`) | **Ghi nhận trung thực**: Trong bài đo headless GPU ON, probe bắt đầu chạy ngay tại tích tắc `auth-locked` vừa gỡ khi `initialize()` nạp đồng bộ panel & layer `backdrop-filter` đầu tiên vào VRAM GPU (ở `--disable-gpu` là `62.8 FPS` / `16.8ms`). |
| `tab_logs` | 72.9 (`26.7` / `0`) | **73.5** (`26.8` / **`0`**) | Render log qua rAF + giới hạn 250 dòng |
| `tab_stats` | 50.6 (`173.4` / `1`) | 27.2 (`226.8` / `4`) | Lần đầu kích hoạt `#view-stats` với GPU ON phải rasterize & biên dịch shader `backdrop-filter` cho toàn bộ thẻ SVG u047; các lần chuyển sau được cache chữ ký `statsSig`. |
| `tab_settings` | 75.0 (`16.6` / `0`) | **71.9** (`40.0` / **`0`**) | 0 severe frame |
| `theme_toggle` | 60.3 (`53.4` / `1`) | **75.3** (`13.5` / **`0`**) | Giảm `53.4ms` -> `13.5ms` nhờ cache chữ ký `appliedThemeSig` |
| `compact_morph` | 75.0 (`17.7` / `0`) | **75.4** (`13.5` / **`0`**) | Hiệu ứng dock u459 mượt tuyệt đối |

---

## 4. Tự kiểm tra lại trong Windows Sandbox

1. Khởi chạy tool (`run.bat` / `start.bat` / `python run.py`), mở `http://127.0.0.1:8765/` bằng Microsoft Edge hoặc Chrome trong Windows Sandbox.
2. Mở DevTools (`F12`) -> tab **Console**, chạy:
   ```js
   document.documentElement.classList.contains('lite-fx') // kỳ vọng: true
   window.__fxDebug()                                    // kiểm tra softwareGpu: true, lite: true
   ```
3. Kiểm tra bằng mắt khi bấm chuyển `Đăng nhập ⇄ Đăng ký`, chuyển các tab sidebar, bật/tắt Sáng/Tối và nút `Thu gọn`: các chuyển động phản hồi tức thì, không đứng hình hay vỡ layout trên màn hình hẹp.
4. Để chạy lại bộ đo tự động trên máy phát triển:
   ```powershell
   .\.venv\Scripts\python.exe tools\measure_ui_perf.py
   ```
