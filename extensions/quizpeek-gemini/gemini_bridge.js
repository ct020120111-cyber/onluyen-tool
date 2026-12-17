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

  function countAttachmentPreviews(scopeRoot) {
    const root = scopeRoot || document;
    const sels = [
      "uploader-file-preview",
      "file-preview",
      "thumbnail-preview",
      '[data-test-id*="image-preview" i]',
      '[data-test-id*="file-preview" i]',
      'img[src^="blob:"]',
      'img[src^="data:"]',
      'button[aria-label*="Remove file" i]',
      'button[aria-label*="Xóa tệp" i]',
      'button[aria-label*="Remove image" i]',
      'button[aria-label*="Xóa hình ảnh" i]',
      'button[aria-label*="Remove attachment" i]',
      'button[aria-label*="Xóa tệp đính kèm" i]',
      '[role="progressbar"]',
    ];
    let n = 0;
    for (const s of sels) {
      n += root.querySelectorAll(s).length;
    }
    return n;
  }

  function clearPendingAttachments(scopeRoot) {
    const root = scopeRoot || document;
    const removeBtns = root.querySelectorAll(
      'button[aria-label*="Remove file" i], button[aria-label*="Xóa tệp" i], ' +
        'button[aria-label*="Remove image" i], button[aria-label*="Xóa hình ảnh" i], ' +
        'button[aria-label*="Remove attachment" i]'
    );
    for (const btn of removeBtns) {
      try {
        btn.click();
      } catch {}
    }
  }

  async function attachScreenshotToGemini(composer, dataUrl) {
    const inputWrap =
      composer.closest("input-area-v2, fieldset, form, .input-area-container, .bottom-container") ||
      composer.parentElement?.parentElement ||
      document;

    clearPendingAttachments(inputWrap);
    await sleep(120);

    const file = dataUrlToFile(dataUrl, "quiz_capture.jpg");
    const beforeCount = countAttachmentPreviews(inputWrap);
    const beforeImgs = inputWrap.querySelectorAll("img").length;

    const makeTransfer = () => {
      const dt = new DataTransfer();
      dt.items.add(file);
      return dt;
    };

    const waitUploadSettled = async (waitMs = 4200) => {
      let sawMutation = false;
      const obs = new MutationObserver((mutations) => {
        for (const m of mutations) {
          if (m.addedNodes && m.addedNodes.length > 0) {
            sawMutation = true;
            break;
          }
        }
      });
      const observeTarget = inputWrap === document ? document.body : inputWrap;
      if (observeTarget) {
        obs.observe(observeTarget, { childList: true, subtree: true });
      }
      try {
        const end = Date.now() + waitMs;
        let sawPreview = false;
        while (Date.now() < end) {
          const curCount = countAttachmentPreviews(inputWrap);
          const curImgs = inputWrap.querySelectorAll("img").length;
          if (curCount > beforeCount || curImgs > beforeImgs) {
            sawPreview = true;
            // Once preview appears and send button is ready (or short settle), stop immediately
            if (findSendButton() || curImgs > beforeImgs) {
              await sleep(220);
              return { ok: true, triggered: true };
            }
          }
          await sleep(140);
        }
        return {
          ok: sawPreview,
          triggered: sawPreview || sawMutation || countAttachmentPreviews(inputWrap) > beforeCount || inputWrap.querySelectorAll("img").length > beforeImgs,
        };
      } finally {
        obs.disconnect();
      }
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
      const res1 = await waitUploadSettled(4000);
      if (res1.ok || res1.triggered) return true;
    } catch {}

    // Safety check before Method 2: never double-attach if DOM changed async
    if (countAttachmentPreviews(inputWrap) > beforeCount || inputWrap.querySelectorAll("img").length > beforeImgs) {
      return true;
    }

    // Method 2: Drag & drop event onto composer / input container
    try {
      const dropTarget =
        composer.closest("input-area-v2, rich-textarea, .input-area-container, form") || composer;
      const dropDt = makeTransfer();
      dropTarget.dispatchEvent(new DragEvent("dragenter", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      dropTarget.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      dropTarget.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dropDt }));
      const res2 = await waitUploadSettled(4000);
      if (res2.ok || res2.triggered) return true;
    } catch {}

    if (countAttachmentPreviews(inputWrap) > beforeCount || inputWrap.querySelectorAll("img").length > beforeImgs) {
      return true;
    }

    // Method 3: Native <input type="file">
    try {
      const inputs = [...document.querySelectorAll('input[type="file"]')];
      for (const inp of inputs) {
        const dt = makeTransfer();
        inp.files = dt.files;
        inp.dispatchEvent(new Event("change", { bubbles: true }));
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        const res3 = await waitUploadSettled(4200);
        if (res3.ok || res3.triggered) return true;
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
    const careful =
      mode === "accurate"
        ? isEn
          ? "Analyze carefully and verify all formulas/details internally before replying."
          : "Suy luận và kiểm tra kỹ công thức, số liệu trước khi chốt kết quả."
        : isEn
          ? "Answer fast and accurately."
          : "Giải nhanh và chính xác nhất.";

    const fmtRules = isEn
      ? [
          "Strict output format (reply ONLY in these 2 lines, NO explanation, NO markdown, NO extra words):",
          "TYPE: mcq|tf|fill|essay",
          "ANSWER: <exact output according to rule below>",
          "Rules for ANSWER:",
          "- Single/multiple-choice (mcq): ONLY the capital letter(s) e.g. A or B or C or D (never include option text).",
          "- True/False a/b/c/d (tf): exact format `a) Đ b) S c) Đ d) S` (use Đ for True, S for False).",
          "- Short fill-in (fill): ONLY the exact value/word to type.",
          "- Essay / open-ended (essay): clean direct answer text ready to paste (no greeting/intro).",
          "- If unreadable/missing question: ?",
        ]
      : [
          "Quy tắc trả lời BẮT BUỘC (chỉ xuất đúng 2 dòng dưới, TUYỆT ĐỐI KHÔNG giải thích, KHÔNG rào đón):",
          "TYPE: mcq|tf|fill|essay",
          "ANSWER: <đáp án theo đúng chuẩn bên dưới>",
          "Chuẩn ANSWER theo từng dạng:",
          "- Trắc nghiệm (mcq): CHỈ ghi chữ cái in hoa A, B, C hoặc D (ví dụ: C — KHÔNG chép lại nội dung phương án).",
          "- Đúng/Sai nhiều ý a,b,c,d (tf): ghi đúng mẫu `a) Đ b) S c) Đ d) S`.",
          "- Điền ngắn (fill): CHỈ ghi đúng giá trị cần điền.",
          "- Tự luận (essay): viết thẳng câu trả lời hoàn chỉnh, mạch lạc để người dùng dán trực tiếp vào bài (không chào hỏi, không thừa chữ).",
          "- Không thấy câu hỏi: ?",
        ];

    const typeFocus =
      questionType === "mcq"
        ? isEn
          ? "This question is MCQ or True/False."
          : "Câu hỏi này là Trắc nghiệm A/B/C/D hoặc Đúng/Sai a)b)c)d)."
        : questionType === "fill"
          ? isEn
            ? "This question is Short Fill-in."
            : "Câu hỏi này là Điền ngắn."
          : questionType === "essay"
            ? isEn
              ? "This question is Essay."
              : "Câu hỏi này là Tự luận."
            : "";

    return [careful, typeFocus, ...fmtRules].filter(Boolean).join("\n");
  }

  function normalizeTrueFalse(raw) {
    const matches = [
      ...String(raw || "").matchAll(
        /(?:^|[\s,;|/\-])\(?([a-d])\)?\s*(?:[).:\-]+|=|->|=>)?\s*(đúng|dung|true|đ|t|sai|false|s|f)\b/gi
      ),
    ];
    if (!matches.length) return "";
    const map = {};
    for (const m of matches) {
      const k = m[1].toLowerCase();
      const v = m[2].toLowerCase();
      map[k] = ["đúng", "dung", "true", "đ", "t"].includes(v) ? "Đ" : "S";
    }
    const keys = ["a", "b", "c", "d"].filter((k) => map[k]);
    if (keys.length < 2) return "";
    return keys.map((k) => `${k}) ${map[k]}`).join(" ");
  }

  function parseGeminiOutput(rawText, requestedType) {
    let clean = String(rawText || "")
      .replace(/```[\w]*\n?/g, "")
      .replace(/```/g, "")
      .replace(/\*\*/g, "")
      .trim();

    let detectedType = requestedType && requestedType !== "auto" ? requestedType : "";
    const typeMatch = clean.match(/\bTYPE\s*:\s*(mcq|tf|fill|essay)\b/i);
    if (!detectedType && typeMatch) {
      detectedType = typeMatch[1].toLowerCase();
    }

    let answer = clean;
    const ansMatch = clean.match(/\bANSWER\s*:\s*([\s\S]+)$/i);
    if (ansMatch) {
      answer = ansMatch[1].trim();
    } else {
      answer = clean.replace(/\bTYPE\s*:\s*(?:mcq|tf|fill|essay)\b/gi, "").trim();
    }

    // Check True/False a) Đ b) S c) Đ d) S pattern first
    const tfNorm = normalizeTrueFalse(answer);
    if (tfNorm && (detectedType === "tf" || detectedType === "mcq" || !detectedType)) {
      return {
        answer: tfNorm,
        questionType: "mcq",
        autoCopy: false,
      };
    }

    // Strip any option text after A/B/C/D for MCQ
    if (detectedType === "mcq" || (!detectedType && /^(?:đáp\s*án(?:\s*đúng)?(?:\s*là)?\s*[:\-]?\s*)?\(?([A-D])\)?(?:[\s.:)\-]|$)/i.test(answer))) {
      const mSingle = answer.match(
        /^(?:đáp\s*án(?:\s*đúng)?(?:\s*là)?\s*[:\-]?\s*)?\(?([A-D])\)?(?:[\s.:)\-].*)?$/is
      );
      const mMulti = answer.match(/^([A-D](?:\s*,\s*[A-D])+)$/i);
      if (mMulti) {
        return {
          answer: mMulti[1].toUpperCase().replace(/\s+/g, ""),
          questionType: "mcq",
          autoCopy: false,
        };
      }
      if (mSingle && answer.length <= 160 && !answer.includes("\n")) {
        return {
          answer: mSingle[1].toUpperCase(),
          questionType: "mcq",
          autoCopy: false,
        };
      }
    }

    if (!detectedType || detectedType === "tf") {
      if (answer.length <= 40 && !answer.includes("\n")) {
        detectedType = "fill";
      } else {
        detectedType = "essay";
      }
    }

    return {
      answer: answer || "?",
      questionType: detectedType,
      autoCopy: detectedType === "essay" || detectedType === "fill",
    };
  }

  let isSolving = false;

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
    if (isSolving) {
      return {
        ok: false,
        error: lang === "en" ? "Already processing a screenshot." : "Đang xử lý ảnh trước đó.",
      };
    }
    isSolving = true;
    try {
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

      // Wait up to 4.5s for Send button to finish thumbnail upload and activate
      let sendBtn = null;
      const sendWaitEnd = Date.now() + 4500;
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
            autoCopy: Boolean(parsed.autoCopy),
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
          autoCopy: Boolean(parsed.autoCopy),
          raw: lastText,
        };
      }

      return {
        ok: false,
        error: lang === "en" ? "Gemini Web timed out. Please try again." : "Gemini Web phản hồi quá lâu. Hãy thử lại.",
      };
    } finally {
      isSolving = false;
    }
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
