/* White-label distribution — single page dashboard (vanilla JS, no external libraries) */
if (IS_ADMIN) window.__dspAdmin = true;
const S = { me: null, ref: null, popts: null };
localStorage.removeItem('dsp_token'); // older builds kept a token here; sessions now live in an HttpOnly cookie
const cookie = n => (document.cookie.split('; ').find(c => c.startsWith(n + '=')) || '').slice(n.length + 1);
/* no inline handlers (strict CSP): broken images hide, delegated buttons */
/* one set of page-wide listeners: the admin bundle (loaded after the public one) takes over cleanly */
if (window.__dspOff) window.__dspOff();
const __dspL = [];
const onG = (t, ev, fn, o) => { t.addEventListener(ev, fn, o); __dspL.push(() => t.removeEventListener(ev, fn, o)); };
window.__dspOff = () => __dspL.splice(0).forEach(f => f());
onG(document, 'error', e => { if (e.target && e.target.tagName === 'IMG') e.target.style.visibility = 'hidden'; }, true);
onG(document, 'click', e => {
  const bk = e.target.closest('[data-back]');
  if (bk) { e.preventDefault(); if (NAV_COUNT > 1) history.back(); else location.hash = '#/' + bk.dataset.back; return; }
  const g = e.target.closest('[data-close-goto]');
  if (g) { const m = g.closest('.modal-bg'); if (m) m.remove(); location.hash = g.dataset.closeGoto; }
  const rs = e.target.closest('[data-resend]');
  if (rs) api('/api/tickets/' + rs.dataset.resend + '/resend', { method: 'POST' }).then(r => toast('Delivery: ' + r.delivery)).catch(er => toast(er.message));
});
const $ = (s, el = document) => el.querySelector(s);
/* ---------- white-label brand (company name, logo, colours come from the server) ---------- */
function brandMeta() { try { return JSON.parse(document.querySelector('meta[name="dsp-brand"]').content); } catch (e) { return { name: 'Music Distribution', initials: 'MD', logo_url: '', tagline: '' }; } }
const BR = () => (S.ref && S.ref.brand) || S.brand || (S.brand = brandMeta());
const BN = () => esc(BR().name);
const logoHTML = (px) => { const b = BR(), st = px ? `width:${px}px;height:${px}px;font-size:${Math.round(px / 2.8)}px` : ''; return b.logo_url ? `<div class="logo has-img" style="${st}" data-noi18n><img src="${esc(b.logo_url)}" alt="${esc(b.name)}"></div>` : `<div class="logo" style="${st}" data-noi18n>${esc(b.initials || 'MD')}</div>`; };
/* ---------- languages: UI text is English in the code; static/locales/<code>.json holds each translation ---------- */
const I18N = { code: 'en', rtl: false, m: {}, pats: [], orig: new WeakMap(), done: new WeakMap() };
const I18N_ATTRS = ['placeholder', 'title', 'aria-label'];
function trText(s) {
  if (I18N.code === 'en' || !s) return s;
  const k = s.replace(/\s+/g, ' ').trim();
  if (!k || k.length > 600 || !/[A-Za-z]/.test(k)) return s;
  let v = I18N.m[k];
  if (v == null) for (const p of I18N.pats) { if (!k.includes(p.lit)) continue; const mm = k.match(p.re); if (mm) { v = p.out.replace(/\{(\d)\}/g, (_, n) => mm[+n + 1] ?? ''); break; } }
  if (v == null) return s;
  const lead = s.match(/^\s*/)[0], tail = s.match(/\s*$/)[0];
  return lead + v + tail;
}
function trTree(root) {
  if (I18N.code === 'en' || !root) return;
  const skip = el => el && el.closest && el.closest('script,style,textarea,code,pre,[data-noi18n],[contenteditable="true"]');
  if (root.nodeType === 3) { trTextNode(root); return; }
  if (root.nodeType !== 1 || skip(root)) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: n => skip(n.parentElement) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  let n; while ((n = w.nextNode())) trTextNode(n);
  const els = [root, ...root.querySelectorAll('[placeholder],[title],[aria-label],input[type=button],input[type=submit]')];
  for (const el of els) { if (skip(el)) continue; for (const a of I18N_ATTRS) { const v = el.getAttribute(a); if (v && el.dataset['i18n' + a.replace('-', '')] !== v) { const o = trText(v); if (o !== v) { el.setAttribute(a, o); el.dataset['i18n' + a.replace('-', '')] = o; } } } }
}
function trTextNode(n) {
  const v = n.nodeValue; if (I18N.done.get(n) === v) return;
  const o = trText(v); if (o !== v) { I18N.orig.set(n, v); n.nodeValue = o; } I18N.done.set(n, n.nodeValue);
}
let _i18nObs = null;
async function setLanguage(code) {
  code = code || 'en';
  if (code === I18N.code && (code === 'en' || Object.keys(I18N.m).length)) { document.documentElement.lang = code; document.documentElement.dir = I18N.rtl ? 'rtl' : 'ltr'; return; }
  let b = { code: 'en', rtl: false, messages: {} };
  if (code !== 'en') { try { b = await fetch('/api/i18n/' + encodeURIComponent(code), { credentials: 'same-origin' }).then(r => r.json()); } catch (e) { } }
  I18N.code = b.code || 'en'; I18N.rtl = !!b.rtl; I18N.m = b.messages || {};
  I18N.pats = Object.keys(I18N.m).filter(k => /\{\d\}/.test(k)).map(k => {
    const parts = k.split(/\{\d\}/); const lit = parts.reduce((a, x) => x.length > a.length ? x : a, '');
    return { lit, out: I18N.m[k], re: new RegExp('^' + k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\{\d\\\}/g, '(.+?)') + '$', 's') };
  }).sort((a, b) => b.lit.length - a.lit.length);
  document.documentElement.lang = I18N.code; document.documentElement.dir = I18N.rtl ? 'rtl' : 'ltr';
  try { _dn = new Intl.DisplayNames([I18N.code, 'en'], { type: 'region' }); } catch (e) { }
  if (!_i18nObs && I18N.code !== 'en') {
    _i18nObs = new MutationObserver(ms => { for (const m of ms) { if (m.type === 'characterData') trTextNode(m.target); else if (m.type === 'attributes') trTree(m.target); else m.addedNodes.forEach(trTree); } });
    __dspL.push(() => _i18nObs && _i18nObs.disconnect());
    _i18nObs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: I18N_ATTRS });
  }
  trTree(document.body);
}
const _confirm = window.confirm.bind(window), _prompt = window.prompt.bind(window);
window.confirm = m => _confirm(trText(m)); window.prompt = (m, d) => _prompt(trText(m), d);
const userLang = () => (S.me && S.me.language) || localStorage.getItem('dsp_lang') || BR().default_language || 'en';
/* ---------- phone + desktop: keyboard, Back button/gesture, overlays ----------
   Every screen change, open window (modal), the side menu and each upload step get their own history entry,
   so the phone Back button / swipe-back and the browser Back arrow always step back one level.
   Esc closes the open window or menu. Enter moves to the next field or presses the window's main button. */
const NOW_I = () => Date.now() + Math.random() / 10;
let CUR_I = 0, NAV_COUNT = 0;
function stampHistory() { const st = history.state; if (!st || st.i == null) history.replaceState(Object.assign({}, st || {}, { i: NOW_I() }), ''); CUR_I = history.state.i; }
function pushHistory(extra, url) { history.pushState(Object.assign({ i: NOW_I() }, extra || {}), '', url == null ? location.href : url); CUR_I = history.state.i; }
const openModals = () => [...document.querySelectorAll('.modal-bg')];
const drawerOpen = () => { const a = document.querySelector('.app'); return !!(a && a.classList.contains('nav-open')); };
function openDrawer() { const a = document.querySelector('.app'); if (!a || drawerOpen()) return; a.classList.add('nav-open'); pushHistory({ d: 1 }); const f = document.querySelector('#side a'); if (f && matchMedia('(hover: hover)').matches) f.focus({ preventScroll: true }); }
function closeDrawer(fromHistory) { const a = document.querySelector('.app'); if (!a || !drawerOpen()) return; a.classList.remove('nav-open'); if (!fromHistory) setTimeout(() => { if (history.state && history.state.d) history.back(); }, 0); }
onG(window, 'popstate', e => {
  const st = e.state || {}, back = (st.i || 0) < CUR_I, ms = openModals(), top = ms[ms.length - 1];
  if (top && st.m !== top.dataset.mid) { top._close(true); CUR_I = st.i || CUR_I; return; }
  if (drawerOpen() && !st.d) { closeDrawer(true); CUR_I = st.i || CUR_I; return; }
  const stale = (st.m && !ms.some(x => x.dataset.mid === st.m)) || (st.d && !drawerOpen());
  CUR_I = st.i || NOW_I();
  if (stale) { if (back) history.back(); else history.forward(); }
});
const FOCUSABLE = 'a[href],button:not([disabled]),input:not([type=hidden]):not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
const visible = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
onG(document, 'keydown', e => {
  if (e.isComposing || e.keyCode === 229) return;            // phone keyboards (IME) – never interfere
  const ms = openModals(), top = ms[ms.length - 1];
  if (e.key === 'Escape') {
    if (top) { e.preventDefault(); top.remove(); } else if (drawerOpen()) { e.preventDefault(); closeDrawer(); }
    return;
  }
  if (e.key === 'Tab' && top) {                               // keep keyboard focus inside the open window
    const f = [...top.querySelectorAll(FOCUSABLE)].filter(visible); if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (!top.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    return;
  }
  if (e.key !== 'Enter' || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
  const t = e.target;
  if (!t || t.tagName !== 'INPUT' || /^(checkbox|radio|file|button|submit|reset|range|color)$/.test(t.type)) return;
  if (t.dataset.enter) { const b = document.querySelector(t.dataset.enter); if (b) { e.preventDefault(); b.click(); } return; }
  if (t.id === 'q' || t.id === 'cq') { e.preventDefault(); if (!matchMedia('(hover: hover)').matches) t.blur(); return; }
  const scope = t.closest('.modal') || t.closest('.card') || t.closest('#main') || document;
  const fields = [...scope.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=date]):not([type=time]):not([disabled]):not([readonly]),textarea:not([disabled])')].filter(visible);
  const i = fields.indexOf(t);
  if (i >= 0 && i < fields.length - 1) { e.preventDefault(); fields[i + 1].focus(); return; }
  const m = t.closest('.modal');
  if (m) { const b = m.querySelector('.btn.pri:not([disabled])'); if (b) { e.preventDefault(); b.click(); } }
});
/* show/hide password ("eye") button on every password box */
const EYE_ON = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-7 0-11-7-11-7a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 7 11 7a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
function addEye(el) {
  if (el.parentNode && el.parentNode.classList && el.parentNode.classList.contains('pwwrap')) return;
  const w = document.createElement('span'); w.className = 'pwwrap';
  el.parentNode.insertBefore(w, el); w.appendChild(el);
  const b = document.createElement('button'); b.type = 'button'; b.className = 'pweye'; b.tabIndex = -1;
  b.setAttribute('aria-label', 'Show password'); b.title = 'Show password'; b.innerHTML = EYE_ON;
  const flip = e => { e.preventDefault(); e.stopPropagation(); const show = el.type === 'password'; const pos = el.selectionStart;
    el.type = show ? 'text' : 'password'; b.innerHTML = show ? EYE_OFF : EYE_ON; const t = show ? 'Hide password' : 'Show password';
    b.setAttribute('aria-label', t); b.title = t; b.setAttribute('aria-pressed', show ? 'true' : 'false');
    const put = () => { try { el.focus({ preventScroll: true }); const q = (pos == null || pos === 0 && el.value) ? el.value.length : pos; el.setSelectionRange(q, q); } catch (x) { } }; put(); setTimeout(put, 0); setTimeout(put, 60); requestAnimationFrame(put);
    el._eyeFix = el.value.length; };
  el.addEventListener('keydown', () => { if (el._eyeFix != null) { const q = Math.min(el._eyeFix, el.value.length); if (el.selectionStart === 0 && el.selectionEnd === 0 && q) { try { el.setSelectionRange(q, q); } catch (x) { } } el._eyeFix = null; } }, true);
  el.addEventListener('pointerdown', () => { el._eyeFix = null; });
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('pointerdown', e => e.preventDefault());
  b.addEventListener('click', flip);
  w.appendChild(b);
}
/* phone keyboards: right keyboard type, right Enter key label, no auto-capitalised emails */
function enhanceInputs(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll('input,textarea').forEach(el => {
    if (el.dataset.kb) return; el.dataset.kb = '1';
    const ty = (el.getAttribute('type') || 'text').toLowerCase();
    if (ty === 'email') { el.setAttribute('autocapitalize', 'off'); el.setAttribute('spellcheck', 'false'); if (!el.hasAttribute('inputmode')) el.setAttribute('inputmode', 'email'); }
    if (ty === 'number' && !el.hasAttribute('inputmode')) el.setAttribute('inputmode', (el.getAttribute('step') || '').includes('.') ? 'decimal' : 'numeric');
    if (ty === 'password') { el.setAttribute('autocapitalize', 'off'); el.setAttribute('spellcheck', 'false'); addEye(el); }
    if ((el.getAttribute('placeholder') || '').startsWith('https://') && !el.hasAttribute('inputmode')) { el.setAttribute('inputmode', 'url'); el.setAttribute('autocapitalize', 'off'); el.setAttribute('spellcheck', 'false'); }
    if (el.tagName === 'INPUT' && !el.hasAttribute('enterkeyhint')) el.setAttribute('enterkeyhint', (el.id === 'q' || el.id === 'cq' || el.dataset.sq) ? 'search' : 'next');
  });
}
{ const mo = new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => { if (n.nodeType === 1) enhanceInputs(n); }))); mo.observe(document.documentElement, { childList: true, subtree: true }); __dspL.push(() => mo.disconnect()); }
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = c => '$' + ((c || 0) / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = n => (n || 0).toLocaleString('en-US');
const short = n => n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'K' : String(n || 0);
const lum = h => { const n = parseInt(String(h).slice(1), 16); return 0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255); };
const initials = n => n.replace(/[^A-Za-z0-9 ]/g, '').split(' ').filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
const flag = c => /^[A-Z]{2}$/.test(c) ? String.fromCodePoint(...[...c].map(ch => 0x1F1E6 + ch.charCodeAt(0) - 65)) : '';
var _dn = null; try { _dn = new Intl.DisplayNames(['en'], { type: 'region' }); } catch (e) { }
const countryName = c => { try { return (_dn && _dn.of(c)) || c; } catch (e) { return c; } };
const yesNo = (k, v) => `<div class="yn"><button data-yn="${k}" data-v="1" class="${v ? 'on' : ''}">Yes</button><button data-yn="${k}" data-v="0" class="${!v ? 'on' : ''}">No</button></div>`;
/* IS_ADMIN is a build-time constant: tools/build_ui.sh makes one bundle per role, so artist accounts never download admin code. */
const FRIENDLY = { draft: 'Draft', in_review: 'In review', needs_documentation: 'Action needed', review_accepted: 'Approved', exported: 'Sent to stores', live: 'Live', edited: 'Update in review', takedown_pending: 'Takedown requested', taken_down: 'Taken down', rejected: 'Changes needed', open: 'Received', sent: 'With stores team', in_progress: 'In progress', resolved: 'Resolved', requested: 'Requested', approved: 'Approved', paid: 'Paid', submitted: 'Submitted', sent_to_distributor: 'Sent to editors', pitched: 'Pitched', playlisted: 'Playlisted', not_selected: 'Not selected', withdrawn: 'Withdrawn' };
const pill = s => `<span class="pill s-${esc(s)}">${esc(FRIENDLY[s] || String(s || '').replace(/_/g, ' '))}</span>`;
/* plain-language release tracker (both dashboards) */
const TRACK_STEPS = [['draft', 'Draft'], ['in_review', 'In review'], ['review_accepted', 'Approved'], ['exported', 'Sent to stores'], ['live', 'Live']];
function tracker(status, history = []) {
  const idx = { draft: 0, in_review: 1, needs_documentation: 1, rejected: 1, edited: 1, review_accepted: 2, exported: 3, live: 4, takedown_pending: 4, taken_down: 4 }[status] ?? 0;
  const when = st => { const h = [...history].reverse().find(x => x.status === st); return h ? fmtDate(h.at) : ''; };
  const warn = { needs_documentation: 'Action needed — check the note and update the release', rejected: 'Changes needed — edit and submit again', takedown_pending: 'Takedown requested', taken_down: 'Removed from stores', edited: 'Your update is in review' }[status];
  return `<div class="tracker">${TRACK_STEPS.map(([k, n], i) => `<div class="tk ${i < idx ? 'done' : i === idx ? 'now' : ''}"><i>${i < idx ? '&#10003;' : i + 1}</i><b>${n}</b><small>${esc(when(k))}</small></div>`).join('')}</div>${warn ? `<div class="warnbox small" style="margin-top:10px">${esc(warn)}</div>` : ''}`;
}
const cover = id => `<img class="cov" src="/api/releases/${id}/cover" alt="">`;
const theme = (/[?&]theme=light/.test(location.hash) && 'light') || localStorage.getItem('dsp_theme') || 'dark';
document.documentElement.dataset.theme = theme;

const ICONS = {
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/>',
  qr: '<path d="M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h-3zM18 18h3v3h-3zM14 20h2M20 14h1"/>',
  ext: '<path d="M14 3h7v7M10 14L21 3M21 14v7H3V3h7"/>',
  more: '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
  dash: '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z"/>',
  disc: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
  wallet: '<rect x="2" y="6" width="20" height="14" rx="3"/><path d="M16 13h2M2 10h20"/>',
  users: '<circle cx="9" cy="8" r="4"/><path d="M2 21c0-4 3-7 7-7s7 3 7 7M17 3a4 4 0 010 8M22 21c0-3-2-5-4-6"/>',
  star: '<path d="M12 2l3 7h7l-5.5 4.5L18 21l-6-4-6 4 1.5-7.5L2 9h7z"/>',
  shield: '<path d="M12 2l8 4v6c0 5-3.5 9-8 10-4.5-1-8-5-8-10V6z"/><path d="M9 12l2 2 4-4"/>',
  link: '<path d="M10 13a5 5 0 007 0l3-3a5 5 0 00-7-7l-1 1"/><path d="M14 11a5 5 0 00-7 0l-3 3a5 5 0 007 7l1-1"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  repeat: '<path d="M17 1l4 4-4 4"/><path d="M3 11V9a4 4 0 014-4h14M7 23l-4-4 4-4"/><path d="M21 13v2a4 4 0 01-4 4H3"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  ticket: '<path d="M3 7a2 2 0 012-2h14a2 2 0 012 2v3a2 2 0 000 4v3a2 2 0 01-2 2H5a2 2 0 01-2-2v-3a2 2 0 000-4z"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0014 0M12 17v5"/>',
  plug: '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 01-12 0zM12 18v4"/>',
  send: '<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',
  bell: '<path d="M18 8a6 6 0 10-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 01-3.4 0"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  out: '<path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"/>',
  tag: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 01-2.8 0L3 13V3h10l7.6 7.6a2 2 0 010 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
  coin: '<circle cx="12" cy="12" r="9"/><path d="M15 9.5c-.5-1-1.6-1.5-3-1.5-1.7 0-3 .9-3 2s1 1.7 3 2 3 .9 3 2-1.3 2-3 2c-1.4 0-2.5-.5-3-1.5M12 6v12"/>',
};
const ic = (n, c = 'currentColor') => `<svg viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[n] || ''}</svg>`;
const PLAT = {
  spotify: { n: 'Spotify', c: '#1DB954', l: 'S' }, apple_music: { n: 'Apple Music', c: '#fa2d48', l: '' },
  youtube: { n: 'YouTube', c: '#ff0033', l: '▶' }, audiomack: { n: 'Audiomack', c: '#ffa200', l: 'A' },
};

async function api(path, opts = {}) {
  const headers = opts.headers || {};
  const method = (opts.method || 'GET').toUpperCase();
  if (method !== 'GET') headers['X-CSRF-Token'] = decodeURIComponent(cookie('dsp_csrf'));
  if (opts.json !== undefined) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, { ...opts, headers, credentials: 'same-origin' });
  if (r.status === 401 && path !== '/api/auth/login') { S.me = null; renderLogin(); throw new Error('Signed out'); }
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) {
    const d = data && data.detail;
    const msg = d && d.errors ? d.errors : Array.isArray(d) ? d.map(e => (e.loc || []).slice(-1)[0] + ': ' + e.msg) : [typeof d === 'string' ? d : 'Request failed'];
    const e = new Error(msg.join('\n')); e.list = msg; throw e;
  }
  return data;
}
function searchBox(ph) { return `<input id="q" class="search" type="search" placeholder="${ph}" aria-label="Search">`; }
function wireSearch() { const q = $('#q'); if (!q) return; q.oninput = () => { const v = q.value.trim().toLowerCase(); document.querySelectorAll('#main table.tbl tr').forEach((tr, i) => { if (tr.querySelector('th')) return; tr.style.display = !v || tr.textContent.toLowerCase().includes(v) ? '' : 'none'; }); }; }
function toast(m) { const t = document.createElement('div'); t.className = 'toast'; t.textContent = m; document.body.appendChild(t); setTimeout(() => t.remove(), 3200); }
function errBox(e) { return `<div class="err">${(e.list || [e.message]).map(esc).join('<br>')}</div>`; }
function logout() { api('/api/auth/logout', { method: 'POST' }).catch(() => { }).finally(() => { S.me = null; location.hash = '#/dashboard'; location.reload(); }); }

/* ---------------- charts (SVG, animated) ---------------- */
function areaChart(points, key, { h = 220, color1 = '#7c5cff', color2 = '#ff4fa3', fmt = short } = {}) {
  if (!points.length) return '<p class="muted">No data yet</p>';
  const W = 700, H = h + 40, pad = 30, vals = points.map(p => p[key] || 0), max = Math.max(...vals, 1);
  const x = i => pad + (i * (W - pad * 2)) / Math.max(points.length - 1, 1), y = v => H - pad - (v / max) * (H - pad * 2);
  const d = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const id = 'g' + Math.random().toString(36).slice(2, 7);
  const grid = [0, .25, .5, .75, 1].map(f => `<line x1="${pad}" x2="${W - pad}" y1="${y(max * f)}" y2="${y(max * f)}" stroke="currentColor" opacity=".08"/><text x="0" y="${y(max * f) + 4}" font-size="10" fill="currentColor" opacity=".5">${fmt(max * f)}</text>`).join('');
  const labels = points.map((p, i) => i % Math.ceil(points.length / 6) ? '' : `<text x="${x(i)}" y="${H - 6}" font-size="10" fill="currentColor" opacity=".5" text-anchor="middle">${esc((p.date || p.month || '').slice(5) || p.month)}</text>`).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${color1}" stop-opacity=".55"/><stop offset="1" stop-color="${color2}" stop-opacity="0"/></linearGradient>
  <linearGradient id="${id}s" x1="0" x2="1"><stop offset="0" stop-color="${color1}"/><stop offset="1" stop-color="${color2}"/></linearGradient>
  <filter id="${id}f"><feDropShadow dx="0" dy="8" stdDeviation="6" flood-color="${color1}" flood-opacity=".55"/></filter></defs>${grid}
  <path d="${d} L${x(vals.length - 1)},${H - pad} L${pad},${H - pad}Z" fill="url(#${id})" style="animation:pop 1s ease"/>
  <path class="draw" d="${d}" fill="none" stroke="url(#${id}s)" stroke-width="3.2" filter="url(#${id}f)"/>${labels}</svg>`;
}
function barChart(items, key, labelKey, { h = 220, fmt = money } = {}) {
  if (!items.length) return '<p class="muted">No data yet</p>';
  const W = 700, H = h + 40, pad = 30, max = Math.max(...items.map(i => i[key] || 0), 1), bw = (W - pad * 2) / items.length;
  const id = 'b' + Math.random().toString(36).slice(2, 7);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#ff4fa3"/><stop offset="1" stop-color="#7c5cff"/></linearGradient>
  <linearGradient id="${id}t" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity=".5"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient></defs>` +
    items.map((it, i) => {
      const v = it[key] || 0, bh = (v / max) * (H - pad * 2), xx = pad + i * bw + bw * .18, ww = bw * .64, yy = H - pad - bh;
      return `<g class="bar" style="animation-delay:${i * 60}ms"><rect x="${xx + 6}" y="${yy - 6}" width="${ww}" height="${bh}" rx="7" fill="#000" opacity=".25"/>
      <rect x="${xx}" y="${yy}" width="${ww}" height="${bh}" rx="7" fill="url(#${id})"/><rect x="${xx}" y="${yy}" width="${ww}" height="${Math.min(bh, 26)}" rx="7" fill="url(#${id}t)"/></g>
      <text x="${xx + ww / 2}" y="${yy - 8}" font-size="10.5" text-anchor="middle" fill="currentColor" opacity=".75">${fmt(v)}</text>
      <text x="${xx + ww / 2}" y="${H - 8}" font-size="10.5" text-anchor="middle" fill="currentColor" opacity=".55">${esc(String(it[labelKey]).slice(0, 10))}</text>`;
    }).join('') + '</svg>';
}
const DONUT_COLORS = ['#7c5cff', '#ff4fa3', '#22d3ee', '#ffb35c', '#22c55e', '#f43f5e', '#a3e635'];
function donut(items, key, labelKey) {
  const total = items.reduce((a, i) => a + (i[key] || 0), 0) || 1; let acc = 0;
  const R = 70, C = 2 * Math.PI * R;
  const arcs = items.map((it, i) => { const f = (it[key] || 0) / total, s = `<circle r="${R}" cx="100" cy="100" fill="none" stroke="${DONUT_COLORS[i % 7]}" stroke-width="26" stroke-dasharray="${f * C} ${C}" stroke-dashoffset="${-acc * C}" transform="rotate(-90 100 100)" style="filter:drop-shadow(0 6px 8px rgba(0,0,0,.35))"/>`; acc += f; return s; }).join('');
  const leg = items.map((it, i) => `<div><i style="background:${DONUT_COLORS[i % 7]}"></i>${esc(it[labelKey])}<span>${Math.round((it[key] || 0) / total * 100)}%</span></div>`).join('');
  return `<div style="display:grid;grid-template-columns:170px 1fr;gap:16px;align-items:center"><svg viewBox="0 0 200 200" style="width:170px;transform:perspective(400px) rotateX(22deg);animation:pop .8s">${arcs}<text x="100" y="96" text-anchor="middle" font-size="22" font-weight="800" fill="currentColor">${short(total)}</text><text x="100" y="116" text-anchor="middle" font-size="10" fill="currentColor" opacity=".55">streams</text></svg><div class="legend">${leg}</div></div>`;
}
function tilt(root = document) {
  if (!matchMedia('(hover: hover) and (pointer: fine)').matches) return;
  root.querySelectorAll('.tilt').forEach(c => {
    c.onmousemove = e => { const r = c.getBoundingClientRect(), px = (e.clientX - r.left) / r.width - .5, py = (e.clientY - r.top) / r.height - .5; c.style.transform = `perspective(900px) rotateX(${(-py * 6).toFixed(2)}deg) rotateY(${(px * 8).toFixed(2)}deg) translateY(-3px)`; };
    c.onmouseleave = () => { c.style.transform = ''; };
  });
}
function kpi(label, value, icon, grad, delta) {
  return `<div class="card kpi tilt"><div class="glow" style="background:${grad}"></div>${delta ? `<span class="delta">${delta}</span>` : ''}<div class="ic" style="background:${grad};color:${grad.match(/#\w+/)[0]}">${ic(icon, '#fff')}</div><div class="v">${value}</div><div class="l">${label}</div></div>`;
}

