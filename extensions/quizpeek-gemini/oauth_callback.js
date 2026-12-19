(async function () {
  const titleEl = document.getElementById("title");
  const descEl = document.getElementById("desc");
  const icEl = document.getElementById("ic");
  const closeBtn = document.getElementById("closeBtn");
  closeBtn.addEventListener("click", () => window.close());

  const params = new URLSearchParams(location.search);
  const code = params.get("code") || "";
  const state = params.get("state") || "";
  const error = params.get("error") || "";

  try {
    const res = await chrome.runtime.sendMessage({
      type: "EXT_GOOGLE_FINISH",
      code,
      state,
      error,
    });
    if (res && res.ok) {
      icEl.className = "ic ok";
      icEl.textContent = "✓";
      titleEl.textContent = "Đăng nhập Google thành công!";
      descEl.textContent = `Xin chào ${res.user?.name || res.user?.email || "bạn"}. Quay lại popup Extension để sử dụng.`;
      closeBtn.hidden = false;
      setTimeout(() => window.close(), 900);
    } else {
      icEl.className = "ic err";
      icEl.textContent = "!";
      titleEl.textContent = "Đăng nhập Google thất bại";
      descEl.textContent = (res && res.error) || "Không thể xác minh tài khoản Google.";
      closeBtn.hidden = false;
    }
  } catch (_) {
    icEl.className = "ic err";
    icEl.textContent = "!";
    titleEl.textContent = "Lỗi kết nối Extension";
    descEl.textContent = "Hãy đóng tab và thử đăng nhập lại từ popup Extension.";
    closeBtn.hidden = false;
  }
})();
