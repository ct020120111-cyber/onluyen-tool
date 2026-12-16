"""Centralized OnLuyen DOM selectors, fallback probes, and redacted DOM failure capture."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..utils.atomic import atomic_write_text
from ..utils.paths import AppPaths, get_paths
from ..utils.redact import redact_message

SELECTORS_CONFIG = {
    "question_header": [
        ".question-container .question-header",
        ".question-container .question-info",
        ".question-container .num",
        ".question-header",
        ".question-info",
        ".num",
        "p,div,span,h1,h2,h3,h4",
    ],
    "question_container": [
        ".question-container",
        "app-test-school-question-option",
        ".step-content",
        ".mathjax",
    ],
    "essay_editor": [
        ".ck-editor__editable",
        ".cke_editable",
        '[contenteditable="true"]',
        '[role="textbox"]',
        "textarea",
    ],
    "submit_dialog": [
        '[role="dialog"]',
        '[aria-modal="true"]',
        "mat-dialog-container",
        ".modal",
        ".modal-content",
        ".ant-modal-content",
        ".swal2-popup",
        ".cdk-overlay-pane",
    ],
}

JS_GET = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const raw = (document.body?.innerText || '').replace(/\u00a0/g, ' ');
  const body = clean(raw);
  const done = /(b\u1ea1n \u0111\u00e3 ho\u00e0n th\u00e0nh|\u0111\u00e3 l\u00e0m xong|ho\u00e0n th\u00e0nh b\u00e0i|kh\u00f4ng c\u00f2n c\u00e2u)/i.test(body) || /S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:\s*0\b/i.test(body);
  return { url: location.href, text: raw.slice(0, 18000), body: raw.slice(0, 18000), done };
})()"""

JS_COMPLETION_PROGRESS = r"""(() => {
 const text=(document.body?.innerText||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').normalize('NFC');
 const read=re=>{const m=text.match(re);return m?Number(m[1]):null;};
 const completed=read(/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m\s*:?\s*(\d+)/i);
 const remaining=read(/S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:?\s*(\d+)/i);
 const explicitTotal=read(/T\u1ed5ng\s*s\u1ed1\s*c\u00e2u\s*:?\s*(\d+)/i);
 const total=explicitTotal!==null?explicitTotal:((completed!==null&&remaining!==null)?completed+remaining:null);
 return {completed:completed, total:total, remaining:remaining};
})()"""

JS_QUESTION_MAP = r"""(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);
   return r.width>6&&r.height>6&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const numeric=[...document.querySelectorAll('a,button,li,span,div')].filter(e=>{
   if(!vis(e)) return false;
   const t=clean(e.innerText||e.textContent||'');
   if(!/^\d{1,3}$/.test(t)) return false;
   const r=e.getBoundingClientRect();
   return r.left < innerWidth*0.45 && r.width<90 && r.height<90;
 });
 const groups=new Map();
 for(const e of numeric){
   const p=e.parentElement; if(!p) continue;
   if(!groups.has(p)) groups.set(p,[]);
   groups.get(p).push(e);
 }
 let best=null;
 for(const list of groups.values()){
   if(list.length<2) continue;
   if(!best) best=[];
   for(const item of list) best.push(item);
 }
 if(!best || best.length<2) return {ok:false,total:0,done:0,remaining:0,current:0,items:[]};
 const merged=[]; const seenNumbers=new Set();
 for(const e of best){
   const n=Number(clean(e.innerText||e.textContent||''));
   if(!n || seenNumbers.has(n)) continue;
   seenNumbers.add(n); merged.push(e);
 }
 if(merged.length<2) return {ok:false,total:0,done:0,remaining:0,current:0,items:[]};
 const items=merged.map(e=>{
   const r=e.getBoundingClientRect();
   const t=clean(e.innerText||e.textContent||'');
   const cls=String(e.className||'')+' '+(e.parentElement?String(e.parentElement.className||''):'');
   const meta=cls+' '+String(e.getAttribute('aria-label')||'')+' '+String(e.title||'');
   const cs=getComputedStyle(e), bg=cs.backgroundColor||'';
   let state='unanswered';
   if(/(?:^|[^a-z])(done|completed|answered|correct|success|finished|complete)(?:[^a-z]|$)|\u0111\u00e3\s*l\u00e0m|ho\u00e0n\s*th\u00e0nh/i.test(meta)) state='done';
   else if(/(?:^|[^a-z])(active|current|selected|doing|processing)(?:[^a-z]|$)|\u0111ang\s*l\u00e0m/i.test(meta)) state='current';
   else {
     const m=bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
     if(m){const rr=+m[1],gg=+m[2],bb=+m[3]; if(gg>rr+12&&gg>bb+8) state='done';}
   }
   return {n:Number(t),state:state,top:Math.round(r.top),left:Math.round(r.left)};
 }).filter(x=>x.n>0).sort((a,b)=>a.top-b.top);
 const total=items.length?Math.max(...items.map(x=>x.n)):0;
 const done=items.filter(x=>x.state==='done').length;
 const current=items.filter(x=>x.state==='current').map(x=>x.n)[0]||0;
 return {ok:true,total:total,done:done,remaining:Math.max(0,total-done),current:current,items:items.slice(0,150)};
})()"""

