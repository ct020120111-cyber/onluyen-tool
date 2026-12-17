(() => {
  if (window.__quizPeekGeminiToastLoaded) return;
  window.__quizPeekGeminiToastLoaded = true;

  let dismissTimer = null;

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
    const isWritten = !message.loading && !isError && (questionType === "fill" || questionType === "essay");
    const isEssay = !message.loading && !isError && (questionType === "essay" || text.length > 40 || text.includes("\n"));
    const isMultiOrLong = !isEssay && (questionType === "fill" || (text.length > 5 && text !== "..."));

    el.id = "__quizpeek_answer_toast";

    const mainTextEl = document.createElement("div");
    mainTextEl.textContent = text;
    mainTextEl.style.whiteSpace = isEssay ? "pre-wrap" : "normal";
    el.appendChild(mainTextEl);

    el.title = isEn ? "Click to dismiss" : "Bấm để đóng";
    el.addEventListener("click", () => el.remove());

    Object.assign(el.style, {
      position: "fixed",
      right: "20px",
      bottom: "20px",
      zIndex: "2147483647",
      transform: "scale(1)",
      transformOrigin: "bottom right",
      maxWidth: isEssay ? "460px" : isMultiOrLong ? "420px" : "none",
      padding: isEssay ? "14px 18px" : isMultiOrLong ? "12px 18px" : "14px 22px",
      borderRadius: "14px",
      background: isError ? "rgba(127,29,29,.95)" : "rgba(17,17,27,.94)",
      backdropFilter: "blur(12px)",
      WebkitBackdropFilter: "blur(12px)",
      color: "#fff",
      font: isEssay
        ? "600 14.5px/1.45 Inter, system-ui, -apple-system, sans-serif"
        : isMultiOrLong
          ? "800 20px/1.35 Inter, system-ui, -apple-system, sans-serif"
          : "800 30px Inter, system-ui, -apple-system, sans-serif",
      boxShadow: "0 8px 32px rgba(0,0,0,.4), 0 0 0 1px rgba(255,255,255,.1)",
      letterSpacing: isEssay ? "-.01em" : "-.02em",
      textAlign: isEssay ? "left" : "center",
      wordBreak: "break-word",
      cursor: "pointer"
    });

    document.documentElement.appendChild(el);

    if (!message.loading) {
      const timeoutMs =
        questionType === "essay" || (isWritten && isEssay)
          ? 15000
          : isWritten
            ? 10000
            : isEssay
              ? 6000
              : isMultiOrLong
                ? 4000
                : 2500;
      dismissTimer = setTimeout(() => el.remove(), timeoutMs);
    }
  });
})();
