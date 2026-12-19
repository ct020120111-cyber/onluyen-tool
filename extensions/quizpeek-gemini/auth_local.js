(function (root) {
  "use strict";

  const GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth";
  const GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token";
  const GOOGLE_USERINFO_URI = "https://www.googleapis.com/oauth2/v3/userinfo";
  const REDIRECT_URI = "http://127.0.0.1:8765/auth/google/callback";

  const XOR_KEY = [0x4E, 0x91, 0x2C, 0x7A, 0xB3, 0x15, 0x67, 0xD2, 0x39, 0x84, 0xF1, 0x0B, 0x5E, 0xA6, 0xC2, 0x18];
  const CID_HEX =
    "7da61542802051e100b7c63f7397f5297efd1c1bc12c52be4fb699606ac9a628" +
    "77a54512c06751e14db587662a88a3683ee2021ddc7a00be5cf1826e2cc5ad76" +
    "3af4420e9d7608bf";
  const CSEC_HEX = "09de6f29e34d4a9141bcbd6666d7812111de4b3efa22319457eeb9400ac38d2a63fd42";

  function xorDecode(hex) {
    const out = new Uint8Array(hex.length / 2);
    for (let i = 0; i < out.length; i++) {
      out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16) ^ XOR_KEY[i % XOR_KEY.length];
    }
    return new TextDecoder().decode(out);
  }

  function toBase64Url(bytes) {
    let bin = "";
    const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    for (let i = 0; i < arr.length; i++) bin += String.fromCharCode(arr[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function randomToken(byteLen = 24) {
    const buf = new Uint8Array(byteLen);
    crypto.getRandomValues(buf);
    return toBase64Url(buf);
  }

  async function sha256Base64Url(text) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return toBase64Url(new Uint8Array(digest));
  }

  async function hashPassword(password, saltHex) {
    const enc = new TextEncoder();
    const keyMat = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
    const salt = new Uint8Array(saltHex.match(/.{2}/g).map((b) => parseInt(b, 16)));
    const bits = await crypto.subtle.deriveBits(
      { name: "PBKDF2", salt, iterations: 120000, hash: "SHA-256" },
      keyMat,
      256
    );
    return Array.from(new Uint8Array(bits)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  function randomHex(byteLen = 16) {
    const buf = new Uint8Array(byteLen);
    crypto.getRandomValues(buf);
    return Array.from(buf).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  function safeCompareHex(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    let diff = 0;
    for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
    return diff === 0;
  }

  function createExtensionAuth(opts) {
    const prefix = opts.prefix || "qpext_";
    const ruleId = Number(opts.ruleId || 9101);
    const ACCOUNTS_KEY = opts.accountsKey || "qpAuthAccounts";
    const SESSION_KEY = opts.sessionKey || "qpAuthSession";
    const OAUTH_KEY = opts.oauthKey || "qpPendingOAuth";

    async function ensureDnrRule() {
      if (!chrome.declarativeNetRequest) return;
      const cbUrl = chrome.runtime.getURL("oauth_callback.html");
      const escapedPrefix = prefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const regexFilter = `^http://127\\.0\\.0\\.1:8765/auth/google/callback\\?(.*state=${escapedPrefix}.*)$`;
      try {
        await chrome.declarativeNetRequest.updateDynamicRules({
          removeRuleIds: [ruleId],
          addRules: [
            {
              id: ruleId,
              priority: 100,
              action: { type: "redirect", redirect: { regexSubstitution: `${cbUrl}?\\1` } },
              condition: { regexFilter, resourceTypes: ["main_frame"] },
            },
          ],
        });
      } catch (_) {}
    }

    async function loadAccounts() {
      const res = await chrome.storage.local.get({ [ACCOUNTS_KEY]: {} });
      return res[ACCOUNTS_KEY] && typeof res[ACCOUNTS_KEY] === "object" ? res[ACCOUNTS_KEY] : {};
    }

    async function saveAccounts(map) {
      await chrome.storage.local.set({ [ACCOUNTS_KEY]: map });
    }

    function publicUser(rec) {
      if (!rec) return null;
      return {
        username: rec.username,
        email: rec.email || "",
        name: rec.name || rec.username,
        picture: rec.picture || "",
        auth_provider: rec.provider || "local",
        lastLoginAt: rec.lastLoginAt || Date.now(),
      };
    }

    async function getStatus() {
      const res = await chrome.storage.local.get({ [SESSION_KEY]: null });
      const sess = res[SESSION_KEY];
      return { ok: true, authenticated: Boolean(sess && sess.username), user: sess || null };
    }

    async function register({ username, email, password }) {
      const uname = String(username || "").trim();
      const em = String(email || "").trim().toLowerCase();
      const pw = String(password || "");
      if (uname.length < 2 || uname.length > 64) {
        return { ok: false, error: "Tên tài khoản phải từ 2–64 ký tự." };
      }
      if (em && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(em)) {
        return { ok: false, error: "Địa chỉ email không hợp lệ." };
      }
      if (pw.length < 4) {
        return { ok: false, error: "Mật khẩu phải có ít nhất 4 ký tự." };
      }
      const accounts = await loadAccounts();
      const key = uname.toLowerCase();
      if (accounts[key]) {
        return { ok: false, error: "Tên tài khoản này đã tồn tại trong Extension." };
      }
      if (em) {
        const dupEmail = Object.values(accounts).find((u) => String(u.email || "").toLowerCase() === em);
        if (dupEmail) {
          return { ok: false, error: "Email này đã được đăng ký cho tài khoản khác." };
        }
      }
      const salt = randomHex(16);
      const pwHash = await hashPassword(pw, salt);
      const now = Date.now();
      const rec = {
        username: uname,
        name: uname,
        email: em,
        salt,
        pwHash,
        provider: "local",
        createdAt: now,
        lastLoginAt: now,
      };
      accounts[key] = rec;
      const sess = publicUser(rec);
      await chrome.storage.local.set({ [ACCOUNTS_KEY]: accounts, [SESSION_KEY]: sess });
      return { ok: true, message: "Đăng ký tài khoản Extension thành công!", user: sess };
    }

    async function login({ username, password }) {
      const id = String(username || "").trim().toLowerCase();
      const pw = String(password || "");
      if (!id || !pw) {
        return { ok: false, error: "Vui lòng nhập tên tài khoản/email và mật khẩu." };
      }
      const accounts = await loadAccounts();
      let matchKey = accounts[id] ? id : "";
      if (!matchKey) {
        for (const [k, rec] of Object.entries(accounts)) {
          if (String(rec.email || "").toLowerCase() === id) {
            matchKey = k;
            break;
          }
        }
      }
      if (!matchKey) {
        return { ok: false, error: "Không tìm thấy tài khoản trong Extension. Hãy đăng ký hoặc dùng Google." };
      }
      const rec = accounts[matchKey];
      if (!rec.salt || !rec.pwHash) {
        return { ok: false, error: "Tài khoản này đăng ký bằng Google. Hãy bấm Tiếp tục với Google." };
      }
      const checkHash = await hashPassword(pw, rec.salt);
      if (!safeCompareHex(checkHash, rec.pwHash)) {
        return { ok: false, error: "Mật khẩu chưa đúng." };
      }
      rec.lastLoginAt = Date.now();
      accounts[matchKey] = rec;
      const sess = publicUser(rec);
      await chrome.storage.local.set({ [ACCOUNTS_KEY]: accounts, [SESSION_KEY]: sess });
      return { ok: true, message: "Đăng nhập thành công!", user: sess };
    }

    async function logout() {
      await chrome.storage.local.set({ [SESSION_KEY]: null });
      return { ok: true };
    }

    async function beginGoogleOAuth() {
      await ensureDnrRule();
      const state = prefix + randomToken(18);
      const verifier = randomToken(32);
      const challenge = await sha256Base64Url(verifier);
      const cid = xorDecode(CID_HEX);
      await chrome.storage.local.set({
        [OAUTH_KEY]: { state, verifier, exp: Date.now() + 10 * 60 * 1000 },
      });
      const qs = new URLSearchParams({
        client_id: cid,
        redirect_uri: REDIRECT_URI,
        response_type: "code",
        scope: "openid email profile",
        access_type: "online",
        prompt: "select_account",
        code_challenge: challenge,
        code_challenge_method: "S256",
        state,
      });
      return { ok: true, url: `${GOOGLE_AUTH_URI}?${qs.toString()}`, state };
    }

    async function finishGoogleOAuth({ code, state, error }) {
      if (error) {
        return { ok: false, error: `Google từ chối cấp quyền: ${error}` };
      }
      const st = String(state || "").trim();
      const cd = String(code || "").trim();
      if (!st || !cd) {
        return { ok: false, error: "Thiếu mã xác thực Google OAuth." };
      }
      const store = await chrome.storage.local.get({ [OAUTH_KEY]: null });
      const pending = store[OAUTH_KEY];
      await chrome.storage.local.set({ [OAUTH_KEY]: null });
      if (!pending || pending.state !== st || Number(pending.exp || 0) < Date.now()) {
        return { ok: false, error: "Phiên đăng nhập Google đã hết hạn hoặc không hợp lệ." };
      }
      const cid = xorDecode(CID_HEX);
      const csec = xorDecode(CSEC_HEX);
      const body = new URLSearchParams({
        code: cd,
        client_id: cid,
        client_secret: csec,
        redirect_uri: REDIRECT_URI,
        code_verifier: pending.verifier,
        grant_type: "authorization_code",
      });
      let tokData;
      try {
        const tokResp = await fetch(GOOGLE_TOKEN_URI, {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: body.toString(),
        });
        tokData = await tokResp.json();
      } catch (err) {
        return { ok: false, error: "Lỗi mạng khi trao đổi mã Google OAuth." };
      }
      const accessToken = String(tokData?.access_token || "").trim();
      if (!accessToken) {
        return { ok: false, error: tokData?.error_description || tokData?.error || "Không nhận được access_token từ Google." };
      }
      let profile;
      try {
        const profResp = await fetch(GOOGLE_USERINFO_URI, {
          headers: { Authorization: `Bearer ${accessToken}` },
        });
        profile = await profResp.json();
      } catch (_) {
        return { ok: false, error: "Không đọc được thông tin tài khoản Google." };
      }
      const email = String(profile?.email || "").trim().toLowerCase();
      const sub = String(profile?.sub || "").trim();
      if (!sub || !email) {
        return { ok: false, error: "Tài khoản Google không trả về email hợp lệ." };
      }
      const accounts = await loadAccounts();
      let matchedKey = "";
      for (const [k, u] of Object.entries(accounts)) {
        if (u.googleSub === sub || (email && String(u.email || "").toLowerCase() === email)) {
          matchedKey = k;
          break;
        }
      }
      const now = Date.now();
      let rec;
      if (matchedKey) {
        rec = accounts[matchedKey];
        rec.googleSub = sub;
        rec.email = email;
        rec.name = String(profile.name || rec.name || rec.username);
        rec.picture = String(profile.picture || rec.picture || "");
        rec.provider = rec.pwHash ? "hybrid" : "google";
        rec.lastLoginAt = now;
      } else {
        const base = email.split("@")[0].replace(/[^a-zA-Z0-9._-]/g, "").slice(0, 36) || "google_user";
        let uname = base;
        let idx = 1;
        while (accounts[uname.toLowerCase()]) {
          idx += 1;
          uname = `${base}_${idx}`;
        }
        matchedKey = uname.toLowerCase();
        rec = {
          username: uname,
          name: String(profile.name || uname),
          email,
          picture: String(profile.picture || ""),
          googleSub: sub,
          provider: "google",
          createdAt: now,
          lastLoginAt: now,
        };
      }
      accounts[matchedKey] = rec;
      const sess = publicUser(rec);
      await chrome.storage.local.set({ [ACCOUNTS_KEY]: accounts, [SESSION_KEY]: sess });
      return { ok: true, message: "Đăng nhập Google thành công!", user: sess };
    }

    return { ensureDnrRule, getStatus, register, login, logout, beginGoogleOAuth, finishGoogleOAuth };
  }

  root.createExtensionAuth = createExtensionAuth;
})(typeof self !== "undefined" ? self : window);