JS_DETECT_KIND = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  let header = null;
  for (const n of document.querySelectorAll('p,div,span,h1,h2,h3,h4')) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^(C\u00e2u)\s*[:.]?\s*\d+/i.test(t) && t.length < 200) { header = n; break; }
  }
  if (!header) return { kind: null, reason: 'NO_HEADER' };
  let container = header.closest('.question-container') || header.closest('app-test-school-question-option') ||
    header.closest('.step-content') || header;
  for (let i = 0; i < 8 && container; i++, container = container.parentElement) {
    const t = clean(container.innerText || container.textContent || '');
    if (t.length > 100 && t.length < 18000 && /B\u1ece QUA|Tr\u1ea3 l\u1eddi|PH\u1ea6N I/i.test(t)) break;
  }
  if (!container) container = header.parentElement || header;
  const text = clean(container.innerText || container.textContent || '');
  const low = text.toLowerCase();
  const controls = [...container.querySelectorAll('button,label,[role="button"],[role="radio"],input[type="radio"],a,span,div')].filter(vis);
  const dung = controls.filter(e => /^\u0110\u00fang$/i.test(clean(e.innerText || e.textContent || e.value || ''))).length;
  const sai = controls.filter(e => /^Sai$/i.test(clean(e.innerText || e.textContent || e.value || ''))).length;
  const rewritePrompt = /rewrite the sentence|complete the sentence|sentence transformation|rewrite .*same meaning/i.test(text);
  const inlineBlanks = [...container.querySelectorAll('input[type="text"],input:not([type])')].filter(e =>
    vis(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().width < 900);
  if (rewritePrompt && inlineBlanks.length) return { kind: 'rewrite', reason: 'REWRITE_INLINE_BLANK', blanks: inlineBlanks.length, dung, sai };
  if (/ch\u1ecdn\s+\u0111\u00fang\s+ho\u1eb7c\s+sai|tr\u1eafc\s+nghi\u1ec7m\s+\u0111\u00fang\s+sai/i.test(text)) return { kind: 'truefalse', reason: 'TF_PHRASE', dung, sai };
  if (/PH\u1ea6N\s*II/i.test(text) && low.includes('\u0111\u00fang') && low.includes('sai')) return { kind: 'truefalse', reason: 'PART_II', dung, sai };
  if (dung >= 2 && sai >= 2) return { kind: 'truefalse', reason: 'TF_CONTROLS', dung, sai };
  if (/\bA\s*[.)]\s+\S/.test(text) && /\bB\s*[.)]\s+\S/.test(text)) return { kind: 'mcq', reason: 'MCQ_MARKERS', dung, sai };
  const choices = [...container.querySelectorAll('input[type="radio"],[role="radio"],input[type="checkbox"],[role="checkbox"]')].filter(e => vis(e) && !e.disabled);
  const optionLabels = [...container.querySelectorAll('label,button,[role="radio"],[role="checkbox"],li,[class*="option"],[class*="answer"],[class*="choice"]')].filter(vis).map(e => clean(e.innerText || e.textContent || e.getAttribute('aria-label') || ''));
  const optionLetters = new Set(optionLabels.map(t => (t.match(/^([A-D])\s*[.)\]:-]/i) || [])[1]?.toUpperCase()).filter(Boolean));
  if (choices.length >= 2 || (optionLetters.has('A') && optionLetters.has('B'))) return { kind: 'mcq', reason: 'MCQ_CONTROLS', choiceCount: choices.length, dung, sai };
  const essayFields = [...container.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"],.ck-editor__editable,.cke_editable')].filter(e => vis(e) && !e.disabled && !e.readOnly && e.getBoundingClientRect().height >= 60);
  if (essayFields.length === 1 || /b\u00e0i\s*l\u00e0m|\u0111o\u1ea1n\s*v\u0103n/i.test(text)) return { kind: 'essay', reason: 'ESSAY_EDITOR', dung, sai };
  return { kind: null, reason: 'UNRECOGNIZED', choiceCount: choices.length, essayEditorCount: essayFields.length, dung, sai };
})()"""

TF_PRELUDE = r"""
  const clean = s => (s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff]/g,'').replace(/\s+/g,' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width>3 && r.height>3 && cs.display!=='none' && cs.visibility!=='hidden' && cs.opacity!=='0';
  };
  const Key = String(KEY_PLACEHOLDER).toLowerCase();
  const Wanted = String(WANTED_PLACEHOLDER);
  const rowRe = new RegExp('^\\s*'+Key+'\\s*[.):]\\s*', 'i');
  const wantExact = new RegExp('^\\s*'+Wanted+'\\s*$', 'i');
  const all = [...document.querySelectorAll('body *')].filter(vis);
  const choiceSel = 'button,[role="button"],[role="radio"],[role="option"],label,input[type="radio"],input[type="checkbox"],a,span,div,p';
  const choiceText = e => {
    if (!e) return '';
    if (e.matches && e.matches('input[type="radio"],input[type="checkbox"]')) {
      const id = e.id; let label = null;
      if (id) { try { label = document.querySelector('label[for="'+CSS.escape(id)+'"]'); } catch(_){} }
      if (!label) label = e.closest('label');
      return clean((label && label.innerText) || e.value || e.getAttribute('aria-label') || '');
    }
    return clean(e.innerText || e.textContent || e.getAttribute('aria-label') || e.value || '');
  };
  const findAnchor = () => {
    const markerRe = new RegExp('^\\s*' + Key + '\\s*[.)]\\s*$', 'i');
    const markers = [];
    for (const e of all) {
      const t = clean(e.innerText || e.textContent || '');
      if (!markerRe.test(t)) continue;
      const r = e.getBoundingClientRect();
      markers.push({ el: e, area: r.width * r.height, height: r.height });
    }
    if (markers.length) {
      markers.sort((a, b) => (a.area - b.area) || (a.height - b.height));
      return markers[0].el;
    }
    const candidates = [];
    for (const e of all) {
      const t = clean(e.innerText || e.textContent || '');
      const m = t.match(rowRe);
      if (!m || t.length >= 500 || t.slice(m[0].length).trim().length < 5) continue;
      const r = e.getBoundingClientRect();
      candidates.push({ el: e, length: t.length, area: r.width * r.height });
    }
    if (candidates.length) {
      candidates.sort((a, b) => (a.length - b.length) || (a.area - b.area));
      return candidates[0].el;
    }
    return null;
  };
  const findRowScope = anchor => {
    for (let p = anchor, i = 0; p && i < 8; p = p.parentElement, i++) {
      const t = clean(p.innerText || p.textContent || '');
      if (!rowRe.test(t)) continue;
      const nodes = [p, ...p.querySelectorAll(choiceSel)].filter(vis);
      const labels = nodes.map(choiceText);
      if (labels.some(x => /^\s*\u0110\u00fang\s*$/i.test(x)) && labels.some(x => /^\s*Sai\s*$/i.test(x))) return p;
    }
    return null;
  };
