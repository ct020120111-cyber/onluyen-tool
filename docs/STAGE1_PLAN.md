# Thiết kế kiến trúc & kế hoạch tái cấu trúc v3 — `docs/STAGE1_PLAN.md`

> Tài liệu phục vụ **Cổng G2 + G1** theo mục `4.3`–`4.9` của `Prompt tai cau truc OnLuyen Tool v3.md`.

---

## 1. Sơ đồ kiến trúc đề xuất (luồng phụ thuộc một chiều)

```mermaid
flowchart TD
    SHIM["auto onluyen 2.0 - Termux.py<br/>(File cầu nối >=10KB, TOOL_VERSION='3.0.0')"] -->|chuyển tiếp CLI & env| RUN["run.py (Bootstrap stdlib)"]
    BAT["start.bat / start.sh"] --> RUN
    RUN -->|tạo/chạy .venv| APP["onluyen/__main__.py (App Supervisor)"]

    subgraph CoreModules["Luồng phụ thuộc 1 chiều (Q7)"]
        UTILS["onluyen/utils/<br/>logging, redact, paths, atomic, net, qr"]
        CONFIG["onluyen/config.py"]
        AUTH["onluyen/auth/<br/>db, passwords, users, licenses, device, cloud_sync"]
        AI["onluyen/ai/<br/>clients, web_ai, whisper_local, filters"]
        EXPORT["onluyen/export/xlsx.py"]
        CORE["onluyen/core/<br/>browser, cdp, account_worker, solvers/*, listening, submit, recorder, scoring"]
        DISCORD["onluyen/discord/<br/>gateway, commands, prefix, channels, components, snapshot"]
        UPDATE["onluyen/update/<br/>checker, downloader, verifier, installer, rollback, migrate_legacy"]
        WEB["onluyen/web/<br/>server, routes_api, routes_pages, routes_discord, security, static/, templates/"]
    end

    APP --> WEB
    APP --> DISCORD
    APP --> UPDATE
    WEB --> CORE
    WEB --> AUTH
    WEB --> EXPORT
    DISCORD --> CORE
    DISCORD --> AUTH
    DISCORD --> EXPORT
    CORE --> AI
    CORE --> AUTH
    CORE --> CONFIG
    EXPORT --> AUTH
    AI --> CONFIG
    AUTH --> CONFIG
    UPDATE --> UTILS
    CONFIG --> UTILS
```

### Mô hình đồng thời thống nhất (`4.7`):
- **Web server**: `ThreadingHTTPServer` (hỗ trợ keep-alive HTTP/1.1, SSE `/api/events`, nén gzip tài nguyên tĩnh, `shutdown()` sạch trong `<= 10s`).
- **Trạng thái chia sẻ**: gom toàn bộ biến mutable hiện tại (`ACCOUNTS`, `_DASHBOARD_SETTINGS`, `_UPDATE_STATE`, `_DISCORD_STATE`) vào `AppState` / Store có khóa rõ ràng, không dùng `global` rải rác.
- **Discord Gateway + Worker tài khoản + Recorder**: `threading.Thread` có tên cố định, đăng ký trong `ThreadSupervisor`, dùng `stop_event` tập trung để dừng từng ô độc lập hoặc thoát toàn bộ tiến trình (`Ctrl+C` / `SIGTERM`) sạch trong `<= 10s`.

---

## 2. Cấu trúc thư mục cuối cùng (`4.3`)

