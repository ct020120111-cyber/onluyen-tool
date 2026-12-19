const enabled = document.getElementById("enabled");
const modeFast = document.getElementById("modeFast");
const modeAccurate = document.getElementById("modeAccurate");
const statusEl = document.getElementById("status");
const answerEl = document.getElementById("answer");
const answerHint = document.getElementById("answerHint");
const resultBox = document.getElementById("resultBox");
const resultNote = document.getElementById("resultNote");
const errorBox = document.getElementById("error");

const loginCard = document.getElementById("loginCard");
const userBox = document.getElementById("userBox");
const openGeminiLogin = document.getElementById("openGeminiLogin");
const refreshSession = document.getElementById("refreshSession");
const openGeminiTab = document.getElementById("openGeminiTab");
const avatarEl = document.getElementById("avatar");
const emailEl = document.getElementById("email");
const newChatCheck = document.getElementById("newChatCheck");

const themeToggle = document.getElementById("themeToggle");
const langToggle = document.getElementById("langToggle");
const iconMoon = document.getElementById("iconMoon");
const iconSun = document.getElementById("iconSun");

const privacyConsentCard = document.getElementById("privacyConsent");
const privacyConsentCheck = document.getElementById("privacyConsentCheck");
const acceptPrivacyConsent = document.getElementById("acceptPrivacyConsent");
const captureButton = document.getElementById("capture");
const blockedBadge = document.getElementById("blockedBadge");
const qtypeBtns = [...document.querySelectorAll(".qtype-btn")];

let hasPrivacyConsent = false;
let currentSession = null;

function t(key) {
  return window.QuizPeekI18n ? window.QuizPeekI18n.t(key) : key;
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  const isDark = theme !== "light";
  iconMoon.hidden = !isDark;
  iconSun.hidden = isDark;
  const label = isDark ? t("themeToLight") : t("themeToDark");
  themeToggle.title = label;
  themeToggle.setAttribute("aria-label", label);
}

themeToggle.onclick = async () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  const next = cur === "light" ? "dark" : "light";
  applyTheme(next);
  await chrome.storage.local.set({ quizPeekTheme: next });
};

langToggle.onclick = async () => {
  if (window.QuizPeekI18n) {
    await window.QuizPeekI18n.toggleLang();
  }
};

window.addEventListener("quizpeek:langchange", () => {
  applyTheme(document.documentElement.getAttribute("data-theme") || "dark");
  renderStatus();
  renderSession(currentSession);
  if (answerEl.textContent === "—") {
    answerHint.textContent = t("hintReady");
    resultNote.textContent = t("resultNoteDefault");
  }
});

function getInitials(session) {
  const txt = String(session?.name || session?.email || "G").trim();
  return txt.slice(0, 2).toUpperCase() || "G";
}

function renderAvatar(session) {
  avatarEl.textContent = "";
  const url = typeof session?.avatarUrl === "string" ? session.avatarUrl.trim() : "";
  if (!url) {
    avatarEl.textContent = getInitials(session);
    return;
  }
  const img = document.createElement("img");
  img.src = url;
  img.alt = "";
  img.referrerPolicy = "no-referrer";
  img.onerror = () => {
    avatarEl.textContent = getInitials(session);
  };
  avatarEl.appendChild(img);
}

function renderSession(session) {
  currentSession = session || null;
  const loggedIn = Boolean(session?.loggedIn);
  loginCard.hidden = loggedIn;
  userBox.hidden = !loggedIn;
  if (loggedIn) {
    emailEl.textContent = session.email || session.name || "Gemini Web Session";
    renderAvatar(session);
  }
  renderStatus();
}

function renderStatus() {
  const isOn = enabled.getAttribute("aria-checked") === "true";
  enabled.classList.toggle("is-on", isOn);
  statusEl.textContent = isOn ? t("statusReady") : t("statusOff");
  statusEl.style.color = isOn ? "var(--green)" : "var(--text-muted)";
  captureButton.disabled = !hasPrivacyConsent || !isOn || !currentSession?.loggedIn;
}

function showError(msg) {
  errorBox.textContent = String(msg || "");
}

