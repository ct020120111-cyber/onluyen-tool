"""Submission modal, assignment launcher, and completion JS snippets for OnLuyen."""

from __future__ import annotations

JS_VISIBLE_ACTION_LABELS = r"""(() => {
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0';
  };
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  return [...document.querySelectorAll('button,[role="button"],a,input[type="button"],input[type="submit"]')]
    .filter(vis).map(e => clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || e.title || '')).filter(Boolean).slice(0, 30);
})()"""

JS_FIND_FINAL_SKIP = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0';
  };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const raw = [...document.querySelectorAll(selector)]
    .filter(e => vis(e) && !e.disabled && (e.getAttribute('aria-disabled') || '').toLowerCase() !== 'true'
      && /^B\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || '')));
  const controls = raw.filter(e => !raw.some(other => other !== e && e.contains(other)));
  if (controls.length !== 1) return { ok: false, reason: controls.length ? 'SKIP_BUTTON_AMBIGUOUS' : 'SKIP_BUTTON_NOT_FOUND', count: controls.length };
  const b = controls[0]; b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = b.getBoundingClientRect();
  const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {
    ok: true, x: r.left + r.width / 2, y: r.top + r.height / 2, enabled: true, exact: true,
    hitOk: !!(h && (h === b || b.contains(h) || h.contains(b))),
  };
})()"""

_JS_SUBMIT_MODAL_HELPERS = r"""
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0';
  };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
  const normalizeBtn = e => (e && e.closest ? e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]') : null) || e;
  const isDisabledBtn = e => !!(!e || e.disabled || (e.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
    || (e.classList && e.classList.contains('disabled')) || (e.closest && e.closest('[disabled],[aria-disabled="true"]')));
  const isSubmit = e => /^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?N\u1ed9p\s*b\u00e0i(?:\s*(?:ngay|t\u1eadp))?(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i
    .test(clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || ''));
  const isDialogSubmit = e => isSubmit(e) && !isDisabledBtn(e);
  const dedupeButtons = list => { const u = [...new Set(list.map(normalizeBtn))]; return u.filter(b => !u.some(other => other !== b && b.contains(other))); };
  const findSummaryRoots = () => {
    const buttons = dedupeButtons([...document.querySelectorAll(selector)].filter(e => vis(e) && isSubmit(e)));
    const roots = new Set();
    for (const b of buttons) {
      for (let p = b, depth = 0; p && depth < 14; p = p.parentElement, depth++) {
        if (p === document.body || p === document.documentElement) continue;
        const t = clean(p.innerText || p.textContent || ''), r = p.getBoundingClientRect();
        const isDialog = p.matches('[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane')
          || /modal|dialog|popup/i.test(String(p.className || ''));
        const compact = r.width > 160 && r.height > 90 && r.width < innerWidth * 1.08 && r.height < innerHeight * 1.08;
        const countHits = [/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i.test(t), /S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m/i.test(t), /T\u1ed5ng\s*s\u1ed1\s*c\u00e2u/i.test(t)].filter(Boolean).length;
        const hasModalCue = /T\u1ea1m\s*d\u1eebng|Ti\u1ebfp\s*t\u1ee5c|L\u00e0m\s*ti\u1ebfp|Quay\s*l\u1ea1i|H\u1ee7y|K\u1ebft\s*th\u00fac|X\u00e1c\s*nh\u1eadn|Ho\u00e0n\s*th\u00e0nh|N\u1ed9p\s*b\u00e0i/i.test(t);
        const isQuestionScreen = /B\u1ecf\s*qua/i.test(t) && /Tr\u1ea3\s*l\u1eddi/i.test(t) && !isDialog;
        if (t.length > 20 && t.length < 5000 && !isQuestionScreen && ((hasModalCue && countHits >= 2) || ((/T\u1ea1m\s*d\u1eebng/i.test(t) || isDialog) && countHits >= 1)) && (isDialog || compact) && p.contains(b)) {
          roots.add(p); break;
        }
      }
    }
    const hits = [];
    for (const p of roots) {
      const text = clean(p.innerText || p.textContent || '');
      const inner = dedupeButtons([...p.querySelectorAll(selector)].filter(e => vis(e) && isSubmit(e)));
      for (const b of inner) hits.push({ b, p, text });
    }
    return { buttons, roots, hits };
  };
"""

JS_SUBMIT_MODAL_PROBE = r"(() => {" + _JS_SUBMIT_MODAL_HELPERS + r"""
  const { buttons, roots, hits } = findSummaryRoots();
  if (hits.length !== 1) return { ok: false, present: false, reason: hits.length ? 'SUBMIT_MODAL_AMBIGUOUS' : 'CONFIRM_MODAL_NOT_FOUND', buttonCount: buttons.length, modalCount: roots.size };
  const b = hits[0].b;
  try { b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch (_) {}
  const r = b.getBoundingClientRect(), h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  const enabled = isDialogSubmit(b), hitOk = !!(h && (h === b || b.contains(h) || h.contains(b)));
  return { ok: true, present: true, reason: 'CONFIRM_MODAL_READY', x: r.left + r.width / 2, y: r.top + r.height / 2, enabled, exact: true, hitOk, modalText: hits[0].text.slice(0, 1200) };
})()"""

JS_SUBMIT_MODAL_STATE = JS_SUBMIT_MODAL_PROBE
JS_FIND_SUBMIT = JS_SUBMIT_MODAL_PROBE

JS_SUBMIT_MODAL_CLICK = r"(() => {" + _JS_SUBMIT_MODAL_HELPERS + r"""
  const { buttons, hits } = findSummaryRoots();
  if (hits.length !== 1) return { ok: false, reason: hits.length ? 'SUBMIT_MODAL_AMBIGUOUS' : 'CONFIRM_MODAL_NOT_FOUND', buttonCount: buttons.length };
  const b = hits[0].b;
  if (isDisabledBtn(b)) return { ok: false, reason: 'SUBMIT_BUTTON_DISABLED' };
  try { b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch (_) {}
  try { b.focus(); } catch (_) {}
  for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
    try { b.dispatchEvent(new MouseEvent(name, { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  }
  try { b.click(); } catch (e) { return { ok: false, reason: 'DOM_CLICK_FAILED', detail: String(e).slice(0, 160) }; }
  return { ok: true, clicked: true, label: clean(b.innerText || b.textContent || b.value || '') };
})()"""

JS_SUBMIT_CANDIDATES = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0';
  };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
  const normalize = e => (e && e.closest ? e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]') : null) || e;
  const disabled = e => !!(!e || e.disabled || (e.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
    || (e.classList && e.classList.contains('disabled')) || (e.closest && e.closest('[disabled],[aria-disabled="true"]')));
  const label = e => clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || '');
  const submitRe = /^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?N\u1ed9p\s*b\u00e0i(?:\s*(?:ngay|t\u1eadp))?(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
  const confirmRe = /^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?(?:x\u00e1c\s*nh\u1eadn(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|\u0111\u1ed3ng\s*\u00fd(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|g\u1eedi\s*b\u00e0i|ok|yes)(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
  const dialogSel = '[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane';
  const countHits = t => [/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i, /S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m/i, /T\u1ed5ng\s*s\u1ed1\s*c\u00e2u/i].filter(re => re.test(t)).length;
  const raw = [...document.querySelectorAll(selector)].filter(vis).map(normalize);
  const uniq = [...new Set(raw)].filter(b => !raw.some(o => o !== b && b.contains(o)));
  const out = [];
  for (const b of uniq) {
    const text = label(b);
    const isSubmit = submitRe.test(text), isConfirm = confirmRe.test(text);
    if (!isSubmit && !isConfirm) continue;
    const dialog = b.closest(dialogSel);
    if (isConfirm && !isSubmit && !dialog) continue;
    let panel = null;
    for (let p = b.parentElement, d = 0; p && d < 8; p = p.parentElement, d++) {
      const t = clean(p.innerText || p.textContent || '');
      if (t.length > 10 && t.length < 6000 && countHits(t) >= 2) { panel = p; break; }
    }
    const zone = dialog ? 'dialog' : (panel ? 'panel' : 'page');
    const stage = (isConfirm && dialog) ? 'confirm' : 'submit';
    const r = b.getBoundingClientRect();
    const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    out.push({
      sig: [text, zone, Math.round((r.left + r.width / 2) / 8), Math.round((r.top + r.height / 2) / 8)].join('|'),
      label: text, stage, zone,
      priority: stage === 'confirm' ? 0 : (zone === 'dialog' ? 1 : (zone === 'panel' ? 2 : 3)),
      enabled: !disabled(b),
      hitOk: !!(h && (h === b || b.contains(h) || h.contains(b))),
      x: r.left + r.width / 2, y: r.top + r.height / 2,
      modalText: clean((dialog || panel || b).innerText || (dialog || panel || b).textContent || '').slice(0, 600),
    });
  }
  out.sort((a, b) => a.priority - b.priority);
  return { ok: true, url: location.href, candidates: out, pageText: clean(document.body?.innerText || '').slice(0, 600) };
})()"""

_JS_FINAL_CONFIRM_HELPERS = r"""
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0';
  };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[class*="btn"]';
  const normalizeBtn = e => (e && e.closest ? e.closest('button,a,[role="button"],input[type="button"],input[type="submit"]') : null) || e;
  const isDisabledBtn = e => !!(!e || e.disabled || (e.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
    || (e.classList && e.classList.contains('disabled')) || (e.closest && e.closest('[disabled],[aria-disabled="true"]')));
  const confirmLabel = /^(?:\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?\s*)?(?:x\u00e1c\s*nh\u1eadn(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|\u0111\u1ed3ng\s*\u00fd(?:\s*n\u1ed9p(?:\s*b\u00e0i)?)?|(?:c\u00f3|v\u1eabn|ti\u1ebfp\s*t\u1ee5c|ch\u1eafc\s*ch\u1eafn)\s*,?\s*n\u1ed9p(?:\s*b\u00e0i)?|n\u1ed9p(?:\s*b\u00e0i)?(?:\s*ngay)?|g\u1eedi\s*b\u00e0i|ho\u00e0n\s*th\u00e0nh|c\u00f3|ch\u1eafc\s*ch\u1eafn|ok|yes)(?:\s*\(?\s*\d{1,2}(?::\d{2})?\s*s?\s*\)?)?$/i;
  const dedupeButtons = list => { const u = [...new Set(list.map(normalizeBtn))]; return u.filter(b => !u.some(other => other !== b && b.contains(other))); };
  const findConfirmHits = () => {
    const buttons = dedupeButtons([...document.querySelectorAll(selector)].filter(b => vis(b) && confirmLabel.test(clean(b.innerText || b.textContent || b.value || b.getAttribute('aria-label') || ''))));
    const hits = [];
    for (const b of buttons) for (let p = b, depth = 0; p && depth < 12; p = p.parentElement, depth++) {
      if (p === document.body || p === document.documentElement) continue;
      const t = clean(p.innerText || p.textContent || ''), r = p.getBoundingClientRect();
      const dialog = p.matches('[role="dialog"],[aria-modal="true"],mat-dialog-container,.modal,.modal-dialog,.modal-content,.ant-modal,.ant-modal-content,.swal2-popup,.cdk-overlay-pane')
        || /modal|dialog|popup/i.test(String(p.className || ''));
      const compact = r.width > 140 && r.height > 55 && r.width < innerWidth * 1.08 && r.height < innerHeight * 1.08;
      const prompt = /(?:n\u1ed9p(?:\s*b\u00e0i)?|k\u1ebft\s*th\u00fac|ho\u00e0n\s*th\u00e0nh|ch\u1ea5m\s*\u0111i\u1ec3m|ch\u01b0a\s*(?:l\u00e0m|ho\u00e0n\s*th\u00e0nh))/i.test(t)
        && /(ch\u1eafc(?:\s*ch\u1eafn)?|x\u00e1c\s*nh\u1eadn|b\u1ea1n\s*(?:c\u00f3\s*)?(?:ch\u1eafc|mu\u1ed1n|c\u00f2n)|v\u1eabn\s*mu\u1ed1n|\u0111\u1ed3ng\s*\u00fd|sau\s*khi\s*n\u1ed9p|kh\u00f4ng\s*th\u1ec3\s*(?:s\u1eeda|quay\s*l\u1ea1i|thay\s*\u0111\u1ed5i)|n\u1ed9p\s*b\u00e0i\s*\?)/i.test(t);
      const isQuestionScreen = /B\u1ecf\s*qua/i.test(t) && /Tr\u1ea3\s*l\u1eddi/i.test(t) && !dialog;
      const isSummaryPause = /T\u1ea1m\s*d\u1eebng/i.test(t) && /S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m/i.test(t);
      if (t.length > 15 && t.length < 2500 && !isQuestionScreen && prompt && !isSummaryPause && (dialog || compact)) {
        hits.push({ b, p, text: t }); break;
      }
    }
    const uniqueBtns = dedupeButtons(hits.map(x => x.b));
    return { buttons, hits: hits.filter(x => uniqueBtns.includes(x.b)) };
  };
"""

JS_FINAL_SUBMIT_CONFIRM_CLICK = r"(() => {" + _JS_FINAL_CONFIRM_HELPERS + r"""
  const { buttons, hits } = findConfirmHits();
  if (hits.length !== 1) return { ok: false, reason: hits.length ? 'FINAL_CONFIRM_AMBIGUOUS' : 'FINAL_CONFIRM_NOT_FOUND', buttonCount: buttons.length };
  const b = hits[0].b;
  if (isDisabledBtn(b)) return { ok: false, reason: 'FINAL_CONFIRM_BUTTON_DISABLED' };
  try { b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch (_) {}
  try { b.focus(); } catch (_) {}
  for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
    try { b.dispatchEvent(new MouseEvent(name, { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  }
  try { b.click(); } catch (e) { return { ok: false, reason: 'FINAL_CONFIRM_CLICK_FAILED', detail: String(e).slice(0, 160) }; }
  return { ok: true, clicked: true, stage: 'confirm', label: clean(b.innerText || b.textContent || b.value || '') };
})()"""

JS_CLICK_ASSIGNMENT = r"""(() => {
  const attempt = __ATTEMPT__;
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && s.display !== 'none' && s.visibility !== 'hidden'
      && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const statusRe = /^(?:\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i|Ch\u01b0a\s+m\u1edf)$/i;
  const cardFor = node => {
    for (let p = node, depth = 0; p && depth < 10; p = p.parentElement, depth++) {
      const t = clean(p.innerText || p.textContent || '');
      if (t.length >= 35 && t.length < 1800 && /H\u1ea1n\s*n\u1ed9p\s*:|Ng\u00e0y\s*giao\s*:/i.test(t)) return p;
    }
    return null;
  };
  const statusCards = new Map();
  for (const node of [...document.querySelectorAll('body *')]) {
    if (!vis(node) || !statusRe.test(clean(node.innerText || node.textContent || node.value || ''))) continue;
    const card = cardFor(node);
    if (!card) continue;
    const status = clean(node.innerText || node.textContent || node.value || '');
    const r = node.getBoundingClientRect(), prior = statusCards.get(card);
    if (!prior || r.width * r.height < prior.area) statusCards.set(card, { card, node, status, area: r.width * r.height });
  }
  const runnable = [...statusCards.values()].filter(x => /^(?:\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i)$/i.test(x.status));
  if (runnable.length) {
    const item = runnable[Math.min(attempt, runnable.length - 1)];
    const selector = 'a[href],button,[role="button"],[onclick],input[type="button"],input[type="submit"]';
    const target = item.node.closest(selector) || item.card.closest(selector) || item.card;
    if (target && !target.disabled) {
      target.scrollIntoView({ block: 'center', inline: 'center' });
      const r = target.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) return {
        ok: true, beforeUrl: location.href, target: target.tagName.toLowerCase(),
        label: item.status, status: item.status, x: r.left + r.width / 2, y: r.top + r.height / 2,
        candidateCount: runnable.length, attempt, method: 'assignment-status',
      };
    }
  }
  const unopened = [...statusCards.values()].filter(x => /^Ch\u01b0a\s+m\u1edf$/i.test(x.status));
  if (!runnable.length && unopened.length)
    return { ok: false, reason: 'ASSIGNMENT_NOT_OPEN', status: unopened[0].status, label: clean(unopened[0].card.innerText || '').slice(0, 180) };
  if (statusCards.size === 0) {
    const completedNodes = [...document.querySelectorAll('body *')].filter(e => vis(e) && /^\u0110\u00e3\s+l\u00e0m\s*xong$/i.test(clean(e.innerText || e.textContent || '')));
    const completedCards = new Set();
    for (const node of completedNodes) {
      for (let p = node, depth = 0; p && depth < 9; p = p.parentElement, depth++) {
        const t = clean(p.innerText || p.textContent || '');
        if (t.length > 40 && t.length < 1400 && /H\u1ea1n\s*n\u1ed9p\s*:/i.test(t)) { completedCards.add(p); break; }
      }
    }
    const pageText = clean(document.body?.innerText || '');
    const pendingMarker = /\u0110ang\s+l\u00e0m|Ch\u1edd\s+l\u00e0m\s+b\u00e0i|Ch\u01b0a\s+m\u1edf|Ch\u01b0a\s+l\u00e0m|B\u1eaft\s*\u0111\u1ea7u|L\u00e0m\s*b\u00e0i/i.test(pageText);
    if (completedCards.size && !pendingMarker) return { ok: false, reason: 'NO_PENDING_ASSIGNMENTS', completedCount: completedCards.size };
  }
  const dueNodes = [...document.querySelectorAll('body *')].filter(e => {
    const t = clean(e.innerText || e.textContent || '');
    return vis(e) && /^h\u1ea1n\s*n\u1ed9p\s*:/i.test(t) && t.length < 180;
  }).sort((a, b) => clean(a.innerText || a.textContent || '').length - clean(b.innerText || b.textContent || '').length);
  const due = dueNodes[0];
  if (!due) return { ok: false, reason: 'DUE_ROW_NOT_FOUND' };
  const selector = 'a[href],button,[role="button"],[onclick],input[type="button"],input[type="submit"]';
  const targets = [], seen = new Set();
  const add = e => {
    if (!e || seen.has(e) || !vis(e)) return;
    const t = clean(e.innerText || e.textContent || e.value || '');
    if (/^(xem th\u00eam|more|menu|\u0111\u00f3ng|close|x\u00f3a|delete)$/i.test(t)) return;
    seen.add(e); targets.push(e);
  };
  add(due.closest(selector));
  let card = due;
  for (let p = due, depth = 0; p && depth < 8; p = p.parentElement, depth++) {
    const t = clean(p.innerText || p.textContent || '');
    if (!t || t.length > 1400) break;
    card = p;
    if (p.matches(selector)) add(p);
    for (const e of [...p.querySelectorAll(selector)].slice(0, 20)) add(e);
    if (/card|assignment|bai.?tap|task/i.test(String(p.className || ''))) break;
  }
  add(card); add(due);
  if (!targets.length) return { ok: false, reason: 'NO_CLICK_TARGET' };
  const score = e => {
    const t = clean(e.innerText || e.textContent || e.value || '');
    const tag = e.tagName.toLowerCase();
    let n = tag === 'a' ? 30 : tag === 'button' ? 25 : 10;
    if (e.getAttribute('href')) n += 10;
    if (/assignment|card|item|bai.?tap/i.test(String(e.className || ''))) n += 8;
    if (t.length > 4 && t.length < 180 && !/^h\u1ea1n\s*n\u1ed9p/i.test(t)) n += 6;
    if (/b\u1eaft \u0111\u1ea7u|ti\u1ebfp t\u1ee5c|chi ti\u1ebft|l\u00e0m b\u00e0i|v\u00e0o b\u00e0i/i.test(t)) n += 12;
    return n;
  };
  targets.sort((a, b) => score(b) - score(a));
  const target = targets[Math.min(attempt, targets.length - 1)];
  target.scrollIntoView({ block: 'center', inline: 'center' });
  const rect = target.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return { ok: false, reason: 'TARGET_NOT_VISIBLE' };
  return {
    ok: true, beforeUrl: location.href, target: target.tagName.toLowerCase(),
    label: clean(target.innerText || target.textContent || target.value || '').slice(0, 180),
    x: rect.left + rect.width / 2, y: rect.top + rect.height / 2,
    candidateCount: targets.length, attempt,
  };
})()"""