"""

JS_TF_DOM_CLICK = r"""(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { ok:false, reason:'NO_ANCHOR' };
  const scope = findRowScope(anchor);
  const aCY = anchor.getBoundingClientRect().top + anchor.getBoundingClientRect().height/2;
  const pool = (scope ? [scope, ...scope.querySelectorAll(choiceSel)] : [...document.querySelectorAll(choiceSel)]).filter(vis);
  const hits = [];
  for (const c of pool) {
    const txt = choiceText(c);
    if (!wantExact.test(txt)) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy > 24) continue;
    hits.push({ el:c, dy, area:r.width*r.height });
  }
  if (!hits.length) return { ok:false, reason:'NO_TARGET_CANDIDATE' };
  hits.sort((A,B) => (A.dy - B.dy) || (A.area - B.area));
  const target = hits[0].el;
  try { target.scrollIntoView({block:'center'}); } catch(_){}
  try { target.click && target.click(); } catch(_){}
  return { ok:true, method: scope ? 'row_scoped_dom' : 'coord_dom', tag:target.tagName };
})()"""

JS_TF_VERIFY = r"""(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { verified:false, reason:'NO_ANCHOR' };
  const scope = findRowScope(anchor);
  const aCY = anchor.getBoundingClientRect().top + anchor.getBoundingClientRect().height/2;
  const pool = (scope ? [scope, ...scope.querySelectorAll('*')] : [...document.querySelectorAll('body *')]).filter(vis);
  const hits = [];
  for (const c of pool) {
    if (!wantExact.test(choiceText(c))) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy <= 24) hits.push({ el:c, dy });
  }
  if (!hits.length) return { verified:false, reason:'NO_VERIFY_CANDIDATE' };
  hits.sort((A,B) => A.dy - B.dy);
  const ownMark = n => {
    if (!n) return null;
    if (n.checked === true) return 'checked';
    for (const attr of ['aria-checked','aria-selected','aria-pressed','data-selected','data-state']) {
      const val = (n.getAttribute && n.getAttribute(attr) || '').toLowerCase();
      if (val === 'true' || val === 'checked' || val === 'selected') return attr;
    }
    const cls = String(n.className || '').toLowerCase();
    if (/(^|[\s_-])(selected|checked|active|chosen|is-selected|is-checked|is-active)([\s_-]|$)/.test(cls)) return 'class';
    return null;
  };
  for (const h of hits.slice(0, 4)) {
    const mark = ownMark(h.el) || ([...h.el.querySelectorAll('*')].map(ownMark).find(Boolean));
    if (mark) return { verified:true, how:mark };
  }
  return { verified:false, reason:'NOT_SELECTED' };
})()"""

JS_TF_TARGET_BOX = r"""(() => {__PRELUDE__
  const anchor = findAnchor();
  if (!anchor) return { ok:false };
  const scope = findRowScope(anchor);
  const aCY = anchor.getBoundingClientRect().top + anchor.getBoundingClientRect().height/2;
  const pool = (scope ? [scope, ...scope.querySelectorAll(choiceSel)] : [...document.querySelectorAll(choiceSel)]).filter(vis);
  const hits = [];
  for (const c of pool) {
    if (!wantExact.test(choiceText(c))) continue;
    const r = c.getBoundingClientRect();
    const dy = Math.abs(r.top + r.height/2 - aCY);
    if (dy <= 24) hits.push({ cx:r.left+r.width/2, cy:r.top+r.height/2, dy, area:r.width*r.height });
  }
  if (!hits.length) return { ok:false };
  hits.sort((A,B) => (A.dy - B.dy) || (A.area - B.area));
  return { ok:true, x:hits[0].cx, y:hits[0].cy };
})()"""

JS_FIND_END = r"""(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/[\u200b-\u200d\ufeff\u2060]/g,'').replace(/\s+/g,' ').trim();
 const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>5&&r.height>5&&c.display!=='none'&&c.visibility!=='hidden'&&c.opacity!=='0';};
 const selector='button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
 const raw=[...document.querySelectorAll(selector)].filter(e=>vis(e)&&!e.disabled&&(e.getAttribute('aria-disabled')||'').toLowerCase()!=='true'&&/^K\u1ebft\s*th\u00fac$/i.test(clean(e.innerText||e.textContent||e.value||e.getAttribute('aria-label')||'')));
 const buttons=raw.filter(e=>!raw.some(other=>other!==e&&e.contains(other)));
 if(buttons.length!==1)return {ok:false,reason:buttons.length?'END_BUTTON_AMBIGUOUS':'END_BUTTON_NOT_FOUND',count:buttons.length};
 const b=buttons[0];b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});const r=b.getBoundingClientRect();
 const h=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 return {ok:true,x:r.left+r.width/2,y:r.top+r.height/2,enabled:!b.disabled,exact:true,hitOk:!!(h&&(h===b||b.contains(h)||h.contains(b)))};
})()"""

JS_SUBMISSION_SUCCESS = r"""(() => {
 const clean=s=>(s||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();
 const text=clean(document.body?.innerText||'');
 const heading=[...document.querySelectorAll('h1,h2,h3,[role="heading"]')].map(e=>clean(e.innerText||e.textContent||''));
 const explicitSuccess=/(?:N\u1ed9p\s*b\u00e0i|\u0110\u00e3\s*n\u1ed9p\s*b\u00e0i|Ho\u00e0n\s*th\u00e0nh\s*b\u00e0i)\s*th\u00e0nh\s*c\u00f4ng/i.test(text);
 const hasDoneBanner=/(?:b\u00e0i\s+(?:t\u1eadp|l\u00e0m|thi)\s+(?:n\u00e0y\s+)?\u0111\u00e3\s+(?:\u0111\u01b0\u1ee3c\s+)?ho\u00e0n\s+th\u00e0nh|k\u1ebft\s+qu\u1ea3\s+(?:b\u00e0i\s+l\u00e0m|l\u00e0m\s+b\u00e0i))/i.test(text);
 return {success: explicitSuccess || hasDoneBanner, reason: explicitSuccess ? 'SUBMISSION_SUCCESS_TEXT' : (hasDoneBanner ? 'COMPLETED_RESULT_PAGE' : 'SUCCESS_NOT_FOUND'), url: location.href, heading: heading.slice(0,5), text: text.slice(0,1200)};
})()"""

JS_LISTENING_AUDIO = r"""(() => {
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && c.display !== 'none' && c.visibility !== 'hidden';
  };
  const out = []; const seen = new Set();
  const add = (url, kind) => {
    const u = String(url || '').trim();
    if (!u || seen.has(u)) return;
    seen.add(u); out.push({ url: u, kind });
  };
  for (const m of [...document.querySelectorAll('audio,video')]) {
    if (!vis(m)) continue;
    let src = m.currentSrc || m.getAttribute('src') || '';
    if (!src) { const s = m.querySelector('source[src]'); if (s) src = s.getAttribute('src') || ''; }
    if (src) add(src, 'element');
  }
  for (const e of performance.getEntriesByType('resource')) {
    const u = String(e.name || '');
    if (u.startsWith('blob:') || u.startsWith('data:audio') || /\.(mp3|m4a|aac|ogg|wav|webm|opus)(\?|#|$)/i.test(u)) {
      add(u, 'network');
    }
  }
  return { ok: out.length > 0, count: out.length, candidates: out.slice(0, 8), page: location.href };
})()"""

JS_LISTENING_FETCH = r"""(async () => {
  const url = __URL_JSON__;
  const maxBytes = __MAX__;
  try {
    const resp = await fetch(url, { credentials: 'include' });
    if (!resp.ok) return { ok: false, reason: 'HTTP ' + resp.status };
    const b = await resp.blob();
    if (!b.size) return { ok: false, reason: 'empty_blob' };
    if (b.size > maxBytes) return { ok: false, reason: 'AUDIO_TOO_LARGE', size: b.size };
    const data = await new Promise((res, rej) => {
      const fr = new FileReader();
      fr.onload = () => res(fr.result);
      fr.onerror = () => rej(fr.error || new Error('read_error'));
      fr.readAsDataURL(b);
    });
    return { ok: true, size: b.size, mime: b.type || '', data };
  } catch (e) {
    return { ok: false, reason: String(e).slice(0, 180) };
  }
})()"""

JS_ANSWER_PROGRESS = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const body = clean(document.body?.innerText || '');
  const m = body.match(/S\u1ed1\s*c\u00e2u\s*\u0111\u00e3\s*l\u00e0m\s*:\s*(\d+)/i);
  const h = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].map(e => clean(e.innerText || e.textContent || ''))
    .find(t => /^C\u00e2u\s*[:.]?\s*\d+/i.test(t) && t.length < 200) || '';
  const q = h.match(/^C\u00e2u\s*[:.]?\s*(\d+)/i);
  return {
    answered: m ? Number(m[1]) : null,
    qnum: q ? q[1] : '',
    sig: h,
    done: /(b\u1ea1n\s*\u0111\u00e3\s*ho\u00e0n\s*th\u00e0nh|ho\u00e0n\s*t\u1ea5t\s*b\u00e0i|kh\u00f4ng\s*c\u00f2n\s*c\u00e2u)/i.test(body)
      || /S\u1ed1\s*c\u00e2u\s*ch\u01b0a\s*l\u00e0m\s*:\s*0\b/i.test(body),
  };
})()"""

JS_CURRENT_QUESTION = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\r/g, '')
    .split('\n').map(x => x.replace(/[ \t]+/g, ' ').trim()).filter(Boolean).join('\n').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 3 && r.height > 3 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const headerRe = /^C\u00e2u\s*[:.]?\s*\d+/i;
  const selectors = '.question-container .question-header,.question-container .question-info,.question-container .num,.question-header,.question-info,.num';
  let header = [...document.querySelectorAll(selectors)].find(e => vis(e) && headerRe.test(clean(e.innerText || e.textContent || '')));
  if (!header) {
    header = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].find(e => {
      const t = clean(e.innerText || e.textContent || '');
      return vis(e) && t.length < 220 && headerRe.test(t);
    });
  }
  if (!header) return { qnum: '', qid: '', text: '', reason: 'NO_VISIBLE_QUESTION_HEADER', url: location.href };
  const headerText = clean(header.innerText || header.textContent || '');
  const qn = headerText.match(/C\u00e2u\s*[:.]?\s*(\d+)/i);
  const qidMatch = headerText.match(/#(\d{6,})/);
  const candidates = []; let p = header;
  for (let depth = 0; depth < 11 && p; depth++, p = p.parentElement) {
    const t = clean(p.innerText || p.textContent || '');
    if (t.length >= 30 && t.length < 18000) candidates.push({ el: p, text: t });
  }
  const preferred = header.closest('.question-container') || header.closest('app-test-school-question-option') || header.closest('.mathjax');
  let chosen = preferred && candidates.find(c => c.el === preferred && c.text.length >= 80);
  if (!chosen) chosen = candidates.find(c => c.text.length >= 80 &&
    (c.el.querySelector('input,textarea,[contenteditable="true"],audio,video,[role="radio"],button,label') ||
     /\b[A-D]\s*[.):]/i.test(c.text) || /_{2,}|\[\s*\]|\(\s*\)/.test(c.text)));
  if (!chosen) chosen = candidates.find(c => c.text.length >= 80);
  const root = chosen?.el || header.closest('.step-content') || header.parentElement || header;
  const text = clean(chosen?.text || root.innerText || root.textContent || '');
  const media = [...document.querySelectorAll('audio,video,[aria-label*="audio" i],[aria-label*="nghe" i]')].filter(vis);
  return {
    qnum: qn ? qn[1] : '',
    qid: qidMatch ? ('#' + qidMatch[1]) : '',
    text: text.slice(0, 18000),
    reason: chosen ? 'QUESTION_CONTAINER' : (text.length >= 30 ? 'QUESTION_FALLBACK' : 'QUESTION_HEADER_ONLY'),
    containerTag: root.tagName || '',
    containerClass: String(root.className || '').slice(0, 180),
    textLength: text.length,
    mediaCount: media.length,
    url: location.href,
  };
})()"""

JS_LOCATE_REPLY = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const headers = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(e => vis(e) && /^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(clean(e.innerText || e.textContent || '')));
  const header = headers.sort((a, b) => clean(a.innerText || '').length - clean(b.innerText || '').length)[0];
  let scope = header && (header.closest('.question-container') || header.closest('app-test-school-question-option') || header.closest('.step-content'));
  if (header && !scope) {
    for (let p = header, depth = 0; p && depth < 9; p = p.parentElement, depth++) {
      const t = clean(p.innerText || p.textContent || '');
      if (t.length >= 80 && t.length < 18000 && /Tr\u1ea3\s*l\u1eddi/i.test(t)) { scope = p; break; }
    }
  }
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const roots = scope ? [scope, document] : [document];
  const seen = new Set(), cands = [];
  for (const root of roots) for (const e of root.querySelectorAll(selector)) {
    if (seen.has(e)) continue; seen.add(e);
    if (!vis(e)) continue;
    const label = clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || e.getAttribute('title') || '');
    if (!/^Tr\u1ea3\s*l\u1eddi$/i.test(label)) continue;
    const r = e.getBoundingClientRect(), h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    cands.push({
      e, label, exact: true,
      semantic: e.matches('button,[role="button"],a,input[type="button"],input[type="submit"]'),
      scoped: !!(scope && (e === scope || scope.contains(e))),
      enabled: !e.disabled && (e.getAttribute('aria-disabled') || '').toLowerCase() !== 'true',
      hitOk: !!(h && (h === e || e.contains(h) || h.contains(e))),
    });
  }
  cands.sort((a, b) => Number(b.scoped) - Number(a.scoped) || Number(b.semantic) - Number(a.semantic) || Number(b.hitOk) - Number(a.hitOk));
  if (!cands.length) return { ok: false, reason: 'REPLY_NOT_FOUND', questionHeader: !!header };
  const best = cands[0];
  if (cands.length > 1 && cands[1].scoped === best.scoped && cands[1].semantic === best.semantic && cands[1].hitOk === best.hitOk)
    return { ok: false, reason: 'REPLY_BUTTON_AMBIGUOUS', count: cands.length };
  if (!best.enabled) return { ok: false, reason: 'REPLY_DISABLED', label: best.label, tag: best.e.tagName };
  const e = best.e; e.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = e.getBoundingClientRect(), h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  const label = clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label') || '');
  return {
    ok: true, x: r.left + r.width / 2, y: r.top + r.height / 2, label, tag: e.tagName,
    enabled: best.enabled,
    hitOk: !!(h && (h === e || e.contains(h) || h.contains(e))),
    exact: /^Tr\u1ea3\s*l\u1eddi$/i.test(label),
  };
})()"""

