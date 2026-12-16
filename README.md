<p align="center">
  <img src="docs/banner.png" alt="OnLuyen Studio" width="100%">
</p>

<h1 align="center">OnLuyen Studio · v3.0.0</h1>

<p align="center">
  Trợ lý làm bài OnLuyen tự động · Tính điểm chuẩn GDPT 2025 · Quản lý License tập trung · Điều khiển qua Web & Discord
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-%3E%3D3.10-3776AB?logo=python&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/Windows%20%7C%20Linux%20%7C%20Termux-111827">
  <img alt="Discord" src="https://img.shields.io/badge/Discord-55%20l%E1%BB%87nh%20%2F-5865F2?logo=discord&logoColor=white">
  <img alt="Architecture" src="https://img.shields.io/badge/Modules-61%20files-16A34A">
</p>

<p align="center">
  <a href="docs/USER_GUIDE_VI.md">Hướng dẫn Tiếng Việt</a> ·
  <a href="docs/ARCHITECTURE.md">Kiến trúc v3</a> ·
  <a href="docs/SECURITY.md">Bảo mật</a> ·
  <a href="docs/RUNBOOK.md">Vận hành &amp; Termux</a> ·
  <a href="docs/UX_UI_BASELINE.md">Hiệu năng UI &amp; Sandbox</a> ·
  <a href="docs/CHANGELOG.md">Changelog</a>
</p>

---

## Giới thiệu v3.0.0 (`refactor/v3`)

**OnLuyen Tool v3.0.0** tách hoàn toàn kiến trúc file đơn `v2.0.2` (`18.671` dòng) sang cấu trúc gói Python chuẩn `onluyen/` (**61 tệp `.py`** thuộc 8 lớp: `utils`, `config`, `auth`, `ai`, `core`, `discord`, `export`, `update`, `web`), giữ nguyên khả năng tương thích dữ liệu & key cũ từ v2.0.2 nhưng an toàn, mượt và dễ bảo trì hơn.

---

## Cài đặt & Khởi chạy nhanh

### Windows
Nhấn đúp **`start.bat`** hoặc chạy qua PowerShell:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\build_assets.py
.\.venv\Scripts\python.exe run.py
```

### Linux / Android Termux
```bash
bash install.sh
bash start.sh
```
- Trình duyệt mở tại `http://127.0.0.1:8765/`.
- Kiểm tra chẩn đoán môi trường: `python run.py --doctor`
- Hoàn tác cập nhật khi cần: `python run.py --rollback`

---

## Điểm nổi bật trên v3.0.0

| Nhóm | Cải tiến chính |
|---|---|
| **Kiến trúc mô-đun** | 61 tệp `.py` dưới `onluyen/`, không tệp nào vượt quá `1.337` dòng; giữ tệp cầu nối `auto onluyen 2.0 - Termux.py` tương thích bộ cập nhật v2.0.2. |
| **Web UI & Windows Sandbox** | HTML/CSS/JS/Image tĩnh kèm `gzip`, `ETag`, `SSE /api/events`; probe GPU đồng bộ trong `<head>` tự bật `.lite-fx` khi chạy dưới SwiftShader / WARP (`--disable-gpu` đạt **58.5–62.8 FPS, 0 khung >50ms** ở cả Chrome và Edge). |
| **Mobile & Edge** | Bố cục không tràn ngang (`0px` overflow từ `360px` đến `1280px`), bottom-sheet trên màn hình nhỏ, ẩn icon mắt kép `::-ms-reveal` của Edge. |
| **Bảo mật** | Gỡ Bot Token khỏi code nguồn; tách bí mật vào `data/secrets.json`; nâng cấp Admin PIN lên PBKDF2 có salt (tự upgrade hash cũ); RBAC cho mọi route điều khiển; `/api/settings/export` mặc định ẩn bí mật và yêu cầu PIN Admin; rate-limit cho `/api/auth/login` và `/api/verify-access`. |
| **Discord Bot (55 lệnh `/`)** | 55 lệnh Tiếng Việt, tự ghép 11 kênh theo danh mục, upsert đúng 1 tin nhắn tiến độ/tài khoản, xuất Excel `.xlsx` 2 sheet (`TK_Tool` & `TK_OnLuyen`). |
| **Tính điểm GDPT 2025** | Trắc nghiệm `0.25đ`, Đúng/Sai `0.1/0.25/0.5/1.0đ`, Tự luận (không quá `10.0đ`), lưu bền vững biểu đồ đường cong SVG và bộ đếm qua mỗi phiên. |
| **Cập nhật an toàn** | Kiểm tra `manifest.json`, `min_python >= 3.10`, `rollout_percent`, xác minh SHA-256 trước khi thay tệp qua `staging/` và snapshot `releases/`. |

---

## Tài liệu dự án (`docs/`)

- [Hướng dẫn sử dụng Tiếng Việt](docs/USER_GUIDE_VI.md)
- [Kiến trúc hệ thống & phụ thuộc mô-đun](docs/ARCHITECTURE.md)
- [Bảo mật, phân quyền & xử lý rủi ro tồn đọng](docs/SECURITY.md)
- [Sổ tay vận hành Windows / Linux / Termux](docs/RUNBOOK.md)
- [Báo cáo hiệu năng UI Trước / Sau & Sandbox](docs/UX_UI_BASELINE.md)
- [Hướng dẫn đóng góp & tiêu chuẩn code](docs/CONTRIBUTING.md)
- [Nhật ký thay đổi](docs/CHANGELOG.md)
