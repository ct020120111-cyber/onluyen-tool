# Khảo sát cơ chế cập nhật cũ (v2.0.2) — `docs/LEGACY_UPDATER.md`

> Nguồn đối chiếu: `legacy/auto onluyen 2.0 - Termux.py` (SHA256: `FABAD6DAB9E386078CB3B9118D8D6977F598C970A2D10122BFCDDB57A1FE4CAF`, 18.671 dòng, `TOOL_VERSION = '2.0.2'`).

---

## U1. Endpoint GitHub, nhánh, tên file, header và timeout

- **Constants** (`L221-L224`):
  - `TOOL_VERSION = '2.0.2'`
  - `GITHUB_REPO_URL = 'https://github.com/ct020120111-cyber/onluyen-tool'`
  - `GITHUB_RAW_URL = 'https://raw.githubusercontent.com/ct020120111-cyber/onluyen-tool/main/auto%20onluyen%202.0%20-%20Termux.py'`
  - `GITHUB_COMMITS_API = 'https://api.github.com/repos/ct020120111-cyber/onluyen-tool/commits/main'`
- **Nhánh mặc định**: `main`.
- **Tên file tải về**: `auto onluyen 2.0 - Termux.py` tại thư mục gốc repo.
- **Query / Header gửi đi** (`_github_fetch_text`, `L7194-L7201`, `_check_github_update`, `L7214`):
  - Raw script thêm cache-buster: `GITHUB_RAW_URL + '?t=%d' % int(time.time())`.
  - Headers:
    - `User-Agent: OnLuyenUpdater/<TOOL_VERSION>`
    - `Cache-Control: no-cache`
    - `Pragma: no-cache`
- **Timeout**:
  - Startup check (`_startup_auto_update`, `L7393`): `timeout=6` giây; apply (`L7402`): `timeout=15` giây.
  - Web API `POST /api/update/check` (`L17972`): `timeout=12` giây.
  - Web API `POST /api/update/apply` (`L17976`): `timeout=15` giây.
  - Commits API (`L7225`): `timeout=max(5, timeout // 2)`.

---

## U2. Cách so sánh phiên bản và hash

- **Hàm đọc phiên bản từ xa** (`_extract_remote_tool_version`, `L7188-L7191`):
  - Regex: `r"(?m)^\s*TOOL_VERSION\s*=\s*['\"]([^'\"]+)['\"]"` -> gọi `clean(...)`.
  - **Quan trọng**: Bản cũ tìm **`TOOL_VERSION`**, không tìm `APP_VERSION`.
- **Hàm so sánh** (`_parse_version_tuple`, `L7180-L7185`):
  - `re.findall(r'\d+', str(ver or ''))[:6]` chuyển sang `int`, pad thêm `0` cho đủ độ dài tối thiểu 3 phần tử -> trả về `tuple[int, ...]`.
  - Ví dụ: `'2.0.2'` -> `(2, 0, 2)`; `'3.0.0'` -> `(3, 0, 0)`.
- **Điều kiện kết luận `has_update`** (`L7213, L7220, L7232-L7242`):
  - Chuẩn hóa xuống dòng `\r\n` -> `\n` rồi tính `sha256` file cục bộ và file từ xa.
  - Nếu `not same_content`:
    1. `remote_ver` khác rỗng và `_parse_version_tuple(remote_ver) > _parse_version_tuple(TOOL_VERSION)` -> `has_update = True`.
    2. Hoặc `remote_t == local_t` và `saved_commit_sha` (trong `dashboard_settings.json` khóa `last_github_commit_sha`) khác rỗng và khác `commit_sha` (12 ký tự đầu từ Commits API) -> `has_update = True`.
  - Lưu ý khi gọi từ web UI `POST /api/update/apply`: mặc định `force=payload.get('force', True)` (`L17976`), cho phép áp dụng kể cả khi chỉ khác hash.

---

## U3. Bước kiểm tra bắt buộc trước khi chấp nhận tải về

Trong `_check_github_update` (`L7216-L7218`) và `_apply_github_update` (`L7302-L7305`):
1. **Độ dài tối thiểu**: `len(remote_text) >= 10000` (nếu `< 10000` ký tự -> `ValueError('Tệp tải về từ GitHub không đúng định dạng tool.')`).
2. **Dấu hiệu bắt buộc**: `'def main(' in remote_text` (phải xuất hiện chuỗi nguyên văn này).
3. **Biên dịch thành công**: `compile(remote_text, 'github_remote.py', 'exec')` và `compile(remote_text, str(dest), 'exec')` không sinh `SyntaxError` trên phiên bản Python đang chạy.

> **Lưu ý sống còn cho File Cầu Nối (Shim) ở v3**: Nếu shim ngắn hơn 10.000 ký tự, v2.0.2 sẽ từ chối tải về. Shim cần giữ kích thước `>= 10.000` ký tự (kể cả bằng docstring/comment mô tả) và chứa `def main(` và `TOOL_VERSION = '3.0.0'`.

---

## U4. Cách thay thế file trên đĩa

Trong `_apply_github_update` (`L7307-L7340`):
- Xác định `dest = Path(target_path or __file__).resolve()`.
- `backup_path = dest.with_name(dest.name + '.bak')` (`auto onluyen 2.0 - Termux.py.bak`).
- `tmp_path = dest.with_name(dest.name + '.update.tmp')` (`auto onluyen 2.0 - Termux.py.update.tmp`).
- Nếu `keep_backup=True`: ghi toàn bộ byte cũ sang `.bak`.
  - **CẢNH BÁO**: `_startup_auto_update()` (`L7402`) và `POST /api/update/apply` (`L17976`) đều mặc định truyền **`keep_backup=False`** -> xóa mất file `.bak` sau khi thay thế xong!