JS_SCROLL_REPLY_DOWN = r"""(() => {
  const amount = Math.max(350, Math.floor(innerHeight * 0.72));
  const root = document.scrollingElement || document.documentElement;
  const scrollers = [root, ...[...document.querySelectorAll('body *')].filter(e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 80 && r.height > 80 && s.display !== 'none' && s.visibility !== 'hidden'
      && /(auto|scroll)/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 20;
  })].filter((e, i, a) => e && a.indexOf(e) === i && e.scrollHeight > e.clientHeight + 20)
    .sort((a, b) => (b.clientHeight * b.clientWidth) - (a.clientHeight * a.clientWidth));
  let moved = 0;
  for (const el of scrollers) {
    const before = el.scrollTop;
    el.scrollBy({ top: amount, behavior: 'instant' });
    if (el.scrollTop > before) moved++;
  }
  return { scrolled: moved > 0, target: moved ? 'all-scrollable-containers' : 'none', moved, atBottom: moved === 0 };
})()"""

JS_SCROLL_FOR_REPLY = r"""(() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const scrollNode = e => { try { if (e && e.scrollHeight > e.clientHeight + 20) { e.scrollTop = e.scrollHeight; } } catch (_) {} };
  try { window.scrollTo(0, document.body.scrollHeight); } catch (_) {}
  [document.scrollingElement, document.documentElement, document.body].forEach(scrollNode);
  for (const e of document.querySelectorAll('div,section,main,article')) {
    const cs = getComputedStyle(e);
    if (/(auto|scroll)/.test(cs.overflowY || '') && e.scrollHeight > e.clientHeight + 40) scrollNode(e);
  }
  const reply = [...document.querySelectorAll('button,[role="button"],a')]
    .find(b => /^(?:Tr\u1ea3 l\u1eddi|\u0110\u00e1p \u00e1n|C\u00e2u ti\u1ebfp|Ti\u1ebfp t\u1ee5c)$/i.test(clean(b.innerText || b.textContent || '')));
  if (reply) { try { reply.scrollIntoView({ block: 'center', inline: 'center' }); } catch (_) {} }
  return { ok: true, foundReply: !!reply };
})()"""

