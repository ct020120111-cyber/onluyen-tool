importScripts("auth_local.js");

const GEMINI_APP_URL = "https://gemini.google.com/app";
const MAX_IMAGE_DIMENSION = 1366;
const JPEG_QUALITY = 0.82;
const pendingTabs = new Set();

const extAuth = createExtensionAuth({
  prefix: "qpext_",
  ruleId: 9101,
  accountsKey: "qpAuthAccounts",
  sessionKey: "qpAuthSession",
  oauthKey: "qpPendingOAuth",
});
extAuth.ensureDnrRule();

async function applyMediaBlockPolicy(blockEnabled) {
  const active = blockEnabled !== false;
  if (!chrome.contentSettings) return;
  for (const apiKey of ["camera", "microphone"]) {
    const ctrl = chrome.contentSettings[apiKey];
    if (!ctrl) continue;
    try {
      if (active) {
        await ctrl.set({ primaryPattern: "<all_urls>", setting: "block" });
      } else {
        await ctrl.clear({});
      }
    } catch {}
  }
}

chrome.runtime.onStartup.addListener(async () => {
  await extAuth.ensureDnrRule();
  const st = await chrome.storage.local.get({ blockRecording: true });
  await applyMediaBlockPolicy(st.blockRecording !== false);
});

chrome.runtime.onInstalled.addListener(async () => {
  await extAuth.ensureDnrRule();
  const data = await chrome.storage.local.get({
    enabled: true,
    answerMode: "fast",
    questionType: "auto",
    newChatOnSolve: true,
    blockRecording: true,
    blockedAttempts: 0,
  });

  const blockOn = typeof data.blockRecording === "boolean" ? data.blockRecording : true;
  await chrome.storage.local.set({
    enabled: typeof data.enabled === "boolean" ? data.enabled : true,
    answerMode: data.answerMode === "accurate" ? "accurate" : "fast",
    questionType: sanitizeQuestionType(data.questionType),
    newChatOnSolve: typeof data.newChatOnSolve === "boolean" ? data.newChatOnSolve : true,
    blockRecording: blockOn,
    blockedAttempts: Number(data.blockedAttempts) || 0,
  });
  await applyMediaBlockPolicy(blockOn);
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command === "toggle-extension") {
    const data = await chrome.storage.local.get({ enabled: true });
    await chrome.storage.local.set({ enabled: !data.enabled });
    return;
  }
  if (command === "capture-answer") {
    await captureAndAnswer(true);
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") return;

  if (message.type === "REPORT_BLOCKED_CAPTURE") {
    chrome.storage.local
      .get({ blockedAttempts: 0, blockRecording: true })
      .then(async (cur) => {
        if (cur.blockRecording === false) return { ok: true, blockedAttempts: cur.blockedAttempts };
        const nextCount = Number(cur.blockedAttempts || 0) + Math.max(1, Number(message.count || 1));
        await chrome.storage.local.set({
          blockedAttempts: nextCount,
          lastBlockedApi: String(message.api || ""),
        });
        return { ok: true, blockedAttempts: nextCount };
      })
      .then(sendResponse)
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (message.type === "SET_BLOCK_RECORDING") {
    const nextVal = Boolean(message.enabled);
    chrome.storage.local
      .set({ blockRecording: nextVal })
      .then(() => applyMediaBlockPolicy(nextVal))
      .then(() => sendResponse({ ok: true, blockRecording: nextVal }))
      .catch((err) => sendResponse({ ok: false, error: err?.message || "POLICY_ERROR" }));
    return true;
  }

  if (message.type === "GET_GEMINI_STATUS") {
    getGeminiSessionStatus(Boolean(message.openIfMissing))
      .then(sendResponse)
      .catch((err) => sendResponse({ ok: false, error: err?.message || "STATUS_ERROR" }));
    return true;
  }

  if (message.type === "OPEN_GEMINI_LOGIN") {
    openOrFocusGeminiTab()
      .then(sendResponse)
      .catch((err) => sendResponse({ ok: false, error: err?.message || "OPEN_ERROR" }));
    return true;
  }

  if (message.type === "EXT_AUTH_LOGIN") {
    extAuth.login(message).then(sendResponse).catch((err) => sendResponse({ ok: false, error: err?.message || "AUTH_ERROR" }));
    return true;
  }

  if (message.type === "EXT_AUTH_REGISTER") {
    extAuth.register(message).then(sendResponse).catch((err) => sendResponse({ ok: false, error: err?.message || "AUTH_ERROR" }));
    return true;
  }

  if (message.type === "EXT_GOOGLE_START") {
    extAuth.beginGoogleOAuth().then(sendResponse).catch((err) => sendResponse({ ok: false, error: err?.message || "GOOGLE_URL_ERROR" }));
    return true;
  }

  if (message.type === "EXT_GOOGLE_FINISH") {
    extAuth.finishGoogleOAuth(message).then(sendResponse).catch((err) => sendResponse({ ok: false, error: err?.message || "GOOGLE_FINISH_ERROR" }));
    return true;
  }

  if (message.type === "EXT_AUTH_STATUS") {
    extAuth.getStatus().then(sendResponse).catch(() => sendResponse({ ok: false, authenticated: false, user: null }));
    return true;
  }

  if (message.type === "EXT_AUTH_LOGOUT") {
    extAuth.logout().then(sendResponse).catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (message.type === "CAPTURE_AND_ANSWER") {
    captureAndAnswer(true, message.mode, message.questionType)
      .then(sendResponse)
      .catch((err) => sendResponse({ ok: false, error: err?.message || "CAPTURE_ERROR" }));
    return true;
  }
});

function sanitizeQuestionType(value) {
  if (value === "mcq" || value === "fill" || value === "essay") return value;
  return "auto";
}

async function getActiveLang() {
  try {
    const data = await chrome.storage.local.get({ quizPeekLang: "" });
    if (data.quizPeekLang === "vi" || data.quizPeekLang === "en") return data.quizPeekLang;
    const uiLang = (chrome?.i18n?.getUILanguage?.() || "").toLowerCase();
    if (uiLang.startsWith("vi")) return "vi";
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    if (tz === "Asia/Ho_Chi_Minh" || tz === "Asia/Saigon") return "vi";
  } catch {}
  return "vi";
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForTabComplete(tabId, timeoutMs = 15000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (tab.status === "complete") return tab;
    } catch {
      return null;
    }
    await sleep(250);
  }
  try {
    return await chrome.tabs.get(tabId);
  } catch {
    return null;
  }
}

async function ensureGeminiBridge(tabId) {
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["gemini_bridge.js"],
    });
  } catch {}
}

