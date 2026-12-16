# Bảng trạng thái kiểm thử môi trường thực & giả lập (`docs/REAL_DEVICE_TEST.md`)

Tài liệu này phân biệt minh bạch giữa các kịch bản **ĐÃ KIỂM THỬ THẬT** trên máy phát triển, các kịch bản **CHỈ GIẢ LẬP**, và các mục **CHƯA KIỂM THỬ THẬT** trên phần cứng rời trước khi mở rộng rollout từ `beta` sang `stable`.

| Hạng mục kiểm thử | Trạng thái | Điều kiện & Bằng chứng đo thực tế |
|---|---|---|
| Mobile Layout (`320, 360, 375, 390, 412, 430, 844x390` + Light/Dark/`lite-fx`) | **ĐÃ KIỂM THỬ THẬT** (Playwright Chromium) | `tests/mobile/test_layout_mobile.py` + ảnh `tests/mobile/screenshots/before/` vs `after/`; `0` phần tử tràn ngang, không chồng lấn Dock/FAB/Toast. |
| Chrome + Edge `--disable-gpu` Animation Smoothness | **ĐÃ KIỂM THỬ THẬT** (Chrome + Edge `--disable-gpu`) | `tests/e2e/test_ui_playwright.py`: `document.documentElement.classList.contains('lite-fx') === true`, `58.5–62.8 FPS`, `0` frame > `50ms`. |
| Nâng cấp thật `legacy/v2.0.2 -> shim v3 -> v3.0.0` (máy chủ giả lập cục bộ) | **ĐÃ KIỂM THỬ THẬT** (Real `legacy/` script + Mock HTTP) | `tests/upgrade/test_shim_v2_to_v3.py` (T1–T20): kiểm tra `len >= 10000`, `TOOL_VERSION`, backup `pre-v3-*`, SHA-256 zip, rollback + `/api/health`, Python < 3.10 fallback, zip traversal/symlink block. |
| Backend API & Extension Widget Contract (`/api/widget/*`, `/widget`, `/widget/pair`) | **ĐÃ KIỂM THỬ THẬT** (Live HTTP server + pytest) | `tests/integration/test_widget_api.py`: HMAC pairing key, reject remote host IP, legacy transition fallback & rotation. |
| Windows Sandbox OS (`OnLuyen.wsb` + Edge trong VM tách biệt) | **CHỈ GIẢ LẬP** (`--disable-gpu`) / Script smoke `tools/smoke_sandbox.ps1` sẵn sàng | Đã cung cấp `OnLuyen.wsb` & `tools/smoke_sandbox.ps1`; chưa khởi chạy VM Windows Sandbox thật trong phiên tự động. |
| Extension MV3 tải thực tế trên Chrome `app.onluyen.vn` live | **CHƯA KIỂM THỬ THẬT** (đã kiểm tra tĩnh JS + contract API) | Cần nạp unpacked `extensions/widget/` vào Chrome/Edge & mở bài thi thật để xác nhận selector Shadow DOM live. |
| Điện thoại Android / iPhone thật qua Wi-Fi LAN & PWA Home Screen | **CHƯA KIỂM THỬ THẬT** | Cần mở `http://<IP-LAN>:8765/widget` & `/` trên Chrome Android và Safari iOS để kiểm tra thêm bàn phím ảo thực tế. |
| Android Termux thật (ARM64 + `pkg install chromium`) | **CHƯA KIỂM THỬ THẬT** (`paths.py` & UI test chạy giả lập env `TERMUX_VERSION`) | Cần test chạy `install.sh` + `start.sh` trên thiết bị Termux thực tế. |
| Lighthouse Performance / Accessibility Audit | **CHƯA KIỂM THỬ THẬT** | Chưa cài Lighthouse CLI toàn cục; có thể chạy `npx lighthouse http://127.0.0.1:8765/ --preset=mobile` trên máy dev. |