Giữ nguyên cấu trúc trong mục `4.3` (không đổi tên `auto onluyen 2.0 - Termux.py` cho shim):
- `auto onluyen 2.0 - Termux.py` (shim tương thích v2.0.2 -> v3)
- `run.py`, `start.bat`, `start.sh`, `requirements.txt`, `requirements-optional.txt`, `requirements-dev.txt`, `manifest.json`, `pyproject.toml`, `CHANGELOG.md`, `README.md`
- `legacy/auto onluyen 2.0 - Termux.py` (đã sao lưu nguyên bản, chỉ đọc)
- `onluyen/` (`__init__.py`, `__main__.py`, `config.py`, `bootstrap/`, `core/`, `ai/`, `auth/`, `discord/`, `web/` + `templates/` + `static/`, `export/`, `update/`, `utils/`)
- `tests/` (`characterization/`, `unit/`, `integration/`, `e2e/`, `mobile/`, `upgrade/`, `fixtures/legacy_v2/`)
- `docs/` (`AUDIT.md`, `LEGACY_UPDATER.md`, `STAGE1_PLAN.md`, `ARCHITECTURE.md`, `API.md`, `UPGRADE.md`, `MOBILE.md`, `TERMUX.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `THIRD_PARTY.md`, `OnLuyen.wsb`)
- `perf/` (`baseline_ui.json`, `baseline_tests.json`)

---

## 3. Bảng lựa chọn thư viện (`4.4` — dữ liệu PyPI thực tế ngày 14/12/2026)

| Hạng mục | Hiện tại | Đề xuất | Phiên bản pin | Lý do & Thông số cài | Termux | Rủi ro | Dự phòng |
|---|---|---|---|---|---|---|---|
| Web server | `ThreadingHTTPServer` (stdlib) | **Giữ + nâng cấp stdlib** (keep-alive, SSE, gzip) *(hoặc Waitress 3.0.2)* | `stdlib` *(Waitress `3.0.2`, 54.9 KB, 6 deps, ZPL-2.1, `>=3.9`)* | Stdlib = 0KB, 0 phụ thuộc, chạy trên mọi Python kể cả không mạng/Termux; tránh kéo 45 phụ thuộc của FastAPI (`>=3.11`). | Chạy sẵn (stdlib/pure-Python) | Tự quản header HTTP/1.1 & SSE | Chuyển sang `waitress==3.0.2` (WSGI chuẩn) |
| Routing / templating | Regex `if/elif` + chuỗi HTML | **Router bảng thuần Python** + tệp HTML/static + script build hash bằng Python | `stdlib` (`string.Template` / escape chặt) | Không kéo Jinja2 nếu không cần, giữ chế độ "chạy không cần build step". | Chạy sẵn | Tự kiểm escape HTML (XSS) | `Jinja2` (`pure-Python`) |
| HTTP client | `urllib.request` | **Bọc `http.client`/`urllib` chuẩn** thành `utils/net.py` (retry, timeout, pool) *(hoặc `httpx==0.29.0`, 71.8 KB, 12 deps, BSD-3, `>=3.10`)* | `stdlib` | API gọi ít và tuần tự/thread pool nhẹ; giữ stdlib giúp shim/bootstrap/app chạy cực nhanh, cài `<= 3s`. | Chạy sẵn | Xử lý HTTP/2 nếu cần sau | `httpx==0.29.0` |
| WebSocket (CDP, Discord) | Client RFC-6455 tự viết (`CDP`, `_discord_bot_worker`) | **Giữ & tách module chuẩn hóa RFC-6455** (`core/cdp.py`, `discord/gateway.py`) | `stdlib` | `websockets==17.4` đòi hỏi `>=3.11` (207.9 KB); wrapper RFC-6455 hiện có đã chạy ổn, chỉ cần thêm ping/pong/timeout tường minh. | Chạy sẵn | Lỗi phân mảnh frame hiếm gặp | `websockets` (pin theo phiên bản Python hỗ trợ) |
| Điều khiển trình duyệt (CDP) | CDP thuần | **Giữ & bọc class `CDP` thống nhất** | `stdlib` | Tốc độ cao, hỗ trợ gắn/tái sử dụng Chrome đang mở qua `DevToolsActivePort`. | Hoạt động qua Chromium remote debug (nếu hỗ trợ) | Selector OnLuyen đổi | Gom selector vào JSON cấu hình + fallback |
| Discord | Gateway + REST tự viết | **Giữ & tách `onluyen/discord/*`** | `stdlib` | Toàn bộ 55 slash command, upsert 1 tin, chuẩn hóa kênh đã ổn định; `discord.py` kéo `aiohttp` + C deps nặng trên Termux. | Chạy sẵn | Discord Gateway opcode đổi | Bổ sung unit test giả lập gateway |
| Xuất `.xlsx` | ZIP/XML thuần Python (`5738–5884`) | **Giữ xuất thuần Python**; dùng `openpyxl==3.1.5` (245 KB, 1 dep, MIT, `>=3.8`) trong **dev test** | Runtime: `stdlib`; Dev test: `openpyxl==3.1.5` | Theo quy tắc 4.4.5 không thay code ổn khi không có lợi ích; dùng `openpyxl` ở pytest để đọc/đối chiếu từng ô độc lập. | Chạy sẵn | Ít style nâng cao | `XlsxWriter==3.3.6` (190 KB, 0 deps, pure-Python) |
| Mật khẩu / Crypto | `hashlib.pbkdf2_hmac` + `hmac` | **Giữ `hashlib`/`hmac`/`secrets`** | `stdlib` | Bảo đảm 100% tương thích mật khẩu v2.0.2 & `compare_digest`. | Chạy sẵn | Cần nâng vòng lặp từ từ | Đánh dấu phiên bản hash trong chuỗi lưu |
| Cấu hình | `dict` JSON | **`dataclass` thuần + schema validator** (`pydantic==2.14.4` yêu cầu Rust/wheel) | `stdlib` (`dataclasses`) | Tránh `pydantic-core` cần Rust biên dịch nếu thiếu wheel trên Termux arm64 lạ; `dataclass` đủ nhẹ và chặt. | Chạy sẵn | Viết tay hàm validate kiểu | `pydantic==2.14.4` (`>=3.10`) |
| Log | `print` + ghi file tay | **`logging` chuẩn + `RotatingFileHandler` + bộ lọc `redact`** | `stdlib` | Có sẵn trong stdlib, hỗ trợ xoay vòng file theo MB. | Chạy sẵn | Xoay vòng file trên Windows khi khóa file | `Concurrent` handler hoặc flush gọn |
| QR code LAN | Chưa có | **`segno==1.6.6`** | `segno==1.6.6` (74.7 KB wheel, 1 dep nhẹ, pure-Python, `>=3.5`) | Siêu nhẹ, pure-Python 100%, in tốt cả ASCII terminal lẫn SVG/PNG cho Dashboard. | **Pure-Python** (rất tốt) | Gần như bằng 0 | `qrcode==8.2` (44.9 KB, 3 deps) |
| Tùy chọn (AI Audio) | `faster_whisper` lazy import | Đưa vào `requirements-optional.txt` | Pin riêng khi cài | Rất nặng (PyTorch/CTranslate2/CUDA), KHÔNG cài mặc định. | **Không khả thi** | Hết RAM/lỗi build | Ẩn trong UI Termux + dùng Gemini/Groq API |
| Kiểm thử & Lint (Dev) | Script nội bộ | `pytest`, `pytest-cov`, `ruff`, `playwright`, `pip-audit` | `pytest==9.2.0`, `pytest-cov==7.1.0`, `ruff==0.17.7`, `playwright==1.66.0`, `pip-audit==2.10.1` | Chỉ cài qua `requirements-dev.txt` khi phát triển/CI; lưu ý `playwright` (37.3 MB) & `ruff` (9.4 MB) có binary wheel. | Không cài trên máy user | Kích thước Playwright | `unittest` thuần vẫn chạy được characterization tests |

> **Kết luận cài đặt Runtime cho người dùng cuối**: Chỉ có **`segno==1.6.6`** (74.7 KB, pure-Python) ở `requirements.txt` (thêm tùy chọn nhỏ nếu cần)! Thời gian cài mới siêu nhanh (`~2–4 giây`), chạy 100% ổn định trên Windows, Linux, Windows Sandbox và Termux!

---

## 4. Ma trận tương thích nền tảng (`4.5`)

| Tính năng | Windows 10/11 | Linux | Termux (Android) | Windows Sandbox | Ghi chú hiển thị UI |
|---|---|---|---|---|---|
| Dashboard Web (`http://127.0.0.1:8765`) | Đầy đủ | Đầy đủ | Đầy đủ (`0.0.0.0`) | Đầy đủ | Giữ nguyên |
| Điều khiển Chrome/Edge (CDP) | Chrome / Edge | Chrome / Chromium | Chromium qua `pkg` + `termux-x11` hoặc headless; **không** dùng Chrome Android APK thường do thiếu port CDP | Edge có sẵn | Termux không có X11/Chromium -> hiện hướng dẫn `pkg install chromium` hoặc dùng chế độ theo dõi LAN |
| Quay màn hình (`_MJPEGAVIWriter`) | Đầy đủ | Đầy đủ (nếu có CDP) | Phụ thuộc Chromium CDP | Đầy đủ | Khóa nút quay kèm lý do nếu không mở được CDP |
| Discord Bot Gateway | Đầy đủ | Đầy đủ | Đầy đủ (`termux-wake-lock`) | Đầy đủ | Hỗ trợ `ONLUYEN_DISABLE_DISCORD=1` |
| Whisper cục bộ (`faster_whisper`) | Đầy đủ (cài tùy chọn) | Đầy đủ | **Không khả thi** (CTranslate2/RAM) | Không khuyến nghị | Vô hiệu hóa lựa chọn "Local Whisper" trên Termux kèm lý do, chuyển fallback Gemini/Groq |
| Thông báo Desktop / PWA | PowerShell toast + Web Notification | Web Notification | Web Notification / PWA + `termux-api` | Web Notification | Tự chọn cơ chế hợp lệ theo OS |
| Tự mở trình duyệt lúc boot | `webbrowser` / `os.startfile` | `xdg-open` | `termux-open-url` (nếu có) | Mở Edge | Cho phép tắt qua `--no-browser` |
| Tạo `.venv` | `venv` stdlib | `venv` (fallback `virtualenv`/`--user` nếu thiếu `python3-venv`) | `venv --system-site-packages` | `venv` stdlib | `--doctor` báo trạng thái |

---

## 5. Kế hoạch di chuyển theo mô hình Strangler (`4.8` & ước lượng)

| Thứ tự | Khối module | Độ khó | Rủi ro chính | Tiêu chí xong |
|---:|---|---|---|---|
| 1 | `utils` (`logging_setup`, `redact`, `paths`, `atomic`, `net`, `qr`) | Dễ | Mất dòng log khi crash / rò secret | Unit test redact fuzz + atomic crash test xanh |
| 2 | `config` (Schema + env override + tách `secrets`) | Dễ | Đọc nhầm `dashboard_settings.json` cũ | Nạp config cũ + không lộ secret khi export mặc định |
| 3 | `auth` (`db` + migration SQLite `user_version` + `passwords` + `licenses` + `device` + `cloud_sync`) | Khó | Đổi thuật toán `device_id`/PBKDF2 làm mất key | Test đối chiếu hash/key/device_id bản cũ + concurrent SQLite xanh |
| 4 | `scoring` & `ai/filters` | Dễ | Sai lệch làm tròn điểm GDPT 2025 | 38 parse-test + 60 ca biên + GDPT 2025 xanh >= 90% cov |
| 5 | `export/xlsx` | Dễ | Lệch XML sheet/Unicode Tiếng Việt | Đối chiếu từng ô bằng `openpyxl` khớp 100% |
| 6 | `web` (Server + API + tách `templates/` & `static/` + PWA + mobile + `lite-fx`) | Khó | Hỏng layout/chuyển cảnh/regression Sandbox | Snapshot JSON khớp + Playwright desktop/mobile + no long task > 50ms |
| 7 | `core` (`browser`, `cdp`, `solvers/*`, `listening`, `submit`, `recorder`, `account_worker`) | Khó | Selector OnLuyen / lock profile / đóng tiến trình | Integration test server HTML giả + tắt sạch <= 10s |
| 8 | `ai` (`clients`, `web_ai`, `whisper_local`) | Vừa | Timeout/streaming bị cắt giữa chừng | Mock HTTP server + lọc refusal/partial xanh |
| 9 | `discord` (`gateway`, `commands` 55 lệnh, `prefix`, `channels`, `components`, `snapshot`) | Khó | Rate limit 429, trùng slash command, mất upsert | Mock Discord API + test 55 lệnh + upsert edit xanh |
| 10 | `update` (`checker`, `downloader`, `verifier`, `installer`, `rollback`, `migrate_legacy`) + Shim | Rất khó | Shim không qua kiểm tra `>=10KB` / `TOOL_VERSION` / `def main(` của v2.0.2; rollback hỏng dữ liệu | UP1–UP7 upgrade simulation + mọi ca lỗi (mất mạng/SHA sai/DB lỗi) xanh |
| 11 | `bootstrap` (`run.py`, `start.bat`, `start.sh`, `--doctor`, Termux) | Vừa | Thiếu `python3-venv` / lỗi mạng PyPI / double launch | Clean install Windows Sandbox + Linux + test mất mạng/port bận xanh |