async function findGeminiTab({ createBackground = true } = {}) {
  const tabs = await chrome.tabs.query({
    url: ["https://gemini.google.com/*", "https://accounts.google.com/*"],
  });

  const geminiTab = tabs.find((t) => (t.url || "").startsWith("https://gemini.google.com/"));
  if (geminiTab?.id) {
    await waitForTabComplete(geminiTab.id, 8000);
    await ensureGeminiBridge(geminiTab.id);
    return geminiTab;
  }

  const accTab = tabs.find((t) => (t.url || "").includes("accounts.google.com"));
  if (accTab?.id && !createBackground) {
    return accTab;
  }

  if (!createBackground) return null;

  const created = await chrome.tabs.create({ url: GEMINI_APP_URL, active: false });
  if (created?.id) {
    await waitForTabComplete(created.id, 15000);
    await ensureGeminiBridge(created.id);
  }
  return created;
}

async function openOrFocusGeminiTab() {
  const tabs = await chrome.tabs.query({ url: ["https://gemini.google.com/*", "https://accounts.google.com/*"] });
  const existing =
    tabs.find((t) => (t.url || "").startsWith("https://gemini.google.com/")) ||
    tabs.find((t) => (t.url || "").includes("accounts.google.com"));

  if (existing?.id) {
    await chrome.tabs.update(existing.id, { active: true });
    if (existing.windowId) {
      await chrome.windows.update(existing.windowId, { focused: true }).catch(() => {});
    }
    return { ok: true, tabId: existing.id };
  }

  const created = await chrome.tabs.create({ url: GEMINI_APP_URL, active: true });
  return { ok: Boolean(created?.id), tabId: created?.id || null };
}

async function getGeminiSessionStatus(openIfMissing = false) {
  const tab = await findGeminiTab({ createBackground: openIfMissing });
  if (!tab?.id) {
    const stored = await chrome.storage.local.get({ geminiSession: null });
    return { ok: true, session: stored.geminiSession || { loggedIn: false, reason: "NO_GEMINI_TAB" } };
  }

  await ensureGeminiBridge(tab.id);
  let res = null;
  try {
    res = await chrome.tabs.sendMessage(tab.id, { type: "CHECK_GEMINI_SESSION" });
  } catch {
    res = null;
  }

  const session = res?.session || {
    loggedIn: false,
    email: "",
    name: "",
    avatarUrl: "",
    reason: (tab.url || "").includes("accounts.google.com") ? "SIGN_IN_PAGE" : "BRIDGE_UNREADY",
  };
  await chrome.storage.local.set({ geminiSession: session });
  return { ok: true, session, tabId: tab.id };
}

