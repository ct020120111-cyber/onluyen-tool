(() => {
  if (window.__quizPeekGeminiBridgeLoaded) return;
  window.__quizPeekGeminiBridgeLoaded = true;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function textOf(el) {
    return String(el?.innerText || el?.textContent || "").trim();
  }

  function findComposer() {
    const sels = [
      'rich-textarea div.ql-editor[contenteditable="true"]',
      'rich-textarea [contenteditable="true"]',
      'div[contenteditable="true"][role="textbox"]',
      'textarea[aria-label]',
      "textarea",
    ];
    for (const s of sels) {
      const el = document.querySelector(s);
      if (el && el.offsetParent !== null) return el;
    }
    return null;
  }

  function detectGeminiSession() {
    const host = (location.hostname || "").toLowerCase();
    if (host.includes("accounts.google.com")) {
      return { loggedIn: false, email: "", name: "", avatarUrl: "", reason: "SIGN_IN_PAGE" };
    }

    const signInEl = [
      ...document.querySelectorAll('a[href*="accounts.google.com/ServiceLogin"], a[href*="accounts.google.com/AccountChooser"], button, a'),
    ].find((el) => {
      if (el.offsetParent === null) return false;
      const aria = (el.getAttribute("aria-label") || "").trim();
      const txt = textOf(el);
      const href = el.getAttribute("href") || "";
      if (href.includes("ServiceLogin")) return true;
      return /^(sign\s*in|đăng\s*nhập)$/i.test(txt) || /^(sign\s*in|đăng\s*nhập)$/i.test(aria);
    });

    const composer = findComposer();
    if (signInEl && !composer) {
      return { loggedIn: false, email: "", name: "", avatarUrl: "", reason: "SIGN_IN_REQUIRED" };
    }

    let email = "";
    let name = "";
    let avatarUrl = "";

    const accEls = [
      ...document.querySelectorAll(
        'a[aria-label*="@"], button[aria-label*="@"], a[aria-label*="Google Account" i], a[aria-label*="Tài khoản Google" i], button[aria-label*="Google Account" i], button[aria-label*="Tài khoản Google" i]'
      ),
    ];
    for (const el of accEls) {
      const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
      const m = label.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i);
      if (m && !email) {
        email = m[0];
        const parts = label.split(":");
        if (parts.length > 1) {
          const inner = parts.slice(1).join(":").trim();
          const nameGuess = inner.replace(email, "").replace(/[()]/g, "").trim();
          if (nameGuess) name = nameGuess;
        }
      }
      const img = el.querySelector("img");
      if (img?.src && !avatarUrl) {
        avatarUrl = img.src;
      }
    }

    if (!avatarUrl) {
      const pic = document.querySelector('img[src*="googleusercontent.com"][alt], img.gb_q, a.gb_B img');
      if (pic?.src) avatarUrl = pic.src;
    }

    const loggedIn = Boolean(composer && !signInEl);
    return {
      loggedIn,
      email: email || (loggedIn ? "Gemini Web Session" : ""),
      name,
      avatarUrl,
      hasComposer: Boolean(composer),
      reason: loggedIn ? "" : "NOT_LOGGED_IN",
    };
  }

  async function waitForComposer(timeoutMs = 8000) {
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      const session = detectGeminiSession();
      if (session.reason === "SIGN_IN_PAGE" || session.reason === "SIGN_IN_REQUIRED") {
        return { ok: false, error: "NOT_LOGGED_IN", session };
      }
      const comp = findComposer();
      if (comp) {
        return { ok: true, composer: comp, session };
      }
      await sleep(250);
    }
    const finalSession = detectGeminiSession();
    return {
      ok: Boolean(finalSession.hasComposer && finalSession.loggedIn),
      composer: findComposer(),
      session: finalSession,
      error: finalSession.loggedIn ? "NO_COMPOSER" : "NOT_LOGGED_IN",
    };
  }

  function dataUrlToFile(dataUrl, filename = "question.jpg") {
    const [header, b64] = String(dataUrl || "").split(",", 2);
    const mimeMatch = (header || "").match(/data:([^;]+);base64/i);
    const mime = mimeMatch ? mimeMatch[1] : "image/jpeg";
    const bin = atob(b64 || "");
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) {
      bytes[i] = bin.charCodeAt(i);
    }
    return new File([bytes], filename, { type: mime });
  }

  function countAttachmentPreviews() {
    const sels = [
      'uploader-file-preview',
      'file-preview',
      '[data-test-id*="image-preview"]',
      '.input-area-container img[src^="blob:"]',
      '.input-area-container img[src^="data:"]',
      'input-container img[src^="blob:"]',
      'button[aria-label*="Remove file" i]',
      'button[aria-label*="Xóa tệp" i]',
      'button[aria-label*="Remove image" i]',
      'button[aria-label*="Xóa hình ảnh" i]',
    ];
    let n = 0;
    for (const s of sels) {
      n += document.querySelectorAll(s).length;
    }
    return n;
  }

  async function attachScreenshotToGemini(composer, dataUrl) {
    const file = dataUrlToFile(dataUrl, "quiz_capture.jpg");
    const beforeCount = countAttachmentPreviews();

    const makeTransfer = () => {
      const dt = new DataTransfer();
      dt.items.add(file);
      return dt;
    };

    const waitPreviewAdded = async (waitMs = 2400) => {
      const end = Date.now() + waitMs;
      while (Date.now() < end) {
        if (countAttachmentPreviews() > beforeCount) return true;
        await sleep(120);
      }
      return false;
    };

    // Method 1: ClipboardEvent('paste') directly onto focused composer
    composer.focus();
    try {
      const pasteDt = makeTransfer();
      const pasteEvt = new ClipboardEvent("paste", {
        bubbles: true,
        cancelable: true,
        clipboardData: pasteDt,
      });
      composer.dispatchEvent(pasteEvt);
      if (await waitPreviewAdded(2200)) return true;
    } catch {}

    // Method 2: Drag & drop event onto composer / input container
    try {
      const dropTarget =
        composer.closest("input-area-v2, rich-textarea, .input-area-container, form") || composer;
      const dropDt = makeTransfer();
      dropTarget.dispatchEvent(new DragEvent("dragenter", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      dropTarget.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      dropTarget.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      if (await waitPreviewAdded(2400)) return true;
    } catch {}

    // Method 3: Native <input type="file">
    try {
      const inputs = [...document.querySelectorAll('input[type="file"]')];
      for (const inp of inputs) {
        const dt = makeTransfer();
        inp.files = dt.files;
        inp.dispatchEvent(new Event("change", { bubbles: true }));
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        if (await waitPreviewAdded(2800)) return true;
      }
    } catch {}

    return false;
  }

  function insertPrompt(composer, promptText) {
    composer.focus();
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(composer);
      sel.removeAllRanges();
      sel.addRange(range);
      if (document.execCommand("insertText", false, promptText)) {
        composer.dispatchEvent(new InputEvent("input", { bubbles: true, data: promptText }));
        return true;
      }
    } catch {}

    if (composer.tagName === "TEXTAREA") {
      composer.value = promptText;
      composer.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    }

    composer.textContent = promptText;
    composer.dispatchEvent(new InputEvent("input", { bubbles: true, data: promptText }));
    return true;
  }

  function findSendButton() {
    const sels = [
      'button[aria-label*="Send message" i]',
      'button[aria-label*="Gửi tin nhắn" i]',
      'button[aria-label*="Send" i]',
      'button[aria-label*="Gửi" i]',
      'button[data-testid="send-button"]',
      "button.send-button",
      ".send-button-container button",
    ];
    for (const s of sels) {
      const btns = [...document.querySelectorAll(s)];
      for (const b of btns) {
        if (b.offsetParent !== null && !b.disabled && b.getAttribute("aria-disabled") !== "true") {
          return b;
        }
      }
    }
    return null;
  }

  function getResponsesSnapshot() {
    const nodes = [
      ...document.querySelectorAll(
        'model-response, .model-response-text, message-content, [data-test-id="model-response"]'
      ),
    ];
    const texts = nodes.map(textOf).filter(Boolean);
    const stopBtn = [...document.querySelectorAll("button")].some((b) => {
      if (b.offsetParent === null) return false;
      const lbl = ((b.getAttribute("aria-label") || "") + " " + textOf(b)).toLowerCase();
      return /stop\s*(?:generating|streaming|response)|dừng\s*(?:tạo|trả\s*lời)|^dừng$|^stop$/i.test(lbl);
    });
    return {
      count: texts.length,
      last: texts.length ? texts[texts.length - 1] : "",
      streaming: stopBtn,
    };
  }

  function buildPrompt({ mode, questionType, lang }) {
    const isEn = lang === "en";
    const typeHint =
      questionType === "mcq"
        ? isEn
          ? "This is a multiple-choice or True/False question."
          : "Đây là câu hỏi Trắc nghiệm hoặc Đúng/Sai."
        : questionType === "fill"
          ? isEn
            ? "This is a short-answer / fill-in-the-blank question."
            : "Đây là câu hỏi Điền khuyết / Trả lời ngắn."
          : questionType === "essay"
            ? isEn
              ? "This is an essay / open-ended question."
              : "Đây là câu hỏi Tự luận."
            : isEn
              ? "Auto-detect whether the question is mcq, fill, or essay."
              : "Tự nhận diện dạng câu hỏi (mcq, fill hoặc essay).";

    if (mode === "accurate") {
      return isEn
        ? [
            "Look carefully at the attached quiz screenshot.",
            typeHint,
            "Read every option, formula, number, and diagram carefully and verify the answer step by step internally.",
            "Reply strictly using ONLY these two fields at the end (no extra intro/outro):",
            "TYPE: mcq|fill|essay",
            "ANSWER: <exact final answer only: e.g. A or B, D or short value; for essay give concise complete answer; if unreadable return ?>",
          ].join("\n")
        : [
            "Hãy nhìn thật kỹ ảnh chụp màn hình câu hỏi đính kèm.",
            typeHint,
            "Đọc kỹ từng đáp án, công thức, con số, hình vẽ và kiểm tra chéo cẩn thận trước khi kết luận.",
            "Trả lời ngắn gọn, đúng chuẩn theo đúng 2 dòng sau (không rào đón dư thừa):",
            "TYPE: mcq|fill|essay",
            "ANSWER: <chỉ ghi đáp án cuối: VD A hoặc B, D hoặc a: Đúng | b: Sai | c: Đúng | d: Sai hoặc giá trị điền khuyết; nếu tự luận viết câu trả lời súc tích; nếu ảnh không rõ trả ?>",
          ].join("\n");
    }

    return isEn
      ? [
          "Solve the question in the attached screenshot as fast and accurately as possible.",
          typeHint,
          "Reply strictly using ONLY these two lines:",
          "TYPE: mcq|fill|essay",
          "ANSWER: <final answer only, e.g. A or B, D or short answer; if unreadable return ?>",
        ].join("\n")
      : [
          "Giải nhanh câu hỏi trong ảnh đính kèm chính xác nhất.",
          typeHint,
          "Chỉ trả lời đúng 2 dòng theo định dạng:",
          "TYPE: mcq|fill|essay",
          "ANSWER: <chỉ ghi đáp án cuối cùng, VD: A hoặc B, D hoặc kết quả ngắn; nếu tự luận ghi ý chính ngắn gọn; nếu không thấy câu hỏi trả ?>",
        ].join("\n");
  }

  function parseGeminiOutput(rawText, requestedType) {
    let clean = String(rawText || "")
      .replace(/```[\w]*\n?/g, "")
      .replace(/\*\*/g, "")
      .trim();

    let detectedType = requestedType && requestedType !== "auto" ? requestedType : "";
    const typeMatch = clean.match(/\bTYPE\s*:\s*(mcq|fill|essay)\b/i);
    if (!detectedType && typeMatch) {
      detectedType = typeMatch[1].toLowerCase();
    }

    let answer = clean;
    const ansMatch = clean.match(/\bANSWER\s*:\s*([\s\S]+)$/i);
    if (ansMatch) {
      answer = ansMatch[1].trim();
    } else {
      answer = clean.replace(/\bTYPE\s*:\s*(?:mcq|fill|essay)\b/gi, "").trim();
    }

    // Compact single MCQ option if clearly phrased
    const singleMcq = answer.match(/^(?:đáp\s*án(?:\s*đúng)?\s*(?:là)?\s*[:\-]?\s*)?\(?([A-D])\)?\.?$/i);
    if (singleMcq) {
      answer = singleMcq[1].toUpperCase();
      if (!detectedType) detectedType = "mcq";
    }

    if (!detectedType) {
      if (/^[A-D](?:\s*,\s*[A-D])*$/i.test(answer) || /\b[a-d]\s*:\s*(?:đúng|sai|true|false)/i.test(answer)) {
        detectedType = "mcq";
      } else if (answer.length <= 40 && !answer.includes("\n")) {
        detectedType = "fill";
      } else {
        detectedType = "essay";
      }
    }

    return {
      answer: answer || "?",
      questionType: detectedType,
    };
  }

  async function triggerNewChat() {
    const btn = document.querySelector(
      'a[href="/app"], button[aria-label*="New chat" i], button[aria-label*="Cuộc trò chuyện mới" i]'
    );
    if (btn && btn.offsetParent !== null) {
      btn.click();
      await sleep(700);
    }
  }

  async function solveViaGemini({ imageDataUrl, mode, questionType, lang, newChat }) {
    const ready = await waitForComposer(9000);
    if (!ready.ok || !ready.composer) {
      return {
        ok: false,
        needsLogin: true,
        error:
          lang === "en"
            ? "Please sign in to Gemini Web (gemini.google.com) first."
            : "Vui lòng đăng nhập Gemini Web (gemini.google.com) trước.",
      };
    }

    if (newChat) {
      await triggerNewChat();
    }

    const composer = findComposer();
    if (!composer) {
      return { ok: false, error: lang === "en" ? "Gemini input box not found." : "Không tìm thấy ô nhập Gemini." };
    }

    const attached = await attachScreenshotToGemini(composer, imageDataUrl);
    if (!attached) {
      return {
        ok: false,
        error:
          lang === "en"
            ? "Could not attach screenshot to Gemini composer. Keep the Gemini tab open and try again."
            : "Không thể đính kèm ảnh chụp vào Gemini Web. Hãy mở tab Gemini lên một lần rồi thử lại.",
      };
    }

    const before = getResponsesSnapshot();
    const prompt = buildPrompt({ mode, questionType, lang });
    insertPrompt(composer, prompt);

    // Wait up to 3.5s for Send button to finish thumbnail upload and activate
    let sendBtn = null;
    const sendWaitEnd = Date.now() + 3500;
    while (Date.now() < sendWaitEnd) {
      sendBtn = findSendButton();
      if (sendBtn) break;
      await sleep(150);
    }
    if (sendBtn) {
      sendBtn.click();
    } else {
      composer.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true })
      );
    }

    const maxWaitMs = mode === "accurate" ? 85000 : 55000;
    const deadline = Date.now() + maxWaitMs;
    let lastText = "";
    let stableTicks = 0;

    while (Date.now() < deadline) {
      await sleep(350);
      const snap = getResponsesSnapshot();
      const hasNew = snap.count > before.count || (snap.last && snap.last !== before.last);
      if (!hasNew) continue;

      const cur = snap.last.trim();
      if (!cur || cur === "..." || /^(?:đang\s*(?:suy\s*nghĩ|tải|tạo)|thinking|just\s*a\s*sec)/i.test(cur)) {
        stableTicks = 0;
        lastText = cur;
        continue;
      }

      if (cur === lastText && !snap.streaming) {
        stableTicks += 1;
      } else {
        lastText = cur;
        stableTicks = 0;
      }

      if (!snap.streaming && stableTicks >= 2) {
        const parsed = parseGeminiOutput(cur, questionType);
        return {
          ok: true,
          answer: parsed.answer,
          questionType: parsed.questionType,
          raw: cur,
        };
      }
    }

    if (lastText) {
      const parsed = parseGeminiOutput(lastText, questionType);
      return {
        ok: true,
        answer: parsed.answer,
        questionType: parsed.questionType,
        raw: lastText,
      };
    }

    return {
      ok: false,
      error: lang === "en" ? "Gemini Web timed out. Please try again." : "Gemini Web phản hồi quá lâu. Hãy thử lại.",
    };
  }

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || typeof message !== "object") return;
    if (message.type === "CHECK_GEMINI_SESSION") {
      waitForComposer(1800)
        .then((res) => sendResponse({ ok: true, session: res.session || detectGeminiSession() }))
        .catch((err) => sendResponse({ ok: false, error: err?.message || "CHECK_ERROR" }));
      return true;
    }
    if (message.type === "SOLVE_VIA_GEMINI") {
      solveViaGemini(message)
        .then(sendResponse)
        .catch((err) => sendResponse({ ok: false, error: err?.message || "GEMINI_ERROR" }));
      return true;
    }
  });
})();
