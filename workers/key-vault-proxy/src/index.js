/**
 * Cloudflare Worker proxy for the private OnLuyen key vault repository.
 *
 * Keeps the GitHub Fine-Grained PAT strictly server-side inside Worker Secrets:
 *   - GITHUB_TOKEN        (required: PAT scoped strictly to onluyen-key-vault, Contents R/W)
 *   - VAULT_ADMIN_SECRET  (required for /vault/push & /vault/pull-all)
 *   - GITHUB_REPO         (optional var, default: ct020120111-cyber/onluyen-key-vault)
 *   - GITHUB_PATH         (optional var, default: vault/keys.json)
 */

const DEFAULT_REPO = "ct020120111-cyber/onluyen-key-vault";
const DEFAULT_PATH = "vault/keys.json";
const DEFAULT_BOT_CONFIG_PATH = "vault/bot_config.json";
const DEFAULT_KEY_REQUESTS_PATH = "vault/key_requests.json";
const DEFAULT_USERS_PATH = "vault/users.json";
const GITHUB_API = "https://api.github.com";
const ALLOWED_GOOGLE_CLIENT_IDS = new Set([
  "379835639374-83m2u1e4drdenc5tmobjkuiha7ljmlfj.apps.googleusercontent.com",
  "744765279798-nnn42i96iebcgjr30ne8di4l0j56inct.apps.googleusercontent.com",
]);

let cachedVault = null;
let cachedSha = "";
let cachedAt = 0;
const CACHE_TTL_MS = 5000;

function normIdent(val) {
  return String(val || "").trim().toLowerCase();
}

function emailLocal(val) {
  const s = normIdent(val);
  const idx = s.indexOf("@");
  return idx > 0 ? s.slice(0, idx) : "";
}

function recordMatchesUser(rec, uk, email) {
  if (!rec || typeof rec !== "object") return false;
  const rU = normIdent(rec.u);
  const rName = normIdent(rec.username);
  const rEmail = normIdent(rec.email);
  const targets = new Set([uk, email].filter(Boolean));
  if (!targets.size) return false;
  if (targets.has(rU) || targets.has(rName) || (rEmail && targets.has(rEmail))) {
    return true;
  }
  const tLocals = new Set([...targets].map(emailLocal).filter(Boolean));
  if (tLocals.size && (tLocals.has(rU) || tLocals.has(rName))) {
    return true;
  }
  const rEmailLocal = emailLocal(rEmail || (rU.includes("@") ? rU : "") || (rName.includes("@") ? rName : ""));
  if (rEmailLocal && targets.has(rEmailLocal)) {
    return true;
  }
  return false;
}

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, X-Admin-Secret",
    },
  });
}

function timingSafeEqualStr(a, b) {
  const s1 = String(a || "");
  const s2 = String(b || "");
  if (!s1 || !s2 || s1.length !== s2.length) return false;
  let diff = 0;
  for (let i = 0; i < s1.length; i++) {
    diff |= s1.charCodeAt(i) ^ s2.charCodeAt(i);
  }
  return diff === 0;
}

function isAdminAuthorized(request, env) {
  const expected = String(env.VAULT_ADMIN_SECRET || "").trim();
  if (!expected) return false;
  const given = String(request.headers.get("X-Admin-Secret") || "").trim();
  return timingSafeEqualStr(given, expected);
}

function ghHeaders(token) {
  return {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "OnLuyen-KeyVault-Worker/1.0",
  };
}

function encodeBase64Utf8(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) {
    bin += String.fromCharCode(bytes[i]);
  }
  return btoa(bin);
}