/* ---------------- layout + router ---------------- */
const NAV_ADMIN = [
  ['Main', [['dashboard', 'Dashboard', 'dash'], ['inbox', 'Inbox', 'bell', 'inbox'], ['releases', 'Releases', 'disc', 'in_review'], ['new', 'New Release', 'plus'], ['labels', 'Labels', 'tag'], ['catalog', 'Catalog', 'list'], ['analytics', 'Analytics', 'chart']]],
  ['Money', [['earnings', 'Earnings', 'coin'], ['accounting', 'Accounting & Splits', 'wallet'], ['withdrawals', 'Payout Requests', 'send', 'withdraw_requests'], ['payouts', 'Payouts', 'check', 'unpaid_users'], ['statements', 'Statements', 'list']]],
  ['Team', [['users', 'Artist Accounts', 'users'], ['artists', 'Artist Profiles', 'mic']]],
  ['Tools', [['services', 'Services', 'star', 'tickets_open'], ['tickets', 'Tickets', 'ticket'], ['pitching', 'Playlist Pitching', 'music'], ['links', 'Smart Links', 'share'], ['integrations', 'API & Keys', 'plug'], ['settings', 'Settings', 'gear']]],
];
const NAV_USER = [
  ['My Music', [['dashboard', 'Home', 'dash'], ['inbox', 'Inbox', 'bell', 'inbox'], ['releases', 'My Releases', 'disc'], ['new', 'Upload Music', 'plus'], ['labels', 'My Labels', 'tag'], ['catalog', 'My Catalog', 'list'], ['links', 'Smart Links', 'share'], ['analytics', 'Analytics', 'chart']]],
  ['My Money', [['accounting', 'My Earnings', 'coin'], ['wallet', 'Payout / Withdraw', 'wallet'], ['statements', 'Statements', 'list'], ['payouts', 'Payment History', 'check']]],
  ['Help & Tools', [['services', 'Services', 'star'], ['pitching', 'Playlist Pitching', 'music'], ['tickets', 'My Tickets', 'ticket', 'tickets_open'], ['artists', 'My Artists', 'mic'], ['settings', 'Settings', 'gear']]],
];
const MOBILE_TABS = IS_ADMIN ? [] : [['dashboard', 'Home', 'dash'], ['releases', 'Music', 'disc'], ['new', 'Upload', 'plus'], ['accounting', 'Earnings', 'coin']];
function shell(page, arg) {
  const navDef = IS_ADMIN ? NAV_ADMIN : NAV_USER;
  const nav = navDef.map(([sec, items]) => `<div class="nav-sec">${sec}</div><div class="nav">` +
    items.map(([id, n, i, badge]) => `<a href="#/${id}" class="${page === id ? 'on' : ''}">${ic(i)}<span>${n}</span>${badge && S.badges && S.badges[badge] ? `<em class="badge">${S.badges[badge]}</em>` : ''}</a>`).join('') + '</div>').join('');
  const title = (navDef.flatMap(x => x[1]).find(x => x[0] === page) || [0, IS_ADMIN ? 'Dashboard' : 'Home'])[1];
  const brand = IS_ADMIN
    ? `<div class="brand">${logoHTML()}<div><b>${BN()}</b><small>Admin Panel</small></div></div>`
    : `<div class="brand studio-brand">${logoHTML()}<div><b>${BN()}</b><small>Artist Studio</small></div></div>`;
  const tabs = MOBILE_TABS.map(([id, n, i]) => `<a href="#/${id}" class="${page === id ? 'on' : ''}">${ic(i)}<span>${n}</span></a>`).join('') + (IS_ADMIN ? '' : `<button id="more">${ic('list')}<span>More</span></button>`);
  $('#root').innerHTML = `<div class="app ${IS_ADMIN ? 'is-admin' : 'is-artist'}"><header class="mbar">${arg && page !== 'new' ? `<button class="hb" data-back="${esc(page)}" aria-label="Back"><span class="larr">&#8249;</span></button>` : `<button class="hb" id="hb" aria-label="Menu">${ic('list')}</button>`}<b>${esc(title)}</b><button class="avatar sm acct-btn" id="acctbtn" aria-label="Account menu" aria-haspopup="true" aria-expanded="false">${esc(initials(S.me.artist_name || S.me.name))}${S.badges && S.badges.inbox ? '<i class="dot-new" aria-hidden="true"></i>' : ''}</button>
  <div class="acct-menu" id="acctmenu" role="menu"><div class="acct-head"><b>${esc(S.me.artist_name || S.me.name)}</b><small class="ell">${esc(S.me.email)}</small></div>
  <a href="#/inbox" role="menuitem">${ic('bell')}<span>Inbox${S.badges && S.badges.inbox ? ` <em class="badge">${S.badges.inbox}</em>` : ''}</span></a><a href="#/settings" role="menuitem">${ic('gear')}<span>My account &amp; settings</span></a><button role="menuitem" data-theme-toggle>${ic('sun')}<span>Theme</span></button><button role="menuitem" data-signout>${ic('out')}<span>Sign out</span></button></div></header>
  <div class="scrim" id="scrim"></div><aside class="side" id="side">${brand}<nav class="side-scroll" aria-label="Main menu">${nav}</nav>
  <div class="me side-foot"><a class="me-row" href="#/settings" title="My account &amp; settings"><span class="avatar sm">${esc(initials(S.me.artist_name || S.me.name))}</span><span class="me-tx"><b class="ell">${esc(S.me.artist_name || S.me.name)}</b><small class="ell">${esc(S.me.email)}</small></span>${IS_ADMIN ? '<span class="role">Admin</span>' : ''}</a>
  <div class="me-acts"><button class="btn sm ghost" id="thm" data-theme-toggle>${ic('sun')}<span>Theme</span></button><button class="btn sm ghost" id="lo" data-signout>${ic('out')}<span>Sign out</span></button></div></div></aside>
  <main class="main" id="main"><div class="muted">Loading…</div></main>${IS_ADMIN ? '' : `<nav class="tabbar">${tabs}</nav>`}</div>`;
  document.documentElement.classList.toggle('artist', !IS_ADMIN);
  const app = $('.app'), toggle = () => drawerOpen() ? closeDrawer() : openDrawer();
  const hb = $('#hb'); if (hb) hb.onclick = toggle; $('#scrim').onclick = toggle; const mo = $('#more'); if (mo) mo.onclick = toggle;
  $('#side').addEventListener('click', e => { if (e.target.closest('a')) app.classList.remove('nav-open'); });
  const ab = $('#acctbtn'); if (ab) ab.onclick = e => { e.stopPropagation(); acctMenu(!$('#acctmenu').classList.contains('open')); };
}
function toggleTheme() { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t; localStorage.setItem('dsp_theme', t); }
function acctMenu(open) {
  const m = $('#acctmenu'), b = $('#acctbtn'); if (!m) return;
  m.classList.toggle('open', open); if (b) b.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (open) { const f = m.querySelector('a,button'); if (f && matchMedia('(hover: hover)').matches) f.focus({ preventScroll: true }); }
}
onG(document, 'click', e => {
  if (e.target.closest('[data-theme-toggle]')) { e.preventDefault(); toggleTheme(); acctMenu(false); return; }
  if (e.target.closest('[data-signout]')) { e.preventDefault(); acctMenu(false); logout(); return; }
  const m = $('#acctmenu'); if (m && m.classList.contains('open') && (!m.contains(e.target) || e.target.closest('a'))) acctMenu(false);
});
onG(document, 'keydown', e => { if (e.key === 'Escape') { const m = $('#acctmenu'); if (m && m.classList.contains('open')) { e.stopImmediatePropagation(); acctMenu(false); const b = $('#acctbtn'); if (b) b.focus(); } } }, true);
const avatar = () => `<a class="avatar" href="#/settings" title="${esc(S.me.name)}">${esc(initials(S.me.name))}</a>`;
const header = (t, sub, actions = '') => `<div class="top"><div><h1>${t}</h1><p>${sub}</p></div><div class="actions">${actions}${avatar()}</div></div>`;
const PAGES = {};
async function route() {
  stampHistory(); NAV_COUNT++;
  if (typeof W !== 'undefined' && W && document.querySelector('#main [data-tr]')) { try { collect(); } catch (e) { } }
  openModals().forEach(m => m._close ? m._close(true) : m.remove());
  const hash = location.hash.replace(/^#\/?/, '');
  const [path, qs] = hash.split('?');
  const params = new URLSearchParams(qs || '');
  if (params.get('t')) { // local screenshot helper; the server refuses this unless DSP_DEV_TOKEN_LINKS=1
    await fetch('/api/auth/adopt', { method: 'POST', headers: { Authorization: 'Bearer ' + params.get('t') } }).catch(() => { });
    params.delete('t'); const rest = params.toString();
    history.replaceState(null, '', location.pathname + '#/' + path + (rest ? '?' + rest : '')); S.me = null;
  }
  if (path === 'setup' || path === 'reset') { await setLanguage(userLang()); return renderSetup(params.get('token') || '', path); }
  if (path === 'forgot') { await setLanguage(userLang()); return renderForgot(); }
  if (!IS_ADMIN && window.__dspAdmin) return; // the admin bundle has taken over this page
  if (!S.me) { try { S.me = await api('/api/me'); } catch (e) { await setLanguage(userLang()); return renderLogin(); } }
  await setLanguage(userLang());
  if ((S.me.role === 'admin') !== IS_ADMIN) { // wrong bundle for this account: admins get the admin bundle, everyone else a fresh page
    if (IS_ADMIN) { location.reload(); return; }
    const sc = document.createElement('script'); sc.src = '/ui/admin.js'; sc.onerror = () => renderLogin(); document.body.appendChild(sc); return;
  }
  if (!S.ref) { try { S.ref = await api('/api/reference'); S.popts = await api('/api/pitches/options'); } catch (e) { return renderLogin(); } }
  try { S.badges = await api('/api/badges'); } catch (e) { S.badges = {}; }
  const [page, arg] = (path || 'dashboard').split('/');
  shell(page, arg);
  try { await (PAGES[page] || PAGES.dashboard)(arg, params); } catch (e) { $('#main').innerHTML = errBox(e); }
  if (arg && page !== 'new' && $('#main') && !$('#main .backlink')) $('#main').insertAdjacentHTML('afterbegin', `<button class="backlink" data-back="${esc(page)}"><span class="larr">&#8249;</span><span>Back</span></button>`);
  tilt();
}
onG(window, 'hashchange', route);

function pwStrength(v) {
  const rules = [[v.length >= 10, 'At least 10 characters'], [/[A-Za-z]/.test(v), 'A letter'], [/\d/.test(v), 'A number'], [/[^A-Za-z0-9]/.test(v) || v.length >= 14, 'A symbol (or 14+ characters)']];
  const score = rules.filter(r => r[0]).length;
  return `<div class="pwmeter s${score}"><i></i><i></i><i></i><i></i></div><ul class="pwrules small">${rules.map(r => `<li class="${r[0] ? 'ok' : ''}">${r[0] ? '✓' : '•'} ${r[1]}</li>`).join('')}</ul>`;
}
async function renderSetup(token, mode) {
  const reset = mode === 'reset';
  history.replaceState(null, '', location.pathname + '#/' + (reset ? 'reset' : 'setup')); // keep the one-time token out of the address bar / history
  let info = null, err = null;
  try { info = await api('/api/auth/setup/check', { method: 'POST', json: { token } }); } catch (e) { err = e; }
  $('#root').innerHTML = `<div class="login"><div class="card tilt">${logoHTML(56)}<h1>${reset ? 'Choose a new password' : 'Set your password'}</h1>
  ${err ? `${errBox(err)}<a class="btn pri" style="width:100%;justify-content:center" href="#/forgot">Request a new link</a><p class="center mt"><a href="#/dashboard">Back to sign in</a></p>` : `<p class="muted">${reset ? `Choose a new password for <b>${esc(info.email)}</b>. This link works once.` : `Welcome${info.name ? ', ' + esc(info.name) : ''}. Choose a password for <b>${esc(info.email)}</b>. This link works once.`}</p><div id="se"></div>
  <label class="f"><span>New password</span><input id="sp1" type="password" autocomplete="new-password"></label>
  <div id="spm">${pwStrength('')}</div>
  <label class="f"><span>Repeat password</span><input id="sp2" type="password" autocomplete="new-password" enterkeyhint="go" data-enter="#sgo"></label>
  ${reset ? '<p class="muted small">You will be signed out on every other device.</p>' : ''}
  <button class="btn pri" style="width:100%;justify-content:center" id="sgo">Save password &amp; sign in</button>`}</div></div>`;
  if (err) return;
  $('#sp1').addEventListener('input', () => { $('#spm').innerHTML = pwStrength($('#sp1').value); });
  $('#sgo').onclick = async () => {
    if ($('#sp1').value !== $('#sp2').value) { $('#se').innerHTML = errBox({ message: 'Passwords do not match' }); return; }
    try { await api('/api/auth/setup', { method: 'POST', json: { token, password: $('#sp1').value } }); S.me = null; token = ''; location.hash = '#/dashboard'; }
    catch (e) { $('#se').innerHTML = errBox(e); }
  };
}
function renderForgot() {
  $('#root').innerHTML = `<div class="login"><div class="card tilt">${logoHTML(56)}<h1>Forgot password?</h1>
  <p class="muted">Enter the email address of your account. We will email you a link to choose a new password.</p><div id="fe"></div>
  <label class="f"><span>Email</span><input id="fem" type="email" autocomplete="username" enterkeyhint="send" data-enter="#fgo"></label>
  <button class="btn pri" style="width:100%;justify-content:center" id="fgo">Send reset link</button>
  <p class="center mt"><a href="#/dashboard">Back to sign in</a></p></div></div>`;
  $('#fgo').onclick = async () => {
    const em = $('#fem').value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(em)) { $('#fe').innerHTML = errBox({ message: 'Enter a valid email address' }); return; }
    try { const r = await api('/api/auth/forgot', { method: 'POST', json: { email: em } }); $('#fe').innerHTML = `<div class="okbox">${esc(r.message)}</div>`; $('#fgo').disabled = true; }
    catch (e) { $('#fe').innerHTML = errBox(e); }
  };
}
function renderLogin() {
  $('#root').innerHTML = `<div class="login"><div class="card tilt">${logoHTML(56)}<h1>${BN()}</h1>
  <p class="muted">${BR().tagline ? esc(BR().tagline) + ' · ' : ''}Sign in to your dashboard</p><div id="le"></div>
  <label class="f"><span>Email</span><input id="em" type="email" autocomplete="username" enterkeyhint="next"></label>
  <label class="f"><span>Password</span><input id="pw" type="password" autocomplete="current-password" enterkeyhint="go"></label>
  <button class="btn pri" style="width:100%;justify-content:center" id="go">Sign in</button>
  <p class="center mt"><a href="#/forgot" id="fgl">Forgot password?</a></p></div></div>`;
  const go = async () => {
    try { const r = await api('/api/auth/login', { method: 'POST', json: { email: $('#em').value, password: $('#pw').value } }); S.me = null; route(); }
    catch (e) { $('#le').innerHTML = errBox(e); }
  };
  $('#go').onclick = go;
  $('#em').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); e.stopPropagation(); $('#pw').focus(); } });
  $('#pw').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); e.stopPropagation(); go(); } });
  tilt();
}

