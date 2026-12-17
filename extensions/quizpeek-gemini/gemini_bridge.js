(() => {
  if (window.__quizPeekGeminiBridgeLoaded) return;
  window.__quizPeekGeminiBridgeLoaded = true;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function textOf(el) {
    return String(el?.innerText || el?.textContent || "").trim();
  }

  function cleanMathToPlain(tex) {
    return String(tex || "")
      .replace(/\\Delta/g, "Δ")
      .replace(/\\alpha/g, "α")
      .replace(/\\beta/g, "β")
      .replace(/\\gamma/g, "γ")
      .replace(/\\pi/g, "π")
      .replace(/\\infty/g, "∞")
      .replace(/\\le(?:q)?/g, "≤")
      .replace(/\\ge(?:q)?/g, "≥")
      .replace(/\\ne(?:q)?/g, "≠")
      .replace(/\\approx/g, "≈")
      .replace(/\\cdot/g, "·")
      .replace(/\\times/g, "×")
      .replace(/\\div/g, "÷")
      .replace(/\\pm/g, "±")
      .replace(/\\in\b/g, "∈")
      .replace(/\\cup/g, "∪")
      .replace(/\\cap/g, "∩")
      .replace(/\\to|\\rightarrow/g, "→")
      .replace(/\\Rightarrow/g, "⇒")
      .replace(/\\Leftrightarrow/g, "⇔")
      .replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, "($1)/($2)")
      .replace(/\\sqrt\{([^{}]+)\}/g, "√($1)")
      .replace(/\\left|\\right|\\text\{([^{}]+)\}|\\mathrm\{([^{}]+)\}/g, "$1$2")
      .replace(/[{}]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function extractCleanNodeText(node) {
    if (!node) return "";
    let clone = null;
    try {
      clone = node.cloneNode(true);
      // 1. Replace KaTeX blocks (which split every symbol vertically in innerText) with clean inline text
      for (const k of clone.querySelectorAll(".katex, math-inline, math-block")) {
        const ann = k.querySelector('annotation[encoding="application/x-tex"]');
        const tex = ann ? cleanMathToPlain(ann.textContent || "") : "";
        const replacement =
          tex || (k.querySelector(".katex-mathml")?.textContent || k.textContent || "").replace(/\s+/g, " ").trim();
        k.replaceWith(document.createTextNode(replacement));
      }
      // 2. Remove duplicate/hidden accessibility mathml spans & stray katex-html visual fragments
      for (const m of clone.querySelectorAll(".katex-mathml, .katex-html, .cdk-visually-hidden")) {
        m.remove();
      }
      // 3. Preserve line breaks for <br> and block elements on detached clone
      for (const br of clone.querySelectorAll("br")) {
        br.replaceWith(document.createTextNode("\n"));
      }
      for (const blk of clone.querySelectorAll("p, li, div, h1, h2, h3, h4, h5, h6, pre, blockquote")) {
        blk.appendChild(document.createTextNode("\n"));
      }
      return String(clone.textContent || "")
        .replace(/\r/g, "")
        .replace(/[ \t]+\n/g, "\n")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
    } catch {
      return textOf(node);
    }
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

  async function insertPromptReliable(composer, promptText) {
    const hasPrompt = (el) => {
      const txt = textOf(el);
      return Boolean(txt.includes("QUESTION:") && txt.includes("TYPE:") && txt.includes("ANSWER:"));
    };

    const fireSyncEvents = (el) => {
      try {
        el.dispatchEvent(
          new InputEvent("beforeinput", { bubbles: true, cancelable: true, inputType: "insertText", data: promptText })
        );
      } catch {}
      try {
        el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: promptText }));
      } catch {
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
      el.dispatchEvent(new Event("change", { bubbles: true }));
      el.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, key: " ", code: "Space", keyCode: 32 }));
      el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, key: " ", code: "Space", keyCode: 32 }));
    };

    // 1. Try execCommand('insertText') and verify DOM actually contains prompt
    composer.focus();
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(composer);
      sel.removeAllRanges();
      sel.addRange(range);
      document.execCommand("delete", false);
      document.execCommand("insertText", false, promptText);
      fireSyncEvents(composer);
      await sleep(160);
      if (hasPrompt(composer)) return true;
    } catch {}

    // 2. Try ClipboardEvent('paste') with text/plain (handled by Quill even in background tabs)
    composer.focus();
    try {
      const dt = new DataTransfer();
      dt.setData("text/plain", promptText);
      composer.dispatchEvent(
        new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: dt })
      );
      await sleep(180);
      if (hasPrompt(composer)) return true;
    } catch {}

    // 3. Direct Quill/Angular DOM <p> lines + input/keyup sync events (guaranteed in inactive tabs)
    if (composer.tagName === "TEXTAREA") {
      composer.value = promptText;
      fireSyncEvents(composer);
      await sleep(180);
      return hasPrompt(composer);
    }

    while (composer.firstChild) {
      composer.removeChild(composer.firstChild);
    }
    for (const line of promptText.split("\n")) {
      const p = document.createElement("p");
      if (line) {
        p.textContent = line;
      } else {
        p.appendChild(document.createElement("br"));
      }
      composer.appendChild(p);
    }
    composer.classList.remove("ql-blank");
    composer.focus();
    fireSyncEvents(composer);
    await sleep(360);
    return hasPrompt(composer);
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
    const texts = nodes.map(extractCleanNodeText).filter(Boolean);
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
          "Strict output format (reply ONLY in these 3 lines, NO explanation, NO markdown, NO extra words):",
          "QUESTION: <question number visible in image e.g. Question 3 or Câu 3, or — if not shown>",
          "TYPE: mcq|tf|fill|essay",
          "ANSWER: <exact output according to rule below>",
          "Rules for ANSWER:",
          "- Single/multiple-choice (mcq): ONLY the capital letter(s) e.g. A or B or C or D (never include option text).",
          "- True/False multi-statement (tf): MUST list ALL items on one line as `a) Đ b) S c) Đ d) S` (Đ = True, S = False; never return only one letter).",
          "- Short fill-in (fill): ONLY the exact value/word to type.",
          "- Essay / open-ended (essay): clean direct answer text ready to paste (no greeting/intro).",
          "- If unreadable/missing question: ?",
        ]
      : [
          "Quy tắc trả lời BẮT BUỘC (chỉ xuất đúng 3 dòng dưới, TUYỆT ĐỐI KHÔNG giải thích, KHÔNG rào đón):",
          "QUESTION: <số câu đang làm trong ảnh, VD: Câu 3; nếu ảnh không ghi số câu thì ghi —>",
          "TYPE: mcq|tf|fill|essay",
          "ANSWER: <đáp án theo đúng chuẩn bên dưới>",
          "Chuẩn ANSWER theo từng dạng:",
          "- Trắc nghiệm A/B/C/D (mcq): CHỈ ghi chữ cái in hoa A, B, C hoặc D (ví dụ: C — KHÔNG chép lại nội dung phương án).",
          "- Đúng/Sai các ý a,b,c,d (tf): BẮT BUỘC ghi đủ cả 4 ý theo đúng mẫu `a) Đ b) S c) Đ d) S` (Đ = Đúng, S = Sai; KHÔNG chỉ ghi 1 chữ).",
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
        /(?:^|[\s,;|/.\-\n])\(?([a-d])\)?\s*(?:[).:\-]+|=|->|=>)?\s*(đúng|dung|true|đ|t|sai|false|s|f)(?=$|[\s,;|/.\-\n)])/gi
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

  function extractQuestionLabel(cleanText, lang) {
    const m = cleanText.match(/\bQUESTION\s*:\s*([^\n]+?)(?=\s*\bTYPE\s*:|\n|$)/i);
    if (!m) return "";
    let val = m[1].trim().replace(/^[\[\("']+|[\]\)"'.:]+$/g, "").trim();
    if (!val || /^(?:—|-+|–+|n\/a|none|unknown|không\s*rõ|khong\s*ro|\?)$/i.test(val)) {
      return "";
    }
    if (/^\d{1,3}$/.test(val)) {
      return lang === "en" ? `Question ${val}` : `Câu ${val}`;
    }
    const normVi = val.match(/^(?:câu\s*(?:hỏi\s*)?(?:số\s*)?|bài\s*)(\d{1,3})\b/i);
    if (normVi) {
      const prefix = /^bài/i.test(val) ? "Bài" : "Câu";
      return `${prefix} ${normVi[1]}`;
    }
    const normEn = val.match(/^(?:question|q\.?)\s*#?\s*(\d{1,3})\b/i);
    if (normEn) {
      return `Question ${normEn[1]}`;
    }
    return val.slice(0, 24);
  }

  function parseGeminiOutput(rawText, requestedType, lang = "vi") {
    let clean = String(rawText || "")
      .replace(/```[\w]*\n?/g, "")
      .replace(/```/g, "")
      .replace(/\*\*/g, "")
      .trim();

    const questionLabel = extractQuestionLabel(clean, lang);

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
      answer = clean
        .replace(/\bQUESTION\s*:[^\n]*/gi, "")
        .replace(/\bTYPE\s*:\s*(?:mcq|tf|fill|essay)\b/gi, "")
        .trim();
    }

    // Check True/False a) Đ b) S c) Đ d) S pattern first (MUST run before MCQ)
    const tfNorm = normalizeTrueFalse(answer);
    if (tfNorm && (detectedType === "tf" || detectedType === "mcq" || !detectedType)) {
      return {
        answer: tfNorm,
        questionType: "tf",
        questionLabel,
        autoCopy: false,
      };
    }

    const firstLine = (answer.split("\n")[0] || "").trim();

    if (detectedType !== "tf") {
      // Extract single MCQ letter even if Gemini unexpectedly wrote explanation paragraphs
      const mcqMatch =
        answer.match(/^(?:đáp\s*án(?:\s*đúng)?(?:\s*là)?\s*[:\-]?\s*)?\(?([A-D])\)?(?:[.\s)\-]|$)/i) ||
        answer.match(/(?:đáp\s*án\s*(?:đúng|chính\s*xác)\s*(?:là)?\s*[:\-]?\s*)\(?([A-D])\b\)?/i) ||
        answer.match(/(?:vì\s*vậy|do\s*đó|suy\s*ra|chọn|kết\s*luận)[^A-D\n]{0,40}\b([A-D])\b[.)]?/i) ||
        firstLine.match(/^\(?([A-D])\)?[.):]?$/i);

      if (
        detectedType === "mcq" ||
        (!detectedType && mcqMatch && requestedType !== "essay" && requestedType !== "fill")
      ) {
        const mMulti = firstLine.match(/^([A-D](?:\s*,\s*[A-D])+)$/i);
        if (mMulti) {
          return {
            answer: mMulti[1].toUpperCase().replace(/\s+/g, ""),
            questionType: "mcq",
            questionLabel,
            autoCopy: false,
          };
        }
        if (mcqMatch) {
          return {
            answer: mcqMatch[1].toUpperCase(),
            questionType: "mcq",
            questionLabel,
            autoCopy: false,
          };
        }
      }
    }

    // Remove trailing chatbot conversational questions on essays/fills
    answer = answer
      .replace(/\n*(?:Bạn có muốn[^\n]*|Hãy cho mình biết[^\n]*|Would you like[^\n]*)\s*$/i, "")
      .trim();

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
      questionLabel,
      autoCopy: detectedType === "essay" || detectedType === "fill",
    };
  }

  let isSolving = false;

  async function triggerNewChat() {
    if (getResponsesSnapshot().count === 0) {
      return;
    }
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
        await waitForComposer(5000);
      }

      let composer = findComposer();
      if (!composer) {
        return { ok: false, error: lang === "en" ? "Gemini input box not found." : "Không tìm thấy ô nhập Gemini." };
      }

      // Attach screenshot FIRST so async paste/drop settles completely before inserting prompt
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

      composer = findComposer() || composer;
      const prompt = buildPrompt({ mode, questionType, lang });
      const promptOk = await insertPromptReliable(composer, prompt);
      if (!promptOk) {
        return {
          ok: false,
          error:
            lang === "en"
              ? "Failed to write prompt into Gemini input box."
              : "Không ghi được câu lệnh vào ô nhập Gemini Web.",
        };
      }

      const before = getResponsesSnapshot();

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
          const parsed = parseGeminiOutput(cur, questionType, lang);
          return {
            ok: true,
            answer: parsed.answer,
            questionType: parsed.questionType,
            questionLabel: parsed.questionLabel,
            autoCopy: Boolean(parsed.autoCopy),
            raw: cur,
          };
        }
      }

      if (lastText) {
        const parsed = parseGeminiOutput(lastText, questionType, lang);
        return {
          ok: true,
          answer: parsed.answer,
          questionType: parsed.questionType,
          questionLabel: parsed.questionLabel,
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
