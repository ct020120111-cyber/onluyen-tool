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

const extAuthCard = document.getElementById("u062AuthCard");
const extGuestHead = document.getElementById("extAuthGuestHead");
const extGuestStage = document.getElementById("extAuthGuestStage");
const extGoogleWrap = document.getElementById("extGoogleWrap");
const extAuthHi = document.getElementById("extAuthHi");
const extUserAv = document.getElementById("extUserAv");
const extUserWelcome = document.getElementById("extUserWelcome");
const extUserSub = document.getElementById("extUserSub");
const extLogoutBtn = document.getElementById("extLogoutBtn");

const extTabLogin = document.getElementById("extTabLogin");
const extTabRegister = document.getElementById("extTabRegister");
const extLoginPane = document.getElementById("extLoginPane");
const extRegPane = document.getElementById("extRegPane");

const extLoginUserF = document.getElementById("extLoginUserF");
const extLoginPwF = document.getElementById("extLoginPwF");
const extLoginUser = document.getElementById("extLoginUser");
const extLoginPass = document.getElementById("extLoginPass");
const extLoginErr = document.getElementById("extLoginErr");
const extCapsWarn = document.getElementById("extCapsWarn");
const extTogglePw = document.getElementById("extTogglePw");
const extForgotLink = document.getElementById("extForgotLink");
const extForgotHint = document.getElementById("extForgotHint");
const extLoginBtn = document.getElementById("extLoginBtn");

const extRegCard = document.getElementById("extRegCard");
const extRegForm = document.getElementById("extRegForm");
const extRegNextBtn = document.getElementById("extRegNextBtn");
const extRegQs = Array.from(document.querySelectorAll("#extRegCard .u063-q"));
const extRegBars = document.querySelectorAll("#extRegCard .u063-bar i");
const extRegChips = document.querySelector("#extRegCard .u063-chips");
const extRegMeter = document.querySelectorAll("#extRegCard .u063-meter i");
const extRegDone = document.querySelector("#extRegCard .u063-done");
const extRegWho = document.querySelector("#extRegCard .u063-who");

const extGoogleBtn = document.getElementById("extGoogleBtn");
const extGoogleLive = document.getElementById("extGoogleLive");
const extGoogleErr = document.getElementById("extGoogleErr");

let extAuthBusy = false;
let extRegPendingDone = false;
let extRegCur = 0;
let extRegVals = {};

function renderExtAuthUser(user) {
  const ok = Boolean(user && user.username);
  if (extGuestHead) extGuestHead.hidden = ok;
  if (extGuestStage) extGuestStage.hidden = ok;
  if (extGoogleWrap) extGoogleWrap.hidden = ok;
  if (extAuthHi) {
    extAuthHi.hidden = !ok;
    extAuthHi.setAttribute("aria-hidden", String(!ok));
  }
  if (!ok) return;

  if (extUserWelcome) extUserWelcome.textContent = `Xin chào, ${user.name || user.username}`;
  const prov = user.auth_provider === "google" ? "Google" : (user.auth_provider === "hybrid" ? "Google & Mật khẩu" : "Tài khoản QuizPeek");
  if (extUserSub) extUserSub.textContent = `${user.email || user.username} · ${prov}`;
  if (extUserAv) {
    extUserAv.textContent = "";
    if (user.picture) {
      const img = document.createElement("img");
      img.src = user.picture;
      img.alt = "";
      img.referrerPolicy = "no-referrer";
      img.onerror = () => {
        extUserAv.textContent = String(user.name || user.username || "Q").slice(0, 1).toUpperCase();
      };
      extUserAv.appendChild(img);
    } else {
      extUserAv.textContent = String(user.name || user.username || "Q").slice(0, 1).toUpperCase();
    }
  }
}

function setExtAuthTab(mode) {
  const isReg = mode === "register";
  extTabLogin?.classList.toggle("is-on", !isReg);
  extTabRegister?.classList.toggle("is-on", isReg);
  extLoginPane?.classList.toggle("is-hidden", isReg);
  extRegPane?.classList.toggle("is-hidden", !isReg);
  extLoginPane?.setAttribute("aria-hidden", String(isReg));
  extRegPane?.setAttribute("aria-hidden", String(!isReg));
  if (extGoogleErr) extGoogleErr.textContent = "";
  if (isReg) {
    setTimeout(() => extRegQs[extRegCur]?.querySelector("input")?.focus({ preventScroll: true }), 120);
  }
}