function renderAnswerValue(val, qtype = "mcq") {
  const text = String(val ?? "—");
  const isPlaceholder = text === "—" || text === "..." || text.trim() === "?";
  const isTf = !isPlaceholder && qtype === "tf";
  const isEssay = !isPlaceholder && !isTf && (qtype === "essay" || text.length > 35 || text.includes("\n"));
  const isMulti = !isPlaceholder && !isEssay && (isTf || qtype === "fill" || text.length > 5);

  answerEl.textContent = text;
  answerEl.classList.toggle("answer-multi", isMulti);
  answerEl.classList.toggle("answer-essay", isEssay);
  resultBox.classList.toggle("is-fresh", !isPlaceholder);
}

function renderQuestionType(qtype) {
  const cur = ["mcq", "fill", "essay"].includes(qtype) ? qtype : "auto";
  for (const btn of qtypeBtns) {
    btn.classList.toggle("is-selected", btn.dataset.qtype === cur);
  }
}

function renderAnswerMode(mode) {
  const isAcc = mode === "accurate";
  modeFast.checked = !isAcc;
  modeAccurate.checked = isAcc;
  modeFast.closest(".mode-radio").classList.toggle("is-selected", !isAcc);
  modeAccurate.closest(".mode-radio").classList.toggle("is-selected", isAcc);
}

async function copyAnswer(text, isAuto = false) {
  const clean = String(text || "").trim();
  if (!clean || clean === "—" || clean === "..." || clean === "?") return;
  try {
    await navigator.clipboard.writeText(clean);
    resultNote.textContent = isAuto ? t("resultNoteAutoCopied") : t("resultNoteCopied");
  } catch {}
}

async function checkGeminiStatus(openIfMissing = false) {
  if (refreshSession) refreshSession.disabled = true;
  try {
    const res = await chrome.runtime.sendMessage({ type: "GET_GEMINI_STATUS", openIfMissing });
    renderSession(res?.session || { loggedIn: false });
  } catch {
    renderSession({ loggedIn: false });
  } finally {
    if (refreshSession) refreshSession.disabled = false;
  }
}

privacyConsentCheck.onchange = () => {
  acceptPrivacyConsent.disabled = !privacyConsentCheck.checked;
};

acceptPrivacyConsent.onclick = async () => {
  if (!privacyConsentCheck.checked) return;
  await chrome.storage.local.set({ quizPeekPrivacyConsent: true });
  hasPrivacyConsent = true;
  privacyConsentCard.hidden = true;
  renderStatus();
  showError("");
};

openGeminiLogin.onclick = async () => {
  openGeminiLogin.disabled = true;
  await chrome.runtime.sendMessage({ type: "OPEN_GEMINI_LOGIN" });
  openGeminiLogin.disabled = false;
};

refreshSession.onclick = () => checkGeminiStatus(true);
openGeminiTab.onclick = () => chrome.runtime.sendMessage({ type: "OPEN_GEMINI_LOGIN" });

newChatCheck.onchange = async () => {
  await chrome.storage.local.set({ newChatOnSolve: Boolean(newChatCheck.checked) });
};

enabled.onclick = async () => {
  const next = enabled.getAttribute("aria-checked") !== "true";
  enabled.setAttribute("aria-checked", String(next));
  await chrome.storage.local.set({ enabled: next });
  renderStatus();
};

modeFast.onchange = async () => {
  if (modeFast.checked) {
    await chrome.storage.local.set({ answerMode: "fast" });
    renderAnswerMode("fast");
  }
};
modeAccurate.onchange = async () => {
  if (modeAccurate.checked) {
    await chrome.storage.local.set({ answerMode: "accurate" });
    renderAnswerMode("accurate");
  }
};

for (const btn of qtypeBtns) {
  btn.onclick = async () => {
    const qt = btn.dataset.qtype || "auto";
    await chrome.storage.local.set({ questionType: qt });
    renderQuestionType(qt);
  };
}

resultBox.onclick = () => copyAnswer(answerEl.textContent);