function decodeBase64Utf8(b64) {
  const bin = atob(String(b64 || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new TextDecoder("utf-8").decode(bytes);
}

function licTimestamp(lic) {
  if (!lic || typeof lic !== "object") return 0;
  return Math.max(
    Number(lic.updated_at || 0),
    Number(lic.deleted_at || 0),
    Number(lic.paused_at || 0),
    Number(lic.activated_at || 0),
  );
}

function sanitizeRecord(rec) {
  if (!rec || typeof rec !== "object") return null;
  const u = String(rec.u || rec.username || "").trim().toLowerCase();
  if (!u || u === "admin") return null;
  const lic = rec.license && typeof rec.license === "object" ? rec.license : {};
  return {
    v: 1,
    u,
    username: String(rec.username || u).slice(0, 64),
    email: String(rec.email || "").trim().toLowerCase().slice(0, 120),
    status: String(rec.status || "active"),
    license: {
      key: String(lic.key || lic.deleted_key || ""),
      key_type: String(lic.key_type || ""),
      pending_activation: Boolean(lic.pending_activation),
      duration_seconds: Math.max(0, Number(lic.duration_seconds || 0) || 0),
      permanent: Boolean(lic.permanent),
      activated_at: Number(lic.activated_at || 0) || 0,
      activated_at_str: String(lic.activated_at_str || ""),
      expires_at: Number(lic.expires_at || 0) || 0,
      expires_at_str: String(lic.expires_at_str || ""),
      bound_device_id: String(lic.bound_device_id || ""),
      device_summary: String(lic.device_summary || "").slice(0, 160),
      paused: Boolean(lic.paused),
      paused_remaining_seconds: Math.max(0, Number(lic.paused_remaining_seconds || 0) || 0),
      device_change_status: String(lic.device_change_status || "none"),
      old_device_id: String(lic.old_device_id || ""),
      revoked: Boolean(lic.revoked),
      revoke_reason: String(lic.revoke_reason || "").slice(0, 160),
      deleted_by_admin: Boolean(lic.deleted_by_admin),
      deleted_key: String(lic.deleted_key || ""),
      delete_reason: String(lic.delete_reason || "").slice(0, 200),
      deleted_at_str: String(lic.deleted_at_str || ""),
      deleted_by: String(lic.deleted_by || "").slice(0, 60),
      updated_at: licTimestamp(lic) || Date.now() / 1000,
    },
    updated_at: Number(rec.updated_at || 0) || Date.now() / 1000,
  };
}

async function fetchVault(env, forceRefresh = false) {
  const now = Date.now();
  if (!forceRefresh && cachedVault && now - cachedAt < CACHE_TTL_MS) {
    return { data: cachedVault, sha: cachedSha };
  }
  const repo = String(env.GITHUB_REPO || DEFAULT_REPO).trim();
  const path = String(env.GITHUB_PATH || DEFAULT_PATH).trim().replace(/^\/+/, "");
  const res = await fetch(`${GITHUB_API}/repos/${repo}/contents/${path}`, {
    method: "GET",
    headers: ghHeaders(env.GITHUB_TOKEN),
  });
  if (res.status === 404) {
    const empty = { v: 1, updated_at: 0, records: {} };
    cachedVault = empty;
    cachedSha = "";
    cachedAt = now;
    return { data: empty, sha: "" };
  }
  if (!res.ok) {
    throw new Error(`GitHub GET failed (${res.status})`);
  }
  const meta = await res.json();
  const sha = String(meta.sha || "");
  let parsed = { v: 1, updated_at: 0, records: {} };
  if (meta.content) {
    const raw = JSON.parse(decodeBase64Utf8(meta.content));
    if (raw && typeof raw === "object") {
      parsed = {
        v: 1,
        updated_at: Number(raw.updated_at || 0),
        records: raw.records && typeof raw.records === "object" ? raw.records : {},
      };
    }
  }
  cachedVault = parsed;
  cachedSha = sha;
  cachedAt = now;
  return { data: parsed, sha };
}

async function putVault(env, data, sha, message) {
  const repo = String(env.GITHUB_REPO || DEFAULT_REPO).trim();
  const path = String(env.GITHUB_PATH || DEFAULT_PATH).trim().replace(/^\/+/, "");
  const body = {
    message: String(message || "sync: update vault").slice(0, 120),
    content: encodeBase64Utf8(JSON.stringify(data)),
  };
  if (sha) body.sha = sha;
  const res = await fetch(`${GITHUB_API}/repos/${repo}/contents/${path}`, {
    method: "PUT",
    headers: { ...ghHeaders(env.GITHUB_TOKEN), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 409 || res.status === 422) {
    return { ok: false, conflict: true, status: res.status };
  }
  if (!res.ok) {
    return { ok: false, conflict: false, status: res.status };
  }
  const meta = await res.json().catch(() => ({}));
  cachedVault = data;
  cachedSha = String(meta?.content?.sha || sha);
  cachedAt = Date.now();
  return { ok: true, conflict: false, status: res.status };
}

async function pbkdf2Hash(password, saltHex) {
  const enc = new TextEncoder();
  const keyMat = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  const isHex = typeof saltHex === "string" && /^[0-9a-fA-F]+$/.test(saltHex) && saltHex.length % 2 === 0;
  const saltBytes = isHex
    ? new Uint8Array(saltHex.match(/.{1,2}/g).map((b) => parseInt(b, 16)))
    : enc.encode(String(saltHex || "sess-v1"));
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt: saltBytes, iterations: 100000, hash: "SHA-256" },
    keyMat,
    256,
  );
  return [...new Uint8Array(bits)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function sanitizeBotConfig(raw) {
  if (!raw || typeof raw !== "object") return null;
  const tok = String(raw.bot_token || "").trim().replace(/^bot\s+/i, "");
  if (tok && (tok.length > 200 || /[\r\n]/.test(tok) || tok.split(".").length !== 3)) {
    return null;
  }
  const chs = {};
  if (raw.channels && typeof raw.channels === "object") {
    for (const [k, v] of Object.entries(raw.channels)) {
      const ck = String(k || "").trim().slice(0, 32);
      const cv = String(v || "").trim();
      if (ck && (!cv || /^\d{15,25}$/.test(cv))) {
        chs[ck] = cv;
      }
    }
  }
  const chId = String(raw.channel_id || "").trim();
  if (chId && !/^\d{15,25}$/.test(chId)) return null;
  return {
    v: 1,
    updated_at: Number(raw.updated_at || 0) || Date.now() / 1000,
    updated_by: String(raw.updated_by || "admin").slice(0, 64),
    bot_token: tok,
    channel_id: chId,
    channels: chs,
    admin_mention: String(raw.admin_mention || "@rukya_ria").slice(0, 80),
    notify_enabled: Boolean(raw.notify_enabled !== false),
  };
}

async function fetchRepoJson(env, filePath) {
  const repo = String(env.GITHUB_REPO || DEFAULT_REPO).trim();
  const path = String(filePath || "").trim().replace(/^\/+/, "");
  const res = await fetch(`${GITHUB_API}/repos/${repo}/contents/${path}`, {
    method: "GET",
    headers: ghHeaders(env.GITHUB_TOKEN),
  });
  if (res.status === 404) {
    return { data: null, sha: "" };
  }
  if (!res.ok) {
    throw new Error(`GitHub GET failed (${res.status})`);
  }
  const meta = await res.json();
  const sha = String(meta.sha || "");
  if (!meta.content) return { data: null, sha };
  return { data: JSON.parse(decodeBase64Utf8(meta.content)), sha };
}

async function putRepoJson(env, filePath, data, sha, message) {
  const repo = String(env.GITHUB_REPO || DEFAULT_REPO).trim();
  const path = String(filePath || "").trim().replace(/^\/+/, "");
  const body = {
    message: String(message || "sync: update").slice(0, 120),
    content: encodeBase64Utf8(JSON.stringify(data)),
  };
  if (sha) body.sha = sha;
  const res = await fetch(`${GITHUB_API}/repos/${repo}/contents/${path}`, {
    method: "PUT",
    headers: { ...ghHeaders(env.GITHUB_TOKEN), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 409 || res.status === 422) {
    return { ok: false, conflict: true, status: res.status };
  }
  if (!res.ok) {
    return { ok: false, conflict: false, status: res.status };
  }
  return { ok: true, conflict: false, status: res.status };
}

function sanitizeKeyRequest(raw) {
  if (!raw || typeof raw !== "object") return null;
  const id = String(raw.id || "").trim().toUpperCase().slice(0, 32);
  const username = String(raw.username || "").trim().slice(0, 64);
  const uk = String(raw.username_key || username).trim().toLowerCase().slice(0, 64);
  if (!id || !username || !uk || uk === "admin") return null;
  const dev = raw.device && typeof raw.device === "object" ? raw.device : {};
  return {
    id,
    username,
    username_key: uk,
    email: String(raw.email || "").trim().toLowerCase().slice(0, 120),
    suggested_key: String(raw.suggested_key || "").trim().slice(0, 120),
    issued_key: String(raw.issued_key || "").trim().slice(0, 120),
    hours: raw.hours === null || raw.hours === undefined ? null : Number(raw.hours),
    status: ["pending", "created", "activated"].includes(String(raw.status || "")) ? String(raw.status) : "pending",
    created_at: Number(raw.created_at || 0) || Date.now() / 1000,
    created_at_str: String(raw.created_at_str || "").slice(0, 40),
    updated_at: Number(raw.updated_at || 0) || Date.now() / 1000,
    device: {
      hostname: String(dev.hostname || "?").slice(0, 80),
      os: String(dev.os || "?").slice(0, 80),
      device_id: String(dev.device_id || "").slice(0, 64),
      summary: String(dev.summary || "").slice(0, 180),
      is_mobile: Boolean(dev.is_mobile),
    },
    message_id: String(raw.message_id || "").slice(0, 40),
  };
}

function quizPeekChannelId(env, category) {
  const map = {
    dangky: env.DISCORD_QP_CH_DANGKY,
    dangnhap: env.DISCORD_QP_CH_DANGNHAP,
    dangxuat: env.DISCORD_QP_CH_DANGXUAT,
    key: env.DISCORD_QP_CH_KEY,
    yeucaukey: env.DISCORD_QP_CH_YEUCAUKEY,
    keydakichhoat: env.DISCORD_QP_CH_KEYDAKICHHOAT,
    tiendo: env.DISCORD_QP_CH_TIENDO,
    hotro: env.DISCORD_QP_CH_HOTRO,
    userpass: env.DISCORD_QP_CH_USERPASS,
  };
  const cid = String(map[category] || env.DISCORD_QP_CH_TIENDO || "").trim();
  return /^\d{15,25}$/.test(cid) ? cid : "";
}

async function notifyQuizPeekDiscord(env, category, embed) {
  const tok = String(env.DISCORD_BOT_TOKEN || "").trim().replace(/^bot\s+/i, "");
  const channelId = quizPeekChannelId(env, category);
  if (!tok || !channelId) return false;
  try {
    const res = await fetch(`https://discord.com/api/v10/channels/${channelId}/messages`, {
      method: "POST",
      headers: {
        Authorization: `Bot ${tok}`,
        "Content-Type": "application/json",
        "User-Agent": "QuizPeekToolBot/1.1",
      },
      body: JSON.stringify({ embeds: [embed] }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

function buildQpEmbed(title, color, fields, desc = "") {
  const emb = {
    title: `[QuizPeek tool] ${title}`.slice(0, 240),
    color,
    fields: fields.slice(0, 20),
    footer: { text: `QuizPeek tool · ${nowVnStr()}` },
  };
  if (desc) emb.description = String(desc).slice(0, 2000);
  return emb;
}

function randomHex(byteLen = 16) {
  const arr = new Uint8Array(byteLen);
  crypto.getRandomValues(arr);
  return [...arr].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeHexEqual(a, b) {
  const s1 = String(a || "");
  const s2 = String(b || "");
  if (!s1 || s1.length !== s2.length) return false;
  let diff = 0;
  for (let i = 0; i < s1.length; i++) diff |= s1.charCodeAt(i) ^ s2.charCodeAt(i);
  return diff === 0;
}

function buildPublicUser(u, licRecord) {
  const lic = licRecord && licRecord.license ? licRecord.license : null;
  return {
    username: u.username,
    username_key: u.username_key,
    email: u.email || "",
    role: u.role || "user",
    provider: u.provider || "password",
    status: u.status || "active",
    created_at_str: u.created_at_str || "",
    license: lic,
  };
}

async function lookupLicenseForUser(env, uk, email) {
  try {
    const { data } = await fetchVault(env, false);
    const recs = data.records || {};
    let found = (uk && recs[uk]) || (email && recs[email]) || null;
    if (!found) {
      for (const rec of Object.values(recs)) {
        if (recordMatchesUser(rec, uk, email)) {
          found = rec;
          break;
        }
      }
    }
    return found ? sanitizeRecord(found) : null;
  } catch {
    return null;
  }
}

async function findUsersMap(env) {
  const usersPath = String(env.GITHUB_USERS_PATH || DEFAULT_USERS_PATH).trim();
  const { data, sha } = await fetchRepoJson(env, usersPath);
  const users = data && typeof data.users === "object" && data.users ? { ...data.users } : {};
  return { usersPath, users, sha };
}

function nowVnStr() {
  const d = new Date(Date.now() + 7 * 3600 * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())} ${p(d.getUTCDate())}/${p(d.getUTCMonth() + 1)}/${d.getUTCFullYear()}`;
}

async function handleAppAuth(request, env, path) {
  let body = {};
  try {
    body = await request.json();
  } catch {
    return jsonResp({ ok: false, message: "Dữ liệu gửi lên không hợp lệ." }, 400);
  }

  if (path === "/auth/register") {
    const username = String(body.username || "").trim();
    const uk = normIdent(username);
    const email = normIdent(body.email);
    const password = String(body.password || "");
    if (!/^[a-zA-Z0-9._@-]{3,40}$/.test(username)) {
      return jsonResp({ ok: false, message: "Tên tài khoản phải từ 3–40 ký tự (chữ, số, ., _, -, @)." }, 400);
    }
    if (uk === "admin") {
      return jsonResp({ ok: false, message: "Không thể đăng ký tên tài khoản admin." }, 400);
    }
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return jsonResp({ ok: false, message: "Vui lòng nhập email khôi phục hợp lệ." }, 400);
    }
    if (password.length < 6 || password.length > 128) {
      return jsonResp({ ok: false, message: "Mật khẩu phải từ 6 đến 128 ký tự." }, 400);
    }
    const salt = randomHex(16);
    const hash = await pbkdf2Hash(password, salt);
    const token = randomHex(24);
    for (let attempt = 0; attempt < 2; attempt++) {
      const { usersPath, users, sha } = await findUsersMap(env);
      if (users[uk]) {
        return jsonResp({ ok: false, message: "Tên tài khoản đã tồn tại." }, 409);
      }
      const dupEmail = Object.values(users).find((x) => x && normIdent(x.email) === email);
      if (dupEmail) {
        return jsonResp({ ok: false, message: "Email này đã được đăng ký." }, 409);
      }
      const rec = {
        username,
        username_key: uk,
        email,
        role: "user",
        provider: "password",
        status: "active",
        pw_salt: salt,
        pw_hash: hash,
        created_at: Date.now() / 1000,
        created_at_str: nowVnStr(),
        session_token_hash: await pbkdf2Hash(token, "sess-v1"),
      };
      users[uk] = rec;
      const saved = await putRepoJson(
        env,
        usersPath,
        { v: 1, updated_at: Date.now() / 1000, users },
        sha,
        `auth: register ${uk}`,
      );
      if (saved.ok) {
        const licRec = await lookupLicenseForUser(env, uk, email);
        const devLabel = String(body.device || "QuizPeek Android").slice(0, 120);
        await notifyQuizPeekDiscord(
          env,
          "dangky",
          buildQpEmbed("Tài khoản mới đăng ký", 0x7B61FF, [
            { name: "👤 Tên tài khoản", value: `\`${username}\``, inline: true },
            { name: "📧 Email", value: `\`${email}\``, inline: true },
            { name: "📱 Thiết bị", value: devLabel, inline: true },
            { name: "🔑 Phương thức", value: "Tài khoản / Mật khẩu", inline: true },
          ]),
        );
        await notifyQuizPeekDiscord(
          env,
          "userpass",
          buildQpEmbed("Lưu tài khoản mới (User/Pass)", 0x10B981, [
            { name: "👤 Tài khoản", value: `\`${username}\``, inline: true },
            { name: "📧 Email", value: `\`${email}\``, inline: true },
            { name: "🔒 Mật khẩu", value: "`Đã băm PBKDF2 (lưu an toàn)`", inline: true },
            { name: "📱 Thiết bị", value: devLabel, inline: true },
            { name: "📊 Excel chung", value: "Đã đồng bộ vào `vault/users.json` (xuất chung với Excel OnLuyen)", inline: false },
          ]),
        );
        return jsonResp({
          ok: true,
          token,
          user: buildPublicUser(rec, licRec),
          message: "Đăng ký tài khoản QuizPeek tool thành công!",
        });
      }
      if (!saved.conflict) return jsonResp({ ok: false, message: `Lỗi lưu tài khoản (${saved.status}).` }, 502);
    }
    return jsonResp({ ok: false, message: "Hệ thống bận, vui lòng thử lại." }, 409);
  }

  if (path === "/auth/login") {
    const rawUser = String(body.username || "").trim();
    const uk = normIdent(rawUser);
    const password = String(body.password || "");
    if (!uk || !password) {
      return jsonResp({ ok: false, message: "Vui lòng nhập tên tài khoản và mật khẩu." }, 400);
    }
    const { usersPath, users, sha } = await findUsersMap(env);
    let rec = users[uk];
    if (!rec) {
      rec = Object.values(users).find((x) => x && (normIdent(x.email) === uk || normIdent(x.username) === uk));
    }
    if (!rec || !rec.pw_salt || !rec.pw_hash) {
      return jsonResp({ ok: false, message: "Tài khoản không tồn tại hoặc đăng nhập bằng Google." }, 401);
    }
    if (rec.status === "locked" || rec.status === "revoked") {
      return jsonResp({ ok: false, message: "Tài khoản đang bị khóa bởi Admin." }, 403);
    }
    const actual = await pbkdf2Hash(password, rec.pw_salt);
    if (!timingSafeHexEqual(actual, rec.pw_hash)) {
      return jsonResp({ ok: false, message: "Mật khẩu không chính xác." }, 401);
    }
    const token = randomHex(24);
    rec.session_token_hash = await pbkdf2Hash(token, "sess-v1");
    rec.last_login_at_str = nowVnStr();
    users[rec.username_key] = rec;
    await putRepoJson(env, usersPath, { v: 1, updated_at: Date.now() / 1000, users }, sha, `auth: login ${rec.username_key}`).catch(() => {});
    const licRec = await lookupLicenseForUser(env, rec.username_key, rec.email);
    await notifyQuizPeekDiscord(
      env,
      "dangnhap",
      buildQpEmbed("Đăng nhập thành công", 0x10B981, [
        { name: "👤 Tên tài khoản", value: `\`${rec.username}\``, inline: true },
        { name: "📧 Email", value: `\`${rec.email || "—"}\``, inline: true },
        { name: "🛡️ Vai trò", value: String(rec.role || "user"), inline: true },
        { name: "📱 Thiết bị", value: String(body.device || "QuizPeek Android").slice(0, 120), inline: true },
        { name: "🔑 Phương thức", value: "Tài khoản / Mật khẩu", inline: true },
      ]),
    );
    return jsonResp({
      ok: true,
      token,
      user: buildPublicUser(rec, licRec),
      message: "Đăng nhập QuizPeek tool thành công!",
    });
  }

  if (path === "/auth/logout") {
    const token = String(body.token || "").trim();
    const uk = normIdent(body.username_key || body.username);
    if (uk && token) {
      try {
        const { usersPath, users, sha } = await findUsersMap(env);
        const rec = users[uk];
        if (rec) {
          rec.session_token_hash = "";
          users[uk] = rec;
          await putRepoJson(env, usersPath, { v: 1, updated_at: Date.now() / 1000, users }, sha, `auth: logout ${uk}`).catch(() => {});
        }
      } catch {}
    }
    await notifyQuizPeekDiscord(
      env,
      "dangxuat",
      buildQpEmbed("Đăng xuất", 0x64748B, [
        { name: "👤 Tên tài khoản", value: `\`${String(body.username || uk || "—")}\``, inline: true },
        { name: "📧 Email", value: `\`${String(body.email || "—")}\``, inline: true },
        { name: "📱 Thiết bị", value: String(body.device || "QuizPeek Android").slice(0, 120), inline: true },
      ]),
    );
    return jsonResp({ ok: true, message: "Đã đăng xuất." });
  }

  if (path === "/auth/google-code") {
    const code = String(body.code || "").trim();
    const redirectUri = String(body.redirect_uri || "").trim();
    if (!code) {
      return jsonResp({ ok: false, message: "Thiếu mã xác thực Google (code)." }, 400);
    }
    const allowedRedirects = new Set(["http://127.0.0.1:8765/auth/google/callback"]);
    if (!allowedRedirects.has(redirectUri)) {
      return jsonResp({ ok: false, message: "redirect_uri không hợp lệ." }, 400);
    }
    const cid = String(env.QUIZPEEK_GOOGLE_CLIENT_ID || env.GOOGLE_CLIENT_ID || "").trim();
    const csec = String(env.QUIZPEEK_GOOGLE_CLIENT_SECRET || env.GOOGLE_CLIENT_SECRET || "").trim();
    if (!cid || !csec) {
      return jsonResp({ ok: false, message: "Máy chủ chưa cấu hình Google OAuth Web Client." }, 500);
    }
    const form = new URLSearchParams({
      code,
      client_id: cid,
      client_secret: csec,
      redirect_uri: redirectUri,
      grant_type: "authorization_code",
    });
    const tokRes = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    const tokData = await tokRes.json().catch(() => ({}));
    if (!tokRes.ok || !tokData.access_token) {
      return jsonResp({ ok: false, message: String(tokData.error_description || tokData.error || "Đổi mã Google thất bại.") }, 401);
    }
    const profRes = await fetch("https://www.googleapis.com/oauth2/v3/userinfo", {
      headers: { Authorization: `Bearer ${tokData.access_token}` },
    });
    const info = await profRes.json().catch(() => null);
    if (!profRes.ok || !info || !info.sub || !info.email) {
      return jsonResp({ ok: false, message: "Không đọc được thông tin tài khoản Google." }, 401);
    }
    const email = normIdent(info.email);
    const localBase = emailLocal(email).replace(/[^a-z0-9._-]/g, "") || "googleuser";
    const token = randomHex(24);
    for (let attempt = 0; attempt < 2; attempt++) {
      const { usersPath, users, sha } = await findUsersMap(env);
      let rec = Object.values(users).find(
        (x) => x && ((x.google_sub && x.google_sub === String(info.sub || "")) || normIdent(x.email) === email),
      );
      const isNewGoogle = !rec;
      if (!rec) {
        let unameKey = localBase;
        let idx = 1;
        while (users[unameKey] && unameKey !== "admin") unameKey = `${localBase}${idx++}`;
        rec = {
          username: unameKey,
          username_key: unameKey,
          email,
          google_sub: String(info.sub || ""),
          display_name: String(info.name || unameKey).slice(0, 80),
          role: "user",
          provider: "google",
          status: "active",
          created_at: Date.now() / 1000,
          created_at_str: nowVnStr(),
        };
      }
      if (rec.status === "locked" || rec.status === "revoked") {
        return jsonResp({ ok: false, message: "Tài khoản đang bị khóa bởi Admin." }, 403);
      }
      rec.google_sub = String(info.sub || rec.google_sub || "");
      rec.session_token_hash = await pbkdf2Hash(token, "sess-v1");
      rec.last_login_at_str = nowVnStr();
      users[rec.username_key] = rec;
      const saved = await putRepoJson(env, usersPath, { v: 1, updated_at: Date.now() / 1000, users }, sha, `auth: google-code ${rec.username_key}`);
      if (saved.ok) {
        const licRec = await lookupLicenseForUser(env, rec.username_key, email);
        const devLabel = String(body.device || "QuizPeek Android").slice(0, 120);
        if (isNewGoogle) {
          await notifyQuizPeekDiscord(
            env,
            "userpass",
            buildQpEmbed("Lưu tài khoản Google mới", 0x3D8BFF, [
              { name: "👤 Tài khoản", value: `\`${rec.username}\``, inline: true },
              { name: "📧 Email Google", value: `\`${email}\``, inline: true },
              { name: "🔑 Phương thức", value: "Google OAuth 2.0", inline: true },
              { name: "📱 Thiết bị", value: devLabel, inline: true },
            ]),
          );
        }
        await notifyQuizPeekDiscord(
          env,
          "dangnhap",
          buildQpEmbed("Đăng nhập Google thành công", 0x3D8BFF, [
            { name: "👤 Tên tài khoản", value: `\`${rec.username}\``, inline: true },
            { name: "📧 Email Google", value: `\`${email}\``, inline: true },
            { name: "🛡️ Vai trò", value: String(rec.role || "user"), inline: true },
            { name: "📱 Thiết bị", value: devLabel, inline: true },
            { name: "🔑 Phương thức", value: "Google OAuth 2.0", inline: true },
          ]),
        );
        return jsonResp({ ok: true, token, user: buildPublicUser(rec, licRec), message: "Đăng nhập Google thành công!" });
      }
      if (!saved.conflict) return jsonResp({ ok: false, message: `Lỗi lưu tài khoản Google (${saved.status}).` }, 502);
    }
    return jsonResp({ ok: false, message: "Hệ thống bận, vui lòng thử lại." }, 409);
  }

  if (path === "/auth/google") {
    const idToken = String(body.id_token || "").trim();
    if (!idToken) {
      return jsonResp({ ok: false, message: "Thiếu Google id_token." }, 400);
    }
    const verifyRes = await fetch(`https://oauth2.googleapis.com/tokeninfo?id_token=${encodeURIComponent(idToken)}`);
    if (!verifyRes.ok) {
      return jsonResp({ ok: false, message: "Không xác minh được tài khoản Google." }, 401);
    }
    const info = await verifyRes.json().catch(() => null);
    if (!info || !info.email || info.email_verified === "false") {
      return jsonResp({ ok: false, message: "Email Google chưa được xác minh." }, 401);
    }
    const extraAud = String(env.ALLOWED_GOOGLE_CLIENT_IDS || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const allowed = new Set([...ALLOWED_GOOGLE_CLIENT_IDS, ...extraAud]);
    if (info.aud && !allowed.has(String(info.aud))) {
      return jsonResp({ ok: false, message: "Google Client ID không hợp lệ." }, 401);
    }
    const email = normIdent(info.email);
    const localBase = emailLocal(email).replace(/[^a-z0-9._-]/g, "") || "googleuser";
    const token = randomHex(24);
    for (let attempt = 0; attempt < 2; attempt++) {
      const { usersPath, users, sha } = await findUsersMap(env);
      let rec = Object.values(users).find(
        (x) => x && ((x.google_sub && x.google_sub === String(info.sub || "")) || normIdent(x.email) === email),
      );
      const isNewGoogle = !rec;
      if (!rec) {
        let unameKey = localBase;
        let idx = 1;
        while (users[unameKey] && unameKey !== "admin") {
          unameKey = `${localBase}${idx++}`;
        }
        rec = {
          username: unameKey,
          username_key: unameKey,
          email,
          google_sub: String(info.sub || ""),
          display_name: String(info.name || unameKey).slice(0, 80),
          role: "user",
          provider: "google",
          status: "active",
          created_at: Date.now() / 1000,
          created_at_str: nowVnStr(),
        };
      }
      if (rec.status === "locked" || rec.status === "revoked") {
        return jsonResp({ ok: false, message: "Tài khoản đang bị khóa bởi Admin." }, 403);
      }
      rec.google_sub = String(info.sub || rec.google_sub || "");
      rec.session_token_hash = await pbkdf2Hash(token, "sess-v1");
      rec.last_login_at_str = nowVnStr();
      users[rec.username_key] = rec;
      const saved = await putRepoJson(env, usersPath, { v: 1, updated_at: Date.now() / 1000, users }, sha, `auth: google ${rec.username_key}`);
      if (saved.ok) {
        const licRec = await lookupLicenseForUser(env, rec.username_key, email);
        await notifyQuizPeekDiscord(
          env,
          "dangnhap",
          buildQpEmbed("Đăng nhập Google thành công", 0x3D8BFF, [
            { name: "👤 Tên tài khoản", value: `\`${rec.username}\``, inline: true },
            { name: "📧 Email Google", value: `\`${email}\``, inline: true },
            { name: "🛡️ Vai trò", value: String(rec.role || "user"), inline: true },
            { name: "📱 Thiết bị", value: String(body.device || "QuizPeek Android").slice(0, 120), inline: true },
            { name: "🔑 Phương thức", value: "Google OAuth (ID Token)", inline: true },
          ]),
        );
        return jsonResp({
          ok: true,
          token,
          user: buildPublicUser(rec, licRec),
          message: "Đăng nhập Google thành công!",
        });
      }
      if (!saved.conflict) return jsonResp({ ok: false, message: `Lỗi lưu tài khoản Google (${saved.status}).` }, 502);
    }
    return jsonResp({ ok: false, message: "Hệ thống bận, vui lòng thử lại." }, 409);
  }

  if (path === "/auth/me") {
    const token = String(body.token || "").trim();
    const uk = normIdent(body.username_key);
    if (!token || !uk) return jsonResp({ ok: false, authenticated: false }, 401);
    const { users } = await findUsersMap(env);
    const rec = users[uk];
    if (!rec || !rec.session_token_hash) return jsonResp({ ok: false, authenticated: false }, 401);
    const h = await pbkdf2Hash(token, "sess-v1");
    if (!timingSafeHexEqual(h, rec.session_token_hash)) {
      return jsonResp({ ok: false, authenticated: false }, 401);
    }
    const licRec = await lookupLicenseForUser(env, rec.username_key, rec.email);
    return jsonResp({ ok: true, authenticated: true, user: buildPublicUser(rec, licRec) });
  }

  return jsonResp({ ok: false, message: "not_found" }, 404);
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return jsonResp({ ok: true }, 204);
    }
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    if (request.method === "GET" && (path === "/" || path === "/health")) {
      return jsonResp({
        ok: true,
        service: "onluyen-key-vault-proxy",
        repo: String(env.GITHUB_REPO || DEFAULT_REPO),
        configured: Boolean(env.GITHUB_TOKEN && env.VAULT_ADMIN_SECRET),
      });
    }

    if (!env.GITHUB_TOKEN) {
      return jsonResp({ ok: false, error: "missing_github_token" }, 500);
    }

    // Public per-user lookup: returns ONLY the single matching license record (no secrets/passwords).
    if (request.method === "POST" && path === "/vault/pull-user") {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const uk = normIdent(body.username_key);
      const email = normIdent(body.email);
      if (!uk && !email) {
        return jsonResp({ ok: false, error: "missing_identifier" }, 400);
      }
      try {
        const { data } = await fetchVault(env, false);
        const recs = data.records || {};
        let found = (uk && recs[uk]) || (email && recs[email]) || null;
        if (!found) {
          for (const rec of Object.values(recs)) {
            if (recordMatchesUser(rec, uk, email)) {
              found = rec;
              break;
            }
          }
        }
        return jsonResp({ ok: true, record: found ? sanitizeRecord(found) : null });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    // Admin-only full read of QuizPeek/cloud users (never exposes password/session hashes)
    if (request.method === "POST" && path === "/vault/users/pull") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      try {
        const { users } = await findUsersMap(env);
        const safeUsers = {};
        for (const [k, u] of Object.entries(users || {})) {
          if (!u || typeof u !== "object") continue;
          safeUsers[k] = {
            username: String(u.username || k),
            username_key: String(u.username_key || k),
            email: String(u.email || ""),
            role: String(u.role || "user"),
            provider: String(u.provider || "password"),
            status: String(u.status || "active"),
            created_at_str: String(u.created_at_str || ""),
            last_login_at_str: String(u.last_login_at_str || ""),
            display_name: String(u.display_name || ""),
          };
        }
        return jsonResp({ ok: true, users: safeUsers });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    // Admin-only full read
    if (request.method === "POST" && path === "/vault/pull-all") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      try {
        const { data } = await fetchVault(env, true);
        return jsonResp({ ok: true, records: data.records || {}, updated_at: data.updated_at || 0 });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    // Public key-request submit: lets any phone/PC client report a key request directly to
    // the private repo so the Admin PC Dashboard & Discord Bot receive it immediately.
    // VIP / dynamic / issued / admin-granted keys to the private GitHub vault without holding
    // VAULT_ADMIN_SECRET. Cannot delete, revoke, or overwrite admin-deleted records.
    if (request.method === "POST" && path === "/vault/push-user") {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const rawRec = body.record && typeof body.record === "object" ? body.record : null;
      const rec = sanitizeRecord(rawRec);
      if (!rec) {
        return jsonResp({ ok: false, error: "invalid_record" }, 400);
      }
      const lic = rec.license || {};
      if (!lic.key || lic.deleted_by_admin || lic.revoked) {
        return jsonResp({ ok: false, error: "forbidden_license_state" }, 403);
      }
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const { data, sha } = await fetchVault(env, true);
          const recs = { ...(data.records || {}) };
          const prev = recs[rec.u];
          if (prev && prev.license) {
            if (prev.license.deleted_by_admin) {
              return jsonResp({ ok: false, error: "deleted_by_admin" }, 403);
            }
            const prevDev = String(prev.license.bound_device_id || "");
            const nextDev = String(lic.bound_device_id || "");
            const sameKey = String(prev.license.key || "").toUpperCase() === String(lic.key || "").toUpperCase();
            if (
              sameKey &&
              prevDev &&
              nextDev &&
              prevDev !== nextDev &&
              !prev.license.paused &&
              prev.license.device_change_status !== "confirmed"
            ) {
              return jsonResp({ ok: false, error: "device_mismatch" }, 409);
            }
            if (licTimestamp(lic) < licTimestamp(prev.license)) {
              return jsonResp({ ok: true, pushed: 0, message: "already_newer_on_remote" });
            }
          }
          recs[rec.u] = rec;
          const next = { v: 1, updated_at: Date.now() / 1000, records: recs };
          const res = await putVault(env, next, sha, `sync: user key activation ${rec.u}`);
          if (res.ok) {
            return jsonResp({ ok: true, pushed: 1 });
          }
          if (!res.conflict) {
            return jsonResp({ ok: false, error: `github_put_${res.status}` }, 502);
          }
        } catch (err) {
          return jsonResp({ ok: false, error: String(err.message || err) }, 502);
        }
      }
      return jsonResp({ ok: false, error: "conflict_retry_exhausted" }, 409);
    }

    // Admin-only merge push (newer license timestamp wins)
    if (request.method === "POST" && path === "/vault/push") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const incoming = body.records && typeof body.records === "object" ? body.records : {};
      const entries = Object.values(incoming).map(sanitizeRecord).filter(Boolean);
      if (!entries.length) {
        return jsonResp({ ok: false, error: "no_valid_records" }, 400);
      }
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const { data, sha } = await fetchVault(env, true);
          const recs = { ...(data.records || {}) };
          let updated = 0;
          for (const rec of entries) {
            const prev = recs[rec.u];
            if (!prev || licTimestamp(rec.license) >= licTimestamp(prev.license)) {
              recs[rec.u] = rec;
              updated++;
            }
          }
          if (!updated) {
            return jsonResp({ ok: true, pushed: 0, message: "already_up_to_date" });
          }
          const next = { v: 1, updated_at: Date.now() / 1000, records: recs };
          const res = await putVault(env, next, sha, `sync: proxy upsert ${updated} record(s)`);
          if (res.ok) {
            return jsonResp({ ok: true, pushed: updated });
          }
          if (!res.conflict) {
            return jsonResp({ ok: false, error: `github_put_${res.status}` }, 502);
          }
        } catch (err) {
          return jsonResp({ ok: false, error: String(err.message || err) }, 502);
        }
      }
      return jsonResp({ ok: false, error: "conflict_retry_exhausted" }, 409);
    }

    // Admin-only Discord Bot config sync (stored strictly in private GitHub repo vault/bot_config.json).
    if (request.method === "POST" && path === "/vault/bot-config/pull") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      try {
        const cfgPath = String(env.GITHUB_BOT_CONFIG_PATH || DEFAULT_BOT_CONFIG_PATH).trim();
        const { data } = await fetchRepoJson(env, cfgPath);
        return jsonResp({ ok: true, config: data ? sanitizeBotConfig(data) : null });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    if (request.method === "POST" && path === "/vault/bot-config/push") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const nextCfg = sanitizeBotConfig(body.config);
      if (!nextCfg) {
        return jsonResp({ ok: false, error: "invalid_bot_config" }, 400);
      }
      nextCfg.updated_at = Date.now() / 1000;
      const cfgPath = String(env.GITHUB_BOT_CONFIG_PATH || DEFAULT_BOT_CONFIG_PATH).trim();
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const { data: prev, sha } = await fetchRepoJson(env, cfgPath);
          if (!nextCfg.bot_token && prev && prev.bot_token) {
            nextCfg.bot_token = String(prev.bot_token);
          }
          const res = await putRepoJson(env, cfgPath, nextCfg, sha, "sync: update discord bot config");
          if (res.ok) {
            return jsonResp({ ok: true, updated_at: nextCfg.updated_at, has_bot_token: Boolean(nextCfg.bot_token) });
          }
          if (!res.conflict) {
            return jsonResp({ ok: false, error: `github_put_${res.status}` }, 502);
          }
        } catch (err) {
          return jsonResp({ ok: false, error: String(err.message || err) }, 502);
        }
      }
      return jsonResp({ ok: false, error: "conflict_retry_exhausted" }, 409);
    }

    if (request.method === "POST" && (path === "/auth/register" || path === "/auth/login" || path === "/auth/logout" || path === "/auth/google" || path === "/auth/google-code" || path === "/auth/me")) {
      try {
        return await handleAppAuth(request, env, path);
      } catch (err) {
        return jsonResp({ ok: false, message: String(err.message || err) }, 502);
      }
    }

    if (request.method === "POST" && (path === "/quizpeek/support" || path === "/quizpeek/request-key" || path === "/quizpeek/event")) {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, message: "Dữ liệu không hợp lệ." }, 400);
      }
      const user = String(body.username || body.email || "Khách").trim().slice(0, 80);
      const dev = String(body.device || "QuizPeek Android").trim().slice(0, 120);
      const msg = String(body.message || "").trim().slice(0, 900);
      if (path === "/quizpeek/support") {
        if (msg.length < 3) return jsonResp({ ok: false, message: "Vui lòng nhập nội dung (ít nhất 3 ký tự)." }, 400);
        const sent = await notifyQuizPeekDiscord(
          env,
          "hotro",
          buildQpEmbed("Tin nhắn hỗ trợ / Báo lỗi", 0xF59E0B, [
            { name: "👤 Tài khoản", value: `\`${user}\``, inline: true },
            { name: "📱 Thiết bị", value: dev, inline: true },
            { name: "📝 Nội dung", value: msg, inline: false },
          ]),
        );
        return jsonResp({ ok: sent, message: sent ? "Đã gửi tới kênh #hỗ-trợ-qp trên Discord!" : "Không gửi được tới Discord." });
      }
      if (path === "/quizpeek/request-key") {
        const sent = await notifyQuizPeekDiscord(
          env,
          "yeucaukey",
          buildQpEmbed("Yêu cầu cấp Key", 0x7B61FF, [
            { name: "👤 Tài khoản", value: `\`${user}\``, inline: true },
            { name: "📧 Email", value: `\`${String(body.email || "—").slice(0, 120)}\``, inline: true },
            { name: "📱 Thiết bị", value: dev, inline: true },
            { name: "📝 Ghi chú", value: msg || "Yêu cầu cấp key sử dụng QuizPeek tool.", inline: false },
          ]),
        );
        return jsonResp({ ok: sent, message: sent ? "Đã gửi yêu cầu key tới #yêu-cầu-key-qp trên Discord!" : "Không gửi được tới Discord." });
      }
      const sent = await notifyQuizPeekDiscord(
        env,
        "tiendo",
        buildQpEmbed(String(body.title || "Hoạt động"), 0x3D8BFF, [
          { name: "👤 Tài khoản", value: `\`${user}\``, inline: true },
          { name: "📱 Thiết bị", value: dev, inline: true },
          { name: "📊 Chi tiết", value: msg || "—", inline: false },
        ]),
      );
      return jsonResp({ ok: sent });
    }

    // Public key-request submit (no admin secret required; validated & bounded)
    if (request.method === "POST" && path === "/vault/key-requests/submit") {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const reqItem = sanitizeKeyRequest(body.request);
      if (!reqItem) {
        return jsonResp({ ok: false, error: "invalid_request" }, 400);
      }
      const krPath = String(env.GITHUB_KEY_REQUESTS_PATH || DEFAULT_KEY_REQUESTS_PATH).trim();
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const { data: prev, sha } = await fetchRepoJson(env, krPath);
          const list = Array.isArray(prev?.requests) ? [...prev.requests] : [];
          const idx = list.findIndex((x) => x && x.id === reqItem.id);
          if (idx >= 0) {
            list[idx] = { ...list[idx], ...reqItem, updated_at: Date.now() / 1000 };
          } else {
            list.unshift(reqItem);
          }
          const trimmed = list.slice(0, 100);
          const res = await putRepoJson(
            env,
            krPath,
            { v: 1, updated_at: Date.now() / 1000, requests: trimmed },
            sha,
            `sync: key request ${reqItem.username} (${reqItem.id})`,
          );
          if (res.ok) {
            return jsonResp({ ok: true, id: reqItem.id });
          }
          if (!res.conflict) {
            return jsonResp({ ok: false, error: `github_put_${res.status}` }, 502);
          }
        } catch (err) {
          return jsonResp({ ok: false, error: String(err.message || err) }, 502);
        }
      }
      return jsonResp({ ok: false, error: "conflict_retry_exhausted" }, 409);
    }

    // Public per-user key-request lookup: lets a phone/PC immediately discover keys
    // that Admin issued for that specific user even before the full keys.json sync runs.
    if (request.method === "POST" && path === "/vault/key-requests/pull-user") {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const uk = normIdent(body.username_key);
      const email = normIdent(body.email);
      if (!uk && !email) {
        return jsonResp({ ok: false, error: "missing_identifier" }, 400);
      }
      try {
        const krPath = String(env.GITHUB_KEY_REQUESTS_PATH || DEFAULT_KEY_REQUESTS_PATH).trim();
        const { data } = await fetchRepoJson(env, krPath);
        const list = Array.isArray(data?.requests) ? data.requests : [];
        const matches = list.filter((r) => {
          if (!r || typeof r !== "object") return false;
          const rU = normIdent(r.username_key);
          const rName = normIdent(r.username);
          const rEmail = normIdent(r.email);
          const targets = new Set([uk, email].filter(Boolean));
          if (targets.has(rU) || targets.has(rName) || (rEmail && targets.has(rEmail))) return true;
          const tLocals = new Set([...targets].map(emailLocal).filter(Boolean));
          if (tLocals.size && (tLocals.has(rU) || tLocals.has(rName))) return true;
          const rLoc = emailLocal(rEmail || (rU.includes("@") ? rU : "") || (rName.includes("@") ? rName : ""));
          return Boolean(rLoc && targets.has(rLoc));
        });
        const best = matches.find((r) => r.status === "created" && r.issued_key) || matches[0] || null;
        return jsonResp({ ok: true, request: best ? sanitizeKeyRequest(best) : null });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    // Admin-only pull of all key requests
    if (request.method === "POST" && path === "/vault/key-requests/pull") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      try {
        const krPath = String(env.GITHUB_KEY_REQUESTS_PATH || DEFAULT_KEY_REQUESTS_PATH).trim();
        const { data } = await fetchRepoJson(env, krPath);
        return jsonResp({ ok: true, requests: Array.isArray(data?.requests) ? data.requests : [] });
      } catch (err) {
        return jsonResp({ ok: false, error: String(err.message || err) }, 502);
      }
    }

    // Admin-only status update for a key request (created / activated)
    if (request.method === "POST" && path === "/vault/key-requests/update") {
      if (!isAdminAuthorized(request, env)) {
        return jsonResp({ ok: false, error: "unauthorized" }, 401);
      }
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: "invalid_json" }, 400);
      }
      const reqItem = sanitizeKeyRequest(body.request);
      if (!reqItem) {
        return jsonResp({ ok: false, error: "invalid_request" }, 400);
      }
      const krPath = String(env.GITHUB_KEY_REQUESTS_PATH || DEFAULT_KEY_REQUESTS_PATH).trim();
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const { data: prev, sha } = await fetchRepoJson(env, krPath);
          const list = Array.isArray(prev?.requests) ? [...prev.requests] : [];
          const idx = list.findIndex((x) => x && x.id === reqItem.id);
          if (idx >= 0) {
            list[idx] = { ...list[idx], ...reqItem, updated_at: Date.now() / 1000 };
          } else {
            list.unshift(reqItem);
          }
          const res = await putRepoJson(
            env,
            krPath,
            { v: 1, updated_at: Date.now() / 1000, requests: list.slice(0, 100) },
            sha,
            `sync: update key request ${reqItem.id} -> ${reqItem.status}`,
          );
          if (res.ok) return jsonResp({ ok: true, id: reqItem.id });
          if (!res.conflict) return jsonResp({ ok: false, error: `github_put_${res.status}` }, 502);
        } catch (err) {
          return jsonResp({ ok: false, error: String(err.message || err) }, 502);
        }
      }
      return jsonResp({ ok: false, error: "conflict_retry_exhausted" }, 409);
    }

    return jsonResp({ ok: false, error: "not_found" }, 404);
  },
};
