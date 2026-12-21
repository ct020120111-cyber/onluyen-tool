# OnLuyen Key Vault Proxy (Cloudflare Worker)

Proxy trung gian giúp giữ **GitHub Fine-grained PAT** hoàn toàn phía server Cloudflare Worker — các máy người dùng và APK công khai có thể tự đồng bộ key của riêng tài khoản mình mà **không** cần phát tán token GitHub.

## Các endpoint
- `GET /health` — Kiểm tra trạng thái Worker.
- `POST /vault/pull-user` — Body `{ "username_key": "...", "email": "..." }`. Chỉ trả về bản ghi license của đúng 1 user đó (không trả mật khẩu, không dump toàn bộ kho key).
- `POST /vault/pull-all` — Cần header `X-Admin-Secret` (dành cho Admin đồng bộ toàn bộ).
- `POST /vault/push` — Cần header `X-Admin-Secret`. Body `{ "records": { "<user>": { ... } } }`, tự gộp theo `updated_at` mới nhất.

## Triển khai nhanh
```powershell
cd "workers/key-vault-proxy"
npx wrangler login
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put VAULT_ADMIN_SECRET
npx wrangler deploy
```

> **Lưu ý bảo mật**:
> - `GITHUB_TOKEN`: Tạo Fine-grained PAT mới (nên thu hồi PAT đã từng gửi qua chat) chỉ cấp quyền **`onluyen-key-vault` → `Contents: Read and write`**.
> - `VAULT_ADMIN_SECRET`: Chuỗi ngẫu nhiên dài (ví dụ 32+ ký tự). Chỉ nhập vào **máy Admin** trong mục **Cài đặt → Khóa Admin Proxy Kho Key**.

Sau khi `wrangler deploy` xong, copy URL dạng `https://onluyen-key-vault-proxy.<ten>.workers.dev` dán vào **Cài đặt → URL Proxy Kho Key** (hoặc biến môi trường `ONLUYEN_KEY_VAULT_PROXY_URL`).