extTabLogin?.addEventListener("click", () => setExtAuthTab("login"));
extTabRegister?.addEventListener("click", () => setExtAuthTab("register"));

extTogglePw?.addEventListener("click", () => {
  const on = extTogglePw.getAttribute("aria-pressed") !== "true";
  extTogglePw.setAttribute("aria-pressed", String(on));
  extTogglePw.setAttribute("aria-label", on ? "Ẩn mật khẩu" : "Hiện mật khẩu");
  if (extLoginPass) extLoginPass.type = on ? "text" : "password";
});

extLoginPass?.addEventListener("keyup", (e) => {
  if (e.getModifierState) extCapsWarn?.classList.toggle("on", e.getModifierState("CapsLock"));
});
extLoginPass?.addEventListener("input", () => {
  extLoginPwF?.classList.remove("bad");
  extLoginPass.removeAttribute("aria-invalid");
});
extLoginUser?.addEventListener("input", () => {
  extLoginUserF?.classList.remove("bad");
});

extForgotLink?.addEventListener("click", (e) => {
  e.preventDefault();
  if (extForgotHint) extForgotHint.hidden = !extForgotHint.hidden;
});

function shakeExtCard() {
  if (!extAuthCard) return;
  extAuthCard.classList.remove("shake");
  void extAuthCard.offsetWidth;
  extAuthCard.classList.add("shake");
}

extLoginPane?.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (extAuthBusy) return;
  const username = extLoginUser?.value.trim() || "";
  const password = extLoginPass?.value || "";
  if (!username) {
    extLoginUserF?.classList.add("bad");
    if (extLoginErr) extLoginErr.textContent = "Hãy nhập email hoặc tên tài khoản.";
    extLoginPwF?.classList.add("bad");
    shakeExtCard();
    return;
  }
  if (!password) {
    extLoginPwF?.classList.add("bad");
    if (extLoginErr) extLoginErr.textContent = "Hãy nhập mật khẩu.";
    shakeExtCard();
    return;
  }
  extAuthBusy = true;
  extLoginBtn?.classList.add("busy");
  extLoginBtn?.setAttribute("aria-label", "Đang kiểm tra");
  try {
    const res = await chrome.runtime.sendMessage({ type: "EXT_AUTH_LOGIN", username, password });
    extLoginBtn?.classList.remove("busy");
    if (res?.ok) {
      extLoginBtn?.classList.add("ok");
      extLoginBtn?.setAttribute("aria-label", "Đã đăng nhập");
      if (extLoginPass) extLoginPass.value = "";
      setTimeout(() => {
        extLoginBtn?.classList.remove("ok");
        extLoginBtn?.removeAttribute("aria-label");
        extAuthBusy = false;
        renderExtAuthUser(res.user);
      }, 650);
      return;
    }
    extAuthBusy = false;
    extLoginBtn?.removeAttribute("aria-label");
    if (extLoginErr) extLoginErr.textContent = res?.error || "Sai tài khoản hoặc mật khẩu.";
    extLoginPwF?.classList.add("bad");
    extLoginPass?.setAttribute("aria-invalid", "true");
    shakeExtCard();
    extLoginPass?.select();
  } catch {
    extLoginBtn?.classList.remove("busy");
    extAuthBusy = false;
    if (extLoginErr) extLoginErr.textContent = "Không thể xác thực tài khoản.";
    shakeExtCard();
  }
});

/* Lucian #063 3-step registration */
extRegQs.forEach((q, idx) => {
  q.inert = idx !== 0;
  const msg = q.querySelector(".u063-msg");
  if (msg) q.setAttribute("data-hint", msg.textContent || "");
  q.querySelector("input")?.addEventListener("input", () => {
    if (q.classList.contains("bad")) {
      q.classList.remove("bad");
      if (msg) msg.textContent = q.getAttribute("data-hint") || "";
    }
  });
});

