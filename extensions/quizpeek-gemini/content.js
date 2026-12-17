(() => {
  if (window.__quizPeekGeminiToastLoaded) return;
  window.__quizPeekGeminiToastLoaded = true;

  let dismissTimer = null;

  async function writeClipboardPreservingFocus(text) {
    if (!text) return false;
    const prevFocus = document.activeElement;
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {}

    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      Object.assign(ta.style, {
        position: "fixed",
        left: "-9999px",
        top: "-9999px",
        opacity: "0",
      });
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const copied = document.execCommand("copy");
      ta.remove();
      if (prevFocus && typeof prevFocus.focus === "function") {
        prevFocus.focus();
      }
      return Boolean(copied);
    } catch {
      return false;
    }
  }

  function detectVisibleQuestionLabel(lang = "vi") {
    try {
      const selectors = [
        "[class*='question-number' i]",
        "[class*='question_number' i]",
        "[class*='question-title' i]",
        "[class*='questionTitle' i]",
        "[class*='active' i][class*='question' i]",
        "[aria-current='step']",
        "[aria-current='true']",
        "h1, h2, h3, h4, .question-header, .title-question, strong, b",
      ];
      for (const sel of selectors) {
        const els = document.querySelectorAll(sel);
        for (const el of els) {
          if (el.offsetParent === null) continue;
          const txt = String(el.innerText || el.textContent || "").trim();
          if (!txt || txt.length > 60) continue;
          const mVi = txt.match(/^(?:câu(?:\s*hỏi)?|bài)\s*(?:số\s*)?(\d{1,3})\b/i);
          if (mVi) {
            const prefix = /^bài/i.test(txt) ? "Bài" : "Câu";
            return `${prefix} ${mVi[1]}`;
          }
          const mEn = txt.match(/^question\s*#?\s*(\d{1,3})\b/i);
          if (mEn) {
            return lang === "en" ? `Question ${mEn[1]}` : `Câu ${mEn[1]}`;
          }
        }
      }
    } catch {}
    return "";
  }

  function parseTfItems(text) {
    const items = [];
    const rx = /\b([a-d])\)\s*([ĐS])/gi;
    let m;
    while ((m = rx.exec(String(text || ""))) !== null) {
      items.push({ key: m[1].toLowerCase(), val: m[2].toUpperCase() });
    }
    return items.length >= 2 ? items : null;
  }

  chrome.runtime.onMessage.addListener((message) => {
    if (!message || message.type !== "AI_ANSWER") return;

    document.getElementById("__quizpeek_answer_toast")?.remove();
    if (dismissTimer) {
      clearTimeout(dismissTimer);
      dismissTimer = null;
    }

    const el = document.createElement("div");
    const text = String(message.text || "");
    const questionType = message.questionType || "mcq";
    const isEn = message.lang === "en";
    const isError = text.startsWith("Lỗi:") || text.startsWith("Error:");
    const qLabel = String(message.questionLabel || "").trim() || (!isError ? detectVisibleQuestionLabel(message.lang) : "");
    const tfItems = !message.loading && !isError ? parseTfItems(text) : null;
    const isTf = Boolean(tfItems) || questionType === "tf";
    const shouldAutoCopy =
      Boolean(message.autoCopy) &&
      !message.loading &&
      !isError &&
      text !== "?" &&
      (questionType === "essay" || questionType === "fill");
    const isWritten = !message.loading && !isError && (questionType === "fill" || questionType === "essay");
    const isEssay = !message.loading && !isError && !isTf && (questionType === "essay" || text.length > 40 || text.includes("\n"));
    const isMultiOrLong = !isEssay && !isTf && (questionType === "fill" || (text.length > 5 && text !== "..."));

    el.id = "__quizpeek_answer_toast";

    // Question number / loading status header inside the small corner badge
    if (qLabel || message.loading) {
      const topBar = document.createElement("div");
      const parts = [];
      if (qLabel) parts.push(qLabel);
      if (message.loading) {
        parts.push(isEn ? "Solving..." : "Đang giải...");
      } else if (isTf) {
        parts.push(isEn ? "True/False" : "Đúng / Sai");
      }
      topBar.textContent = parts.join(" · ");
      Object.assign(topBar.style, {
        display: "inline-flex",
        alignItems: "center",
        gap: "6px",
        padding: "2px 8px",
        marginBottom: message.loading && !qLabel ? "0" : "7px",
        borderRadius: "999px",
        background: "rgba(138, 123, 248, 0.22)",
        border: "1px solid rgba(138, 123, 248, 0.45)",
        color: "#c4b5fd",
        font: "700 11.5px/1.25 Inter, system-ui, -apple-system, sans-serif",
        letterSpacing: "0.01em",
      });
      el.appendChild(topBar);
    }

    if (tfItems) {
      // Render True/False in a clean 2x2 badge grid so all a/b/c/d items always display completely without clipping
      const grid = document.createElement("div");
      Object.assign(grid.style, {
        display: "grid",
        gridTemplateColumns: "repeat(2, minmax(76px, 1fr))",
        gap: "6px",
        marginTop: "2px",
      });
      for (const item of tfItems) {
        const cell = document.createElement("div");
        const isTrue = item.val === "Đ";
        cell.textContent = `${item.key}) ${item.val}`;
        Object.assign(cell.style, {
          padding: "6px 10px",
          borderRadius: "9px",
          background: isTrue ? "rgba(16, 185, 129, 0.18)" : "rgba(239, 68, 68, 0.18)",
          border: isTrue ? "1px solid rgba(16, 185, 129, 0.45)" : "1px solid rgba(239, 68, 68, 0.45)",
          color: isTrue ? "#6ee7b7" : "#fca5a5",
          font: "800 16px/1.2 Inter, system-ui, -apple-system, sans-serif",
          textAlign: "center",
          whiteSpace: "nowrap",
        });
        grid.appendChild(cell);
      }
      el.appendChild(grid);
    } else if (!(message.loading && qLabel)) {
      const mainTextEl = document.createElement("div");
      mainTextEl.textContent = text;
      mainTextEl.style.whiteSpace = isEssay ? "pre-wrap" : "normal";
      el.appendChild(mainTextEl);
    }

    if (shouldAutoCopy) {
      const hintEl = document.createElement("div");
      hintEl.textContent = isEn
        ? "✓ Copied to clipboard — press Ctrl+V to paste"
        : "✓ Đã chép vào bộ nhớ tạm — bấm Ctrl+V để dán";
      Object.assign(hintEl.style, {
        marginTop: "8px",
        paddingTop: "6px",
        borderTop: "1px solid rgba(255,255,255,.14)",
        font: "600 11.5px/1.3 Inter, system-ui, -apple-system, sans-serif",
        color: "#6ee7b7",
        textAlign: "left",
      });
      el.appendChild(hintEl);
      writeClipboardPreservingFocus(text).then((ok) => {
        if (!ok) {
          hintEl.textContent = isEn ? "Click box to copy" : "Bấm vào khung để sao chép";
          hintEl.style.color = "#fcd34d";
        }
      });
    }

    el.title = isEn ? "Click to copy & dismiss" : "Bấm để sao chép / đóng";
    el.addEventListener("click", () => {
      if (!message.loading && !isError && text && text !== "?") {
        writeClipboardPreservingFocus(text);
      }
      el.remove();
    });

    Object.assign(el.style, {
      position: "fixed",
      right: "18px",
      bottom: "18px",
      zIndex: "2147483647",
      boxSizing: "border-box",
      transform: "scale(1)",
      transformOrigin: "bottom right",
      maxWidth: isEssay
        ? "min(460px, calc(100vw - 32px))"
        : isTf
          ? "min(300px, calc(100vw - 32px))"
          : isMultiOrLong
            ? "min(420px, calc(100vw - 32px))"
            : "min(280px, calc(100vw - 32px))",
      maxHeight: "min(70vh, 520px)",
      overflowY: "auto",
      padding: isEssay ? "13px 16px" : isTf ? "11px 13px" : isMultiOrLong ? "11px 16px" : "12px 18px",
      borderRadius: "14px",
      background: isError ? "rgba(127,29,29,.95)" : "rgba(17,17,27,.95)",
      backdropFilter: "blur(12px)",
      WebkitBackdropFilter: "blur(12px)",
      color: "#fff",
      font: isEssay
        ? "600 14px/1.45 Inter, system-ui, -apple-system, sans-serif"
        : isMultiOrLong
          ? "800 19px/1.35 Inter, system-ui, -apple-system, sans-serif"
          : "800 28px/1.15 Inter, system-ui, -apple-system, sans-serif",
      boxShadow: "0 8px 32px rgba(0,0,0,.45), 0 0 0 1px rgba(255,255,255,.12)",
      letterSpacing: isEssay ? "-.01em" : "-.02em",
      textAlign: isEssay ? "left" : "center",
      wordBreak: "break-word",
      cursor: "pointer"
    });

    document.documentElement.appendChild(el);

    if (!message.loading) {
      const timeoutMs =
        questionType === "essay" || (isWritten && isEssay)
          ? 16000
          : isWritten
            ? 10000
            : isTf
              ? 6500
              : isEssay
                ? 6000
                : isMultiOrLong
                  ? 4500
                  : 3000;
      dismissTimer = setTimeout(() => el.remove(), timeoutMs);
    }
  });
})();