captureButton.onclick = async () => {
  renderAnswerValue("...");
  answerHint.textContent = t("hintProcessing");
  resultNote.textContent = t("resultNoteDefault");
  showError("");
  captureButton.disabled = true;

  try {
    const prefs = await chrome.storage.local.get({ answerMode: "fast", questionType: "auto" });
    const res = await chrome.runtime.sendMessage({
      type: "CAPTURE_AND_ANSWER",
      mode: prefs.answerMode,
      questionType: prefs.questionType,
    });
    if (res?.ok) {
      const qt = res.questionType || "mcq";
      const qLbl = String(res.questionLabel || "").trim();
      renderAnswerValue(res.answer, qt);
      if (res.autoCopy || qt === "essay" || qt === "fill") {
        await copyAnswer(res.answer, true);
      }
      const modeTxt =
        res.answer === "?"
          ? t("hintUnrecognized")
          : res.mode === "accurate"
            ? t("hintAnsweredAccurate")
            : t("hintAnsweredFast");
      answerHint.textContent = qLbl && res.answer !== "?" ? `${qLbl} · ${modeTxt}` : modeTxt;
    } else {
      renderAnswerValue("—");
      answerHint.textContent = t("hintError");
      showError(res?.error || t("hintError"));
      if (/đăng nhập|sign in/i.test(res?.error || "")) {
        await checkGeminiStatus(false);
      }
    }
  } finally {
    renderStatus();
  }
};

const toolAuthSub = document.getElementById("toolAuthSub");
const toolAuthBadge = document.getElementById("toolAuthBadge");
const toolUserBox = document.getElementById("toolUserBox");
const toolUserSummary = document.getElementById("toolUserSummary");
const toolLogoutBtn = document.getElementById("toolLogoutBtn");
const toolGuestBox = document.getElementById("toolGuestBox");
const toolTabLogin = document.getElementById("toolTabLogin");
const toolTabRegister = document.getElementById("toolTabRegister");
const toolUsername = document.getElementById("toolUsername");
const toolEmail = document.getElementById("toolEmail");
const toolPassword = document.getElementById("toolPassword");
const toolSubmitBtn = document.getElementById("toolSubmitBtn");
const toolGoogleBtn = document.getElementById("toolGoogleBtn");
const toolAuthMsg = document.getElementById("toolAuthMsg");

let toolAuthMode = "login";
let toolGooglePollTimer = null;

function setToolAuthMode(mode) {
  toolAuthMode = mode === "register" ? "register" : "login";
  const isReg = toolAuthMode === "register";
  if (toolTabLogin) toolTabLogin.classList.toggle("is-selected", !isReg);
  if (toolTabRegister) toolTabRegister.classList.toggle("is-selected", isReg);
  if (toolEmail) toolEmail.hidden = !isReg;
  if (toolSubmitBtn) toolSubmitBtn.textContent = isReg ? "Đăng ký" : "Đăng nhập";
  if (toolAuthMsg) toolAuthMsg.textContent = "";
}

function renderToolAuthUser(user) {
  const ok = Boolean(user && user.username);
  if (toolUserBox) toolUserBox.hidden = !ok;
  if (toolGuestBox) toolGuestBox.hidden = ok;
  if (toolAuthBadge) toolAuthBadge.textContent = ok ? "Đã đăng nhập" : "Chưa đăng nhập";
  if (ok) {
    const prov = user.auth_provider === "google" ? "Google" : "Thường";
    if (toolUserSummary) {
      toolUserSummary.textContent = `${user.username}${user.email ? " · " + user.email : ""} (${prov})`;
    }
    if (toolAuthSub) toolAuthSub.textContent = "Đã liên kết tài khoản OnLuyen Tool";
  } else if (toolAuthSub) {
    toolAuthSub.textContent = "Đăng nhập bằng Google hoặc tài khoản / mật khẩu thường";
  }
}

toolTabLogin?.addEventListener("click", () => setToolAuthMode("login"));
toolTabRegister?.addEventListener("click", () => setToolAuthMode("register"));