- Ghi `remote_text` UTF-8 vào `tmp_path`, sau đó `os.replace(str(tmp_path), str(dest))`. Nếu gặp `PermissionError`, fallback ghi trực tiếp vào `dest` rồi xóa `tmp_path`.
- Cập nhật `dashboard_settings.json`: lưu `last_github_commit_sha` và `last_github_version`.

---

## U5. Cách khởi động lại tiến trình

Trong `_restart_current_process(delay=0.0)` (`L7349-L7383`):
- Thiết lập `_DISCORD_STOP_EVENT.set()`, `_DISCORD_SYNC_EVENT.set()`, dừng toàn bộ worker tài khoản đang chạy (`_stop_account`), shutdown/close `_ACTIVE_HTTP_SERVER`.
- Clone `os.environ` và gắn `env['ONLUYEN_JUST_UPDATED'] = '1'`.
- Tạo `cmd = [sys.executable, str(Path(__file__).resolve())] + [a for a in sys.argv[1:] if a not in ('--self-test', '--parse-test')]`.
- Trên **Windows** (`os.name == 'nt'`): gọi `subprocess.Popen(cmd, env=env, cwd=str(Path(__file__).resolve().parent))` rồi thoát tiến trình cũ bằng `os._exit(0)`.
- Trên **POSIX / Termux**: gọi `os.execvpe(sys.executable, cmd, env)`.

---

## U6 & U7. Điều kiện bỏ qua và tần suất kiểm tra

- **Bỏ qua** (`_startup_auto_update`, `L7387-L7391`):
  - `os.environ.get('ONLUYEN_JUST_UPDATED') == '1'` -> chỉ gọi `_cleanup_update_artifacts()` (xóa `.bak` và `.update.tmp`) rồi return.
  - `os.environ.get('ONLUYEN_DISABLE_AUTO_UPDATE') == '1'` hoặc `'--no-update' in sys.argv`.
  - Khi chạy `--self-test` hoặc `--parse-test` (do `main()` kiểm tra hai cờ này trước `_startup_auto_update()` ở `L18610-L18614`).
- **Tần suất**: Tự động kiểm tra **một lần duy nhất lúc khởi động** (trước `_ensure_runtime_ready()` và trước HTTP server); khi đang chạy chỉ kiểm tra/cập nhật khi người dùng bấm nút trong Cài đặt (`POST /api/update/check`, `POST /api/update/apply`).

---

## U8. Trường hợp lỗi đã xử lý và chưa xử lý

- **Đã xử lý**: Lỗi mạng/HTTP được bắt trong `_check_github_update` -> trả `ok=False`, `_startup_auto_update` chỉ in cảnh báo và cho tool chạy tiếp bản hiện tại. Lỗi cú pháp hoặc `< 10KB` không ghi đè file gốc.
- **Chưa xử lý / Rủi ro**:
  1. Không xác minh chữ ký hay SHA256 của file từ GitHub đối với một manifest độc lập (tin hoàn toàn vào HTTPS raw URL).
  2. Vì `keep_backup=False` khi tự cập nhật lúc khởi động, bản v2.0.2 cũ bị xóa sạch trước khi shim v3 chạy; nếu shim v3 cần rollback về v2.0.2 thì shim phải có khả năng giữ/tải lại tag `v2.0.2` từ GitHub hoặc lưu sẵn bản dự phòng khi nâng cấp từ các phiên bản sau.
  3. Trong `_apply_github_update`, sau `os.replace` bản mới phải tương thích mọi cờ/env truyền qua `_restart_current_process` (đặc biệt `ONLUYEN_JUST_UPDATED=1`).
  4. Không kiểm tra xem có tiến trình khác đang chạy cùng thư mục hay không (`run.lock` chưa có).

---

## U9. Kết luận thiết kế để v2.0.2 nâng cấp được lên v3

Để người dùng đang chạy v2.0.2 tự động nâng cấp lên v3 thông qua `GITHUB_RAW_URL`:
1. Trên nhánh `main` của `ct020120111-cyber/onluyen-tool`, file `auto onluyen 2.0 - Termux.py` PHẢI là **File Cầu Nối (Bootstrap Shim)** viết bằng stdlib thuần (tương thích Python `>= 3.9` trở lên).
2. File cầu nối PHẢI thỏa đủ 5 điều kiện của v2.0.2:
   - Giữ đúng đường dẫn/tên `auto onluyen 2.0 - Termux.py`.
   - Khai báo `TOOL_VERSION = '3.0.0'` ở dòng cấp module (kèm `APP_VERSION = '3.0.0'`).
   - Có hàm `def main(argv=None):` chứa chuỗi literal `'def main('`.
   - Kích thước nguồn `>= 10.000` ký tự và `compile(..., 'exec')` sạch trên Python mục tiêu.
   - Nhận được `ONLUYEN_JUST_UPDATED=1` (xóa `.bak`/`.update.tmp` còn sót, KHÔNG lặp vô hạn) và chuyển tiếp toàn bộ cờ/biến môi trường (`--no-update`, `PORT`, `HOST`, `ONLUYEN_DISABLE_DISCORD`, v.v.).
3. Trước khi đẩy shim lên `main`, gắn tag `v2.0.2` trên commit hiện tại và đính kèm bản zip v3 + `manifest.json` + SHA256 vào GitHub Release hoặc nhánh thử nghiệm để shim tải đúng gói đã kiểm băm SHA256.