JS_Q_SIG = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const qnum = m ? m[1] : '';
  let sig = '';
  for (const n of [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')]) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^C(?:\u00e2|a)u\s*[:.]?\s*\d+/i.test(t) && t.length > 10) { sig = t.slice(0, 400); break; }
  }
  const done = /(b\u1ea1n \u0111\u00e3 ho\u00e0n th\u00e0nh|\u0111\u00e3 l\u00e0m xong|ho\u00e0n th\u00e0nh b\u00e0i|kh\u00f4ng c\u00f2n c\u00e2u)/i.test(body);
  return { qnum, sig, done, url: location.href };
})()"""

JS_NEXT = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const cur = m ? parseInt(m[1], 10) : 0;
  const btns = [...document.querySelectorAll('button,[role="button"],a')].filter(vis);
  const nextBtn = btns.find(e => {
    const t = clean(e.innerText || e.textContent || e.getAttribute?.('aria-label') || '').toLowerCase();
    return /^(next|ti\u1ebfp|ti\u1ebfp theo)$/.test(t) || (/next|ti\u1ebfp/.test(t) && t.length < 30);
  });
  if (nextBtn) {
    nextBtn.scrollIntoView({ block: 'center' });
    const r = nextBtn.getBoundingClientRect();
    return { ok: true, method: 'next-button', x: r.left + r.width / 2, y: r.top + r.height / 2, cur };
  }
  const targetLabel = String(cur + 1);
  const numberTiles = btns.filter(e => clean(e.innerText || e.textContent || e.value || '') === targetLabel);
  const tile = numberTiles.find(e => {
    let p = e;
    for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
      if (/Phi\u1ebfu tr\u1ea3 l\u1eddi/i.test(clean(p.innerText || p.textContent || ''))) return true;
    }
    return false;
  });
  if (tile) {
    tile.scrollIntoView({ block: 'center', inline: 'center' });
    const r = tile.getBoundingClientRect();
    return { ok: true, method: 'answer-sheet-number', x: r.left + r.width / 2, y: r.top + r.height / 2, cur, target: targetLabel };
  }
  return { ok: false, reason: 'NO_NEXT_CONTROL', cur };
})()"""