toolSubmitBtn?.addEventListener("click", async () => {
  const username = toolUsername?.value.trim() || "";
  const password = toolPassword?.value || "";
  const email = toolEmail?.value.trim() || "";
  if (toolAuthMsg) toolAuthMsg.textContent = "";
  if (!username || !password) {
    if (toolAuthMsg) toolAuthMsg.textContent = "Vui lòng nhập tài khoản và mật khẩu.";
    return;
  }
  toolSubmitBtn.disabled = true;
  try {
    const res = await chrome.runtime.sendMessage({
      type: toolAuthMode === "register" ? "TOOL_AUTH_REGISTER" : "TOOL_AUTH_LOGIN",
      username,
      password,
      email,
    });
    if (res?.ok) {
      if (toolPassword) toolPassword.value = "";
      if (toolAuthMsg) toolAuthMsg.textContent = res.message || "Thành công!";
      renderToolAuthUser(res.user);
    } else if (toolAuthMsg) {
      toolAuthMsg.textContent = res?.error || "Đăng nhập thất bại.";
    }
  } finally {
    toolSubmitBtn.disabled = false;
  }
});

toolGoogleBtn?.addEventListener("click", async () => {
  const ticket = "qp_" + Math.random().toString(36).slice(2) + Date.now().toString(36);
  toolGoogleBtn.disabled = true;
  if (toolAuthMsg) toolAuthMsg.textContent = "Đang mở Google OAuth…";
  const res = await chrome.runtime.sendMessage({ type: "TOOL_GOOGLE_URL", ticket });
  if (!res?.ok || !res.url) {
    toolGoogleBtn.disabled = false;
    if (toolAuthMsg) toolAuthMsg.textContent = res?.message || "Không mở được đăng nhập Google.";
    return;
  }
  await chrome.tabs.create({ url: res.url });
  clearInterval(toolGooglePollTimer);
  let tries = 0;
  toolGooglePollTimer = setInterval(async () => {
    tries += 1;
    if (tries > 90) {
      clearInterval(toolGooglePollTimer);
      toolGoogleBtn.disabled = false;
      return;
    }
    const pr = await chrome.runtime.sendMessage({ type: "TOOL_GOOGLE_POLL", ticket });
    if (pr?.ready) {
      clearInterval(toolGooglePollTimer);
      toolGoogleBtn.disabled = false;
      if (toolAuthMsg) toolAuthMsg.textContent = "Đăng nhập Google thành công!";
      renderToolAuthUser(pr.user);
    }
  }, 1000);
});

toolLogoutBtn?.addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "TOOL_AUTH_LOGOUT" });
  renderToolAuthUser(null);
  if (toolAuthMsg) toolAuthMsg.textContent = "Đã đăng xuất tài khoản OnLuyen.";
});

async function init() {
  await window.QuizPeekI18n.initLang();
  const data = await chrome.storage.local.get({
    enabled: true,
    answerMode: "fast",
    questionType: "auto",
    quizPeekTheme: "dark",
    quizPeekPrivacyConsent: false,
    newChatOnSolve: true,
    blockedAttempts: 0,
    lastResult: null,
  });

  if (blockedBadge) {
    const cnt = Number(data.blockedAttempts) || 0;
    const isEn = window.QuizPeekI18n?.getLang() === "en";
    blockedBadge.textContent = isEn ? `${cnt} blocked` : `Đã chặn ${cnt}`;
  }

  hasPrivacyConsent = data.quizPeekPrivacyConsent === true;
  privacyConsentCard.hidden = hasPrivacyConsent;
  privacyConsentCheck.checked = false;
  acceptPrivacyConsent.disabled = true;

  applyTheme(data.quizPeekTheme || "dark");
  enabled.setAttribute("aria-checked", String(Boolean(data.enabled)));
  renderAnswerMode(data.answerMode === "accurate" ? "accurate" : "fast");
  renderQuestionType(data.questionType || "auto");
  newChatCheck.checked = Boolean(data.newChatOnSolve);

  if (data.lastResult?.answer && Date.now() - Number(data.lastResult.ts || 0) < 30 * 60 * 1000) {
    renderAnswerValue(data.lastResult.answer, data.lastResult.questionType || "mcq");
    if (data.lastResult.questionLabel) {
      const modeTxt =
        data.lastResult.mode === "accurate" ? t("hintAnsweredAccurate") : t("hintAnsweredFast");
      answerHint.textContent = `${data.lastResult.questionLabel} · ${modeTxt}`;
    }
  }

  await checkGeminiStatus(true);
  try {
    const authRes = await chrome.runtime.sendMessage({ type: "TOOL_AUTH_STATUS" });
    renderToolAuthUser(authRes?.authenticated ? authRes.user : null);
  } catch {
    renderToolAuthUser(null);
  }
}

init();