/* ---------------- dashboard ---------------- */
function kpiCard(label, value, sub, subCls, grad) {
  return `<div class="card kpi tilt"><div class="ic" style="background:${grad}"></div><div class="l">${label}</div><div class="v">${value}</div><div class="sub ${subCls}">${sub}</div></div>`;
}
const chg = (p, extra = '') => p === null || p === undefined ? `<span class="muted">${extra || 'new this month'}</span>` : `${p >= 0 ? '▲' : '▼'} ${Math.abs(p)}% this month${extra ? ' · ' + extra : ''}`;
function comboChart(months, barKey, lineKey, { barA = '#ff4fa3', barB = '#d63384', line = '#a78bfa', id = 'cb' } = {}) {
  if (!months.length) return '<p class="muted">No data yet</p>';
  const W = 760, H = 250, padL = 18, padB = 26, top = 18, n = months.length, slot = (W - padL * 2) / n, bw = Math.min(34, slot * .52);
  const maxB = Math.max(...months.map(m => m[barKey] || 0), 1), maxL = Math.max(...months.map(m => m[lineKey] || 0), 1);
  const yb = v => H - padB - (v / maxB) * (H - padB - top), yl = v => H - padB - (v / maxL) * (H - padB - top) * .92;
  const cx = i => padL + slot * i + slot / 2;
  const bars = months.map((m, i) => { const y = yb(m[barKey] || 0), h = H - padB - y; return `<g class="bar" style="animation-delay:${i * 50}ms"><rect x="${cx(i) - bw / 2 + 4}" y="${y + 4}" width="${bw}" height="${h}" rx="8" fill="#000" opacity=".28"/><rect x="${cx(i) - bw / 2}" y="${y}" width="${bw}" height="${h}" rx="8" fill="url(#${id}b)"/><rect x="${cx(i) - bw / 2}" y="${y}" width="${bw / 2.4}" height="${h}" rx="8" fill="#fff" opacity=".10"/><title>${esc(m.month)}: ${barKey.includes('cents') ? money(m[barKey]) : short(m[barKey])}</title></g>`; }).join('');
  const pts = months.map((m, i) => [cx(i), yl(m[lineKey] || 0)]);
  const path = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
  const area = path + ` L ${pts[n - 1][0]} ${H - padB} L ${pts[0][0]} ${H - padB} Z`;
  const labels = months.map((m, i) => `<text x="${cx(i)}" y="${H - 6}" text-anchor="middle" font-size="11" fill="currentColor" opacity=".5">${esc(monthShort(m.month))}</text>`).join('');
  return `<svg class="chart combo" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="${id}b" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${barA}"/><stop offset="1" stop-color="${barB}"/></linearGradient>
  <linearGradient id="${id}a" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${line}" stop-opacity=".45"/><stop offset="1" stop-color="${line}" stop-opacity="0"/></linearGradient></defs>
  <path d="${area}" fill="url(#${id}a)"/>${bars}<path class="draw" d="${path}" fill="none" stroke="${line}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="filter:drop-shadow(0 6px 10px rgba(124,92,255,.6))"/>${labels}</svg>`;
}
/* ---------- Revenue & streams with a date-range picker, value labels and tap/hover tooltip ---------- */
const SERIES_PRESETS = [['30d', 'Last 30 days'], ['3m', 'Last 3 months'], ['6m', 'Last 6 months'], ['12m', 'Last 12 months'], ['ytd', 'This year'], ['all', 'All time'], ['custom', 'Custom dates…']];
const moneyShort = c => { const v = (c || 0) / 100; return v >= 1e6 ? '$' + (v / 1e6).toFixed(1) + 'M' : v >= 1e4 ? '$' + (v / 1e3).toFixed(1) + 'K' : v >= 1000 ? '$' + (v / 1e3).toFixed(2) + 'K' : '$' + v.toFixed(v >= 100 ? 0 : 2); };
const niceMax = v => { if (v <= 0) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; };
const ptLabel = (k, unit, long) => { if (unit === 'day') { const d = new Date(k + 'T00:00:00'); return d.toLocaleDateString('en-GB', long ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' }); } const [y, mo] = k.split('-'); return monthShort(k) + (long || mo === '01' ? ' ' + y : ''); };
function seriesSvg(data, { barA, barB, line, id, revLabel }, narrow) {
  const P = data.points; if (!P.length) return '<p class="muted">No data yet</p>';
  const W = narrow ? 420 : 760, H = narrow ? 260 : 270, padL = narrow ? 44 : 52, padR = narrow ? 44 : 52, padB = 30, top = 26, n = P.length, slot = (W - padL - padR) / n, bw = Math.max(2, Math.min(34, slot * .58));
  const maxB = niceMax(Math.max(...P.map(p => p.revenue_cents || 0))), maxL = niceMax(Math.max(...P.map(p => p.streams || 0)));
  const ih = H - padB - top, yb = v => H - padB - (v / maxB) * ih, yl = v => H - padB - (v / maxL) * ih, cx = i => padL + slot * i + slot / 2;
  let grid = '';
  for (let g = 0; g <= 4; g++) { const y = H - padB - ih * g / 4; grid += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" stroke="currentColor" opacity=".10"/><text x="${padL - 6}" y="${y + 4}" text-anchor="end" font-size="11" fill="${barA}" font-weight="600">${moneyShort(maxB * g / 4)}</text><text x="${W - padR + 6}" y="${y + 4}" font-size="11" fill="${line}" font-weight="600">${short(Math.round(maxL * g / 4))}</text>`; }
  const showVals = n <= (narrow ? 7 : 14);
  const bars = P.map((p, i) => { const y = yb(p.revenue_cents || 0), h = Math.max(0, H - padB - y); return `<g class="bar" style="animation-delay:${Math.min(i, 30) * 30}ms"><rect x="${cx(i) - bw / 2}" y="${y}" width="${bw}" height="${h}" rx="${Math.min(8, bw / 3)}" fill="url(#${id}b)"/>${showVals && p.revenue_cents ? `<text class="vlab" x="${cx(i)}" y="${y - 6}" text-anchor="middle" font-size="10.5" font-weight="700" fill="currentColor">${moneyShort(p.revenue_cents)}</text>` : ''}</g>`; }).join('');
  const pts = P.map((p, i) => [cx(i), yl(p.streams || 0)]);
  const path = pts.map((q, i) => (i ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1)).join(' ');
  const dots = n <= 40 ? pts.map(q => `<circle cx="${q[0].toFixed(1)}" cy="${q[1].toFixed(1)}" r="3.5" fill="${line}" stroke="var(--panel-solid)" stroke-width="1.5"/>`).join('') : '';
  const lstep = Math.max(1, Math.ceil(n / (narrow ? (n > 20 ? 5 : 6) : (n > 20 ? 8 : 12))));
  const labels = P.map((p, i) => i % lstep && i !== n - 1 ? '' : `<text x="${cx(i)}" y="${H - 9}" text-anchor="middle" font-size="11" fill="currentColor" opacity=".6">${esc(ptLabel(p.key, data.unit))}</text>`).join('');
  const hits = P.map((p, i) => `<rect class="hit" data-i="${i}" x="${padL + slot * i}" y="${top}" width="${slot}" height="${ih}" fill="transparent"/>`).join('');
  return `<svg class="chart combo series-svg" viewBox="0 0 ${W} ${H}" data-w="${W}" role="img" aria-label="${esc(revLabel)} and streams chart"><defs><linearGradient id="${id}b" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${barA}"/><stop offset="1" stop-color="${barB}"/></linearGradient></defs>
  ${grid}${bars}<path class="draw" d="${path}" fill="none" stroke="${line}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>${dots}${labels}<line class="cur" x1="0" x2="0" y1="${top}" y2="${H - padB}" stroke="currentColor" opacity="0" stroke-dasharray="3 3"/>${hits}</svg>`;
}
function seriesCard({ title, revLabel = 'Revenue', barA = '#ff4fa3', barB = '#d63384', line = '#a78bfa', id = 'sr' }) {
  return `<div class="card tilt series-card" data-sid="${id}"><div class="series-head"><h3>${title}</h3><div class="series-ctl"><select class="sr-pre" aria-label="Period">${SERIES_PRESETS.map(([k, n]) => `<option value="${k}" ${k === '12m' ? 'selected' : ''}>${n}</option>`).join('')}</select></div></div>
    <div class="sr-custom" hidden><label class="f"><span>From</span><input type="date" class="sr-from"></label><label class="f"><span>To</span><input type="date" class="sr-to"></label><button class="btn pri sm sr-apply" type="button">Apply</button></div>
    <div class="sr-err"></div>
    <div class="sr-tot"><div><small>${esc(revLabel)}</small><b class="sr-rev" style="color:${barA}">—</b></div><div><small>Streams</small><b class="sr-str" style="color:${line}">—</b></div><div class="sr-per muted small"></div></div>
    <div class="sr-wrap"><div class="sr-chart"><div class="skel" style="height:220px"></div></div><div class="sr-tip" hidden></div></div>
    <div class="legend-row"><span><i style="background:${barA}"></i>${esc(revLabel)} (bars, left scale)</span><span><i style="background:${line}"></i>Streams (line, right scale)</span><span class="muted">Tap or hover a ${'bar'} to see exact numbers</span></div></div>`;
}
function mountSeries(card, opts) {
  if (!card) return;
  const pre = card.querySelector('.sr-pre'), cust = card.querySelector('.sr-custom'), f = card.querySelector('.sr-from'), t = card.querySelector('.sr-to');
  const tip = card.querySelector('.sr-tip'), box = card.querySelector('.sr-chart'), err = card.querySelector('.sr-err');
  let data = null, sel = -1;
  const today = new Date().toISOString().slice(0, 10); f.max = today; t.max = today;
  const showTip = i => {
    const svg = box.querySelector('svg'); if (!svg || !data || i < 0) { tip.hidden = true; sel = -1; svg && svg.querySelector('.cur').setAttribute('opacity', '0'); return; }
    sel = i; const p = data.points[i], r = svg.querySelector(`.hit[data-i="${i}"]`), x = +r.getAttribute('x') + +r.getAttribute('width') / 2;
    const cur = svg.querySelector('.cur'); cur.setAttribute('x1', x); cur.setAttribute('x2', x); cur.setAttribute('opacity', '.35');
    const partial = p.key === data.partial_key ? ' <em>(so far)</em>' : '';
    tip.innerHTML = `<b>${esc(ptLabel(p.key, data.unit, true))}${partial}</b><span><i style="background:${opts.barA}"></i>${esc(opts.revLabel)}: <b>${money(p.revenue_cents)}</b></span><span><i style="background:${opts.line}"></i>Streams: <b>${num(p.streams)}</b></span>`;
    tip.hidden = false;
    const wb = box.getBoundingClientRect(), sb = svg.getBoundingClientRect(), px = (x / +svg.dataset.w) * sb.width + (sb.left - wb.left);
    const tw = tip.offsetWidth; tip.style.left = Math.max(4, Math.min(wb.width - tw - 4, px - tw / 2)) + 'px';
  };
  const draw = () => { box.innerHTML = seriesSvg(data, opts, box.clientWidth < 560); tip.hidden = true; sel = -1;
    const svg = box.querySelector('svg'); if (!svg) return;
    let ptr = 'mouse';
    svg.addEventListener('pointerdown', e => { ptr = e.pointerType || 'mouse'; });
    svg.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse') return; const h = e.target.closest('.hit'); if (h) showTip(+h.dataset.i); });
    svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') showTip(-1); });
    svg.addEventListener('click', e => { const h = e.target.closest('.hit'); if (!h) return; const i = +h.dataset.i; showTip(ptr !== 'mouse' && i === sel ? -1 : i); });
  };
  const load = async (q) => {
    err.innerHTML = ''; card.classList.add('loading');
    try {
      data = await api('/api/dashboard/series?' + new URLSearchParams(q).toString());
      card.querySelector('.sr-rev').textContent = money(data.totals.revenue_cents);
      card.querySelector('.sr-str').textContent = num(data.totals.streams);
      card.querySelector('.sr-per').textContent = `${fmtDate(data.from)} – ${fmtDate(data.to)} · by ${data.unit}`;
      if (!f.value) f.value = data.from; if (!t.value) t.value = data.to;
      draw();
    } catch (e) { err.innerHTML = errBox(e); } finally { card.classList.remove('loading'); }
  };
  pre.onchange = () => { if (pre.value === 'custom') { cust.hidden = false; f.focus(); return; } cust.hidden = true; load({ range: pre.value }); };
  card.querySelector('.sr-apply').onclick = () => {
    if (!f.value || !t.value) { err.innerHTML = errBox({ message: 'Pick both a From and a To date' }); return; }
    if (f.value > t.value) { err.innerHTML = errBox({ message: 'From date must be before To date' }); return; }
    load({ range: 'custom', from: f.value, to: t.value });
  };
  [f, t].forEach(el => el.dataset.enter = `[data-sid="${opts.id}"] .sr-apply`);
  load({ range: '12m' });
}
const monthShort = m => { const [y, mo] = String(m).split('-'); return ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+mo - 1] || m; };
function donutCentered(items, key, labelKey) {
  const total = items.reduce((a, b) => a + (b[key] || 0), 0) || 1, R = 70, C = 2 * Math.PI * R; let acc = 0;
  const arcs = items.map((it, i) => { const f = (it[key] || 0) / total, s = `<circle r="${R}" cx="100" cy="100" fill="none" stroke="${DONUT_COLORS[i % 7]}" stroke-width="30" stroke-dasharray="${f * C} ${C}" stroke-dashoffset="${-acc * C}" transform="rotate(-90 100 100)"/>`; acc += f; return s; }).join('');
  const leg = items.map((it, i) => `<span><i style="background:${DONUT_COLORS[i % 7]}"></i>${esc(it[labelKey])} ${Math.round((it[key] || 0) / total * 100)}%</span>`).join('');
  return `<div class="donut-c"><svg viewBox="0 0 200 200" style="filter:drop-shadow(0 14px 18px rgba(0,0,0,.45))">${arcs}<text x="100" y="108" text-anchor="middle" font-size="24" font-weight="800" fill="currentColor">${short(total)}</text></svg><div class="legend-row">${leg}</div></div>`;
}
const svcTiles = (A) => `<div class="svc-grid">${[['claim_release', 'Claim Release', A ? 'auto ticket' : 'pick song'], ['oac_claim', 'OAC Claim', 'artist channel'], ['release_mapping', 'Release Mapping', 'fix profile'], ['reschedule', 'Reschedule', 'change date'], ['re_release', 'Re-release', 'send again'], ['greenlist', 'Greenlist', 'whitelist channel']].map(([k, n, d]) => `<a class="svc-tile" href="#/services?open=${k}"><b>${n}</b><small>${d}</small></a>`).join('')}</div>`;
const annCard = (list, canPost) => `<div class="card tilt ann"><h3>${IS_ADMIN ? 'Announcements to artists' : 'News from ' + BN() + ''} ${canPost ? '<button class="btn sm" id="annNew" style="float:right">+ Post</button>' : ''}</h3>${list.length ? list.slice(0, 4).map(a => `<div class="ann-row k-${esc(a.kind)}"><b>${esc(a.title)}</b>${a.body ? `<p>${esc(a.body)}</p>` : ''}<small>${esc(fmtDate(a.created_at))}${canPost ? ` · <a href="#" data-anndel="${a.id}">remove</a>` : ''}</small></div>`).join('') : `<p class="muted small">${IS_ADMIN ? 'Nothing posted yet. Post a note and every artist sees it on their home page.' : 'No news right now.'}</p>`}</div>`;
const ADMIN_SERIES = { title: 'Revenue &amp; Streams', revLabel: 'Revenue', barA: '#ff4fa3', barB: '#d63384', line: '#a78bfa', id: 'sra' };
const USER_SERIES = { title: 'My Earnings &amp; Streams', revLabel: 'Earnings', barA: '#14b8a6', barB: '#0f766e', line: '#a78bfa', id: 'sru' };
PAGES.dashboard = async () => {
  const [d, ann] = await Promise.all([api('/api/dashboard'), api('/api/announcements').catch(() => [])]);
  const g = ['linear-gradient(135deg,#5b8cff,#8b5cf6)', 'linear-gradient(135deg,#ff4f8b,#ff7a59)', 'linear-gradient(135deg,#ffb347,#ff8c1a)', 'linear-gradient(135deg,#34f5c5,#22d3ee)'];
  const first = esc(S.me.name.split(' ')[0]);
  if (IS_ADMIN) {
    const pend = await api('/api/admin/pending').catch(() => ({}));
    const kpis = [kpiCard('Total Revenue', money(d.revenue_cents), chg(d.revenue_change_pct), 'up', g[0]),
    kpiCard('Your Share', money(d.admin_cents), `avg ${d.avg_cut_pct}% cut`, 'up', g[1]),
    kpiCard('To Pay Artists', money(d.owed_cents), `${d.unpaid_users} artist${d.unpaid_users === 1 ? '' : 's'} unpaid`, 'warn', g[2]),
    kpiCard('Total Streams', short(d.streams), chg(d.streams_change_pct, `${d.users} artists · ${num(d.tracks)} songs`), 'up', g[3])];
    const todo = [['releases_in_review', 'Releases in review', '#/releases?status=in_review', 'disc'], ['payout_requests', 'Payout requests', '#/withdrawals', 'send'], ['tickets_open', 'Open service tickets', '#/tickets', 'ticket'], ['pitches_new', 'New playlist pitches', '#/pitching', 'music'], ['store_requests', 'Store review requests', '#/inbox', 'shield'], ['label_requests', 'New label requests', '#/labels', 'tag'], ['match_flags', 'Releases with a match', '#/releases?status=in_review', 'repeat'], ['releasing_7_days', 'Releasing in 7 days', '#/releases', 'chart'], ['artists_without_payout', 'Artists without payout details', '#/users', 'users']];
    const pendCard = `<div class="card pend"><h3>Needs your attention</h3><div class="pend-grid">${todo.map(([k, n, h, i]) => `<a class="pend-tile ${pend[k] ? 'hot' : ''}" href="${h}">${ic(i)}<b>${num(pend[k] || 0)}</b><span>${n}</span></a>`).join('')}</div></div>`;
    const row2 = `${seriesCard(ADMIN_SERIES)}
      <div class="card tilt"><h3>Streams by Store</h3>${donutCentered(d.stores.slice(0, 5), 'streams', 'name')}</div>`;
    const row3 = `<div class="card tilt"><h3>Artist Accounting <small>all time</small></h3><div class="scroll"><table class="tbl compact"><tr><th>Artist</th><th>Revenue</th><th>Your %</th><th>You keep</th><th>Pay artist</th><th>Status</th></tr>${d.top_users.map(u => `<tr><td>${esc(u.name.length > 14 ? u.name.split(' ')[0] : u.name)}</td><td>${money(u.gross_cents)}</td><td>${u.admin_cut_pct}%</td><td>${money(u.admin_cents)}</td><td>${money(u.user_cents)}</td><td>${u.balance_cents > 0 ? '<span class="pill s-unpaid">Unpaid</span>' : '<span class="pill s-paid">Paid</span>'}</td></tr>`).join('')}</table></div></div>
      <div class="card tilt"><h3>Recent Releases</h3><div class="scroll"><table class="tbl compact"><tr><th>Release</th><th>Artist</th><th>Status</th></tr>${d.recent.slice(0, 5).map(r => `<tr><td><a href="#/releases/${r.id}">${esc(r.title)}</a></td><td>${esc((r.owner_name || '').split(' ')[0])}</td><td>${pill(r.status)}</td></tr>`).join('')}</table></div></div>
      <div class="card tilt"><h3>Services</h3>${svcTiles(true)}</div>`;
    $('#main').innerHTML = header(`Welcome back, ${first}`, `Overall report of all artists · ${esc(d.period)}`, `<a class="btn pri pill-btn" href="#/new">+ New Release</a>`) +
      `<div class="grid"><div class="grid g4">${kpis.join('')}</div>${pendCard}<div class="grid g21">${row2}</div><div class="grid g3 dash3">${row3}</div>${annCard(ann, true)}</div>`;
    mountSeries(document.querySelector('[data-sid="sra"]'), ADMIN_SERIES);
    const an = $('#annNew'); if (an) an.onclick = () => {
      const m = modal(`<h2>Post an announcement</h2><p class="muted">Every artist sees it on their home page.</p><div id="ae"></div><label class="f"><span>Title</span><input id="at" maxlength="120"></label><label class="f"><span>Message</span><textarea id="ab" rows="4" maxlength="1000"></textarea></label><label class="f"><span>Type</span><select id="ak"><option value="info">Info</option><option value="important">Important</option><option value="success">Good news</option></select></label><div class="split"><button class="btn" id="ac">Cancel</button><button class="btn pri" id="aok">Post</button></div>`);
      $('#ac', m).onclick = () => m.remove();
      $('#aok', m).onclick = async () => { try { await api('/api/announcements', { method: 'POST', json: { title: $('#at', m).value, body: $('#ab', m).value, kind: $('#ak', m).value } }); m.remove(); toast('Posted'); route(); } catch (e) { $('#ae', m).innerHTML = errBox(e); } };
    };
    document.querySelectorAll('[data-anndel]').forEach(a => a.onclick = async e => { e.preventDefault(); if (!confirm('Remove this announcement?')) return; await api('/api/announcements/' + a.dataset.anndel, { method: 'DELETE' }); route(); });
    return;
  }
  /* ---- artist home: a fresh studio view with only this artist's own data ---- */
  const [rels, wal, arts, pitches] = await Promise.all([api('/api/releases'), api('/api/wallet').catch(() => ({})), api('/api/artists').catch(() => []), api('/api/pitches').catch(() => [])]);
  const focus = rels.find(r => !['live', 'taken_down'].includes(r.status) && r.status !== 'draft') || rels.find(r => r.status === 'draft') || rels[0];
  let focusDetail = null; if (focus) { try { focusDetail = await api('/api/releases/' + focus.id); } catch (e) { } }
  const linked = arts.some(a => a.spotify_url || a.apple_music_url || a.youtube_url || a.audiomack_url);
  const steps = [['Link your artist profile', linked, '#/artists'], ['Add payout details', !!(wal.preferred), '#/wallet'], ['Upload your first release', rels.length > 0, '#/new'], ['Get a release live', rels.some(r => r.status === 'live'), '#/releases'], ['Pitch a song to playlists', pitches.length > 0, '#/pitching']];
  const doneN = steps.filter(x => x[1]).length;
  const check = doneN === steps.length ? '' : `<div class="card tilt"><h3>Getting started <small>${doneN} of ${steps.length} done</small></h3><div class="meter"><i style="width:${doneN / steps.length * 100}%"></i></div>${steps.map(([n, ok, h]) => `<a class="chk ${ok ? 'ok' : ''}" href="${h}"><i>${ok ? '&#10003;' : ''}</i><span>${n}</span>${ok ? '' : '<em>Start</em>'}</a>`).join('')}</div>`;
  const lp = d.last_payout;
  const hero = `<div class="card hero-art tilt"><div><small>Available to withdraw</small><div class="big">${money(d.available_cents)}</div><p>${lp ? `Last payment ${money(lp.amount_cents)} on ${esc(fmtDate(lp.paid_at))}` : 'No payments yet'} · Earned all time ${money(d.revenue_cents)}</p></div>
    <div class="hero-act"><a class="btn pri" href="#/wallet">${ic('wallet', '#fff')}Withdraw</a><a class="btn" href="#/new">${ic('plus')}Upload music</a></div></div>`;
  const kpis = [kpiCard('My Streams', short(d.streams), chg(d.streams_change_pct), 'up', g[1]), kpiCard('Releases live', num(d.live), `${num(d.in_review)} in review · ${num(d.drafts)} draft${d.drafts === 1 ? '' : 's'}`, 'up', g[3]), kpiCard('Paid to me', money(d.paid_cents), lp ? 'via ' + esc(METHOD_NAMES[lp.method] || lp.method || 'payout') : 'all time', 'up', g[0]), kpiCard('Open requests', num(d.tickets_open), '<a href="#/tickets">view my tickets</a>', 'warn', g[2])];
  const trackCard = focus ? `<div class="card tilt"><h3>Release tracker <small><a href="#/releases/${focus.id}">${esc(focus.title)}</a></small></h3>${tracker(focus.status, focusDetail ? focusDetail.history : [])}<p class="muted small" style="margin-top:12px">Release date ${esc(focus.release_date ? fmtDate(focus.release_date) : '—')} · ${esc(focus.label || '')}</p></div>`
    : `<div class="card tilt"><h3>Release tracker</h3><p class="muted">Upload your first song and follow every step here — from review to live in stores.</p><a class="btn pri" href="#/new">Upload music</a></div>`;
  $('#main').innerHTML = header(`Hi, ${esc(S.me.artist_name || S.me.name)}`, `Your music, your money · ${esc(d.period)}`, '') +
    `<div class="grid">${hero}<div class="grid g4">${kpis.join('')}</div><div class="grid g2">${trackCard}${check || annCard(ann, false)}</div>
    <div class="grid g21">${seriesCard(USER_SERIES)}
      <div class="card tilt"><h3>Top Countries</h3><div class="scroll"><table class="tbl compact"><tr><th>Country</th><th>Streams</th><th>Earnings</th></tr>${d.countries.map(c => `<tr><td>${flag(c.country)} ${esc(countryName(c.country))}</td><td>${short(c.streams)}</td><td>${money(c.revenue_cents)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">No streams yet</td></tr>'}</table></div></div></div>
    <div class="grid g2"><div class="card tilt"><h3>My Songs <small>top songs</small></h3><div class="scroll"><table class="tbl compact"><tr><th>Song</th><th>Streams</th><th>Earnings</th><th>Status</th></tr>${d.songs.map(t => `<tr><td><a href="#/releases/${t.release_id}">${esc(t.title)}</a></td><td>${t.streams ? short(t.streams) : '—'}</td><td>${t.streams ? money(t.revenue_cents) : '—'}</td><td>${pill(t.status)}</td></tr>`).join('') || '<tr><td colspan="4" class="muted">No songs yet</td></tr>'}</table></div></div>
      <div class="card tilt"><h3>Services</h3>${svcTiles(false)}</div></div>${check ? annCard(ann, false) : ''}</div>`;
  mountSeries(document.querySelector('[data-sid="sru"]'), USER_SERIES);
};
const fmtDate = s => { const d = new Date(String(s).replace(' ', 'T') + (String(s).length <= 10 ? 'T00:00:00' : 'Z')); return isNaN(d) ? String(s) : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); };

const lagNote = () => `<div class="infonote small">${ic('chart')}<span><b>Why streams and earnings don't match:</b> stores report streams within days, but money arrives later — usually about 2 months after the streams, once each store sends its monthly statement. Some streams (free trials, very short plays) earn nothing.</span></div>`;
/* ---------------- releases ---------------- */
PAGES.releases = async (arg, params) => {
  if (arg) return releaseDetail(+arg);
  const st = params.get('status') || '', lb = params.get('label') || '';
  const qs = new URLSearchParams(); if (st) qs.set('status', st); if (lb) qs.set('label_id', lb);
  const [rows, labels] = await Promise.all([api('/api/releases' + (qs.toString() ? '?' + qs : '')), api('/api/labels')]);
  const link = (s2, l2) => { const q = new URLSearchParams(); if (s2) q.set('status', s2); if (l2) q.set('label', l2); return '#/releases' + (q.toString() ? '?' + q : ''); };
  const filt = ['', 'draft', 'in_review', 'needs_documentation', 'live', 'takedown_pending'].map(s => `<a class="chip ${s === st ? 'on' : ''}" href="${link(s, lb)}">${s ? (FRIENDLY[s] || s.replace(/_/g, ' ')) : 'All'}</a>`).join('') +
    `<select id="rlab" style="width:auto;margin-left:auto"><option value="">All labels</option>${labels.map(l => `<option value="${l.id}" ${String(l.id) === lb ? 'selected' : ''}>${esc(l.name)}${IS_ADMIN && l.owner_name ? ' — ' + esc(l.owner_name) : ''}</option>`).join('')}</select>`;
  $('#main').innerHTML = header(IS_ADMIN ? 'All Releases' : 'My Releases', `${rows.length} releases`, `<a class="btn pri" href="#/new">${ic('plus', '#fff')}New Release</a>`) +
    `<div class="chips" style="margin-bottom:12px">${filt}</div><div style="margin-bottom:14px">${searchBox('Search title, artist, label or UPC')}</div><div class="card"><div class="scroll"><table class="tbl"><tr><th>Release</th>${IS_ADMIN ? '<th>Owner</th>' : ''}<th>Label</th><th>Type</th><th>Release date</th><th>UPC</th><th class="num">Streams</th><th>Status</th><th></th></tr>` +
    rows.map(r => `<tr><td><div class="rel">${cover(r.id)}<div><b title="${esc(r.title)}${r.version ? ' (' + esc(r.version) + ')' : ''}">${esc(r.title)}${r.version ? ' (' + esc(r.version) + ')' : ''}</b><small>${esc((r.primary_artists || []).join(', '))} · ${r.track_count} track(s)</small></div></div></td>${IS_ADMIN ? `<td>${esc(r.owner_name)}</td>` : ''}<td>${r.label_id ? `<a href="#/labels/${r.label_id}">${esc(r.label)}</a>` : esc(r.label)}</td><td>${esc(r.release_type)}</td><td>${esc(r.release_date || '—')}</td><td class="small">${esc(r.upc || (r.upc_mode === 'auto' ? 'auto' : '—'))}</td><td class="num">${num(r.total_streams)}</td><td>${pill(r.status)}</td><td><a class="btn sm" href="#/releases/${r.id}">Open</a></td></tr>`).join('') +
    `</table></div></div>`;
  $('#rlab').onchange = e => { location.hash = link(st, e.target.value); }; wireSearch();
};
function storeState(st) {
  return ({ live: ['Live', 'live'], edited: ['Live', 'live'], exported: ['Delivering', 'go'], review_accepted: ['Approved', 'go'], in_review: ['In review', 'wait'],
    needs_documentation: ['On hold', 'hold'], rejected: ['On hold', 'hold'], takedown_pending: ['Removing', 'hold'], taken_down: ['Removed', 'off'] })[st] || ['Not sent yet', 'off'];
}
const STORE_ST = { live: ['Live', 'live'], delivering: ['Delivering', 'go'], rejected: ['Not accepted', 'hold'], on_hold: ['On hold', 'hold'] };
function storeRow(r, s) {
  const per = (r.store_status || {})[s];
  const st = per && STORE_ST[per.state] && !['takedown_pending', 'taken_down'].includes(r.status) ? STORE_ST[per.state] : storeState(r.status);
  return `<div class="ss-row"><span class="ss-name">${esc((S.ref.stores.find(x => x.id === s) || {}).name || s)}</span><span class="ss-st ss-${st[1]}"><i></i>${st[0]}</span>${per && per.message && per.state !== 'live' ? `<div class="ss-why small">${esc(per.message)}</div>` : ''}</div>`;
}
const mmss = s => { s = Math.max(0, Math.round(+s || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
function matchBar(duration, segs, side = 'ours') {
  const d = duration || Math.max(1, ...segs.map(x => x[side][1]));
  return `<div class="mbar-tl" data-w="${W}" role="img" aria-label="Matched parts of the track">${segs.map(x => `<span style="left:${(x[side][0] / d * 100).toFixed(2)}%;width:${Math.max(0.8, (x[side][1] - x[side][0]) / d * 100).toFixed(2)}%"></span>`).join('')}</div>
    <div class="split small muted"><span>0:00</span><span>${mmss(d)}</span></div>`;
}
function artistMatchCard(r) {
  const ms = r.match_summary || [];
  if (!ms.length) return '';
  return `<div class="card match-card mt"><h3>Why this release was returned <small>matching music found</small></h3>
    <p class="muted small">Parts of your upload sound the same as a song that is already in our catalog. Please upload only music you made yourself or have the rights to.</p>
    ${ms.map(m => `<div class="match-item"><b>Track ${m.position}: ${esc(m.track)}</b><div class="small">Matches <b>${esc(m.song)}</b>${m.artist ? ' by <b>' + esc(m.artist) + '</b>' : ''} · ${Math.round(m.matched_sec)} s matched · ${Math.round(m.coverage_pct)}% of your track</div>
      ${matchBar(m.duration, m.segments)}
      <ul class="seglist">${m.segments.map(x => `<li>Your track ${mmss(x.ours[0])}–${mmss(x.ours[1])} ↔ ${mmss(x.theirs[0])}–${mmss(x.theirs[1])} of the matched song <span class="muted">(${Math.round(x.seconds)} s)</span></li>`).join('')}</ul></div>`).join('')}</div>`;
}
function reviewRequestsCard(r) {
  const rq = (r.review_requests || []).filter(e => e.status !== 'resolved');
  if (!rq.length) return '';
  const e = rq[0], names = (e.stores || []).map(s => (S.ref.stores.find(x => x.id === s) || {}).name || s).join(', ');
  const title = { info_requested: 'The review team needs more information', rejected: 'The review team returned this release', store_rejected: `Not accepted on ${names}` }[e.kind] || 'Message from the review team';
  return `<div class="card actionbox mt" id="rqcard"><b>${esc(title)}</b><div class="small muted">From ${BN()} review team · ${esc(fmtDate(e.created_at))}</div><p>${esc(e.message)}</p>
    ${e.artist_reply ? `<div class="okbox small"><b>Your reply:</b> ${esc(e.artist_reply)}<br>${e.status === 'answered' ? 'Sent to the stores — we will tell you the result.' : 'Received — the team is handling it.'}</div>` : ''}
    ${['open', 'artist_replied'].includes(e.status) ? `<label class="f"><span>${e.artist_reply ? 'Add more information' : 'Reply to the review team'}</span><textarea id="rqtx" rows="3" maxlength="2000" placeholder="e.g. I composed and recorded this myself. I can share the project files."></textarea></label>
    <div class="split"><span id="rqmsg"></span><span>${['rejected', 'needs_documentation'].includes(r.status) ? `<a class="btn sm" href="#/new/${r.id}">Fix &amp; resubmit</a> ` : ''}<button class="btn sm pri" id="rqgo">Send reply</button></span></div>` : ''}</div>`;
}
function adminStoreCard(r) {
  const ev = (r.provider_events || []).filter(e => e.status !== 'resolved');
  const sim = r.status === 'exported' && S.ref.partner_mode === 'mock';
  if (!ev.length && !sim) return '';
  const reasons = ['RIGHTS_PROOF', 'ARTWORK_TEXT', 'ARTWORK_QUALITY', 'METADATA_FORMAT', 'ARTIST_MISMATCH', 'SAMPLE_CLEARANCE', 'DUPLICATE', 'GENERIC_CONTENT'];
  return `<div class="card mt"><h3>Store review results <small>checked automatically</small></h3>
    ${ev.map(e => `<div class="actionbox"><b>${esc({ info_requested: 'Stores asked for information', rejected: 'Stores rejected the release', store_rejected: 'Rejected on: ' + (e.stores || []).map(s => (S.ref.stores.find(x => x.id === s) || {}).name || s).join(', ') }[e.kind] || e.kind)}</b>
      <div class="small">${esc(e.message)} ${e.reason_code ? `<span class="muted">(code ${esc(e.reason_code)})</span>` : ''}</div>
      ${e.artist_reply ? `<div class="okbox small"><b>Artist replied:</b> ${esc(e.artist_reply)}</div>` : '<div class="muted small">Waiting for the artist to reply or fix.</div>'}
      ${e.admin_answer ? `<div class="small"><b>Answer sent:</b> ${esc(e.admin_answer)}</div>` : `<label class="f"><span>Answer to send to the stores</span><textarea data-ans="${e.id}" rows="2" maxlength="2000">${esc(e.artist_reply || '')}</textarea></label><button class="btn sm pri" data-ansgo="${e.id}">Send answer to stores</button>`}</div>`).join('')}
    ${sim ? `<div class="mt small muted">Sample mode: choose what the stores answer.</div><div class="chips"><button class="btn sm" data-sim="approve">Stores approve</button><button class="btn sm" data-sim="info">Ask for info</button><button class="btn sm" data-sim="reject">Reject</button><button class="btn sm" data-sim="store_reject">Reject on some stores</button></div>
      <div class="row"><label class="f"><span>Reason</span><select id="simr">${reasons.map(x => `<option>${x}</option>`).join('')}</select></label><label class="f"><span>Stores (for "some stores")</span><select id="sims" multiple size="3">${r.stores.map(s => `<option value="${esc(s)}">${esc((S.ref.stores.find(x => x.id === s) || {}).name || s)}</option>`).join('')}</select></label></div>` : ''}</div>`;
}
function adminMatchCard(r, rep) {
  if (!rep) return '';
  const any = rep.tracks.some(t => t.matches.length);
  return `<div class="card mt match-card" id="mcard"><div class="split"><h3>Match check <small>${esc(rep.scope)}</small></h3><button class="btn sm ghost" id="mrun">Check again</button></div>
    ${!rep.available ? '<div class="warnbox">The match check is not available on this server right now.</div>' : ''}
    ${rep.tracks.map(t => `<div class="match-item"><div class="split"><b>Track ${t.position}: ${esc(t.title)}</b><span class="small muted">${!t.has_audio ? 'no audio' : !t.checked ? 'not checked yet' : t.matches.length ? `<span class="pill s-rejected">${t.matches.length} match${t.matches.length > 1 ? 'es' : ''}</span>` : '<span class="pill s-live">No match found</span>'}</span></div>
      ${t.has_audio ? `<audio controls preload="none" class="aplayer" id="mp${t.position}" src="/api/releases/${r.id}/tracks/${t.position}/audio"></audio>` : ''}
      ${t.matches.map(m => `<div class="match-hit"><div class="small"><b>${esc(m.title)}</b> by <b>${esc(m.artist || '—')}</b> · <a href="#/releases/${m.release_id}">${esc(m.release_title)}</a> (${esc(m.owner_name)}${m.same_owner ? ', same account' : ''}, ${esc(FRIENDLY[m.release_status] || m.release_status)}) · source: ${esc(m.source)}</div>
        <div class="kv small"><span><b>${Math.round(m.matched_sec)} s</b> matched</span><span><b>${Math.round(m.coverage_pct)}%</b> of this track</span><span>similarity <b>${m.confidence}%</b></span><span>${esc(m.part)}</span></div>
        ${matchBar(t.duration, m.segments)}
        <div class="scroll"><table class="tbl compact"><tr><th>This track</th><th>Matched song</th><th>Length</th><th>Similarity</th><th></th></tr>${m.segments.map(x => `<tr><td>${mmss(x.ours[0])}–${mmss(x.ours[1])}</td><td>${mmss(x.theirs[0])}–${mmss(x.theirs[1])}</td><td>${Math.round(x.seconds)} s</td><td>${x.similarity}%</td><td><button class="btn sm ghost" data-jump="${t.position}" data-at="${x.ours[0]}">Play from ${mmss(x.ours[0])}</button></td></tr>`).join('')}</table></div></div>`).join('')}</div>`).join('')}
    ${any && ['in_review', 'needs_documentation'].includes(r.status) ? `<button class="btn danger sm mt" id="mrej">Return to artist with match reason</button>` : ''}</div>`;
}
async function releaseDetail(id) {
  const r = await api('/api/releases/' + id);
  let rep = null;
  if (IS_ADMIN) { try { rep = await api(`/api/releases/${id}/match-report`); } catch (e) { rep = null; } }
  const next = { draft: ['in_review'], in_review: ['approve_send', 'needs_documentation', 'rejected'], needs_documentation: ['in_review'], review_accepted: ['exported'], exported: ['live'], live: ['takedown_pending'], edited: ['in_review', 'live'], takedown_pending: ['taken_down'], rejected: ['draft'] }[r.status] || [];
  const LBL = { approve_send: 'Approve & send to stores', needs_documentation: 'Ask for information', rejected: 'Return to artist', exported: 'Send to stores', live: 'Mark live', in_review: 'Back to review', draft: 'Back to draft', takedown_pending: 'Takedown', taken_down: 'Taken down' };
  const canSubmit = ['draft', 'needs_documentation', 'rejected', 'edited'].includes(r.status);
  const canDelete = r.status === 'draft' && !r.submitted_at;
  const prof = Object.entries(r.artist_profiles || {}).map(([p, c]) => `<div class="profile-row"><div class="plat"><span class="dot" style="background:${PLAT[p].c}">${PLAT[p].l}</span>${PLAT[p].n}</div><div>${c.mode === 'existing' ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.url)}</a> ${c.auto_fetched ? '<span class="pill s-live">auto-saved after live</span>' : ''}` : '<span class="muted">New profile will be created by the store</span>'}</div></div>`).join('');
  const matchFlag = rep && rep.tracks.some(t => t.matches.length);
  $('#main').innerHTML = header(esc(r.title) + (r.version ? ` <span class="muted">(${esc(r.version)})</span>` : ''), `${esc((r.primary_artists || []).join(', '))} · Label: ${r.label_id ? `<a href="#/labels/${r.label_id}">${esc(r.label)}</a>` : esc(r.label)} · ${pill(r.status)}${matchFlag ? ' <span class="pill s-rejected">match found</span>' : ''}`,
    `${canSubmit ? `<a class="btn" href="#/new/${r.id}">Edit</a><button class="btn pri" id="sub">${ic('send', '#fff')}Submit to stores</button>` : ''}
     ${canDelete ? `<button class="btn ghost" id="del">Delete draft</button>` : ''}
     ${['live', 'edited'].includes(r.status) ? `<a class="btn" href="#/services?release=${r.id}">Services</a><button class="btn danger" id="td">Takedown</button>` : ''}
     ${!['live', 'edited', 'taken_down', 'takedown_pending'].includes(r.status) ? `<a class="btn" href="#/pitching?release=${r.id}">${ic('music')}Pitch</a>` : ''}`) +
    `<div id="msg"></div>${['live', 'exported', 'review_accepted'].includes(r.status) ? '<div id="slcard"></div>' : ''}${r.status_note && ['needs_documentation', 'rejected'].includes(r.status) ? `<div class="actionbox"><b>${r.status === 'rejected' ? 'Release returned — please fix and resubmit' : 'More information needed'}</b><div>${esc(r.status_note)}</div>${canSubmit ? `<a class="btn sm pri" href="#/new/${r.id}">Fix &amp; resubmit</a>` : ''}</div>` : ''}${r.validation.length && canSubmit ? `<div class="warnbox"><b>Before submitting:</b><br>${r.validation.map(esc).join('<br>')}</div>` : ''}
    ${IS_ADMIN ? '' : artistMatchCard(r) + reviewRequestsCard(r)}
    <div class="grid g21"><div class="card"><h3>Release details</h3><div class="row small">
      ${[['Label', r.label], ['Type', r.release_type], ['Genre', r.genre + (r.subgenre ? ' / ' + r.subgenre : '')], ['Language', r.language], ['Release date', `${r.release_date} ${r.release_time || ''} ${r.timezone || ''}`], ['Original release', r.original_release_date || '—'], ['Pre-order', r.preorder_enabled ? r.preorder_date : 'No'], ['UPC', r.upc ? r.upc + (IS_ADMIN && r.codes_source === 'mock' ? ' (test code)' : '') : (r.upc_mode === 'auto' ? 'Auto-assign by distributor' : '—')], ['℗ / ©', `${r.p_line} / ${r.c_line}`], ...(IS_ADMIN ? [['Delivery ID', r.partner_release_id || '—']] : []), ['Territories', (r.excluded_territories || []).length ? 'Worldwide except ' + r.excluded_territories.map(countryName).join(', ') : (r.territories || []).join(', ').replace('WORLD', 'Worldwide')], ['YouTube Content ID', r.youtube_content_id ? 'Yes' : 'No'], ['Facebook / Instagram Content ID', r.facebook_content_id ? 'Yes' : 'No']].map(([k, v]) => `<div><div class="muted">${k}</div><b>${esc(v)}</b></div>`).join('')}</div>
      <h3 class="mt">Tracks</h3><div class="tracklist">${r.tracks.map(t => `<div class="trk"><div class="split"><b>${t.position}. ${esc(t.title)} ${t.version ? `<span class="muted">(${esc(t.version)})</span>` : ''}</b><span class="small muted">${esc(t.isrc || (t.isrc_mode === 'auto' ? 'ISRC: auto' : '—'))} ${t.explicit ? '· Explicit ' : ''}${t.has_audio ? pill(t.audio_format) : '<span class="pill s-rejected">audio missing</span>'}</span></div>${t.has_audio ? `<audio controls preload="none" class="aplayer" src="/api/releases/${r.id}/tracks/${t.position}/audio" aria-label="Play ${esc(t.title)}"></audio>` : ''}</div>`).join('')}</div>
      <h3 class="mt">Stores (${r.stores.length}) <small class="muted">store status</small></h3><div class="store-status">${r.stores.map(s => storeRow(r, s)).join('')}</div>
      <h3 class="mt">Artist store profiles</h3>${prof || '<p class="muted">—</p>'}</div>
      <div><div class="card tilt"><img src="/api/releases/${r.id}/cover" alt="Cover art" onerror="this.style.display='none'" style="width:100%;border-radius:16px;box-shadow:0 30px 50px -20px rgba(0,0,0,.8);transform:perspective(600px) rotateY(-6deg)"><h3 class="mt">Release tracker</h3>${tracker(r.status, r.history)}<h3 class="mt">History</h3>${r.history.map(h => `<div class="split small" style="padding:6px 0;border-bottom:1px solid var(--line)">${pill(h.status)}<span class="muted">${esc(h.at)}</span></div>`).join('')}</div>
      ${IS_ADMIN && next.length ? `<div class="card mt"><h3>Admin: review &amp; delivery <small>${esc(S.ref.partner_mode === 'mock' ? 'sample data' : S.ref.partner_mode)}</small></h3><div class="chips">${next.map(s => `<button class="btn sm ${s === 'approve_send' ? 'pri' : ''}" data-st="${s}">${LBL[s] || s.replace(/_/g, ' ')}</button>`).join('')}</div></div>` : ''}
      ${IS_ADMIN ? adminStoreCard(r) : ''}</div></div>${IS_ADMIN ? adminMatchCard(r, rep) : ''}`;
  const sub = $('#sub'); if (sub) sub.onclick = async () => { sub.disabled = true; try { const x = await api(`/api/releases/${id}/submit`, { method: 'POST' }); toast(x.status === 'rejected' ? 'Returned: matching music found' : 'Submitted for review'); route(); } catch (e) { sub.disabled = false; $('#msg').innerHTML = errBox(e); } };
  const del = $('#del'); if (del) del.onclick = async () => { if (!confirm('Delete this draft and its files? This cannot be undone.')) return; try { await api('/api/releases/' + id, { method: 'DELETE' }); toast('Draft deleted'); location.hash = '#/releases'; } catch (e) { $('#msg').innerHTML = errBox(e); } };
  releaseSmartLink(id);
  const td = $('#td'); if (td) td.onclick = async () => { if (!confirm('Request takedown from all stores?')) return; await api(`/api/releases/${id}/takedown`, { method: 'POST' }); route(); };
  const setSt = async (status, note, extra) => { try { await api(`/api/releases/${id}/status`, { method: 'POST', json: Object.assign({ status, note: note || '' }, extra || {}) }); toast('Status updated'); route(); } catch (e) { $('#msg').innerHTML = errBox(e); window.scrollTo(0, 0); } };
  const returnModal = (st, prefill, withMatch) => {
    const m = modal(`<h2>${st === 'rejected' ? 'Return release to artist' : 'Ask artist for more information'}</h2><p class="muted">The artist sees this message on the release page and in their inbox. Be specific so they can fix it quickly.</p><div id="rne"></div>
      <label class="f"><span>Reason</span><textarea id="rn" rows="5" maxlength="500" placeholder="e.g. Cover art contains a website address — please upload clean artwork.">${esc(prefill || '')}</textarea></label>
      ${withMatch ? '<label class="chk"><input type="checkbox" id="rnm" checked> Show the match details (timestamps, matched song, %) to the artist</label>' : ''}
      <div class="chips">${['Cover art has text/logos that are not allowed', 'Audio quality too low', 'Artist name does not match the store profile', 'Proof of rights needed for this recording'].map(t => `<button class="chip" data-rt="${esc(t)}">${esc(t)}</button>`).join('')}</div>
      <div class="split mt"><button class="btn" id="rnc">Cancel</button><button class="btn pri" id="rnok">Send to artist</button></div>`);
    m.querySelectorAll('[data-rt]').forEach(c => c.onclick = () => { $('#rn', m).value = c.dataset.rt + '.'; });
    $('#rnc', m).onclick = () => m.remove();
    $('#rnok', m).onclick = () => { const v = $('#rn', m).value.trim(); if (v.length < 5) { $('#rne', m).innerHTML = '<div class="err">Write a short reason for the artist.</div>'; return; } const im = $('#rnm', m); m.remove(); setSt(st, v, { include_match: !!(im && im.checked) }); };
  };
  document.querySelectorAll('[data-st]').forEach(b => b.onclick = async () => {
    const st = b.dataset.st;
    if (st === 'approve_send') { b.disabled = true; try { await api(`/api/releases/${id}/status`, { method: 'POST', json: { status: 'review_accepted' } }); await api(`/api/releases/${id}/status`, { method: 'POST', json: { status: 'exported' } }); toast('Approved and sent to the stores'); } catch (e) { $('#msg').innerHTML = errBox(e); } route(); return; }
    if (!['rejected', 'needs_documentation'].includes(st)) return setSt(st);
    returnModal(st, st === 'rejected' && rep && rep.suggested_reason ? rep.suggested_reason : '', st === 'rejected' && matchFlag);
  });
  const mr = $('#mrej'); if (mr) mr.onclick = () => returnModal('rejected', rep.suggested_reason, true);
  const mrun = $('#mrun'); if (mrun) mrun.onclick = async () => { mrun.disabled = true; mrun.textContent = 'Checking…'; try { await api(`/api/releases/${id}/match-check`, { method: 'POST' }); toast('Match check finished'); route(); } catch (e) { $('#msg').innerHTML = errBox(e); mrun.disabled = false; mrun.textContent = 'Check again'; } };
  document.querySelectorAll('[data-jump]').forEach(b => b.onclick = () => { const a = $('#mp' + b.dataset.jump); if (!a) return; const go = () => { a.currentTime = +b.dataset.at; a.play().catch(() => { }); }; if (a.readyState >= 1) go(); else { a.preload = 'metadata'; a.addEventListener('loadedmetadata', go, { once: true }); a.load(); } });
  if (IS_ADMIN) { document.querySelectorAll('[data-sim]').forEach(b => b.onclick = async () => { const stores = [...($('#sims') || { selectedOptions: [] }).selectedOptions].map(o => o.value); try { const x = await api(`/api/admin/releases/${id}/simulate-store-result`, { method: 'POST', json: { outcome: b.dataset.sim, reason_code: $('#simr').value, stores } }); toast('Stores answered: ' + x.result.replace(/_/g, ' ')); route(); } catch (e) { $('#msg').innerHTML = errBox(e); window.scrollTo(0, 0); } }); }
  if (IS_ADMIN) { document.querySelectorAll('[data-ansgo]').forEach(b => b.onclick = async () => { const tx = $(`[data-ans="${b.dataset.ansgo}"]`).value.trim(); try { await api(`/api/admin/store-requests/${b.dataset.ansgo}/answer`, { method: 'POST', json: { message: tx } }); toast('Answer sent to the stores'); route(); } catch (e) { $('#msg').innerHTML = errBox(e); window.scrollTo(0, 0); } }); }
  const rq = $('#rqgo'); if (rq) rq.onclick = async () => { try { await api(`/api/releases/${id}/reply`, { method: 'POST', json: { message: $('#rqtx').value.trim() } }); toast('Reply sent to the review team'); route(); } catch (e) { $('#rqmsg').innerHTML = errBox(e); } };
}

const UPL = {};
function uploadFile(url, file, key, bar, msg, maxMb, ok, done) {
  msg.innerHTML = '';
  if (file.size > maxMb * 1048576) { msg.innerHTML = errBox({ message: `File too large (max ${maxMb} MB)` }); done && done(); return; }
  if (UPL[key]) UPL[key].abort();
  const x = new XMLHttpRequest(); UPL[key] = x;
  const fd = new FormData(); fd.append('file', file);
  const fill = bar.querySelector('i'), lbl = bar.querySelector('span');
  bar.hidden = false; fill.style.width = '0%'; lbl.textContent = 'Uploading 0%';
  x.upload.onprogress = ev => { if (ev.lengthComputable) { const p = Math.round(ev.loaded / ev.total * 100); fill.style.width = p + '%'; lbl.textContent = p < 100 ? `Uploading ${p}% of ${(ev.total / 1048576).toFixed(1)} MB` : 'Checking file…'; } };
  const end = () => { bar.hidden = true; delete UPL[key]; done && done(); };
  x.onload = () => { end(); let d = null; try { d = JSON.parse(x.responseText); } catch (e) { } if (x.status === 401) { S.me = null; renderLogin(); return; } if (x.status >= 200 && x.status < 300) ok(d); else { const det = d && d.detail; msg.innerHTML = errBox({ message: typeof det === 'string' ? det : x.status === 413 ? `File too large (max ${maxMb} MB)` : 'Upload failed — please try again' }); } };
  x.onerror = () => { end(); msg.innerHTML = errBox({ message: 'Upload failed — check your connection and try again' }); };
  x.onabort = () => { end(); msg.innerHTML = '<div class="warnbox">Upload cancelled — your previous file (if any) is kept.</div>'; };
  x.open('POST', url); x.setRequestHeader('X-CSRF-Token', decodeURIComponent(cookie('dsp_csrf'))); x.withCredentials = true; x.send(fd);
}
onG(document, 'click', e => { const c = e.target.closest('[data-cancel]'); if (c && UPL[c.dataset.cancel]) { e.preventDefault(); UPL[c.dataset.cancel].abort(); } });

/* ---------------- release wizard ---------------- */
const STEPS = ['Details', 'Artist profiles', 'Tracks', 'Stores & territories', 'Artwork & audio', 'Playlist pitch', 'Review & submit'];
let W = null;
function blankRelease() {
  return { title: '', version: '', release_type: 'single', primary_artists: [], featured_artists: [], label: BR().name, label_id: null, genre: '', subgenre: '', language: '', release_date: '', release_time: '00:00', timezone: 'Asia/Kolkata', original_release_date: '', preorder_enabled: false, preorder_date: '', p_line: '', c_line: '', upc_mode: 'auto', upc: '', stores: S.ref.stores.map(s => s.id), territories: ['WORLD'], excluded_territories: [], youtube_content_id: false, facebook_content_id: false, artist_profiles: {}, tracks: [blankTrack()], owner_id: null };
}
function goStep(n) {
  collect(); W.step = Math.max(0, Math.min(STEPS.length - 1, n));
  pushHistory({ ws: W.step }, '#/new' + (W.id ? '/' + W.id : '') + '?step=' + W.step);
  drawWizard(); window.scrollTo(0, 0);
}
function blankTrack() { return { title: '', version: '', isrc_mode: 'auto', isrc: '', iswc: '', artists: [], writers: [{ name: '', role: 'composer', share: 100, ipi: '', pro: '', collecting: true }], credits: [], lyrics: '', explicit: false, content_disclosure: false, language: '', youtube_url: '' }; }
PAGES.new = async (arg, params) => {
  if (arg && (!W || W.id !== +arg || !(params && params.has('step')))) { const r = await api('/api/releases/' + arg); W = { step: 0, id: r.id, r: Object.assign(blankRelease(), r, { tracks: r.tracks.map(t => Object.assign(blankTrack(), t)) }), searches: {}, users: [] }; }
  else if (!W || (W.id && !(params && params.has('step')))) W = { step: 0, id: null, r: blankRelease(), searches: {}, users: [] };
  if (IS_ADMIN && !W.users.length) W.users = await api('/api/users');
  await loadWizardLabels();
  const stp = params && +params.get('step'); if (stp >= 0 && stp < STEPS.length) W.step = stp;  // deep link to a step
  if (params && params.get('block')) { W.blockOpen = true; W.r.excluded_territories = params.get('block').split(',').filter(c => /^[A-Z]{2}$/.test(c)); }
  drawWizard();
};
async function loadWizardLabels() {
  const owner = IS_ADMIN ? (W.r.owner_id || S.me.id) : null;
  W.labels = await api('/api/labels' + (owner ? '?owner_id=' + owner : ''));
  if (!W.labels.some(l => l.id === W.r.label_id && l.status === 'approved')) {
    const ok = W.labels.filter(l => l.status === 'approved' || !l.status);
    const byName = ok.find(l => l.name === W.r.label) || ok[0];
    W.r.label_id = byName ? byName.id : null;
  }
  const cur = W.labels.find(l => l.id === W.r.label_id); if (cur) W.r.label = cur.name;
}
function newLabelModal(owner, done) {
  const m = modal(`<h2>${IS_ADMIN ? 'Create a new label' : 'Request a new label'}</h2><p class="muted">${IS_ADMIN ? 'The name is shown on stores as the record label.' : 'You can have as many labels as you like. Each new label is checked by the ${BN()} team first — you can use it on a release as soon as it is approved.'}</p><div id="nle"></div>
    <label class="f"><span>Label name</span><input id="nln" maxlength="100" placeholder="e.g. Monsoon Sound Records"></label>
    <div class="split"><button class="btn" id="nlc">Cancel</button><button class="btn pri" id="nlo">${IS_ADMIN ? 'Create label' : 'Send for approval'}</button></div>`);
  $('#nlc', m).onclick = () => m.remove();
  $('#nlo', m).onclick = async () => { try { const l = await api('/api/labels', { method: 'POST', json: { name: $('#nln', m).value, owner_id: owner || null } }); m.remove(); toast(l.status === 'pending' ? 'Label request sent — waiting for approval' : 'Label created'); done(l); } catch (e) { $('#nle', m).innerHTML = errBox(e); } };
  setTimeout(() => { const i = $('#nln', m); if (i) i.focus(); }, 30);
}
function bindInputs(root, obj) {
  root.querySelectorAll('[data-k]').forEach(el => {
    const k = el.dataset.k;
    const set = () => { obj[k] = el.type === 'checkbox' ? el.checked : el.dataset.list !== undefined ? el.value.split(',').map(s => s.trim()).filter(Boolean) : el.dataset.num !== undefined ? (el.value === '' ? null : +el.value) : el.value; };
    el.oninput = set; el.onchange = set;
  });
}
const inp = (k, label, v, attrs = '') => `<label class="f"><span>${label}</span><input data-k="${k}" value="${esc(v)}" ${attrs}></label>`;
const countrySelect = (id, label, v) => `<label class="f"><span>${label}</span><select id="${id}">${(S.ref.countries || []).map(c => `<option value="${c.code}" ${c.code === v ? 'selected' : ''}>${c.flag} ${esc(countryName(c.code))}</option>`).join('')}</select></label>`;
const subOpts = (g, cur) => { const l = ((S.ref.subgenres || {})[g] || []).slice(); if (cur && !l.includes(cur)) l.unshift(cur); return l; };
onG(document, 'change', e => {
  const g = e.target.closest && e.target.closest('select[data-k="genre"]'); if (!g) return;
  const sg = g.closest('.card') && g.closest('.card').querySelector('select[data-k="subgenre"]'); if (!sg) return;
  sg.innerHTML = '<option value="">Select…</option>' + subOpts(g.value, '').map(o => `<option value="${esc(o)}">${esc(o)}</option>`).join('');
  sg.dispatchEvent(new Event('change', { bubbles: true }));
});
const sel = (k, label, opts, v, attrs = '') => `<label class="f"><span>${label}</span><select data-k="${k}" ${attrs}><option value="">Select…</option>${opts.map(o => { const [val, n] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(val)}" ${String(val) === String(v) ? 'selected' : ''}>${esc(n)}</option>`; }).join('')}</select></label>`;
function drawWizard(err) {
  const r = W.r, st = W.step;
  const steps = STEPS.map((s, i) => `<div class="step ${i === st ? 'on' : ''} ${i < st ? 'done' : ''}" data-go="${i}"><i>${i < st ? '✓' : i + 1}</i>${s}</div>`).join('');
  let body = '';
  if (st === 0) body = `<div class="card"><h3>Release details</h3>
    ${IS_ADMIN && !W.id ? `<label class="f"><span>Upload for</span><select id="wown"><option value="">My own catalog (${esc(S.me.name)})</option>${W.users.filter(u => u.status === 'active').map(u => `<option value="${u.id}" ${String(u.id) === String(r.owner_id || '') ? 'selected' : ''}>${esc(u.name)} — artist account</option>`).join('')}</select></label>` : ''}
    <div class="row">${inp('title', 'Release title * (max 120)', r.title, 'maxlength="120"')}${inp('version', 'Version (e.g. Deluxe, Remix)', r.version)}${sel('release_type', 'Type', S.ref.release_types, r.release_type)}</div>
    <div class="row">${inp('primary_artists', 'Primary artist(s) * — comma separated', r.primary_artists.join(', '), 'data-list')}${inp('featured_artists', 'Featured artist(s)', r.featured_artists.join(', '), 'data-list')}<label class="f"><span>Label *</span><select id="wlab">${W.labels.filter(l => l.status !== 'declined').map(l => `<option value="${l.id}" ${l.id === r.label_id ? 'selected' : ''} ${l.status === 'pending' ? 'disabled' : ''}>${esc(l.name)}${l.is_house ? ' (main label)' : ''}${l.status === 'pending' ? ' — waiting for approval' : ''}</option>`).join('')}<option value="new">+ Create new label…</option></select></label></div>
    <div class="row">${sel('genre', 'Genre *', S.ref.genres, r.genre)}${sel('subgenre', 'Sub-genre', subOpts(r.genre, r.subgenre), r.subgenre)}${sel('language', 'Language *', S.ref.languages, r.language)}</div>
    <div class="row">${inp('release_date', 'Release date *', r.release_date, 'type="date"')}${inp('release_time', 'Release time', r.release_time, 'type="time"')}${sel('timezone', 'Timezone', ['Asia/Kolkata', 'America/New_York', 'Europe/London', 'UTC'], r.timezone)}${inp('original_release_date', 'Original release date (if re-release)', r.original_release_date, 'type="date"')}</div>
    <div class="row"><label class="chk"><input type="checkbox" data-k="preorder_enabled" ${r.preorder_enabled ? 'checked' : ''}> Enable pre-order</label>${inp('preorder_date', 'Pre-order start', r.preorder_date, 'type="date"')}</div>
    <div class="row">${inp('p_line', '℗ line (leave empty: ℗ year + label)', r.p_line, `placeholder="℗ ${esc((r.release_date || new Date().toISOString()).slice(0, 4))} ${esc(r.label)}"`)}${inp('c_line', '© line (leave empty: © year + label)', r.c_line, `placeholder="© ${esc((r.release_date || new Date().toISOString()).slice(0, 4))} ${esc(r.label)}"`)}</div>
    <p class="muted small">The label you pick is sent to the stores as the record label and in the ℗ / © lines.</p>
    <h3 class="mt">UPC / barcode</h3><div class="chips"><span class="chip ${r.upc_mode === 'auto' ? 'on' : ''}" data-upc="auto">I don't have one — assign automatically</span><span class="chip ${r.upc_mode === 'own' ? 'on' : ''}" data-upc="own">I have my own UPC</span></div>
    ${r.upc_mode === 'own' ? inp('upc', 'UPC (12 or 13 digits)', r.upc, 'inputmode="numeric"') : '<p class="muted small">The distributor assigns the code when the release is accepted.</p>'}</div>`;
  if (st === 1) body = profilesStep();
  if (st === 2) body = r.tracks.map((t, i) => `<div class="card" style="margin-bottom:14px" data-tr="${i}"><h3>Track ${i + 1} ${r.tracks.length > 1 ? `<button class="btn sm ghost" data-rm="${i}">Remove</button>` : ''}</h3>
    <div class="row">${inp('title', 'Track title *', t.title, 'maxlength="120"')}${inp('version', 'Version (Radio Edit, Remix…)', t.version)}${sel('language', 'Lyrics language', S.ref.languages, t.language)}</div>
    <div class="chips" style="margin-bottom:10px"><span class="chip ${t.isrc_mode === 'auto' ? 'on' : ''}" data-isrc="auto">Assign ISRC automatically</span><span class="chip ${t.isrc_mode === 'own' ? 'on' : ''}" data-isrc="own">I have my own ISRC</span></div>
    <div class="row">${t.isrc_mode === 'own' ? inp('isrc', 'ISRC (CC-XXX-YY-NNNNN)', t.isrc) : ''}${inp('iswc', 'ISWC (optional)', t.iswc)}${inp('artists', 'Track artists (comma)', (t.artists || []).join(', '), 'data-list')}${inp('youtube_url', 'YouTube video link (optional)', t.youtube_url)}</div>
    <div class="row">${inp('w_name', 'Composer / writer *', (t.writers[0] || {}).name)}${inp('w_ipi', 'Writer IPI (optional)', (t.writers[0] || {}).ipi)}${inp('w_share', 'Writer share %', (t.writers[0] || {}).share ?? 100, 'type="number"')}</div>
    <label class="f"><span>Lyrics</span><textarea data-k="lyrics">${esc(t.lyrics)}</textarea></label>
    <div class="row"><label class="chk"><input type="checkbox" data-k="explicit" ${t.explicit ? 'checked' : ''}> Explicit lyrics</label><label class="chk"><input type="checkbox" data-k="content_disclosure" ${t.content_disclosure ? 'checked' : ''}> Content disclosure <span class="muted small" title="Store disclosure flag required by the distributor for certain production methods">(store flag)</span></label></div></div>`).join('') + `<button class="btn" id="addtr">${ic('plus')}Add track</button>`;
  if (st === 3) {
    r.excluded_territories = r.excluded_territories || [];
    const all = r.stores.length === S.ref.store_catalog.length, groups = [...new Set(S.ref.store_catalog.map(x => x.group))];
    const q = (W.cq || '').toLowerCase(), ex = r.excluded_territories;
    const countries = S.ref.territories.map(c => ({ c, n: countryName(c) })).sort((a, b) => a.n.localeCompare(b.n)).filter(x => !q || x.n.toLowerCase().includes(q) || x.c.toLowerCase() === q);
    body = `<div class="card"><div class="split"><h3>Stores <small>${r.stores.length} of ${S.ref.store_catalog.length} selected</small></h3>
      <label class="switch-row"><span>Select all stores</span><button class="switch ${all ? 'on' : ''}" id="sall" role="switch" aria-checked="${all}"><i></i></button></label></div>
      ${groups.map(g => `<div class="sgroup">${esc(g)}</div><div class="stores">${S.ref.store_catalog.filter(x => x.group === g).map(x => `<button class="store ${r.stores.includes(x.id) ? 'on' : ''}" data-store="${esc(x.id)}" aria-pressed="${r.stores.includes(x.id)}">
        <span class="slogo" style="background:${esc(x.color)}">${x.logo ? `<img src="${esc(x.logo)}" alt="">` : `<b style="color:${lum(x.color) > 170 ? '#111' : '#fff'}">${esc(initials(x.name))}</b>`}</span>
        <span class="sname">${esc(x.name)}</span><span class="tick">${ic('check', '#fff')}</span></button>`).join('')}</div>`).join('')}
      <p class="muted small mt">Store list follows our delivery network; new stores appear here automatically once the live store list is synced.</p></div>
    <div class="card"><h3>Content ID</h3>
      <div class="cid"><div><b>YouTube Content ID</b><p class="muted small">Find and monetise your song in other people's YouTube videos.</p></div>${yesNo('youtube_content_id', r.youtube_content_id)}</div>
      <div class="cid"><div><b>Facebook / Instagram Content ID</b><p class="muted small">Rights Manager on Facebook &amp; Instagram videos and Reels.</p></div>${yesNo('facebook_content_id', r.facebook_content_id)}</div>
      <p class="muted small">Only choose Yes if you own 100% of the recording — no samples, loops or beats you don't own exclusively.</p></div>
    <div class="card"><div class="split"><h3>Territories <small>${ex.length ? `Worldwide except ${ex.length} ${ex.length === 1 ? 'country' : 'countries'}` : 'Worldwide'}</small></h3>
      <label class="switch-row"><span>Select all territories (worldwide)</span><button class="switch ${!ex.length && !W.blockOpen ? 'on' : ''}" id="tall" role="switch"><i></i></button></label></div>
      ${ex.length || W.blockOpen ? `<p class="muted small">Pick the countries where this release must <b>not</b> be available.</p>
      ${ex.length ? `<div class="chips">${ex.map(c => `<span class="chip on" data-unblock="${esc(c)}">${flag(c)} ${esc(countryName(c))} ×</span>`).join('')}</div>` : ''}
      <input id="cq" placeholder="Search country…" value="${esc(W.cq || '')}" autocomplete="off">
      <div class="clist">${countries.map(x => `<label class="crow" data-n="${esc(x.n.toLowerCase())}" data-c="${esc(x.c.toLowerCase())}"><input type="checkbox" data-block="${esc(x.c)}" ${ex.includes(x.c) ? 'checked' : ''}><span class="flag">${flag(x.c)}</span><span>${esc(x.n)}</span></label>`).join('')}</div>`
      : `<button class="btn sm" id="tblock">Block specific countries</button>`}</div>`;
  }
  if (st === 4) body = !W.id ? `<div class="card"><h3>Save the release first</h3><p class="muted">Your release will be saved as a draft so you can upload files.</p><button class="btn pri" id="save">Save draft & continue</button></div>` :
    `<div class="card"><h3>Cover artwork <small>JPG/PNG, square, 3000–5000 px, RGB, max 36 MB</small></h3><div class="upl"><img id="artprev" alt="" src="/api/releases/${W.id}/cover?v=${Date.now()}" onerror="this.style.display='none'" onload="this.style.display=''"><div style="flex:1"><input type="file" id="art" accept="image/jpeg,image/png"><div class="upbar" id="artbar" hidden><i></i><span></span><button class="btn sm ghost" data-cancel="art">Cancel</button></div><div id="artmsg"></div></div></div></div>
    <div class="card mt"><h3>Audio files <small>WAV / FLAC / MP3, max 600 MB each</small></h3>${r.tracks.map((t, i) => `<div class="trk" data-trk="${i + 1}"><div class="split"><b>${i + 1}. ${esc(t.title)}</b><span class="small">${t.audio_file ? pill(t.audio_format) + ' <span class="muted">uploaded — choose a file to replace</span>' : '<span class="muted">no audio yet</span>'}</span></div>
      <input type="file" data-audio="${i + 1}" accept=".wav,.flac,.mp3,audio/wav,audio/x-wav,audio/flac,audio/mpeg" aria-label="Audio for track ${i + 1}">
      <div class="upbar" id="aubar${i + 1}" hidden><i></i><span></span><button class="btn sm ghost" data-cancel="au${i + 1}">Cancel</button></div>
      ${t.audio_file ? `<audio controls preload="none" class="aplayer" src="/api/releases/${W.id}/tracks/${i + 1}/audio?v=${Date.now()}"></audio>` : ''}<div id="audmsg${i + 1}"></div></div>`).join('')}<div id="audmsg"></div>
      <p class="muted small">Every upload is checked against the songs already in ${BN()}. Please upload only music you made yourself or have the rights to.</p></div>`;
  if (st === 5) body = !W.id ? `<div class="card"><p class="muted">Save the release first (previous step).</p></div>` : `<div id="pitchbox"></div>`;
  if (st === 6) body = `<div id="rev" class="card"><p class="muted">Checking…</p></div>`;
  $('#main').innerHTML = header(W.id ? 'Edit Release' : 'New Release', 'Fill each step — you can come back anytime.', `<a class="btn ghost" href="#/releases">Cancel</a>`) +
    `<div class="steps">${steps}</div>${err ? errBox(err) : ''}${body}
    <div class="split mt"><button class="btn" id="back" ${st ? '' : 'disabled'}>Back</button>${st < 6 ? `<button class="btn pri" id="next">${st === 3 || (st === 4 && !W.id) ? 'Save & continue' : 'Next'}</button>` : ''}</div>`;
  wireWizard();
}
/* ---------- store profile search (Apple Music live; Spotify when switched on; others paste) ---------- */
let SEARCH_CAPS = null;
async function searchCaps() { if (!SEARCH_CAPS) { try { SEARCH_CAPS = await api('/api/artists/search-capabilities'); } catch (e) { SEARCH_CAPS = { apple_music: true }; } } return SEARCH_CAPS; }
function resultsList(p, list, selId, pickAttr, newAttr, searched, busy) {
  // Artist PROFILES only: the artist's own picture (initials when the store has none — never a song cover)
  const rows = list.map((x, i) => `<div class="res ${selId && selId === x.id ? 'on' : ''}" ${pickAttr}="${p}:${i}" tabindex="0" role="button" aria-label="Choose ${esc(x.name)}">
    <div class="res-l">${x.image ? `<img class="res-img" src="${esc(x.image)}" alt="" loading="lazy">` : `<span class="res-img ph" style="background:${PLAT[p].c}">${esc(initials(x.name) || '?')}</span>`}
    <div class="res-t"><b>${esc(x.name)}</b><div class="res-sub muted small"><span>${PLAT[p].n} artist</span>${x.genre ? `<span class="tagk">${esc(x.genre)}</span>` : ''}${x.followers ? `<span>${num(x.followers)} followers</span>` : ''}<a class="res-view" href="${esc(x.url)}" target="_blank" rel="noopener" data-noselect>View profile${ic('ext')}</a></div></div></div>
    <span class="btn sm">${selId && selId === x.id ? 'Selected' : 'Select'}</span></div>`).join('');
  const none = busy ? `<p class="muted small">${PLAT[p].n} search is busy right now — try again in a moment, or paste the link below.</p>` : searched && !list.length ? `<p class="muted small">No ${PLAT[p].n} artist profile found with that name. If you have never released music there, choose “New artist”.</p>` : '';
  const head = searched && list.length ? `<p class="muted small res-head">${list.length} artist profile${list.length === 1 ? '' : 's'} found — open “View profile” if you are not sure which one is yours.</p>` : '';
  const nw = searched ? `<div class="res res-new" ${newAttr}="${p}" tabindex="0" role="button"><div class="res-l"><span class="res-img ph plus">+</span><div class="res-t"><b>New artist — I'm not on ${PLAT[p].n} yet</b><div class="muted small">A new profile is created with your first release</div></div></div><span class="btn sm">Choose</span></div>` : '';
  return `<div class="results">${none}${head}${rows}${nw}</div>`;
}
/* pasted-link preview (Spotify / Apple Music): checks the link and shows the artist's name + picture */
const PV_PLAT = { spotify: 1, apple_music: 1 };
const PV_CACHE = {};
const SP_HINT = `<p class="hint">In Spotify: open your artist page → tap <b>•••</b> → <b>Share</b> → <b>Copy link to artist</b>, then paste it here. A Spotify URI (spotify:artist:…) also works.</p>`;
function pvHtml(v) {
  if (!v) return '';
  if (v.loading) return `<div class="pv-card wait"><span class="res-img ph" style="background:#555">…</span><span class="small muted">Checking link…</span></div>`;
  if (!v.ok) return `<div class="pv-card bad"><span class="small">${esc(v.error || 'This link could not be checked.')}</span></div>`;
  if (v.unverified) return `<div class="pv-card wait"><span class="small muted">Link format looks right. The store did not answer just now, so the picture can't be shown — you can still save it.</span></div>`;
  return `<div class="pv-card">${v.image ? `<img class="res-img" src="${esc(v.image)}" alt="">` : `<span class="res-img ph" style="background:#555">${esc(initials(v.name) || '?')}</span>`}<div class="res-t"><b>${esc(v.name || 'Artist found')}</b><small>${esc(v.subtitle || 'Artist profile')} · <a href="${esc(v.url)}" target="_blank" rel="noopener">check</a></small></div><span class="pill s-live">Found</span></div>`;
}
function wirePreview(input, p) {
  if (!PV_PLAT[p] || !input) return;
  let box = input.closest('label') ? input.closest('label').nextElementSibling : null;
  if (!box || !box.classList.contains('pv')) { box = document.createElement('div'); box.className = 'pv'; box.dataset.pv = p; (input.closest('label') || input).after(box); }
  let tm = null, seq = 0;
  const run = async (fix) => {
    const v = input.value.trim(); const my = ++seq;
    if (!v) { box.innerHTML = ''; return; }
    if (PV_CACHE[p + '|' + v]) { box.innerHTML = pvHtml(PV_CACHE[p + '|' + v]); if (fix) norm(PV_CACHE[p + '|' + v]); return; }
    box.innerHTML = pvHtml({ loading: true });
    try { const r = await api(`/api/artists/profile-preview?platform=${p}&url=${encodeURIComponent(v)}`); PV_CACHE[p + '|' + v] = r; if (my === seq) { box.innerHTML = pvHtml(r); if (fix) norm(r); } }
    catch (e) { if (my === seq) box.innerHTML = pvHtml({ ok: false, error: e.message }); }
  };
  const norm = r => { if (r && r.ok && r.url && input.value.trim() !== r.url && document.activeElement !== input) { PV_CACHE[p + '|' + r.url] = r; input.value = r.url; input.dispatchEvent(new Event('change', { bubbles: true })); } };
  input.addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(() => run(false), 650); });
  input.addEventListener('blur', () => { clearTimeout(tm); run(true); });
  input.addEventListener('paste', () => { clearTimeout(tm); tm = setTimeout(() => run(false), 50); });
  if (input.value.trim()) run(false);
}
function profilesStep() {
  const r = W.r, name = r.primary_artists[0] || '', caps = SEARCH_CAPS || {};
  if (!name) return `<div class="card"><p class="muted">Add a primary artist in step 1 first.</p></div>`;
  const rows = Object.keys(PLAT).map(p => {
    const c = r.artist_profiles[p] || { mode: '' }, s = W.searches[p], can = !!caps[p];
    const head = `<div class="muted small" style="margin-bottom:8px">Find <b>${esc(name)}</b> on ${PLAT[p].n}${can ? '' : ' — paste the artist link, or choose a new profile'}</div>`;
    const search = can ? `<div class="split sr-row"><input data-sq="${p}" data-enter="[data-search=&quot;${p}&quot;]" value="${esc(W.searchQ?.[p] ?? name)}" aria-label="Search ${PLAT[p].n}" placeholder="Artist name"><button class="btn sm pri" data-search="${p}">${W.searching === p ? 'Searching…' : 'Search'}</button></div>` : '';
    const chosen = c.mode === 'existing' && c.url ? `<div class="okline">${ic('check')}<span>Linked: <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.name || c.url)}</a></span> <button class="lnk" data-pclear="${p}">change</button></div>`
      : c.mode === 'new' ? `<div class="okline new">${ic('plus')}<span>New ${PLAT[p].n} profile will be created. After the release is live we find the link automatically and add it to the artist profile.</span> <button class="lnk" data-pclear="${p}">change</button></div>` : '';
    const body = chosen || `${search}${can ? resultsList(p, s || [], c.id, 'data-pick', 'data-pnew', !!s, (W.busyS || {})[p]) : ''}
      <div class="paste-row"><label class="f"><span>${can ? '…or paste' : 'Paste'} ${PLAT[p].n} artist link</span><input data-purl="${p}" value="${esc(c.url || '')}" placeholder="${esc(LINK_HINT[p] || 'https://')}" inputmode="url" autocomplete="off"></label>${p === 'spotify' ? SP_HINT : ''}</div>
      ${can ? '' : `<button class="btn sm ghost" data-pnew="${p}">No ${PLAT[p].n} profile yet — create a new one</button>`}`;
    return `<div class="profile-row"><div class="plat"><span class="dot" style="background:${PLAT[p].c}">${PLAT[p].l}</span>${PLAT[p].n}</div><div>${head}${body}</div></div>`;
  }).join('');
  return `<div class="card"><h3>Artist store profiles <small>so your song lands on the right artist page</small></h3>${rows}</div>`;
}
function wireWizard() {
  const r = W.r, main = $('#main');
  main.querySelectorAll('[data-go]').forEach(b => { b.tabIndex = 0; b.setAttribute('role', 'button'); b.onclick = () => goStep(+b.dataset.go); b.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); goStep(+b.dataset.go); } }; });
  if (W.step === 0) {
    bindInputs(main, r);
    const wo = $('#wown'); if (wo) wo.onchange = async () => { r.owner_id = wo.value ? +wo.value : null; r.label_id = null; await loadWizardLabels(); drawWizard(); };
    const wl = $('#wlab'); if (wl) wl.onchange = () => {
      if (wl.value === 'new') { wl.value = r.label_id || ''; return newLabelModal(IS_ADMIN ? (r.owner_id || S.me.id) : null, async l => { if (l.status === 'approved') r.label_id = l.id; await loadWizardLabels(); drawWizard(); }); }
      r.label_id = +wl.value; r.label = (W.labels.find(l => l.id === r.label_id) || {}).name || r.label;
    };
  }
  if (W.step === 0) { main.querySelectorAll('[data-upc]').forEach(c => c.onclick = () => { collect(); r.upc_mode = c.dataset.upc; drawWizard(); }); }
  if (W.step === 1) {
    if (!SEARCH_CAPS) { searchCaps().then(() => { if (W.step === 1) drawWizard(); }); }
    main.querySelectorAll('[data-search]').forEach(b => b.onclick = async () => { const p = b.dataset.search, q = $(`[data-sq="${p}"]`).value.trim(); if (q.length < 2) return; W.searchQ = W.searchQ || {}; W.searchQ[p] = q; W.searching = p; drawWizard(); try { const sr = await api(`/api/artists/search-profiles?platform=${p}&q=${encodeURIComponent(q)}`); W.searches[p] = sr.results; W.busyS = W.busyS || {}; W.busyS[p] = !!sr.busy; W.searching = null; drawWizard(); } catch (e) { W.searching = null; drawWizard(e); } });
    const act = (sel, fn) => main.querySelectorAll(sel).forEach(b => { b.onclick = () => fn(b); b.onkeydown = e => { if (e.target.closest && e.target.closest('[data-noselect]')) return; if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(b); } }; });
    act('[data-pick]', b => { const [p, i] = b.dataset.pick.split(':'), x = W.searches[p][+i]; r.artist_profiles[p] = { mode: 'existing', id: x.id, url: x.url, name: x.name }; drawWizard(); });
    act('[data-pnew]', b => { r.artist_profiles[b.dataset.pnew] = { mode: 'new' }; drawWizard(); });
    act('[data-pclear]', b => { delete r.artist_profiles[b.dataset.pclear]; drawWizard(); });
    main.querySelectorAll('[data-purl]').forEach(el => { el.onchange = () => { const p = el.dataset.purl, v = el.value.trim(); const pv = PV_CACHE[p + '|' + v]; if (v) r.artist_profiles[p] = { mode: 'existing', url: v, id: (pv && pv.id) || '', name: (pv && pv.name) || '' }; else delete r.artist_profiles[p]; }; wirePreview(el, el.dataset.purl); });
    main.querySelectorAll('[data-noselect]').forEach(a => a.addEventListener('click', e => e.stopPropagation()));
  }
  if (W.step === 2) {
    main.querySelectorAll('[data-tr]').forEach(card => {
      const t = r.tracks[+card.dataset.tr]; bindInputs(card, t);
      card.querySelectorAll('[data-isrc]').forEach(c => c.onclick = () => { collect(); t.isrc_mode = c.dataset.isrc; drawWizard(); });
      const rm = card.querySelector('[data-rm]'); if (rm) rm.onclick = () => { collect(); r.tracks.splice(+rm.dataset.rm, 1); drawWizard(); };
    });
    $('#addtr').onclick = () => { collect(); r.tracks.push(blankTrack()); drawWizard(); };
  }
  if (W.step === 3) {
    bindInputs(main, r);
    main.querySelectorAll('[data-store]').forEach(c => c.onclick = () => { const s = c.dataset.store; r.stores = r.stores.includes(s) ? r.stores.filter(x => x !== s) : [...r.stores, s]; drawWizard(); });
    $('#sall').onclick = () => { r.stores = r.stores.length === S.ref.store_catalog.length ? [] : S.ref.store_catalog.map(s => s.id); drawWizard(); };
    main.querySelectorAll('[data-yn]').forEach(b => b.onclick = () => { r[b.dataset.yn] = b.dataset.v === '1'; drawWizard(); });
    $('#tall').onclick = () => { if (r.excluded_territories.length || W.blockOpen) { r.excluded_territories = []; W.blockOpen = false; } else W.blockOpen = true; r.territories = ['WORLD']; drawWizard(); };
    const tb = $('#tblock'); if (tb) tb.onclick = () => { W.blockOpen = true; drawWizard(); };
    main.querySelectorAll('[data-block]').forEach(c => c.onchange = () => { const k = c.dataset.block; r.excluded_territories = c.checked ? [...new Set([...r.excluded_territories, k])] : r.excluded_territories.filter(x => x !== k); r.territories = ['WORLD']; drawWizard(); });
    main.querySelectorAll('[data-unblock]').forEach(c => c.onclick = () => { r.excluded_territories = r.excluded_territories.filter(x => x !== c.dataset.unblock); drawWizard(); });
    const cq = $('#cq'); if (cq) { cq.oninput = () => { W.cq = cq.value; const q = cq.value.trim().toLowerCase(); main.querySelectorAll('.clist .crow').forEach(row => { row.style.display = !q || row.dataset.n.includes(q) || row.dataset.c === q ? '' : 'none'; }); }; }
  }
  if (W.step === 4 && W.id) {
    $('#art').onchange = e => { const f = e.target.files[0]; if (!f) return; uploadFile(`/api/releases/${W.id}/artwork`, f, 'art', $('#artbar'), $('#artmsg'), 36, x => { $('#artmsg').innerHTML = `<div class="okbox">Artwork OK — ${x.width}×${x.height}px</div>`; const p = $('#artprev'); p.src = `/api/releases/${W.id}/cover?v=${Date.now()}`; }, () => { e.target.value = ''; }); };
    main.querySelectorAll('[data-audio]').forEach(el => el.onchange = e => { const f = e.target.files[0], n = el.dataset.audio; if (!f) return; uploadFile(`/api/releases/${W.id}/tracks/${n}/audio`, f, 'au' + n, $('#aubar' + n), $('#audmsg' + n), 600, async x => { const tr = W.r.tracks[n - 1]; if (tr) { tr.audio_file = 'yes'; tr.audio_format = x.format; } drawWizard(); const m = $('#audmsg' + n); if (m) m.innerHTML = `<div class="okbox">Track ${n}: ${esc(x.format.toUpperCase())} uploaded (${(x.size / 1048576).toFixed(1)} MB). Checking it against the catalog…</div>`; }, () => { e.target.value = ''; }); });
  }
  if (W.step === 5 && W.id) pitchForm($('#pitchbox'), W.id, true);
  if (W.step === 6) review();
  const save = $('#save'); if (save) save.onclick = () => saveRelease(true);
  $('#back').onclick = () => { if (history.state && history.state.ws != null && W.step > 0) history.back(); else goStep(W.step - 1); };
  const nx = $('#next'); if (nx) nx.onclick = async () => { collect(); if (W.step === 3 || (W.step === 4 && !W.id)) return saveRelease(true); if (W.step === 4 && W.id) { await saveRelease(false); } goStep(W.step + 1); };
}
function collect() {
  if (W.step !== 2) return;
  W.r.tracks.forEach((t, i) => { const card = $(`[data-tr="${i}"]`); if (!card) return; const w = t.writers[0] || (t.writers[0] = { role: 'composer', collecting: true }); w.name = card.querySelector('[data-k=w_name]').value; w.ipi = card.querySelector('[data-k=w_ipi]').value; w.share = +card.querySelector('[data-k=w_share]').value || 100; delete t.w_name; delete t.w_ipi; delete t.w_share; });
}
function payload() {
  const r = W.r, keep = ['title', 'version', 'release_type', 'primary_artists', 'featured_artists', 'label', 'genre', 'subgenre', 'language', 'release_date', 'release_time', 'timezone', 'original_release_date', 'preorder_enabled', 'preorder_date', 'p_line', 'c_line', 'upc_mode', 'upc', 'stores', 'territories', 'excluded_territories', 'youtube_content_id', 'facebook_content_id', 'owner_id', 'label_id'];
  const o = {}; keep.forEach(k => o[k] = r[k]);
  o.artist_profiles = {}; Object.entries(r.artist_profiles || {}).forEach(([p, c]) => { if (c && c.mode) o.artist_profiles[p] = { mode: c.mode, id: c.id || '', url: c.url || '', name: c.name || '' }; });
  o.tracks = r.tracks.map(t => ({ title: t.title, version: t.version || '', isrc_mode: t.isrc_mode, isrc: t.isrc || '', iswc: t.iswc || '', artists: t.artists || [], writers: (t.writers || []).filter(w => w.name).map(w => ({ name: w.name, role: w.role || 'composer', share: +w.share || 100, ipi: w.ipi || '', pro: w.pro || '', collecting: w.collecting !== false })), credits: t.credits || [], lyrics: t.lyrics || '', explicit: !!t.explicit, content_disclosure: !!t.content_disclosure, language: t.language || '', youtube_url: t.youtube_url || '' }));
  return o;
}
async function saveRelease(advance) {
  try {
    const res = W.id ? await api('/api/releases/' + W.id, { method: 'PUT', json: payload() }) : await api('/api/releases', { method: 'POST', json: payload() });
    W.id = res.id; W.r.tracks = res.tracks.map(t => Object.assign(blankTrack(), t)); W.r.artist_profiles = res.artist_profiles || {};
    toast('Draft saved'); if (advance) goStep(W.step + 1);
  } catch (e) { drawWizard(e); throw e; }
}
async function review() {
  const box = $('#rev');
  try {
    const v = await api(`/api/releases/${W.id}/validate`, { method: 'POST' });
    box.innerHTML = `<h3>Review</h3>${v.ok ? '<div class="okbox">Everything looks good. Submit to send it ' + (IS_ADMIN ? 'to our delivery network' : '') + ' for review.</div>' : `<div class="warnbox"><b>Fix these first:</b><br>${v.errors.map(esc).join('<br>')}</div>`}
      <div class="split"><a class="btn" href="#/releases/${W.id}">Open release page</a><button class="btn pri" id="fin" ${v.ok ? '' : 'disabled'}>${ic('send', '#fff')}Submit to stores</button></div>`;
    $('#fin').onclick = async () => { try { await api(`/api/releases/${W.id}/submit`, { method: 'POST' }); toast('Submitted for review'); const id = W.id; W = null; location.hash = '#/releases/' + id; } catch (e) { box.insertAdjacentHTML('afterbegin', errBox(e)); } };
  } catch (e) { box.innerHTML = W.id ? errBox(e) : '<p class="muted">Save the release first.</p>'; }
}

/* ---------------- catalog / analytics ---------------- */
PAGES.catalog = async (arg, params) => {
  const lb = params.get('label') || '';
  const [rows, labels] = await Promise.all([api('/api/catalog/tracks' + (lb ? '?label_id=' + encodeURIComponent(lb) : '')), api('/api/labels')]);
  $('#main').innerHTML = header(IS_ADMIN ? 'Catalog' : 'My Catalog', `${rows.length} tracks`, `<select id="clab" style="width:auto"><option value="">All labels</option>${labels.map(l => `<option value="${l.id}" ${String(l.id) === lb ? 'selected' : ''}>${esc(l.name)}${IS_ADMIN && l.owner_name ? ' — ' + esc(l.owner_name) : ''}</option>`).join('')}</select>`) + `<div style="margin-bottom:14px">${searchBox('Search song, release, ISRC or UPC')}</div><div class="card"><div class="scroll"><table class="tbl"><tr><th>Track</th><th>Release</th><th>Label</th><th>ISRC</th><th>UPC</th><th>Status</th><th class="num">Streams</th></tr>` +
    rows.map(t => `<tr><td><div class="rel">${cover(t.release_id)}<div><b title="${esc(t.title)}">${esc(t.title)}</b><small>${esc((t.primary_artists || []).join(', '))}</small></div></div></td><td><a href="#/releases/${t.release_id}">${esc(t.release_title)}</a></td><td class="small">${t.label_id ? `<a href="#/labels/${t.label_id}">${esc(t.label)}</a>` : esc(t.label)}</td><td class="small">${esc(t.isrc || 'auto')}</td><td class="small">${esc(t.upc || 'auto')}</td><td>${pill(t.release_status)}</td><td class="num">${num(t.streams)}</td></tr>`).join('') + '</table></div></div>';
  $('#clab').onchange = e => { location.hash = '#/catalog' + (e.target.value ? '?label=' + e.target.value : ''); }; wireSearch();
};
PAGES.analytics = async (arg, params) => {
  const u = params.get('user') || '', lb = params.get('label') || '';
  const users = IS_ADMIN ? await api('/api/users') : [];
  const labels = await api('/api/labels');
  const aq = new URLSearchParams(); if (u) aq.set('owner_id', u); if (lb) aq.set('label_id', lb);
  const a = await api('/api/analytics' + (aq.toString() ? '?' + aq : ''));
  const go = (u2, l2) => { const q = new URLSearchParams(); if (u2) q.set('user', u2); if (l2) q.set('label', l2); location.hash = '#/analytics' + (q.toString() ? '?' + q : ''); };
  const flags = { US: '🇺🇸', GB: '🇬🇧', IN: '🇮🇳', CA: '🇨🇦', DE: '🇩🇪', BD: '🇧🇩', AU: '🇦🇺' };
  const maxc = Math.max(...a.by_country.map(c => c.streams), 1);
  $('#main').innerHTML = header('Analytics', IS_ADMIN ? `Streams and ${a.money_basis} revenue` : 'Your streams and earnings', (IS_ADMIN ? `<select id="uf" style="width:auto"><option value="">All artists</option>${users.map(x => `<option value="${x.id}" ${String(x.id) === u ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>` : '') + `<select id="alab" style="width:auto"><option value="">All labels</option>${labels.map(l => `<option value="${l.id}" ${String(l.id) === lb ? 'selected' : ''}>${esc(l.name)}${IS_ADMIN && l.owner_name ? ' — ' + esc(l.owner_name) : ''}</option>`).join('')}</select>`) + lagNote() +
    `<div class="grid"><div class="grid g4">${kpi('Streams', short(a.totals.streams), 'chart', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi(IS_ADMIN ? 'Gross revenue' : 'Your earnings', money(a.totals.revenue_cents), 'coin', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}${kpi('Stores', a.by_store.length, 'disc', 'linear-gradient(135deg,#22d3ee,#3b82f6)')}${kpi('Countries', a.by_country.length, 'users', 'linear-gradient(135deg,#ffb35c,#f97316)')}</div>
    <div class="card tilt"><h3>Daily streams</h3>${areaChart(a.by_day, 'streams')}</div>
    <div class="grid g2"><div class="card tilt"><h3>Revenue by store</h3>${barChart(a.by_store.slice(0, 7), 'revenue_cents', 'name')}</div>
    <div class="card tilt"><h3>Top countries</h3>${a.by_country.map(c => `<div style="margin:10px 0"><div class="split small"><span>${flags[c.country] || ''} ${esc(c.country)}</span><b>${num(c.streams)}</b></div><div style="height:9px;border-radius:9px;background:rgba(255,255,255,.06);overflow:hidden"><div style="height:100%;width:${c.streams / maxc * 100}%;background:var(--grad);border-radius:9px;box-shadow:0 0 12px rgba(255,79,163,.6)"></div></div></div>`).join('')}</div></div>
    <div class="card"><h3>Top releases</h3><table class="tbl"><tr><th>Release</th><th class="num">Streams</th><th class="num">Revenue</th></tr>${a.top_releases.map(t => `<tr><td><div class="rel">${cover(t.id)}<b>${esc(t.title)}</b></div></td><td class="num">${num(t.streams)}</td><td class="num">${money(t.revenue_cents)}</td></tr>`).join('')}</table></div></div>`;
  const uf = $('#uf'); if (uf) uf.onchange = () => go(uf.value, lb);
  $('#alab').onchange = e => go(u, e.target.value);
};

/* ---------------- accounting ---------------- */
PAGES.accounting = async () => {
  const s = await api('/api/accounting/summary');
  const pays = await api('/api/payouts');
  if (!IS_ADMIN) {
    const st = await api('/api/accounting/statement');
    $('#main').innerHTML = header('Earnings', 'What your music earned, month by month', `<button class="btn" id="csv">Download CSV</button><a class="btn pri" href="#/wallet">Withdraw</a>`) + lagNote() +
      `<div class="grid"><div class="grid g3">${kpi('Total earned', money(s.totals.user_cents), 'coin', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi('Paid to you', money(s.totals.paid_cents), 'check', 'linear-gradient(135deg,#22c55e,#16a34a)')}${kpi('Available to withdraw', money(s.totals.available_cents), 'wallet', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}</div>
      <div class="card tilt"><h3>Monthly earnings <small>bars = earnings · line = streams</small></h3>${comboChart(s.months.slice(-12), 'user_cents', 'streams', { barA: '#8b5cf6', barB: '#6d28d9', line: '#22d3ee', id: 'cs' })}</div>
      <div class="card"><h3>Statement</h3><div class="scroll"><table class="tbl"><tr><th>Month</th><th>Release</th><th>Store</th><th class="num">Streams</th><th class="num">Your earnings</th></tr>${st.map(x => `<tr><td>${x.month}</td><td>${esc(x.release)}</td><td>${esc(x.store)}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.user_cents)}</td></tr>`).join('')}</table></div></div>
      <div class="card"><h3>Payments received</h3><table class="tbl"><tr><th>Date</th><th>Method</th><th>Reference</th><th class="num">Amount</th></tr>${pays.map(p => `<tr><td>${esc(p.paid_at)}</td><td>${esc(p.method)}</td><td>${esc(p.reference)}</td><td class="num">${money(p.amount_cents)}</td></tr>`).join('') || '<tr><td colspan=4 class="muted">No payments yet</td></tr>'}</table></div></div>`;
  } else {
    const t = s.totals;
    $('#main').innerHTML = header('Accounting', 'Every dollar: gross in, your cut, what each artist is owed', `<button class="btn" id="csv">Export CSV</button><button class="btn pri" id="ing">Sync earnings</button>`) +
      `<div class="grid"><div class="grid g4">${kpi('Gross revenue', money(t.gross_cents), 'coin', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi('You keep (admin cut)', money(t.admin_cents), 'wallet', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}${kpi('Paid to artists', money(t.paid_cents), 'check', 'linear-gradient(135deg,#22c55e,#16a34a)')}${kpi('Still owed', money(t.balance_cents), 'users', 'linear-gradient(135deg,#ffb35c,#f97316)')}</div>
      <div class="card tilt"><h3>Monthly split <small>bars = gross · line = your cut</small></h3>${comboChart(s.months.slice(-12), 'gross_cents', 'admin_cents', { id: 'ca' })}</div>
      <div class="card"><h3>Per artist breakdown</h3><div class="scroll"><table class="tbl"><tr><th>Artist</th><th class="num">Your cut</th><th class="num">Streams</th><th class="num">Gross</th><th class="num">You keep</th><th class="num">Their share</th><th class="num">Paid</th><th class="num">Balance owed</th><th></th></tr>
      ${s.users.map(u => `<tr><td><b>${esc(u.name)}</b><div class="muted small">${esc(u.artist_name)}</div></td><td class="num">${u.admin_cut_pct}%</td><td class="num">${num(u.streams)}</td><td class="num">${money(u.gross_cents)}</td><td class="num">${money(u.admin_cents)}</td><td class="num">${money(u.user_cents)}</td><td class="num">${money(u.paid_cents)}</td><td class="num"><b>${money(u.balance_cents)}</b></td><td><button class="btn sm pri" data-pay="${u.user_id}" data-bal="${u.balance_cents}" data-n="${esc(u.name)}" ${u.balance_cents > 0 ? '' : 'disabled'}>Mark paid</button></td></tr>`).join('')}
      <tr><td><b>Total</b></td><td></td><td class="num"><b>${num(t.streams)}</b></td><td class="num"><b>${money(t.gross_cents)}</b></td><td class="num"><b>${money(t.admin_cents)}</b></td><td class="num"><b>${money(t.user_cents)}</b></td><td class="num"><b>${money(t.paid_cents)}</b></td><td class="num"><b>${money(t.balance_cents)}</b></td><td></td></tr></table></div></div>
      <div class="card"><h3>Payout history</h3><table class="tbl"><tr><th>Date</th><th>Artist</th><th>Method</th><th>Reference</th><th class="num">Amount</th></tr>${pays.map(p => `<tr><td>${esc(p.paid_at)}</td><td>${esc(p.name)}</td><td>${esc(p.method)}</td><td>${esc(p.reference)}</td><td class="num">${money(p.amount_cents)}</td></tr>`).join('') || '<tr><td colspan=5 class="muted">No payouts yet</td></tr>'}</table></div></div>`;
    $('#ing').onclick = async () => { const r = await api('/api/admin/ingest', { method: 'POST', json: { days: 90 } }); toast(`Synced: ${r.rows_new} new rows (${r.source})`); route(); };
    document.querySelectorAll('[data-pay]').forEach(b => b.onclick = () => payModal(+b.dataset.pay, +b.dataset.bal, b.dataset.n));
  }
  $('#csv').onclick = async () => { const txt = await api('/api/accounting/export.csv'); const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], { type: 'text/csv' })); a.download = 'ds-music-portal-statement.csv'; a.click(); };
};
let MODAL_N = 0;
function modal(html) {
  const m = document.createElement('div'); m.className = 'modal-bg'; m.dataset.mid = 'm' + (++MODAL_N) + '-' + Date.now();
  m.innerHTML = `<div class="modal" role="dialog" aria-modal="true" tabindex="-1">${html}</div>`;
  const prev = document.activeElement;
  m._close = fromHistory => {
    if (!m.isConnected) return; Element.prototype.remove.call(m);
    if (prev && prev.isConnected && prev.focus) { try { prev.focus({ preventScroll: true }); } catch (e) { } }
    if (!fromHistory) setTimeout(() => { if (history.state && history.state.m === m.dataset.mid) history.back(); }, 0);
  };
  m.remove = () => m._close(false);
  m.onclick = e => { if (e.target === m) m.remove(); };
  document.body.appendChild(m); pushHistory({ m: m.dataset.mid });
  setTimeout(() => {
    if (!m.isConnected || m.contains(document.activeElement)) return;
    const f = matchMedia('(hover: hover)').matches && m.querySelector('input:not([type=hidden]):not([type=checkbox]):not([disabled]),textarea,select');
    (f || m.querySelector('.modal')).focus({ preventScroll: true });
  }, 30);
  return m;
}
function payModal(uid, bal, name) {
  const m = modal(`<h2>Record payment to ${esc(name)}</h2><p class="muted">Send the money yourself (UPI / bank / PayPal), then record it here. Owed: <b>${money(bal)}</b></p><div id="pe"></div>
  <div class="row"><label class="f"><span>Amount (USD)</span><input id="pa" type="number" step="0.01" value="${(bal / 100).toFixed(2)}"></label><label class="f"><span>Method</span><input id="pm" value="UPI"></label><label class="f"><span>Transaction reference</span><input id="pr"></label></div>
  <label class="f"><span>Note</span><input id="pn"></label><div class="split"><button class="btn" id="pc">Cancel</button><button class="btn pri" id="pok">Save payment</button></div>`);
  $('#pc', m).onclick = () => m.remove();
  $('#pok', m).onclick = async () => { try { await api('/api/payouts', { method: 'POST', json: { user_id: uid, amount: +$('#pa', m).value, method: $('#pm', m).value, reference: $('#pr', m).value, note: $('#pn', m).value } }); m.remove(); toast('Payment recorded'); route(); } catch (e) { $('#pe', m).innerHTML = errBox(e); } };
}

if (IS_ADMIN) PAGES.earnings = async () => {
  const s = await api('/api/accounting/summary'), an = await api('/api/analytics');
  const t = s.totals;
  $('#main').innerHTML = header('Earnings', IS_ADMIN ? 'Revenue reported by the stores, before and after your cut' : 'What your music earned') + lagNote() +
    `<div class="grid"><div class="grid g3">${kpiCard(IS_ADMIN ? 'Gross revenue' : 'Total earned', money(IS_ADMIN ? t.gross_cents : t.user_cents), 'all time', 'up', 'linear-gradient(135deg,#5b8cff,#8b5cf6)')}${kpiCard(IS_ADMIN ? 'You keep' : 'Paid to you', money(IS_ADMIN ? t.admin_cents : t.paid_cents), IS_ADMIN ? 'your share across all users' : '', 'up', 'linear-gradient(135deg,#ff4f8b,#ff7a59)')}${kpiCard(IS_ADMIN ? 'Artists\u2019 share' : 'Available', money(IS_ADMIN ? t.user_cents : t.available_cents), '', 'warn', 'linear-gradient(135deg,#ffb347,#ff8c1a)')}</div>
    <div class="card tilt"><h3>Monthly revenue <small>${IS_ADMIN ? 'gross' : 'your earnings'}</small></h3>${comboChart(s.months.slice(-12), IS_ADMIN ? 'gross_cents' : 'user_cents', 'streams', { id: 'ce' })}</div>
    <div class="grid g2"><div class="card"><h3>By store</h3><table class="tbl compact"><tr><th>Store</th><th class="num">Streams</th><th class="num">Revenue</th></tr>${an.by_store.map(x => `<tr><td>${esc(x.name || x.store)}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.revenue_cents)}</td></tr>`).join('')}</table></div>
    <div class="card"><h3>By country</h3><table class="tbl compact"><tr><th>Country</th><th class="num">Streams</th><th class="num">Revenue</th></tr>${an.by_country.map(x => `<tr><td>${flag(x.country)} ${esc(countryName(x.country))}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.revenue_cents)}</td></tr>`).join('')}</table></div></div></div>`;
}; /* end role-only page */
PAGES.payouts = async () => {
  const pays = await api('/api/payouts');
  if (!IS_ADMIN) {
    const s = await api('/api/accounting/summary');
    $('#main').innerHTML = header('Payment History', `Available to withdraw: ${money(s.totals.available_cents)}`, '<a class="btn pri" href="#/wallet">Withdraw</a>') +
      `<div class="card"><table class="tbl"><tr><th>Date</th><th>Method</th><th>Reference</th><th class="num">Amount</th><th>Status</th></tr>${pays.map(p => `<tr><td>${esc(fmtDate(p.paid_at))}</td><td>${esc(p.method)}</td><td>${esc(p.reference)}</td><td class="num">${money(p.amount_cents)}</td><td><span class="pill s-paid">Paid</span></td></tr>`).join('')}${s.totals.pending_cents > 0 ? `<tr><td>Requested</td><td></td><td></td><td class="num">${money(s.totals.pending_cents)}</td><td><span class="pill s-due">Processing</span></td></tr>` : ''}</table></div>`;
    return;
  }
  const s = await api('/api/accounting/summary');
  const owed = s.users.filter(u => u.balance_cents > 0);
  $('#main').innerHTML = header('Payouts', 'Pay your artists yourself (UPI / bank / PayPal), then record it here') +
    `<div class="grid"><div class="card"><h3>To pay <small>${owed.length} user${owed.length === 1 ? '' : 's'} · ${money(s.totals.balance_cents)}</small></h3><table class="tbl"><tr><th>Artist</th><th>Payout method</th><th class="num">Balance owed</th><th></th></tr>${owed.map(u => `<tr><td><b>${esc(u.name)}</b><div class="muted small">${esc(u.email)}</div></td><td>${esc(u.payout_method || '—')}</td><td class="num">${money(u.balance_cents)}</td><td><button class="btn sm pri" data-pay="${u.user_id}" data-bal="${u.balance_cents}" data-n="${esc(u.name)}">Mark paid</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">Everyone is paid up</td></tr>'}</table></div>
    <div class="card"><h3>Payout history</h3><table class="tbl"><tr><th>Date</th><th>Artist</th><th>Method</th><th>Reference</th><th class="num">Amount</th></tr>${pays.map(p => `<tr><td>${esc(fmtDate(p.paid_at))}</td><td>${esc(p.name)}</td><td>${esc(p.method)}</td><td>${esc(p.reference)}</td><td class="num">${money(p.amount_cents)}</td></tr>`).join('') || '<tr><td colspan="5" class="muted">No payouts yet</td></tr>'}</table></div></div>`;
  document.querySelectorAll('[data-pay]').forEach(b => b.onclick = () => payModal(+b.dataset.pay, +b.dataset.bal, b.dataset.n));
};
PAGES.statements = async (arg, params) => {
  let uid = '', picker = '';
  if (IS_ADMIN) {
    const us = await api('/api/users'); uid = params.get('u') || (us[0] && us[0].id) || '';
    picker = `<select id="stu" style="width:auto">${us.map(u => `<option value="${u.id}" ${String(u.id) === String(uid) ? 'selected' : ''}>${esc(u.name)}</option>`).join('')}</select>`;
  }
  const st = uid || !IS_ADMIN ? await api('/api/accounting/statement' + (uid ? '?user_id=' + encodeURIComponent(uid) : '')) : [];
  $('#main').innerHTML = header('Statements', 'Monthly earnings per release and store', `${picker}<button class="btn" id="csv">Download CSV</button>`) +
    `<div class="card"><div class="scroll"><table class="tbl"><tr><th>Month</th><th>Release</th><th>Store</th><th class="num">Streams</th><th class="num">${IS_ADMIN ? 'Gross' : 'Your earnings'}</th></tr>${st.map(x => `<tr><td>${esc(x.month)}</td><td>${esc(x.release)}</td><td>${esc(x.store)}</td><td class="num">${num(x.streams)}</td><td class="num">${money(IS_ADMIN ? x.gross_cents : x.user_cents)}</td></tr>`).join('') || '<tr><td colspan="5" class="muted">No earnings yet</td></tr>'}</table></div></div>`;
  const su = $('#stu'); if (su) su.onchange = () => { location.hash = '#/statements?u=' + su.value; };
  $('#csv').onclick = async () => { const txt = await api('/api/accounting/export.csv' + (uid ? '?user_id=' + encodeURIComponent(uid) : '')); const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], { type: 'text/csv' })); a.download = 'ds-music-portal-statement.csv'; a.click(); };
};
const KIND_IC = { returned: 'repeat', info: 'shield', live: 'check', approved: 'check', store: 'disc', match: 'repeat', review: 'disc', reply: 'send' };
PAGES.inbox = async () => {
  const d = await api('/api/notifications');
  const rq = IS_ADMIN ? await api('/api/admin/store-requests').catch(() => []) : [];
  $('#main').innerHTML = header('Inbox', IS_ADMIN ? 'Review results, store requests and artist replies' : 'Updates about your releases from ' + BN() + '', d.unread ? `<button class="btn" id="rdall">Mark all as read</button>` : '') +
    (IS_ADMIN ? `<div class="card"><h3>Open store requests <small>${rq.length}</small></h3>${rq.length ? `<div class="scroll"><table class="tbl compact"><tr><th>Release</th><th>Artist</th><th>Request</th><th>Status</th></tr>${rq.map(e => `<tr><td><a href="#/releases/${e.release_id}">${esc(e.title)}</a></td><td>${esc(e.owner_name)}</td><td class="small">${esc(e.message)}</td><td>${e.status === 'artist_replied' ? '<span class="pill s-review_accepted">Artist replied</span>' : '<span class="pill s-needs_documentation">Waiting for artist</span>'}</td></tr>`).join('')}</table></div>` : '<p class="muted">Nothing waiting.</p>'}</div>` : '') +
    `<div class="card ${IS_ADMIN ? 'mt' : ''}"><div class="inbox">${d.items.map(n => `<a class="inbox-row ${n.read_at ? '' : 'unread'}" href="${n.release_id ? '#/releases/' + n.release_id : /label/i.test(n.title) ? '#/labels' : /profile/i.test(n.title) ? '#/artists' : '#/inbox'}" data-nid="${n.id}"><span class="ib-ic k-${esc(n.kind)}">${ic(KIND_IC[n.kind] || 'bell')}</span><span class="ib-tx"><b>${esc(n.title)}</b><small>${esc(n.text || '')}</small></span><span class="ib-at small muted">${esc(fmtDate(n.created_at))}</span></a>`).join('') || '<p class="muted">No messages yet. You will see review results and store updates here.</p>'}</div></div>`;
  const ra = $('#rdall'); if (ra) ra.onclick = async () => { await api('/api/notifications/read', { method: 'POST', json: {} }); route(); };
  document.querySelectorAll('[data-nid]').forEach(a => a.addEventListener('click', () => { api('/api/notifications/read', { method: 'POST', json: { ids: [+a.dataset.nid] } }).catch(() => { }); }));
};
/* ---------- settings: language, email notifications; admin: branding, email delivery ---------- */
async function drawExtraSettings() {
  const box = $('#xset'); if (!box) return;
  const [langs, ep] = await Promise.all([api('/api/i18n/languages'), api('/api/me/email-prefs')]);
  const L = langs.items.slice().sort((a, b) => (b.translated - a.translated) || a.name.localeCompare(b.name));
  const cur = (S.me && S.me.language) || '';
  const opt = (sel, withDef) => (withDef ? `<option value="">Company default (${esc((langs.items.find(l => l.code === langs.default) || {}).native || 'English')})</option>` : '') +
    L.map(l => `<option value="${l.code}" ${l.code === sel ? 'selected' : ''} data-noi18n>${esc(l.native)}${l.native !== l.name ? ' — ' + esc(l.name) : ''}${l.translated ? '' : ' *'}</option>`).join('');
  const sw = (id, on, locked) => `<button class="switch ${on ? 'on' : ''}" data-ep="${id}" role="switch" aria-checked="${on}" ${locked ? 'disabled' : ''}><i></i></button>`;
  let html = `<div class="card"><h3>Language</h3><p class="muted small">The dashboard is shown in this language. Languages marked * are not translated yet and show English for now.</p>
    <label class="f"><span>My language</span><select id="mylang" data-noi18n>${opt(cur, true)}</select></label>
    ${countrySelect('mycountry', 'My country', (S.me && S.me.country) || '')}
    ${IS_ADMIN ? `<label class="f"><span>Default language for everyone</span><select id="deflang" data-noi18n>${opt(langs.default, false)}</select></label>` : ''}</div>
    <div class="card"><h3>Email notifications</h3><p class="muted small">Choose which emails you get. Security emails (password reset, password changed) are always sent.</p>
    ${ep.items.map(i => `<label class="switch-row"><span>${esc(i.label)}${i.locked ? ' <small class="muted">(always on)</small>' : ''}</span>${sw(i.kind, i.enabled, i.locked)}</label>`).join('')}<div id="epe"></div></div>`;
  if (IS_ADMIN) {
    const b = await api('/api/branding'), log = await api('/api/admin/email-log?limit=50');
    html += `<div class="card"><h3>Branding <small>your company name and logo, shown everywhere</small></h3><div id="bre"></div>
      <div class="brand-prev">${logoHTML(56)}<div><b>${esc(b.name)}</b><div class="muted small">${esc(b.tagline || '')}</div></div></div>
      <label class="f"><span>Company name</span><input id="bn" maxlength="60" value="${esc(b.name)}" data-noi18n></label>
      <label class="f"><span>Tagline</span><input id="btg" maxlength="120" value="${esc(b.tagline || '')}" data-noi18n></label>
      <label class="f"><span>Support email (shown to artists and used as reply-to)</span><input id="bse" type="email" value="${esc(b.support_email || '')}" data-noi18n></label>
      <div class="row"><label class="f"><span>Main colour</span><input id="bc1" type="color" value="${esc(b.color1)}"></label><label class="f"><span>Second colour</span><input id="bc2" type="color" value="${esc(b.color2)}"></label></div>
      <button class="btn pri" id="bsave">Save branding</button>
      <h3 class="mt">Logo</h3><p class="muted small">PNG, JPG, WEBP or SVG, up to 2 MB. A square logo looks best.</p>
      <div class="split"><input type="file" id="blogo" accept="image/png,image/jpeg,image/webp,image/svg+xml">${b.logo_url ? '<button class="btn sm ghost" id="blogox">Remove logo</button>' : ''}</div>
      <h3 class="mt">Browser icon (favicon)</h3><p class="muted small">Optional, up to 512 KB. The logo is used when this is empty.</p>
      <div class="split"><input type="file" id="bfav" accept="image/png,image/jpeg,image/webp,image/svg+xml,image/x-icon">${b.favicon_url && b.favicon_url.includes('/favicon') ? '<button class="btn sm ghost" id="bfavx">Remove icon</button>' : ''}</div></div>
      <div class="card"><h3>Email delivery <small>${log.mail.mode === 'live' ? 'sending from ' + esc(log.mail.from) : 'test mode — emails are saved in the log, not sent'}</small></h3><div id="ete"></div>
      ${log.mail.mode === 'live' ? '' : '<p class="muted small">To send real emails, set the SMTP settings on the server (see the setup guide) and restart.</p>'}
      <button class="btn" id="etest">${ic('send')}Send test email to me</button>
      <h3 class="mt">Email log</h3><div class="scroll"><table class="tbl compact"><tr><th>When</th><th>To</th><th>Subject</th><th>Status</th></tr>
      ${log.items.length ? log.items.map(o => `<tr><td class="small">${esc(o.created_at)}</td><td class="small ell" data-noi18n>${esc(o.to_addr)}</td><td class="small" data-noi18n>${esc(o.subject)}</td><td><span class="pill ${o.status === 'sent' ? 'ok' : o.status === 'failed' ? 'bad' : ''}">${esc(o.status.replace('_', ' '))}</span></td></tr>`).join('') : '<tr><td colspan="4" class="muted">No emails yet</td></tr>'}</table></div></div>`;
  }
  box.innerHTML = html;
  { const mc = $('#mycountry'); if (!S.me.country) mc.insertAdjacentHTML('afterbegin', '<option value="" selected>Select…</option>'); mc.onchange = async () => { try { await api('/api/me/country', { method: 'PUT', json: { country: mc.value } }); S.me.country = mc.value; toast('Saved'); } catch (er) { toast(er.message); } }; }
  $('#mylang').onchange = async e => { const v = e.target.value; try { await api('/api/me/language', { method: 'PUT', json: { language: v } }); S.me.language = v; localStorage.setItem('dsp_lang', v || ''); location.reload(); } catch (er) { toast(er.message); } };
  box.querySelectorAll('[data-ep]').forEach(b => b.onclick = async () => {
    if (b.disabled) return; const on = !b.classList.contains('on');
    try { await api('/api/me/email-prefs', { method: 'PUT', json: { [b.dataset.ep]: on } }); b.classList.toggle('on', on); b.setAttribute('aria-checked', on); toast('Saved'); } catch (er) { $('#epe').innerHTML = errBox(er); }
  });
  if (!IS_ADMIN) return;
  $('#deflang').onchange = async e => { try { await api('/api/admin/language', { method: 'PUT', json: { language: e.target.value } }); toast('Saved'); } catch (er) { toast(er.message); } };
  const refresh = async () => { S.ref = await api('/api/reference'); S.brand = null; location.reload(); };
  $('#bsave').onclick = async () => {
    try { await api('/api/admin/branding', { method: 'PUT', json: { name: $('#bn').value, tagline: $('#btg').value, support_email: $('#bse').value, color1: $('#bc1').value, color2: $('#bc2').value } }); await refresh(); }
    catch (er) { $('#bre').innerHTML = errBox(er); }
  };
  const up = kind => async e => { const f = e.target.files[0]; if (!f) return; const fd = new FormData(); fd.append('file', f); try { await api('/api/admin/branding/' + kind, { method: 'POST', body: fd }); await refresh(); } catch (er) { $('#bre').innerHTML = errBox(er); e.target.value = ''; } };
  $('#blogo').onchange = up('logo'); $('#bfav').onchange = up('favicon');
  const rm = kind => async () => { try { await api('/api/admin/branding/' + kind, { method: 'DELETE' }); await refresh(); } catch (er) { $('#bre').innerHTML = errBox(er); } };
  if ($('#blogox')) $('#blogox').onclick = rm('logo'); if ($('#bfavx')) $('#bfavx').onclick = rm('favicon');
  $('#etest').onclick = async () => { try { const r = await api('/api/admin/email-test', { method: 'POST' }); $('#ete').innerHTML = `<div class="okbox">${r.status === 'dry_run' ? 'Test email saved in the log (test mode).' : 'Test email sent to ' + esc(r.to) + '.'}</div>`; } catch (er) { $('#ete').innerHTML = errBox(er); } };
}
async function matchSettingsCard() {
  const ms = await api('/api/admin/match-settings').catch(() => null);
  if (!ms) return '';
  return `<div class="card mt"><h3>Match check <small>${ms.available ? 'on — every upload is compared with the whole catalog' : 'not available on this server'}</small></h3><div id="mse"></div>
    <label class="chk"><input type="checkbox" id="msa" ${ms.auto_reject ? 'checked' : ''}> Automatically return releases with a strong match</label>
    <div class="row"><label class="f"><span>Strong match = at least this % of a track</span><input id="msp" type="number" min="1" max="100" value="${ms.min_pct}"></label><label class="f"><span>…or at least this many seconds</span><input id="mss" type="number" min="3" max="600" value="${ms.min_sec}"></label></div>
    <p class="muted small">The check compares uploads with every song in ${BN()} (all artists). It cannot see songs that were never uploaded here, so it is not a worldwide check. Worldwide database lookup: ${ms.worldwide_lookup ? 'on' : 'off (needs a paid commercial licence)'}.</p>
    <button class="btn pri" id="msgo">Save match settings</button></div>`;
}
PAGES.settings = async () => {
  $('#main').innerHTML = header('Settings', 'Your account') +
    `<div class="grid g2"><div class="card"><h3>Profile</h3><table class="tbl compact"><tr><td class="muted">Name</td><td>${esc(S.me.name)}</td></tr><tr><td class="muted">Email</td><td>${esc(S.me.email)}</td></tr><tr><td class="muted">Role</td><td>${IS_ADMIN ? 'Admin' : 'Artist'}</td></tr>${IS_ADMIN ? '' : `<tr><td class="muted">Account</td><td>${BN()} artist account</td></tr>`}</table>
      <h3 class="mt">Appearance</h3><button class="btn" id="thm2">${ic('sun')}Switch light / dark</button></div>
    <div class="card"><h3>Change password</h3><div id="pwe"></div>
      <label class="f"><span>Current password</span><input id="pw0" type="password" autocomplete="current-password"></label>
      <label class="f"><span>New password</span><input id="pw1" type="password" autocomplete="new-password"></label>
      <label class="f"><span>Repeat new password</span><input id="pw2" type="password" autocomplete="new-password"></label>
      <p class="muted small">At least 10 characters with letters and numbers. Other devices will be signed out.</p>
      <button class="btn pri" id="pwgo">Update password</button></div></div>${IS_ADMIN ? await matchSettingsCard() : ''}<div class="grid g2 mt" id="xset"></div>`;
  $('#thm2').onclick = () => toggleTheme();
  drawExtraSettings().catch(e => { const x = $('#xset'); if (x) x.innerHTML = errBox(e); });
  if (IS_ADMIN) { const msg = $('#msgo'); if (msg) msg.onclick = async () => { try { await api('/api/admin/match-settings', { method: 'PUT', json: { auto_reject: $('#msa').checked, min_pct: +$('#msp').value, min_sec: +$('#mss').value } }); $('#mse').innerHTML = '<div class="okbox">Saved</div>'; } catch (e) { $('#mse').innerHTML = errBox(e); } }; }
  $('#pwgo').onclick = async () => {
    if ($('#pw1').value !== $('#pw2').value) { $('#pwe').innerHTML = errBox({ message: 'New passwords do not match' }); return; }
    try { await api('/api/auth/password', { method: 'POST', json: { current_password: $('#pw0').value, new_password: $('#pw1').value } }); $('#pwe').innerHTML = '<div class="okbox">Password updated</div>'; ['#pw0', '#pw1', '#pw2'].forEach(k => $(k).value = ''); }
    catch (e) { $('#pwe').innerHTML = errBox(e); }
  };
};

/* ---------------- artist accounts (admin) ---------------- */
if (IS_ADMIN) PAGES.users = async () => {
  const users = await api('/api/users');
  $('#main').innerHTML = header('Artist Accounts', 'Create artist accounts and set your cut for each', `<button class="btn pri" id="nu">${ic('plus', '#fff')}Create artist account</button>`) +
    `<div class="grid g3">${users.map(u => `<div class="card tilt"><div class="split"><div class="rel"><div class="logo" style="width:44px;height:44px;font-size:15px">${esc(u.name.split(' ').map(x => x[0]).join('').slice(0, 2))}</div><div><b>${esc(u.name)}</b><small>${esc(u.email)}</small></div></div><span class="pill ${u.status === 'active' ? 's-live' : 's-rejected'}">${esc(u.status)}</span></div>
    <div class="row mt small"><div><div class="muted">Your cut</div><div class="bal">${u.admin_cut_pct}%</div></div><div><div class="muted">They get</div><div class="bal">${100 - u.admin_cut_pct}%</div></div><div><div class="muted">Releases</div><div class="bal">${u.releases}</div></div></div>
    <p class="muted small">Payout: ${esc(u.payout_method || '—')} ${esc(u.payout_details || '')}</p><div class="split"><button class="btn sm" data-ed="${u.id}">Edit</button><button class="btn sm ghost" data-sl="${u.id}">Sign-in link</button><button class="btn sm ghost" data-tg="${u.id}" data-s="${u.status}">${u.status === 'active' ? 'Disable' : 'Enable'}</button></div></div>`).join('')}</div>`;
  $('#nu').onclick = () => userModal();
  document.querySelectorAll('[data-sl]').forEach(b => b.onclick = async () => { const r = await api(`/api/users/${b.dataset.sl}/setup-link`, { method: 'POST' }); modal(`<h2>One-time sign-in link</h2><p class="muted">Send this to the artist. It lets them set their own password, works once and expires ${esc(fmtDate(r.expires_at_utc.replace('Z', '')))}.</p><pre class="mail" style="white-space:pre-wrap;word-break:break-all">${esc(r.url)}</pre>`); });
  document.querySelectorAll('[data-ed]').forEach(b => b.onclick = () => userModal(users.find(u => u.id === +b.dataset.ed)));
  document.querySelectorAll('[data-tg]').forEach(b => b.onclick = async () => { await api('/api/users/' + b.dataset.tg, { method: 'PATCH', json: { status: b.dataset.s === 'active' ? 'disabled' : 'active' } }); route(); });
}; /* end role-only page */
function userModal(u) {
  const m = modal(`<h2>${u ? 'Edit' : 'Create'} artist account</h2><p class="muted">They sign in with this email and see only their own releases and earnings.</p><div id="ue"></div>
  <div class="row"><label class="f"><span>Full name</span><input id="un" value="${esc(u?.name || '')}"></label><label class="f"><span>Artist / label name</span><input id="ua" value="${esc(u?.artist_name || '')}"></label></div>
  <div class="row">${u ? '' : `<label class="f"><span>Email</span><input id="uem" type="email"></label>`}<label class="f"><span>${u ? 'New password (optional)' : 'Password (min 10, letters + numbers)'}</span><input id="up" type="password"></label></div>
  ${u ? '' : `<label class="f"><span>Artists to add now (optional — one per line; the artist can also add their own later)</span><textarea id="uarts" rows="2" placeholder="Leave empty to let the artist create their own"></textarea></label>`}
  <div class="row"><label class="f"><span>Your cut %</span><input id="uc" type="number" min="0" max="100" value="${u?.admin_cut_pct ?? 20}"></label><label class="f"><span>Payout method</span><input id="upm" value="${esc(u?.payout_method || 'UPI')}"></label><label class="f"><span>Payout details</span><input id="upd" value="${esc(u?.payout_details || '')}"></label></div>
  <div class="split"><button class="btn" id="uc0">Cancel</button><button class="btn pri" id="uok">Save</button></div>`);
  $('#uc0', m).onclick = () => m.remove();
  $('#uok', m).onclick = async () => {
    const b = { name: $('#un', m).value, artist_name: $('#ua', m).value, admin_cut_pct: +$('#uc', m).value, payout_method: $('#upm', m).value, payout_details: $('#upd', m).value };
    const pw = $('#up', m).value; if (pw) b.password = pw;
    try { if (u) await api('/api/users/' + u.id, { method: 'PATCH', json: b }); else await api('/api/users', { method: 'POST', json: { ...b, email: $('#uem', m).value, artists: $('#uarts', m).value.split('\n').map(x => x.trim()).filter(Boolean) } }); m.remove(); toast('Saved'); route(); } catch (e) { $('#ue', m).innerHTML = errBox(e); }
  };
}

/* ---------------- services ---------------- */
const SVC_GRAD = ['linear-gradient(135deg,#ef4444,#f97316)', 'linear-gradient(135deg,#7c5cff,#a78bfa)', 'linear-gradient(135deg,#22d3ee,#3b82f6)', 'linear-gradient(135deg,#ffb35c,#f97316)', 'linear-gradient(135deg,#ff4fa3,#7c5cff)', 'linear-gradient(135deg,#22c55e,#16a34a)', 'linear-gradient(135deg,#1DB954,#22d3ee)'];
PAGES.services = async (arg, params) => {
  $('#main').innerHTML = header('Services', IS_ADMIN ? 'Pick a service and a song — we create the ticket and prepare the request for partner support.' : 'Pick a service and a song — our team takes it from there and keeps you updated here.') +
    `<div class="grid g3">${S.ref.service_types.map((s, i) => `<div class="card svc tilt" data-svc="${s.id}"><div class="ic" style="background:${SVC_GRAD[i % 7]};color:${SVC_GRAD[i % 7].match(/#\w+/)[0]}">${ic(s.icon, '#fff')}</div><h4>${esc(s.name)}</h4><p>${esc(s.desc)}</p></div>`).join('')}</div>
    <div class="card mt"><h3>How it works</h3><p class="muted small">1. Choose a service · 2. Pick the song (details fill in automatically: title, artist, UPC, ISRC, profile links) · 3. Add the links asked for · 4. ${IS_ADMIN ? 'The request goes into the ticket queue and an email to <b>partner support</b> is prepared.' : 'Our team receives it straight away and handles it with the stores.'} Track status under <a href="#/tickets">${IS_ADMIN ? 'Ticket Queue' : 'My Tickets'}</a>.</p></div>`;
  document.querySelectorAll('[data-svc]').forEach(c => c.onclick = () => c.dataset.svc === 'playlist_pitch' ? (location.hash = '#/pitching') : serviceModal(c.dataset.svc, params.get('release')));
  if (params.get('open')) serviceModal(params.get('open'), params.get('release'));
};
async function serviceModal(type, relId) {
  const s = S.ref.service_types.find(x => x.id === type);
  const rels = await api('/api/releases');
  const m = modal(`<h2>${esc(s.name)}</h2><p class="muted">${esc(s.desc)}</p><div id="se"></div>
    <label class="f"><span>Release</span><select id="srel">${rels.map(r => `<option value="${r.id}" ${String(r.id) === String(relId) ? 'selected' : ''}>${esc(r.title)} — ${esc((r.primary_artists || []).join(', '))} (${esc(r.status.replace(/_/g, ' '))})</option>`).join('')}</select></label>
    <label class="f"><span>Song</span><select id="strk"></select></label><div id="spre"></div>
    ${s.fields.map(f => f.type === 'select' ? `<label class="f"><span>${esc(f.label)}${f.required ? ' *' : ''}</span><select data-f="${f.key}"><option value="">Select…</option>${f.options.map(o => `<option>${esc(o)}</option>`).join('')}</select></label>` :
      f.type === 'text' ? `<label class="f"><span>${esc(f.label)}${f.required ? ' *' : ''}</span><textarea data-f="${f.key}"></textarea></label>` :
        `<label class="f"><span>${esc(f.label)}${f.required ? ' *' : ''}${f.type === 'urls' ? ' (one per line)' : ''}</span>${f.type === 'urls' ? `<textarea data-f="${f.key}" placeholder="https://www.youtube.com/watch?v=..."></textarea>` : `<input data-f="${f.key}" type="${f.type === 'date' ? 'date' : 'url'}" placeholder="${f.type === 'url' ? 'https://' : ''}">`}</label>`).join('')}
    <div class="split"><button class="btn" id="sc">Cancel</button><button class="btn pri" id="sok">${ic('send', '#fff')}${IS_ADMIN ? 'Create ticket & send' : 'Send request'}</button></div>`);
  const loadTracks = async () => {
    const r = await api('/api/releases/' + $('#srel', m).value);
    $('#strk', m).innerHTML = r.tracks.map(t => `<option value="${t.id}">${t.position}. ${esc(t.title)}</option>`).join('');
    const p = await api(`/api/services/prefill?release_id=${r.id}&type=${type}`);
    $('#spre', m).innerHTML = `<div class="okbox small">Auto-filled: <b>${esc(p.release_title)}</b> · ${esc(p.artists)} · UPC ${esc(p.upc)} · ISRC ${esc(p.isrc || 'auto')}${IS_ADMIN && p.partner_release_id ? ' · partner ID ' + esc(p.partner_release_id) : ''}</div>`;
    Object.entries(p.suggest || {}).forEach(([k, v]) => { const el = $(`[data-f="${k}"]`, m); if (el && v && !el.value) el.value = v; });
  };
  $('#srel', m).onchange = loadTracks; loadTracks();
  $('#sc', m).onclick = () => m.remove();
  $('#sok', m).onclick = async () => {
    const fields = {}; m.querySelectorAll('[data-f]').forEach(el => fields[el.dataset.f] = el.value.trim());
    try {
      const t = await api('/api/tickets', { method: 'POST', json: { type, release_id: +$('#srel', m).value, track_id: +$('#strk', m).value || null, fields } });
      m.querySelector('.modal').innerHTML = `<h2>Ticket #${t.id} created</h2><div class="okbox">${!IS_ADMIN ? 'Request received. Our team will update the status here.' : 'Saved in the ticket queue. ' + (t.delivery === 'dry_run' ? 'Email to partner support is prepared (sending switches on once the ' + BN() + ' support mailbox is connected).' : 'Email sent to partner support.')}</div>${IS_ADMIN ? `<pre class="mail">${esc(t.subject)}\n\n${esc(t.body)}</pre>` : `<p><b>${esc(t.subject)}</b></p>`}<button class="btn pri" data-close-goto="#/tickets">View tickets</button>`;
    } catch (e) { $('#se', m).innerHTML = errBox(e); m.querySelector('.modal').scrollTop = 0; }
  };
}

/* ---------------- playlist pitching ---------------- */
PAGES.pitching = async (arg, params) => {
  const list = await api('/api/pitches');
  const rels = (await api('/api/releases')).filter(r => !['live', 'edited', 'taken_down', 'takedown_pending', 'rejected'].includes(r.status));
  const relId = params.get('release') || (rels[0] && rels[0].id);
  $('#main').innerHTML = header('Playlist Pitching', 'Pitch upcoming songs to Spotify, Apple Music, Amazon, JioSaavn and more editors') +
    `<div class="grid g21"><div><div class="card"><h3>New pitch</h3>${rels.length ? `<label class="f"><span>Upcoming release</span><select id="prel">${rels.map(r => `<option value="${r.id}" ${String(r.id) === String(relId) ? 'selected' : ''}>${esc(r.title)} — release ${esc(r.release_date || '?')}</option>`).join('')}</select></label><div id="pitchbox"></div>` : '<p class="muted">No upcoming releases. Create a release with a future date first.</p>'}</div></div>
    <div><div class="card tilt"><h3>Also pitch on Spotify for Artists</h3><ol class="small" style="padding-left:18px;line-height:1.6">${S.popts.spotify_guide.map(g => `<li>${esc(g)}</li>`).join('')}</ol></div>
    <div class="card mt"><h3>Your pitches</h3>${list.map(p => `<div style="padding:10px 0;border-bottom:1px solid var(--line)"><div class="split"><b>${esc(p.track_title || p.release_title)}</b>${pill(p.status)}</div><div class="muted small">${esc(p.release_date)} · ${esc((p.platforms || []).join(', '))}${IS_ADMIN ? ' · ' + esc(p.user_name) : ''}</div>
      ${IS_ADMIN ? `<select data-ps="${p.id}" style="margin-top:6px">${S.popts.statuses.map(s => `<option ${s === p.status ? 'selected' : ''}>${s}</option>`).join('')}</select>` : ''}</div>`).join('') || '<p class="muted">No pitches yet</p>'}</div></div></div>`;
  if (rels.length) { pitchForm($('#pitchbox'), relId); $('#prel').onchange = e => pitchForm($('#pitchbox'), e.target.value); }
  document.querySelectorAll('[data-ps]').forEach(s => s.onchange = async () => { await api('/api/pitches/' + s.dataset.ps, { method: 'PATCH', json: { status: s.value } }); toast('Pitch updated'); });
};
async function pitchForm(box, relId, inWizard) {
  const r = await api('/api/releases/' + relId), o = S.popts;
  const days = r.release_date ? Math.round((new Date(r.release_date) - new Date(new Date().toISOString().slice(0, 10))) / 864e5) : null;
  const P = { moods: [], instruments: [], target_platforms: ['Spotify', 'Apple Music', 'Amazon Music', 'JioSaavn'] };
  const chips = (key, opts) => `<div class="chips">${opts.map(x => `<span class="chip ${P[key].includes(x) ? 'on' : ''}" data-c="${key}" data-v="${esc(x)}">${esc(x)}</span>`).join('')}</div>`;
  box.innerHTML = `${days === null ? '<div class="warnbox">Set a release date first.</div>' : days < 7 ? `<div class="warnbox"><b>Release is in ${days} day(s).</b> Spotify needs pitches at least 7 days before release — editors may skip it and it can miss Release Radar. Consider rescheduling (Services → Reschedule).</div>` : `<div class="okbox">Release in ${days} days — good time to pitch${days < 21 ? ' (3–4 weeks ahead is best)' : ''}.</div>`}
    ${inWizard ? '<p class="muted small">Optional — you can also pitch later from the Playlist Pitching page.</p>' : ''}<div id="pe"></div>
    <label class="f"><span>Song</span><select id="ptr">${r.tracks.map(t => `<option value="${t.id}">${t.position}. ${esc(t.title)}</option>`).join('')}</select></label>
    <div class="row"><label class="f"><span>Primary genre *</span><select id="pg1">${o.genres.map(g => `<option ${g === r.genre ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></label><label class="f"><span>Secondary genre</span><select id="pg2"><option value="">—</option>${o.genres.map(g => `<option>${esc(g)}</option>`).join('')}</select></label><label class="f"><span>Culture / language</span><input id="pcl" value="${esc(r.language || '')}"></label></div>
    <label class="f"><span>Mood (up to 3)</span>${chips('moods', o.moods)}</label>
    <label class="f"><span>Instruments</span>${chips('instruments', o.instruments)}</label>
    <label class="f"><span>Song story / description * <b id="pcnt">0</b>/500</span><textarea id="pds" maxlength="500" placeholder="What is the song about? Why will listeners love it? Any press, playlist adds or big moments?"></textarea></label>
    <label class="f"><span>Marketing plans</span><textarea id="pmk" placeholder="Reels, YouTube video, ads, radio, live shows…"></textarea></label>
    <label class="f"><span>Social links</span><input id="psc" placeholder="Instagram / YouTube links"></label>
    <label class="f"><span>Pitch to *</span>${chips('target_platforms', o.platforms)}</label>
    <button class="btn pri" id="pgo">${ic('send', '#fff')}Submit pitch</button>`;
  box.querySelectorAll('[data-c]').forEach(c => c.onclick = () => { const k = c.dataset.c, v = c.dataset.v; if (P[k].includes(v)) P[k] = P[k].filter(x => x !== v); else { if (k === 'moods' && P[k].length >= 3) return toast('Max 3 moods'); P[k].push(v); } c.classList.toggle('on'); });
  $('#pds', box).oninput = e => $('#pcnt', box).textContent = e.target.value.length;
  $('#pgo', box).onclick = async () => {
    try {
      const p = await api('/api/pitches', { method: 'POST', json: { release_id: +relId, track_id: +$('#ptr', box).value, primary_genre: $('#pg1', box).value, secondary_genre: $('#pg2', box).value, moods: P.moods, instruments: P.instruments, culture_language: $('#pcl', box).value, description: $('#pds', box).value, marketing_plans: $('#pmk', box).value, socials: $('#psc', box).value, target_platforms: P.target_platforms } });
      box.innerHTML = `<div class="okbox"><b>Pitch submitted.</b> Ticket created and an email to the distributor is prepared${p.delivery === 'dry_run' ? ' (sending switches on once the support mailbox is connected)' : ''}.</div>${(p.warnings || []).map(w => `<div class="warnbox">${esc(w)}</div>`).join('')}<h3 class="mt">Next: pitch on Spotify for Artists too</h3><ol class="small" style="padding-left:18px;line-height:1.6">${p.spotify_guide.map(g => `<li>${esc(g)}</li>`).join('')}</ol>`;
    } catch (e) { $('#pe', box).innerHTML = errBox(e); }
  };
}

/* ---------------- tickets ---------------- */
PAGES.tickets = async () => {
  const rows = await api('/api/tickets');
  const name = Object.fromEntries(S.ref.service_types.map(s => [s.id, s.name]));
  $('#main').innerHTML = header(IS_ADMIN ? 'Ticket Queue' : 'My Tickets', IS_ADMIN ? 'Service requests and their delivery to partner support' : 'Your service requests and their status', `<a class="btn pri" href="#/services">${ic('plus', '#fff')}New request</a>`) +
    `<div class="card"><div class="scroll"><table class="tbl"><tr><th>#</th><th>Service</th><th>Release</th>${IS_ADMIN ? '<th>Artist</th>' : ''}<th>Created</th>${IS_ADMIN ? '<th>Email</th>' : ''}<th>Status</th><th></th></tr>${rows.map(t => `<tr><td>${t.id}</td><td><b>${esc(name[t.type] || t.type)}</b></td><td>${esc(t.release_title)}</td>${IS_ADMIN ? `<td>${esc(t.user_name)}</td>` : ''}<td class="small">${esc(t.created_at)}</td>${IS_ADMIN ? `<td>${pill(t.delivery || '—')}</td>` : ''}<td>${IS_ADMIN ? `<select data-ts="${t.id}" style="width:auto">${['open', 'sent', 'in_progress', 'resolved', 'rejected'].map(s => `<option ${s === t.status ? 'selected' : ''}>${s}</option>`).join('')}</select>` : pill(t.status)}</td><td><button class="btn sm" data-view="${t.id}">View</button></td></tr>`).join('') || '<tr><td colspan=8 class="muted">No requests yet</td></tr>'}</table></div></div>`;
  document.querySelectorAll('[data-ts]').forEach(s => s.onchange = async () => { await api('/api/tickets/' + s.dataset.ts, { method: 'PATCH', json: { status: s.value } }); toast('Ticket updated'); });
  document.querySelectorAll('[data-view]').forEach(b => b.onclick = () => { const t = rows.find(x => x.id === +b.dataset.view); modal(`<h2>Ticket #${t.id}</h2>${IS_ADMIN ? `<p class="muted">To: partner support · ${pill(t.delivery || '')}</p>` : `<p class="muted">${pill(t.status)}</p>`}${IS_ADMIN ? `<pre class="mail">${esc(t.subject)}\n\n${esc(t.body)}</pre>` : `<p><b>${esc(t.subject)}</b></p><p class="muted small">Sent ${esc(fmtDate(t.created_at))} · last update ${esc(fmtDate(t.updated_at || t.created_at))}</p>`}${IS_ADMIN ? `<button class="btn" data-resend="${t.id}">Resend</button>` : ''}`); });
};

/* ---------------- artist profiles ---------------- */
const LINK_META = {
  spotify: ['Spotify', '#1DB954', 'spotify'], apple_music: ['Apple Music', '#FA243C', 'applemusic'], youtube: ['YouTube / YouTube Music', '#FF0033', 'youtubemusic'], audiomack: ['Audiomack', '#FFA200', 'audiomack'],
  amazon_music: ['Amazon Music', '#25D1DA', ''], deezer: ['Deezer', '#A238FF', 'deezer'], soundcloud: ['SoundCloud', '#FF5500', 'soundcloud'], jiosaavn: ['JioSaavn', '#2BC5B4', ''], gaana: ['Gaana', '#E72C30', ''],
  instagram: ['Instagram', '#E1306C', ''], facebook: ['Facebook', '#1877F2', ''], tiktok: ['TikTok', '#111111', 'tiktok'], website: ['Website', '#64748b', ''],
};
const LINK_HINT = { spotify: 'https://open.spotify.com/artist/…', apple_music: 'https://music.apple.com/…/artist/…', youtube: 'https://www.youtube.com/@… or /channel/…', audiomack: 'https://audiomack.com/…', amazon_music: 'https://music.amazon.com/artists/…', deezer: 'https://www.deezer.com/artist/…', soundcloud: 'https://soundcloud.com/…', jiosaavn: 'https://www.jiosaavn.com/artist/…', gaana: 'https://gaana.com/artist/…', instagram: 'https://www.instagram.com/…', facebook: 'https://www.facebook.com/…', tiktok: 'https://www.tiktok.com/@…', website: 'https://yourwebsite.com' };
const slogo = k => { const [n, c, lg] = LINK_META[k] || [k, '#64748b', '']; return `<span class="slogo" style="background:${c}">${lg ? `<img src="/static/store-logos/${lg}.svg" alt="">` : `<b style="color:${lum(c) > 170 ? '#111' : '#fff'}">${esc(initials(n))}</b>`}</span>`; };
const STATE_TXT = { linked: ['Linked', 's-live'], new_requested: ['New profile requested', 's-in_review'], waiting: ['Waiting for link', 's-needs_documentation'], none: ['Not linked', 's-draft'] };
function statePill(st) { const [t, c] = STATE_TXT[st.state] || STATE_TXT.none; return `<span class="pill ${c}">${st.state === 'linked' && st.auto ? 'Linked automatically' : t}</span>`; }
PAGES.artists = async (arg) => {
  if (arg) return artistPage(+arg);
  const [rows, users] = await Promise.all([api('/api/artists'), IS_ADMIN ? api('/api/users').catch(() => []) : Promise.resolve([])]);
  const linkedN = a => Object.values(a.profile_status || {}).filter(x => x.state === 'linked').length + Object.keys(a.links || {}).length;
  $('#main').innerHTML = header(IS_ADMIN ? 'Artist Profiles' : 'My Artists', IS_ADMIN ? 'Every artist across all accounts — open one to see or edit its store links' : 'Add as many artists as you like. Each artist keeps its own store and social links, reused on every release.', `<button class="btn pri" id="na">${ic('plus', '#fff')}Add artist</button>`) +
    `<div class="grid">${rows.length ? `<div class="art-grid">${rows.map(a => `<a class="card tilt art-card" href="#/artists/${a.id}"><div class="art-av">${esc(initials(a.name) || '?')}</div><div class="art-t"><b>${esc(a.name)}</b>${IS_ADMIN ? `<small>${esc(a.owner_name)}</small>` : ''}<div class="art-st">${Object.keys(PLAT).map(p => `<span class="mini ${(a.profile_status[p] || {}).state || 'none'}" title="${PLAT[p].n}: ${(STATE_TXT[(a.profile_status[p] || {}).state] || STATE_TXT.none)[0]}">${slogo(p)}</span>`).join('')}</div><small class="muted">${linkedN(a)} link${linkedN(a) === 1 ? '' : 's'} added</small></div><span class="art-go">${ic('link')}</span></a>`).join('')}</div>`
      : `<div class="card"><p class="muted">No artists yet. Add your first artist — or it is created automatically with your first release.</p></div>`}</div>`;
  $('#na').onclick = () => {
    const m = modal(`<h2>Add an artist</h2><p class="muted">${IS_ADMIN ? 'Create an artist for one of the artist accounts.' : 'Added instantly — no approval needed. You can add store links next.'}</p><div id="nae"></div>
      <label class="f"><span>Artist name</span><input id="nan" maxlength="100" placeholder="e.g. Riya Sen"></label>
      ${IS_ADMIN ? `<label class="f"><span>Account</span><select id="nao">${users.map(u => `<option value="${u.id}">${esc(u.name)} (${esc(u.email)})</option>`).join('')}<option value="">My own catalog</option></select></label>` : ''}
      <div class="split"><button class="btn" id="nac">Cancel</button><button class="btn pri" id="nao2">Add artist</button></div>`);
    $('#nac', m).onclick = () => m.remove();
    $('#nao2', m).onclick = async () => { try { const body = { name: $('#nan', m).value }; if (IS_ADMIN && $('#nao', m).value) body.owner_id = +$('#nao', m).value; const a = await api('/api/artists', { method: 'POST', json: body }); m.remove(); toast('Artist added'); location.hash = '#/artists/' + a.id; } catch (e) { $('#nae', m).innerHTML = errBox(e); } };
    setTimeout(() => { const i = $('#nan', m); if (i) i.focus(); }, 30);
  };
};
async function artistPage(id) {
  const [a, caps] = await Promise.all([api('/api/artists/' + id), searchCaps()]);
  const AP = { a, search: {}, q: {}, busy: null, others: (a.links.other || []).map(o => ({ ...o })) };
  AP.draft = {};
  const keep = () => document.querySelectorAll('[data-lk],[data-xl],[data-asq]').forEach(el => { AP.draft[(el.dataset.lk && 'lk:' + el.dataset.lk) || (el.dataset.xl && 'xl:' + el.dataset.xl) || 'q:' + el.dataset.asq] = el.value; });
  const dv = (k, v) => (k in AP.draft ? AP.draft[k] : v);
  const draw = err => {
    const storeRows = Object.keys(PLAT).map(p => {
      const st = a.profile_status[p] || { state: 'none' }, url = a[p + '_url'], can = !!caps[p], res = AP.search[p];
      const waitMsg = st.state === 'waiting' ? (st.stale ? `We're still waiting for ${PLAT[p].n} to create your profile. It usually appears a few days after the release is live — we keep checking. You can also paste the link yourself.` : `Release is live — we're looking for the new ${PLAT[p].n} profile and will add the link automatically.`)
        : st.state === 'new_requested' ? `A new ${PLAT[p].n} profile will be created with your next release. We add the link automatically once it's live.` : '';
      return `<div class="lk-row" data-st="${p}"><div class="lk-h">${slogo(p)}<b>${esc((LINK_META[p] || [PLAT[p].n])[0])}</b>${statePill(st)}</div>
        ${url ? `<div class="lk-cur"><a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a></div>` : ''}
        ${waitMsg ? `<p class="muted small lk-wait">${esc(waitMsg)}</p>` : ''}
        ${can && !url ? `<div class="split sr-row"><input data-asq="${p}" value="${esc(dv('q:' + p, AP.q[p] ?? a.name))}" aria-label="Search ${PLAT[p].n}" data-enter="[data-asrch=&quot;${p}&quot;]"><button class="btn sm pri" data-asrch="${p}">${AP.busy === p ? 'Searching…' : 'Find on ' + PLAT[p].n}</button></div>${res ? resultsList(p, res, null, 'data-apick', 'data-anew', true, (AP.busyS || {})[p]) : ''}` : ''}
        <label class="f lk-in"><span>${url ? 'Change link' : (can ? '…or paste link' : 'Paste link')}</span><input data-lk="${p}" value="${esc(dv('lk:' + p, url || ''))}" placeholder="${esc(LINK_HINT[p])}" inputmode="url" autocomplete="off"></label>${p === 'spotify' && !url ? SP_HINT : ''}</div>`;
    }).join('');
    const extraRows = Object.keys(LINK_META).filter(k => !PLAT[k]).map(k => `<div class="lk-row"><div class="lk-h">${slogo(k)}<b>${esc(LINK_META[k][0])}</b>${a.links[k] ? `<a class="small lk-open" href="${esc(a.links[k])}" target="_blank" rel="noopener">open</a>` : ''}</div><label class="f lk-in"><span class="sr-only">${esc(LINK_META[k][0])} link</span><input data-xl="${k}" value="${esc(dv('xl:' + k, a.links[k] || ''))}" placeholder="${esc(LINK_HINT[k])}" inputmode="url"></label></div>`).join('');
    const otherRows = AP.others.map((o, i) => `<div class="oth-row"><input data-ol="${i}" maxlength="40" value="${esc(o.label)}" placeholder="Name, e.g. Bandcamp"><input data-ou="${i}" value="${esc(o.url)}" placeholder="https://" inputmode="url"><button class="btn sm ghost" data-orm="${i}" aria-label="Remove">Remove</button></div>`).join('');
    $('#main').innerHTML = header(esc(a.name), IS_ADMIN ? `Artist of ${esc(a.owner_name)} · store and social links` : 'Store and social links for this artist — used on every new release', `<a class="btn" href="#/artists">All artists</a><button class="btn" id="arn">Rename</button>${a.releases.length ? '' : '<button class="btn ghost" id="adel">Delete</button>'}`) +
      `<div class="grid"><div id="ape">${err ? errBox(err) : ''}</div><div class="grid g2 art-page"><div class="card"><h3>Music stores <small>store artist pages</small></h3>${storeRows}</div>
      <div class="card"><h3>More stores &amp; social</h3>${extraRows}<h3 class="mt">Other links</h3><div id="oth">${otherRows || '<p class="muted small">Add any other page — Bandcamp, Linktree, a press kit…</p>'}</div><button class="btn sm" id="oadd">${ic('plus')}Add other link</button></div></div>
      <div class="savebar"><span class="muted small">Saved links are used on every new release.</span><button class="btn pri" id="asave">Save links</button></div>
      ${a.releases.length ? `<div class="card"><h3>Releases by ${esc(a.name)}</h3><table class="tbl compact">${a.releases.map(r => `<tr><td><a href="#/releases/${r.id}">${esc(r.title)}</a></td><td>${esc(r.release_date || '—')}</td><td>${pill(r.status)}</td></tr>`).join('')}</table></div>` : ''}</div>`;
    wire();
  };
  const collectOthers = () => { keep(); collectOthersOnly(); };
  const collectOthersOnly = () => document.querySelectorAll('[data-ol]').forEach(el => { const i = +el.dataset.ol; AP.others[i].label = el.value; AP.others[i].url = $(`[data-ou="${i}"]`).value; });
  const save = async (extra = {}) => {
    collectOthers();
    const body = { links: {}, ...extra };
    document.querySelectorAll('[data-lk]').forEach(el => { if (!(el.dataset.lk + '_url' in body)) body[el.dataset.lk + '_url'] = el.value.trim(); });
    document.querySelectorAll('[data-xl]').forEach(el => { if (el.value.trim()) body.links[el.dataset.xl] = el.value.trim(); });
    const oth = AP.others.filter(o => o.label.trim() || o.url.trim()); if (oth.length) body.links.other = oth;
    try { const r = await api('/api/artists/' + id, { method: 'PATCH', json: body }); Object.assign(a, r); AP.others = (a.links.other || []).map(o => ({ ...o })); AP.search = {}; AP.draft = {}; toast('Links saved'); draw(); }
    catch (e) { const box = $('#ape'); box.innerHTML = errBox(e); box.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  };
  function wire() {
    $('#asave').onclick = () => save();
    document.querySelectorAll('[data-lk]').forEach(el => wirePreview(el, el.dataset.lk));
    document.querySelectorAll('[data-noselect]').forEach(x => x.addEventListener('click', e => e.stopPropagation()));
    $('#oadd').onclick = () => { collectOthers(); AP.others.push({ label: '', url: '' }); draw(); setTimeout(() => { const i = $(`[data-ol="${AP.others.length - 1}"]`); if (i) i.focus(); }, 20); };
    document.querySelectorAll('[data-orm]').forEach(b => b.onclick = () => { collectOthers(); AP.others.splice(+b.dataset.orm, 1); draw(); });
    document.querySelectorAll('[data-asrch]').forEach(b => b.onclick = async () => { const p = b.dataset.asrch, q = $(`[data-asq="${p}"]`).value.trim(); if (q.length < 2) return; AP.q[p] = q; AP.busy = p; collectOthers(); draw(); try { const sr = await api(`/api/artists/search-profiles?platform=${p}&q=${encodeURIComponent(q)}`); AP.search[p] = sr.results; AP.busyS = { ...(AP.busyS || {}), [p]: !!sr.busy }; } catch (e) { AP.search[p] = []; AP.busyS = { ...(AP.busyS || {}), [p]: true }; } AP.busy = null; draw(); });
    const act = (sel, fn) => document.querySelectorAll(sel).forEach(b => { b.onclick = () => fn(b); b.onkeydown = e => { if (e.target.closest && e.target.closest('[data-noselect]')) return; if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(b); } }; });
    act('[data-apick]', b => { const [p, i] = b.dataset.apick.split(':'), x = AP.search[p][+i]; save({ [p + '_url']: x.url }); });
    act('[data-anew]', b => { const p = b.dataset.anew; AP.search[p] = null; toast(`OK — choose “No ${PLAT[p].n} profile yet” on your next release and we'll create it`); draw(); });
    const rn = $('#arn'); rn.onclick = () => { const m = modal(`<h2>Rename artist</h2><div id="rne"></div><label class="f"><span>Artist name</span><input id="rnn" maxlength="100" value="${esc(a.name)}"></label><div class="split"><button class="btn" id="rnc">Cancel</button><button class="btn pri" id="rno">Save</button></div>`); $('#rnc', m).onclick = () => m.remove(); $('#rno', m).onclick = async () => { try { const r = await api('/api/artists/' + id, { method: 'PATCH', json: { name: $('#rnn', m).value } }); Object.assign(a, r); m.remove(); toast('Renamed'); draw(); } catch (e) { $('#rne', m).innerHTML = errBox(e); } }; };
    const dl = $('#adel'); if (dl) dl.onclick = async () => { if (!confirm(`Delete ${a.name}?`)) return; try { await api('/api/artists/' + id, { method: 'DELETE' }); toast('Artist deleted'); location.hash = '#/artists'; } catch (e) { toast(e.message); } };
  }
  draw();
}

/* ---------------- smart links (one promotion link per release) ---------------- */
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch (e) {
    const ta = document.createElement('textarea'); ta.value = t; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (e2) { ok = false; } ta.remove(); return ok;
  }
}
const slFull = o => location.origin + '/l/' + o.slug;
function slCard(o, opts = {}) {
  const live = o.mode === 'live', vis = o.stores.filter(x => !x.hidden);
  const max = Math.max(1, ...vis.map(x => x.clicks));
  const bars = vis.filter(x => x.clicks).sort((a, b) => b.clicks - a.clicks).slice(0, 8).map(x => `<div class="sl-bar"><span class="ell">${esc(x.name)}</span><i style="width:${(x.clicks / max * 100).toFixed(1)}%"></i><span>${num(x.clicks)}</span></div>`).join('');
  return `<div class="card sl-card" data-sl="${o.release_id}">${o.has_cover ? `<img class="sl-cv" src="/api/releases/${o.release_id}/cover" alt="">` : `<div class="sl-cv">${esc((o.title || '?')[0])}</div>`}
    <div class="sl-t"><h4>${esc(o.title)}</h4><div class="muted">${esc(o.artist)}${IS_ADMIN && o.owner_name ? ` · account ${esc(o.owner_name)}` : ''} · ${live ? '<span class="pill s-live">Live</span>' : `<span class="pill s-in_review">Coming ${esc(fmtDate(o.release_date))}</span>`}${o.enabled ? '' : ' <span class="pill s-draft">Switched off</span>'}</div>
    <div class="sl-url">${ic('link')}<a href="${esc(slFull(o))}" target="_blank" rel="noopener">${esc(slFull(o).replace(/^https?:\/\//, ''))}</a><button class="btn sm" data-slcopy="${o.release_id}">${ic('copy')}Copy</button></div>
    <div class="sl-acts"><button class="btn sm" data-slshare="${o.release_id}">${ic('share')}Share</button><button class="btn sm" data-slqr="${o.release_id}">${ic('qr')}QR code</button><a class="btn sm" href="${esc(slFull(o))}" target="_blank" rel="noopener">${ic('ext')}Open page</a><button class="btn sm ghost" data-sledit="${o.release_id}">Edit</button>${opts.release ? '' : `<a class="btn sm ghost" href="#/releases/${o.release_id}">Release</a>`}</div>
    <div class="sl-stats"><span><b>${num(o.views)}</b>page visits</span><span><b>${num(o.clicks_total)}</b>store clicks</span><span><b>${vis.length}</b>stores on the page</span></div>
    ${bars ? `<div class="sl-bars">${bars}</div>` : `<p class="muted small" style="margin:10px 0 0">${live ? 'Share the link — clicks per store show up here.' : 'Store buttons switch on automatically on release day.'}</p>`}</div></div>`;
}
function wireSmartLinks(list, redraw) {
  const get = id => list.find(o => o.release_id === +id);
  document.querySelectorAll('[data-slcopy]').forEach(b => b.onclick = async () => { toast(await copyText(slFull(get(b.dataset.slcopy))) ? 'Link copied' : 'Copy failed — press and hold the link to copy'); });
  document.querySelectorAll('[data-slshare]').forEach(b => b.onclick = async () => {
    const o = get(b.dataset.slshare), url = slFull(o), text = `Listen to ${o.title} by ${o.artist}`;
    if (navigator.share) { try { await navigator.share({ title: o.title, text, url }); return; } catch (e) { if (e && e.name === 'AbortError') return; } }
    const m = modal(`<h2>Share</h2><p class="muted small">${esc(text)}</p><div class="sl-acts">
      <a class="btn" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(text + ' ' + url)}">WhatsApp</a>
      <a class="btn" target="_blank" rel="noopener" href="https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}">Facebook</a>
      <a class="btn" target="_blank" rel="noopener" href="https://twitter.com/intent/tweet?text=${encodeURIComponent(text)}&url=${encodeURIComponent(url)}">X</a>
      <a class="btn" target="_blank" rel="noopener" href="https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}">Telegram</a>
      <button class="btn" id="shc">${ic('copy')}Copy link</button></div><div class="split" style="margin-top:14px"><span></span><button class="btn" id="shx">Close</button></div>`);
    $('#shc', m).onclick = async () => toast(await copyText(url) ? 'Link copied' : 'Copy failed'); $('#shx', m).onclick = () => m.remove();
  });
  document.querySelectorAll('[data-slqr]').forEach(b => b.onclick = () => {
    const o = get(b.dataset.slqr), src = `/api/releases/${o.release_id}/smart-link/qr.svg?s=${encodeURIComponent(o.slug)}`;
    const m = modal(`<h2>QR code</h2><p class="muted small">Print it on posters or show it at events — scanning opens ${esc(slFull(o).replace(/^https?:\/\//, ''))}</p><div class="qr-box"><img src="${src}" alt="QR code for the promotion link"></div>
      <div class="split"><a class="btn" href="${src}" download="${esc(o.slug)}-qr.svg">Download</a><button class="btn pri" id="qrx">Done</button></div>`);
    $('#qrx', m).onclick = () => m.remove();
  });
  document.querySelectorAll('[data-sledit]').forEach(b => b.onclick = () => {
    const o = get(b.dataset.sledit);
    const m = modal(`<h2>Edit promotion link</h2><div id="sle"></div>
      <label class="f"><span>Short link</span><div class="split" style="gap:6px;flex-wrap:nowrap"><span class="muted small" style="white-space:nowrap">${esc(location.host)}/l/</span><input id="sls" maxlength="40" value="${esc(o.slug)}" autocomplete="off" autocapitalize="none" spellcheck="false"></div></label>
      <label class="f sw"><input type="checkbox" id="slon" ${o.enabled ? 'checked' : ''}> Page is switched on (anyone with the link can open it)</label>
      <h3 style="margin:14px 0 4px;font-size:14px">Store buttons</h3><p class="muted small" style="margin:0 0 6px">Filled in automatically. Paste the exact song link if you have it, or hide a store.</p>
      <div class="sl-edit">${o.stores.map(x => `<div class="sl-store"><b class="small">${esc(x.name)}</b><input data-slu="${x.id}" value="${x.custom ? esc(x.url) : ''}" placeholder="automatic" inputmode="url" autocomplete="off"><label class="sw"><input type="checkbox" data-slh="${x.id}" ${x.hidden ? '' : 'checked'}> show</label></div>`).join('') || '<p class="muted small">No stores yet.</p>'}</div>
      <div class="split" style="margin-top:14px"><button class="btn" id="slc">Cancel</button><button class="btn pri" id="slok">Save</button></div>`);
    $('#slc', m).onclick = () => m.remove();
    $('#slok', m).onclick = async () => {
      const links = {}; m.querySelectorAll('[data-slu]').forEach(i => { if (i.value.trim()) links[i.dataset.slu] = i.value.trim(); });
      const hidden = [...m.querySelectorAll('[data-slh]')].filter(i => !i.checked).map(i => i.dataset.slh);
      try { const r = await api(`/api/releases/${o.release_id}/smart-link`, { method: 'PATCH', json: { slug: $('#sls', m).value.trim().toLowerCase(), enabled: $('#slon', m).checked, links, hidden } }); Object.assign(o, r); m.remove(); toast('Promotion link saved'); redraw(); }
      catch (e) { $('#sle', m).innerHTML = errBox(e); }
    };
  });
}
PAGES.links = async () => {
  const list = await api('/api/smart-links');
  const draw = () => {
    const tv = list.reduce((a, o) => a + o.views, 0), tc = list.reduce((a, o) => a + o.clicks_total, 0);
    $('#main').innerHTML = header('Smart Links', IS_ADMIN ? 'One promotion page per release — every store in one short link. All accounts.' : 'One short link per release that opens a page with every store your song is on. Share it everywhere.') +
      `<div class="grid"><div class="grid g3">${kpi('Promotion links', list.length, 'share', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi('Page visits', num(tv), 'users', 'linear-gradient(135deg,#22d3ee,#3b82f6)')}${kpi('Store clicks', num(tc), 'chart', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}</div>
      <div class="sl-grid">${list.map(o => slCard(o)).join('') || `<div class="card"><p class="muted">Your promotion links appear here as soon as a release is approved for the stores. Each live release gets one automatically.</p></div>`}</div></div>`;
    wireSmartLinks(list, draw);
  };
  draw();
};
async function releaseSmartLink(id) {
  const box = $('#slcard'); if (!box) return;
  try { const o = await api(`/api/releases/${id}/smart-link`); const list = [o]; const draw = () => { const b = $('#slcard'); if (!b) return; b.innerHTML = `<h3 class="sec-h">Promotion link</h3>` + slCard(o, { release: true }); wireSmartLinks(list, draw); }; draw(); }
  catch (e) { box.innerHTML = ''; }
}

/* ---------------- integrations ---------------- */
if (IS_ADMIN) PAGES.integrations = async () => {
  const st = await api('/api/partner/status'), keys = await api('/api/api-keys'), out = await api('/api/outbox');
  const ps = await api('/api/admin/partner-settings');
  $('#main').innerHTML = header('API & Delivery', 'Delivery connection, service-ticket mailbox, API keys and outgoing support email') +
    `<div class="grid g2"><div class="card tilt"><h3>Delivery connection <span class="pill ${st.connected ? 's-live' : st.credentials_configured ? 's-open' : 's-draft'}">${st.connected ? 'connected' : st.credentials_configured ? 'ready to connect' : 'waiting for approval'}</span></h3>
      <div class="small" style="line-height:1.9"><div>Mode: <b>${esc(st.mode === 'mock' ? 'sample data' : st.mode)}</b></div>${st.account_name ? `<div>Account: <b>${esc(st.account_name)}</b></div>` : ''}${st.connected_at ? `<div>Connected: ${esc(st.connected_at)}</div>` : ''}</div>
      <p class="muted small">When your app is approved, the access keys are set on the server (never in the dashboard), then press Connect.</p>
      <button class="btn pri" id="tlc" ${st.credentials_configured ? '' : 'disabled'}>Connect delivery account</button>
      <hr class="sep"><h3>Service-ticket mailbox</h3><p class="muted small">Services requests and playlist pitches are addressed here. ${ps.server_default_set ? 'The default partner mailbox is already set on the server — leave this empty to use it, or enter a different address.' : 'Enter the partner support address.'}</p>
      <div class="split" style="gap:8px"><input id="pse" type="email" placeholder="${ps.server_default_set ? 'using server default' : 'support mailbox address'}" value="${esc(ps.partner_support_email)}" style="flex:1"><button class="btn sm pri" id="psok">Save</button></div></div>
    <div class="card tilt"><h3>API keys <a class="btn sm" href="/docs" target="_blank">API docs</a></h3><p class="muted small">Use <code>X-API-Key</code> header. Every dashboard action is available via the REST API.</p><div id="newkey"></div>
      <table class="tbl">${keys.map(k => `<tr><td><b>${esc(k.name)}</b><div class="muted small">${esc(k.prefix)}… · last used ${esc(k.last_used_at || 'never')}</div></td><td>${k.revoked ? '<span class="pill s-rejected">revoked</span>' : `<button class="btn sm ghost" data-rk="${k.id}">Revoke</button>`}</td></tr>`).join('')}</table>
      <div class="split mt"><input id="kn" placeholder="Key name, e.g. Mobile app" style="flex:1"><button class="btn pri" id="mk">Create key</button></div></div></div>
    <div class="card mt"><h3>Outgoing support emails</h3><table class="tbl"><tr><th>#</th><th>Subject</th><th>To</th><th>Status</th><th>When</th></tr>${out.map(o => `<tr><td>${o.id}</td><td>${esc(o.subject)}</td><td class="small">${esc(o.to_addr || '')}</td><td>${pill(o.status)}</td><td class="small">${esc(o.created_at)}</td></tr>`).join('') || '<tr><td colspan=5 class="muted">Nothing yet</td></tr>'}</table></div>`;
  $('#psok').onclick = async () => { try { await api('/api/admin/partner-settings', { method: 'PUT', json: { partner_support_email: $('#pse').value } }); toast('Mailbox saved'); } catch (e) { toast(e.message); } };
  $('#mk').onclick = async () => { const k = await api('/api/api-keys', { method: 'POST', json: { name: $('#kn').value || 'API key' } }); $('#newkey').innerHTML = `<div class="okbox">Copy now (shown once):<br><code style="word-break:break-all">${esc(k.key)}</code></div>`; };
  document.querySelectorAll('[data-rk]').forEach(b => b.onclick = async () => { await api('/api/api-keys/' + b.dataset.rk, { method: 'DELETE' }); route(); });
  $('#tlc').onclick = async () => { const r = await api('/api/partner/connect'); location.href = r.authorize_url; };
}; /* end role-only page */

/* ---------------- labels ---------------- */
PAGES.labels = async (arg) => {
  if (arg) return labelReport(+arg);
  const rows = await api('/api/labels'), reqs = IS_ADMIN ? await api('/api/admin/label-requests').catch(() => []) : [];
  const tot = rows.reduce((a, l) => ({ r: a.r + l.releases, t: a.t + l.tracks, s: a.s + l.streams, m: a.m + l.revenue_cents }), { r: 0, t: 0, s: 0, m: 0 });
  $('#main').innerHTML = header(IS_ADMIN ? 'Labels' : 'My Labels', IS_ADMIN ? 'Every label across all accounts, with its owner' : 'Release your music under your own label names', `<button class="btn pri" id="nl">${ic('plus', '#fff')}Create label</button>`) +
    `<div class="grid">${IS_ADMIN ? labelRequestsCard(reqs) : labelStatusNote(rows)}<div class="grid g4">${kpi('Labels', rows.filter(l => l.status === 'approved' || !l.status).length, 'tag', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi('Releases', num(tot.r), 'disc', 'linear-gradient(135deg,#22d3ee,#3b82f6)')}${kpi('Streams', short(tot.s), 'chart', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}${kpi(IS_ADMIN ? 'Gross revenue' : 'My earnings', money(tot.m), 'coin', 'linear-gradient(135deg,#ffb35c,#f97316)')}</div>
    <div class="card"><h3>Labels overview</h3><div class="scroll"><table class="tbl"><tr><th>Label</th>${IS_ADMIN ? '<th>Owner</th>' : ''}<th class="num">Releases</th><th class="num">Live</th><th class="num">Tracks</th><th class="num">Streams</th><th class="num">${IS_ADMIN ? 'Revenue (gross)' : 'Earnings'}</th><th></th></tr>
    ${rows.filter(l => IS_ADMIN ? l.status !== 'pending' : true).map(l => `<tr><td><div class="rel"><div class="logo" style="width:38px;height:38px;font-size:13px">${esc(initials(l.name) || 'L')}</div><div><b><a href="#/labels/${l.id}">${esc(l.name)}</a></b><small>${l.is_house ? 'Main label' : 'Label'} ${labelPill(l)}</small>${l.status === 'declined' && l.decline_reason ? `<small class="decl">Reason: ${esc(l.decline_reason)}</small>` : ''}</div></div></td>${IS_ADMIN ? `<td>${esc(l.owner_name)}${l.owner_role === 'admin' ? ' <span class="pill s-live">admin</span>' : ''}</td>` : ''}<td class="num">${num(l.releases)}</td><td class="num">${num(l.live)}</td><td class="num">${num(l.tracks)}</td><td class="num">${num(l.streams)}</td><td class="num">${money(l.revenue_cents)}</td>
      <td><a class="btn sm" href="#/labels/${l.id}">Report</a>${(!l.is_house || IS_ADMIN) ? ` <button class="btn sm ghost" data-rn="${l.id}" data-n="${esc(l.name)}">Rename</button>` : ''}${!l.is_house && !l.releases ? ` <button class="btn sm ghost" data-dl="${l.id}">Delete</button>` : ''}</td></tr>`).join('') || `<tr><td colspan="8" class="muted">No labels yet</td></tr>`}</table></div>
    <p class="muted small">${IS_ADMIN ? 'The main label “' + BN() + '” is available to every artist. Artists can add their own labels; each artist only sees their own.' : 'You can always release under the main label “' + BN() + '” or under one of your own labels. Earnings shown are yours.'}</p></div></div>`;
  $('#nl').onclick = () => labelCreateModal();
  wireLabelRequests();
  document.querySelectorAll('[data-rn]').forEach(b => b.onclick = () => {
    const m = modal(`<h2>Rename label</h2><p class="muted">Releases that are not delivered yet follow the new name. Releases already in stores keep their label until you request a metadata change.</p><div id="rne"></div><label class="f"><span>Label name</span><input id="rnn" maxlength="100" value="${esc(b.dataset.n)}"></label><div class="split"><button class="btn" id="rnc">Cancel</button><button class="btn pri" id="rno">Save</button></div>`);
    $('#rnc', m).onclick = () => m.remove();
    $('#rno', m).onclick = async () => { try { await api('/api/labels/' + b.dataset.rn, { method: 'PATCH', json: { name: $('#rnn', m).value } }); m.remove(); toast('Label renamed'); route(); } catch (e) { $('#rne', m).innerHTML = errBox(e); } };
  });
  document.querySelectorAll('[data-dl]').forEach(b => b.onclick = async () => { if (!confirm('Delete this label?')) return; try { await api('/api/labels/' + b.dataset.dl, { method: 'DELETE' }); toast('Label deleted'); route(); } catch (e) { toast(e.message); } });
};
const labelPill = l => l.status === 'pending' ? '<span class="pill s-in_review">Waiting for approval</span>' : l.status === 'declined' ? '<span class="pill s-rejected">Not approved</span>' : '';
function labelStatusNote(rows) {
  const p = rows.filter(l => l.status === 'pending').length, d = rows.filter(l => l.status === 'declined').length;
  if (!p && !d) return '';
  return `<div class="infonote">${ic('tag')}<span>${p ? `<b>${p} label request${p === 1 ? '' : 's'} waiting for approval.</b> You'll get a message in your Inbox as soon as the ${BN()} team decides. ` : ''}${d ? `${d} label${d === 1 ? ' was' : 's were'} not approved — see the reason below. You can request a different name any time.` : ''}</span></div>`;
}
function labelRequestsCard(reqs) {
  return `<div class="card lreq"><h3>New label requests <small>${reqs.length ? reqs.length + ' waiting' : 'none waiting'}</small></h3>${reqs.length ? `<div class="lreq-list">${reqs.map(q => `<div class="lreq-row"><div class="logo" style="width:40px;height:40px;font-size:13px">${esc(initials(q.name) || 'L')}</div><div class="lreq-t"><b>${esc(q.name)}</b><small>${esc(q.owner_name)} · ${esc(q.owner_email)} · requested ${esc(fmtDate(q.created_at))} · ${num(q.owner_labels)} approved label${q.owner_labels === 1 ? '' : 's'}</small></div><div class="lreq-a"><button class="btn sm pri" data-lok="${q.id}">Accept</button><button class="btn sm ghost" data-lno="${q.id}" data-n="${esc(q.name)}">Decline</button></div></div>`).join('')}</div>` : '<p class="muted small">When an artist asks for a new label it shows up here for you to accept or decline.</p>'}</div>`;
}
function wireLabelRequests() {
  document.querySelectorAll('[data-lok]').forEach(b => b.onclick = async () => { b.disabled = true; try { await api(`/api/labels/${b.dataset.lok}/approve`, { method: 'POST' }); toast('Label approved'); route(); } catch (e) { b.disabled = false; toast(e.message); } });
  document.querySelectorAll('[data-lno]').forEach(b => b.onclick = () => {
    const m = modal(`<h2>Decline “${esc(b.dataset.n)}”</h2><p class="muted">The artist sees this reason and can ask for a different name.</p><div id="lde"></div>
      <div class="chips">${['Name is too close to an existing label', 'Name uses a famous brand or artist name', 'Name has words that stores do not allow', 'Please send proof that you own this label name'].map(t => `<button class="chip" data-lr="${esc(t)}">${esc(t)}</button>`).join('')}</div>
      <label class="f"><span>Reason</span><textarea id="ldr" rows="3" maxlength="300"></textarea></label><div class="split"><button class="btn" id="ldc">Cancel</button><button class="btn pri" id="ldo">Decline label</button></div>`);
    m.querySelectorAll('[data-lr]').forEach(c => c.onclick = () => { $('#ldr', m).value = c.dataset.lr; });
    $('#ldc', m).onclick = () => m.remove();
    $('#ldo', m).onclick = async () => { try { await api(`/api/labels/${b.dataset.lno}/decline`, { method: 'POST', json: { reason: $('#ldr', m).value } }); m.remove(); toast('Label declined'); route(); } catch (e) { $('#lde', m).innerHTML = errBox(e.message.includes('reason') || e.message.includes('least') ? { message: 'Please write a short reason' } : e); } };
  });
}
async function labelCreateModal() {
  if (!IS_ADMIN) return newLabelModal(null, () => route());
  const users = await api('/api/users');
  const m = modal(`<h2>Create a label</h2><p class="muted">Create a label for your own catalog or for an artist account.</p><div id="lce"></div>
    <label class="f"><span>Label name</span><input id="lcn" maxlength="100" placeholder="e.g. Northside Records"></label>
    <label class="f"><span>Owner</span><select id="lco"><option value="">My own catalog (${esc(S.me.name)})</option>${users.map(u => `<option value="${u.id}">${esc(u.name)}</option>`).join('')}</select></label>
    <div class="split"><button class="btn" id="lcc">Cancel</button><button class="btn pri" id="lcok">Create label</button></div>`);
  $('#lcc', m).onclick = () => m.remove();
  $('#lcok', m).onclick = async () => { try { await api('/api/labels', { method: 'POST', json: { name: $('#lcn', m).value, owner_id: $('#lco', m).value ? +$('#lco', m).value : null } }); m.remove(); toast('Label created'); route(); } catch (e) { $('#lce', m).innerHTML = errBox(e); } };
}
async function labelReport(id) {
  const r = await api(`/api/labels/${id}/report`), t = r.totals;
  const months = r.by_month.map(x => ({ month: x.k, revenue_cents: x.revenue_cents, streams: x.streams }));
  $('#main').innerHTML = header(`${esc(r.label.name)} <span class="muted" style="font-size:.55em">${r.label.is_house ? 'main label' : 'label'}</span>`, IS_ADMIN ? `Owner: ${esc(r.label.owner_name || '')} · all releases under this label` : 'Your releases under this label · your earnings', `<a class="btn" href="#/labels">All labels</a><a class="btn" href="#/releases?label=${id}">Releases</a><a class="btn pri" href="#/new">${ic('plus', '#fff')}New release</a>`) +
    `<div class="grid"><div class="grid g4">${kpi('Releases', `${num(t.releases)} <small class="muted" style="font-size:.45em">${num(t.live)} live</small>`, 'disc', 'linear-gradient(135deg,#7c5cff,#a78bfa)')}${kpi('Tracks', num(t.tracks), 'music', 'linear-gradient(135deg,#22d3ee,#3b82f6)')}${kpi('Streams', short(t.streams), 'chart', 'linear-gradient(135deg,#ff4fa3,#ff8fab)')}${kpi(IS_ADMIN ? 'Revenue (gross)' : 'My earnings', money(t.revenue_cents), 'coin', 'linear-gradient(135deg,#ffb35c,#f97316)')}</div>
    ${IS_ADMIN ? `<div class="grid g3">${kpiCard('You keep', money(t.admin_cents), 'from this label', 'up', 'linear-gradient(135deg,#ff4f8b,#ff7a59)')}${kpiCard('Artists\u2019 share', money(t.user_cents), 'from this label', 'warn', 'linear-gradient(135deg,#ffb347,#ff8c1a)')}${kpiCard('Stores', r.by_store.length, `${r.by_country.length} countries`, 'up', 'linear-gradient(135deg,#34f5c5,#22d3ee)')}</div>` : ''}
    <div class="card tilt"><h3>By month <small>bars = ${IS_ADMIN ? 'revenue' : 'earnings'} · line = streams</small></h3>${comboChart(months.slice(-12), 'revenue_cents', 'streams', { id: 'lr' })}</div>
    <div class="grid g2"><div class="card"><h3>By store</h3><table class="tbl compact"><tr><th>Store</th><th class="num">Streams</th><th class="num">${IS_ADMIN ? 'Revenue' : 'Earnings'}</th></tr>${r.by_store.map(x => `<tr><td>${esc(x.name)}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.revenue_cents)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">No streams yet</td></tr>'}</table></div>
    <div class="card"><h3>By country</h3><table class="tbl compact"><tr><th>Country</th><th class="num">Streams</th><th class="num">${IS_ADMIN ? 'Revenue' : 'Earnings'}</th></tr>${r.by_country.slice(0, 15).map(x => `<tr><td>${flag(x.k)} ${esc(countryName(x.k))}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.revenue_cents)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">No streams yet</td></tr>'}</table></div></div>
    <div class="card"><h3>Releases under ${esc(r.label.name)}</h3><div class="scroll"><table class="tbl"><tr><th>Release</th>${IS_ADMIN ? '<th>Owner</th>' : ''}<th>Release date</th><th class="num">Tracks</th><th class="num">Streams</th><th class="num">${IS_ADMIN ? 'Revenue' : 'Earnings'}</th><th>Status</th></tr>${r.releases.map(x => `<tr><td><div class="rel">${cover(x.id)}<div><b><a href="#/releases/${x.id}">${esc(x.title)}</a></b><small>${esc((x.primary_artists || []).join(', '))}</small></div></div></td>${IS_ADMIN ? `<td>${esc(x.owner_name)}</td>` : ''}<td>${esc(x.release_date || '—')}</td><td class="num">${x.tracks}</td><td class="num">${num(x.streams)}</td><td class="num">${money(x.revenue_cents)}</td><td>${pill(x.status)}</td></tr>`).join('') || '<tr><td colspan="7" class="muted">No releases under this label yet</td></tr>'}</table></div></div></div>`;
}

/* ---------------- payout / withdraw (artist) ---------------- */
const METHOD_NAMES = { upi: 'UPI', bank: 'Bank transfer', paypal: 'PayPal' };
if (!IS_ADMIN) PAGES.wallet = async () => {
  if (IS_ADMIN) { location.hash = '#/withdrawals'; return; }
  const w = await api('/api/wallet'), d = w.details || {};
  const can = w.available_cents >= w.min_withdrawal_cents && Object.keys(d).some(k => METHOD_NAMES[k]);
  $('#main').innerHTML = header('Payout / Withdraw', 'Your earnings are paid to you by ' + BN() + '') +
    `<div class="grid"><div class="grid g4">${kpiCard('Available to withdraw', money(w.available_cents), `minimum ${money(w.min_withdrawal_cents)}`, 'up', 'linear-gradient(135deg,#5b8cff,#8b5cf6)')}${kpiCard('Requested', money(w.pending_cents), 'being processed', 'warn', 'linear-gradient(135deg,#ffb347,#ff8c1a)')}${kpiCard('Paid to you', money(w.paid_cents), 'all time', 'up', 'linear-gradient(135deg,#34f5c5,#22d3ee)')}${kpiCard('Total earned', money(w.earned_cents), 'all time', 'up', 'linear-gradient(135deg,#ff4f8b,#ff7a59)')}</div>
    <div class="grid g2"><div class="card tilt"><h3>Request a withdrawal</h3><div id="wde"></div>
      ${Object.keys(d).some(k => METHOD_NAMES[k]) ? '' : '<div class="warnbox">Save your payout details first (right).</div>'}
      <div class="row"><label class="f"><span>Amount (USD)</span><input id="wda" type="number" step="0.01" min="0" value="${(w.available_cents / 100).toFixed(2)}"></label>
      <label class="f"><span>Pay me by</span><select id="wdm">${Object.keys(METHOD_NAMES).filter(k => d[k]).map(k => `<option value="${k}" ${k === w.preferred ? 'selected' : ''}>${METHOD_NAMES[k]} · ${esc(d[k])}</option>`).join('')}</select></label></div>
      <button class="btn pri" id="wdgo" ${can ? '' : 'disabled'}>${ic('send', '#fff')}Request withdrawal</button>
      <p class="muted small">Requests are reviewed by ${BN()}. You will see the payment reference here once it is paid.</p></div>
    <div class="card tilt"><h3>Payout details <small>stored encrypted</small></h3><div id="pde"></div>
      <div class="chips" style="margin-bottom:10px">${Object.entries(METHOD_NAMES).map(([k, n]) => `<span class="chip ${(w.preferred || 'upi') === k ? 'on' : ''}" data-pref="${k}">${n}${d[k] ? ' ✓' : ''}</span>`).join('')}</div>
      <div id="pdf"></div></div></div>
    <div class="card"><h3>Withdrawal history</h3><div class="scroll"><table class="tbl"><tr><th>Requested</th><th>Method</th><th>To</th><th class="num">Amount</th><th>Status</th><th>Reference</th><th></th></tr>${w.withdrawals.map(x => `<tr><td>${esc(fmtDate(x.created_at))}</td><td>${esc(METHOD_NAMES[x.method] || x.method)}</td><td class="small">${esc(x.masked)}</td><td class="num">${money(x.amount_cents)}</td><td>${pill(x.status)}</td><td class="small">${esc(x.reference || '—')}</td><td>${x.status === 'requested' ? `<button class="btn sm ghost" data-wc="${x.id}">Cancel</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="7" class="muted">No withdrawals yet</td></tr>'}</table></div></div></div>`;
  let pref = w.preferred || 'upi';
  const form = () => {
    const saved = k => d[k] ? `<p class="muted small">Saved: <b>${esc(d[k])}</b>${k === 'bank' && d.bank_holder ? ' · ' + esc(d.bank_holder) : ''} — enter again to change.</p>` : '';
    $('#pdf').innerHTML = (pref === 'upi' ? `${saved('upi')}<label class="f"><span>UPI ID</span><input id="pu" placeholder="name@okbank" autocomplete="off"></label>` :
      pref === 'bank' ? `${saved('bank')}<div class="row"><label class="f"><span>Account holder name</span><input id="pbh" autocomplete="off"></label><label class="f"><span>Bank name</span><input id="pbn" autocomplete="off"></label></div><div class="row"><label class="f"><span>Account number</span><input id="pba" inputmode="numeric" autocomplete="off"></label><label class="f pb-in"><span>IFSC</span><input id="pbi" placeholder="SBIN0001234" autocomplete="off"></label><label class="f pb-x"><span>SWIFT / BIC</span><input id="pbs" placeholder="DEUTDEFF" autocomplete="off"></label></div>${countrySelect('pbc', 'Bank country', 'IN')}` :
        `${saved('paypal')}<label class="f"><span>PayPal email</span><input id="ppe" type="email" autocomplete="off"></label>`) + `<button class="btn pri" id="pdsave">Save payout details</button>`;
    const pbc = $('#pbc'); if (pbc) { const sync = () => { const inn = pbc.value === 'IN'; $('.pb-in').style.display = inn ? '' : 'none'; $('.pb-x').style.display = inn ? 'none' : ''; $('#pba').inputMode = inn ? 'numeric' : 'text'; $('#pba').previousElementSibling.textContent = inn ? 'Account number' : 'Account number / IBAN'; }; pbc.onchange = sync; sync(); }
    $('#pdsave').onclick = async () => {
      const v = id => ($(id) ? $(id).value.trim() : '');
      const body = { preferred: pref };
      if (pref === 'upi') body.upi_id = v('#pu'); if (pref === 'bank') Object.assign(body, { bank_holder: v('#pbh'), bank_name: v('#pbn'), bank_account: v('#pba'), bank_ifsc: v('#pbi').toUpperCase(), bank_country: v('#pbc'), bank_swift: v('#pbs').toUpperCase() }); if (pref === 'paypal') body.paypal_email = v('#ppe');
      if (pref !== 'upi' && d.upi && !body.upi_id) { } // other saved methods are replaced only when re-entered
      try { await api('/api/wallet/details', { method: 'PUT', json: body }); toast('Payout details saved'); route(); } catch (e) { $('#pde').innerHTML = errBox(e); }
    };
  };
  form();
  document.querySelectorAll('[data-pref]').forEach(c => c.onclick = () => { pref = c.dataset.pref; document.querySelectorAll('[data-pref]').forEach(x => x.classList.toggle('on', x === c)); form(); });
  $('#wdgo').onclick = async () => { try { await api('/api/wallet/withdraw', { method: 'POST', json: { amount: +$('#wda').value, method: $('#wdm').value || null } }); toast('Withdrawal requested'); route(); } catch (e) { $('#wde').innerHTML = errBox(e); } };
  document.querySelectorAll('[data-wc]').forEach(b => b.onclick = async () => { await api(`/api/wallet/withdraw/${b.dataset.wc}/cancel`, { method: 'POST' }); toast('Request cancelled'); route(); });
}; /* end role-only page */

/* ---------------- payout requests (admin) ---------------- */
if (IS_ADMIN) PAGES.withdrawals = async () => {
  if (!IS_ADMIN) { location.hash = '#/wallet'; return; }
  const [rows, st] = await Promise.all([api('/api/admin/withdrawals'), api('/api/admin/settings')]);
  const open = rows.filter(x => ['requested', 'approved'].includes(x.status));
  $('#main').innerHTML = header('Payout Requests', 'Artists ask for their balance here. Pay them, then mark Paid with the reference number.') +
    `<div class="grid"><div class="grid g3">${kpiCard('Waiting', String(open.length), money(open.reduce((a, x) => a + x.amount_cents, 0)), 'warn', 'linear-gradient(135deg,#ffb347,#ff8c1a)')}${kpiCard('Paid via requests', String(rows.filter(x => x.status === 'paid').length), money(rows.filter(x => x.status === 'paid').reduce((a, x) => a + x.amount_cents, 0)), 'up', 'linear-gradient(135deg,#34f5c5,#22d3ee)')}
      <div class="card kpi tilt"><div class="l">Minimum withdrawal (USD)</div><div class="split" style="gap:8px;margin-top:8px"><input id="minw" type="number" step="0.01" min="0" value="${st.min_withdrawal.toFixed(2)}"><button class="btn sm pri" id="minsave">Save</button></div><div class="sub muted">artists cannot request less</div></div></div>
    <div class="card"><h3>Queue</h3><div class="scroll"><table class="tbl"><tr><th>#</th><th>Artist</th><th>Requested</th><th>Method</th><th>To</th><th class="num">Amount</th><th>Status</th><th>Reference</th><th></th></tr>${rows.map(x => `<tr><td>${x.id}</td><td><b>${esc(x.name)}</b><div class="muted small">${esc(x.email)}</div></td><td class="small">${esc(fmtDate(x.created_at))}</td><td>${esc(METHOD_NAMES[x.method] || x.method)}</td><td class="small">${esc(x.masked)}</td><td class="num"><b>${money(x.amount_cents)}</b></td><td>${pill(x.status)}</td><td class="small">${esc(x.reference || '—')}</td>
      <td>${['requested', 'approved'].includes(x.status) ? `${x.status === 'requested' ? `<button class="btn sm" data-wa="${x.id}">Approve</button> ` : ''}<button class="btn sm pri" data-wp="${x.id}">Mark paid</button> <button class="btn sm ghost" data-wr="${x.id}">Reject</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="9" class="muted">No requests yet</td></tr>'}</table></div></div></div>`;
  const act = async (id, body) => { await api('/api/admin/withdrawals/' + id, { method: 'PATCH', json: body }); toast('Updated'); route(); };
  document.querySelectorAll('[data-wa]').forEach(b => b.onclick = () => act(b.dataset.wa, { status: 'approved' }).catch(e => toast(e.message)));
  document.querySelectorAll('[data-wr]').forEach(b => b.onclick = () => { const n = prompt('Reason (shown in the log)', ''); if (n !== null) act(b.dataset.wr, { status: 'rejected', note: n }).catch(e => toast(e.message)); });
  document.querySelectorAll('[data-wp]').forEach(b => b.onclick = async () => {
    const x = rows.find(r => r.id === +b.dataset.wp);
    const m = modal(`<h2>Mark request #${x.id} as paid</h2><p class="muted">${esc(x.name)} · <b>${money(x.amount_cents)}</b> by ${esc(METHOD_NAMES[x.method] || x.method)}</p><div id="wpd" class="okbox small"><button class="btn sm" id="wrev">Show full payout details</button></div><div id="wpe"></div>
      <label class="f"><span>Payment reference (UTR / transaction ID) *</span><input id="wref" maxlength="120"></label><label class="f"><span>Note</span><input id="wnote" maxlength="500"></label>
      <div class="split"><button class="btn" id="wpc">Cancel</button><button class="btn pri" id="wpok">Mark paid</button></div>`);
    $('#wrev', m).onclick = async () => { const r = await api(`/api/admin/withdrawals/${x.id}/details`); $('#wpd', m).innerHTML = Object.entries(r.details).map(([k, v]) => `<div><span class="muted">${esc(k.replace(/_/g, ' '))}:</span> <b>${esc(v)}</b></div>`).join(''); };
    $('#wpc', m).onclick = () => m.remove();
    $('#wpok', m).onclick = async () => { try { await api('/api/admin/withdrawals/' + x.id, { method: 'PATCH', json: { status: 'paid', reference: $('#wref', m).value, note: $('#wnote', m).value } }); m.remove(); toast('Marked paid'); route(); } catch (e) { $('#wpe', m).innerHTML = errBox(e); } };
  });
  $('#minsave').onclick = async () => { try { await api('/api/admin/settings', { method: 'PUT', json: { min_withdrawal: +$('#minw').value } }); toast('Minimum saved'); } catch (e) { toast(e.message); } };
}; /* end role-only page */

route();
