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
const GITHUB_API = "https://api.github.com";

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

// Self-service single-user key push: lets APK/PC clients immediately sync newly activated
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

    return jsonResp({ ok: false, error: "not_found" }, 404);
  },
};