function pwScore(v) {
  let s = 0;
  if (v.length >= 6) s++;
  if (/[0-9]/.test(v)) s++;
  if (/[^A-Za-z0-9]/.test(v)) s++;
  if (v.length >= 10) s++;
  return s;
}

document.querySelector('#extRegCard [data-k="pw"]')?.addEventListener("input", (e) => {
  const s = pwScore(e.target.value);
  const C = ["var(--ux-danger)", "var(--ux-warn)", "#3D8BFF", "var(--ux-mint)"];
  extRegMeter.forEach((m, idx) => {
    m.style.background = idx < s ? C[s - 1] : "";
  });
});

function checkRegStep(idx) {
  const v = extRegQs[idx]?.querySelector("input")?.value.trim() || "";
  if (idx === 0 && v.length < 2) return "Nhập tên tài khoản ít nhất 2 ký tự";
  if (idx === 1 && v && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v)) return "Email chưa đúng định dạng · vd: name@example.com";
  if (idx === 1 && !v) return "Hãy nhập email của bạn · vd: name@example.com";
  if (idx === 2 && v.length < 4) return `Mật khẩu cần ít nhất 4 ký tự · hiện ${v.length}`;
  return "";
}

function showRegStep(idx) {
  extRegQs.forEach((q, k) => {
    q.classList.toggle("out", k < idx);
    q.classList.toggle("wait", k > idx);
    q.inert = k !== idx;
  });
  extRegCur = idx;
  extRegBars.forEach((b, k) => b.classList.toggle("on", k < idx));
  if (idx < 3) {
    setTimeout(() => extRegQs[idx]?.querySelector("input")?.focus({ preventScroll: true }), 220);
  }
}

function renderRegChips() {
  if (!extRegChips) return;
  extRegChips.innerHTML = "";
  ["name", "mail", "pw"].forEach((k, i) => {
    if (!(k in extRegVals) || i >= extRegCur) return;
    const c = document.createElement("button");
    c.type = "button";
    c.className = "u063-chip";
    c.innerHTML = '<i aria-hidden="true"><svg viewBox="0 0 10 10"><path d="M2 5.2l2 2 4-4.4"/></svg></i><span></span>';
    c.querySelector("span").textContent = k === "pw" ? "•".repeat(Math.min(10, extRegVals[k].length)) : extRegVals[k];
    c.addEventListener("click", () => {
      extRegCard?.classList.remove("is-done");
      extRegDone?.setAttribute("aria-hidden", "true");
      if (extRegNextBtn) {
        extRegNextBtn.hidden = false;
        extRegNextBtn.querySelector("span").textContent = i === 2 ? "Đăng ký" : "Tiếp tục";
      }
      showRegStep(i);
      renderRegChips();
    });
    extRegChips.appendChild(c);
  });
}