async function captureOptimized(windowId) {
  const original = await chrome.tabs.captureVisibleTab(windowId, {
    format: "jpeg",
    quality: 88,
  });

  const response = await fetch(original);
  const blob = await response.blob();
  const bitmap = await createImageBitmap(blob);

  const originalWidth = bitmap.width;
  const originalHeight = bitmap.height;
  const scale = Math.min(1, MAX_IMAGE_DIMENSION / Math.max(originalWidth, originalHeight));
  const width = Math.round(originalWidth * scale);
  const height = Math.round(originalHeight * scale);

  const canvas = new OffscreenCanvas(width, height);
  const context = canvas.getContext("2d");
  context.drawImage(bitmap, 0, 0, width, height);

  const output = await canvas.convertToBlob({ type: "image/jpeg", quality: JPEG_QUALITY });
  bitmap.close();

  const buffer = await output.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return `data:image/jpeg;base64,${btoa(binary)}`;
}

async function captureAndAnswer(showToast, requestedMode = null, requestedQuestionType = null) {
  const lang = await getActiveLang();
  const isEn = lang === "en";
  const state = await chrome.storage.local.get({
    enabled: true,
    answerMode: "fast",
    questionType: "auto",
    quizPeekPrivacyConsent: false,
    newChatOnSolve: true,
  });

  const answerMode =
    requestedMode === "accurate"
      ? "accurate"
      : requestedMode === "fast"
        ? "fast"
        : state.answerMode === "accurate"
          ? "accurate"
          : "fast";
  const questionType = sanitizeQuestionType(requestedQuestionType || state.questionType || "auto");

  if (!state.enabled) {
    return { ok: false, error: isEn ? "Extension is disabled" : "Extension đang tắt" };
  }

  if (state.quizPeekPrivacyConsent !== true) {
    return {
      ok: false,
      error: isEn
        ? "Please accept the Privacy Notice inside the extension popup first."
        : "Hãy đồng ý thông báo quyền riêng tư trong popup trước khi chụp màn hình.",
    };
  }

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id || !tab.windowId || !/^https?:/.test(tab.url || "")) {
    return { ok: false, error: isEn ? "Cannot capture this page" : "Trang này không thể chụp" };
  }

  if ((tab.url || "").startsWith("https://gemini.google.com/")) {
    return {
      ok: false,
      error: isEn
        ? "Switch to your quiz/exam tab before capturing!"
        : "Hãy chuyển sang tab bài thi cần giải trước khi bấm chụp!",
    };
  }

  if (pendingTabs.has(tab.id)) {
    return { ok: false, error: isEn ? "Waiting for Gemini response" : "Đang chờ Gemini trả lời" };
  }

  pendingTabs.add(tab.id);

  try {
    const imageDataUrl = await captureOptimized(tab.windowId);

    if (showToast) {
      await show(tab.id, "...", true, "mcq", lang, false);
    }

    const geminiTab = await findGeminiTab({ createBackground: true });
    if (!geminiTab?.id) {
      throw new Error(isEn ? "Could not open Gemini Web tab." : "Không thể mở tab Gemini Web.");
    }

    await ensureGeminiBridge(geminiTab.id);
    const result = await chrome.tabs.sendMessage(geminiTab.id, {
      type: "SOLVE_VIA_GEMINI",
      imageDataUrl,
      mode: answerMode,
      questionType,
      lang,
      newChat: Boolean(state.newChatOnSolve),
    });

    if (!result?.ok) {
      if (result?.needsLogin) {
        await chrome.storage.local.set({ geminiSession: { loggedIn: false, reason: "NOT_LOGGED_IN" } });
      }
      throw new Error(result?.error || (isEn ? "Gemini Web error" : "Lỗi phản hồi từ Gemini Web"));
    }

    const detectedType = result.questionType || "mcq";
    const questionLabel = String(result.questionLabel || "").trim();
    const autoCopy = Boolean(result.autoCopy ?? (detectedType === "essay" || detectedType === "fill"));
    await chrome.storage.local.set({
      lastResult: {
        answer: result.answer,
        questionType: detectedType,
        questionLabel,
        autoCopy,
        mode: answerMode,
        ts: Date.now(),
      },
    });

    if (showToast) {
      await show(tab.id, result.answer, false, detectedType, lang, autoCopy, questionLabel);
    }

    return {
      ok: true,
      answer: result.answer,
      questionType: detectedType,
      questionLabel,
      autoCopy,
      mode: answerMode,
    };
  } catch (error) {
    const msg =
      error?.message || (isEn ? "Could not get answer from Gemini Web" : "Không thể lấy đáp án từ Gemini Web");
    if (showToast) {
      await show(tab.id, `${isEn ? "Error" : "Lỗi"}: ${msg}`, false, "mcq", lang, false, "");
    }
    return { ok: false, error: msg };
  } finally {
    pendingTabs.delete(tab.id);
  }
}

async function ensureContent(tabId) {
  try {
    await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
  } catch {}
}

async function show(tabId, text, loading = false, questionType = "mcq", lang = "vi", autoCopy = false, questionLabel = "") {
  try {
    await ensureContent(tabId);
    await chrome.tabs.sendMessage(tabId, {
      type: "AI_ANSWER",
      text,
      loading,
      questionType,
      lang,
      autoCopy,
      questionLabel,
    });
  } catch {}
}
