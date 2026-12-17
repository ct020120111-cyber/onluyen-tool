(() => {
  const TRANSLATIONS = {
    vi: {
      statusConnecting: "Đang kết nối...",
      statusReady: "Sẵn sàng",
      statusOff: "Đã tắt",
      themeToLight: "Chuyển sang sáng",
      themeToDark: "Chuyển sang tối",
      langToggleTitle: "Switch to English (EN)",
      powerToggleTitle: "Bật/tắt tiện ích QuizPeek Gemini",

      onboardingTitle: "Giải đề bằng Gemini Web của bạn",
      onboardingSub: "Miễn phí · Không giới hạn lượt qua gemini.google.com",
      perkFast: "Dán ảnh & trả lời thẳng qua tab Gemini đã đăng nhập",
      perkAuto: "Tự nhận diện Trắc nghiệm / Đúng-Sai / Điền / Tự luận",
      perkFreeHtml: "<strong>Miễn phí 100%</strong> · Không cần API Key hay nạp tiền",
      geminiLoginBtn: "Mở & Đăng nhập Gemini Web",
      geminiChecking: "Đang kiểm tra Gemini Web...",
      refreshSessionTitle: "Kiểm tra lại phiên Gemini",
      openGeminiTitle: "Mở tab Gemini Web",

      userActiveTitle: "Gemini Web sẵn sàng",
      sessionPlanBadge: "GEMINI WEB",
      sessionUnlimited: "Miễn phí · Vô hạn",
      sessionGuideLabel: "PHIÊN LÀM VIỆC",
      sessionGuideVal: "Đã đăng nhập",
      newChatLabel: "Mở chat mới mỗi câu",
      guardTitle: "Chặn quay video, camera & WebRTC",
      guardSub: "Khóa getDisplayMedia, MediaRecorder, WebRTC mọi web",

      answerModeLabel: "CHẾ ĐỘ TRẢ LỜI",
      answerModeSub: "Mức độ xử lý",
      modeFastTitle: "Chế độ Nhanh - Trả đáp án tức thì",
      modeFastName: "Nhanh",
      modeFastBadge: "Tức thì",
      modeAccurateTitle: "Chế độ Chính xác - Đọc kỹ và kiểm tra chéo đáp án",
      modeAccurateName: "Chính xác",
      modeAccurateBadge: "Kỹ hơn",

      qTypeLabel: "LOẠI CÂU HỎI",
      qTypeAuto: "Tự động",
      qTypeMcq: "Trắc nghiệm",
      qTypeFill: "Điền ngắn",
      qTypeEssay: "Tự luận",

      privacyTitle: "Thông báo quyền riêng tư",
      privacyBody1: "Tiện ích chụp tab đang hiển thị và tự động gửi ảnh trực tiếp sang tab Gemini Web (gemini.google.com) của chính bạn — không qua máy chủ trung gian nào khác.",
      privacyBody2: "Không chụp màn hình chứa mật khẩu, thông tin ngân hàng hoặc nội dung riêng tư.",
      privacyCheckLabel: "Tôi đã hiểu và đồng ý chụp màn hình gửi tới Gemini Web của tôi.",
      privacyAcceptBtn: "Tôi đồng ý, tiếp tục",

      captureMainLabel: "Giải đáp án",

      resultHeaderTitle: "KẾT QUẢ ĐÁP ÁN",
      resultBoxTitle: "Nhấn để sao chép đáp án",
      resultNoteDefault: "Gợi ý đáp án · Bấm vào khung kết quả để copy",
      resultNoteAutoCopied: "✓ Đã tự chép vào bộ nhớ tạm · Bấm Ctrl+V để dán",
      resultNoteCopied: "✓ Đã copy đáp án vào Clipboard!",
      hintReady: "Sẵn sàng",
      hintProcessing: "Đang hỏi Gemini Web...",
      hintUnrecognized: "Không đọc được câu hỏi",
      hintAnsweredFast: "Gemini Web · Nhanh",
      hintAnsweredAccurate: "Gemini Web · Chính xác",
      hintError: "Lỗi",

      footerCapture: "<kbd>Alt + Q</kbd> Chụp & Giải",
      footerToggle: "<kbd>Alt + X</kbd> Bật/tắt"
    },
    en: {
      statusConnecting: "Connecting...",
      statusReady: "Ready",
      statusOff: "Disabled",
      themeToLight: "Switch to light mode",
      themeToDark: "Switch to dark mode",
      langToggleTitle: "Chuyển sang Tiếng Việt (VI)",
      powerToggleTitle: "Enable or disable QuizPeek Gemini",

      onboardingTitle: "Solve quizzes via your Gemini Web",
      onboardingSub: "Free & unlimited using your logged-in gemini.google.com session",
      perkFast: "Captures tab & sends directly to your Gemini Web tab",
      perkAuto: "Auto-detects MCQ / True-False / Fill-in / Essay",
      perkFreeHtml: "<strong>100% Free</strong> · No paid credits or API keys required",
      geminiLoginBtn: "Open & Sign in to Gemini Web",
      geminiChecking: "Checking Gemini Web...",
      refreshSessionTitle: "Re-check Gemini session",
      openGeminiTitle: "Open Gemini Web tab",

      userActiveTitle: "Gemini Web ready",
      sessionPlanBadge: "GEMINI WEB",
      sessionUnlimited: "Free · Unlimited",
      sessionGuideLabel: "WEB SESSION",
      sessionGuideVal: "Signed in",
      newChatLabel: "New chat per capture",
      guardTitle: "Screen Record & WebRTC Guard",
      guardSub: "Blocking getDisplayMedia, MediaRecorder & WebRTC on all sites",

      answerModeLabel: "ANSWER MODE",
      answerModeSub: "Depth",
      modeFastTitle: "Fast mode - concise instant answer",
      modeFastName: "Fast",
      modeFastBadge: "Instant",
      modeAccurateTitle: "Accurate mode - double-check reasoning before answering",
      modeAccurateName: "Accurate",
      modeAccurateBadge: "Thorough",

      qTypeLabel: "QUESTION TYPE",
      qTypeAuto: "Auto",
      qTypeMcq: "MCQ",
      qTypeFill: "Short",
      qTypeEssay: "Essay",

      privacyTitle: "Privacy Notice",
      privacyBody1: "The extension captures the active tab and pastes it directly into your own Gemini Web tab (gemini.google.com) — zero third-party backend servers involved.",
      privacyBody2: "Avoid capturing screens with passwords, banking info, or private data.",
      privacyCheckLabel: "I understand and agree to capture & send images to my Gemini Web tab.",
      privacyAcceptBtn: "Accept & Continue",

      captureMainLabel: "Capture & Solve",

      resultHeaderTitle: "ANSWER RESULT",
      resultBoxTitle: "Click to copy answer",
      resultNoteDefault: "Answer preview · Click box to copy",
      resultNoteAutoCopied: "✓ Copied to clipboard — press Ctrl+V to paste",
      resultNoteCopied: "✓ Copied answer to Clipboard!",
      hintReady: "Ready",
      hintProcessing: "Asking Gemini Web...",
      hintUnrecognized: "Could not read question",
      hintAnsweredFast: "Gemini Web · Fast",
      hintAnsweredAccurate: "Gemini Web · Accurate",
      hintError: "Error",

      footerCapture: "<kbd>Alt + Q</kbd> Capture & Solve",
      footerToggle: "<kbd>Alt + X</kbd> Toggle"
    }
  };

  let currentLang = "vi";

  function detectLang() {
    const ui = (chrome?.i18n?.getUILanguage?.() || "").toLowerCase();
    if (ui.startsWith("vi")) return "vi";
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    if (tz === "Asia/Ho_Chi_Minh" || tz === "Asia/Saigon") return "vi";
    return "en";
  }

  function t(key) {
    return TRANSLATIONS[currentLang]?.[key] ?? TRANSLATIONS.vi[key] ?? key;
  }

  function applyDomTranslations() {
    document.documentElement.lang = currentLang;
    for (const el of document.querySelectorAll("[data-i18n]")) {
      const k = el.getAttribute("data-i18n");
      if (k) el.textContent = t(k);
    }
    for (const el of document.querySelectorAll("[data-i18n-html]")) {
      const k = el.getAttribute("data-i18n-html");
      if (k) el.innerHTML = t(k);
    }
    for (const el of document.querySelectorAll("[data-i18n-title]")) {
      const k = el.getAttribute("data-i18n-title");
      if (k) el.title = t(k);
    }
    const langBtn = document.getElementById("langToggle");
    if (langBtn) {
      langBtn.textContent = currentLang.toUpperCase();
      langBtn.title = t("langToggleTitle");
      langBtn.setAttribute("aria-label", t("langToggleTitle"));
    }
  }

  window.QuizPeekI18n = {
    t,
    getLang: () => currentLang,
    async initLang() {
      const stored = await chrome.storage.local.get({ quizPeekLang: "" });
      currentLang = stored.quizPeekLang === "vi" || stored.quizPeekLang === "en" ? stored.quizPeekLang : detectLang();
      applyDomTranslations();
      return currentLang;
    },
    async toggleLang() {
      currentLang = currentLang === "vi" ? "en" : "vi";
      await chrome.storage.local.set({ quizPeekLang: currentLang });
      applyDomTranslations();
      window.dispatchEvent(new CustomEvent("quizpeek:langchange", { detail: { lang: currentLang } }));
      return currentLang;
    },
  };
})();