async function advanceRegStep() {
  if (extRegCur > 2) return;
  const q = extRegQs[extRegCur];
  const msg = q.querySelector(".u063-msg");
  const inp = q.querySelector("input");
  const bad = checkRegStep(extRegCur);
  if (bad) {
    q.classList.remove("bad");
    void q.offsetWidth;
    q.classList.add("bad");
    if (msg) msg.textContent = bad;
    inp?.setAttribute("aria-invalid", "true");
    inp?.focus({ preventScroll: true });
    return;
  }
  q.classList.remove("bad");
  inp?.removeAttribute("aria-invalid");
  if (msg) msg.textContent = q.getAttribute("data-hint") || "";
  extRegVals[inp.getAttribute("data-k")] = inp.value.trim();

  if (extRegCur < 2) {
    showRegStep(extRegCur + 1);
    renderRegChips();
    if (extRegNextBtn) extRegNextBtn.querySelector("span").textContent = extRegCur === 2 ? "Đăng ký" : "Tiếp tục";
    return;
  }

  if (extRegNextBtn) extRegNextBtn.disabled = true;
  extRegPendingDone = true;
  try {
    const res = await chrome.runtime.sendMessage({
      type: "EXT_AUTH_REGISTER",
      username: extRegVals.name,
      email: extRegVals.mail,
      password: extRegVals.pw,
    });
    if (!res?.ok) {
      extRegPendingDone = false;
      q.classList.add("bad");
      if (msg) msg.textContent = res?.error || "Không tạo được tài khoản.";
      shakeExtCard();
      return;
    }
    showRegStep(3);
    renderRegChips();
    extRegCard?.classList.add("is-done");
    extRegDone?.setAttribute("aria-hidden", "false");
    if (extRegWho) extRegWho.textContent = `Xin chào ${res.user.name}. Đã đăng nhập QuizPeek.`;
    if (extRegNextBtn) extRegNextBtn.hidden = true;
    setTimeout(() => {
      extRegPendingDone = false;
      extRegCard?.classList.remove("is-done");
      if (extRegNextBtn) {
        extRegNextBtn.hidden = false;
        extRegNextBtn.querySelector("span").textContent = "Tiếp tục";
      }
      extRegVals = {};
      extRegQs.forEach((item) => {
        const i = item.querySelector("input");
        if (i) i.value = "";
      });
      showRegStep(0);
      renderRegChips();
      setExtAuthTab("login");
      renderExtAuthUser(res.user);
    }, 900);
  } catch {
    extRegPendingDone = false;
  } finally {
    if (extRegNextBtn) extRegNextBtn.disabled = false;
  }
}

extRegForm?.addEventListener("submit", (e) => {
  e.preventDefault();
  advanceRegStep();
});
extRegNextBtn?.addEventListener("click", advanceRegStep);

/* Lucian #401 Animated Google Button */
extGoogleBtn?.addEventListener("click", async () => {
  if (extGoogleBtn.classList.contains("is-busy") || extGoogleBtn.classList.contains("is-ok")) return;
  if (extGoogleErr) extGoogleErr.textContent = "";
  const lb = extGoogleBtn.querySelector(".u401-lb");
  const sp = lb?.querySelectorAll("span") || [];
  const fit = (k) => {
    if (!lb || !sp[k]) return;
    const w = sp[k].offsetWidth;
    lb.style.width = w ? w + "px" : "";
  };
  fit(0);
  void lb?.offsetWidth;
  extGoogleBtn.classList.add("is-busy");
  extGoogleBtn.setAttribute("aria-busy", "true");
  fit(1);
  if (extGoogleLive) extGoogleLive.textContent = "Đang mở trang đăng nhập Google";
  const res = await chrome.runtime.sendMessage({ type: "EXT_GOOGLE_START" });
  if (!res?.ok || !res.url) {
    extGoogleBtn.classList.remove("is-busy");
    extGoogleBtn.removeAttribute("aria-busy");
    fit(0);
    if (extGoogleErr) extGoogleErr.textContent = res?.error || "Không tạo được liên kết Google.";
    return;
  }
  const tab = await chrome.tabs.create({ url: res.url });
  if (tab && tab.id && chrome.tabs?.onRemoved) {
    const onRm = (tid) => {
      if (tid === tab.id) {
        chrome.tabs.onRemoved.removeListener(onRm);
        extGoogleBtn.classList.remove("is-busy");
        extGoogleBtn.removeAttribute("aria-busy");
        fit(0);
      }
    };
    chrome.tabs.onRemoved.addListener(onRm);
  }
});

extLogoutBtn?.addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "EXT_AUTH_LOGOUT" });
  setExtAuthTab("login");
  renderExtAuthUser(null);
});

chrome.storage?.onChanged?.addListener((changes, area) => {
  if (area === "local" && changes.qpAuthSession) {
    if (extRegPendingDone || extRegCard?.classList.contains("is-done")) return;
    extGoogleBtn?.classList.remove("is-busy");
    extGoogleBtn?.removeAttribute("aria-busy");
    renderExtAuthUser(changes.qpAuthSession.newValue || null);
  }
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
    const authRes = await chrome.runtime.sendMessage({ type: "EXT_AUTH_STATUS" });
    renderExtAuthUser(authRes?.authenticated ? authRes.user : null);
  } catch {
    renderExtAuthUser(null);
  }
}

init();