JS_SKIP = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const body = clean(document.body?.innerText || '');
  const m = body.match(/C(?:\u00e2|a)u\s*[:.]?\s*(\d+)/i); const cur = m ? parseInt(m[1], 10) : 0;
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const rawControls = [...document.querySelectorAll(selector)].filter(e =>
    vis(e) && !e.disabled && (e.getAttribute?.('aria-disabled') || '').toLowerCase() !== 'true');
  const matches = rawControls.filter(e => {
    const label = clean(e.innerText || e.textContent || e.value || e.getAttribute?.('aria-label') || e.getAttribute?.('title') || '');
    return /^b\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(label);
  });
  const deduped = matches.filter(e => !matches.some(other => other !== e && e.contains(other)));
  deduped.sort((a, b) => Number(b.matches('button,[role="button"],a,input[type="button"],input[type="submit"]')) - Number(a.matches('button,[role="button"],a,input[type="button"],input[type="submit"]')));
  const skip = deduped[0];
  if (!skip) return { ok: false, reason: 'SKIP_BUTTON_NOT_FOUND', cur };
  skip.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = skip.getBoundingClientRect();
  const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  const hitOk = !!(h && (h === skip || skip.contains(h) || h.contains(skip)));
  return { ok: true, method: 'skip-button', label: clean(skip.innerText || skip.textContent || skip.value || ''), x: r.left + r.width / 2, y: r.top + r.height / 2, cur, hitOk };
})()"""

JS_SKIP_DOM_CLICK = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff\u2060]/g, '').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
  };
  const selector = 'button,[role="button"],a,input[type="button"],input[type="submit"],[onclick],[tabindex],[class*="btn"]';
  const raw = [...document.querySelectorAll(selector)].filter(e =>
    vis(e) && !e.disabled && (e.getAttribute?.('aria-disabled') || '').toLowerCase() !== 'true');
  const matches = raw.filter(e => /^b\u1ecf\s+qua(?:\s*c\u00e2u\s*h\u1ecfi)?$/i.test(
    clean(e.innerText || e.textContent || e.value || e.getAttribute?.('aria-label') || e.getAttribute?.('title') || '')));
  const deduped = matches.filter(e => !matches.some(other => other !== e && e.contains(other)));
  if (!deduped.length) return { ok: false, reason: 'SKIP_BUTTON_NOT_FOUND' };
  const b = deduped[0];
  b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  try { b.focus(); } catch (_) {}
  for (const name of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
    try { b.dispatchEvent(new MouseEvent(name, { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  }
  try { b.click(); } catch (e) { return { ok: false, reason: 'DOM_CLICK_FAILED' }; }
  return { ok: true, clicked: true };
})()"""

