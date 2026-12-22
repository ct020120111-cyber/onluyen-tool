/* QuizPeek tool Auth Gate — Exact port of Astra x Lucian UI (#062, #063, #036, #216, #219, #401) */
(function () {
  const escapeHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const bridge = window.QuizPeekAuthBridge || null;

  let authMode = 'login';
  let lang = 'vi';
  let theme = 'dark';
  try {
    lang = localStorage.getItem('quizpeek.auth.lang') || 'vi';
    theme = localStorage.getItem('quizpeek.auth.theme') || 'dark';
  } catch (_) {}

  const hero = document.getElementById('astraHero');
  const loginForm = document.getElementById('loginForm');
  const registerForm = document.getElementById('registerForm');
  const tabL = document.getElementById('authTabLogin');
  const tabR = document.getElementById('authTabRegister');
  const langSel = document.getElementById('authLangSelect');
  const heading = document.getElementById('authHeadingText');
  const sub = document.getElementById('authSubtitle');
  const authKnob = document.getElementById('authTabsPill');
  const authWrap = document.getElementById('authCard');
  const themeBtn = document.getElementById('authThemeToggle');
  const successNote = document.getElementById('authSuccessNote');
  const gCancelL = document.getElementById('googleCancelLoginBtn');
  const gCancelR = document.getElementById('googleCancelRegBtn');

  const I18N = {
    vi: {
      eyebrow: 'GIẢI BÀI NHANH BẰNG AI',
      heroTitle: 'Chào mừng đến với <span>QuizPeek.</span>',
      heroDesc: 'Chụp màn hình & giải bài nhanh ngay trên điện thoại với bong bóng nổi Gemini AI — hỗ trợ Trắc nghiệm, Đúng/Sai, Điền & Tự luận, báo cáo trực tiếp qua Discord QuizPeek tool.',
      p1: '⚡ Bong bóng chụp & giải nhanh',
      p2: '🎯 Trắc nghiệm, Đúng/Sai & Tự luận',
      p3: '💬 Báo cáo trực tiếp qua Discord',
      status: 'Sẵn sàng xác thực',
      login: 'Đăng nhập',
      register: 'Đăng ký',
      hLogin: 'Chào mừng trở lại!',
      hReg: 'Tạo tài khoản mới',
      iLogin: 'Đăng nhập QuizPeek tool để dùng bong bóng giải bài nhanh bằng Gemini AI.',
      iReg: 'Tạo tài khoản QuizPeek tool để sử dụng và báo cáo qua Discord.',
      uLbl: 'Tên tài khoản hoặc Email',
      pLbl: 'Mật khẩu',
      rem: 'Ghi nhớ tài khoản',
      forgot: 'Quên mật khẩu?',
      sLogin: 'Đăng nhập',
      sReg: 'Tạo tài khoản',
      gLogin: 'Tiếp tục với Google',
      gReg: 'Đăng ký nhanh bằng Google',
      gBusy: 'Đang kết nối…',
      gOk: 'Đã đăng nhập',
      orTxt: 'HOẶC',
      savedPrefix: 'Tài khoản đã nhớ:',
      quickFill: 'Điền nhanh',
      capsWarn: 'Caps Lock đang bật',
      showPw: 'Hiện mật khẩu',
      hidePw: 'Ẩn mật khẩu',
      eLbl: 'Email khôi phục',
      cLbl: 'Xác nhận mật khẩu',
      div: 'HỖ TRỢ',
      spPrompt: 'Bạn cần trợ giúp hoặc cấp khóa QuizPeek tool?',
      spDc: 'Tham gia Discord Admin',
      spMsg: 'Gửi tin nhắn hỗ trợ',
      pwStr: 'Độ mạnh mật khẩu',
      lv: ['Chưa nhập', 'Yếu', 'Trung bình', 'Khá', 'Mạnh'],
      mismatch: 'Mật khẩu xác nhận không khớp.',
      badEmail: 'Địa chỉ email không hợp lệ.',
      emptyReg: 'Vui lòng nhập đầy đủ tên tài khoản và mật khẩu.',
      shortPw: 'Mật khẩu cần tối thiểu 6 ký tự.',
      rLen: '8+ ký tự',
      rUp: 'Chữ viết hoa',
      rNum: 'Có chữ số',
      rSym: 'Ký tự đặc biệt',
      regUserPrompt: 'Bạn muốn gọi tài khoản là gì?',
      regEmailPrompt: 'Email khôi phục của bạn?',
      regPassPrompt: 'Chọn mật khẩu cho tài khoản',
      next: 'Tiếp tục',
    },
    en: {
      eyebrow: 'FAST AI STUDY HELPER',
      heroTitle: 'Welcome to <span>QuizPeek.</span>',
      heroDesc: 'Capture and solve questions right on your phone with the floating Gemini AI bubble — supporting MCQ, True/False, Fill-in & Essay, with live Discord reporting.',
      p1: '⚡ Floating capture & solve bubble',
      p2: '🎯 MCQ, True/False & Essay',
      p3: '💬 Live Discord reporting',
      status: 'Auth gateway ready',
      login: 'Sign in',
      register: 'Create account',
      hLogin: 'Welcome back!',
      hReg: 'Create your account',
      iLogin: 'Sign in to QuizPeek tool to use the floating Gemini AI solver.',
      iReg: 'Create your QuizPeek tool account to start solving.',
      uLbl: 'Username or Email',
      pLbl: 'Password',
      rem: 'Remember username',
      forgot: 'Forgot password?',
      sLogin: 'Sign in',
      sReg: 'Create account',
      gLogin: 'Continue with Google',
      gReg: 'Sign up with Google',
      gBusy: 'Connecting…',
      gOk: 'Signed in',
      orTxt: 'OR',
      savedPrefix: 'Saved account:',
      quickFill: 'Quick fill',
      capsWarn: 'Caps Lock is on',
      showPw: 'Show password',
      hidePw: 'Hide password',
      eLbl: 'Recovery email',
      cLbl: 'Confirm password',
      div: 'SUPPORT',
      spPrompt: 'Need help or a QuizPeek tool key?',
      spDc: 'Join Admin Discord',
      spMsg: 'Send support message',
      pwStr: 'Password strength',
      lv: ['Not entered', 'Weak', 'Fair', 'Good', 'Strong'],
      mismatch: 'Confirmation password does not match.',
      badEmail: 'Please enter a valid email address.',
      emptyReg: 'Please fill in username and password.',
      shortPw: 'Password must be at least 6 characters.',
      rLen: '8+ characters',
      rUp: 'Uppercase letter',
      rNum: 'Number',
      rSym: 'Special character',
      regUserPrompt: 'Choose your username',
      regEmailPrompt: 'Your recovery email?',
      regPassPrompt: 'Choose a password',
      next: 'Next',
    }
  };

  function applyTheme(t) {
    theme = t === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', theme);
    if (themeBtn) themeBtn.classList.toggle('is-dark', theme === 'dark');
    try { localStorage.setItem('quizpeek.auth.theme', theme); } catch (_) {}
    try { if (bridge?.setTheme) bridge.setTheme(theme); } catch (_) {}
  }
  applyTheme(theme);
  themeBtn?.addEventListener('click', () => applyTheme(theme === 'dark' ? 'light' : 'dark'));

  function syncAuthKnob() {
    if (!authKnob) return;
    authKnob.style.setProperty('--tx', authMode === 'register' ? '100%' : '0%');
  }

  function replayAstraHero() {
    if (!hero) return;
    const ht = document.getElementById('astraHeroTitle');
    if (ht && !ht.dataset.wordWrapped) {
      const raw = (I18N[lang] || I18N.vi).heroTitle || '';
      const words = raw.replace(/<span>|<\/span>|<span class="astraGrad">/g, '').trim().split(/\s+/);
      let d = 120;
      ht.innerHTML = words.map((w, idx) => {
        const isBrand = idx === words.length - 1;
        d += 45;
        return `<span class="u216-w"><span style="--d:${d}" class="${isBrand ? 'astraGrad' : ''}">${escapeHtml(w)}</span></span>`;
      }).join(' ');
      ht.dataset.wordWrapped = '1';
    }
    if (!hero.classList.contains('u216-in')) requestAnimationFrame(() => hero.classList.add('u216-in'));
  }

  let u063Cur = 0;
  let u063Vals = {};

  function applyAuthLang() {
    const t = I18N[lang] || I18N.vi;
    const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
    setTxt('astraEyebrowTxt', t.eyebrow);
    const ht = document.getElementById('astraHeroTitle');
    if (ht) { delete ht.dataset.wordWrapped; ht.innerHTML = t.heroTitle; replayAstraHero(); }
    setTxt('astraHeroDesc', t.heroDesc);
    setTxt('astraPerk1', t.p1);
    setTxt('astraPerk2', t.p2);
    setTxt('astraPerk3', t.p3);
    setTxt('astraHeroStatus', t.status);
    if (tabL) tabL.textContent = t.login;
    if (tabR) tabR.textContent = t.register;
    if (heading) heading.textContent = authMode === 'login' ? t.hLogin : t.hReg;
    if (sub) sub.textContent = authMode === 'login' ? t.iLogin : t.iReg;
    setTxt('lblLoginUser', t.uLbl);
    setTxt('lblLoginPass', t.pLbl);
    setTxt('lblRemember', t.rem);
    setTxt('authForgotLink', t.forgot);
    const uIn = document.getElementById('authUsername');
    const pIn = document.getElementById('authPassword');
    if (uIn) uIn.placeholder = lang === 'en' ? 'Enter username or email' : 'Nhập tên tài khoản hoặc email';
    if (pIn) pIn.placeholder = lang === 'en' ? 'Enter password' : 'Nhập mật khẩu';
    setTxt('lblRegUser', t.regUserPrompt);
    setTxt('lblRegEmail', t.regEmailPrompt);
    setTxt('lblRegPass', t.regPassPrompt);
    setTxt('lblRegConfirm', t.cLbl);
    setTxt('lblSavedPrefix', t.savedPrefix);
    setTxt('authFillSavedBtn', t.quickFill);
    setTxt('authCapsWarn', t.capsWarn);
    setTxt('lblOrGoogleLogin', t.orTxt);
    setTxt('lblOrGoogleReg', t.orTxt);
    document.querySelectorAll('.u401-lb .s1').forEach(el => { el.textContent = t.gBusy; });
    document.querySelectorAll('.u401-lb .s2').forEach(el => { el.textContent = t.gOk; });
    ['authTogglePw', 'regTogglePw'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.setAttribute('aria-label', el.getAttribute('aria-pressed') === 'true' ? t.hidePw : t.showPw);
    });
    const rMap = { len: t.rLen, up: t.rUp, num: t.rNum, sym: t.rSym };
    document.querySelectorAll('#regPwRules .u036-r').forEach(li => {
      const sp = li.querySelector('span');
      if (sp && rMap[li.dataset.r]) sp.textContent = rMap[li.dataset.r];
    });
    setTxt('authSupportDivider', t.div);
    setTxt('authSupportPrompt', t.spPrompt);
    setTxt('authDiscordLink', t.spDc);
    setTxt('authOpenSupportBtn', t.spMsg);
    setTxt('lblPwStrength', t.pwStr);
    const sb = document.getElementById('authSubmitBtn');
    const rb = document.getElementById('regBtnText');
    if (sb) sb.innerHTML = `<span>${escapeHtml(t.sLogin)} →</span><i aria-hidden="true"></i><svg viewBox="0 0 26 26" aria-hidden="true"><path d="M6 13.5l4.5 4.5L20 8.5"/></svg>`;
    if (rb) rb.textContent = u063Cur === 2 ? t.sReg : t.next;
    setTxt('lblGoogleLogin', t.gLogin);
    setTxt('lblGoogleReg', t.gReg);
    syncAuthKnob();
  }

  function showSuccess(msg) {
    if (!successNote) return;
    successNote.textContent = msg || '';
    successNote.hidden = !msg;
  }

  function shakeAuthCard() {
    if (!authWrap) return;
    authWrap.classList.remove('shake');
    void authWrap.offsetWidth;
    authWrap.classList.add('shake');
  }

  function setAuthMode(mode) {
    const next = mode === 'register' ? 'register' : 'login';
    if (next === authMode && (loginForm?.classList.contains('is-active') || registerForm?.classList.contains('is-active'))) {
      syncAuthKnob();
      return;
    }
    const prev = authMode;
    authMode = next;
    const isL = authMode === 'login';
    if (loginForm && registerForm) {
      loginForm.classList.toggle('is-active', isL);
      loginForm.classList.toggle('is-left', !isL);
      registerForm.classList.toggle('is-active', !isL);
      registerForm.classList.toggle('is-left', false);
      loginForm.setAttribute('aria-hidden', String(!isL));
      registerForm.setAttribute('aria-hidden', String(isL));
      if ('inert' in loginForm) { loginForm.inert = !isL; registerForm.inert = isL; }
    }
    hero?.classList.toggle('register-mode', !isL);
    tabL?.classList.toggle('active', isL);
    tabL?.setAttribute('aria-selected', String(isL));
    tabR?.classList.toggle('active', !isL);
    tabR?.setAttribute('aria-selected', String(!isL));
    document.getElementById('authError').textContent = '';
    document.getElementById('registerError').textContent = '';
    showSuccess('');
    document.getElementById('authPwF')?.classList.remove('bad');
    document.getElementById('authPwBox')?.classList.remove('bad');
    document.getElementById('authUserF')?.classList.remove('bad');
    syncAuthKnob();
    const t = I18N[lang] || I18N.vi;
    if (authWrap && prev !== next) {
      authWrap.classList.add('astraHeadSwap');
      requestAnimationFrame(() => {
        if (heading) heading.textContent = isL ? t.hLogin : t.hReg;
        if (sub) sub.textContent = isL ? t.iLogin : t.iReg;
        setTimeout(() => authWrap.classList.remove('astraHeadSwap'), 90);
      });
    } else {
      if (heading) heading.textContent = isL ? t.hLogin : t.hReg;
      if (sub) sub.textContent = isL ? t.iLogin : t.iReg;
    }
  }

  tabL?.addEventListener('click', () => setAuthMode('login'));
  tabR?.addEventListener('click', () => setAuthMode('register'));
  if (langSel) {
    langSel.value = lang;
    langSel.addEventListener('change', () => {
      lang = langSel.value;
      try { localStorage.setItem('quizpeek.auth.lang', lang); } catch (_) {}
      applyAuthLang();
      updatePwStrength();
    });
  }

  function applySavedUsername(saved) {
    const clean = String(saved || '').trim();
    const hintBox = document.getElementById('authSavedHint');
    const hintName = document.getElementById('authSavedName');
    const uIn = document.getElementById('authUsername');
    if (clean && hintBox && hintName) {
      hintName.textContent = clean;
      hintBox.hidden = false;
      if (uIn && !uIn.value) uIn.value = clean;
    }
  }
  window.setQuizPeekSavedUsername = applySavedUsername;
  try {
    const fromBridge = bridge?.getSavedUsername ? bridge.getSavedUsername() : '';
    const fromLs = localStorage.getItem('quizpeek.auth.remember_user') || '';
    applySavedUsername(fromBridge || fromLs);
  } catch (_) {}

  document.getElementById('authFillSavedBtn')?.addEventListener('click', () => {
    const uIn = document.getElementById('authUsername');
    const hintName = document.getElementById('authSavedName');
    if (uIn && hintName && hintName.textContent !== '—') {
      uIn.value = hintName.textContent;
      document.getElementById('authPassword')?.focus();
    }
  });

  function bindEye(btnId, inputId) {
    const btn = document.getElementById(btnId);
    const inp = document.getElementById(inputId);
    if (!btn || !inp) return;
    btn.addEventListener('click', () => {
      const t = I18N[lang] || I18N.vi;
      const on = btn.getAttribute('aria-pressed') !== 'true';
      btn.setAttribute('aria-pressed', String(on));
      btn.setAttribute('aria-label', on ? t.hidePw : t.showPw);
      inp.type = on ? 'text' : 'password';
    });
  }
  bindEye('authTogglePw', 'authPassword');
  bindEye('regTogglePw', 'regPassword');

  const pw = document.getElementById('authPassword');
  const caps = document.getElementById('authCapsWarn');
  const pwBox = document.getElementById('authPwBox');
  const uBox = document.getElementById('authUserBox');
  const pwF = document.getElementById('authPwF');
  const uF = document.getElementById('authUserF');
  if (pw && caps) {
    pw.addEventListener('keyup', e => {
      if (e.getModifierState) caps.classList.toggle('on', e.getModifierState('CapsLock'));
    });
    pw.addEventListener('input', () => {
      pwBox?.classList.remove('bad');
      pwF?.classList.remove('bad');
      document.getElementById('authError').textContent = '';
    });
  }
  document.getElementById('authUsername')?.addEventListener('input', () => {
    uBox?.classList.remove('bad');
    uF?.classList.remove('bad');
    document.getElementById('authError').textContent = '';
  });

  /* #036 Password strength meter */
  const regPw = document.getElementById('regPassword');
  const regCf = document.getElementById('regConfirmPassword');
  const regWrap = document.getElementById('regPwStrength');
  const regWord = document.getElementById('regPwWord');
  const TESTS = {
    len: v => v.length >= 8,
    up: v => /[A-Z]/.test(v),
    num: v => /\d/.test(v),
    sym: v => /[^A-Za-z0-9]/.test(v),
  };
  const COLORS = ['var(--ux-line-2)', '#E5484D', '#F07A3E', '#EAB308', 'var(--ux-mint)'];
  function updatePwStrength() {
    if (!regPw || !regWrap) return;
    const v = regPw.value || '';
    let n = 0;
    regWrap.querySelectorAll('.u036-r').forEach(r => {
      const ok = !!TESTS[r.dataset.r]?.(v);
      r.classList.toggle('ok', ok);
      if (ok) n++;
    });
    const lv = v ? Math.max(1, n) : 0;
    regWrap.style.setProperty('--lv', COLORS[lv]);
    regWrap.querySelectorAll('.u036-meter i').forEach((s, i) => s.classList.toggle('on', i < lv));
    if (regWord) regWord.textContent = (I18N[lang] || I18N.vi).lv[lv];
  }
  regPw?.addEventListener('input', () => {
    updatePwStrength();
    document.getElementById('regPwBox')?.classList.remove('bad');
    document.getElementById('registerError').textContent = '';
  });
  regCf?.addEventListener('input', () => {
    document.getElementById('regConfirmBox')?.classList.remove('bad');
    document.getElementById('registerError').textContent = '';
  });

  function openExternal(url) {
    if (bridge?.openExternalUrl) bridge.openExternalUrl(url);
    else window.open(url, '_blank', 'noopener');
  }
  document.getElementById('authDiscordLink')?.addEventListener('click', e => {
    e.preventDefault();
    openExternal('https://discord.gg/QnC3xJ8UHM');
  });
  document.getElementById('authForgotLink')?.addEventListener('click', e => {
    e.preventDefault();
    const fb = document.getElementById('authForgotBox');
    if (fb) {
      fb.hidden = !fb.hidden;
      if (!fb.hidden) {
        const fi = document.getElementById('authForgotInput');
        if (fi && !fi.value) fi.value = document.getElementById('authUsername')?.value.trim() || '';
        fi?.focus();
      }
    }
  });
  document.getElementById('authForgotCloseBtn')?.addEventListener('click', () => {
    const fb = document.getElementById('authForgotBox');
    if (fb) fb.hidden = true;
  });
  document.getElementById('authForgotSendBtn')?.addEventListener('click', () => {
    const who = (document.getElementById('authForgotInput')?.value || '').trim();
    const msgEl = document.getElementById('authForgotMsg');
    if (!who) {
      if (msgEl) { msgEl.style.color = 'var(--ux-danger)'; msgEl.textContent = 'Vui lòng nhập tên tài khoản hoặc email.'; }
      return;
    }
    if (bridge?.sendSupport) {
      if (msgEl) { msgEl.style.color = 'var(--ux-ink-2)'; msgEl.textContent = 'Đang gửi tới #hỗ-trợ-qp trên Discord…'; }
      bridge.sendSupport(who, `[Quên mật khẩu] Yêu cầu khôi phục tài khoản: ${who}`);
    } else {
      openExternal('https://discord.gg/QnC3xJ8UHM');
    }
  });

  const supModal = document.getElementById('qpSupportModal');
  document.getElementById('authOpenSupportBtn')?.addEventListener('click', () => {
    const su = document.getElementById('qpSupportUser');
    if (su && !su.value) su.value = document.getElementById('authUsername')?.value.trim() || '';
    const sm = document.getElementById('qpSupportMsg');
    if (sm) sm.textContent = '';
    supModal?.classList.add('open');
  });
  document.getElementById('qpSupportCloseBtn')?.addEventListener('click', () => supModal?.classList.remove('open'));
  supModal?.addEventListener('click', e => { if (e.target === supModal) supModal.classList.remove('open'); });
  document.getElementById('qpSupportDiscordBtn')?.addEventListener('click', () => openExternal('https://discord.gg/QnC3xJ8UHM'));
  document.getElementById('qpSupportSendBtn')?.addEventListener('click', () => {
    const who = (document.getElementById('qpSupportUser')?.value || '').trim() || 'Khách';
    const text = (document.getElementById('qpSupportText')?.value || '').trim();
    const msgEl = document.getElementById('qpSupportMsg');
    if (text.length < 3) {
      if (msgEl) { msgEl.style.color = 'var(--ux-danger)'; msgEl.textContent = 'Vui lòng nhập nội dung (ít nhất 3 ký tự).'; }
      return;
    }
    if (bridge?.sendSupport) {
      if (msgEl) { msgEl.style.color = 'var(--ux-ink-2)'; msgEl.textContent = 'Đang gửi tới #hỗ-trợ-qp trên Discord…'; }
      bridge.sendSupport(who, text);
    }
  });

  /* #401 Animated Google Button with cancel support */
  function setGoogleBtnState(btn, state) {
    if (!btn) return;
    const lb = btn.querySelector('.u401-lb');
    const sp = lb?.querySelectorAll('span') || [];
    const fit = k => { if (lb && sp[k]) { const w = sp[k].offsetWidth; lb.style.width = w ? w + 'px' : ''; } };
    btn.classList.remove('is-busy', 'is-ok');
    btn.removeAttribute('aria-busy');
    if (state === 'busy') {
      fit(0);
      void lb?.offsetWidth;
      btn.classList.add('is-busy');
      btn.setAttribute('aria-busy', 'true');
      fit(1);
    } else if (state === 'ok') {
      btn.classList.add('is-ok');
      fit(2);
    } else {
      fit(0);
      setTimeout(() => { if (!btn.classList.contains('is-busy') && lb) lb.style.width = ''; }, 380);
    }
    if (gCancelL) gCancelL.hidden = state !== 'busy';
    if (gCancelR) gCancelR.hidden = state !== 'busy';
  }

  function cancelGooglePending() {
    setGoogleBtnState(document.getElementById('googleAuthLoginBtn'), 'idle');
    setGoogleBtnState(document.getElementById('googleAuthRegBtn'), 'idle');
    try { if (bridge?.cancelGoogle) bridge.cancelGoogle(); } catch (_) {}
  }
  gCancelL?.addEventListener('click', cancelGooglePending);
  gCancelR?.addEventListener('click', cancelGooglePending);

  function triggerGoogleLogin(btn, errEl) {
    if (btn && btn.classList.contains('is-ok')) return;
    if (btn && btn.classList.contains('is-busy')) {
      cancelGooglePending();
      return;
    }
    if (errEl) errEl.textContent = '';
    showSuccess('');
    setGoogleBtnState(document.getElementById('googleAuthLoginBtn'), 'busy');
    setGoogleBtnState(document.getElementById('googleAuthRegBtn'), 'busy');
    if (bridge?.googleLogin) {
      bridge.googleLogin();
    } else {
      cancelGooglePending();
      if (errEl) errEl.textContent = 'Bridge Android chưa sẵn sàng.';
    }
  }
  document.getElementById('googleAuthLoginBtn')?.addEventListener('click', () =>
    triggerGoogleLogin(document.getElementById('googleAuthLoginBtn'), document.getElementById('authError')));
  document.getElementById('googleAuthRegBtn')?.addEventListener('click', () =>
    triggerGoogleLogin(document.getElementById('googleAuthRegBtn'), document.getElementById('registerError')));

  /* Login Form — NEVER blocked by pending Google OAuth */
  loginForm?.addEventListener('submit', e => {
    e.preventDefault();
    const btn = document.getElementById('authSubmitBtn');
    const err = document.getElementById('authError');
    const u = document.getElementById('authUsername').value.trim();
    const p = document.getElementById('authPassword').value;
    const rem = Boolean(document.getElementById('authRemember')?.checked);
    err.textContent = '';
    showSuccess('');
    pwBox?.classList.remove('bad');
    uBox?.classList.remove('bad');
    pwF?.classList.remove('bad');
    uF?.classList.remove('bad');
    if (!u || !p) {
      err.textContent = lang === 'en' ? 'Please enter username and password.' : 'Vui lòng nhập đầy đủ tên tài khoản và mật khẩu.';
      if (!u) { uBox?.classList.add('bad'); uF?.classList.add('bad'); }
      if (!p) { pwBox?.classList.add('bad'); pwF?.classList.add('bad'); }
      shakeAuthCard();
      return;
    }
    cancelGooglePending();
    try {
      if (rem) localStorage.setItem('quizpeek.auth.remember_user', u);
      else localStorage.removeItem('quizpeek.auth.remember_user');
    } catch (_) {}
    btn.disabled = true;
    btn.classList.add('busy');
    if (bridge?.login) {
      bridge.login(u, p, rem);
    } else {
      btn.disabled = false;
      btn.classList.remove('busy');
      err.textContent = 'Bridge Android chưa sẵn sàng.';
    }
  });

  /* #063 3-Step Registration Stage */
  const u063Card = document.getElementById('u063Card');
  const u063Bars = document.querySelectorAll('#u063Bar i');
  const u063Chips = document.getElementById('u063Chips');
  const u063Qs = Array.from(document.querySelectorAll('#u063Stage .u063-q'));
  const u063Done = document.getElementById('u063Done');
  const u063Who = document.getElementById('u063DoneWho');

  function u063Show(idx) {
    u063Qs.forEach((q, k) => {
      q.classList.toggle('out', k < idx);
      q.classList.toggle('wait', k > idx);
      q.inert = k !== idx;
    });
    u063Cur = idx;
    u063Bars.forEach((b, k) => b.classList.toggle('on', k < idx));
    const t = I18N[lang] || I18N.vi;
    const rb = document.getElementById('regBtnText');
    if (rb) rb.textContent = idx === 2 ? t.sReg : t.next;
    if (idx < 3 && authMode === 'register') {
      setTimeout(() => u063Qs[idx]?.querySelector('input')?.focus({ preventScroll: true }), 220);
    }
  }

  function u063RenderChips() {
    if (!u063Chips) return;
    u063Chips.innerHTML = '';
    ['name', 'mail', 'pw'].forEach((k, i) => {
      if (!(k in u063Vals) || i >= u063Cur) return;
      const c = document.createElement('button');
      c.type = 'button';
      c.className = 'u063-chip';
      c.innerHTML = '<i aria-hidden="true"><svg viewBox="0 0 10 10"><path d="M2 5.2l2 2 4-4.4"/></svg></i><span></span>';
      c.querySelector('span').textContent = k === 'pw' ? '•'.repeat(Math.min(10, u063Vals[k].length)) : (u063Vals[k] || (k === 'mail' ? 'Không email' : ''));
      c.addEventListener('click', () => {
        u063Card?.classList.remove('is-done');
        u063Done?.setAttribute('aria-hidden', 'true');
        const sb = document.getElementById('registerSubmitBtn');
        if (sb) sb.hidden = false;
        u063Show(i);
        u063RenderChips();
      });
      u063Chips.appendChild(c);
    });
  }

  u063Qs.forEach((q, k) => {
    q.inert = k !== 0;
    const m = q.querySelector('.u063-msg');
    if (m) q.setAttribute('data-hint', m.textContent || '');
    q.querySelectorAll('input').forEach(inp => inp.addEventListener('input', () => {
      q.classList.remove('bad');
      if (m) m.textContent = q.getAttribute('data-hint') || '';
    }));
  });

  registerForm?.addEventListener('submit', e => {
    e.preventDefault();
    const t = I18N[lang] || I18N.vi;
    const btn = document.getElementById('registerSubmitBtn');
    const err = document.getElementById('registerError');
    err.textContent = '';
    showSuccess('');
    if (u063Cur === 0) {
      const q = u063Qs[0], m = q?.querySelector('.u063-msg');
      const uInp = document.getElementById('regUsername');
      const u = uInp?.value.trim() || '';
      if (u.length < 3 || /\s/.test(u)) {
        q?.classList.add('bad');
        if (m) m.textContent = 'Tên tài khoản 3–40 ký tự và không chứa dấu cách.';
        uInp?.focus();
        shakeAuthCard();
        return;
      }
      u063Vals.name = u;
      u063Show(1);
      u063RenderChips();
      return;
    }
    if (u063Cur === 1) {
      const q = u063Qs[1], m = q?.querySelector('.u063-msg');
      const eInp = document.getElementById('regEmail');
      const em = eInp?.value.trim() || '';
      if (!em || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(em)) {
        q?.classList.add('bad');
        if (m) m.textContent = t.badEmail;
        eInp?.focus();
        shakeAuthCard();
        return;
      }
      u063Vals.mail = em;
      u063Show(2);
      u063RenderChips();
      return;
    }
    const u = document.getElementById('regUsername').value.trim();
    const em = document.getElementById('regEmail').value.trim();
    const p = document.getElementById('regPassword').value;
    const cf = document.getElementById('regConfirmPassword').value;
    if (!u || !p) { err.textContent = t.emptyReg; u063Qs[2]?.classList.add('bad'); shakeAuthCard(); return; }
    if (p.length < 6) { err.textContent = t.shortPw; document.getElementById('regPwBox')?.classList.add('bad'); shakeAuthCard(); return; }
    if (p !== cf) { err.textContent = t.mismatch; document.getElementById('regConfirmBox')?.classList.add('bad'); shakeAuthCard(); return; }
    cancelGooglePending();
    u063Vals.pw = p;
    btn.disabled = true;
    btn.classList.add('ux-btn-spin');
    if (bridge?.register) {
      bridge.register(u, em, p);
    } else {
      btn.disabled = false;
      btn.classList.remove('ux-btn-spin');
      err.textContent = 'Bridge Android chưa sẵn sàng.';
    }
  });

  /* Kotlin -> JS callback */
  window.onQuizPeekAuthResult = function (payload) {
    const res = payload || {};
    const kind = res.kind || 'login';
    const ok = Boolean(res.ok);
    const msg = String(res.message || '');
    const loginBtn = document.getElementById('authSubmitBtn');
    const regBtn = document.getElementById('registerSubmitBtn');
    const gL = document.getElementById('googleAuthLoginBtn');
    const gR = document.getElementById('googleAuthRegBtn');
    const loginErr = document.getElementById('authError');
    const regErr = document.getElementById('registerError');

    if (kind === 'login') {
      loginBtn.classList.remove('busy');
      loginBtn.disabled = false;
      if (ok) {
        loginBtn.classList.add('ok');
        showSuccess(msg || 'Đăng nhập QuizPeek tool thành công!');
      } else {
        loginErr.textContent = msg || 'Đăng nhập thất bại.';
        pwBox?.classList.add('bad');
        pwF?.classList.add('bad');
        shakeAuthCard();
      }
      return;
    }

    if (kind === 'register') {
      regBtn.disabled = false;
      regBtn.classList.remove('ux-btn-spin');
      if (ok) {
        const u = document.getElementById('regUsername').value.trim();
        u063Show(3);
        u063RenderChips();
        u063Card?.classList.add('is-done');
        u063Done?.setAttribute('aria-hidden', 'false');
        if (u063Who) u063Who.textContent = `Chào mừng ${u}! Đang vào QuizPeek tool…`;
        regBtn.hidden = true;
        showSuccess(msg || 'Tạo tài khoản QuizPeek tool thành công!');
      } else {
        regErr.textContent = msg || 'Đăng ký thất bại.';
        shakeAuthCard();
      }
      return;
    }

    if (kind === 'google') {
      if (ok) {
        setGoogleBtnState(gL, 'ok');
        setGoogleBtnState(gR, 'ok');
        showSuccess(msg || 'Đăng nhập Google thành công!');
      } else {
        setGoogleBtnState(gL, 'idle');
        setGoogleBtnState(gR, 'idle');
        const targetErr = authMode === 'register' ? regErr : loginErr;
        if (targetErr && msg) targetErr.textContent = msg;
        if (msg) shakeAuthCard();
      }
      return;
    }

    if (kind === 'support') {
      const color = ok ? 'var(--ux-mint)' : 'var(--ux-danger)';
      ['qpSupportMsg', 'authForgotMsg'].forEach(id => {
        const el = document.getElementById(id);
        if (el) { el.style.color = color; el.textContent = msg || (ok ? 'Đã gửi hỗ trợ tới Discord!' : 'Không gửi được hỗ trợ.'); }
      });
      if (ok) {
        const tx = document.getElementById('qpSupportText');
        if (tx) tx.value = '';
      }
    }
  };

  applyAuthLang();
  updatePwStrength();
  syncAuthKnob();
})();
