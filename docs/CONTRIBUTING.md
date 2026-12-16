# Hướng dẫn Đóng góp & Phát triển (`docs/CONTRIBUTING.md`)

---

## 1. Quy ước nhánh Git

- **`main`**: giữ cố định ở bản ổn định **`v2.0.2`** (tag `v2.0.2`) cho tới khi chủ dự án duyệt phát hành. **Không push hoặc commit trực tiếp lên `main`.**
- **`refactor/v3`**: toàn bộ mã nguồn mô-đun v3, kiểm thử, công cụ build và tài liệu nằm trên nhánh này.

---

## 2. Thiết lập môi trường phát triển

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe tools\build_assets.py
```

---

## 3. Tiêu chuẩn chất lượng mã (Invariants)

1. **Ngưỡng kích thước mô-đun**: mọi tệp `.py` dưới `onluyen/` phải giữ `<= 1.500` dòng (cách ly ranh giới rõ ràng: `utils/`, `auth/`, `ai/`, `core/`, `discord/`, `export/`, `update/`, `web/`).
2. **Không `except:` trần và không nuốt lỗi thầm lặng**: luôn bắt ngoại lệ cụ thể (`(OSError, ValueError, sqlite3.Error, ...)`) hoặc ghi log có che bí mật khi cần xử lý dự phòng.
3. **Không đưa bí mật vào mã nguồn**: dùng `ConfigStore.get_secret()` / `set_secret()` (`data/secrets.json`) hoặc biến môi trường.
4. **Cập nhật tệp tĩnh**: sau bất kỳ chỉnh sửa nào trong `onluyen/web/static/`, **luôn chạy** `python tools/build_assets.py` để cập nhật `asset_manifest.json`.
5. **Tương thích Python 3.10+**: `ruff` kiểm tra cú pháp theo `target-version = "py310"` (tránh cú pháp chỉ có ở 3.12+ như backslash trong f-string `{...}`).

---

## 4. Bộ kiểm thử & Lint bắt buộc trước khi commit

```powershell
# 1. Lint & Style
.\.venv\Scripts\python.exe -m ruff check run.py "auto onluyen 2.0 - Termux.py" onluyen tools tests

# 2. Toàn bộ bộ kiểm thử (characterization, unit, integration, upgrade, e2e)
.\.venv\Scripts\python.exe -m pytest -v

# 3. Kiểm tra lỗ hổng thư viện
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```