JS_CLICK_START = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 10 && r.height > 10 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const els = [...document.querySelectorAll('*')].filter(vis);
  const pick = re => els.find(e => re.test(clean(e.innerText || e.textContent || e.value || '')) && clean(e.innerText || e.textContent || e.value || '').length < 80);
  let b = pick(/^B\u1eaft\s*\u0111\u1ea7u$/i) || pick(/^Ti\u1ebfp\s*t\u1ee5c$/i);
  if (b) { const p = b.closest('button,a,[role="button"],.btn,[class*="btn"]'); if (p) b = p; }
  if (!b) return { ok: false, reason: 'START_OR_CONTINUE_NOT_FOUND' };
  b.scrollIntoView({ block: 'center', inline: 'center' });
  try { b.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  try { b.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window })); } catch (_) {}
  try { b.click(); } catch (_) {}
  return { ok: true, label: clean(b.innerText || b.textContent || b.value || '') };
})()"""

JS_PAGE_HAS_LOGIN_FORM = r"""(() => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim().toLocaleLowerCase('vi');
  const fold = s => clean(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\u0111/g, 'd');
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 4 && r.height > 4 && c.display !== 'none' && c.visibility !== 'hidden' && c.opacity !== '0'; };
  const fields = [...document.querySelectorAll('input')].filter(e => vis(e) && !e.disabled && !e.readOnly);
  const pass = fields.some(e => e.type === 'password');
  const user = fields.some(e => e.type !== 'password' && /ten dang nhap hoac so dien thoai|ten dang nhap|so dien thoai/.test(fold([e.placeholder, e.getAttribute('aria-label'), e.name, e.id, e.title, ...[...(e.labels || [])].map(x => x.innerText || x.textContent)].join(' '))));
  return pass && user;
})()"""

JS_ONLUYEN_LOGIN = r"""((credentials) => {
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim().toLocaleLowerCase('vi');
  const fold = s => clean(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\u0111/g, 'd');
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 4 && r.height > 4 && c.display !== 'none' && c.visibility !== 'hidden'; };
  if (document.readyState !== 'complete') return { status: 'loading' };
  const all = [...document.querySelectorAll('input')].filter(e => vis(e) && !e.disabled && !e.readOnly);
  const passwords = all.filter(e => e.type === 'password');
  const userCandidates = all.filter(e => e.type !== 'password' && !['checkbox', 'radio', 'submit', 'button', 'hidden'].includes(e.type));
  const meta = e => [e.placeholder, e.getAttribute('aria-label'), e.name, e.id, e.title, ...[...(e.labels || [])].map(x => x.innerText || x.textContent)].map(clean).join(' ');
  const user = userCandidates.filter(e => /ten dang nhap hoac so dien thoai|ten dang nhap|so dien thoai/.test(fold(meta(e))));
  const pass = passwords.filter(e => /mat khau/.test(fold(meta(e))) || e.type === 'password');
  if (user.length !== 1 || pass.length !== 1) return { status: 'form_not_recognized' };
  const form = user[0].form || pass[0].form;
  const buttonScope = form || document;
  const buttons = [...buttonScope.querySelectorAll('button,[role="button"],input[type="submit"],input[type="button"]')].filter(vis);
  const login = buttons.filter(e => /^\u0111\u0103ng nh\u1eadp$/i.test(clean(e.innerText || e.textContent || e.value || e.getAttribute('aria-label'))));
  if (login.length !== 1 || login[0].disabled || (login[0].getAttribute('aria-disabled') || '').toLowerCase() === 'true') return { status: 'login_button_not_exact' };
  user[0].setAttribute('autocomplete', 'off'); pass[0].setAttribute('autocomplete', 'off');
  if (pass[0].form) pass[0].form.setAttribute('autocomplete', 'off');
  const set = (el, value) => {
    const p = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const d = Object.getOwnPropertyDescriptor(p, 'value');
    if (d && d.set) d.set.call(el, value); else el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };
  set(user[0], credentials.username); set(pass[0], credentials.password);
  if (user[0].value !== credentials.username || pass[0].value !== credentials.password) return { status: 'field_verification_failed' };
  login[0].click();
  return { status: 'submitted' };
})(__CREDS_JSON__)"""


def js_tf_replace(template: str, key: str, wanted: str) -> str:
    pre = TF_PRELUDE.replace("KEY_PLACEHOLDER", json.dumps(key.lower())).replace("WANTED_PLACEHOLDER", json.dumps(wanted))
    return template.replace("__PRELUDE__", pre)


def dump_dom_on_error(cdp: Any, reason: str = "selector_error", paths: AppPaths | None = None) -> Path | None:
    """Capture redacted page HTML + URL into ``logs/dom_err_*.html`` when selectors break."""
    if cdp is None:
        return None
    p = paths or get_paths()
    try:
        snap = cdp.evaluate("({url: location.href, html: document.documentElement.outerHTML.slice(0, 60000)})")
        if not isinstance(snap, dict):
            return None
        p.logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out = p.logs_dir / f"dom_err_{reason}_{stamp}.html"
        content = f"<!-- url={redact_message(snap.get('url', ''))} -->\n{redact_message(snap.get('html', ''))}"
        atomic_write_text(out, content)
        return out
    except Exception:
        return None


JS_ANSWERED_MARKER = r"""(() => {
  const questionKind = KIND_PLACEHOLDER;
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const vis = e => {
    if (!e) return false;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 5 && r.height > 5 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const nodes = [...document.querySelectorAll('p,div,span,h1,h2,h3,h4')].filter(vis);
  let header = null;
  for (const n of nodes) {
    const t = clean(n.innerText || n.textContent || '');
    if (/^(C\u00e2u)\s*[:.]?\s*\d+/i.test(t) && t.length < 200) { header = n; break; }
  }
  if (!header) return { found: false, reason: 'NO_QUESTION_HEADER' };
  let container = header;
  for (let i = 0; i < 8 && container; i++, container = container.parentElement) {
    const t = clean(container.innerText || container.textContent || '');
    if (t.length > 100 && t.length < 18000) {
      if (/B\u1ece QUA|Tr\u1ea3 l\u1eddi|PH\u1ea6N I|\u0110\u00e1p \u00e1n c\u1ee7a b\u1ea1n/i.test(t)) break;
    }
  }
  if (!container) container = header.parentElement || header;
  const text = clean(container.innerText || container.textContent || '');
  if (questionKind === 'essay') {
    const inputScope = header.closest('.step-content') || container;
    const inside = e => !!(e && (container.contains(e) || inputScope.contains(e)));
    const richTexts = [];
    const addRichText = (value, via) => { const answer = clean(value); if (answer) richTexts.push({ answer, via }); };
    try {
      for (const ed of (window.tinymce?.editors || [])) {
        const host = ed.getContainer && ed.getContainer();
        if (host && inside(host) && vis(host)) addRichText(ed.getContent({ format: 'text' }), 'tinymce');
      }
    } catch (_) {}
    try {
      for (const ed of Object.values(window.CKEDITOR?.instances || {})) {
        const host = ed.container?.$;
        if (host && inside(host) && vis(host)) addRichText(ed.getData(), 'ckeditor');
      }
    } catch (_) {}
    const editables = [...inputScope.querySelectorAll('.ck-editor__editable,.cke_editable,[contenteditable="true"],[role="textbox"]')]
      .filter(e => vis(e) && !/(INPUT|TEXTAREA|SELECT)/.test(e.tagName));
    for (const e of editables) addRichText(e.innerText || e.textContent || '', 'contenteditable');
    const editorFrames = [...inputScope.querySelectorAll('iframe')].filter(f =>
      vis(f) && (/cke|editor|rich|mce/i.test([f.id, f.className, f.title].join(' ')) || f.closest('.cke,.tox,.editor')));
    for (const frame of editorFrames) {
      try { addRichText(frame.contentDocument?.body?.innerText || frame.contentDocument?.body?.textContent || '', 'iframe'); } catch (_) {}
    }
    if (richTexts.length) {
      const answer = richTexts[0];
      return { found: true, reason: 'ESSAY_EDITOR_FILLED', via: answer.via, answerPreview: answer.answer.slice(0, 240), containerText: text.slice(0, 1200) };
    }
    const fieldSelector = 'textarea,input[type="text"],input:not([type]),[role="textbox"]';
    const fields = [...inputScope.querySelectorAll(fieldSelector)].filter(e => {
      if (!vis(e) || e.disabled || e.readOnly) return false;
      const meta = [e.placeholder, e.getAttribute('aria-label'), e.name, e.id,
        [...(e.labels || [])].map(x => x.innerText || x.textContent || '').join(' '), e.parentElement?.innerText].join(' ');
      return /b\u00e0i\s*l\u00e0m|c\u00e2u\s*tr\u1ea3\s*l\u1eddi|nh\u1eadp\s*c\u00e2u\s*tr\u1ea3\s*l\u1eddi|answer|essay|n\u1ed9i\s*dung/i.test(meta)
        || (e.tagName === 'TEXTAREA' && e.getBoundingClientRect().height >= 60);
    });
    const fieldAnswers = fields.map(e => clean(e.value || e.innerText || e.textContent || '')).filter(Boolean);
    if (fieldAnswers.length) return { found: true, reason: 'ESSAY_ANSWER_FIELD_FILLED', answerPreview: fieldAnswers[0].slice(0, 240), containerText: text.slice(0, 1200) };
    return { found: false, reason: fields.length ? 'ESSAY_EDITOR_EMPTY' : 'ESSAY_EDITOR_NOT_FOUND', containerText: text.slice(0, 1200) };
  }
  const explicit = /\u0110\u00e1p \u00e1n c\u1ee7a b\u1ea1n/i.test(text);
  const trueFalse = /trong m\u1ed7i \u00fd.{0,100}ch\u1ecdn \u0111\u00fang ho\u1eb7c sai|ch\u1ecdn \u0111\u00fang ho\u1eb7c sai|tr\u1eafc nghi\u1ec7m \u0111\u00fang sai/i.test(text);
  const selected = [...container.querySelectorAll('input[type="radio"]:checked,input[type="checkbox"]:checked,[aria-checked="true"],[aria-selected="true"],[aria-pressed="true"]')]
    .some(e => e.matches('input:checked') || vis(e));
  const cssSelected = [...container.querySelectorAll('label,button,[role="radio"],[role="option"],li,div')].some(e => {
    if (!vis(e)) return false;
    const label = clean(e.innerText || e.textContent || '');
    const cls = typeof e.className === 'string' ? e.className : '';
    const isChoice = /^[A-D]\b|^[a-d]\s*[.)]/i.test(label) || /\b(?:\u0110\u00fang|Sai)\b/i.test(label);
    return isChoice && label.length < 500 && /selected|active|checked|chosen/i.test(cls);
  });
  const editors = [...container.querySelectorAll('textarea,input[type="text"],input[type="search"],input:not([type]),[contenteditable="true"],[role="textbox"],.ck-editor__editable,.cke_editable')];
  const filled = editors.some(e => clean(e.value || e.innerText || e.textContent || '').length > 0);
  if (trueFalse) {
    const scopeNodes = [container, ...container.querySelectorAll('*')].filter(vis);
    const markerFor = key => {
      const re = new RegExp('^\\s*' + key + '\\s*[.)]\\s*$', 'i');
      const hits = [];
      for (const e of scopeNodes) {
        if (!re.test(clean(e.innerText || e.textContent || ''))) continue;
        const r = e.getBoundingClientRect();
        hits.push({ el: e, area: r.width * r.height });
      }
      hits.sort((a, b) => a.area - b.area);
      return hits.length ? hits[0].el : null;
    };
    const ownMark = node => {
      if (!node) return false;
      if (node.checked === true) return true;
      for (const attr of ['aria-checked', 'aria-selected', 'aria-pressed', 'data-selected', 'data-state']) {
        const val = (node.getAttribute && node.getAttribute(attr) || '').toLowerCase();
        if (val === 'true' || val === 'checked' || val === 'selected') return true;
      }
      const cls = String(node.className || '').toLowerCase();
      if (/(^|[\s_-])(selected|checked|active|chosen|is-selected|is-checked|is-active)([\s_-]|$)/.test(cls)) return true;
      try {
        const bg = getComputedStyle(node).backgroundColor || '';
        const m = bg.match(/^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?\s*\)$/i);
        if (m) {
          const r = +m[1], g = +m[2], b = +m[3], alpha = m[4] === undefined ? 1 : +m[4];
          if (alpha > 0.15 && Math.max(r, g, b) >= 160 && Math.max(r, g, b) - Math.min(r, g, b) >= 75) return true;
        }
      } catch (_) {}
      return false;
    };
    const isSelected = node => {
      if (!node) return false;
      if (node.matches && node.matches('label') && node.htmlFor) {
        const linked = document.getElementById(node.htmlFor);
        if (linked && linked.checked === true) return true;
      }
      if (ownMark(node)) return true;
      for (const child of node.querySelectorAll('*')) if (ownMark(child)) return true;
      let parent = node.parentElement;
      for (let i = 0; i < 2 && parent; i++, parent = parent.parentElement) {
        if (clean(parent.innerText || parent.textContent || '') !== clean(node.innerText || node.textContent || '')) break;
        if (ownMark(parent)) return true;
      }
      return false;
    };
    const rowStates = [];
    for (const key of ['a', 'b', 'c', 'd']) {
      const anchor = markerFor(key);
      if (!anchor) { rowStates.push({ key, selected: false, choices: [] }); continue; }
      const ar = anchor.getBoundingClientRect();
      const centerY = ar.top + ar.height / 2;
      const chosen = [];
      for (const wanted of ['\u0110\u00fang', 'Sai']) {
        const hits = [];
        for (const e of scopeNodes) {
          const label = clean(e.innerText || e.textContent || e.getAttribute('aria-label') || e.value || '');
          if (label.toLowerCase() !== wanted.toLowerCase()) continue;
          const r = e.getBoundingClientRect();
          if (Math.abs(r.top + r.height / 2 - centerY) <= 24) hits.push({ el: e, dy: Math.abs(r.top + r.height / 2 - centerY) });
        }
        hits.sort((a, b) => a.dy - b.dy);
        if (hits.some(h => isSelected(h.el))) chosen.push(wanted);
      }
      rowStates.push({ key, selected: chosen.length === 1, choices: chosen });
    }
    const allRowsSelected = rowStates.length === 4 && rowStates.every(row => row.selected);
    return {
      found: explicit || allRowsSelected,
      reason: explicit ? 'ANSWER_TEXT' : allRowsSelected ? 'TRUEFALSE_ALL_ROWS_SELECTED' : 'TRUEFALSE_SELECTIONS_ARE_IN_PROGRESS',
      tfRows: rowStates, containerText: text.slice(0, 3000),
    };
  }
  return {
    found: explicit || selected || cssSelected || filled,
    reason: explicit ? 'ANSWER_TEXT' : (selected || cssSelected) ? 'ANSWER_SELECTED' : filled ? 'ANSWER_FIELD_FILLED' : 'UNANSWERED',
    containerText: text.slice(0, 3000),
  };
})()"""
