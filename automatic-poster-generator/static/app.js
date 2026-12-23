/* Golden Era Posters – single-page app (no build step, no external libraries). */
'use strict';

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k === 'html') el.innerHTML = v; // only ever used with constant strings
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const main = () => $('#main');
function setView(...nodes) {
  const m = main();
  m.replaceChildren(...nodes.flat().filter((n) => n !== null && n !== undefined && n !== false));
  m.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
function toast(msg, ms = 2600) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove('show'), ms);
}
function openModal(...nodes) {
  const m = $('#modal');
  $('#modalBody').replaceChildren(...nodes);
  m.hidden = false;
  const f = m.querySelector('button, input, textarea, a');
  if (f) f.focus();
}
function closeModal() { $('#modal').hidden = true; }
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#modal').hidden) closeModal(); });
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

function fmtDate(iso) {
  if (!iso) return 'date unknown';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
const todayISO = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const clone = (o) => JSON.parse(JSON.stringify(o));

// ---------------------------------------------------------------------- api
class ApiError extends Error {}
async function api(method, url, body, isForm) {
  const opts = { method, headers: {}, credentials: 'same-origin' };
  if (body !== undefined) {
    if (isForm) opts.body = body;
    else { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  }
  let r;
  const NET = window.GEP_NET;
  try { r = await (NET && NET.supported ? NET.fetch(url, opts) : fetch(url, opts)); }
  catch (e) {
    if (NET && NET.mode === 'away') throw new ApiError(e.message);
    throw new ApiError('Cannot reach the laptop. Is the app still running, and are you on the same Wi‑Fi?');
  }
  if (r.status === 401) {
    if (location.hash !== '#/pair') location.hash = '#/pair';
    throw new ApiError('Please connect with the PIN first.');
  }
  let data = null;
  try { data = await r.json(); } catch (e) { /* not json */ }
  if (!r.ok) throw Object.assign(new ApiError((data && data.detail) || `Something went wrong (${r.status}).`), { status: r.status });
  return data;
}
const GET = (u) => api('GET', u);
const POST = (u, b) => api('POST', u, b === undefined ? {} : b);
const PUT = (u, b) => api('PUT', u, b);
const DEL = (u) => api('DELETE', u);
const UPLOAD = (u, fd) => api('POST', u, fd, true);

const S = { status: null, meta: null };
async function loadStatus() {
  S.status = await GET('/api/status');
  if (S.status.paired && !S.meta) S.meta = await GET('/api/meta');
  return S.status;
}

// clipboard with fallback for http:// on the home network (no secure context)
async function copyText(text, label = 'Copied', quiet = false) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      if (!quiet) toast(label + ' ✓');
      return true;
    }
  } catch (e) { /* fall through */ }
  const ta = h('textarea', { class: 'copybox', readonly: true });
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  ta.remove();
  if (ok) { if (!quiet) toast(label + ' ✓'); return true; }
  const box = h('textarea', { class: 'copybox', readonly: true, 'aria-label': 'Text to copy' });
  box.value = text;
  openModal(
    h('h2', { id: 'modalTitle' }, 'Copy this text'),
    h('p', {}, 'Your browser did not allow automatic copying. Press and hold (or right‑click) in the box below and choose Copy. The text is already selected.'),
    box,
    h('div', { class: 'row', style: { marginTop: '12px' } }, h('button', { class: 'btn primary', onclick: closeModal }, 'Done')),
  );
  setTimeout(() => { box.focus(); box.select(); }, 50);
  return false;
}

// A Copy button whose "copied" note appears beside it, only after the copy really worked.
// The most recently copied post is remembered, so a screen can show which caption is on the clipboard.
const LAST_COPIED = 'gep_last_copied';
// The caption is asked for again at that moment: an old page, a changed post or an ended offer copies nothing.
async function currentCaption(p, draft) {
  const url = `/api/posts/${p.id}/caption?` + (draft ? 'draft=true' : 'token=' + encodeURIComponent(p.release_token || ''));
  if (window.isSecureContext) return (await GET(url)).text;
  // On the home Wi‑Fi (http) a phone only allows copying straight from the tap, so this one request is made in step.
  const x = new XMLHttpRequest();
  x.open('GET', url, false);
  try { x.send(); } catch (e) { throw new ApiError('Cannot reach the laptop, so the caption could not be checked.'); }
  let d = {};
  try { d = JSON.parse(x.responseText); } catch (e) { /* not json */ }
  if (x.status !== 200) throw new ApiError(d.detail || 'The caption could not be checked.');
  return d.text;
}
function copyCaptionBtn(p, label = '📋 Copy caption', cls = 'btn', draft = false) {
  const note = h('span', { class: 'copy-note', role: 'status', 'aria-live': 'polite' });
  const btn = h('button', { class: cls, onclick: async () => {
    note.textContent = '';
    const got = currentCaption(p, draft);
    let ok = false;
    try {
      if (window.isSecureContext && window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        try {
          await navigator.clipboard.write([new ClipboardItem({ 'text/plain': got.then((t) => new Blob([t], { type: 'text/plain' })) })]);
          ok = true;
        } catch (e) { /* refused below, or this browser wants the simple way */ }
      }
      const text = await got;
      if (!ok) ok = await copyText(text, '', true);
    } catch (e) {
      note.replaceChildren(h('span', { class: 'copy-refused', role: 'alert' }, 'Not copied. ', e.message, ' ', h('button', { class: 'btn small', onclick: () => route() }, 'Show the latest')));
      return;
    }
    if (ok) {
      sessionStorage.setItem(LAST_COPIED, p.id);
      document.querySelectorAll('[data-copied-for]').forEach((el) => { el.hidden = el.dataset.copiedFor !== p.id; });
      document.querySelectorAll('.copy-note').forEach((n) => { n.textContent = ''; });   // only the latest copy says "copied"
      note.textContent = '✓ Caption copied';
    }
  } }, label);
  return h('span', { class: 'copy-wrap' }, btn, note);
}
// A download that is checked when pressed: an old page gets the reason instead of a broken file.
function releaseLink(p, href, cls, text) {
  const url = href + (href.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(p.release_token || '');
  return h('a', { class: cls, href: url, download: '', onclick: async (e) => {
    if (e.currentTarget.dataset.ok) return;
    e.preventDefault();
    const a = e.currentTarget;
    try { await GET(`/api/posts/${p.id}/caption?token=` + encodeURIComponent(p.release_token || '')); }
    catch (err) { toast(err.message, 7000); return; }
    a.dataset.ok = '1'; a.click(); delete a.dataset.ok;
  } }, text);
}
function lastCopiedMark(p) {
  return h('p', { class: 'last-copied', 'data-copied-for': p.id, hidden: sessionStorage.getItem(LAST_COPIED) !== p.id || null },
    '📋 This post’s caption was copied last');
}
// Where files go on this device, told plainly. Only says the laptop has a file when it does.
function deviceLine() {
  if (S.status.is_laptop) return h('p', { class: 'small device-line' }, '“Save to Downloads” puts each post in its own folder on this laptop: Downloads › Golden Era › the post’s name, with the picture(s) in order and caption.txt.');
  if (window.GEP_NET && GEP_NET.mode === 'away') return h('p', { class: 'notice info device-line' }, h('strong', {}, 'The laptop is off. '),
    'These pictures were made on this phone and are only on this phone. When the phone connects to the laptop again, the laptop makes its own copy. Before posting from the laptop, check that the post shows Ready there. If it says the picture is missing, press “Look at it again in Today” on the laptop.');
  return h('p', { class: 'small device-line' }, 'Downloads go to this phone. The laptop has the same approved files: on the laptop, open Saved posts → Ready.');
}
const ONE_AT_A_TIME = 'Finish one post at a time. Download it, copy its caption and paste it into Meta before copying the next caption.';
const NOT_POSTED = 'Downloading, copying or opening Meta does not post anything.';
function flashLine() {
  const m = sessionStorage.getItem('gep_flash');
  if (!m) return null;
  sessionStorage.removeItem('gep_flash');
  return h('p', { class: 'flash', role: 'status' }, m);
}

function errorBox(e) {
  return h('div', { class: 'notice bad', role: 'alert' }, e.message || String(e));
}
function backLink(href, text = 'Back') {
  return h('a', { class: 'back', href }, '← ', text);
}

// text size
(function textSize() {
  let fs = parseInt(localStorage.getItem('gep_fs') || '18', 10);
  const apply = () => { document.documentElement.style.setProperty('--fs', fs + 'px'); localStorage.setItem('gep_fs', fs); };
  apply();
  $('#textBigger').onclick = () => { fs = Math.min(26, fs + 2); apply(); };
  $('#textSmaller').onclick = () => { fs = Math.max(14, fs - 2); apply(); };
})();

// ------------------------------------------------------------------- router
const routes = [
  [/^#?\/?$/, viewToday],
  [/^#\/home$/, viewHome],
  [/^#\/today\/review\/(\w+)$/, viewTodayReview],
  [/^#\/today\/summary$/, viewTodaySummary],
  [/^#\/today\/ready$/, viewTodayReady],
  [/^#\/more$/, viewMore],
  [/^#\/family$/, viewFamily],
  [/^#\/(?:finish|family\/check)\/(\w+)$/, viewFinish],
  [/^#\/pair$/, viewPair],
  [/^#\/suggest$/, viewSuggest],
  [/^#\/edit\/(\w+)$/, viewEditor],
  [/^#\/check\/(\w+)$/, viewCheck],
  [/^#\/posts$/, viewPosts],
  [/^#\/post\/(\w+)$/, viewPost],
  [/^#\/developer$/, viewDeals],
  [/^#\/developer\/new$/, () => viewDeveloper(null)],
  [/^#\/developer\/(\w+)$/, viewDeveloper],
  [/^#\/deal\/(\w+)$/, viewDeal],
  [/^#\/permit\/(\w+)$/, viewPermit],
  [/^#\/design\/(\w+)$/, viewDesigns],
  [/^#\/artwork$/, viewArtwork],
  [/^#\/clean\/(\w+)$/, viewCleanup],
  [/^#\/week$/, viewWeek],
  [/^#\/replies$/, viewReplies],
  [/^#\/settings$/, viewSettings],
  [/^#\/help$/, viewHelp],
  [/^#\/news$/, viewNews],
  [/^#\/welcome$/, viewWelcome],
  [/^#\/trust$/, viewTrust],
  [/^#\/swipe$/, viewSwipeLibrary],
  [/^#\/enquiry$/, viewEnquiry],
  [/^#\/property$/, () => viewProperty(null)],
  [/^#\/property\/(\w+)$/, viewProperty],
];
let leaveGuard = null;
// Keep the tab bar just under the top bar, whatever the text size (the top bar grows with large text).
(() => {
  const bar = document.querySelector('.topbar');
  if (!bar || !window.ResizeObserver) return;
  new ResizeObserver(() => document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + 'px')).observe(bar);
})();

function markTab(hash) {
  const tab = /^#\/(developer|deal\/|permit\/|clean\/)/.test(hash) ? 'developer'
    : /^#\/(posts|post\/|week|finish\/|design\/)/.test(hash) ? 'posts'
      : /^#\/(more|settings|help|family|artwork|enquiry|replies|trust|news|property|swipe|suggest|edit|check|pair|welcome|home)/.test(hash) ? 'more' : 'today';
  document.querySelectorAll('.tabbar a').forEach((a) => {
    if (a.dataset.tab === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}

async function route() {
  if (leaveGuard && !leaveGuard()) return;
  leaveGuard = null;
  const hash = location.hash || '#/';
  markTab(hash);
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      try {
        if (hash !== '#/pair') {
          await loadStatus();
          if (!S.status.paired) { location.hash = '#/pair'; return; }
        }
        await fn(...m.slice(1));
      } catch (e) {
        setView(h('h1', {}, 'Sorry'), errorBox(e), h('a', { class: 'btn', href: '#/' }, 'Go to the home screen'));
      }
      return;
    }
  }
  location.hash = '#/';
}
window.addEventListener('hashchange', route);
if (window.GEP_NET) window.GEP_NET.isEditing = () => Editor.dirty;
window.addEventListener('beforeunload', (e) => { if (Editor.dirty) { e.preventDefault(); e.returnValue = ''; } });

// --------------------------------------------------------------------- home
async function viewHome() {
  const s = S.status.settings || {};
  if (!s.onboarding_done && S.status.is_laptop) { location.hash = '#/welcome'; return; }
  setView(
    h('div', { class: 'home-hero' },
      h('img', { src: '/api/logo.png', alt: 'Golden Era Properties logo', onerror: (e) => e.target.remove() }),
      h('h1', {}, 'Good to see you!'),
      h('p', { class: 'lead' }, 'What would you like to do?')),
    h('div', { class: 'home-actions' },
      h('a', { class: 'big-action primary', href: '#/suggest' },
        h('span', { class: 'ico', 'aria-hidden': 'true' }, '✨'),
        h('span', {}, 'What should I post today?', h('small', {}, 'Checks the latest Dubai property news, then shows 4 ready posters'))),
      h('a', { class: 'big-action', href: '#/property' },
        h('span', { class: 'ico', 'aria-hidden': 'true' }, '🏠'),
        h('span', {}, 'A property we have', h('small', {}, 'Your photos of a home for sale or rent, made into posts'))),
      h('a', { class: 'big-action', href: '#/posts' },
        h('span', { class: 'ico', 'aria-hidden': 'true' }, '🗂️'),
        h('span', {}, 'My saved posts', h('small', {}, 'Download, copy captions, mark as posted')))),
    h('div', { class: 'home-more' },
      h('a', { class: 'btn', href: '#/enquiry' }, '📞 Someone got in touch'),
      h('a', { class: 'btn', href: '#/developer' }, '🏢 Brand a developer image'),
      h('a', { class: 'btn', href: '#/swipe' }, '🖐 Swipe posts'),
      h('a', { class: 'btn', href: '#/trust' }, '⭐ Clients & team'),
      h('a', { class: 'btn', href: '#/week' }, '📅 My week'),
      h('a', { class: 'btn', href: '#/replies' }, '💬 Reply templates'),
      h('a', { class: 'btn', href: '#/news' }, '📰 Paste a news link'),
      h('a', { class: 'btn', href: '#/settings' }, '⚙️ Settings / Help')),
  );
}

// ---------------------------------------------------------------- pairing
async function viewPair() {
  let st;
  try { st = await GET('/api/status'); } catch (e) { setView(errorBox(e)); return; }
  if (st.paired) { location.hash = '#/'; return; }
  const input = h('input', { type: 'text', inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: '6', class: 'pin-input', 'aria-label': '6-digit PIN' });
  const msg = h('div', { role: 'alert' });
  const go = async () => {
    msg.replaceChildren();
    try {
      await POST('/api/pair', { pin: input.value });
      toast('Connected ✓');
      location.hash = '#/';
      route();
    } catch (e) { msg.replaceChildren(errorBox(e)); }
  };
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
  setView(
    h('h1', {}, 'Connect this phone'),
    h('p', { class: 'lead' }, 'On the laptop, open Settings → “Connect phone”. Type the 6 numbers shown there.'),
    h('div', { class: 'card', style: { maxWidth: '460px' } },
      h('label', { class: 'field' }, 'PIN', input),
      h('button', { class: 'btn primary', onclick: go, style: { width: '100%' } }, 'Connect'),
      msg),
    h('p', { class: 'small' }, 'You only need to do this once on each phone.'),
  );
  input.focus();
}

// ---------------------------------------------------------------- welcome
async function viewWelcome() {
  const s = S.status.settings;
  const f = {};
  const field = (k, label, type = 'text') => {
    f[k] = h('input', { type, value: s[k] || '' });
    return h('label', { class: 'field' }, label, f[k]);
  };
  const logoImg = h('img', { src: '/api/logo.png?' + Date.now(), alt: 'Current logo', style: { maxWidth: '160px', background: '#0E1B33', padding: '10px', borderRadius: '10px' } });
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  file.onchange = async () => {
    const fd = new FormData(); fd.append('file', file.files[0]);
    try { const r = await UPLOAD('/api/logo', fd); logoImg.src = '/api/logo.png?' + Date.now(); toast('Logo saved ✓'); if (r.warning) toast(r.warning, 5000); }
    catch (e) { toast(e.message, 5000); }
  };
  const finish = async (save) => {
    const vals = { onboarding_done: true };
    if (save) for (const k of Object.keys(f)) vals[k] = f[k].value;
    await PUT('/api/settings', vals);
    location.hash = '#/';
  };
  setView(
    h('h1', {}, 'Welcome to Golden Era Posters'),
    h('p', { class: 'lead' }, 'One quick step: check the logo and contact details that go on every poster.'),
    h('div', { class: 'grid2' },
      h('div', { class: 'card' }, h('h2', {}, '1. Logo'), logoImg,
        h('p', { class: 'small' }, S.status.logo.uploaded ? 'Using your uploaded logo.' : 'Using the Golden Era crest supplied with the app. You can upload a sharper transparent PNG at any time.'),
        h('label', { class: 'field' }, 'Upload a different logo (transparent PNG is best)', file)),
      h('div', { class: 'card' }, h('h2', {}, '2. Contact details'),
        field('phone', 'Phone', 'tel'), field('email', 'Email', 'email'), field('website', 'Website'),
        h('p', { class: 'small' }, 'We do not label the phone number as WhatsApp.'))),
    h('div', { class: 'row', style: { marginTop: '16px' } },
      h('button', { class: 'btn primary', onclick: () => finish(true) }, 'Save and start'),
      h('button', { class: 'btn', onclick: () => finish(false) }, 'Skip for now')),
  );
}

// ------------------------------------------------------------ suggestions
async function renderPreview(comp, width = 540, slide = null) {
  const r = await POST('/api/render', { composition: comp, width, slide });
  return r;
}

async function viewSuggest() {
  const steps = h('ul', { class: 'steps' },
    h('li', { class: 'now' }, 'Checking the latest Dubai property news…'),
    h('li', {}, 'Choosing four different ideas'),
    h('li', {}, 'Drawing the posters'));
  setView(
    backLink('#/family', 'Family tools'),
    h('div', { class: 'progress', role: 'status', 'aria-live': 'polite' },
      h('div', { class: 'spinner', 'aria-hidden': 'true' }),
      h('h1', {}, 'Checking the latest Dubai property news…'),
      h('p', { class: 'small' }, 'This usually takes a few seconds. If the news cannot be reached, saved ideas are shown instead.'),
      steps),
  );
  let data;
  const controller = setTimeout(() => toast('Still working… the news sites are slow today.'), 9000);
  try {
    data = await POST('/api/suggest', {});
  } catch (e) {
    clearTimeout(controller);
    setView(backLink('#/family', 'Family tools'), errorBox(e), h('button', { class: 'btn primary', onclick: viewSuggest }, 'Try again'));
    return;
  }
  clearTimeout(controller);
  steps.children[0].className = 'done';
  steps.children[1].className = 'done';
  steps.children[2].className = 'now';

  const n = data.news;
  const cls = { ok: 'ok', no_articles: 'info', failed: 'warn', off: 'info', away: 'info' }[n.state] || 'info';
  const statusBox = h('div', { class: 'notice ' + cls, role: 'status' },
    h('strong', {}, n.text),
    h('div', { class: 'small' }, 'Checked: ', fmtDateTime(n.checked_at),
      n.state === 'failed' ? [' · Last successful check: ', n.last_success ? fmtDateTime(n.last_success) : 'never'] : null),
    sourceSummary(n.sources));
  const cards = h('div', { class: 'ideas' });
  const view = [
    backLink('#/family', 'Family tools'),
    h('h1', {}, 'Four ideas for today'),
    statusBox,
    h('p', { class: 'small' }, 'Pick the one you like. You can change words, colours, pictures and the logo next. These are suggestions, not a promise that one will perform best.'),
    cards,
    h('div', { class: 'row', style: { marginTop: '20px' } },
      h('button', { class: 'btn', onclick: viewSuggest }, '🔄 Show four different ideas'),
      h('a', { class: 'btn', href: '#/news' }, '📰 Paste a news link instead')),
  ];
  if (data.older_stories && data.older_stories.length) {
    view.push(h('details', { class: 'section', style: { marginTop: '16px' } },
      h('summary', {}, 'Older stories (not current news)'),
      h('div', { class: 'inner' }, h('p', { class: 'small' }, 'These are old articles still listed in a feed. They are not shown as today’s news.'),
        h('ul', {}, data.older_stories.map((o) => h('li', {}, `${o.title} – ${o.publisher}, ${o.published} `, h('a', { href: o.url, target: '_blank', rel: 'noopener' }, 'open')))))));
  }
  setView(...view);
  for (const idea of data.ideas) cards.appendChild(ideaCard(idea));
}

function sourceSummary(sources) {
  const ent = Object.entries(sources || {});
  if (!ent.length) return null;
  return h('details', {}, h('summary', { class: 'small' }, 'Which sources were checked?'),
    h('ul', { class: 'small' }, ent.map(([id, s]) => h('li', {}, `${s.publisher}: `,
      s.ok ? (s.skipped ? 'checked less than a minute ago' : `OK (${s.relevant ?? 0} relevant of ${s.items ?? 0})`) : `not available – ${s.error}`))));
}

function sourceBox(src, review) {
  if (!src) return null;
  if (src.stories && src.stories.length) {
    return h('div', { class: 'source-box' },
      review ? h('div', {}, h('strong', {}, '⚠ ', review.label || 'Review each story')) : null,
      h('div', {}, h('strong', {}, `${src.stories.length} stories from real news websites`)),
      h('ol', {}, src.stories.map((s) => h('li', {}, s.title, h('br'), h('span', { class: 'small' }, `${s.publisher}, ${s.published_display || 'date unknown'} · `),
        h('a', { href: s.url, target: '_blank', rel: 'noopener' }, 'Open ↗')))));
  }
  return h('div', { class: 'source-box' },
    review ? h('div', {}, h('strong', {}, '⚠ ', review.label || 'Review headline and source')) : null,
    h('div', {}, h('strong', {}, src.publisher), src.historical ? ' (dated report)' : ''),
    h('div', {}, 'Published: ', src.published ? fmtDate(src.published) : (src.published_display || 'date unknown')),
    src.period ? h('div', {}, 'Period covered: ', src.period) : null,
    src.retrieved ? h('div', {}, 'Found by the app: ', fmtDateTime(src.retrieved)) : null,
    src.url ? h('div', {}, h('a', { href: src.url, target: '_blank', rel: 'noopener' }, 'Open the original article ↗')) : null);
}

function ideaCard(idea) {
  const img = h('img', { alt: 'Poster preview: ' + idea.title });
  const pv = h('div', { class: 'preview' }, h('div', { class: 'spinner', 'aria-hidden': 'true' }));
  renderPreview(idea.composition, 540).then((r) => { img.src = r.image; pv.replaceChildren(img); })
    .catch(() => pv.replaceChildren(h('p', { class: 'small' }, 'Preview could not be drawn.')));
  const use = async () => {
    try {
      const p = await POST('/api/posts', {
        kind: idea.kind === 'news' ? 'news' : 'create', title: idea.title, category: idea.category,
        topic_id: idea.topic_id, news_id: idea.news_id, composition: idea.composition, caption: idea.caption,
        hashtags: idea.hashtags, source: idea.source || {}, review: Object.assign({ art: idea.art || null }, idea.review || {}),
      });
      location.hash = '#/edit/' + p.id;
    } catch (e) { toast(e.message, 5000); }
  };
  return h('article', { class: 'card idea' },
    pv,
    h('div', { class: 'row' }, h('span', { class: 'badge ' + ({ news: 'news', carousel: 'swipe', trust: 'trust' }[idea.kind] || 'evergreen') },
      idea.kind === 'carousel' ? '🖐 ' : idea.kind === 'trust' ? '⭐ ' : '', idea.label),
      h('span', { class: 'small' }, idea.category_name)),
    h('h3', {}, idea.title),
    idea.slides ? h('p', { class: 'small' }, `The cover is shown. People swipe through all ${idea.slides} slides.`) : null,
    h('div', { class: 'why' }, 'Why suggested: ', idea.why || '—'),
    sourceBox(idea.source, idea.kind === 'news' ? idea.review : null),
    h('button', { class: 'btn primary', onclick: use }, 'Use this one'));
}

// ------------------------------------------------------------------ editor
const LAYOUT_FIELDS = {
  skyline: ['headline', 'accent', 'body', 'cta', 'source_line'],
  editorial: ['kicker', 'headline', 'accent', 'body', 'cta', 'source_line'],
  insight: ['kicker', 'figure', 'figure_label', 'headline', 'body', 'cta', 'source_line'],
  neighbourhood: ['area', 'kicker', 'headline', 'points', 'body', 'cta'],
  lifestyle: ['headline', 'accent', 'body', 'cta'],
  checklist: ['kicker', 'headline', 'points', 'cta'],
  services: ['headline', 'accent', 'points', 'body', 'cta'],
  question: ['kicker', 'headline', 'body', 'cta'],
  cover: ['kicker', 'headline', 'accent', 'body'],
  step: ['number', 'kicker', 'headline', 'body', 'points'],
  stat: ['kicker', 'figure', 'figure_label', 'headline', 'body', 'source_line'],
  end: ['headline', 'accent', 'body', 'cta'],
  testimonial: ['kicker', 'quote', 'name', 'context', 'cta'],
  review: ['quote', 'name', 'context', 'rating', 'cta'],
  team: ['name', 'role', 'languages', 'brn', 'body', 'cta'],
  deal: ['kicker', 'headline', 'details', 'body', 'cta'],
  listing: ['kicker', 'headline', 'area', 'details', 'price', 'cta'],
  listing_photo: ['headline'],
  bigword: ['kicker', 'figure', 'headline', 'body', 'cta', 'source_line'],
  ask_expert: ['kicker', 'headline', 'body', 'name', 'role'],
  market_notes: ['kicker', 'period', 'figure', 'figure_label', 'headline', 'body', 'cta', 'source_line'],
};
const SLIDE_ONLY = ['step', 'stat', 'end', 'listing_photo'];
const FIELD_LABELS = {
  kicker: ['Small line above the headline', 'e.g. BUYER GUIDE'],
  headline: ['Headline', 'Keep it short: one clear idea'],
  accent: ['Second line (gold)', 'Optional'],
  body: ['Short text', 'One or two sentences'],
  points: ['List (one per line)', 'Short points work best'],
  cta: ['Button / call to action', 'e.g. Ask us for a buyer checklist'],
  figure: ['Big number', 'Only a figure you have checked in the source'],
  figure_label: ['What the number means', 'Include the period, e.g. Q1 2026'],
  area: ['Area name', 'e.g. Dubai Marina'],
  source_line: ['Source line', 'Publisher, date and period'],
  number: ['Big number', 'Leave empty to number the slides automatically'],
  quote: ['What the client said', 'Their own words. Shorter is stronger.'],
  name: ['Name', 'First name and initial is enough, with their OK'],
  context: ['About them', 'e.g. Bought a 2-bedroom in Dubai Marina, 2026'],
  rating: ['Google stars (1–5)', 'Only their real Google rating'],
  role: ['Role', 'e.g. Property consultant'],
  languages: ['Languages spoken', 'e.g. English · Hindi · Arabic'],
  brn: ['BRN (broker number)', 'From the RERA broker card'],
  details: ['Details line', 'e.g. 2-bedroom apartment · November 2026'],
  price: ['Price', 'Only the price the owner agreed to advertise. Leave empty for none.'],
  period: ['Period', 'e.g. November 2026'],
};

const Editor = { post: null, comp: null, caption: '', hashtags: '', hist: [], hi: -1, dirty: false, saving: false, logoAspect: 1.17 };

function snapshot() { return clone({ comp: Editor.comp, caption: Editor.caption, hashtags: Editor.hashtags }); }

async function viewEditor(id) {
  const post = await GET('/api/posts/' + id);
  if (post.kind === 'developer') { location.hash = '#/developer/' + id; return; }
  Object.assign(Editor, { post, comp: clone(post.composition), caption: post.caption || '', hashtags: post.hashtags || '', hist: [], hi: -1, dirty: false });
  Editor.hist.push(snapshot()); Editor.hi = 0;
  Editor.logoAspect = (S.status.logo && S.status.logo.aspect) || 1.17;
  Editor.comp.text = Editor.comp.text || {};
  Editor.si = 0;
  const isCar = () => Array.isArray(Editor.comp.slides) && Editor.comp.slides.length > 0;
  const target = () => (isCar() ? Editor.comp.slides[Math.min(Editor.si, Editor.comp.slides.length - 1)] : Editor.comp);
  const titleOf = () => {
    const t0 = (isCar() ? Editor.comp.slides[0].text : Editor.comp.text) || {};
    return ([t0.headline || t0.name || t0.quote, t0.accent].filter(Boolean).join(' ') || Editor.post.title || 'Post').slice(0, 120);
  };

  const img = h('img', { alt: 'Poster preview' });
  const strip = h('div', { class: 'slide-strip', role: 'group', 'aria-label': 'Slides' });
  const stripTools = h('div', { class: 'row slide-tools' });
  const stage = h('div', { class: 'stage' }, img);
  const warnBox = h('div', { 'aria-live': 'polite' });
  const saveState = h('div', { class: 'save-state', 'aria-live': 'polite' }, 'All changes saved ✓');
  const undoBtn = h('button', { class: 'btn small', onclick: () => undoRedo(-1) }, '↶ Undo');
  const redoBtn = h('button', { class: 'btn small', onclick: () => undoRedo(1) }, '↷ Redo');
  let phoneView = false, gridView = false;
  const gridOverlay = h('div', { class: 'grid-crop hidden' });
  stage.appendChild(gridOverlay);
  const logoHandle = h('div', { class: 'logo-handle', role: 'slider', tabindex: '0', 'aria-label': 'Logo position. Use arrow keys to move.' }, h('span', {}, 'Drag to move logo'));
  stage.appendChild(logoHandle);

  const refresh = debounce(async () => {
    try {
      const r = await renderPreview(Editor.comp, 720, isCar() ? Editor.si : null);
      img.src = r.image;
      warnBox.replaceChildren(...(r.info.warnings || []).map((w) => h('div', { class: 'notice warn' }, w.message)));
      placeHandle();
    } catch (e) { warnBox.replaceChildren(errorBox(e)); }
  }, 250);
  const refreshStrip = debounce(async () => {
    if (!isCar()) { strip.replaceChildren(); stripTools.replaceChildren(); return; }
    drawTools();
    try {
      const r = await POST('/api/render/slides', { composition: Editor.comp, width: 160 });
      strip.replaceChildren(...r.slides.map((sl, i) => h('button', {
        class: 'slide-thumb', 'aria-pressed': String(i === Editor.si), 'aria-label': 'Edit slide ' + (i + 1),
        onclick: () => selectSlide(i) }, h('img', { src: sl.image, alt: '' }), h('span', {}, String(i + 1)))));
    } catch (e) { /* the big preview shows the error */ }
  }, 500);
  function selectSlide(i) { Editor.si = i; buildPanels(); refresh(); refreshStrip(); }
  function drawTools() {
    const sl = Editor.comp.slides, n = sl.length, i = Editor.si;
    const move = (d) => { const j = i + d; if (j < 0 || j >= n) return; [sl[i], sl[j]] = [sl[j], sl[i]]; Editor.si = j; changed(true); };
    stripTools.replaceChildren(
      h('strong', {}, `Slide ${i + 1} of ${n}`),
      h('button', { class: 'btn small', disabled: i === 0 || null, onclick: () => move(-1) }, '← Move'),
      h('button', { class: 'btn small', disabled: i === n - 1 || null, onclick: () => move(1) }, 'Move →'),
      h('button', { class: 'btn small', disabled: n >= 10 || null, onclick: () => { sl.splice(i + 1, 0, { layout: 'step', text: { headline: 'New slide' } }); Editor.si = i + 1; changed(true); } }, '＋ Add a slide'),
      h('button', { class: 'btn small', disabled: n >= 10 || null, onclick: () => { sl.splice(i + 1, 0, clone(sl[i])); Editor.si = i + 1; changed(true); } }, 'Copy this slide'),
      h('button', { class: 'btn small danger', disabled: n <= 2 || null, onclick: () => { if (!confirm('Remove this slide?')) return; sl.splice(i, 1); Editor.si = Math.max(0, i - 1); changed(true); } }, 'Remove'));
  }
  const save = debounce(doSave, 900);
  async function doSave() {
    if (Editor.saving) { save(); return; }
    Editor.saving = true;
    saveState.textContent = 'Saving…';
    try {
      const p = await PUT('/api/posts/' + Editor.post.id, {
        composition: Editor.comp, caption: Editor.caption, hashtags: Editor.hashtags,
        title: titleOf(), version: Editor.post.version,
      });
      Editor.post = p; Editor.dirty = false;
      saveState.textContent = 'All changes saved ✓ (' + new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) + ')';
    } catch (e) {
      saveState.replaceChildren(h('span', { style: { color: 'var(--bad)' } }, 'Not saved: ' + e.message + ' '),
        h('button', { class: 'btn small', onclick: () => route() }, 'Load latest'));
    } finally { Editor.saving = false; }
  }
  const pushHist = debounce(() => {
    Editor.hist = Editor.hist.slice(0, Editor.hi + 1);
    Editor.hist.push(snapshot());
    if (Editor.hist.length > 60) Editor.hist.shift();
    Editor.hi = Editor.hist.length - 1;
    syncUndo();
  }, 500);
  function changed(rebuild = false) {
    Editor.dirty = true; saveState.textContent = 'Changes not saved yet…';
    refresh(); save(); pushHist(); refreshStrip();
    if (rebuild) buildPanels();
  }
  function syncUndo() { undoBtn.disabled = Editor.hi <= 0; redoBtn.disabled = Editor.hi >= Editor.hist.length - 1; }
  function undoRedo(d) {
    const ni = Editor.hi + d;
    if (ni < 0 || ni >= Editor.hist.length) return;
    Editor.hi = ni;
    const snap = clone(Editor.hist[ni]);
    Editor.comp = snap.comp; Editor.caption = snap.caption; Editor.hashtags = snap.hashtags;
    if (isCar()) Editor.si = Math.min(Editor.si, Editor.comp.slides.length - 1);
    Editor.dirty = true; refresh(); save(); buildPanels(); syncUndo(); refreshStrip();
  }
  leaveGuard = () => !Editor.dirty || confirm('Your latest change is still saving. Leave anyway?');

  // logo drag
  function placeHandle() {
    const lg = Editor.comp.logo || (Editor.comp.logo = { x: 0.06, y: 0.03, w: 0.13 });
    // inner swipe slides use a small fixed logo: no drag handle there
    logoHandle.hidden = isCar() && Editor.si > 0 && Editor.si < Editor.comp.slides.length - 1;
    const W = stage.clientWidth, H = img.clientHeight || W * 1.25;
    logoHandle.style.left = lg.x * W + 'px';
    logoHandle.style.top = lg.y * H + 'px';
    logoHandle.style.width = lg.w * W + 'px';
    logoHandle.style.height = lg.w * W * Editor.logoAspect + 'px';
    const fmt = Editor.comp.format || 'portrait';
    const ratio = fmt === 'square' ? 1 : 0.8;
    // Instagram profile grid shows a 3:4 crop (approximate; Instagram changes this)
    const cropW = Math.min(1, (1 / ratio) * 0.75);
    gridOverlay.style.left = ((1 - cropW) / 2 * 100) + '%';
    gridOverlay.style.right = ((1 - cropW) / 2 * 100) + '%';
    gridOverlay.style.top = '0'; gridOverlay.style.bottom = '0';
    if (fmt === 'square') { gridOverlay.style.left = '12.5%'; gridOverlay.style.right = '12.5%'; }
  }
  let drag = null;
  logoHandle.addEventListener('pointerdown', (e) => {
    drag = { x: e.clientX, y: e.clientY, lx: Editor.comp.logo.x, ly: Editor.comp.logo.y };
    logoHandle.setPointerCapture(e.pointerId); e.preventDefault();
  });
  logoHandle.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const W = stage.clientWidth, H = img.clientHeight;
    Editor.comp.logo.x = Math.max(0, Math.min(0.95, drag.lx + (e.clientX - drag.x) / W));
    Editor.comp.logo.y = Math.max(0, Math.min(0.9, drag.ly + (e.clientY - drag.y) / H));
    placeHandle();
  });
  logoHandle.addEventListener('pointerup', () => { if (drag) { drag = null; changed(); } });
  logoHandle.addEventListener('keydown', (e) => {
    const step = e.shiftKey ? 0.05 : 0.01, lg = Editor.comp.logo;
    const map = { ArrowLeft: ['x', -step], ArrowRight: ['x', step], ArrowUp: ['y', -step], ArrowDown: ['y', step] };
    if (map[e.key]) { e.preventDefault(); lg[map[e.key][0]] = Math.max(0, Math.min(0.95, lg[map[e.key][0]] + map[e.key][1])); placeHandle(); changed(); }
  });
  window.addEventListener('resize', placeHandle);
  img.addEventListener('load', placeHandle);

  const panels = h('div');
  const isNews = Editor.post.kind === 'news' || (Editor.post.source && Editor.post.source.url);
  const banner = isNews ? h('div', { class: 'notice warn' },
    h('strong', {}, '⚠ Review headline and source before posting.'),
    h('p', { class: 'small' }, 'The app copied the publisher’s headline and cannot check facts. Open the article, check the wording, figures and dates, and make the claim your own.'),
    sourceBox(Editor.post.source, null)) : null;

  function buildPanels() {
    const c = Editor.comp; const tg = target(); const tx = tg.text = tg.text || {};
    const lay = tg.layout || (isCar() ? 'step' : 'skyline');
    const used = LAYOUT_FIELDS[lay] || LAYOUT_FIELDS.skyline;
    const words = h('div', { class: 'inner' });
    if (isCar()) words.appendChild(h('p', { class: 'notice info' }, `These are the words on slide ${Editor.si + 1}. Choose another slide above the picture. Colours, photo, logo and contact details are shared by all slides.`));
    for (const k of used) {
      const [lab, hint] = FIELD_LABELS[k];
      let inp;
      if (k === 'points') {
        inp = h('textarea', { rows: 5 }); inp.value = (tx.points || []).join('\n');
        inp.oninput = () => { tx.points = inp.value.split('\n').map((x) => x.trim()).filter(Boolean); changed(); };
      } else if (k === 'body' || k === 'quote') {
        inp = h('textarea', { rows: k === 'quote' ? 4 : 3 }); inp.value = tx[k] || '';
        inp.oninput = () => { tx[k] = inp.value; changed(); };
      } else {
        inp = h('input', { type: 'text', value: tx[k] || '' });
        inp.oninput = () => { tx[k] = inp.value; changed(); };
      }
      words.appendChild(h('label', { class: 'field' }, lab, h('span', { class: 'hint' }, hint), inp));
    }
    if (lay === 'review') tx.rating_source = 'google';
    if (lay === 'team') words.appendChild(portraitPicker(c, changed));
    words.appendChild(h('p', { class: 'small' }, 'Words for other layouts are kept, in case you switch back.'));
    if (!isCar() && !['team'].includes(lay)) {
      words.appendChild(h('details', {}, h('summary', {}, '🖐 Turn this into a swipe post (several slides)'),
        h('p', { class: 'small' }, 'Swipe posts (carousels) get more engagement than single pictures, and people save them. This keeps your words on the first slide and adds a slide for your point and a last slide with how to contact you.'),
        h('button', { class: 'btn small', onclick: () => {
          const cover = {}; for (const k of ['kicker', 'headline', 'accent', 'body']) if (tx[k]) cover[k] = tx[k];
          const pts = (tx.points || []).slice(0, 5);
          c.slides = [{ layout: 'cover', text: cover },
            ...(pts.length ? pts.map((p0) => ({ layout: 'step', text: { headline: p0 } })) : [{ layout: 'step', text: { headline: 'Your first point', body: '' } }]),
            { layout: 'end', text: { headline: 'Questions?', accent: 'Message us', cta: tx.cta || 'Save this post' } }];
          c.layout = 'cover'; Editor.si = 0; changed(true); toast('Now a swipe post ✓ – edit each slide');
        } }, 'Make it a swipe post')));
    }

    const layoutChips = h('div', { class: 'chips', role: 'group', 'aria-label': isCar() ? `Layout of slide ${Editor.si + 1}` : 'Layout' },
      Object.entries(S.meta.layouts).filter(([id]) => isCar() || !SLIDE_ONLY.includes(id)).map(([id, name]) =>
        h('button', { class: 'chip', 'aria-pressed': String(lay === id), onclick: () => { tg.layout = id; if (!isCar()) c.layout = id; changed(true); } }, name)));
    const sig = S.meta.signature_palettes || Object.keys(S.meta.palettes);
    const swatch = ([id, p]) => h('button', { class: 'swatch', title: p.name, 'aria-label': p.name, 'aria-pressed': String(c.palette === id), style: { background: p.bg }, onclick: () => { c.palette = id; changed(true); } }, h('i', { style: { background: p.gold } }));
    const pals = Object.entries(S.meta.palettes);
    const palChips = h('div', {},
      h('div', { class: 'chips', role: 'group', 'aria-label': 'Our colours' }, pals.filter(([id]) => sig.includes(id)).map(swatch)),
      h('details', {}, h('summary', {}, 'More colours'),
        h('p', { class: 'small' }, 'Using the same few colours on every post makes your page easy to recognise.'),
        h('div', { class: 'chips', role: 'group', 'aria-label': 'More colours' }, pals.filter(([id]) => !sig.includes(id)).map(swatch))));
    const bg = c.background || (c.background = { kind: 'generated', gen: 'skyline_dusk', seed: 1 });
    const genChips = h('div', { class: 'chips' },
      Object.entries(S.meta.backgrounds).map(([id, name]) => h('button', { class: 'chip', 'aria-pressed': String(bg.kind === 'generated' && bg.gen === id), onclick: () => { c.background = { kind: 'generated', gen: id, seed: bg.seed || 1 }; changed(true); } }, name)));
    const fmtChips = h('div', { class: 'chips' },
      [['portrait', 'Portrait 4:5 (recommended)'], ['square', 'Square 1:1']].map(([id, name]) => h('button', { class: 'chip', 'aria-pressed': String((c.format || 'portrait') === id), onclick: () => { c.format = id; changed(true); } }, name)));
    const myPics = h('div', { class: 'thumbs' });
    GET('/api/assets?kind=background').then((r) => {
      if (!r.assets.length) myPics.replaceChildren(h('p', { class: 'small' }, 'No pictures uploaded yet.'));
      for (const a of r.assets) {
        myPics.appendChild(h('button', { 'aria-pressed': String(bg.kind === 'asset' && bg.asset_id === a.id), title: a.label || '', 'aria-label': (a.kind === 'ai' ? 'AI background ' : 'Picture ') + (a.label || ''), onclick: () => { c.background = { kind: 'asset', asset_id: a.id }; changed(true); } },
          h('img', { src: `/api/assets/${a.id}/image?w=200`, alt: '' })));
      }
    }).catch(() => {});
    const dubaiPics = h('div', {}, h('p', { class: 'small' }, 'Loading photos…'));
    GET('/api/photos').then((r) => {
      const own = r.photos.filter((p) => p.own), land = r.photos.filter((p) => !p.own);
      const grid = (list) => h('div', { class: 'thumbs' }, list.map((p) => h('button', {
        'aria-pressed': String(bg.kind === 'photo' && bg.photo_id === p.id), title: `${p.title}${p.own ? '' : ' – photo: ' + p.author + ', ' + p.license}`,
        'aria-label': p.title, onclick: () => { c.background = { kind: 'photo', photo_id: p.id }; changed(true); } },
        h('img', { src: `/api/photos/${encodeURIComponent(p.id)}/thumb?w=240`, alt: '', loading: 'lazy' }))));
      dubaiPics.replaceChildren(
        h('h4', {}, 'Our own photos'),
        own.length ? grid(own) : h('p', { class: 'small' }, 'None yet. Add one below, or copy photos on the laptop into: ', h('code', {}, r.my_folder)),
        uploadPicture(c, changed, r.areas),
        h('h4', {}, 'Dubai landmarks'), grid(land),
        h('p', { class: 'small' }, 'Real photos shared by photographers for free use. The app adds the photographer’s name to the picture and caption as their licence requires.'));
    }).catch(() => dubaiPics.replaceChildren(h('p', { class: 'small' }, 'Could not load the photos.')));
    const look = h('div', { class: 'inner' },
      h('h3', {}, isCar() ? `Layout of slide ${Editor.si + 1}` : 'Layout'), layoutChips,
      h('h3', {}, 'Colours'), palChips,
      h('h3', {}, isCar() ? '📷 Dubai photo (all slides)' : '📷 Dubai photos'), dubaiPics,
      h('details', {}, h('summary', {}, 'Drawn backgrounds (no photo)'), genChips,
        h('div', { class: 'row', style: { marginTop: '8px' } }, h('button', { class: 'btn small', onclick: () => { c.background = { kind: 'generated', gen: bg.gen || 'skyline_dusk', seed: Math.floor(Math.random() * 9999) }; changed(); } }, '🎲 New variation'))),
      h('details', {}, h('summary', {}, 'Older uploaded and AI pictures'), myPics),
      aiPanel(c, changed),
      h('div', { class: 'row', style: { marginTop: '10px' } }, h('button', { class: 'btn small', onclick: () => chatgptHelp(c, changed) }, 'Use ChatGPT for a new image')),
      h('h3', {}, 'Size'), fmtChips);

    const lg = c.logo || (c.logo = { x: 0.06, y: 0.03, w: 0.13 });
    const size = h('input', { type: 'range', min: '0.07', max: '0.26', step: '0.01', value: String(lg.w), 'aria-label': 'Logo size' });
    size.oninput = () => { lg.w = parseFloat(size.value); placeHandle(); changed(); };
    const wm = h('input', { type: 'checkbox' }); wm.checked = c.show_wordmark !== false;
    wm.onchange = () => { c.show_wordmark = wm.checked; changed(); };
    const presets = h('div', { class: 'chips' },
      [['Top left', 0.06, 0.03], ['Top right', 0.94 - lg.w, 0.03], ['Top centre', 0.5 - lg.w / 2, 0.03]].map(([n, x, y]) =>
        h('button', { class: 'chip', onclick: () => { lg.x = x; lg.y = y; changed(true); } }, n)));
    const logoP = h('div', { class: 'inner' },
      h('p', { class: 'small' }, 'Drag the dashed box on the picture, or use the buttons. On a keyboard: click the box and use the arrow keys.'),
      presets, h('label', { class: 'field' }, 'Logo size', size),
      h('label', { class: 'field' }, wm, ' Show “Golden Era Properties LLC – Dubai” next to the logo'));

    // The contact footer is on every picture and always uses the company details from Settings.
    const s = S.status.settings;
    const contactP = h('div', { class: 'inner' },
      h('p', null, 'Every picture shows these at the bottom:'),
      h('p', null, h('b', null, [s.phone, s.email, s.website].filter(Boolean).join(' · ') || 'No company details yet')),
      h('p', { class: 'small' }, 'They come from Settings → Company, so they are the same on every post. Change them there.'));

    const qr = c.qr || (c.qr = {});
    const qrFile = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
    qrFile.onchange = async () => {
      const fd = new FormData(); fd.append('file', qrFile.files[0]); fd.append('kind', 'qr'); fd.append('permission', 'true'); fd.append('source', 'Permit QR uploaded by user');
      try { const a = await UPLOAD('/api/assets', fd); qr.asset_id = a.id; changed(true); toast('QR added ✓'); } catch (e) { toast(e.message, 5000); }
    };
    const ref = h('input', { type: 'text', value: qr.ref || '', placeholder: 'e.g. Permit no. 123456' });
    ref.oninput = () => { qr.ref = ref.value; changed(); };
    const qrSize = h('input', { type: 'range', min: '0.12', max: '0.3', step: '0.01', value: String(qr.size || 0.17), 'aria-label': 'QR size' });
    qrSize.oninput = () => { qr.size = parseFloat(qrSize.value); changed(); };
    const qrP = h('div', { class: 'inner' },
      h('p', { class: 'small' }, 'If this advert needs a DLD/RERA permit, upload its QR code exactly as issued. The app shows it unchanged; it cannot check whether a permit is needed or valid.'),
      h('label', { class: 'field' }, 'Permit QR image', qrFile),
      qr.asset_id ? h('p', {}, '✓ QR added. ', h('button', { class: 'btn small danger', onclick: () => { delete qr.asset_id; changed(true); } }, 'Remove QR')) : null,
      h('label', { class: 'field' }, 'Permit reference (optional)', ref),
      h('label', { class: 'field' }, 'QR size', qrSize),
      h('div', { class: 'chips' }, [['bottom-right', 'Bottom right'], ['bottom-left', 'Bottom left']].map(([id, n]) => h('button', { class: 'chip', 'aria-pressed': String((qr.pos || 'bottom-right') === id), onclick: () => { qr.pos = id; changed(true); } }, n))));

    const cap = h('textarea', { rows: 8 }); cap.value = Editor.caption;
    cap.oninput = () => { Editor.caption = cap.value; changed(); };
    const tags = h('input', { type: 'text', value: Editor.hashtags });
    tags.oninput = () => { Editor.hashtags = tags.value; changed(); };
    const capP = h('div', { class: 'inner' },
      h('label', { class: 'field' }, 'Caption', h('span', { class: 'hint' }, 'Suggested shape: a friendly opening, one or two useful points, then one invitation to get in touch.'), cap),
      h('label', { class: 'field' }, 'Hashtags (3–6 is plenty)', tags),
      h('button', { class: 'btn small', onclick: async () => {
        if (Editor.dirty || Editor.saving) { toast('Still saving. Press it again in a moment.'); return; }
        try { await copyText(await currentCaption(Editor.post, true), 'Draft words copied'); } catch (e) { toast(e.message, 6000); }
      } }, '📋 Copy draft words'));

    const sec = (title, body, open) => h('details', { class: 'section', open: open || null }, h('summary', {}, title), body);
    panels.replaceChildren(
      sec('✏️ Words', words, true), sec('🎨 Look: layout, colours, picture', look), sec('🦅 Logo', logoP),
      sec('☎️ Contact details', contactP), sec('🔳 Permit QR (if needed)', qrP), sec('💬 Caption & hashtags', capP, true));
  }

  const discard = isNews ? h('button', { class: 'btn small danger', onclick: async () => {
    if (!confirm('Remove this news draft? It moves to Deleted posts.')) return;
    await DEL('/api/posts/' + Editor.post.id); Editor.dirty = false; location.hash = '#/posts';
  } }, 'Discard this news draft') : null;

  setView(
    backLink('#/posts', 'Saved posts'),
    h('h1', {}, 'Make it yours'),
    banner,
    h('div', { class: 'editor' },
      h('div', { class: 'preview-wrap' }, strip, stripTools, stage,
        h('div', { class: 'toolbar' }, undoBtn, redoBtn,
          h('button', { class: 'btn small', 'aria-pressed': 'false', onclick: (e) => { phoneView = !phoneView; stage.classList.toggle('phone', phoneView); e.target.setAttribute('aria-pressed', String(phoneView)); setTimeout(placeHandle, 50); } }, '📱 Phone size'),
          h('button', { class: 'btn small', 'aria-pressed': 'false', onclick: (e) => { gridView = !gridView; gridOverlay.classList.toggle('hidden', !gridView); e.target.setAttribute('aria-pressed', String(gridView)); } }, '▦ Profile grid (approx.)')),
        saveState, warnBox,
        h('p', { class: 'small' }, 'The red frame (profile grid) is approximate; Instagram changes how it crops.')),
      h('div', {}, panels, discard)),
    h('div', { class: 'sticky-next' },
      h('button', { class: 'btn gold', onclick: async () => { await doSave(); location.hash = '#/check/' + Editor.post.id; } }, 'Next: Check before posting →')),
  );
  buildPanels(); syncUndo(); refresh(); refreshStrip();
}

function portraitPicker(c, changed) {
  const box = h('div', {}, h('p', { class: 'small' }, 'Loading photos…'));
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  const perm = h('input', { type: 'checkbox' });
  const up = async () => {
    if (!file.files[0]) { toast('Choose a photo first.'); return; }
    if (!perm.checked) { toast('Please tick the permission box first.', 4000); return; }
    const fd = new FormData(); fd.append('file', file.files[0]); fd.append('area', 'Team'); fd.append('permission', 'true');
    try { const r = await UPLOAD('/api/photos/upload', fd); c.portrait = { photo_id: r.photo.id }; changed(true); toast('Photo added ✓'); }
    catch (e) { toast(e.message, 5000); }
  };
  GET('/api/photos').then((r) => {
    const own = r.photos.filter((p) => p.own);
    box.replaceChildren(own.length ? h('div', { class: 'thumbs' }, own.map((p) => h('button', {
      'aria-pressed': String(!!c.portrait && c.portrait.photo_id === p.id), 'aria-label': p.title,
      onclick: () => { c.portrait = { photo_id: p.id }; changed(true); } }, h('img', { src: `/api/photos/${encodeURIComponent(p.id)}/thumb?w=200`, alt: '' }))))
      : h('p', { class: 'small' }, 'No photos of the team yet. Add one below.'));
  }).catch(() => box.replaceChildren(h('p', { class: 'small' }, 'Could not load the photos.')));
  return h('div', { class: 'card', style: { marginTop: '10px' } }, h('h3', {}, '🙂 Photo of this person'), box,
    h('details', {}, h('summary', {}, '➕ Add a headshot'),
      h('label', { class: 'field' }, 'Photo (a clear face, plain background is best)', file),
      h('label', { class: 'field' }, perm, ' This person agreed to their photo being used on our posts.'),
      h('button', { class: 'btn small', onclick: up }, 'Add photo')));
}

function uploadPicture(c, changed, areas) {
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  const perm = h('input', { type: 'checkbox' });
  const area = h('select', {}, (areas || ['Other']).map((a) => h('option', { value: a }, a)));
  const go = async () => {
    if (!file.files[0]) { toast('Choose a photo first.'); return; }
    if (!perm.checked) { toast('Please tick the permission box first.', 4000); return; }
    const fd = new FormData(); fd.append('file', file.files[0]); fd.append('area', area.value); fd.append('permission', 'true');
    try { const r = await UPLOAD('/api/photos/upload', fd); c.background = { kind: 'photo', photo_id: r.photo.id }; changed(true); toast('Photo added ✓ – saved in the photos folder'); }
    catch (e) { toast(e.message, 5000); }
  };
  return h('details', {}, h('summary', {}, '➕ Add one of our own photos'),
    h('label', { class: 'field' }, 'Photo (JPG, PNG or WEBP)', file),
    h('label', { class: 'field' }, 'Which area is it?', area),
    h('label', { class: 'field' }, perm, ' This is our own photo, or we have permission to use it (e.g. official images from the developer). It is not copied from Google, Instagram or a property website.'),
    h('p', { class: 'small' }, 'Do not use a photo of a different building as if it were a property for sale.'),
    h('button', { class: 'btn small', onclick: go }, 'Add photo'));
}

function aiPanel(c, changed) {
  const ai = S.status.ai || {};
  if (!ai.enabled) return h('p', { class: 'small' }, 'AI backgrounds: not set up (optional, free plan). A family helper can enable this in Settings on the laptop.');
  const status = h('div', { 'aria-live': 'polite' });
  const btn = h('button', { class: 'btn small' }, `✨ Make an AI background (${ai.remaining_today} left today)`);
  btn.onclick = async () => {
    btn.disabled = true;
    status.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner', style: { width: '28px', height: '28px', borderWidth: '4px', margin: 0 } }), ' Making a picture… this can take up to a minute.'));
    try {
      const r = await POST('/api/ai/background', { key: 'post:' + Editor.post.id, category: Editor.post.category, art: (Editor.post.review || {}).art, count: 1 });
      S.status.ai = r.status;
      if (r.assets && r.assets.length) { c.background = { kind: 'asset', asset_id: r.assets[0].id }; changed(true); toast('AI background added ✓'); }
      if (r.error) status.replaceChildren(h('div', { class: 'notice warn' }, r.error.message));
      else status.replaceChildren(h('p', { class: 'small' }, 'AI pictures are illustrations, not photos of real properties. A small “Illustrative image” note is added to the poster.'));
    } catch (e) { status.replaceChildren(errorBox(e)); }
    btn.disabled = false;
  };
  return h('div', {}, h('h3', {}, 'AI background (optional)'), btn, status);
}

async function chatgptHelp(c, changed) {
  const r = await GET('/api/chatgpt/prompt?category=' + encodeURIComponent(Editor.post.category || 'company') + '&art=' + encodeURIComponent((Editor.post.review || {}).art || ''));
  const box = h('textarea', { class: 'copybox', readonly: true }); box.value = r.prompt;
  openModal(
    h('h2', { id: 'modalTitle' }, 'Use ChatGPT for a new image'),
    h('p', {}, 'This is optional and separate from this app. The free ChatGPT plan has limits.'),
    h('ol', {},
      h('li', {}, 'Copy the description below.'),
      h('li', {}, 'Open chatgpt.com in your browser and sign in (with your own account).'),
      h('li', {}, 'Paste the description and ask for the image.'),
      h('li', {}, 'Download the picture to this device.'),
      h('li', {}, 'Come back here and use “Add your own picture” to upload it.')),
    box,
    h('div', { class: 'row', style: { marginTop: '12px' } },
      h('button', { class: 'btn', onclick: () => copyText(r.prompt, 'Description copied') }, '📋 Copy description'),
      h('a', { class: 'btn', href: 'https://chatgpt.com/', target: '_blank', rel: 'noopener' }, 'Open ChatGPT ↗'),
      h('button', { class: 'btn primary', onclick: closeModal }, 'Close')),
    h('p', { class: 'small' }, 'Never type passwords or customer details into ChatGPT for this. The app never sees your ChatGPT account.'));
}

// ---------------------------------------------------------------- checklist
async function viewCheck(id) {
  const [post, cl] = await Promise.all([GET('/api/posts/' + id), GET(`/api/posts/${id}/checklist`)]);
  const img = h('img', { alt: 'Final poster preview' });
  const phoneImg = h('img', { alt: 'Poster at phone size', style: { width: '300px', maxWidth: '100%', border: '1px solid #ccc', borderRadius: '8px' } });
  const car = !!(post.composition.slides && post.composition.slides.length);
  const slideGrid = h('div', { class: 'slide-grid' }, h('div', { class: 'spinner', 'aria-hidden': 'true' }));
  if (car) {
    POST('/api/render/slides', { composition: post.composition, width: 400 }).then((r) => slideGrid.replaceChildren(
      ...r.slides.map((sl, i) => h('figure', {}, h('img', { src: sl.image, alt: 'Slide ' + (i + 1) }), h('figcaption', {}, 'Slide ' + (i + 1))))))
      .catch((e) => slideGrid.replaceChildren(errorBox(e)));
  } else {
    renderPreview(post.composition, 1080).then((r) => { img.src = r.image; phoneImg.src = r.image; });
  }
  const boxes = cl.items.map((it) => {
    const cb = h('input', { type: 'checkbox', value: it.id });
    return [cb, h('li', {}, h('label', {}, cb, h('span', {}, it.text)))];
  });
  const dateInp = cl.needs_date ? h('input', { type: 'date', max: todayISO() }) : null;
  const msg = h('div', { 'aria-live': 'polite' });
  const after = h('div');
  const approve = async () => {
    msg.replaceChildren();
    const checked = boxes.filter(([cb]) => cb.checked).map(([cb]) => cb.value);
    if (checked.length < boxes.length) { msg.replaceChildren(h('div', { class: 'notice warn' }, 'Please tick every box. If something is not right, go back and edit.')); return; }
    if (dateInp && !dateInp.value) { msg.replaceChildren(h('div', { class: 'notice warn' }, 'Please enter the article’s date from the source.')); return; }
    const btn = document.activeElement;
    if (btn && btn.tagName === 'BUTTON') btn.disabled = true;
    msg.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner', style: { width: '28px', height: '28px', borderWidth: '4px', margin: 0 } }),
      car ? ` Making the final ${post.composition.slides.length} pictures… this takes a few seconds.` : ' Making the final picture…'));
    try {
      const p = await POST(`/api/posts/${id}/approve`, { checked, confirmed_date: dateInp ? dateInp.value : null, version: post.version, contacts_token: cl.contacts_token });
      msg.replaceChildren();
      after.replaceChildren(readyActions(p));
      after.scrollIntoView({ behavior: 'smooth' });
    } catch (e) {
      if (e.status === 409) { sessionStorage.setItem('gep_flash', e.message); route(); return; }   // changed meanwhile: show it afresh
      msg.replaceChildren(errorBox(e));
    }
    if (btn && btn.tagName === 'BUTTON') btn.disabled = false;
  };
  setView(
    backLink('#/edit/' + id, 'Back to editing'),
    h('h1', {}, 'Check before posting'),
    flashLine(),
    h('p', { class: 'lead' }, 'Look at the final picture and tick each check. These are your checks: the app does not verify facts, prices or legal rules.'),
    h('div', { class: 'grid2' },
      h('div', {},
        car ? [h('h3', {}, `All ${post.composition.slides.length} slides, in order`), slideGrid]
          : [h('div', { class: 'stage' }, img), h('h3', {}, 'How it looks on a phone'), phoneImg],
        ...(cl.warnings || []).map((w) => h('div', { class: 'notice warn' }, w.message)),
        gridPreview(post)),
      h('div', {},
        sourceBox(post.source && post.source.url ? post.source : null, null),
        post.review && post.review.cta_code ? h('div', { class: 'notice' }, 'Reply word for this post: ', h('strong', {}, `“${post.review.cta_code}”`),
          '. The caption asks people to send it, so when someone does, you know which post they saw (note it with “📞 Someone got in touch”).') : null,
        ...(cl.problems || []).map((p) => h('div', { class: 'notice bad' }, p)),
        dateInp ? h('label', { class: 'field' }, 'Article date (from the source)', dateInp) : null,
        h('ul', { class: 'checklist' }, boxes.map(([, li]) => li)),
        msg,
        h('div', { class: 'row' },
          h('button', { class: 'btn gold', onclick: approve }, '✓ I have checked everything – make the final image'),
          h('a', { class: 'btn', href: '#/edit/' + id }, 'Go back and edit')),
        after)));
  if ((post.status === 'ready' || post.status === 'posted') && !post.ready_note && !post.hold) after.replaceChildren(readyActions(post));
}

// how our Instagram profile grid will look with this post added (newest first, 3:4 tiles like Instagram)
function gridPreview(post) {
  const box = h('div', { class: 'grid-preview', 'aria-label': 'Preview of our profile grid' });
  Promise.all([GET('/api/posts'), renderPreview(post.composition, 360)]).then(([pl, r]) => {
    const others = pl.posts.filter((p) => p.id !== post.id && p.status === 'posted')
      .sort((a, b) => String(b.posted_date || b.updated_at).localeCompare(String(a.posted_date || a.updated_at))).slice(0, 8);
    box.replaceChildren(h('div', { class: 'new' }, h('img', { src: r.image, alt: 'This post' })),
      ...others.map((p) => h('div', {}, h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v || p.version}`, alt: '', loading: 'lazy' }))));
  }).catch(() => box.replaceChildren());
  return h('div', {}, h('h3', {}, 'How our profile grid will look'),
    h('p', { class: 'small' }, 'This post (gold frame) next to the last posts you marked as posted. Different colours and layouts side by side look more professional.'), box);
}

function readyActions(p) {
  return h('div', { class: 'card', style: { marginTop: '16px', borderColor: 'var(--ok)' } },
    h('h2', {}, '✓ Ready to post'),
    postActions(p),
    h('p', { class: 'small' }, 'After you have posted it, come back and press “Mark as posted” on the post page.'),
    h('a', { class: 'btn small', href: '#/post/' + p.id }, 'Go to the post page'));
}

// The one main way to get a finished post's files on this device, plus the other ways tucked away.
function downloadControls(p, n, savedBox) {
  const local = S.status.is_laptop;
  const car = n > 1;
  const saveDl = async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    savedBox.replaceChildren();
    try {
      const r = await POST(`/api/posts/${p.id}/save-to-downloads`, { open: true, token: p.release_token });
      const pics = (r.files || []).filter((x) => /\.(png|jpe?g)$/i.test(x));
      savedBox.replaceChildren(h('div', { class: 'notice ok' }, h('strong', {}, '✓ Saved on this laptop in '), h('code', {}, r.folder), '. ',
        car ? `${pics.length} slide pictures, in order (${pics.join(', ')}), ` : `The picture (${pics.join(', ')}) `, 'and caption.txt with this post’s caption.'));
    } catch (err) { savedBox.replaceChildren(errorBox(err)); }
    b.disabled = false;
  };
  const zipOrPic = `/api/posts/${p.id}/download`;     // one picture, or every slide in one zip
  const slideLinks = (cls) => Array.from({ length: n }, (_, i) => releaseLink(p, `/api/posts/${p.id}/slides/${i + 1}`, cls, `⬇ Slide ${i + 1} of ${n}`));
  const main = local
    ? [h('button', { class: 'btn gold', onclick: saveDl }, '📁 Save to Downloads › Golden Era')]
    : (car ? slideLinks('btn gold') : [releaseLink(p, zipOrPic, 'btn gold', '⬇ Download to this phone')]);
  const more = local
    ? [releaseLink(p, zipOrPic, 'btn small', car ? `⬇ All ${n} slides as one zip (browser download)` : '⬇ Download with the browser instead'),
      car ? h('div', { class: 'row' }, slideLinks('btn small')) : null]
    : (car ? [releaseLink(p, zipOrPic, 'btn small', `⬇ All ${n} slides as one zip file`)] : []);
  return { main, more };
}

function postActions(p, opts = {}) {
  const car = !!(p.composition && p.composition.slides && p.composition.slides.length);
  const n = car ? p.composition.slides.length : 1;
  const local = S.status.is_laptop;
  const savedBox = h('div', { 'aria-live': 'polite' });
  const dl = downloadControls(p, n, savedBox);
  const vidBox = h('div', { 'aria-live': 'polite' });
  const showVideo = () => vidBox.replaceChildren(
    h('video', { src: `/api/posts/${p.id}/video?t=${Date.now()}`, controls: true, playsinline: true, muted: true, class: 'reel' }),
    h('div', { class: 'row' },
      releaseLink(p, `/api/posts/${p.id}/video?download=true`, 'btn', '⬇ Download the video'),
      local ? h('span', { class: 'small' }, 'Press “Save to Downloads › Golden Era” again to put the video there too.') : null),
    h('p', { class: 'small' }, 'Add music inside Instagram or Meta Business Suite, where licensed songs are free to use.'));
  const makeVid = async (e) => {
    e.target.disabled = true;
    vidBox.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner', style: { width: '28px', height: '28px', borderWidth: '4px', margin: 0 } }),
      ` Making the video… this takes about ${car ? 'half a minute to a minute' : '10 seconds'}. Please keep this page open.`));
    try { await POST(`/api/posts/${p.id}/video`, { token: p.release_token }); showVideo(); toast('Video ready ✓'); }
    catch (err) { vidBox.replaceChildren(errorBox(err)); }
    e.target.disabled = false;
  };
  if (p.has_video) setTimeout(showVideo, 0);
  return h('div', { class: 'post-main-actions' },
    h('p', {}, car ? `Swipe post with ${n} slides: post them together, in order, as one post.` : 'One picture.', ' ', ONE_AT_A_TIME),
    h('div', { class: 'row' }, dl.main, copyCaptionBtn(p)),
    lastCopiedMark(p),
    savedBox,
    deviceLine(),
    h('p', { class: 'small' }, h('a', { href: 'https://business.facebook.com/', target: '_blank', rel: 'noopener' }, 'Open Meta Business Suite ↗'), ' · ', NOT_POSTED),
    dl.more.length ? h('details', {}, h('summary', {}, 'More download options'), h('div', { class: 'inner' }, dl.more)) : null,
    opts.video === false ? null : h('details', { class: 'section', open: p.has_video || null }, h('summary', {}, '🎬 Short video for Reels (optional)'),
      h('div', { class: 'inner' },
        h('p', { class: 'small' }, 'Makes a tall video (9:16) where the Dubai photo moves slowly behind the words' + (car ? ', one slide after another' : '') + '. Reels reach more new people than pictures.'),
        h('button', { class: 'btn', onclick: makeVid }, p.has_video ? '🎬 Make the video again' : '🎬 Make a short video'),
        vidBox)));
}

// ----------------------------------------------------------------- gallery
const STATUS_LABEL = { draft: 'Draft', ready: 'Ready', posted: 'Posted' };
// A Ready post that cannot be offered for posting (made before the contact footer, picture missing or
// changed, or the company contact details changed since it was checked) is shown honestly, not as ready.
const readyHeld = (p) => p.status === 'ready' && ['missing', 'changed', 'stale_contacts', 'needs_recheck'].includes(p.export_state);
const unfinished = (p) => !!p.hold;     // the server's one rule (Today, Saved posts, deals)
const statusLabel = (p) => (p.export_state === 'stale_contacts' ? 'Needs review – contact details changed'
  : p.needs_recheck ? 'Needs review – made before the footer' : readyHeld(p) ? 'Needs review – picture missing'
    : unfinished(p) ? p.hold.action : (STATUS_LABEL[p.status] || p.status));
const statusClass = (p) => (readyHeld(p) || unfinished(p) ? 'warn' : p.status);
async function viewPosts() {
  const [all, del] = await Promise.all([GET('/api/posts'), GET('/api/posts?include_deleted=true')]);
  let tab = sessionStorage.getItem('gep_tab') || 'all';
  const grid = h('div', { class: 'gallery' });
  const tabs = h('div', { class: 'tabs', role: 'tablist' });
  const deleted = del.posts.filter((p) => p.deleted);
  const draw = () => {
    tabs.replaceChildren(...[['all', 'All'], ['review', 'To finish'], ['draft', 'Drafts'], ['ready', 'Ready'], ['posted', 'Posted'], ['deleted', 'Deleted']].map(([id, n]) =>
      h('button', { class: 'chip', role: 'tab', 'aria-selected': String(tab === id), 'aria-pressed': String(tab === id), onclick: () => { tab = id; sessionStorage.setItem('gep_tab', id); draw(); } }, n)));
    const list = tab === 'deleted' ? deleted : all.posts.filter((p) => tab === 'all' || (tab === 'review' ? (readyHeld(p) || unfinished(p)) : p.status === tab && !readyHeld(p)));
    if (!list.length) { grid.replaceChildren(h('div', { class: 'empty' }, tab === 'all' ? 'No saved posts yet. Press “Prepare today’s posts” in Today.' : 'Nothing here.')); return; }
    grid.replaceChildren(...list.map((p) => h('a', { class: 'post-card', href: '#/post/' + p.id },
      h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v || p.version}`, alt: '', loading: 'lazy' }),
      h('div', { class: 'meta' },
        h('span', { class: 'title' }, p.title || 'Untitled'),
        h('span', {}, h('span', { class: 'badge ' + statusClass(p) }, statusLabel(p)), ' ', h('span', { class: 'small' }, p.category_name || '')),
        h('span', { class: 'small' }, p.posted_date ? 'Posted ' + fmtDate(p.posted_date) : (p.planned_date ? 'Planned for ' + fmtDate(p.planned_date) : 'Saved ' + fmtDate(p.updated_at)))))));
  };
  setView(h('div', { class: 'row' }, h('h1', { style: { flex: 1 } }, 'Saved posts'), h('a', { class: 'btn small', href: '#/week' }, '📅 My week')),
    h('p', { class: 'small' }, window.GEP_NET && GEP_NET.mode === 'away' ? 'The laptop is off: these are the copies on this phone. New posts and changes go to the laptop when it is on again.' : 'Everything here is stored on the laptop, so it is the same on your phone and laptop.'), tabs, grid);
  draw();
}

async function viewPost(id) {
  const p = await GET('/api/posts/' + id);
  const isDev = p.kind === 'developer';
  const editHref = (p.composition || {}).layout === 'developer' ? '#/developer/' + id : '#/edit/' + id;
  const planned = h('input', { type: 'date', value: p.planned_date || '' });
  planned.onchange = async () => { await PUT('/api/posts/' + id, { planned_date: planned.value || null }); toast('Saved in My week ✓'); };
  const postedDate = h('input', { type: 'date', value: p.posted_date || todayISO(), max: todayISO() });
  const m = p.metrics || {};
  const metric = (k, n) => { const i = h('input', { type: 'number', min: '0', inputmode: 'numeric', value: m[k] ?? '' }); i.dataset.k = k; return h('label', { class: 'field' }, n, i); };
  const metrics = [metric('reach', 'Reach'), metric('saves', 'Saves'), metric('shares', 'Shares'), metric('enquiries', 'Enquiries (messages/calls)'), metric('qualified_enquiries', 'Serious enquiries')];
  const note = h('textarea', { rows: 2 }); note.value = p.note || '';
  const saveLog = async () => {
    const vals = {}; metrics.forEach((l) => { const i = l.querySelector('input'); vals[i.dataset.k] = i.value; });
    await PUT(`/api/posts/${id}/log`, { metrics: vals, note: note.value }); toast('Post log saved ✓');
  };
  const canDerive = isDev || p.news_id;
  const project = isDev ? h('input', { type: 'text', placeholder: 'Project name as shown on the poster (optional)' }) : null;
  const derive = async () => {
    try {
      const r = await POST(`/api/posts/${id}/derive`, { project_name: project ? project.value : '' });
      toast(`${r.posts.length} extra drafts saved ✓`); location.hash = '#/posts';
    } catch (e) { toast(e.message, 5000); }
  };
  const held = unfinished(p);
  const gone = p.deleted && p.status !== 'posted';      // the server refuses it: only Restore is offered
  const ready = (p.status === 'ready' || p.status === 'posted') && !p.ready_note && !held && !gone;
  const canCheck = p.status !== 'posted' && !ready && !held && !gone;
  // an offer that has ended can still be recorded as posted, for a day when it was open
  const endedOffer = p.status === 'ready' && held && ['expired', 'permit_ended'].includes(p.hold.code);
  if (endedOffer) postedDate.value = postedDate.max = [p.hold.code === 'expired' ? p.review.offer_end.date : null, p.permit_last_day].filter(Boolean).sort()[0];
  setView(
    backLink('#/posts', 'Saved posts'),
    h('h1', {}, p.title || 'Post'),
    h('div', { class: 'grid2 post-detail' },
      h('div', {},
        h('div', { class: 'post-status' },
        h('p', {}, h('span', { class: 'badge ' + statusClass(p) }, statusLabel(p)), ' ', p.posted_date ? 'Posted on ' + fmtDate(p.posted_date) : ''),
        gone ? h('div', { class: 'notice warn', role: 'status' }, 'This post is in Deleted posts. To use it again, press Restore first.') : null,
        p.ready_note && !held && !gone ? h('div', { class: 'notice warn', role: 'status' }, p.ready_note,
          p.status === 'ready' ? h('div', { class: 'row', style: { marginTop: '8px' } },
            h('button', { class: 'btn small', onclick: async () => { try { await POST('/api/today/add/' + id); toast('Added to Today ✓'); location.hash = '#/'; } catch (e) { toast(e.message, 5000); } } }, 'Look at it again in Today')) : null) : null,
        held ? h('div', { class: 'notice warn', role: 'status' }, h('strong', {}, 'Not finished yet. '), p.hold.reason,
          h('div', { class: 'row', style: { marginTop: '8px' } }, h('a', { class: 'btn primary', href: '#/finish/' + id }, p.hold.action + ' →'))) : null),
        h('img', { class: 'post-img', src: `/api/posts/${id}/thumb?v=${p.thumb_v || p.version}`, alt: 'Poster', style: { width: '100%', borderRadius: '10px', border: '1px solid #ddd' } }),
        p.composition && p.composition.slides ? h('p', { class: 'small' }, `🖐 Swipe post: cover shown, ${p.composition.slides.length} slides in total.`) : null),
      h('div', {},
        ready ? postActions(p, { video: !p.developer })
          : (p.ready_note || held || gone ? null : h('p', { class: 'small post-main-actions' }, 'Download becomes available after “Check before posting”.')),
        h('div', { class: 'row' },
          h('a', { class: ready ? 'btn small' : (held ? 'btn' : 'btn primary'), href: editHref }, '✏️ Edit'),
          S.status.designs && !isDev && p.status !== 'posted' && !gone && !(p.composition || {}).slides ? h('a', { class: 'btn', href: '#/design/' + id }, '🎨 Other designs') : null,
          canCheck ? h('a', { class: 'btn gold', href: '#/check/' + id }, '✓ Check before posting') : null,
          ready || readyHeld(p) || held || gone ? null : copyCaptionBtn(p, '📋 Copy draft caption', 'btn', true)),
        h('h2', {}, 'Caption'),
        h('div', { class: 'card', style: { whiteSpace: 'pre-wrap' } }, p.caption || '(no caption)', '\n\n', p.hashtags || ''),
        p.source && p.source.url ? sourceBox(p.source, null) : null,
        h('h2', {}, 'Plan & posting'),
        h('label', { class: 'field' }, 'Plan for a day (for your reference only – nothing is posted automatically)', planned),
        p.status === 'posted'
          ? h('button', { class: 'btn small', onclick: async () => { await POST(`/api/posts/${id}/posted`, { undo: true }); route(); } }, 'Undo “posted”')
          : h('div', { class: 'row' }, h('label', { class: 'field', style: { flex: 1 } }, endedOffer ? 'Already posted before it ended? Date you posted it' : 'Date you posted it', postedDate),
            h('button', { class: 'btn', disabled: !(ready || endedOffer) || null, onclick: async () => { try { await POST(`/api/posts/${id}/posted`, { date: postedDate.value, token: p.release_token, before_end: endedOffer }); toast('Marked as posted ✓'); route(); } catch (e) { toast(e.message, 5000); } } }, '✓ Mark as posted')),
        canDerive ? h('details', { class: 'section' }, h('summary', {}, '➕ Make more posts from this'),
          h('div', { class: 'inner' }, h('p', { class: 'small' }, isDev ? 'Creates a separate general buyer-education post, saved as its own draft. Another advert for this project needs its own permit check: make a copy of the deal for that.' : 'Creates a “questions to ask” post and a “we can help” post, both keeping the original source link. Each is saved as its own draft.'),
            project ? h('label', { class: 'field' }, 'Project name', project) : null,
            h('button', { class: 'btn', onclick: derive }, 'Make the extra drafts'))) : null,
        h('details', { class: 'section' }, h('summary', {}, '📈 Post log (optional)'),
          h('div', { class: 'inner' }, h('p', { class: 'small' }, 'A week or so after posting, copy the numbers from Instagram Insights in Meta Business Suite. Do not write customer names or numbers here.'),
            metrics, h('label', { class: 'field' }, 'Note', note), h('button', { class: 'btn', onclick: saveLog }, 'Save log'))),
        h('div', { class: 'row', style: { marginTop: '16px' } },
          h('button', { class: 'btn small', onclick: async () => { const d = await POST(`/api/posts/${id}/duplicate`); location.hash = '#/post/' + d.id; } }, 'Make a copy'),
          p.deleted
            ? h('button', { class: 'btn small', onclick: async () => { await POST(`/api/posts/${id}/restore`); toast('Restored ✓'); route(); } }, 'Restore')
            : h('button', { class: 'btn small danger', onclick: async () => { if (confirm('Move this post to Deleted? You can restore it later.')) { await DEL('/api/posts/' + id); location.hash = '#/posts'; } } }, 'Delete')))));
}

// ------------------------------------------------------- developer flow
async function viewDeveloper(postId) {
  const D = { asset: null, patches: [], hist: [], cut: null, format: 'portrait', palette: 'navy_gold', project: '', post: null, step: 1 };
  if (postId) {
    D.post = await GET('/api/posts/' + postId);
    const c = D.post.composition;
    Object.assign(D, { asset: { id: c.source_asset }, patches: c.patches || [], cut: c.cut_bottom || null, format: c.format || 'portrait', palette: c.palette || 'navy_gold', project: D.post.title, step: 2 });
  }
  const wrap = h('div');
  setView(backLink(postId ? '#/post/' + postId : '#/developer', postId ? 'Back to the post' : 'Developer deals'), h('h1', {}, 'Brand a developer image'), wrap);
  const draw = () => { if (D.step === 1) step1(); else if (D.step === 2) step2(); else step3(); };

  function step1() {
    const file = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp' });
    const c1 = h('input', { type: 'checkbox' }), c2 = h('input', { type: 'checkbox' });
    const proj = h('input', { type: 'text', placeholder: 'e.g. Venice Phase 1 (optional)' });
    const msg = h('div', { 'aria-live': 'polite' });
    const go = async () => {
      if (!file.files[0]) { msg.replaceChildren(h('div', { class: 'notice warn' }, 'Please choose the developer image first.')); return; }
      if (!c1.checked || !c2.checked) { msg.replaceChildren(h('div', { class: 'notice warn' }, 'Please confirm both boxes. If you are not sure, ask the developer first.')); return; }
      msg.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner', style: { width: '28px', height: '28px', borderWidth: '4px', margin: 0 } }), ' Uploading…'));
      const fd = new FormData(); fd.append('file', file.files[0]);
      try {
        const r = await UPLOAD('/api/developer/upload', fd);
        D.asset = r.asset; D.suggestion = r.suggestion; D.project = proj.value; D.confirm = { current: true, permission: true }; D.step = 2; draw();
      } catch (e) { msg.replaceChildren(errorBox(e)); }
    };
    wrap.replaceChildren(
      h('p', { class: 'lead' }, 'Step 1 of 3 – Choose the developer’s poster'),
      h('div', { class: 'card' },
        h('label', { class: 'field' }, 'Developer poster (JPG, PNG or WEBP)', h('span', { class: 'hint' }, 'On a phone this opens your photos or files.'), file),
        h('label', { class: 'field' }, 'Project name (optional)', proj),
        h('label', { class: 'field' }, c1, ' This promotion is still current.'),
        h('label', { class: 'field' }, c2, ' We have permission to adapt and share this developer material.'),
        h('p', { class: 'small' }, 'Your original file is kept unchanged. Changing names or contacts on an advert may need a new or updated permit – the app cannot check this.'),
        msg, h('button', { class: 'btn primary', onclick: go }, 'Continue →')));
  }

  function step2() {
    const im = new Image();
    im.src = `/api/developer/${D.asset.id}/original?w=1400`;
    const canvas = h('canvas', { 'aria-label': 'Developer poster. Drag to draw a box over contact details.' });
    const area = h('div', { class: 'mark-area' }, canvas);
    let zoom = 1, mode = 'draw', start = null, cur = null;
    const list = h('ul', { class: 'rect-list' });
    const paint = () => {
      if (!im.complete || !im.naturalWidth) return;
      const W = Math.round(area.clientWidth * zoom) || 600;
      const H = Math.round(W * im.naturalHeight / im.naturalWidth);
      canvas.width = W; canvas.height = H;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(im, 0, 0, W, H);
      const all = cur ? D.patches.concat([cur]) : D.patches;
      all.forEach((p, i) => {
        ctx.fillStyle = 'rgba(255, 60, 60, 0.30)'; ctx.strokeStyle = '#ff3c3c'; ctx.lineWidth = 3;
        ctx.fillRect(p.x * W, p.y * H, p.w * W, p.h * H); ctx.strokeRect(p.x * W, p.y * H, p.w * W, p.h * H);
        ctx.fillStyle = '#ff3c3c'; ctx.font = 'bold 16px sans-serif'; ctx.fillText(String(i + 1), p.x * W + 6, p.y * H + 18);
      });
      if (D.cut) { ctx.fillStyle = 'rgba(0,0,0,.55)'; ctx.fillRect(0, D.cut * H, W, H - D.cut * H); ctx.fillStyle = '#fff'; ctx.fillText('This strip will be cut off', 10, D.cut * H + 22); }
      list.replaceChildren(...D.patches.map((p, i) => {
        const sel = h('select', { 'aria-label': 'How to cover box ' + (i + 1) },
          [...(p.mode === 'clean' ? [['clean', 'Cleaned area (compared)']] : []), ['smooth', 'Smooth fill (blends edges)'], ['solid', 'Flat colour (matched)'], ['gradient', 'Two-colour gradient'], ['colour', 'Pick a colour']].map(([v, n]) => h('option', { value: v, selected: (p.mode || 'smooth') === v || null }, n)));
        const col = h('input', { type: 'color', value: p.color || '#1c2f4f', 'aria-label': 'Colour', style: { width: '64px', minHeight: '44px', display: (p.mode === 'colour') ? '' : 'none' } });
        sel.onchange = () => { p.mode = sel.value; col.style.display = p.mode === 'colour' ? '' : 'none'; };
        col.oninput = () => { p.color = col.value; };
        return h('li', {}, h('strong', {}, `Box ${i + 1}`), p.suggested ? h('span', { class: 'badge news' }, 'Suggested – check it') : null, sel, col,
          h('button', { class: 'btn small danger', onclick: () => { pushH(); D.patches.splice(i, 1); paint(); } }, 'Remove'));
      }));
    };
    const pushH = () => { D.hist.push(clone({ p: D.patches, c: D.cut })); if (D.hist.length > 40) D.hist.shift(); };
    const pos = (e) => { const r = canvas.getBoundingClientRect(); return { x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) }; };
    canvas.addEventListener('pointerdown', (e) => { if (mode !== 'draw') return; start = pos(e); canvas.setPointerCapture(e.pointerId); e.preventDefault(); });
    canvas.addEventListener('pointermove', (e) => { if (!start) return; const p = pos(e); cur = { x: Math.min(start.x, p.x), y: Math.min(start.y, p.y), w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y), mode: 'smooth' }; paint(); });
    canvas.addEventListener('pointerup', () => { if (cur && cur.w > 0.01 && cur.h > 0.006) { pushH(); D.patches.push(cur); } start = null; cur = null; paint(); });
    im.onload = paint; window.addEventListener('resize', paint);
    const modeBtn = h('button', { class: 'btn small', 'aria-pressed': 'false' }, '✋ Move around (when zoomed)');
    modeBtn.onclick = () => { mode = mode === 'draw' ? 'move' : 'draw'; canvas.style.touchAction = mode === 'move' ? 'auto' : 'none'; area.style.touchAction = mode === 'move' ? 'auto' : 'none'; modeBtn.setAttribute('aria-pressed', String(mode === 'move')); modeBtn.textContent = mode === 'move' ? '✏️ Back to drawing boxes' : '✋ Move around (when zoomed)'; };
    const cutRange = h('input', { type: 'range', min: '0.6', max: '0.99', step: '0.005', value: String(D.cut || 0.9), 'aria-label': 'Where to cut' });
    const cutOn = h('input', { type: 'checkbox' }); cutOn.checked = !!D.cut;
    cutOn.onchange = () => { pushH(); D.cut = cutOn.checked ? parseFloat(cutRange.value) : null; paint(); };
    cutRange.oninput = () => { if (cutOn.checked) { D.cut = parseFloat(cutRange.value); paint(); } };
    wrap.replaceChildren(
      h('p', { class: 'lead' }, 'Step 2 of 3 – Cover the old sales contact'),
      h('div', { class: 'notice info' }, 'Drag on the picture to draw a box over each salesperson’s name, phone number or email – wherever it is. Do not cover the developer’s name, project details, prices or a permit QR code. The app does not find contacts by itself.'),
      h('div', { class: 'toolbar' },
        h('button', { class: 'btn small', onclick: () => { pushH(); D.patches.push(Object.assign({}, D.suggestion || { x: 0, y: 0.88, w: 1, h: 0.12, mode: 'smooth', suggested: true })); paint(); } }, '⬇ Suggest bottom strip'),
        h('button', { class: 'btn small', onclick: () => { const s = D.hist.pop(); if (s) { D.patches = s.p; D.cut = s.c; paint(); } } }, '↶ Undo'),
        h('button', { class: 'btn small', onclick: () => { zoom = Math.min(3, zoom + 0.5); paint(); } }, '🔍 Zoom in'),
        h('button', { class: 'btn small', onclick: () => { zoom = Math.max(1, zoom - 0.5); paint(); } }, 'Zoom out'),
        modeBtn),
      area, list,
      h('details', { class: 'section' }, h('summary', {}, 'Alternative: cut off the bottom strip'),
        h('div', { class: 'inner' }, h('p', { class: 'small' }, 'Use this only if everything below the line is contact details. Our contact bar replaces it.'),
          h('label', { class: 'field' }, cutOn, ' Cut off the bottom of the poster'), h('label', { class: 'field' }, 'Where to cut', cutRange))),
      h('div', { class: 'row', style: { marginTop: '12px' } },
        h('button', { class: 'btn primary', onclick: () => { D.step = 3; draw(); } }, 'Next: preview →'),
        D.post ? null : h('button', { class: 'btn', onclick: () => { D.step = 1; draw(); } }, 'Choose a different image')));
    setTimeout(paint, 30);
  }

  function devComp() {
    const kept = Object.fromEntries(['style', 'picture', 'text', 'permit', 'design'].filter((k) => D.post && D.post.composition[k]).map((k) => [k, D.post.composition[k]]));      // the app writes these
    return { ...kept, layout: 'developer', source_asset: D.asset.id, patches: D.patches, cut_bottom: D.cut, format: D.format, palette: D.palette,
      logo_mode: 'bar', padding_style: 'blur', show_footer: true, contact: (D.post && D.post.composition.contact) || {}, qr: (D.post && D.post.composition.qr) || {} };
  }

  async function step3() {
    const result = h('img', { alt: 'Branded poster preview' });
    const original = h('img', { alt: 'Original developer poster', src: `/api/developer/${D.asset.id}/original?w=900` });
    const warn = h('div', { 'aria-live': 'polite' });
    const update = async () => {
      result.removeAttribute('src');
      try { const r = await renderPreview(devComp(), 900); result.src = r.image; warn.replaceChildren(...(r.info.warnings || []).map((w) => h('div', { class: 'notice warn' }, w.message))); }
      catch (e) { warn.replaceChildren(errorBox(e)); }
    };
    const fmtChips = h('div', { class: 'chips' }, [['portrait', 'Portrait 4:5'], ['square', 'Square'], ['original', 'Original shape (keeps small print largest)']].map(([id, n]) =>
      h('button', { class: 'chip', 'aria-pressed': String(D.format === id), onclick: (e) => { D.format = id; [...fmtChips.children].forEach((b) => b.setAttribute('aria-pressed', 'false')); e.target.setAttribute('aria-pressed', 'true'); update(); } }, n)));
    const palChips = h('div', { class: 'chips' }, Object.entries(S.meta.palettes).map(([id, p]) => h('button', { class: 'swatch', title: p.name, 'aria-label': p.name, 'aria-pressed': String(D.palette === id), style: { background: p.bg },
      onclick: (e) => { D.palette = id; [...palChips.children].forEach((b) => b.setAttribute('aria-pressed', 'false')); e.currentTarget.setAttribute('aria-pressed', 'true'); update(); } }, h('i', { style: { background: p.gold } }))));
    const zoomBtn = h('button', { class: 'btn small', onclick: async () => {
      const r = await renderPreview(devComp(), 1080);
      openModal(h('h2', { id: 'modalTitle' }, 'Full size – check the small print'), h('div', { style: { overflow: 'auto', maxHeight: '70vh' } }, h('img', { src: r.image, alt: 'Full-size poster', style: { width: '1080px', maxWidth: 'none' } })),
        h('button', { class: 'btn primary', onclick: closeModal, style: { marginTop: '10px' } }, 'Close'));
    } }, '🔍 View full size');
    const save = async () => {
      try {
        let p;
        if (D.post) p = await PUT('/api/posts/' + D.post.id, { composition: devComp(), version: D.post.version });
        else p = await POST('/api/developer/create', { source_asset: D.asset.id, patches: D.patches, cut_bottom: D.cut, format: D.format, palette: D.palette, project_name: D.project, confirmations: D.confirm || {} });
        toast('Saved ✓'); location.hash = (p.deal_route === 'direct' ? '#/deal/' : '#/post/') + p.id;
      } catch (e) { toast(e.message, 5000); }
    };
    wrap.replaceChildren(
      h('p', { class: 'lead' }, 'Step 3 of 3 – Check the result'),
      h('div', { class: 'notice warn' }, h('strong', {}, 'Check no old contact details remain and the project details and QR code are clear.')),
      h('h3', {}, 'Size'), fmtChips, h('h3', {}, 'Colour of our bars'), palChips,
      warn,
      h('div', { class: 'compare' }, h('figure', {}, h('figcaption', {}, 'Before (original, unchanged)'), original), h('figure', {}, h('figcaption', {}, 'After'), result)),
      h('div', { class: 'row', style: { marginTop: '14px' } }, zoomBtn,
        h('button', { class: 'btn', onclick: () => { D.step = 2; draw(); } }, '← Adjust the boxes'),
        h('button', { class: 'btn primary', onclick: save }, 'Save this post'),
        h('a', { class: 'btn', href: '#/' }, 'Cancel')),
      h('p', { class: 'small' }, 'If the result is not clean enough, cancel and ask the developer for a version without the sales contact.'));
    update();
  }
  draw();
}

// ------------------------------------------------------------------ Developer deals (0B.2)
async function viewDeals() {
  const [d, st] = await Promise.all([GET('/api/developer/deals'), GET('/api/today')]);
  const inToday = new Set(((st.batch || {}).items || []).map((it) => it.post_id).filter(Boolean));
  const file = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', class: 'sr', id: 'dealFile', tabindex: '-1' });
  const out = h('div', { 'aria-live': 'polite' });
  file.onchange = async () => {
    if (!file.files[0]) return;
    out.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner small-spin', 'aria-hidden': 'true' }), h('span', {}, 'Adding the Golden Era logo and contact bar…')));
    try {
      const fd = new FormData(); fd.append('file', file.files[0]);
      let p;
      if (d.direct) p = await UPLOAD('/api/deals', fd);
      else {
        const up = await UPLOAD('/api/developer/upload', fd);
        p = await POST('/api/developer/create', { source_asset: up.asset.id, project_name: '', confirmations: {} });
      }
      location.hash = '#/deal/' + p.id;
    } catch (e) { out.replaceChildren(errorBox(e)); file.value = ''; }
  };
  const card = (p, action) => h('div', { class: 'strip-item' },
    h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v}`, alt: '' }),
    h('span', {}, h('strong', {}, p.title || 'Developer deal'), p.offer_ends ? h('span', { class: 'small' }, (p.action === 'Add current terms' ? ' Ended ' : ' Ends ') + p.offer_ends) : null),
    action);
  const useToday = (p) => (inToday.has(p.id) ? h('a', { class: 'btn small', href: '#/' }, 'In today’s list →')
    : h('button', { class: 'btn small', onclick: async () => { try { await POST('/api/today/add/' + p.id); toast('Added to Today ✓'); location.hash = '#/'; } catch (e) { toast(e.message, 5000); } } }, 'Use today'));
  setView(
    h('h1', {}, 'Developer deals'),
    h('div', { class: 'card today-start' },
      h('p', { class: 'lead' }, 'Got a flyer from a developer? The app adds our logo and contact bar and keeps the original file.'),
      h('label', { class: 'btn primary huge', for: 'dealFile', tabindex: '0', role: 'button', onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); file.click(); } } }, d.direct ? '＋ Add developer deal' : '＋ Add deal'),
      file, out),
    d.held.length ? [h('h2', {}, `To finish (${d.held.length})`), h('div', { class: 'strip' }, d.held.map((p) => card(p, h('a', { class: 'btn small', href: (p.deal_route === 'direct' ? '#/deal/' : '#/finish/') + p.id }, p.action + ' →'))))] : null,
    d.verified.length ? [h('h2', {}, `Ready to use (${d.verified.length})`), h('div', { class: 'strip' }, d.verified.map((p) => card(p, p.deal_route === 'direct' ? h('a', { class: 'btn small', href: '#/deal/' + p.id }, 'Download and caption →') : useToday(p))))] : null,
    d.earlier.length ? [h('h2', {}, `Posted before (${d.earlier.length})`), h('div', { class: 'strip' }, d.earlier.map((p) => card(p, h('a', { class: 'btn small', href: '#/post/' + p.id }, 'Open'))))] : null,
    h('p', { class: 'small' }, 'To cover a name or number on a flyer by hand, use ', h('a', { href: '#/developer/new' }, 'the developer editor'), '.'));
}

async function viewDeal(pid) {
  const [p, st] = await Promise.all([GET('/api/posts/' + pid), GET('/api/today')]);
  if (p.hold && p.deal_route === 'direct') { await viewDealCheck(pid); return; }
  if (p.hold) { await viewFinish(pid); return; }
  const src = (p.source || {}).asset_id || (p.composition || {}).source_asset;
  const inToday = !!(st.batch && st.batch.items.some((it) => it.post_id === pid));
  const done = p.status === 'posted' || (p.status === 'ready' && p.export_state === 'current');
  const out = h('div', { 'aria-live': 'polite' });
  const add = (label) => h('button', { class: 'btn primary big-btn', onclick: async (e) => {
    const b = e.currentTarget; b.disabled = true;
    try { await POST('/api/today/add/' + pid); location.hash = '#/'; } catch (err) { b.disabled = false; out.replaceChildren(errorBox(err)); }
  } }, label);
  let panel;
  if (p.status === 'posted') {
    panel = [h('p', { class: 'notice ok' }, `Posted${p.posted_date ? ' on ' + fmtDate(p.posted_date) : ''}.`), h('a', { class: 'btn', href: '#/post/' + pid }, 'Open in Saved posts')];
  } else if (done && p.deal_route === 'direct') {
    panel = [h('p', { class: 'notice ok', role: 'status' }, h('strong', {}, 'Approved. '), 'Nothing has been posted yet.', p.offer_ends ? ` The offer ends on ${p.offer_ends}: do not post it after that.` : '', p.permit_ends ? ` The advert permit ends on ${p.permit_ends}: do not post it after that.` : ''),
      postActions(p, { video: false }), h('h2', {}, 'Caption'), h('div', { class: 'caption-box' }, p.caption + (p.hashtags ? '\n\n' + p.hashtags : '')),
      h('p', {}, h('a', { class: 'btn small', href: '#/post/' + pid }, 'After posting: mark as posted'))];
  } else if (done) {
    panel = [h('p', { class: 'notice ok' }, 'Checked and approved. It is ready to download.'),
      h('a', { class: 'btn gold', href: inToday ? '#/today/ready' : '#/post/' + pid }, inToday ? 'Posts ready →' : 'Open to download →')];
  } else {
    panel = [h('p', { class: 'notice ok' }, 'Checked ✓'),
      inToday ? h('div', { class: 'deal-actions' }, h('p', {}, 'It is already in today’s list.'), h('a', { class: 'btn primary', href: '#/' }, 'Go to Today →'))
        : h('div', { class: 'deal-actions' }, add('✓ Use today'))];
  }
  setView(backLink('#/developer', 'Developer deals'),
    h('h1', {}, 'Your branded deal'),
    h('div', { class: 'review deal-view' },
      h('div', { class: 'review-art' }, h('img', { class: 'review-img', src: `/api/posts/${pid}/preview?w=720&v=${p.thumb_v}`, alt: done ? 'Branded developer deal' : 'Draft preview of the branded developer deal' }),
        h('p', { class: 'small center' }, done ? 'The finished poster.' : 'Draft preview – not approved yet.')),
      h('div', { class: 'review-side' },
        h('div', { class: 'deal-panel' }, panel, out),
        src ? h('details', {}, h('summary', {}, 'Original file (private – never posted)'), h('img', { class: 'review-img', src: `/api/developer/${src}/original?w=900`, alt: 'Original developer flyer, kept unchanged' })) : null)));
}

// One screen to compare, check and approve a one-picture deal (Milestone 2A, off by default). The server
// decides; this page only shows one moment of the deal and sends back exactly what was shown and answered.
async function viewDealCheck(pid, at) {
  const v = await GET('/api/deals/' + pid);
  markTab('#/developer');
  const out = h('div', { 'aria-live': 'polite' });
  const say = (text, el) => { out.replaceChildren(h('p', { class: 'notice warn', role: 'alert' }, text)); (el || out).scrollIntoView({ behavior: 'smooth', block: 'center' }); if (el && el.focus) el.focus({ preventScroll: true }); };
  const reload = (flash, where) => { if (flash) sessionStorage.setItem('gep_flash', flash); return viewDealCheck(pid, where).catch((e) => setView(backLink('#/developer', 'Developer deals'), errorBox(e))); };
  const enlarge = (src, title) => openModal(h('div', { class: 'row' }, h('h2', { id: 'modalTitle', style: { flex: 1 } }, title), h('button', { class: 'btn primary', onclick: closeModal }, 'Close')),
    h('div', { class: 'zoom-box' }, h('img', { src, alt: title })));
  const picture = (src, title, note, missing) => {
    const img = src ? h('img', { src, alt: title, class: 'review-img' }) : null;
    return { img, el: h('figure', { class: 'deal-pic' }, h('figcaption', {}, h('strong', {}, title), note ? h('span', { class: 'small' }, ' ' + note) : null),
      img || h('div', { class: 'notice bad' }, missing), img ? h('button', { type: 'button', class: 'btn small', onclick: () => enlarge(src, title) }, '🔍 Make it bigger') : null) };
  };
  const ours = picture(v.preview, 'Our advert', null, 'Our advert could not be shown.');
  const theirs = picture(v.original, 'The developer’s original', '(private, never posted)', 'The original is not here.');
  const pictures = h('div', {}, ours.el, theirs.el);
  const project = h('input', { type: 'text', id: 'deal-project', maxlength: '120', autocomplete: 'off', value: v.project });
  const dev = h('input', { type: 'text', id: 'deal-developer', maxlength: '120', autocomplete: 'off', value: v.developer });
  const words = h('textarea', { id: 'deal-words', rows: 6, class: 'caption-edit' });
  words.value = v.words;
  const rd = v.reading;
  const hint = (k, text) => h('span', { class: 'hint' }, rd.suggested.includes(k) ? h('strong', {}, 'Suggested. Compare it with the original.') : text);
  const names = h('div', {}, h('label', { class: 'field' }, 'Project name', hint('project', 'As printed on the original.'), project),
    h('label', { class: 'field' }, 'Developer name', hint('developer', 'As printed on the original. Not there? Leave it empty and finish later.'), dev));
  // the deal's details, exactly as printed; the caption is made from them
  const facts = v.details ? [['location', 'Location', 120], ['price', 'Price', 160], ['plan', 'Payment plan', 160], ['offer', 'Offer', 200], ['conditions', 'Conditions and small print', 500]].map(([k, label, max]) => {
    const el = h(k === 'conditions' ? 'textarea' : 'input', { id: 'deal-' + k, maxlength: String(max), autocomplete: 'off', ...(k === 'conditions' ? { rows: 3 } : { type: 'text' }) });
    el.value = v.facts[k] || '';
    return { k, el, row: h('label', { class: 'field' }, label, hint(k, k === 'price' ? 'With the currency and words such as “from”.' : k === 'conditions' ? 'Such as “selected units only”.' : null), el) };
  }) : [];
  const details = v.details ? { value: () => Object.fromEntries(facts.map((f) => [f.k, f.el.value])) } : null;
  const detailBox = v.details ? h('details', { class: 'section', open: rd.state === 'done' || (v.hold && v.hold.code === 'differs') || null }, h('summary', {}, 'Price, payment plan and conditions'),
    h('div', { class: 'inner' }, h('p', { class: 'small' }, 'Exactly as printed on the original. Not there or not sure? Leave it empty.'), facts.map((f) => f.row))) : null;
  const changed = () => project.value.trim() !== v.project || dev.value.trim() !== v.developer || words.value.trim() !== v.words.trim() || facts.some((f) => f.el.value.trim() !== (v.facts[f.k] || ''));
  const removeDeal = h('button', { type: 'button', class: 'btn small danger', onclick: async () => {
    try { await DEL('/api/posts/' + pid); toast('Moved to Deleted posts.'); location.hash = '#/developer'; } catch (e) { out.replaceChildren(errorBox(e)); }
  } }, 'Remove this deal');
  // a permit doubt goes with every save, a yes never
  const save = (extra) => POST(`/api/deals/${pid}/save`, Object.assign({ version: v.version, project: project.value, developer: dev.value, caption: words.value, permit: permitValue() === 'unsure' ? 'unsure' : null }, v.details ? { facts: details.value() } : null, extra));
  const failed = (e) => { if (e.status === 409) { reload(e.message); return; } out.replaceChildren(errorBox(e)); out.scrollIntoView({ behavior: 'smooth', block: 'center' }); };
  const top = [backLink('#/developer', 'Developer deals'), h('h1', {}, v.project || 'Check this deal'), flashLine()];

  const useUsual = async (b) => {
    if (!project.value.trim() || !dev.value.trim()) { say('Add both names from the original first.', project.value.trim() ? dev : project); return; }
    b.disabled = true;
    try {
      const p = await POST(`/api/deals/${pid}/save`, { version: v.version, project: project.value, developer: dev.value });
      await POST(`/api/deals/${pid}/usual-steps`, { version: p.version });
      location.hash = '#/finish/' + pid;
    } catch (err) { b.disabled = false; failed(err); }
  };

  if (v.blocked) {              // ended, changed or switched off: always a way on, never a dead end
    const usual = v.blocked.usual && !S.status.permits && v.blocked.code !== 'ended' ? h('p', {}, 'It also needs our own advert permit before it can be used. The permit screens are switched off on this computer; ask the family member who looks after the app. The deal waits safely until then.')
      : v.blocked.usual ? h('div', {}, h('p', {}, v.blocked.code === 'ended' ? 'To use it again you need the developer’s current terms. The usual steps ask for them and for every check again.' : 'You can finish it with the usual steps. Every check is asked again.'), names,
      h('button', { class: 'btn primary big-btn', onclick: (e) => useUsual(e.currentTarget) }, v.blocked.code === 'ended' ? 'Add current terms →' : 'Use the usual steps →')) : null;
    setView(...top, h('div', { class: 'notice warn', role: 'status' }, v.blocked.reason), h('div', { class: 'grid2 finish' }, pictures,
      h('div', {}, usual, out, h('p', {}, h('a', { class: 'btn', href: '#/developer' }, 'Start again with a new flyer')),
        v.status === 'ready' ? h('p', { class: 'small' }, 'Already posted it? ', h('a', { href: '#/post/' + pid }, 'Record that here'), '.') : null, removeDeal)));
    return;
  }

  const offer = offerQuestion(v.offer, () => {});
  const tick = (id, bold, text, more) => h('label', { class: 'check-line' }, h('input', { type: 'checkbox', value: id, class: 'deal-tick' }), h('span', {}, h('strong', {}, bold), ' ', text, more || null));
  const claims = (v.claims || []).length ? h('ul', { class: 'claim-notes' }, v.claims.map((c) => h('li', {}, `${c.where}: “${c.text}”`))) : null;
  const ticks = [
    tick('facts', 'The facts match.', `The project${v.project ? ` (${v.project})` : ''}, developer${v.developer ? ` (${v.developer})` : ''}, prices, terms, conditions and end date match the original. No condition is missing.`, claims),
    tick('private', 'Nothing private is left.', 'No other agent’s name, photo, phone, email or QR code. No commission or broker-only wording. Any “last day” wording has a real date that has not passed.'),
    ...(v.findings && v.attention_open ? [tick('findings', 'What was noticed is gone.', v.findings)] : []),
    tick('current', 'The offer is current.', 'I know that this offer is still available now.'),
    tick('permission', 'We have permission.', 'We may adapt and share this material and its pictures.')];
  const own = v.permit ? permitCard(v, pid, async () => (changed() ? (await save({ offer_end: offer.value() })).version : v.version), failed) : null;
  const permit = own || h('fieldset', { class: 'offer-end' }, h('legend', {}, 'Advert permit'),
    [['checked', 'I checked it: the permit and QR code, if required, are correct for this advert, and the code scans'], ['unsure', 'Not sure — finish later']].map(([id, t]) =>
      h('label', { class: 'check-line' }, h('input', { type: 'radio', name: 'deal-permit', value: id }), h('span', {}, t))),
    h('p', { class: 'small' }, 'No QR code on the flyer does not mean that none is needed.'));
  const permitValue = () => { const c = permit.querySelector('input:checked'); return c ? c.value : null; };
  const unsaved = h('p', { class: 'notice info', hidden: true }, 'You changed the words. Save them to see the advert and caption as they will go out.');
  const saveWords = async () => {
    try { await save({ offer_end: offer.value() }); await reload('Saved. Now compare the advert and caption, then tick the checks.', 'caption'); } catch (e) { failed(e); }
  };
  const saveBtn = h('button', { type: 'button', class: 'btn', hidden: true, onclick: saveWords }, 'Save and show the final caption');
  const touched = () => {
    const c = changed();
    unsaved.hidden = saveBtn.hidden = !c;
    if (c) [...ticks, ...(own ? permit.querySelectorAll('.check-line') : [])].forEach((l) => { l.querySelector('input').checked = false; });      // they were for other words
  };
  [project, dev, words, ...facts.map((f) => f.el)].forEach((i) => i.addEventListener('input', touched));
  const later = h('button', { type: 'button', class: 'btn', onclick: async () => {
    later.disabled = true;
    try { await save({ offer_end: offer.value() }); toast('Saved. It waits under “To finish”.', 4000); location.hash = '#/developer'; }
    catch (e) { later.disabled = false; failed(e); }
  } }, 'Finish later');
  const seen = (i) => i && i.complete && i.naturalWidth > 0;
  const approve = h('button', { type: 'button', class: 'btn primary big-btn', onclick: async () => {
    const end = offer.value();
    if ((end && end.choice === 'unsure') || permitValue() === 'unsure') { later.click(); return; }      // first, so a doubt is never dropped
    if (!project.value.trim() || !dev.value.trim()) { say('Add the project and developer names from the original. If a name is not there, press “Finish later”.', project.value.trim() ? dev : project); return; }
    if (changed()) { await saveWords(); return; }
    if (rd.attention && !v.attention_open) { say(v.attention_reason); return; }
    if (v.hold && v.hold.code === 'differs') { say(v.hold.reason); return; }
    if (!seen(ours.img) || !seen(theirs.img)) { say('Both pictures must be showing before you can approve. Open the deal again.'); return; }
    if (v.problems.length) { say('Fix this first: ' + v.problems[0]); return; }
    if (!end) { say('Please answer: When does this offer end?', offer.el.querySelector('input')); return; }
    if (end.choice === 'date' && !end.date) { say('Enter the last day of the offer.', offer.el.querySelector('input[type=date]')); return; }
    const open = ticks.map((l) => l.querySelector('input')).find((i) => !i.checked);
    if (open) { say('Tick each check once you have done it. Not sure? Press “Finish later”.', open); return; }
    if (v.permit && v.permit.hold) { say(v.permit.hold.reason, v.permit.hold.code === 'permit_sample' ? null : permit.querySelector('#permit-open')); return; }
    if (!permitValue()) { say(v.permit ? 'Finish the permit check, then tick it.' : 'Please answer the advert permit question.', permit.querySelector('input')); return; }
    approve.disabled = later.disabled = true;
    out.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner small-spin', 'aria-hidden': 'true' }), h('span', {}, 'Making the final picture…')));
    try {
      await POST(`/api/deals/${pid}/approve`, { version: v.version, review_token: v.review_token, contacts_token: v.contacts_token, statement: true,
        confirmed: ticks.map((l) => l.querySelector('input').value), permit: 'checked', offer_end: { choice: end.choice, date: end.date, time: end.time } });
      await viewDeal(pid);
    } catch (e) { approve.disabled = later.disabled = false; failed(e); }
  } }, 'Approve this advert');
  // Reading the picture. The web app has no reader, so the button never shows outside tests; a reading made in the
  // command window (scripts/openai_trial.py) appears here as suggestions.
  const here = () => location.hash === '#/deal/' + pid;
  const readBox = h('div', { class: 'card read-flyer', hidden: !rd.available || null });
  const startReading = async (shown) => {
    let mine = true;
    readBox.replaceChildren(h('div', { class: 'row', role: 'status' }, h('div', { class: 'spinner small-spin', 'aria-hidden': 'true' }), h('span', {}, `Reading the picture (${shown.label})…`)),
      h('button', { type: 'button', class: 'btn', onclick: async () => {
        mine = false;
        try { const n = await GET('/api/deals/' + pid); if (n.reading.state === 'asked') await POST(`/api/deals/${pid}/save`, { version: n.version }); if (here()) await reload('Fill in the details yourself.'); } catch (e) { failed(e); }
      } }, 'Fill it in myself'));
    [project, dev, words, ...facts.map((f) => f.el), approve, later].forEach((el) => { el.disabled = true; });
    try { await POST(`/api/deals/${pid}/read`, { version: shown.version, picture: shown.picture }); if (mine && here()) await reload(); }
    catch (e) { if (mine && here()) await reload(e.message); }
  };
  if (rd.available) {
    readBox.append(h('button', { type: 'button', class: 'btn', onclick: async (e) => {
      if (changed()) { say('Save your words first.', saveBtn); return; }
      e.currentTarget.disabled = true;
      try {
        const s = await GET(`/api/deals/${pid}/reading-picture`);
        readBox.replaceChildren(h('strong', {}, s.label), h('p', {}, 'Exactly this picture will be read, once. Anything private still on it? Cover it first.'),
          s.shrunk ? h('p', { class: 'notice info' }, 'It was made smaller to fit. Check that you can still read the smallest print.') : null, h('img', { class: 'review-img', src: s.image, alt: 'The picture that will be read' }),
          h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn primary', onclick: () => startReading(s) }, 'Read this picture'), h('a', { class: 'btn', href: '#/developer/' + pid }, 'Cover or crop first')));
      } catch (err) { failed(err); }
    } }, 'Fill in the details from the picture'));
  }
  const readNote = rd.state === 'asked' ? h('p', { class: 'notice info' }, rd.running ? 'The picture is being read now. You can also fill in the details yourself.' : 'The reading stopped before it finished. Fill in the details yourself.')
    : rd.notes.length || rd.state === 'done' ? h('div', { class: 'notice info read-notes' }, rd.state === 'done' ? h('strong', {}, `${rd.label}. Compare every suggestion with the original.`) : null,
      rd.notes.length ? h('ul', { class: 'claim-notes' }, rd.notes.map((n) => h('li', {}, n))) : null,
      rd.permit === 'seen' ? h('p', {}, 'There may be an advert permit number or permit QR code on the flyer. Scan every QR code: keep a permit code, cover a code that opens a chat, a contact or an agent’s page.') : null) : null;
  const notRead = ['manual', 'failed'].includes(rd.state) ? h('p', { class: 'small' }, 'The picture was not read, so nobody has looked for agent details yet. Please look for them yourself.') : null;
  const coverBox = rd.attention ? h('div', { class: 'notice warn', role: 'status' }, h('p', {}, v.attention_reason), v.noticed.length ? h('ul', { class: 'claim-notes' }, v.noticed.map((t) => h('li', {}, t))) : null,
    h('p', {}, h('a', { class: v.attention_open ? 'btn' : 'btn primary', href: '#/developer/' + pid }, v.attention_open ? 'Cover or crop more' : 'Cover or crop')),
    h('p', { class: 'small' }, 'Nothing to cover? ', h('button', { type: 'button', class: 'btn small', onclick: (e) => useUsual(e.currentTarget) }, 'Use the usual steps'), ' Every check is asked there.')) : null;
  const appWords = v.details && v.own_words && Object.keys(v.facts).length ? h('p', {}, h('button', { type: 'button', class: 'btn small', onclick: async () => {
    try { await save({ app_words: true, offer_end: offer.value() }); await reload('The caption was made again from the details.', 'caption'); } catch (e) { failed(e); }
  } }, 'Make the caption from the details again')) : null;
  const endNote = !v.offer.end.date ? null : rd.end_read ? `The flyer seems to say the offer ${v.offer.end.date < v.offer.today ? 'ended' : 'ends'} on ${fmtDate(v.offer.end.date)}. Check it on the original, then answer.`
    : `A date was entered earlier (${fmtDate(v.offer.end.date)}). Choose “On a date” again if it is right.`;
  const c = v.contacts;
  const final = h('div', { class: 'caption-box', id: 'deal-caption' }, v.caption + (v.hashtags ? '\n\n' + v.hashtags : ''));
  setView(...top, h('p', { class: 'lead' }, 'Compare our advert with the original, then approve it.'),
    coverBox,
    v.hold && !['deal', 'cover', 'unsuitable'].includes(v.hold.code) && !v.hold.code.startsWith('permit') ? h('div', { class: 'notice warn', role: 'status' }, v.hold.reason) : null,
    v.problems.length && v.project && v.developer ? h('div', { class: 'notice bad' }, h('strong', {}, 'Fix this first: '), v.problems[0]) : null,
    h('div', { class: 'grid2 finish' }, pictures,
      h('div', {}, (v.notes || []).map((n) => h('p', { class: 'notice info' }, n)), readBox, readNote, notRead, names, detailBox, designCard(v, pid, async () => (changed() ? (await save({ offer_end: offer.value() })).version : v.version), failed, reload),
        h('h2', { class: 'under-tabs' }, v.project && v.developer ? 'Caption, exactly as it will be posted' : 'Caption (add both names first)'), final,
        h('details', { class: 'section', open: v.hold && ['promise', 'words'].includes(v.hold.code) || null }, h('summary', {}, 'Change the words'), h('div', { class: 'inner' }, h('label', { class: 'field' }, 'Our words', h('span', { class: 'hint' }, 'The app adds the lines on how to reach us.'), words))), appWords,
        unsaved, saveBtn, offer.el, endNote ? h('p', { class: 'small' }, endNote) : null,
        ticks, permit,
        h('p', { class: 'deal-statement' }, 'By approving, you confirm that you have read every word of the advert and caption, and that our logo and contact details are correct: ',
          h('strong', {}, [c.phone, c.email, c.website].filter(Boolean).join(' · ')), c.whatsapp ? [' and, in the caption, WhatsApp ', h('strong', {}, '+' + c.whatsapp)] : null, '.'),
        out, h('div', { class: 'review-actions' }, approve, later),
        h('p', { class: 'small' }, h('a', { href: '#/developer/' + pid }, 'Cover or crop part of the flyer'), v.design && v.design.creative && v.design.style !== 'clean' ? [' · ', h('a', { href: '#/clean/' + pid }, 'Clean a patterned area')] : null), removeDeal)));
  [...ticks, permit, offer.el].forEach((el) => el.addEventListener('change', () => out.replaceChildren()));   // an answered message goes away
  if (at === 'caption') final.previousElementSibling.scrollIntoView();
}

// ---- our own advert permit, and the clean advert (Milestone 2B, off by default; the rules are in app/permits.py)
function showBig(src, title) {
  openModal(h('div', { class: 'row' }, h('h2', { id: 'modalTitle', style: { flex: 1 } }, title), h('button', { class: 'btn primary', onclick: closeModal }, 'Close')),
    h('div', { class: 'zoom-box' }, h('img', { src, alt: title })));
}
const permitLine = (m) => `Permit ${m.number}, until ${m.ends_label}`;

// Drag a box on the flyer: the part to use as the picture of the clean advert.
function pickPart(assetId, done) {
  const im = new Image(); im.src = `/api/developer/${assetId}/original?w=1200`;
  const canvas = h('canvas', { 'aria-label': 'The flyer. Drag a box around the picture of the project.' });
  const use = h('button', { class: 'btn primary', disabled: true, onclick: () => { closeModal(); done({ x: box.x, y: box.y, w: Math.min(box.w, 1 - box.x), h: Math.min(box.h, 1 - box.y) }); } }, 'Use this part');
  let from = null, box = null;
  const paint = () => {
    if (!im.naturalWidth) return;
    const W = Math.min(canvas.parentElement.clientWidth || 300, Math.round(innerHeight * 0.45 * im.naturalWidth / im.naturalHeight));      // the buttons stay in view
    canvas.width = W; canvas.height = Math.round(W * im.naturalHeight / im.naturalWidth);
    const c = canvas.getContext('2d'); c.drawImage(im, 0, 0, canvas.width, canvas.height);
    if (box) { c.strokeStyle = '#d6a634'; c.lineWidth = 4; c.strokeRect(box.x * canvas.width, box.y * canvas.height, box.w * canvas.width, box.h * canvas.height); }
    use.disabled = !(box && box.w >= 0.05 && box.h >= 0.05);
  };
  const at = (e) => { const r = canvas.getBoundingClientRect(); return { x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) }; };
  canvas.addEventListener('pointerdown', (e) => { from = at(e); canvas.setPointerCapture(e.pointerId); e.preventDefault(); });
  canvas.addEventListener('pointermove', (e) => { if (!from) return; const p = at(e); box = { x: Math.min(from.x, p.x), y: Math.min(from.y, p.y), w: Math.abs(p.x - from.x), h: Math.abs(p.y - from.y) }; paint(); });
  canvas.addEventListener('pointerup', () => { from = null; });
  im.onload = paint;
  openModal(h('h2', { id: 'modalTitle' }, 'Choose the picture'), h('p', {}, 'Drag a box around the building or home. Leave out names, phone numbers, prices and codes.'),
    h('div', { class: 'mark-area' }, canvas), h('div', { class: 'row' }, use, h('button', { class: 'btn', onclick: closeModal }, 'Cancel')));
  setTimeout(paint, 30);
}

// Which design is shown. The app recommends one; one button changes it.
function designCard(v, pid, before, failed, reload) {
  const d = v.design;
  if (!d) return null;
  const clean = d.style === 'clean';
  const set = async (style, picture, more) => {
    try { const version = await before(); await POST(`/api/deals/${pid}/design`, { version, style, picture, ...more }); await reload(style === 'clean' ? `This is ${d.creative ? 'our own' : 'the clean'} advert. Compare it with the original.` : 'This is the flyer in our frame.'); }
    catch (e) { failed(e); }
  };
  const own = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', class: 'sr', id: 'clean-picture', tabindex: '-1', onchange: async () => {
    if (!own.files[0]) return;
    const fd = new FormData(); fd.append('file', own.files[0]); fd.append('kind', 'background'); fd.append('permission', 'true');
    try { const a = await UPLOAD('/api/assets', fd); await set('clean', { asset_id: a.id }, d.design ? { design: d.design, palette: d.palette } : {}); } catch (e) { failed(e); }
  } });
  if (d.creative) return creativeCard(v, pid, before, set, own, failed);
  if (!clean) {
    return h('div', { class: 'card design-card' }, d.why ? h('p', {}, h('strong', {}, 'We suggest the clean advert. '), d.why)
      : h('p', { class: 'small' }, 'The clean advert shows only the names and details below, in our own design.'),
    h('button', { type: 'button', class: d.why ? 'btn primary' : 'btn small', onclick: () => set('clean', null) }, 'Use the clean advert'));
  }
  return h('div', { class: 'card design-card' }, h('strong', {}, 'Clean advert'), h('p', { class: 'small' }, 'Every word comes from the details on this page. Something missing? Add it there.'),
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn small', onclick: () => pickPart(v.asset_id, (box) => set('clean', box)) }, 'Picture from the flyer'),
      h('button', { type: 'button', class: 'btn small', onclick: () => own.click() }, 'Add a real picture'), own,
      d.picture ? h('button', { type: 'button', class: 'btn small', onclick: () => set('clean', null) }, 'No picture') : null,
      h('button', { type: 'button', class: 'btn small', onclick: () => set('flyer', null) }, 'Go back to the flyer')),
    h('p', { class: 'small' }, 'Use only a genuine picture of this project that we may share.'));
}

// ---- more designs, artwork and marked-area clean-up (Milestone 2C, off by default; the rules are in app/creative.py)
// Nothing on these pages can ask an AI service for anything. They only show and choose what is on the laptop.
function designTiles(designs, use) {
  return h('div', { class: 'design-grid' }, designs.map((o, i) => h('button', { type: 'button', class: 'design-tile', onclick: (e) => { e.currentTarget.disabled = true; use(o); } },
    h('img', { src: o.image, alt: `Design ${i + 1}: ${o.name}` }), h('strong', {}, 'Use this one'), h('span', { class: 'small' }, o.name),
    o.scene ? h('span', { class: 'badge warn' }, 'Illustrative image') : null, o.stand_in ? h('span', { class: 'badge warn' }, 'Stand-in, not for posting') : null,
    o.by !== 'app' ? h('span', { class: 'small' }, o.by) : null)));
}

// The deal's design, chosen by the app. One press uses it; nobody has to pick a method.
function creativeCard(v, pid, before, set, own, failed) {
  const d = v.design, clean = d.style === 'clean';
  const load = async () => { await before(); return (await GET(`/api/deals/${pid}/designs`)).designs; };
  const use = (o) => { closeModal(); return set('clean', o.picture, { design: o.design, palette: o.palette }); };
  const best = async (e) => { const b = e.currentTarget; b.disabled = true; try { const list = await load(); if (!list.length) throw new Error('No design has room for every detail. Keep the developer’s flyer.'); await use(list[0]); } catch (x) { b.disabled = false; failed(x); } };
  const more = async (e) => {
    const b = e.currentTarget; b.disabled = true;
    try {
      const list = await load();
      openModal(h('div', { class: 'row' }, h('h2', { id: 'modalTitle', style: { flex: 1 } }, 'Our designs'), h('button', { class: 'btn', onclick: closeModal }, 'Close')),
        list.length ? h('p', {}, 'The details are the same on each one. Press the one you like.') : h('p', { class: 'notice warn' }, 'No design has room for every detail. Keep the developer’s flyer.'), designTiles(list, use));
    } catch (x) { failed(x); }
    b.disabled = false;
  };
  const see = h('button', { type: 'button', class: 'btn small', onclick: more }, clean ? 'Other designs' : 'See our own designs');
  if (!clean) {
    return h('div', { class: 'card design-card' }, d.method === 'rebuild' ? h('p', {}, h('strong', {}, 'We suggest our own advert. '), d.why)
      : d.method === 'hold' ? h('p', { class: 'notice warn' }, d.why) : h('p', {}, h('strong', {}, 'We suggest keeping this flyer. '), d.why),
    h('div', { class: 'row' }, d.method === 'rebuild' ? h('button', { type: 'button', class: 'btn primary', onclick: best }, 'Make our own advert') : null, v.project && v.developer ? see : null));
  }
  const keep = d.design ? { design: d.design, palette: d.palette } : {};
  return h('div', { class: 'card design-card' }, h('strong', {}, 'Our own advert'), h('p', { class: 'small' }, 'Every word comes from the details on this page. Something missing? Add it there.'),
    h('div', { class: 'row' }, see, h('button', { type: 'button', class: 'btn small', onclick: () => pickPart(v.asset_id, (box) => set('clean', box, keep)) }, 'Picture from the flyer'),
      h('button', { type: 'button', class: 'btn small', onclick: () => own.click() }, 'Add a real picture'), own,
      d.picture ? h('button', { type: 'button', class: 'btn small', onclick: () => set('clean', null, keep) }, 'No picture') : null,
      h('button', { type: 'button', class: 'btn small', onclick: () => set('flyer', null) }, 'Go back to the flyer')),
    h('p', { class: 'small' }, 'Use only a genuine picture of this project that we may share.'));
}

const isDevPost = (p) => p.developer || p.kind === 'developer' || (p.composition || {}).layout === 'developer';

async function viewDesigns(id) {
  const r = await GET(`/api/posts/${id}/designs`);
  const out = h('div', { 'aria-live': 'polite' });
  const use = async (o) => {
    try { await POST(`/api/posts/${id}/design`, { version: r.version, layout: o.layout, palette: o.palette, background: o.background }); toast('New design saved ✓'); location.hash = '#/post/' + id; }
    catch (e) { out.replaceChildren(errorBox(e)); out.scrollIntoView({ block: 'center' }); }
  };
  setView(backLink('#/post/' + id, 'Back to the post'), h('h1', {}, 'Other designs'),
    h('p', { class: 'lead' }, 'The words stay the same. Press the design you like, then check the post as usual.'), out,
    r.designs.length ? designTiles(r.designs, use) : h('p', { class: 'notice info' }, 'No other design has room for all of these words.'));
}

async function viewArtwork() {
  const r = await GET('/api/artwork');
  const head = [backLink('#/family', 'Family tools'), h('h1', {}, 'Artwork for adverts')];
  if (!r.on) { setView(...head, h('p', { class: 'notice info' }, 'The new designs are switched off at the moment.')); return; }
  const card = (a) => {
    const out = h('div', { 'aria-live': 'polite' });
    const ticks = Object.entries(a.confirm).map(([k, t]) => h('label', { class: 'check-line' }, h('input', { type: 'checkbox', value: k }), h('span', {}, t)));
    const send = async (use) => {
      try { await POST('/api/artwork/waiting/' + a.key, { use, sha256: a.sha256, confirmed: ticks.map((t) => t.querySelector('input')).filter((i) => i.checked).map((i) => i.value) }); toast(use ? 'Added to the artwork ✓' : 'Not used. The picture was deleted.'); await viewArtwork(); }
      catch (e) { out.replaceChildren(errorBox(e)); }
    };
    return h('div', { class: 'card art-card' }, h('img', { src: '/api/artwork/waiting/' + a.key, alt: a.label }),
      h('div', {}, h('h3', {}, a.label), a.stand_in !== false ? h('p', { class: 'notice bad' }, h('strong', {}, 'Stand-in, not made by AI. '), 'For demonstration only. Adverts with it can never be approved. Ignore its “stand-in” label when you tick.') : null,
        h('p', { class: 'small' }, a.role === 'scene' ? 'A made-up scene. Only for general posts, and always marked “Illustrative image”.' : 'Decoration behind the words. It can be used again for any advert.'),
        ticks, out, h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: () => send(true) }, 'Use this artwork'), h('button', { class: 'btn', onclick: () => send(false) }, 'Do not use it'))));
  };
  setView(...head, h('p', {}, 'Accepted artwork is used again and again, for any advert. The app’s own patterns are always there as well.'),
    h('h2', {}, `Waiting for you (${r.waiting.length})`), r.waiting.length ? r.waiting.map(card) : h('p', { class: 'empty' }, 'Nothing is waiting.'),
    h('h2', {}, 'In use'), r.library.length ? h('div', { class: 'design-grid' }, r.library.map((a) => h('div', { class: 'design-tile' }, h('img', { src: `/api/assets/${a.id}/image?w=500`, alt: a.label }), h('strong', {}, a.label),
      h('span', { class: 'small' }, a.role === 'scene' ? 'Illustrative scene' : 'Decoration', ' · accepted ' + fmtDate(a.accepted_at)), a.stand_in ? h('span', { class: 'badge warn' }, 'Stand-in, not for posting') : null,
      a.withdrawn_at ? h('span', { class: 'badge' }, 'No longer used') : h('button', { class: 'btn small', onclick: async () => { if (confirm('Stop using this artwork? Unposted posts with it will need another design.')) { await POST(`/api/artwork/${a.id}/stop`, {}); await viewArtwork(); } } }, 'Stop using it')))) : h('p', { class: 'empty' }, 'None yet.'));
}

// Mark one decorative area and everything that must not be touched. The free cover comes first; nothing is sent from here.
async function viewCleanup(pid) {
  const v = await GET(`/api/deals/${pid}/cleanup`);
  markTab('#/developer');
  const out = h('div', { 'aria-live': 'polite' }), tried = h('div', { 'aria-live': 'polite' });
  const fail = (e) => { out.replaceChildren(errorBox(e)); out.scrollIntoView({ behavior: 'smooth', block: 'center' }); };
  const pair = (a, b, t) => h('div', { class: 'compare' }, h('figure', {}, h('figcaption', {}, 'Original'), h('img', { src: a, alt: 'Original' })), h('figure', {}, h('figcaption', {}, t), h('img', { src: b, alt: t })));
  const head = [backLink('#/deal/' + pid, 'Back to the deal'), h('h1', {}, 'Clean one area')];
  if (v.result) {
    const ticks = Object.entries(v.compared).map(([k, t]) => h('label', { class: 'check-line' }, h('input', { type: 'checkbox', value: k }), h('span', {}, t)));
    const use = async () => {
      try { await POST(`/api/deals/${pid}/cleanup/accept`, { version: v.version, sha256: v.result.sha256, confirmed: ticks.map((t) => t.querySelector('input')).filter((i) => i.checked).map((i) => i.value) }); sessionStorage.setItem('gep_flash', 'The cleaned area is on our advert. Compare the whole advert with the original.'); location.hash = '#/deal/' + pid; }
      catch (e) { fail(e); }
    };
    setView(...head, v.result.stand_in ? h('p', { class: 'notice bad' }, h('strong', {}, 'Stand-in, not made by AI. '), 'For demonstration only. An advert with it can never be approved.') : null,
      h('p', { class: 'lead' }, 'Compare the cleaned area with the original.'), pair(v.result.before, v.result.after, 'Cleaned'), h('details', { class: 'section' }, h('summary', {}, 'Look closer (stronger contrast)'), h('div', { class: 'inner' }, h('img', { src: v.result.strong, alt: 'The cleaned area with stronger contrast', style: { width: '100%' } }))), h('p', { class: 'small' }, 'Everything outside the marked area is exactly the original.'),
      ticks, out, h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: use }, 'Use the cleaned area'), h('a', { class: 'btn', href: '#/deal/' + pid }, 'Do not use it')));
    return;
  }
  if (v.request && !v.request.looked) {
    const tick = h('input', { type: 'checkbox', value: 'private' });
    const ok = async () => {
      try { await POST(`/api/deals/${pid}/cleanup/looked`, { version: v.version, picture: v.request.picture, confirmed: tick.checked ? ['private'] : [] }); await viewCleanup(pid); } catch (e) { fail(e); }
    };
    setView(...head, h('p', { class: 'lead' }, 'Look at this picture. Only this would be sent. Grey parts are hidden.'), h('img', { src: v.request.image, alt: 'The exact picture that would be sent', class: 'request-pic' }),
      h('p', { class: 'small' }, 'Something private on it? Cover it with “Cover or crop part of the flyer”, then come back here.'),
      h('label', { class: 'check-line' }, tick, h('span', {}, v.look.private)), out,
      h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: ok }, 'Nothing private is on it'), h('a', { class: 'btn', href: '#/developer/' + pid }, 'Cover something'), h('a', { class: 'btn', href: '#/deal/' + pid }, 'Finish later')));
    return;
  }
  const names = { area: 'Agent’s details to remove', ...Object.fromEntries(Object.entries(v.protected).map(([k, t]) => [k, 'Keep: ' + t])) };
  const colours = { area: '#d62828', picture: '#1d6fd1', terms: '#1b7f4b', permit: '#7b3fb5' };
  let kind = 'area', from = null, cur = null, area = null; const marks = [], none = new Set();
  const im = new Image(); im.src = `/api/developer/${v.asset_id}/original?w=1400`;
  const canvas = h('canvas', { 'aria-label': 'The flyer. Drag a box over the part named above.' });
  const paint = () => {
    if (!im.naturalWidth) return;
    const W = Math.min(canvas.parentElement.clientWidth || 600, Math.round(innerHeight * 0.7 * im.naturalWidth / im.naturalHeight)); /* the whole flyer is in view */ canvas.width = W; canvas.height = Math.round(W * im.naturalHeight / im.naturalWidth);
    const c = canvas.getContext('2d'); c.drawImage(im, 0, 0, canvas.width, canvas.height); c.lineWidth = 4;
    [area && { ...area, kind: 'area' }, ...marks, cur && { ...cur, kind }].filter(Boolean).forEach((b) => { c.strokeStyle = colours[b.kind]; c.strokeRect(b.x * W, b.y * canvas.height, b.w * W, b.h * canvas.height); });
  };
  const at = (e) => { const r = canvas.getBoundingClientRect(); return { x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) }; };
  const done = async () => {
    if (!cur || cur.w < 0.01 || cur.h < 0.006) { cur = null; paint(); return; }
    if (kind === 'area') {
      area = cur;
      try { const t = await POST(`/api/deals/${pid}/cleanup/try`, { area }); tried.replaceChildren(h('p', { class: t.good ? 'notice ok' : 'notice info' }, h('strong', {}, t.note), t.good ? ' Use the free plain cover: open “Cover or crop part of the flyer”.' : ''), pair(t.before, t.after, 'Free plain cover')); } catch (e) { fail(e); }
    } else { marks.push({ ...cur, kind }); none.delete(kind); }
    cur = null; draw();
  };
  canvas.addEventListener('pointerdown', (e) => { from = at(e); canvas.setPointerCapture(e.pointerId); e.preventDefault(); });
  canvas.addEventListener('pointermove', (e) => { if (!from) return; const p = at(e); cur = { x: Math.min(from.x, p.x), y: Math.min(from.y, p.y), w: Math.abs(p.x - from.x), h: Math.abs(p.y - from.y) }; paint(); });
  canvas.addEventListener('pointerup', () => { from = null; done(); });
  const list = h('div', {});
  const draw = () => {
    list.replaceChildren(...Object.entries(names).map(([k, t]) => {
      const n = k === 'area' ? (area ? 1 : 0) : marks.filter((m) => m.kind === k).length;
      return h('div', { class: 'row mark-row' }, h('button', { type: 'button', class: 'chip', 'aria-pressed': String(kind === k), onclick: () => { kind = k; draw(); } }, h('i', { class: 'dot', style: { background: colours[k] } }), t, n ? ` (${n} marked)` : ''),
        k === 'area' ? null : h('label', { class: 'none-line' }, h('input', { type: 'checkbox', checked: none.has(k) || null, onchange: (e) => { if (e.target.checked) { none.add(k); for (let i = marks.length - 1; i >= 0; i--) if (marks[i].kind === k) marks.splice(i, 1); } else none.delete(k); draw(); } }), ' The flyer has none'));
    }));
    paint();
  };
  const ticks = Object.entries(v.confirm).map(([k, t]) => h('label', { class: 'check-line' }, h('input', { type: 'checkbox', value: k }), h('span', {}, t)));
  const lines = h('textarea', { rows: 3, id: 'clean-lines' });
  const who = h('input', { type: 'text', id: 'clean-by', maxlength: '160' }), day = h('input', { type: 'date', id: 'clean-date', max: todayISO() }), ref = h('input', { type: 'text', id: 'clean-ref', maxlength: '160' });
  const asked = h('div', {}, h('label', { class: 'field' }, 'Type every line written in the marked area', h('span', { class: 'hint' }, 'Only to check it. The app does not keep this.'), lines),
    h('label', { class: 'field' }, 'Who at the developer gave permission?', who), h('label', { class: 'field' }, 'On which day?', day), h('label', { class: 'field' }, 'Where is it written?', h('span', { class: 'hint' }, 'For example: email from the developer'), ref));
  const keep = async () => {
    try {
      await POST(`/api/deals/${pid}/cleanup/plan`, { version: v.version, lines: lines.value, permission: { by: who.value, date: day.value, reference: ref.value }, area, protected: marks, none: [...none], confirmed: ticks.map((t) => t.querySelector('input')).filter((i) => i.checked).map((i) => i.value) });
      sessionStorage.setItem('gep_flash', 'The marks are saved.'); await viewCleanup(pid);
    } catch (e) { fail(e); }
  };
  im.onload = paint;
  setView(...head, v.plan ? h('p', { class: 'notice info' }, h('strong', {}, 'The marks are saved. '), 'AI clean-up is not available: it has not been approved. Until then use the plain cover, or our own advert.') : null, v.note ? h('p', { class: 'notice warn' }, v.note) : null,
    h('p', { class: 'lead' }, 'Usually the free plain cover is enough. This page is for a patterned area where it looks patchy.'),
    h('p', {}, '1. Choose what you are marking. 2. Drag a box on the flyer. Mark everything that must stay.'), list, h('div', { class: 'mark-area' }, canvas), tried,
    asked, ticks, out, h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: keep }, 'Check and save the marks'), h('a', { class: 'btn', href: '#/deal/' + pid }, 'Cancel')));
  draw(); setTimeout(paint, 30);
}

// The permit on the deal's own screen: settled (then one tick after scanning), or the way to settle it.
function permitCard(v, pid, before, failed) {
  const m = v.permit, go = async () => { try { await before(); location.hash = '#/permit/' + pid; } catch (e) { failed(e); } };
  const open = m.hold && m.hold.code !== 'permit_sample';
  const tick = m.choice && !open ? h('label', { class: 'check-line' }, h('input', { type: 'checkbox', id: 'deal-permit', value: 'checked' }), h('span', {}, h('strong', {}, m.choice === 'qr' ? 'I scanned our QR code. ' : 'No QR code is needed. '),
    m.choice === 'qr' ? 'I scanned the code on our advert with a phone. It opened our own permit, for this advert.' : 'I read the written confirmation. It covers this advert.')) : null;
  const el = h('fieldset', { class: 'offer-end permit-card' }, h('legend', {}, 'Advert permit'),
    m.sample ? h('p', { class: 'notice bad' }, h('strong', {}, 'SAMPLE — NOT FOR POSTING. '), 'This demonstration can never be approved.') : null,
    m.choice === 'qr' && m.permit ? h('p', {}, h('strong', {}, permitLine(m.permit))) : m.choice === 'exempt' ? h('p', {}, h('strong', {}, 'QR code not required'), ` (${m.exempt.reference}, ${m.exempt.confirmed_by})`) : null,
    open ? h('p', { class: 'notice warn' }, m.hold.reason) : null, tick,
    m.on ? h('button', { type: 'button', id: 'permit-open', class: open ? 'btn primary' : 'btn small', onclick: go }, m.choice ? 'Change the permit' : 'Add our permit QR code →') : null);
  return el;
}

async function viewPermit(pid) {
  const [v, p] = await Promise.all([GET('/api/deals/' + pid), GET('/api/posts/' + pid)]);
  markTab('#/developer');
  const m = v.permit, back = (p.deal_route === 'direct' ? '#/deal/' : '#/finish/') + pid;
  const head = [backLink(back, 'Back to the deal'), h('h1', {}, 'Advert permit')];
  if (!m || !m.on) { setView(...head, h('div', { class: 'notice info' }, 'Advert permits are switched off at the moment. The deal is kept safely.')); return; }
  if (!v.project || !v.developer) { setView(...head, h('div', { class: 'notice warn' }, 'Add the project and developer names to the deal first.'), h('a', { class: 'btn primary', href: back }, 'Add the names →')); return; }
  const out = h('div', { 'aria-live': 'polite' });
  const say = (text, el) => { out.replaceChildren(h('p', { class: 'notice warn', role: 'alert' }, text)); if (el) el.closest('.field, .check-line, fieldset').before(out); (el || out).scrollIntoView({ behavior: 'smooth', block: 'center' }); if (el && el.focus) el.focus({ preventScroll: true }); };
  const field = (label, hint, attrs) => { const el = h('input', { type: 'text', autocomplete: 'off', ...attrs }); return { el, row: h('label', { class: 'field' }, label, hint ? h('span', { class: 'hint' }, hint) : null, el) }; };
  const tick = (id, bold, text) => { const el = h('input', { type: 'checkbox', id }); return { el, row: h('label', { class: 'check-line' }, el, h('span', {}, h('strong', {}, bold), ' ', text)) }; };
  const yesNo = (name, legend, hint, on, doubt, answers) => {
    const el = h('fieldset', { class: 'offer-end' }, h('legend', {}, legend), (answers || [[true, 'Yes'], [false, 'No']]).concat(doubt ? [['unsure', 'Not sure']] : []).map(([val, t]) => h('label', { class: 'check-line' }, h('input', { type: 'radio', name, value: String(val), onchange: () => on && on(val) }), h('span', {}, t))), hint ? h('p', { class: 'small' }, hint) : null);
    return { el, value: () => { const c = el.querySelector('input:checked'); return !c ? null : c.value === 'true' ? true : c.value === 'false' ? false : c.value; } };
  };
  let compare = () => {};               // shows the four things to compare as soon as they are all there
  const upload = (id, kind, label, hint) => {
    const shown = h('div', { 'aria-live': 'polite' }), r = { id: null };
    r.el = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', id, onchange: async () => {
      if (!r.el.files[0]) return;
      r.id = null; r.address = null; compare(); shown.replaceChildren(h('span', {}, 'Checking…'));
      const fd = new FormData(); fd.append('file', r.el.files[0]);
      try {
        const a = await UPLOAD('/api/permits/files/' + kind, fd); r.id = a.id; r.address = a.address; compare();
        shown.replaceChildren(h('img', { class: 'permit-file', src: `/api/assets/${a.id}/image?w=900`, alt: label }),
          kind !== 'code' ? '' : a.sample ? h('p', { class: 'notice bad' }, 'Sample code. Not for posting.')
            : a.official ? h('p', { class: 'notice ok' }, `The code can be read. It leads to the Dubai Land Department site ${a.site}. The app did not open it.`)
              : h('p', { class: 'notice warn' }, `The code can be read. It leads to ${a.site}. The app does not know this site, so scan the code with a phone and check that our permit opens.`));
      } catch (e) { r.el.value = ''; shown.replaceChildren(errorBox(e)); }
    } });
    r.row = h('label', { class: 'field' }, label, h('span', { class: 'hint' }, hint), r.el, shown);
    return r;
  };
  const covers = (name) => tick(name, 'It covers this advert.', `The permit document is for ${v.project} by ${v.developer}, and it fits the price, payment plan, offer and conditions on this advert.`);
  const extraAsk = (name) => yesNo(name, 'Does this advert offer something extra?', 'Such as a discount, a paid fee or a gift. An ordinary payment plan is not extra.', null, true);
  const samePlace = (name, where, ours) => tick(name, 'Both names mean the same place.', `The advert says “${where}”, the permit says “${ours}”.`);

  // a new permit
  const qr = upload('permit-qr', 'code', 'The permit’s QR code', 'The file or a straight screenshot of the code.');
  const doc = upload('permit-doc', 'document', 'The permit document', 'A screenshot or photo. Private, never posted.');
  const number = field('Permit number', null, { id: 'permit-number', maxlength: 40 });
  const starts = field('Start date', null, { type: 'date', id: 'permit-starts' }), ends = field('End date', null, { type: 'date', id: 'permit-ends' });
  const place = field('Location', 'The community or area, as printed on the permit.', { id: 'permit-location', maxlength: 120 });
  const projectNo = field('Project registration number', null, { id: 'permit-project-no', maxlength: 40 }), escrow = field('Escrow account number', null, { id: 'permit-escrow', maxlength: 40 });
  const plan = h('div', { hidden: true }, h('p', { class: 'small' }, 'Our advert shows these as well. Copy them from the permit.'), projectNo.row, escrow.row);
  const unit = field('Unit number', 'As printed on the permit.', { id: 'permit-unit', maxlength: 12 });
  unit.row.hidden = true;
  const promo = yesNo('permit-promo', 'Is this permit for a promotion?', 'For example a discount, a waived fee or a gift.');
  const off = yesNo('permit-off', 'Is the project still being built (off-plan)?', null, (yes) => { plan.hidden = yes !== true; }, true);
  const scope = yesNo('permit-scope', 'What does the permit cover?', null, (val) => { unit.row.hidden = val !== 'unit'; }, true, [['project', 'The whole project'], ['unit', 'One unit']]);
  const newExtra = extraAsk('permit-extra');
  const newPlace = samePlace('permit-same-place', v.facts.location || 'another name', 'the location typed above');
  newPlace.row.hidden = true;
  const numberChecked = tick('permit-number-checked', 'Both numbers belong to this permit.', 'The number typed above is not in the QR code’s address.');
  const match = tick('permit-match', 'Yes, they all match.', `The permit was issued to Golden Era Properties, not to the developer. The document, the number and the page that opens belong together, and the permit covers this advert for ${v.project} by ${v.developer}.`);
  const compareBox = h('div', { class: 'card permit-compare' });
  const digits = (t) => String(t || '').replace(/\D/g, '');
  const numberElsewhere = () => { const inCode = String(qr.address || '').match(/\d{6,}/g); return !!inCode && !!digits(number.el.value) && !inCode.includes(digits(number.el.value)); };
  compare = () => {
    match.el.checked = false;                                    // a change means comparing again
    const line = (label, text) => h('li', {}, h('strong', {}, label + ': '), text || '…');
    const sc = scope.value();
    numberChecked.row.hidden = !numberElsewhere();
    if (numberChecked.row.hidden) numberChecked.el.checked = false;
    compareBox.replaceChildren(h('h2', {}, 'Now compare them'),
      doc.id ? h('button', { type: 'button', class: 'permit-doc-btn', onclick: () => showBig(`/api/assets/${doc.id}/image?w=1600`, 'Permit document') }, h('img', { src: `/api/assets/${doc.id}/image?w=900`, alt: 'The permit document. Press to make it bigger.' })) : h('p', { class: 'small' }, 'The permit document appears here once you add it.'),
      h('ul', { class: 'permit-facts' }, line('Permit number', number.el.value.trim()), line('The QR code opens', qr.address),
        line('It covers', sc === 'unit' ? `unit ${unit.el.value.trim() || '…'} of ${v.project}` : sc === 'project' ? `the whole of ${v.project}` : ''),
        line('Location', place.el.value.trim()), off.value() === true ? [line('Project registration number', projectNo.el.value.trim()), line('Escrow account', escrow.el.value.trim())] : null, line('Dates', starts.el.value && ends.el.value ? `${fmtDate(starts.el.value)} to ${fmtDate(ends.el.value)}` : '')),
      h('p', {}, 'Scan the QR code with a phone as well. Its page must show the same permit.'),
      numberChecked.row, match.row,
      h('p', { class: 'small' }, 'The app does not check permits with Dubai Land Department. Only this comparison does.'));
  };
  const newForm = h('div', {}, qr.row, doc.row, number.row, h('div', { class: 'grid2' }, starts.row, ends.row), place.row, off.el, plan, scope.el, unit.row, promo.el, newExtra.el, newPlace.row, compareBox);
  [number.el, starts.el, ends.el, place.el, unit.el, projectNo.el, escrow.el].forEach((el) => el.addEventListener('input', () => compare()));
  for (const q of [scope, off]) q.el.addEventListener('change', () => compare());
  compare();

  // a saved one
  const saved = m.suggestions.map((s) => {
    const again = s.known ? null : covers('permit-covers-' + s.id);
    const extra = s.known && typeof s.extra === 'boolean' ? null : extraAsk('permit-extra-' + s.id);
    const same = s.ask_place ? samePlace('permit-place-' + s.id, s.ask_place, s.location) : null;
    const more = h('div', { class: 'inner', hidden: true }, h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn small', onclick: () => showBig(`/api/assets/${s.doc_asset}/image?w=1600`, 'Permit document') }, '🔍 See the permit document')),
      extra ? extra.el : null, same ? same.row : null, again ? again.row : h('p', { class: 'small' }, 'This permit was already confirmed for these details.'),
      h('button', { type: 'button', class: 'btn small danger', onclick: async () => {
        if (!confirm('Stop using this permit? Adverts that use it wait until another permit is added.')) return;
        try { await POST(`/api/permits/${s.id}/stop`); await viewPermit(pid); } catch (e) { out.replaceChildren(errorBox(e)); }
      } }, 'Stop using this permit'));
    return { s, again, extra, same, more };
  });
  const pickSaved = (id) => { saved.forEach((x) => { x.more.hidden = x.s.id !== id; }); newForm.hidden = id !== 'new'; };
  const which = saved.length ? h('fieldset', { class: 'offer-end' }, h('legend', {}, 'Which permit?'), saved.map((x) => [h('label', { class: 'check-line' }, h('input', { type: 'radio', name: 'permit-which', value: x.s.id, onchange: () => pickSaved(x.s.id) }),
    h('span', {}, h('strong', {}, permitLine(x.s)), ` · ${x.s.project} by ${x.s.developer}`, x.s.scope === 'unit' ? ` · unit ${x.s.unit}` : '', x.s.promotion ? ' · promotion' : '')), x.more]),
  h('label', { class: 'check-line' }, h('input', { type: 'radio', name: 'permit-which', value: 'new', onchange: () => pickSaved('new') }), h('span', {}, 'Add a new permit'))) : null;
  if (saved.length) newForm.hidden = true;
  const qrPart = h('div', {}, m.promotion ? h('p', { class: 'notice info' }, 'This advert shows a promotion, so its permit must be for a promotion.') : null, which, newForm);

  // none required
  const letter = upload('exempt-doc', 'document', 'The written confirmation', 'From DLD or RERA, as a screenshot or photo. Private, never posted.');
  const ref = field('Its reference', 'The case, letter or email reference.', { id: 'exempt-ref', maxlength: 120 }), who = field('Who confirmed it', 'The office or person at DLD or RERA.', { id: 'exempt-who', maxlength: 120 });
  const until = field('Last day (only if one is stated)', null, { type: 'date', id: 'exempt-ends' });
  const exNumber = field('Permit number', 'Still shown on the advert.', { id: 'exempt-number', maxlength: 40 });
  const noNumber = tick('exempt-no-number', 'No number either.', 'The confirmation says that no permit number is needed.');
  noNumber.el.addEventListener('change', () => { exNumber.row.hidden = noNumber.el.checked; });
  const exCovers = tick('exempt-covers', 'It covers this advert.', 'I read the written confirmation. It is for this very advert.');
  const waits = h('p', { class: 'notice info', hidden: true }, 'You can save this, but the advert will wait: we do not know yet what an off-plan advert without a QR code must still show.');
  const exOff = yesNo('exempt-off', 'Is the project still being built (off-plan)?', null, (yes) => { waits.hidden = yes !== true; }, true), exExtra = extraAsk('exempt-extra');
  const exempt = h('div', { hidden: true }, h('p', { class: 'notice info' }, 'Only with a written confirmation. A flyer without a QR code does not mean that none is needed.'), letter.row, ref.row, who.row, until.row, exNumber.row, noNumber.row, exOff.el, waits, exExtra.el, exCovers.row);
  const unsure = h('p', { class: 'notice info', hidden: true }, 'The deal is kept under “To finish”. It cannot be approved until this is settled.');
  const show = (c) => { qrPart.hidden = c !== 'qr'; exempt.hidden = c !== 'exempt'; unsure.hidden = c !== 'unsure'; done.textContent = c === 'unsure' ? 'Finish later' : 'Save the permit'; out.replaceChildren(); };
  const choice = h('fieldset', { class: 'offer-end' }, h('legend', {}, 'Choose one'), [['qr', 'Add our QR code'], ['exempt', 'QR code not required'], ['unsure', 'Not sure — finish later']].map(([id, t]) =>
    h('label', { class: 'check-line' }, h('input', { type: 'radio', name: 'permit-choice', value: id, checked: id === 'qr' || null, onchange: () => show(id) }), h('span', {}, t))));
  // every question needs an answer; "Not sure" is an answer too, and then the deal waits
  const unanswered = (list) => {
    for (const q of list.filter(Boolean)) {
      const a = q.value(), name = q.el.querySelector('legend').textContent;
      if (a === null) { say('Please answer: ' + name, q.el.querySelector('input')); return true; }
      if (a === 'unsure') { say(`“${name}” is still open, so the permit cannot be saved yet. Look at the permit or ask, or choose “Not sure — finish later” at the top.`, q.el.querySelector('input:checked')); return true; }
    }
    return false;
  };
  const done = h('button', { type: 'button', class: 'btn primary big-btn', onclick: async () => {
    const c = choice.querySelector('input:checked').value, send = { version: v.version, choice: c };
    if (c === 'qr') {
      const w = which ? (which.querySelector('input[name=permit-which]:checked') || {}).value : 'new';
      if (!w) { say('Choose which permit to use.', which.querySelector('input')); return; }
      const x = saved.find((y) => y.s.id === w);
      if (x) {
        if (unanswered([x.extra])) return;
        if (x.same && !x.same.el.checked) { say('Check whether both names mean the same place, then tick it.', x.same.el); return; }
        if (x.again && !x.again.el.checked) { say('Compare the permit document with this advert, then tick that it covers it.', x.again.el); return; }
        Object.assign(send, { permit_id: w, covers: true, same_place: !!x.same }, x.extra ? { extra: x.extra.value() } : {});
      } else {
        for (const [f, t] of [[qr, 'Add the permit’s QR code.'], [doc, 'Add a picture of the permit document.']]) if (!f.id) { say(t, f.el); return; }
        for (const [f, t] of [[number, 'Type the permit number.'], [starts, 'Enter the start date.'], [ends, 'Enter the end date.'], [place, 'Type the location printed on the permit.']]) if (!f.el.value.trim()) { say(t, f.el); return; }
        if (unanswered([off, scope, promo, newExtra])) return;
        if (scope.value() === 'unit' && !unit.el.value.trim()) { say('Type the unit number.', unit.el); return; }
        if (!numberChecked.row.hidden && !numberChecked.el.checked) { say('The number is not in the QR code’s address. Check it, or tick that both belong to this permit.', numberChecked.el); return; }
        if (!match.el.checked) { say('Compare the document, the number and the page that opens, then tick that they match. Not sure? Choose “Not sure — finish later” at the top.', match.el); return; }
        Object.assign(send, { covers: true, extra: newExtra.value(), same_place: newPlace.el.checked, new: { qr_asset: qr.id, doc_asset: doc.id, number: number.el.value, starts: starts.el.value, ends: ends.el.value, promotion: promo.value(), off_plan: off.value(),
          location: place.el.value, project_no: projectNo.el.value, escrow_no: escrow.el.value, scope: scope.value(), unit: unit.el.value, number_checked: numberChecked.el.checked, ours: true, compared: true } });
      }
    } else if (c === 'exempt') {
      if (!letter.id) { say('Add the written confirmation. Without it, add the QR code or finish later.', letter.el); return; }
      if (unanswered([exOff, exExtra])) return;
      Object.assign(send, { off_plan: exOff.value(), extra: exExtra.value(), doc_asset: letter.id, reference: ref.el.value, confirmed_by: who.el.value, ends: until.el.value || null, number: exNumber.el.value, no_number: noNumber.el.checked, covers: exCovers.el.checked });
    }
    done.disabled = true;
    try {
      await POST(`/api/deals/${pid}/permit`, send);
      if (c === 'unsure') { toast('Saved. It waits under “To finish”.', 4000); location.hash = '#/developer'; return; }
      sessionStorage.setItem('gep_flash', c === 'exempt' ? 'The confirmation is saved.' : 'The permit is on our advert. Now scan it and finish the checks.'); location.hash = back;
    } catch (e) { done.disabled = false; if (e.status === 409) { await viewPermit(pid); toast(e.message, 5000); return; }
      if (/mean the same place, confirm it/.test(e.message)) { newPlace.row.hidden = false; newPlace.row.querySelector('span').replaceChildren(h('strong', {}, 'Both names mean the same place.')); say(e.message, newPlace.el); return; }
      done.parentElement.before(out); out.replaceChildren(errorBox(e)); out.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  } }, 'Save the permit');
  setView(...head, h('p', { class: 'lead' }, `${v.project} by ${v.developer}`),
    m.sample ? h('div', { class: 'notice bad' }, h('strong', {}, 'SAMPLE — NOT FOR POSTING. '), 'This is a demonstration. Use only the sample code.') : null,
    m.hold && m.choice ? h('div', { class: 'notice warn', role: 'status' }, m.hold.reason) : null,
    choice, qrPart, exempt, unsure, out, h('div', { class: 'review-actions' }, done, h('a', { class: 'btn', href: back }, 'Cancel')));
}

// ----------------------------------------------------------------- week
async function viewWeek(startArg) {
  let start = sessionStorage.getItem('gep_week') || null;
  const wrap = h('div');
  const load = async () => {
    const d = await GET('/api/calendar' + (start ? '?start=' + start : ''));
    start = d.start;
    const grid = h('div', { class: 'week' });
    for (const day of d.days) {
      const add = h('select', { 'aria-label': 'Add a draft to ' + day.weekday }, h('option', { value: '' }, '+ Add a draft…'), d.unplanned.map((p) => h('option', { value: p.id }, p.title || 'Untitled')));
      add.onchange = async () => { if (!add.value) return; await PUT('/api/posts/' + add.value, { planned_date: day.date }); load(); };
      grid.appendChild(h('section', { class: 'day' + (day.date === todayISO() ? ' today' : '') },
        h('h3', {}, `${day.weekday} ${day.label}`), h('div', { class: 'hint' }, 'Idea: ', day.idea),
        day.posts.map((p) => {
          const move = h('input', { type: 'date', value: p.planned_date || day.date, 'aria-label': 'Move to another day' });
          move.onchange = async () => { await PUT('/api/posts/' + p.id, { planned_date: move.value || null }); load(); };
          const label = p.status === 'posted' ? ['posted', 'Posted ✓'] : (p.status === 'ready' ? ['planned', 'Planned (checked)'] : ['draft', 'Draft – planned']);
          return h('div', { class: 'day-item' },
            h('a', { href: '#/post/' + p.id }, h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v || p.version}`, alt: '' })),
            h('span', { class: 'badge ' + label[0] }, label[1]), h('strong', {}, p.title || 'Untitled'),
            p.status !== 'posted' ? h('label', { class: 'small' }, 'Move to', move) : null,
            p.status !== 'posted' ? h('button', { class: 'btn small', onclick: async () => { await PUT('/api/posts/' + p.id, { planned_date: null }); load(); } }, 'Remove from this day') : null);
        }),
        d.unplanned.length ? add : null));
    }
    const shift = (n) => { const x = new Date(start); x.setDate(x.getDate() + n); start = x.toISOString().slice(0, 10); sessionStorage.setItem('gep_week', start); load(); };
    wrap.replaceChildren(
      h('div', { class: 'row' }, h('button', { class: 'btn small', onclick: () => shift(-7) }, '← Previous week'),
        h('button', { class: 'btn small', onclick: () => { start = null; sessionStorage.removeItem('gep_week'); load(); } }, 'This week'),
        h('button', { class: 'btn small', onclick: () => shift(7) }, 'Next week →')),
      h('div', { class: 'week-plan', role: 'status' }, h('strong', {}, `This week: ${d.plan.slots.filter((s) => s.done).length} of 3 `),
        d.plan.slots.map((s) => h('span', { class: 'badge ' + (s.done ? 'posted' : 'draft') }, (s.done ? '✓ ' : '◻ ') + `${s.day}: ${s.label}`))),
      h('p', { class: 'small' }, d.note), grid);
  };
  setView(backLink('#/posts', 'Saved posts'), h('h1', {}, 'My week'),
    h('p', { class: 'lead' }, 'Optional: plan which saved drafts you might post on which day. “Planned” is only a reminder; the app never posts for you.'), wrap);
  await load();
}

// --------------------------------------------------------------- replies
async function viewReplies() {
  const d = await GET('/api/replies');
  const list = h('div');
  const draw = (replies) => {
    list.replaceChildren(...replies.map((r) => {
      const ta = h('textarea', { rows: 12, 'aria-label': r.title }); ta.value = r.body;
      return h('section', { class: 'card', style: { marginBottom: '16px' } },
        h('h2', {}, r.title, r.edited ? h('span', { class: 'small' }, ' (your version)') : null), ta,
        h('div', { class: 'row', style: { marginTop: '10px' } },
          h('button', { class: 'btn primary', onclick: () => copyText(ta.value, 'Reply copied') }, '📋 Copy'),
          h('button', { class: 'btn', onclick: async () => { const x = await PUT('/api/replies/' + r.id, { body: ta.value }); toast('Saved ✓'); draw(x.replies); } }, 'Save my changes'),
          r.edited ? h('button', { class: 'btn small', onclick: async () => { if (confirm('Go back to the original wording?')) { const x = await DEL('/api/replies/' + r.id); draw(x.replies); } } }, 'Reset to original') : null));
    }));
  };
  setView(backLink('#/family', 'Family tools'), h('h1', {}, 'Reply templates'),
    h('p', { class: 'lead' }, 'Copy a reply, paste it into WhatsApp, Instagram or email, replace the [words in brackets], and send it yourself.'),
    h('div', { class: 'notice info' }, 'The app does not read or send messages and does not store customer details. Never promise prices or availability before checking.'),
    list);
  draw(d.replies);
}

// --------------------------------------------------------------- news link
async function viewNews() {
  const url = h('input', { type: 'url', placeholder: 'https://…', inputmode: 'url' });
  const out = h('div', { 'aria-live': 'polite' });
  const manual = h('div');
  const useIdea = async (idea) => {
    const p = await POST('/api/posts', { kind: 'news', title: idea.title, category: 'news', news_id: idea.news_id, composition: idea.composition, caption: idea.caption, hashtags: idea.hashtags, source: idea.source, review: idea.review });
    location.hash = '#/edit/' + p.id;
  };
  const showManual = (prefill = {}) => {
    const t = h('input', { type: 'text', value: prefill.title || '' }), pub = h('input', { type: 'text', value: prefill.publisher || '' }), dt = h('input', { type: 'date', max: todayISO() });
    manual.replaceChildren(h('div', { class: 'card' }, h('h2', {}, 'Type the details yourself'),
      h('label', { class: 'field' }, 'Headline (as written in the article)', t), h('label', { class: 'field' }, 'Publisher', pub),
      h('label', { class: 'field' }, 'Date published', dt),
      h('button', { class: 'btn primary', onclick: async () => {
        try { const r = await POST('/api/news/link', { url: url.value, title: t.value, publisher: pub.value, published: dt.value || null }); await useIdea(r.idea); }
        catch (e) { manual.appendChild(errorBox(e)); }
      } }, 'Make a draft')));
  };
  const go = async () => {
    out.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner', style: { width: '28px', height: '28px', borderWidth: '4px', margin: 0 } }), ' Reading the headline and date…'));
    try {
      const r = await POST('/api/news/link', { url: url.value });
      if (!r.ok) { out.replaceChildren(h('div', { class: 'notice warn' }, r.message)); showManual(r.prefill || {}); return; }
      const it = r.item;
      out.replaceChildren(h('div', { class: 'card' },
        h('h2', {}, it.title), h('p', {}, it.publisher, ' · ', it.published_at ? 'Published ' + fmtDate(it.published_at) : 'Date unknown'),
        r.date_note ? h('div', { class: 'notice warn' }, r.date_note) : null,
        (it.meta && it.meta.date_how) ? h('p', { class: 'small' }, 'Date found from: ', it.meta.date_how) : null,
        h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: () => useIdea(r.idea) }, 'Make a poster from this'),
          h('button', { class: 'btn', onclick: async () => { const x = await POST(`/api/news/${it.id}/derive`); toast(`${x.posts.length} drafts saved ✓`); location.hash = '#/posts'; } }, 'Make 3 different posts'),
          h('button', { class: 'btn small', onclick: () => showManual({ title: it.title, publisher: it.publisher }) }, 'Fix the details'))));
    } catch (e) { out.replaceChildren(errorBox(e)); showManual(); }
  };
  const items = await GET('/api/news/items?include_old=false');
  setView(backLink('#/family', 'Family tools'), h('h1', {}, 'Paste a news link'),
    h('p', { class: 'lead' }, 'Found a useful article (for example on the Dubai Land Department website)? Paste its address. The app reads only the headline, publisher and date.'),
    h('div', { class: 'card' }, h('label', { class: 'field' }, 'Article address', url), h('button', { class: 'btn primary', onclick: go }, 'Read headline and date')),
    out, manual,
    h('h2', {}, 'Recent stories the app has found'),
    items.items.length ? h('ul', {}, items.items.map((it) => h('li', { style: { marginBottom: '10px' } },
      h('strong', {}, it.title), h('div', { class: 'small' }, `${it.publisher} · ${it.published_display} · `, h('a', { href: it.url, target: '_blank', rel: 'noopener' }, 'open')),
      h('button', { class: 'btn small', onclick: async () => { const x = await POST(`/api/news/${it.id}/derive`); toast(`${x.posts.length} drafts saved ✓`); location.hash = '#/posts'; } }, 'Make 3 different posts')))) : h('p', { class: 'small' }, 'None yet. Press “What should I post today?” to check the news.'));
}

// ---------------------------------------------------------------- settings
// Away mode: the phone keeps working while the laptop is off (static/phone/away.js).
function awaySection(st, net) {
  const NET = window.GEP_NET || {};
  const inner = h('div', { class: 'inner' });
  const box = h('details', { class: 'section', open: NET.mode === 'away' }, h('summary', {}, '📴 Use the phone when the laptop is off'), inner);
  if (st.is_laptop) {
    const ts = net && net.tailscale_url;
    inner.append(
      h('p', {}, 'The phone can keep a copy of the app and your posts, so it still works when this laptop is off. When the laptop is back on, the phone sends what it made, and the laptop keeps everything: nothing is overwritten.'),
      ts ? h('div', {},
        h('p', {}, 'On the phone, open this secure address (the Tailscale app must be on, on both devices), enter the PIN, then add it to the home screen:'),
        net.tailscale_qr ? h('img', { class: 'qr', src: net.tailscale_qr, alt: 'QR code with the secure address' }) : null,
        h('p', {}, h('strong', {}, ts)),
        h('p', { class: 'small' }, 'If that address does not open, run “Turn on phone away mode.bat” once on this laptop (see the README).'))
        : h('div', { class: 'notice info' }, 'Set up the free Tailscale app first (once): see “Phone away mode” in the README. Then this box shows the secure address for the phone.'));
    return box;
  }
  if (!NET.supported) {
    inner.append(h('p', {}, 'This phone is using the home Wi‑Fi address, which only works while the laptop is on. To keep working when the laptop is off, open the app with the secure Tailscale address shown in Settings on the laptop (ask whoever set up the app), then add it to the home screen.'));
    return box;
  }
  const status = h('p', {}, NET.ready
    ? ['✅ This phone is ready. Last brought in step with the laptop: ', h('strong', {}, NET.lastSync ? fmtDateTime(NET.lastSync) : '—'), '.']
    : '⏳ This phone has not taken its copy yet. Tap the button below while the laptop is on.');
  const btn = h('button', { class: 'btn primary', onclick: async () => {
    btn.disabled = true; btn.textContent = 'Working… (the first time can take a minute)';
    const r = await NET.syncNow();
    toast(r.ok ? (r.message || 'This phone is ready ✓') : r.message, 7000);
    viewSettings();
  } }, NET.ready ? 'Bring in step now' : 'Get this phone ready now');
  inner.append(status,
    h('ul', { class: 'small' },
      h('li', {}, 'When the laptop is off, the app opens on this phone by itself and you can make, change and download posters.'),
      h('li', {}, 'News cannot be checked while the laptop is off; ideas use the news saved last time and evergreen topics. AI pictures and short videos also need the laptop.'),
      h('li', {}, 'When the laptop is on again, open the app: your phone changes are sent automatically. If a post was changed in both places, both versions are kept.'),
      h('li', {}, 'Use the app from the home‑screen icon, so the phone keeps its copy safe.')),
    btn);
  return box;
}

async function viewSettings() {
  const st = await loadStatus();
  const s = st.settings;
  const local = st.is_laptop;
  const f = {};
  const inp = (k, label, type = 'text', hint) => { f[k] = h('input', { type, value: s[k] ?? '' }); return h('label', { class: 'field' }, label, hint ? h('span', { class: 'hint' }, hint) : null, f[k]); };
  const ta = (k, label, hint) => { f[k] = h('textarea', { rows: 3 }); f[k].value = s[k] || ''; return h('label', { class: 'field' }, label, h('span', { class: 'hint' }, hint), f[k]); };
  const saveCompany = async () => { const v = {}; for (const k of Object.keys(f)) v[k] = f[k].value; await PUT('/api/settings', v); await loadStatus(); toast('Saved ✓'); };
  const logoImg = h('img', { src: '/api/logo.png?' + Date.now(), alt: 'Current logo', style: { maxWidth: '140px', background: '#0E1B33', padding: '10px', borderRadius: '10px' }, onerror: (e) => { e.target.replaceWith(h('p', {}, 'Placeholder in use (no logo).')); } });
  const logoFile = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  logoFile.onchange = async () => { const fd = new FormData(); fd.append('file', logoFile.files[0]); try { const r = await UPLOAD('/api/logo', fd); toast(r.warning || 'Logo saved ✓', r.warning ? 6000 : 2500); viewSettings(); } catch (e) { toast(e.message, 5000); } };

  const sections = [
    h('details', { class: 'section', open: true }, h('summary', {}, '🏢 Company details on posters'),
      h('div', { class: 'inner' }, inp('phone', 'Phone', 'tel'), inp('email', 'Email', 'email'), inp('website', 'Website'),
        inp('wordmark_1', 'Name line 1', 'text', 'Shown next to the logo'), inp('wordmark_2', 'Name line 2'), inp('wordmark_3', 'City line'),
        inp('company_name', 'Full company name', 'text', `Property adverts always show ${S.status.legal_name}, whatever is typed here.`),
        h('button', { class: 'btn primary', onclick: saveCompany }, 'Save company details'))),
    brandSection(s),
    h('details', { class: 'section' }, h('summary', {}, '🦅 Logo'),
      h('div', { class: 'inner' }, logoImg,
        h('p', { class: 'small' }, st.logo.uploaded ? 'Your uploaded logo is used.' : (st.logo.present ? 'The Golden Era crest supplied with the app is used (512 px). Upload a larger transparent PNG for the sharpest result.' : 'A clearly marked placeholder is shown until you upload the logo.')),
        h('label', { class: 'field' }, 'Upload logo (transparent PNG is best)', logoFile),
        h('div', { class: 'row' },
          h('button', { class: 'btn small', onclick: async () => { await DEL('/api/logo'); toast('Using the supplied crest'); viewSettings(); } }, 'Use the supplied crest'),
          h('button', { class: 'btn small', onclick: async () => { await DEL('/api/logo?placeholder=true'); toast('Placeholder on'); viewSettings(); } }, 'Use a placeholder')))),
    h('details', { class: 'section' }, h('summary', {}, '👥 Our customers (helps you choose topics)'),
      h('div', { class: 'inner' },
        h('p', { class: 'small' }, 'Optional notes for yourself. Use real enquiries, not guesses. Do not store customer names or numbers.'),
        ta('audience_notes', 'Who usually contacts us?', 'e.g. families renting in Dubai, overseas investors from …'),
        ta('customer_questions', 'Common questions we get', 'One per line – good ideas for future posts'),
        ta('preferred_areas', 'Areas, price ranges and projects we focus on', ''),
        h('button', { class: 'btn', onclick: saveCompany }, 'Save notes'))),
  ];
  if (!local) sections.splice(1, 0, awaySection(st));
  if (local) {
    const net = await GET('/api/admin/network');
    sections.splice(1, 0, h('details', { class: 'section', open: true }, h('summary', {}, '📱 Connect phone'),
      h('div', { class: 'inner' },
        h('ol', {},
          h('li', {}, 'Make sure the phone is on the ', h('strong', {}, 'same Wi‑Fi'), ' as this laptop (not mobile data).'),
          h('li', {}, 'Open the phone camera and point it at this code, or type the address into the phone’s browser.'),
          h('li', {}, 'Type this PIN on the phone: ', h('strong', { style: { fontSize: '1.6rem', letterSpacing: '.2em' } }, net.pin))),
        net.qr ? h('img', { class: 'qr', src: net.qr, alt: 'QR code with the laptop address' }) : h('div', { class: 'notice warn' }, 'This laptop does not seem to be on a network right now.'),
        h('p', {}, 'Address: ', net.urls.map((u) => h('strong', { style: { marginRight: '12px' } }, u))),
        h('details', {}, h('summary', {}, 'Phone won’t connect?'),
          h('ul', {},
            h('li', {}, 'Keep the laptop awake and this app running (the black window stays open).'),
            h('li', {}, 'If the phone is on mobile data (4G/5G), switch it to the home Wi‑Fi.'),
            h('li', {}, 'Guest or hotel Wi‑Fi often blocks devices from seeing each other. Use the main home Wi‑Fi, or use the laptop directly.'),
            h('li', {}, 'The first time the app started, Windows may have asked about the firewall. Allow it on ', h('strong', {}, 'Private networks'), ' only. To fix it later, run “allow-phone-access.bat” as administrator (see README).'),
            h('li', {}, 'A phone hotspot can work if both devices join it, but some phones block this.'))),
        h('button', { class: 'btn small', onclick: async () => { if (confirm('Make a new PIN? Connected phones will need to enter the new PIN.')) { await POST('/api/admin/pin/reset'); viewSettings(); } } }, 'Make a new PIN'),
        h('h3', {}, 'Add to the phone’s home screen'),
        h('p', { class: 'small' }, 'iPhone (Safari): tap the Share button, then “Add to Home Screen”. Android (Chrome): tap ⋮, then “Add to Home screen”.'))));
    sections.splice(2, 0, awaySection(st, net));
    sections.push(await newsSettings(), await aiSettings(st), backupSection(net));
  } else {
    sections.push(h('div', { class: 'notice info' }, 'Some settings (phone connection, news sources, AI pictures, backups) can only be changed on the laptop.'));
  }
  sections.push(await insightsSection(), h('a', { class: 'btn', href: '#/help', style: { marginTop: '12px' } }, '❓ How to use this app'));
  setView(backLink('#/more', 'Help & settings'), h('h1', {}, 'Settings'), ...sections);
}

async function newsSettings() {
  const d = await GET('/api/news/status');
  const rows = d.sources.map((src) => {
    const cb = h('input', { type: 'checkbox', disabled: !src.available || null }); cb.checked = !!src.enabled;
    cb.onchange = async () => { await PUT('/api/admin/news/sources', { [src.id]: cb.checked }); toast('Saved ✓'); };
    const lr = src.last_result;
    return h('tr', {}, h('td', {}, cb), h('td', {}, h('strong', {}, src.name), h('div', { class: 'small' }, src.note)),
      h('td', { class: 'small' }, !src.available ? 'Not usable' : (lr ? (lr.ok ? 'Last check OK' : 'Last check failed: ' + lr.error) : 'Not checked yet'), src.last_ok ? h('div', {}, 'Last success: ' + fmtDateTime(src.last_ok)) : null));
  });
  const days = h('input', { type: 'number', min: '1', max: '60', value: String(d.fresh_days) });
  days.onchange = async () => { await PUT('/api/settings', { news_fresh_days: parseInt(days.value, 10) }); toast('Saved ✓'); };
  return h('details', { class: 'section' }, h('summary', {}, '📰 News sources'),
    h('div', { class: 'inner' },
      h('p', { class: 'small' }, 'Each time you press “What should I post today?”, the app checks the ticked sources first. It reads only headlines, dates, links and the short summary in each publisher’s public feed.'),
      h('table', { class: 'simple' }, h('tbody', {}, rows)),
      h('label', { class: 'field' }, 'Count a story as “current news” for this many days', days),
      h('p', { class: 'small' }, 'Ranking is a simple starting rule: relevance to Dubai property + how recent + source type + not shown before. It is not proof of what gets more enquiries. Negative news is not hidden.')));
}

async function aiSettings(st) {
  const ai = await GET('/api/ai/status');
  const acct = h('input', { type: 'text', autocomplete: 'off', placeholder: 'Cloudflare Account ID' });
  const tok = h('input', { type: 'password', autocomplete: 'off', placeholder: 'API token (Workers AI permission only)' });
  const out = h('div', { 'aria-live': 'polite' });
  const cap = h('input', { type: 'number', min: '0', max: '50', value: String(ai.daily_cap) });
  const per = h('input', { type: 'number', min: '1', max: '4', value: String(ai.max_per_action) });
  return h('details', { class: 'section' }, h('summary', {}, '✨ AI backgrounds (optional, Cloudflare free plan)'),
    h('div', { class: 'inner' },
      h('p', {}, 'Status: ', h('strong', {}, ai.enabled ? `Set up (account ${ai.secret.account_hint})` : 'Not set up'), ai.enabled ? ` · used today: ${ai.used_today} of ${ai.daily_cap}` : ''),
      h('p', { class: 'small' }, 'For a family helper. Everything works without this. Uses Cloudflare Workers AI (', ai.model, ') on the Workers Free plan; never add a payment card or upgrade. The token is kept in this Windows user’s private folder, never in backups, and is never sent to phones. Anyone who can log into this Windows account could read it, so give it only Workers AI permission. See README → “Optional AI backgrounds”.'),
      ai.enabled ? null : [h('label', { class: 'field' }, 'Account ID', acct), h('label', { class: 'field' }, 'API token', tok),
        h('button', { class: 'btn', onclick: async () => { try { await POST('/api/admin/cloudflare', { account_id: acct.value, api_token: tok.value }); tok.value = ''; toast('Saved ✓'); viewSettings(); } catch (e) { out.replaceChildren(errorBox(e)); } } }, 'Save')],
      ai.enabled ? h('div', { class: 'row' },
        h('button', { class: 'btn', onclick: async () => {
          out.replaceChildren(h('p', {}, 'Testing… (uses 1 picture from today’s allowance)'));
          const r = await POST('/api/admin/cloudflare/test');
          out.replaceChildren(r.error ? h('div', { class: 'notice warn' }, r.error.message) : h('div', {}, h('div', { class: 'notice ok' }, 'It works ✓'), h('img', { src: `/api/assets/${r.assets[0].id}/image?w=300`, alt: 'Test picture' })));
        } }, 'Test (makes 1 picture)'),
        h('button', { class: 'btn danger', onclick: async () => { if (confirm('Remove the Cloudflare token from this laptop? (Also revoke it in the Cloudflare dashboard.)')) { await DEL('/api/admin/cloudflare'); viewSettings(); } } }, 'Remove token')) : null,
      out,
      h('label', { class: 'field' }, 'Most AI pictures per day (app limit)', cap),
      h('label', { class: 'field' }, 'Most pictures per button press', per),
      h('button', { class: 'btn small', onclick: async () => { await PUT('/api/settings', { ai_daily_cap: parseInt(cap.value, 10), ai_max_per_action: parseInt(per.value, 10) }); toast('Saved ✓'); } }, 'Save limits'),
      h('p', { class: 'small' }, 'This limit is an extra safety net in the app; it is not a guarantee about Cloudflare’s own billing.')));
}

function backupSection(net) {
  return h('details', { class: 'section' }, h('summary', {}, '💾 Backup'),
    h('div', { class: 'inner' },
      h('p', {}, 'Download one file with all saved posts, pictures and settings. Keep it on a USB stick or cloud drive.'),
      h('p', { class: 'small' }, 'The app also makes an automatic backup once a day on this laptop (the last 14 are kept in the “backups” folder). That helps after a mistake, but not if the laptop is lost – so download one now and then.'),
      h('a', { class: 'btn primary', href: '/api/admin/backup', download: '' }, '⬇ Download backup'),
      h('p', { class: 'small' }, 'Saved files live in: ', net.data_dir, '. To restore, see README → “Backup and restore”. The optional Cloudflare token is not in backups.')));
}

async function insightsSection() {
  const [d, en] = await Promise.all([GET('/api/insights'), GET('/api/enquiries')]);
  const es = en.summary;
  const pillarRows = Object.keys(es.labels.pillars).map((k) => h('tr', {}, h('td', {}, es.labels.pillars[k]),
    h('td', {}, es.posts_by_pillar[k] || 0), h('td', {}, es.by_pillar[k] || 0)));
  const enquiryTable = es.total ? h('div', {},
    h('h3', {}, `Enquiries you noted: ${es.total}`),
    h('table', { class: 'simple' }, h('thead', {}, h('tr', {}, h('th', {}, 'Kind of post'), h('th', {}, 'Posts posted'), h('th', {}, 'Enquiries'))),
      h('tbody', {}, pillarRows)),
    h('p', { class: 'small' }, `Swipe posts: ${es.by_format.swipe || 0} · single pictures: ${es.by_format.single || 0} · post not known: ${es.unknown_post}`))
    : h('p', { class: 'small' }, 'When someone gets in touch, press “📞 Someone got in touch” on the home screen. It takes three taps.');
  const rows = Object.entries(d.by_category);
  return h('details', { class: 'section' }, h('summary', {}, '📈 What seems to be working'),
    h('div', { class: 'inner' },
      rows.length ? h('table', { class: 'simple' }, h('thead', {}, h('tr', {}, h('th', {}, 'Topic type'), h('th', {}, 'Posted'), h('th', {}, 'With numbers'), h('th', {}, 'Avg. enquiries'), h('th', {}, 'Avg. reach'))),
        h('tbody', {}, rows.map(([c, b]) => h('tr', {}, h('td', {}, (S.meta.categories[c] || c)), h('td', {}, b.posts), h('td', {}, b.with_numbers), h('td', {}, b.avg_enquiries ?? '—'), h('td', {}, b.avg_reach ?? '—')))))
        : h('p', {}, 'Nothing yet. Mark posts as posted and (optionally) add numbers in the post log.'),
      enquiryTable,
      h('p', { class: 'small' }, d.caution)));
}

// --------------------------------------------- "a property we have" (one question per screen)
async function viewProperty(id) {
  const meta = await GET('/api/listings');
  if (id) return propertyIdeas(id, meta);
  const li = { photo_ids: [], purpose: null, area: '', property_type: '', bedrooms: '', size_sqft: '', features: '', price: '', permit: '', permit_qr_id: null };
  const body = h('div', { class: 'prop-step' });
  const STEPS = 7;
  const head = (n, q) => [h('p', { class: 'prop-progress' }, `Step ${n} of ${STEPS}`), h('h2', {}, q)];
  const nav = (n, ok, skip) => h('div', { class: 'row' },
    n > 1 ? h('button', { class: 'btn', onclick: () => step(n - 1) }, '← Back') : null,
    skip ? h('button', { class: 'btn', onclick: () => step(n + 1) }, 'Skip') : null,
    h('button', { class: 'btn primary', onclick: () => { const m = ok ? ok() : null; if (m) toast(m, 4000); else step(n + 1); } }, 'Next →'));
  const choices = (list, cur, set, n) => h('div', { class: 'choice-grid' }, list.map(([k, v]) =>
    h('button', { class: 'btn big' + (cur === k ? ' on' : ''), onclick: () => { set(k); step(n + 1); } }, v)));
  const upload = async (file, kind) => {
    const fd = new FormData(); fd.append('file', file); fd.append('kind', kind); fd.append('permission', 'true');
    fd.append('source', kind === 'qr' ? 'Permit QR uploaded by user' : 'Our own property photo');
    return UPLOAD('/api/assets', fd);
  };
  const step = async (n) => {
    if (n === 1) {
      const grid = h('div', { class: 'prop-photos' });
      const draw = () => grid.replaceChildren(...li.photo_ids.map((pid, i) => h('div', {},
        h('img', { src: `/api/assets/${pid}/image?w=200`, alt: 'Photo ' + (i + 1) }),
        h('button', { class: 'btn small', onclick: () => { li.photo_ids.splice(i, 1); draw(); } }, 'Remove'))));
      const file = h('input', { type: 'file', accept: 'image/*', multiple: true, 'aria-label': 'Choose photos' });
      const status = h('p', { class: 'small', 'aria-live': 'polite' });
      file.onchange = async () => {
        for (const f of file.files) {
          if (li.photo_ids.length >= 10) break;
          status.textContent = 'Adding photos…';
          try { const a = await upload(f, 'background'); li.photo_ids.push(a.id); draw(); } catch (e) { toast(e.message, 5000); }
        }
        status.textContent = ''; file.value = '';
      };
      draw();
      body.replaceChildren(...head(1, 'Add photos of the property'),
        h('p', {}, 'Your own photos, taken in daylight with the lights on. The first photo is the main one. Up to 10.'),
        h('label', { class: 'btn big gold' }, '📷 Choose photos', file), status, grid,
        nav(1, () => li.photo_ids.length ? null : 'Please add at least one photo.'));
    } else if (n === 2) {
      body.replaceChildren(...head(2, 'Is it for sale or for rent?'),
        choices(Object.entries(meta.purposes), li.purpose, (k) => { li.purpose = k; }, 2), nav(2, () => li.purpose ? null : 'Please choose one.'));
    } else if (n === 3) {
      const pref = (meta.preferred_areas || '').split(/[,\n]/).map((a) => a.trim()).filter(Boolean);
      const areas = [...new Set([...pref, ...meta.areas])];
      const other = h('input', { type: 'text', value: areas.includes(li.area) ? '' : li.area, placeholder: 'Another area', 'aria-label': 'Another area' });
      body.replaceChildren(...head(3, 'Which area is it in?'),
        choices(areas.map((a) => [a, a]), li.area, (k) => { li.area = k; }, 3),
        h('label', { class: 'field' }, 'Not in the list? Type it:', other),
        nav(3, () => { if (other.value.trim()) li.area = other.value.trim(); return li.area ? null : 'Please choose or type the area.'; }));
    } else if (n === 4) {
      const noBeds = ['Office', 'Shop', 'Plot'];
      const beds = h('div');
      const drawBeds = () => beds.replaceChildren(noBeds.includes(li.property_type) || !li.property_type ? '' :
        h('div', {}, h('h3', {}, 'Bedrooms'), h('div', { class: 'choice-grid' }, meta.beds.map((b) =>
          h('button', { class: 'btn big' + (li.bedrooms === b ? ' on' : ''), onclick: () => { li.bedrooms = b; step(5); } }, b)))));
      body.replaceChildren(...head(4, 'What kind of property?'),
        h('div', { class: 'choice-grid' }, meta.types.map((t) => h('button', { class: 'btn big' + (li.property_type === t ? ' on' : ''), onclick: (e) => {
          li.property_type = t; if (noBeds.includes(t)) { li.bedrooms = ''; step(5); return; }
          e.target.parentNode.querySelectorAll('.on').forEach((b) => b.classList.remove('on')); e.target.classList.add('on'); drawBeds(); } }, t))),
        beds, nav(4, () => li.property_type ? null : 'Please choose the kind of property.'));
      drawBeds();
    } else if (n === 5) {
      const size = h('input', { type: 'text', inputmode: 'numeric', value: li.size_sqft, placeholder: 'e.g. 1250', 'aria-label': 'Size in square feet' });
      const feats = h('input', { type: 'text', value: li.features, placeholder: 'e.g. Sea view, Balcony', 'aria-label': 'Best features' });
      body.replaceChildren(...head(5, 'How big is it? (optional)'),
        h('label', { class: 'field' }, 'Size in square feet', size),
        h('label', { class: 'field' }, 'One or two best features (optional)', feats),
        nav(5, () => { li.size_sqft = size.value; li.features = feats.value; return null; }));
    } else if (n === 6) {
      const price = h('input', { type: 'text', inputmode: 'numeric', value: li.price, placeholder: li.purpose === 'rent' ? 'e.g. 120000' : 'e.g. 2400000', 'aria-label': 'Price in AED' });
      body.replaceChildren(...head(6, li.purpose === 'rent' ? 'Rent per year in AED? (optional)' : 'Asking price in AED? (optional)'),
        h('p', { class: 'small' }, 'Leave it empty to show no price. Only the price the owner agreed to advertise.'),
        h('label', { class: 'field' }, 'Price', price),
        nav(6, () => { li.price = price.value; return null; }));
    } else if (n === 7) {
      const permit = h('input', { type: 'text', value: li.permit, placeholder: 'e.g. 7123456789', 'aria-label': 'Advert permit number' });
      const qrFile = h('input', { type: 'file', accept: 'image/*', 'aria-label': 'Permit QR code photo' });
      const qrBox = h('div', {}, li.permit_qr_id ? h('img', { src: `/api/assets/${li.permit_qr_id}/image?w=200`, alt: 'Permit QR' }) : '');
      qrFile.onchange = async () => {
        try { const a = await upload(qrFile.files[0], 'qr'); li.permit_qr_id = a.id; qrBox.replaceChildren(h('img', { src: `/api/assets/${a.id}/image?w=200`, alt: 'Permit QR' })); }
        catch (e) { toast(e.message, 5000); }
      };
      const msg = h('div', { 'aria-live': 'polite' });
      const save = async () => {
        li.permit = permit.value.trim();
        if (!li.permit) { toast('Please type the advert permit number.', 4000); return; }
        try { const r = await POST('/api/listings', li); location.hash = '#/property/' + r.id; }
        catch (e) { msg.replaceChildren(errorBox(e)); }
      };
      body.replaceChildren(...head(7, 'The advert permit'),
        h('p', {}, 'Property adverts in Dubai need a DLD/RERA advert permit. Type its number and add a photo or screenshot of its QR code, exactly as issued.'),
        h('label', { class: 'field' }, 'Permit number', permit),
        h('label', { class: 'btn big' }, '📷 Add the permit QR code', qrFile), qrBox,
        h('p', { class: 'small' }, 'You can add the QR code later, but the post cannot be finished without it. The app cannot check that a permit is valid.'),
        msg,
        h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => step(6) }, '← Back'),
          h('button', { class: 'btn primary', onclick: save }, '✓ Save and show my posts')));
    }
    body.scrollIntoView({ block: 'start' });
  };
  const list = meta.listings.length ? h('details', { class: 'section' }, h('summary', {}, `Properties you added (${meta.listings.length})`),
    h('div', { class: 'inner' }, h('div', { class: 'thumbs enquiry-posts' }, meta.listings.map((l) => h('a', { class: 'thumb-btn', href: '#/property/' + l.id },
      l.photo_ids[0] ? h('img', { src: `/api/assets/${l.photo_ids[0]}/image?w=240`, alt: '' }) : '',
      h('span', { class: 'small' }, `${l.area} · ${meta.statuses[l.status] || l.status}`)))))) : null;
  setView(backLink('#/family', 'Family tools'), h('h1', {}, '🏠 A property we have'), list, body);
  step(1);
}

async function propertyIdeas(id, meta) {
  const r = await GET(`/api/listings/${id}/ideas`);
  const li = r.listing;
  const setStatus = async (s) => { await PUT('/api/listings/' + id, { status: s }); viewProperty(id); };
  setView(backLink('#/property', 'Properties'),
    h('h1', {}, `${li.area}: ${li.property_type || 'property'}`),
    h('p', { class: 'lead' }, li.status === 'available' ? 'Here are posts made from your photos. Choose one, check it, then post it yourself.'
      : `Marked as ${(meta.statuses[li.status] || '').toLowerCase()}. Ask the client before you post about it.`),
    h('div', { class: 'notice info' }, 'You can prepare and save these posts, but they wait for now. We are still finding out what our own property adverts must show.'),
    h('div', { class: 'ideas' }, r.ideas.map(ideaCard)),
    h('details', { class: 'section' }, h('summary', {}, 'Has it sold or been rented?'),
      h('div', { class: 'inner' }, h('div', { class: 'choice-grid' }, Object.entries(meta.statuses).map(([k, v]) =>
        h('button', { class: 'btn big' + (li.status === k ? ' on' : ''), onclick: () => setStatus(k) }, v))),
        h('p', { class: 'small' }, 'Sold or rented properties give a “SOLD” or “RENTED” post instead.'))),
    h('p', { class: 'small' }, 'Tip: from a saved post you can also make a short video for Reels.'));
}

// ------------------------------------------------ "someone got in touch" (3 taps)
async function viewEnquiry() {
  const [d, pl] = await Promise.all([GET('/api/enquiries'), GET('/api/posts')]);
  const recentPosts = pl.posts.filter((p) => ['posted', 'ready'].includes(p.status)).slice(0, 8);
  const pick = { post_id: null, code: '', channel: null, who: null };
  const body = h('div');
  const step = (n) => {
    if (n === 1) {
      const code = h('input', { type: 'text', placeholder: 'e.g. MARINA', 'aria-label': 'Reply word they sent', style: { textTransform: 'uppercase', maxWidth: '14em' } });
      body.replaceChildren(
        h('h2', {}, '1. Which post was it about?'),
        h('div', { class: 'thumbs enquiry-posts' }, recentPosts.map((p) => h('button', {
          class: 'thumb-btn', onclick: () => { pick.post_id = p.id; step(2); }, 'aria-label': p.title },
          h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v || p.version}`, alt: '', loading: 'lazy' }),
          h('span', { class: 'small' }, (p.review && p.review.cta_code) ? `“${p.review.cta_code}”` : '')))),
        h('p', { class: 'small' }, 'Or type the word they sent (it is in each caption):'),
        h('div', { class: 'row' }, code, h('button', { class: 'btn', onclick: () => { pick.code = code.value; step(2); } }, 'Next')),
        h('button', { class: 'btn big', onclick: () => step(2) }, 'Don’t know'));
    } else if (n === 2) {
      body.replaceChildren(h('h2', {}, '2. How did they get in touch?'),
        h('div', { class: 'choice-grid' }, Object.entries(d.channels).map(([k, v]) => h('button', { class: 'btn big', onclick: () => { pick.channel = k; step(3); } }, v))));
    } else {
      body.replaceChildren(h('h2', {}, '3. Who are they?'),
        h('div', { class: 'choice-grid' }, Object.entries(d.who).map(([k, v]) => h('button', { class: 'btn big', onclick: async () => {
          pick.who = k;
          try { const r = await POST('/api/enquiries', pick); toast(r.match_note || 'Noted ✓ Thank you', r.match_note ? 7000 : undefined); location.hash = '#/'; } catch (e) { toast(e.message, 5000); }
        } }, v))));
    }
  };
  step(1);
  const list = d.recent.length ? h('details', { class: 'section' }, h('summary', {}, `Recent notes (${d.recent.length})`),
    h('div', { class: 'inner' }, h('ul', { class: 'plain' }, d.recent.map((e) => h('li', {},
      `${fmtDate(e.created_at)} · ${d.channels[e.channel] || e.channel} · ${d.who[e.who] || e.who}`,
      e.post_title ? h('span', { class: 'small' }, ` · about “${e.post_title}”`) : h('span', { class: 'small' }, ' · post not known'),
      ' ', h('button', { class: 'btn small', onclick: async (ev) => { await DEL(`/api/enquiries/${e.id}`); ev.target.closest('li').remove(); } }, 'Remove')))))) : null;
  setView(backLink('#/family', 'Family tools'), h('h1', {}, 'Someone got in touch'),
    h('p', { class: 'lead' }, 'Three taps. Over a few weeks this shows which kinds of post bring enquiries.'), body, list);
}

// ------------------------------------------------------------------- help
// ------------------------------------------------------- brand & trust details
function brandSection(s) {
  const f = {};
  const inp = (k, label, hint, type = 'text') => { f[k] = h('input', { type, value: s[k] ?? '' }); return h('label', { class: 'field' }, label, hint ? h('span', { class: 'hint' }, hint) : null, f[k]); };
  const qr = h('input', { type: 'checkbox' }); qr.checked = !!s.show_whatsapp_qr;
  // One-time family confirmation of the exact WhatsApp number. Editing the number clears the tick.
  const waOk = h('input', { type: 'checkbox' }); waOk.checked = !!s.whatsapp_confirmed;
  let waEdited = false;
  const waNote = h('p', { class: 'small' }, s.whatsapp_status === 'unconfirmed'
    ? 'New: WhatsApp links and codes now appear only after someone in the family confirms this number once. Until then, posts invite people to message us on Instagram.'
    : s.whatsapp_status === 'invalid' ? 'This number does not look complete. Use the international format, for example +971 50 123 4567.' : '');
  const sig = new Set(s.signature_palettes || S.meta.signature_palettes || []);
  const palBoxes = Object.entries(S.meta.palettes).map(([id, p]) => {
    const cb = h('input', { type: 'checkbox', value: id }); cb.checked = sig.has(id);
    return h('label', { class: 'pal-pick' }, cb, h('span', { class: 'swatch', style: { background: p.bg }, 'aria-hidden': 'true' }, h('i', { style: { background: p.gold } })), ' ', p.name);
  });
  const save = async () => {
    const pals = palBoxes.map((l) => l.querySelector('input')).filter((c) => c.checked).map((c) => c.value);
    if (pals.length < 2) { toast('Please keep at least two colours ticked.', 4000); return; }
    const body = { orn: f.orn.value, whatsapp: f.whatsapp.value, google_review_url: f.google_review_url.value,
      show_whatsapp_qr: qr.checked, signature_palettes: pals };
    if (waOk.checked !== !!s.whatsapp_confirmed || waEdited) body.whatsapp_confirm = waOk.checked ? f.whatsapp.value : '';
    try { await PUT('/api/settings', body); } catch (e) { toast(e.message, 6000); return; }
    await loadStatus(); S.meta = await GET('/api/meta'); toast('Saved ✓');
  };
  const section = h('details', { class: 'section' }, h('summary', {}, '⭐ Brand look & trust details'),
    h('div', { class: 'inner' },
      h('h3', {}, 'Our colours'),
      h('p', { class: 'small' }, 'Big brands use the same few colours on every post so people recognise them at a glance. Suggestions only use the colours ticked here; the others stay available under “More colours” in the editor.'),
      h('div', { class: 'pal-list' }, palBoxes),
      h('h3', {}, 'Licence and contact'),
      inp('orn', 'RERA office number (ORN)', 'Shown small in the contact bar, e.g. “RERA ORN 12345”. Leave empty to hide.'),
      inp('whatsapp', 'WhatsApp number', 'Only if this number really is on WhatsApp. It adds a “Scan to chat on WhatsApp” code to the last slide of swipe posts. Leave empty for no code.', 'tel'),
      h('label', { class: 'field' }, waOk, ' I have checked that this is our company WhatsApp number (people who message it reach us)'),
      waNote,
      h('label', { class: 'field' }, qr, ' Also show a small WhatsApp code on single posters (the last slide of a swipe post always has one)'),
      inp('google_review_url', 'Link to our Google reviews', 'From your Google Business Profile (“Ask for reviews” gives a short link).', 'url'),
      h('button', { class: 'btn primary', onclick: save }, 'Save')));
  f.whatsapp.addEventListener('input', () => { waEdited = true; waOk.checked = false; });
  return section;
}

async function viewTrust() {
  const d = await GET('/api/trust');
  const areas = (await GET('/api/photos')).areas.filter((a) => a !== 'Team' && a !== 'Other');
  const makePost = async (table, id) => {
    try { const p = await POST(`/api/trust/${table}/${id}/post`); location.hash = '#/edit/' + p.id; } catch (e) { toast(e.message, 5000); }
  };
  const remove = async (table, id) => { if (confirm('Remove this from the list?')) { await DEL(`/api/trust/${table}/${id}`); viewTrust(); } };
  const agree = async (table, id) => { await PUT(`/api/trust/${table}/${id}`, { consent: true }); toast('Saved ✓'); viewTrust(); };
  const itemCard = (table, it, title, sub) => h('div', { class: 'card trust-item' },
    h('div', {}, h('strong', {}, title), sub ? h('div', { class: 'small' }, sub) : null,
      it.consent ? h('span', { class: 'badge ready' }, '✓ Agreed to be shown' + (it.consent_date ? ' (' + fmtDate(it.consent_date) + ')' : ''))
        : h('span', { class: 'badge draft' }, 'Not agreed yet'),
      it.last_used ? h('span', { class: 'small' }, ' · last post ' + fmtDate(it.last_used)) : null),
    h('div', { class: 'row' },
      it.consent ? h('button', { class: 'btn small primary', onclick: () => makePost(table, it.id) }, 'Make a post')
        : h('button', { class: 'btn small', onclick: () => agree(table, it.id) }, 'They have agreed now'),
      h('button', { class: 'btn small danger', onclick: () => remove(table, it.id) }, 'Remove')));
  const consentBox = (text) => { const cb = h('input', { type: 'checkbox' }); return [cb, h('label', { class: 'field' }, cb, ' ', text)]; };

  // testimonials
  const tq = h('textarea', { rows: 3, placeholder: 'e.g. They explained every step and were honest with us.' });
  const tn = h('input', { type: 'text', placeholder: 'e.g. Priya S.' });
  const tc = h('input', { type: 'text', placeholder: 'e.g. Bought a 2-bedroom in Dubai Marina, 2026' });
  const tsrc = h('select', {}, Object.entries(d.sources).map(([k, v]) => h('option', { value: k }, v)));
  const trate = h('select', {}, h('option', { value: '' }, 'No stars'), [5, 4, 3, 2, 1].map((n) => h('option', { value: String(n) }, '★'.repeat(n))));
  const rateField = h('label', { class: 'field', hidden: true }, 'Their Google star rating', trate);
  tsrc.onchange = () => { rateField.hidden = tsrc.value !== 'google'; };
  const [tcons, tconsL] = consentBox('The client agreed that we can share these words and their name publicly.');
  const addT = async () => {
    try { await POST('/api/trust/testimonials', { quote: tq.value, name: tn.value, context: tc.value, source: tsrc.value, rating: tsrc.value === 'google' ? trate.value : '', consent: tcons.checked }); toast('Added ✓'); viewTrust(); }
    catch (e) { toast(e.message, 5000); }
  };
  // team
  const mn = h('input', { type: 'text' }), mr = h('input', { type: 'text', placeholder: 'e.g. Property consultant' });
  const ml = h('input', { type: 'text', placeholder: 'e.g. English · Hindi · Arabic' }), mb = h('input', { type: 'text', placeholder: 'From the RERA broker card' });
  const mf = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
  const [mcons, mconsL] = consentBox('This person agreed to their photo and details being posted.');
  const addM = async () => {
    try {
      let photo_id = '';
      if (mf.files[0]) {
        if (!mcons.checked) { toast('Please tick that the person agreed before adding their photo.', 5000); return; }
        const fd = new FormData(); fd.append('file', mf.files[0]); fd.append('area', 'Team'); fd.append('permission', 'true');
        photo_id = (await UPLOAD('/api/photos/upload', fd)).photo.id;
      }
      await POST('/api/trust/team', { name: mn.value, role: mr.value, languages: ml.value, brn: mb.value, photo_id, consent: mcons.checked });
      toast('Added ✓'); viewTrust();
    } catch (e) { toast(e.message, 5000); }
  };
  // deals
  const da = h('input', { type: 'text', list: 'areaList', placeholder: 'e.g. Dubai Marina' });
  const dt = h('input', { type: 'text', placeholder: 'e.g. 2-bedroom apartment' });
  const dm = h('input', { type: 'month', max: todayISO().slice(0, 7) });
  const dk = h('select', {}, Object.entries(d.deal_kinds).map(([k, v]) => h('option', { value: k }, v)));
  const [dcons, dconsL] = consentBox('The client agreed that we can mention this deal (no price, unit number or name unless they agreed).');
  const addD = async () => {
    const month = dm.value ? new Date(dm.value + '-01T12:00:00').toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }) : '';
    try { await POST('/api/trust/deals', { area: da.value, property_type: dt.value, month, kind: dk.value, consent: dcons.checked }); toast('Added ✓'); viewTrust(); }
    catch (e) { toast(e.message, 5000); }
  };
  const list = (table, items, fmt) => items.length ? h('div', { class: 'trust-list' }, items.map((it) => itemCard(table, it, ...fmt(it)))) : h('p', { class: 'small' }, 'Nothing added yet.');
  setView(
    backLink('#/family', 'Family tools'),
    h('h1', {}, 'Our clients & team'),
    h('p', { class: 'lead' }, 'People choose an agent mainly on reputation and honesty. Real client words, real deals and real faces are the strongest posts you can make.'),
    h('p', { class: 'small' }, 'Only add what people have agreed to share. Nothing is posted automatically; each post still goes through “Check before posting”.'),
    h('datalist', { id: 'areaList' }, areas.map((a) => h('option', { value: a }))),
    h('details', { class: 'section', open: true }, h('summary', {}, `💬 What clients say (${d.testimonials.length})`),
      h('div', { class: 'inner' },
        list('testimonials', d.testimonials, (it) => [`“${it.quote}”`, [it.name, it.context, d.sources[it.source]].filter(Boolean).join(' · ') + (it.rating ? ' · ' + '★'.repeat(Math.round(it.rating)) : '')]),
        h('h3', {}, 'Add what a client said'),
        h('label', { class: 'field' }, 'Their words', h('span', { class: 'hint' }, 'Copy them exactly. A WhatsApp message or Google review is fine.'), tq),
        h('label', { class: 'field' }, 'Name to show', tn), h('label', { class: 'field' }, 'About them (optional)', tc),
        h('label', { class: 'field' }, 'Where did they say it?', tsrc), rateField, tconsL,
        h('button', { class: 'btn primary', onclick: addT }, 'Add'))),
    h('details', { class: 'section' }, h('summary', {}, `🙂 Our team (${d.team.length})`),
      h('div', { class: 'inner' },
        list('team', d.team, (it) => [it.name, [it.role, it.languages, it.brn ? 'BRN ' + it.brn : ''].filter(Boolean).join(' · ')]),
        h('h3', {}, 'Add a team member'),
        h('label', { class: 'field' }, 'Name', mn), h('label', { class: 'field' }, 'Role', mr),
        h('label', { class: 'field' }, 'Languages spoken', h('span', { class: 'hint' }, 'Buyers in Dubai come from many countries: languages are a real reason to call you.'), ml),
        h('label', { class: 'field' }, 'BRN (broker number)', mb),
        h('label', { class: 'field' }, 'Headshot (optional)', mf), mconsL,
        h('button', { class: 'btn primary', onclick: addM }, 'Add'))),
    h('details', { class: 'section' }, h('summary', {}, `🔑 Deals closed (${d.deals.length})`),
      h('div', { class: 'inner' },
        list('deals', d.deals, (it) => [[d.deal_kinds[it.kind] || it.kind, it.area].join(' – '), [it.property_type, it.month].filter(Boolean).join(' · ')]),
        h('h3', {}, 'Add a deal'),
        h('label', { class: 'field' }, 'Area', da), h('label', { class: 'field' }, 'Property type', dt),
        h('label', { class: 'field' }, 'Month', dm), h('label', { class: 'field' }, 'What happened', dk), dconsL,
        h('button', { class: 'btn primary', onclick: addD }, 'Add'))),
  );
}

async function viewSwipeLibrary() {
  const d = await GET('/api/carousels');
  const make = async (id, btn) => {
    if (btn) { btn.disabled = true; btn.textContent = 'Making it…'; }
    try { const p = await POST(`/api/carousels/${id}/post`); location.hash = '#/edit/' + p.id; }
    catch (e) { toast(e.message, 6000); if (btn) { btn.disabled = false; btn.textContent = 'Use this one'; } }
  };
  const card = (c) => h('div', { class: 'card' },
    h('div', { class: 'row' }, h('span', { class: 'badge swipe' }, `🖐 ${c.slides} slides`), h('span', { class: 'small' }, c.category_name),
      c.template ? h('span', { class: 'badge news' }, 'Needs your figures') : null),
    h('h3', {}, c.title),
    h('p', { class: 'small' }, 'For ', c.audience.toLowerCase()),
    h('button', { class: 'btn primary', onclick: (e) => make(c.id, e.currentTarget) }, 'Use this one'));
  const weekBtn = h('button', { class: 'btn primary', onclick: (e) => make('news-week', e.currentTarget) }, '📰 Make this week’s news swipe post');
  setView(
    backLink('#/family', 'Family tools'),
    h('h1', {}, 'Swipe posts'),
    h('p', { class: 'lead' }, 'A swipe post (carousel) is several pictures in one post. People swipe through them and save them for later, so they usually get more engagement than a single picture.'),
    h('p', { class: 'small' }, 'Each one starts with a strong cover, has one idea per slide, and ends with how to contact you. You can change every word. “What should I post today?” also suggests one every time, and once a week a news swipe post when there are enough new stories.'),
    h('div', { class: 'card' }, h('h2', {}, 'This week in Dubai property'),
      h('p', {}, 'Checks the news now and puts up to 4 of this week’s stories in one swipe post: one slide per story, each with its publisher and date.'),
      weekBtn),
    h('h2', {}, 'Ready-made guides'),
    h('div', { class: 'swipe-list' }, d.carousels.map(card)),
    h('h2', {}, 'Made from our post ideas'),
    h('p', { class: 'small' }, 'Each of these turns one of our post ideas into a swipe post, one point per slide.'),
    h('div', { class: 'swipe-list' }, (d.from_topics || []).map(card)));
}

function viewHelp() {
  setView(backLink('#/more', 'Help & settings'), h('h1', {}, 'How to use Golden Era Posters'),
    h('div', { class: 'card help' },
      h('h2', {}, 'Every day (Today)'),
      h('ol', {},
        h('li', {}, 'Open ', h('strong', {}, 'Today'), '. If there is no list yet, press ', h('strong', {}, 'Prepare today’s posts'), '. The app checks the news and makes a few different posts.'),
        h('li', {}, h('strong', {}, 'Tap a poster to review'), ' it. For a swipe post, press ', h('strong', {}, 'Next slide'), ' until you have seen every slide.'),
        h('li', {}, 'Press ', h('strong', {}, 'Keep & next'), ' for posts you like, or ', h('strong', {}, 'Skip'), '. ', h('strong', {}, 'Back'), ' and ', h('strong', {}, 'Undo'), ' fix a mistake. If a post has a check to tick, compare it with the source first. Not sure? Press Skip: it waits in Saved posts.'),
        h('li', {}, 'Tick the box, then press ', h('strong', {}, 'Approve'), ' (it shows how many posts will be approved).'),
        h('li', {}, 'In ', h('strong', {}, 'Posts ready'), ': ', ONE_AT_A_TIME, ' On the laptop the main button is ', h('strong', {}, 'Save to Downloads › Golden Era'), '; on a phone it is ', h('strong', {}, 'Download to this phone'), ' (or one button per slide, in order). ', NOT_POSTED),
        h('li', {}, 'Afterwards open the post in ', h('strong', {}, 'Saved posts'), ' and press ', h('strong', {}, 'Mark as posted'), '.')),
      h('h2', {}, 'Developer deals'),
      h('p', {}, 'Press ', h('strong', {}, 'Add deal'), ' and choose the flyer. Compare our poster with the original, write the caption, tick each check and press ', h('strong', {}, 'Checked – put it in Today'), '. You can also press ', h('strong', {}, 'Finish later'), ': the deal waits under Developer deals and never holds up your other posts.'),
      h('h2', {}, 'Finding a finished post'),
      h('p', {}, h('strong', {}, 'Saved posts'), ' shows everything, newest first. Tap a post to download it or copy its caption. “To finish” lists posts that still need something; each one says what, and has a button for it.'),
      h('h2', {}, 'Phone and laptop'),
      h('p', {}, 'The phone and the laptop share the same posts when they are on the same Wi‑Fi: a post approved on either one is in Saved posts → Ready on the laptop. With the laptop off, pictures made on the phone stay on the phone; the laptop makes its own copy when the phone connects again. For the trial, keep the laptop on.'),
      h('h2', {}, 'If something goes wrong'),
      h('ul', {},
        h('li', {}, '“Cannot reach the laptop”: make sure the laptop is on, the black app window is open, and the phone is on the same Wi‑Fi.'),
        h('li', {}, 'News could not be checked: press ', h('strong', {}, 'Try again'), ', or use the saved ideas the app shows instead.'),
        h('li', {}, 'Family tools (under Help & settings) has everything else: the editor, properties, client stories, enquiries and reply templates.'))));
}

// ===================================================================== Today (0B)
// One list of posts a day. Tap a poster to review it; Keep & next only selects; one final
// Approve step makes the finished pictures; Posts ready has Download and Copy caption.
const TODAY_UNDO = 'gep_today_undo';
const nicePrettyDate = (iso) => { try { return new Date(iso + 'T12:00:00').toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' }); } catch (e) { return iso; } };

function itemThumb(it) {
  if (it.post && !it.post.deleted) return `/api/posts/${it.post.id}/thumb?v=${it.post.thumb_v}`;
  return `/api/today/items/${it.id}/thumb`;
}
// Finished for today: posted, or Ready with files that can still be offered. A Ready post whose
// files are missing, changed or show old contacts (it.fresh, from the server) must be looked at again.
const isDone = (it) => !!it.post && !it.incomplete && (it.post.status === 'posted' || (it.post.status === 'ready' && !it.fresh));
// Kept, but one of its own checks is not ticked yet: still to review.
const needsTick = (it) => it.decision === 'keep' && !it.eligible && !it.changed && !isDone(it);
// What Today shows and counts. Unfinished drafts wait in Developer deals or Saved posts.
const todayItems = (b) => b.items.filter((it) => !it.incomplete);
function itemBadge(it) {
  const p = it.post;
  if (p && p.status === 'posted') return ['posted', 'Posted'];
  if (isDone(it)) return ['ready', 'Ready ✓'];
  if (it.incomplete) return ['warn', it.incomplete.action];
  if (it.fresh && it.decision !== 'keep') return ['warn', 'Needs a fresh look'];
  if (needsTick(it)) return ['warn', 'Needs your tick'];
  if (it.outcome === 'failed') return ['warn', 'Not finished – try again'];
  if (it.changed || it.outcome === 'changed') return ['warn', 'Changed – look again'];
  if (it.decision === 'keep') return ['ready', 'Kept ✓'];
  if (it.decision === 'skip') return ['draft', 'Skipped'];
  return ['planned', 'Not looked at yet'];
}
function todayCounts(b) {
  const items = todayItems(b);
  const c = { total: items.length, kept: 0, skipped: 0, open: 0, ready: 0, eligible: 0 };
  for (const it of items) {
    if (isDone(it)) c.ready++;
    else if (it.decision === 'skip') c.skipped++;
    else if (it.decision === 'keep' && it.eligible) { c.kept++; c.eligible++; } else c.open++;
  }
  return c;
}
function todayCountLine(c) {
  return [c.ready ? `${c.ready} ready` : '', c.eligible ? `${c.eligible} to approve` : '', c.open ? `${c.open} to review` : '',
    c.skipped ? `${c.skipped} skipped` : ''].filter(Boolean).join(' · ');
}
function nextOpenItem(b) {
  const n = b.items.length;
  for (let k = 0; k < n; k++) {
    const it = b.items[(b.cursor + k) % n];
    if (it && !it.incomplete && !it.decision && !isDone(it)) return it;
  }
  return b.items.find((it) => !it.incomplete && needsTick(it)) || null;
}
// The way to anything unfinished, without counting it as today's work.
function unfinishedLine(b) {
  const waiting = b.items.filter((it) => it.incomplete);
  const deals = waiting.filter((it) => it.post && it.post.developer).length;
  const others = waiting.length - deals;
  if (!waiting.length) return null;
  return h('p', { class: 'small unfinished-line' }, 'Drafts you can finish later: ',
    deals ? h('a', { href: '#/developer' }, `${deals} in Developer deals`) : null, deals && others ? ' · ' : null,
    others ? h('a', { href: '#/posts', onclick: () => sessionStorage.setItem('gep_tab', 'review') }, `${others} in Saved posts`) : null);
}

async function viewToday() {
  const s = S.status.settings || {};
  if (!s.onboarding_done && S.status.is_laptop) { location.hash = '#/welcome'; return; }
  const st = await GET('/api/today');
  const b = st.batch;
  const head = h('div', { class: 'today-head' },
    h('h1', {}, 'Today'),
    h('p', { class: 'small' }, nicePrettyDate(st.date)));
  if (!b || !b.items.length || (!todayItems(b).length && !b.prepared)) {
    const prepare = h('button', { class: 'btn primary huge', onclick: () => prepareToday(prepare) }, '✨ Prepare today’s posts');
    const earlier = st.earlier || (!b && st.previous && st.previous.unfinished ? st.previous : null);
    setView(head,
      h('div', { class: 'today-start card' },
        h('p', { class: 'lead' }, 'The app checks the Dubai property news, then makes a few different posts for you to look at.'),
        prepare,
        h('div', { id: 'prepStatus', 'aria-live': 'polite' })),
      earlier ? h('div', { class: 'notice info' },
        h('strong', {}, `You have ${earlier.unfinished} unfinished post${earlier.unfinished === 1 ? '' : 's'} from ${nicePrettyDate(earlier.date)}.`),
        h('div', { class: 'row', style: { marginTop: '8px' } },
          h('button', { class: 'btn', onclick: async () => { await POST('/api/today/resume'); route(); } }, 'Continue those posts'),
          h('span', { class: 'small' }, 'Nothing is deleted: they are also in Saved posts.'))) : null,
      b && b.items.length === 0 && b.prepared ? h('div', { class: 'notice warn' }, 'No posts could be prepared just now. ', h('a', { href: '#/swipe' }, 'Choose a swipe post instead')) : null,
      b ? unfinishedLine(b) : null);
    return;
  }
  const c = todayCounts(b);
  const shown = todayItems(b);
  const nxt = nextOpenItem(b);
  let primary;
  if (nxt) {
    const pos = shown.indexOf(nxt) + 1;
    primary = h('a', { class: 'btn primary huge', href: '#/today/review/' + nxt.id },
      c.open === c.total ? 'Start: look at post 1' : `Continue: post ${pos} of ${c.total}`, ' →');
  } else if (c.eligible) {
    primary = h('a', { class: 'btn gold huge', href: '#/today/summary' }, `Next: approve ${c.eligible} post${c.eligible === 1 ? '' : 's'}`, ' →');
  } else if (c.ready) {
    primary = h('a', { class: 'btn gold huge', href: '#/today/ready' }, `Posts ready: download (${c.ready})`, ' →');
  } else if (!c.total) {
    primary = h('p', { class: 'notice info' }, 'Nothing is waiting for your review today.');
  } else {
    primary = h('p', { class: 'notice info' }, 'You skipped every post today. Tap one below to look at it again.');
  }
  const grid = h('div', { class: 'today-grid' }, shown.map((it, i) => {
    const [cls, label] = itemBadge(it);
    return h('a', { class: 'today-tile', href: '#/today/review/' + it.id, 'aria-label': `Post ${i + 1} of ${shown.length}: ${it.title}. ${label}. Tap to open.` },
      h('span', { class: 'tile-img', 'data-loading': 'Loading picture…' }, h('img', { src: itemThumb(it), alt: '', loading: 'lazy' })),
      h('span', { class: 'tile-meta' },
        h('span', { class: 'badge ' + cls }, label),
        it.slides > 1 ? h('span', { class: 'small' }, `🖐 ${it.slides} slides`) : null,
        h('span', { class: 'tile-title' }, it.title)));
  }));
  const news = b.news && b.news.state && b.news.state !== 'ok' ? h('p', { class: 'small' }, b.news.text) : null;
  setView(
    h('div', { class: 'today-top' }, head, primary,
      h('p', { class: 'counts', role: 'status' }, todayCountLine(c))),
    flashLine(),
    b.carried_from ? h('p', { class: 'small' }, `These posts were started on ${nicePrettyDate(b.carried_from)}.`) : null,
    c.total ? h('h2', { class: 'tap-hint' }, c.open ? 'Tap a poster to review' : 'Today’s posts') : null,
    grid, unfinishedLine(b), news,
    c.ready && (nxt || c.kept) ? h('p', {}, h('a', { href: '#/today/ready' }, `See the ${c.ready} post${c.ready === 1 ? '' : 's'} ready to download →`)) : null);
}

async function prepareToday(btn) {
  btn.disabled = true;
  const box = $('#prepStatus');
  box.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner small-spin', 'aria-hidden': 'true' }),
    h('span', {}, 'Checking the latest Dubai property news and preparing your posts… this can take up to a minute.')));
  try {
    await POST('/api/today/prepare', {});
    route();
  } catch (e) {
    btn.disabled = false;
    box.replaceChildren(errorBox(e), h('div', { class: 'row' },
      h('button', { class: 'btn primary', onclick: () => prepareToday(btn) }, 'Try again'),
      h('a', { class: 'btn', href: '#/swipe' }, 'Choose a ready swipe post instead')));
  }
}

async function viewTodayReview(itemId) {
  setView(h('div', { class: 'progress', role: 'status' }, h('div', { class: 'spinner', 'aria-hidden': 'true' }), h('p', {}, 'Opening the post…')));
  let info;
  try { info = await POST(`/api/today/items/${itemId}/open`); }
  catch (e) { setView(backLink('#/', 'Today'), errorBox(e)); return; }
  const it = info.item, p = info.post;
  const n = p.slides || 1;
  let slide = 0;
  const seen = new Set([0]);
  const ready = isDone(it);
  const todo = it.incomplete;        // not ready to review: say what is needed and open the place to do it
  const img = h('img', { class: 'review-img', alt: `Poster: ${p.title}` });
  const slideLabel = h('span', { class: 'slide-count', 'aria-live': 'polite' });
  const prevBtn = h('button', { class: 'btn small', onclick: () => showSlide(slide - 1) }, '← Previous slide');
  const nextSlideBtn = h('button', { class: 'btn small', onclick: () => showSlide(slide + 1) }, 'Next slide →');
  const imgUrl = (k, w) => p.status === 'draft' || !ready ? `/api/posts/${p.id}/preview?w=${w}&v=${p.thumb_v}` + (n > 1 ? `&slide=${k}` : '')
    : (n > 1 ? `/api/posts/${p.id}/slides/${k + 1}` : `/api/posts/${p.id}/download`);
  const keepBtn = h('button', { class: 'btn primary big-btn' });
  function showSlide(k) {
    slide = Math.max(0, Math.min(n - 1, k));
    seen.add(slide);
    img.src = imgUrl(slide, 720);
    slideLabel.textContent = n > 1 ? `Slide ${slide + 1} of ${n}` + (seen.size < n ? ` · ${n - seen.size} not seen yet` : ' · all seen ✓') : '';
    prevBtn.disabled = slide === 0 || null;
    nextSlideBtn.disabled = slide === n - 1 || null;
    updateKeep();
  }
  function allSeen() { return n <= 1 || seen.size >= n || it.seen_all; }
  function updateKeep() {
    if (ready || todo) { keepBtn.textContent = 'Next post →'; return; }
    keepBtn.textContent = allSeen() ? (it.decision === 'keep' && it.eligible ? '✓ Kept – next post →' : '✓ Keep & next') : `Next slide → (${seen.size} of ${n} seen)`;
  }
  const checks = (info.specific || []).map((c) => {
    const cb = h('input', { type: 'checkbox', value: c.id });
    if ((it.confirmed || []).includes(c.id)) cb.checked = true;
    return h('label', { class: 'check-line' }, cb, h('span', {}, c.text));
  });
  const confirmed = () => checks.map((l) => l.querySelector('input')).filter((i) => i.checked).map((i) => i.value);
  const go = (href) => { location.hash = href; };
  const afterDecide = (stt) => {
    const b = stt.batch;
    const nx = nextOpenItem(b);
    go(nx ? '#/today/review/' + nx.id : '#/today/summary');
  };
  keepBtn.onclick = async () => {
    if (todo) { const b = (await GET('/api/today')).batch; const nx = nextOpenItem(b); go(nx ? '#/today/review/' + nx.id : '#/'); return; }
    if (ready) { const b = (await GET('/api/today')).batch; const nx = nextOpenItem(b); go(nx ? '#/today/review/' + nx.id : '#/today/ready'); return; }
    if (!allSeen()) {
      const unseen = [...Array(n).keys()].find((k) => !seen.has(k));
      showSlide(unseen === undefined ? slide + 1 : unseen); return;
    }
    if (confirmed().length < checks.length) { toChecks(); tickNote.hidden = false; return; }
    keepBtn.disabled = true;
    try {
      const r = await POST(`/api/today/items/${it.id}/decide`, { decision: 'keep', seen_all: allSeen(), confirmed: confirmed(), review_token: info.review_token });
      sessionStorage.setItem(TODAY_UNDO, it.id);
      sessionStorage.setItem('gep_flash', `✓ Kept: ${p.title}`);
      afterDecide(r);
    } catch (e) {
      if (e.status === 409) { sessionStorage.setItem('gep_flash', e.message); route(); return; }   // changed meanwhile: show it afresh
      keepBtn.disabled = false; toast(e.message, 5000);
    }
  };
  const skip = async () => {
    try {
      const r = await POST(`/api/today/items/${it.id}/decide`, { decision: 'skip' });
      sessionStorage.setItem(TODAY_UNDO, it.id);
      sessionStorage.setItem('gep_flash', `Skipped: ${p.title}. The draft is kept in Saved posts.`);
      afterDecide(r);
    } catch (e) { toast(e.message, 5000); }
  };
  const undo = async () => {
    const last = sessionStorage.getItem(TODAY_UNDO);
    if (!last) { toast('Nothing to undo.'); return; }
    await POST(`/api/today/items/${last}/decide`, { decision: null });
    sessionStorage.removeItem(TODAY_UNDO);
    sessionStorage.setItem('gep_flash', '↶ Undone. Choose again.');
    if (last === it.id) route(); else go('#/today/review/' + last);
  };
  const st = await GET('/api/today');
  const items = st.batch ? todayItems(st.batch) : [];
  const idx = items.findIndex((x) => x.id === it.id);
  const prevItem = idx > 0 ? items[idx - 1] : null;
  const capFull = (p.caption_final || p.caption || '') + (p.hashtags ? '\n\n' + p.hashtags : '');
  const capShort = capFull.length > 260 ? capFull.slice(0, 260).replace(/\s+\S*$/, '') + '…' : capFull;
  const capBox = h('div', { class: 'caption-box' }, capShort);
  const src = p.source || {};
  const [bcls, blabel] = itemBadge(it);
  const hasSource = checks.some((l) => l.querySelector('input').value === 'source');
  const toChecks = () => { const c = document.querySelector('.checks'); if (c) { c.scrollIntoView({ behavior: 'smooth', block: 'center' }); const i = c.querySelector('input'); if (i) i.focus({ preventScroll: true }); } };
  const tickNote = h('p', { class: 'notice warn', role: 'alert', hidden: true }, 'Tick this once you have compared it. Not sure? Press Skip: the draft waits in Saved posts.');
  const capHead = h('h2', {}, 'Caption (as it will be posted)');
  const flash = flashLine();
  setView(
    h('div', { class: 'review-top' },
      h('a', { class: 'back', href: '#/' }, '← All posts'),
      h('button', { class: 'linkish', onclick: () => capHead.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, 'Caption ↓'),
      h('span', { class: 'pos' }, `${info.position} of ${info.total}`)),
    flash,
    h('div', { class: 'review' },
      h('div', { class: 'review-art' },
        h('button', { class: 'art-btn', 'aria-label': 'Make the picture bigger', onclick: () => openModal(h('h2', { id: 'modalTitle', class: 'sr' }, 'Bigger picture'), h('img', { src: imgUrl(slide, 1080), alt: `Poster: ${p.title}`, style: { width: '100%' } }), h('div', { class: 'row' }, h('button', { class: 'btn primary', onclick: closeModal }, 'Close'))) }, img),
        n > 1 ? h('div', { class: 'slide-nav' }, prevBtn, slideLabel, nextSlideBtn) : h('p', { class: 'small center' }, 'Tap the picture to make it bigger.')),
      h('div', { class: 'review-side' },
        h('h1', { class: 'review-title' }, p.title),
        h('p', {}, h('span', { class: 'badge ' + bcls }, blabel), it.label ? h('span', { class: 'small' }, ' · ' + it.label) : null),
        todo ? h('div', { class: 'notice warn hold-box review-hold', role: 'status' }, h('strong', { class: 'hold-title' }, 'Not finished yet'),
          h('p', {}, todo.reason),
          h('a', { class: 'btn primary', href: '#/finish/' + p.id }, todo.action + ' →')) : null,
        it.fresh && !todo ? h('div', { class: 'notice warn', role: 'status' }, h('strong', {}, 'Approved before, but it needs a fresh look. '),
          ({ missing: 'The saved picture is not on this computer.', changed: 'The saved picture was changed after it was checked.',
            stale_contacts: 'Our company contact details changed after it was checked.', needs_recheck: 'It was made before the current contact footer.' })[it.fresh]
            || 'Its saved picture can no longer be used.', ' Keep it to approve it again with a new picture; Skip leaves it waiting.') : null,
        h('div', { class: 'review-actions' + (ready || todo ? ' single' : '') },
          keepBtn,
          ready || todo ? null : h('button', { class: 'btn', onclick: skip }, 'Skip')),
        h('div', { class: 'row review-nav' },
          prevItem ? h('a', { class: 'btn small', href: '#/today/review/' + prevItem.id }, '← Back') : null,
          h('button', { class: 'btn small', onclick: undo }, '↶ Undo')),
        ready ? h('p', { class: 'notice ok' }, 'This post is approved. Its pictures are ready in “Posts ready”.') : null,
        it.note ? h('p', { class: 'notice warn' }, it.note) : null,
        checks.length && !ready && !todo ? h('div', { class: 'card checks' },
          h('strong', {}, hasSource ? 'Compare with the source' : 'Before you keep it'),
          src.url ? h('p', {}, h('a', { class: 'btn small', href: src.url, target: '_blank', rel: 'noopener' }, `Open the article (${src.publisher || 'source'}) ↗`)) : null,
          claimNotes(info.claims), checks, tickNote) : null,
        capHead,
        capBox,
        capFull.length > capShort.length ? h('button', { class: 'btn small', onclick: (e) => { capBox.textContent = capFull; e.target.remove(); } }, 'Show the full caption') : null,
        src.url ? h('p', { class: 'small' }, 'Source: ', h('strong', {}, src.publisher || 'news website'), src.published ? `, ${fmtDate(src.published)}` : '', ' · ',
          h('a', { href: src.url, target: '_blank', rel: 'noopener' }, 'Open the article ↗')) : null)));
  showSlide(0);
}

async function viewTodaySummary() {
  const st = await GET('/api/today');
  const b = st.batch;
  if (!b) { location.hash = '#/'; return; }
  const c = todayCounts(b);
  // the same set the server approves: kept, checked drafts, and Ready posts kept again after they needed a fresh look
  const items = todayItems(b);
  const open = items.filter((it) => !isDone(it) && (!it.decision || needsTick(it)));
  const elig = items.filter((it) => it.decision === 'keep' && it.eligible && it.post && !isDone(it) && !it.changed);
  const skipped = items.filter((it) => it.decision === 'skip');
  const ack = h('input', { type: 'checkbox', id: 'ack' });
  const label = elig.length ? `✓ Approve ${elig.length} post${elig.length === 1 ? '' : 's'}` : 'Nothing to approve';
  const go = h('button', { class: 'btn gold huge', disabled: (!elig.length) || null }, label);
  const out = h('div', { 'aria-live': 'polite' });
  go.onclick = async () => {
    if (!ack.checked) { out.replaceChildren(h('p', { class: 'notice warn', role: 'alert' }, 'Tick the box above first. Nothing has been approved.')); ack.focus({ preventScroll: true }); return; }
    go.disabled = true;
    out.replaceChildren(h('div', { class: 'row' }, h('div', { class: 'spinner small-spin', 'aria-hidden': 'true' }), h('span', {}, 'Making the finished pictures… please keep this page open.')));
    try {
      // exactly what this page shows, in the versions shown: anything that changed since is not approved
      const r = await POST('/api/today/approve', { acknowledged: true,
        items: elig.map((it) => ({ id: it.id, token: it.ack_token, eligible: !!it.eligible })) });
      const res = r.batch.result || {};
      if ((res.failed || []).length) toast(`${res.failed.length} post(s) could not be finished. You can try again.`, 6000);
      location.hash = '#/today/ready';
    } catch (e) { go.disabled = false; out.replaceChildren(errorBox(e)); }
  };
  const strip = (list, why) => h('div', { class: 'strip' }, list.map((it) => h('a', { class: 'strip-item', href: '#/today/review/' + it.id },
    h('img', { src: itemThumb(it), alt: '' }), h('span', {}, it.title), why ? h('span', { class: 'small' }, why(it)) : null)));
  const ackText = h('span', {}, h('strong', {}, `I have looked at every post and slide being approved (${elig.length}):`),
    h('ul', { class: 'ack-points' }, (b.ack_points || []).map((t) => h('li', {}, t))));
  const counts = [elig.length ? `${elig.length} to approve` : '', open.length ? `${open.length} still to review` : '',
    c.ready ? `${c.ready} already ready` : ''].filter(Boolean).join(' · ');
  setView(
    backLink('#/', 'Today'),
    h('h1', {}, 'Ready to approve'),
    flashLine(),
    counts ? h('p', { class: 'counts', role: 'status' }, counts) : null,
    elig.length ? h('div', { class: 'card approve-box' },
      h('label', { class: 'check-line' }, ack, ackText),
      go, out) : h('p', { class: 'notice info' }, 'There is nothing to approve yet.'),
    open.length ? h('p', { class: 'notice warn' }, `${open.length} post${open.length === 1 ? '' : 's'} still to review. `, h('a', { href: '#/today/review/' + open[0].id }, 'Look at them')) : null,
    elig.length ? [h('h2', {}, `Will be approved (${elig.length})`), strip(elig)] : null,
    skipped.length ? [h('h2', {}, `Skipped (${skipped.length})`), h('p', { class: 'small' }, 'Tap one to change your mind.'), strip(skipped)] : null,
    c.ready ? h('p', {}, h('a', { href: '#/today/ready' }, `${c.ready} post${c.ready === 1 ? ' is' : 's are'} already ready →`)) : null);
}

async function viewTodayReady() {
  const st = await GET('/api/today');
  const b = st.batch;
  if (!b) { location.hash = '#/'; return; }
  const ready = b.items.filter((it) => isDone(it) && it.post.status === 'ready');
  const failed = b.items.filter((it) => it.outcome === 'failed' && !it.incomplete);
  const changed = b.items.filter((it) => it.outcome === 'changed' && !it.incomplete);
  const stale = b.items.filter((it) => it.post && it.post.status === 'ready' && it.fresh && !it.incomplete);
  const card = (it, k) => {
    const p = it.post;
    const n = it.slides > 1 ? it.slides : 1;
    const box = h('div', { 'aria-live': 'polite' });
    const dl = downloadControls(p, n, box);
    return h('article', { class: 'ready-card card' },
      h('img', { src: itemThumb(it), alt: 'Finished poster: ' + it.title }),
      h('div', { class: 'ready-body' },
        h('h3', {}, `${k + 1}. ${it.title}`),
        n > 1 ? h('p', { class: 'small' }, `Swipe post: ${n} slides. Post them together, in order.`) : null,
        h('div', { class: 'ready-actions' }, dl.main, copyCaptionBtn(p)),
        lastCopiedMark(p),
        box,
        dl.more.length ? h('details', {}, h('summary', {}, 'More download options'), h('div', { class: 'inner' }, dl.more)) : null));
  };
  setView(
    backLink('#/', 'Today'),
    h('h1', {}, 'Posts ready'),
    ready.length ? h('div', { class: 'ready-lead' }, h('p', {}, h('strong', {}, `${ready.length} ready. `), ONE_AT_A_TIME), deviceLine())
      : h('p', { class: 'notice info' }, 'No posts are ready yet.'),
    failed.length ? h('div', { class: 'notice bad' }, `${failed.length} post${failed.length === 1 ? '' : 's'} could not be finished. `,
      h('button', { class: 'btn small', onclick: async () => { try { await POST('/api/today/approve', { retry: failed.map((it) => it.id) }); route(); } catch (e) { toast(e.message, 5000); } } }, 'Try again')) : null,
    changed.length ? h('p', { class: 'notice warn' }, `${changed.length} post${changed.length === 1 ? ' was' : 's were'} changed after you kept ${changed.length === 1 ? 'it' : 'them'}. `, h('a', { href: '#/today/review/' + changed[0].id }, 'Look again')) : null,
    stale.length ? h('p', { class: 'notice warn' }, stale[0].post.ready_note || 'Some posts need a fresh look.') : null,
    h('div', { class: 'ready-list' }, ready.map(card)),
    ready.length ? h('div', { class: 'row', style: { marginTop: '14px' } },
      h('a', { class: 'btn', href: 'https://business.facebook.com/', target: '_blank', rel: 'noopener' }, 'Open Meta Business Suite ↗'),
      h('span', { class: 'small' }, NOT_POSTED)) : null,
    unfinishedLine(b),
    h('p', { class: 'small' }, 'After posting, open the post in Saved posts and press “Mark as posted”.'));
}

// ------------------------------------------------------------ Help & settings, family tools
function viewMore() {
  const link = (href, ico, title, sub) => h('a', { class: 'big-action', href }, h('span', { class: 'ico', 'aria-hidden': 'true' }, ico), h('span', {}, title, h('small', {}, sub)));
  setView(h('h1', {}, 'Help & settings'),
    h('div', { class: 'home-actions' },
      link('#/help', '❓', 'How to use the app', 'Step-by-step help with the same words as the buttons'),
      link('#/settings', '⚙️', 'Settings', 'Company details, logo, WhatsApp, phone connection, backups'),
      link('#/family', '🧰', 'Family tools', 'The editor, properties, enquiries and more')));
}

async function viewFamily() {
  const held = await GET('/api/family/held');
  const tool = (href, ico, text) => h('a', { class: 'btn tool', href }, h('span', { 'aria-hidden': 'true' }, ico), ' ', text);
  setView(backLink('#/more', 'Help & settings'), h('h1', {}, 'Family tools'),
    h('p', { class: 'small' }, 'Everything that is not part of the daily job lives here.'),
    held.posts.length ? [h('h2', {}, `To finish (${held.posts.length})`), h('div', { class: 'strip' }, held.posts.map((p) => h('a', { class: 'strip-item', href: '#/finish/' + p.id },
      h('img', { src: `/api/posts/${p.id}/thumb?v=${p.thumb_v}`, alt: '' }), h('span', {}, p.title), h('span', { class: 'small' }, p.action))))] : null,
    h('h2', {}, 'Make and change posts'),
    h('div', { class: 'tools' },
      tool('#/suggest', '✨', 'Four ideas (the old idea screen)'),
      tool('#/property', '🏠', 'A property we have (listings)'),
      tool('#/swipe', '🖐', 'Swipe posts library'),
      tool('#/news', '📰', 'Paste a news link'),
      tool('#/trust', '⭐', 'Clients & team (consent)'),
      S.status.designs ? tool('#/artwork', '🎨', 'Artwork for adverts') : null,
      tool('#/developer', '🏢', 'Developer deals')),
    h('h2', {}, 'Leads and replies'),
    h('div', { class: 'tools' },
      tool('#/enquiry', '📞', 'Someone got in touch (find the post)'),
      tool('#/replies', '💬', 'Reply templates'),
      tool('#/week', '📅', 'My week')),
    h('p', { class: 'small' }, 'To change a post’s words, colours, photos or template: open it in Saved posts and press Edit. To make a short video: open a Ready post in Saved posts.'));
}

// What the app noticed about a figure (a lost “up to”, an old period), shown where the person compares it.
function claimNotes(list) {
  const notes = (list || []).flatMap((c) => (c.notes || []).map((n) => `${c.where}: ${n}`));
  return notes.length ? h('ul', { class: 'claim-notes' }, notes.map((n) => h('li', {}, n))) : null;
}

// “When does this offer end?”: one answer, never assumed. Dates and times are Dubai time.
function offerQuestion(offer, fix) {
  const end = offer.end || {};
  let terms = null;
  const matches = offer.renewing ? h('input', { type: 'checkbox', value: 'renewed_terms' }) : null;
  const day = h('input', { type: 'date', id: 'offer-date', 'aria-label': 'Last day of the offer', min: offer.today, value: !offer.needs_terms && (end.date || '') >= offer.today ? end.date : '' });
  const time = h('input', { type: 'time', id: 'offer-time', 'aria-label': 'Time it ends in Dubai (optional)', value: day.value ? end.time || '' : '' });
  const when = h('div', { class: 'row offer-when' }, h('label', { class: 'field' }, 'Last day', day), h('label', { class: 'field' }, 'Time, if stated (Dubai)', time));
  const start = end.choice === 'date' && !day.value ? null : end.choice;
  const pick = (v, text) => h('label', { class: 'check-line' }, h('input', { type: 'radio', name: 'offer-end', value: v, checked: start === v || null, onchange: () => { when.hidden = v !== 'date'; } }), h('span', {}, text));
  when.hidden = start !== 'date';
  const shown = h('div', {});
  const file = h('input', { type: 'file', accept: 'image/*', id: 'offer-terms', onchange: async () => {
    if (!file.files[0]) return;
    const fd = new FormData(); fd.append('file', file.files[0]);
    try {
      terms = (await UPLOAD('/api/developer/upload', fd)).asset.id;
      shown.replaceChildren(h('img', { class: 'review-img', src: `/api/developer/${terms}/original?w=900`, alt: 'Current terms' }), h('p', { class: 'small' }, 'Current terms (private, never posted)'));
    } catch (e) { shown.replaceChildren(errorBox(e)); }
  } });
  const el = h('fieldset', { class: 'offer-end' }, h('legend', {}, 'When does this offer end?'),
    offer.needs_terms ? h('label', { class: 'field' }, 'The developer’s current terms (new flyer, screenshot or photo)', file, shown) : null,
    pick('date', 'On a date'), when,
    pick('none', 'I checked: no end date is stated'),
    pick('unsure', 'Not sure — finish later'),
    matches ? h('div', { class: 'renewal' },
      h('label', { class: 'check-line' }, matches, h('span', {}, 'Our poster and the caption match the developer’s current terms. No old date, price or offer is left on either.')),
      h('p', { class: 'small' }, 'Something old on the poster? ', h('button', { type: 'button', class: 'btn small', onclick: () => fix('cover') }, 'Cover old wording'), ' ',
        h('button', { type: 'button', class: 'btn small', onclick: () => fix('replace') }, 'Use the new flyer instead'))) : null);
  const value = () => {
    const c = el.querySelector('input[name=offer-end]:checked');
    return c ? { choice: c.value, date: day.value || null, time: time.value || null, terms_asset: terms } : null;
  };
  return { el, value, matches, terms: () => terms || end.terms_asset || null };
}

// An older flyer post has no project and developer of its own yet; with them it can be given a permit.
function namesForm(p) {
  const out = h('div', { 'aria-live': 'polite' });
  const inp = (id, value) => h('input', { type: 'text', id, maxlength: '120', autocomplete: 'off', value });
  const project = inp('names-project', p.title === 'Developer poster' ? '' : p.title || ''), developer = inp('names-developer', '');
  const save = h('button', { type: 'button', class: 'btn primary big-btn', onclick: async () => {
    for (const [el, t] of [[project, 'Type the project name.'], [developer, 'Type the developer name.']]) if (!el.value.trim()) { out.replaceChildren(h('p', { class: 'notice warn', role: 'alert' }, t)); el.focus(); return; }
    save.disabled = true;
    try { await POST(`/api/deals/${p.id}/names`, { version: p.version, project: project.value, developer: developer.value }); location.hash = '#/permit/' + p.id; }
    catch (e) { save.disabled = false; out.replaceChildren(errorBox(e)); }
  } }, 'Next: the permit →');
  const original = (p.source || {}).asset_id;
  return h('div', { class: 'grid2 finish' }, original ? h('figure', {}, h('img', { class: 'review-img', src: `/api/developer/${original}/original?w=900`, alt: 'Original developer file' }), h('figcaption', { class: 'small' }, 'The developer’s original (private, never posted)')) : h('div'),
    h('div', {}, h('label', { class: 'field' }, 'Project name', h('span', { class: 'hint' }, 'As printed on the original.'), project), h('label', { class: 'field' }, 'Developer name', h('span', { class: 'hint' }, 'As printed on the original.'), developer), out, save));
}

// What is this post for? Asked only when its words or picture may be about a property; adverts that wait say why.
function finishPurpose(p, back) {
  const out = h('div', { 'aria-live': 'polite' }), asks = p.hold.action === 'Say what this post is for';
  const pick = (kind, title, text) => h('button', { type: 'button', class: 'btn big purpose-btn', onclick: async (e) => {
    const all = e.currentTarget.parentElement.querySelectorAll('button');
    all.forEach((b) => { b.disabled = true; });
    try {
      const q = await POST(`/api/posts/${p.id}/purpose`, { version: p.version, kind });
      if (kind === 'unsure') { toast('Saved. The post waits until someone decides.', 4000); location.hash = back[0]; return; }
      if (!q.hold) toast('Saved ✓');
      if (q.hold) await viewFinish(p.id); else location.hash = '#/post/' + p.id;
    } catch (err) { all.forEach((b) => { b.disabled = false; }); out.replaceChildren(errorBox(err)); out.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  } }, h('strong', {}, title), h('span', { class: 'small' }, text));
  setView(backLink(back[0], back[1]), h('h1', {}, p.title || 'Finish this post'), h('div', { class: 'notice warn', role: 'status' }, p.hold.reason),
    h('div', { class: 'grid2 finish' }, h('figure', {}, h('img', { class: 'review-img', src: `/api/posts/${p.id}/preview?w=720&v=${p.thumb_v}`, alt: 'Our poster' }), h('figcaption', { class: 'small' }, 'Our poster')),
      h('div', {}, h('h2', {}, 'Caption'), h('div', { class: 'caption-box' }, p.caption || '(no caption)'),
        asks ? [h('h2', {}, 'What is this post for?'), h('div', { class: 'purpose-list' }, pick('general', 'General information', 'A guide, an area or the news. It offers no particular property.'), pick('property', 'A specific property', 'A project, home or offer that people can buy or rent.'), pick('unsure', 'Not sure', 'It waits until someone decides.'))] : null, out,
        h('div', { class: 'review-actions' }, p.hold.code === 'purpose' ? h('a', { class: 'btn', href: '#/developer' }, 'Go to Developer deals') : null, h('a', { class: 'btn', href: '#/edit/' + p.id }, 'Change the words'), h('a', { class: 'btn', href: '#/post/' + p.id }, 'Go to this post')))));
}

// The one place to finish a held post: its words, its own checks and the material to compare them with.
// Anyone who has done the checks can press the button. Checking never approves: the post returns to Today.
async function viewFinish(pid) {
  let [p, cl] = await Promise.all([GET('/api/posts/' + pid), GET(`/api/posts/${pid}/checklist`)]);
  const isDev = p.developer;
  const back = isDev ? ['#/developer', 'Developer deals'] : ['#/posts', 'Saved posts'];
  if (p.deal_route === 'direct') { location.replace('#/deal/' + pid); return; }      // it has its own screen
  if (!p.hold) { location.hash = '#/post/' + pid; return; }
  markTab(back[0]);
  if (p.hold.parent) {              // nothing to tick here: the deal it was made from comes first
    setView(backLink(back[0], back[1]), h('h1', {}, p.title || 'Finish this post'), h('div', { class: 'notice warn', role: 'status' }, p.hold.parent),
      p.hold.deal ? h('p', {}, h('a', { class: 'btn primary big-btn', href: '#/deal/' + p.hold.deal }, 'Open that deal →')) : null,
      h('p', {}, h('a', { class: 'btn', href: '#/post/' + pid }, 'Go to this post')));
    return;
  }
  if (p.hold.code.startsWith('art') && !isDevPost(p)) {      // only the picture is wrong: straight to the designs
    setView(backLink(back[0], back[1]), h('h1', {}, p.title || 'Finish this post'), h('div', { class: 'notice warn', role: 'status' }, p.hold.reason),
      h('div', { class: 'row' }, S.status.designs && !(p.composition || {}).slides ? h('a', { class: 'btn primary big-btn', href: '#/design/' + pid }, 'Choose another design →') : null,
        h('a', { class: S.status.designs ? 'btn' : 'btn primary big-btn', href: '#/edit/' + pid }, 'Change the picture in the editor')));
    return;
  }
  if (p.hold.code.startsWith('permit')) {      // the permit comes first; the other checks follow
    const c = p.composition || {}, needsNames = S.status.permits && !p.deal_route && c.layout === 'developer' && !c.slides;
    setView(backLink(back[0], back[1]), h('h1', {}, p.title || 'Finish this post'), flashLine(), h('div', { class: 'notice warn', role: 'status' }, p.hold.reason),
      needsNames ? namesForm(p) : p.deal_route && S.status.permits ? h('p', {}, h('a', { class: 'btn primary big-btn', href: '#/permit/' + pid }, 'Settle the permit →')) : null,
      h('p', {}, h('a', { class: 'btn', href: '#/post/' + pid }, 'Go to this post')));
    return;
  }
  if (p.hold.code === 'purpose' || p.hold.code.startsWith('policy')) { finishPurpose(p, back); return; }
  const general = new Set(['contacts', 'spelling', 'logo', 'images', 'whatsapp', 'permit_needed', 'all_slides']);
  const boxes = cl.items.filter((i) => !general.has(i.id)).map((i) => h('label', { class: 'check-line' }, h('input', { type: 'checkbox', value: i.id }), h('span', {}, i.text)));
  const flyer = (p.composition || {}).layout === 'developer';       // the flyer editor opens only a flyer; slides have their own
  const editHref = (flyer ? '#/developer/' : '#/edit/') + pid;
  const out = h('div', { 'aria-live': 'polite' });
  const caption = p.status === 'posted' ? null : h('textarea', { id: 'finish-caption', rows: 6, class: 'caption-edit' });
  if (caption) caption.value = p.caption || '';
  const dateInp = cl.needs_date ? h('input', { type: 'date', max: todayISO(), id: 'finish-date' }) : null;
  // problems in the picture itself; problems in the caption are fixed in the box on this page
  const problems = (cl.problems || []).filter((x) => !/^(The (caption|news date)|Caption:)/.test(x) && x !== p.hold.reason);
  const addSource = p.hold.code === 'source' && !isDev;
  const link = addSource ? h('input', { type: 'url', id: 'finish-source', placeholder: 'https://…', value: (p.source || {}).url || '' }) : null;
  const from = addSource ? h('input', { type: 'text', placeholder: 'e.g. Dubai Land Department', value: (p.source || {}).publisher || '' }) : null;
  const claimWords = (q) => ((q.claims || {}).compare || []).map((c) => c.where + c.text);
  // Saves what was typed. Returns false when the new words hold a claim that was not on this page to compare.
  const saveWords = async () => {
    const change = {};
    if (caption && caption.value.trim() !== (p.caption || '').trim()) {
      if (!caption.value.trim()) throw new ApiError('The caption cannot be empty.');
      change.caption = caption.value.trim();
    }
    if (link && link.value.trim() && link.value.trim() !== (p.source || {}).url) {
      change.source = Object.assign({}, p.source, { url: link.value.trim(), publisher: from.value.trim() || 'Source' });
    }
    if (!Object.keys(change).length) return true;
    const seen = new Set(claimWords(p));
    p = await PUT('/api/posts/' + pid, { ...change, version: p.version });
    return claimWords(p).every((c) => seen.has(c));
  };
  // an ended offer used again: fix the old artwork, or start from the new flyer. Nothing typed or added is lost.
  const fixOld = async (how) => {
    try {
      const terms = offer.terms();
      if (how === 'replace') {
        if (!terms) { say('Add the developer’s new flyer above first.'); return; }
        const d = await POST('/api/developer/create', { source_asset: terms, project_name: p.title });
        toast('New deal made from the new flyer. The old one stays under “To finish”.', 5000);
        location.hash = '#/finish/' + d.id; return;
      }
      await saveWords();
      if (terms) p = await POST('/api/family/confirm/' + pid, { version: p.version, offer_end: { choice: 'unsure', terms_asset: terms } });
      location.hash = editHref;
    } catch (e) { out.replaceChildren(errorBox(e)); }
  };
  const offer = cl.offer ? offerQuestion(cl.offer, fixOld) : null;
  const notSure = () => offer && (offer.value() || {}).choice === 'unsure';
  const keepUnsure = async () => {
    if (notSure()) p = await POST('/api/family/confirm/' + pid, { version: p.version, offer_end: offer.value() });
  };
  const say = (text) => { out.replaceChildren(h('p', { class: 'notice warn', role: 'alert' }, text)); };
  const done = h('button', { class: 'btn primary big-btn', onclick: async () => {
    const chosen = boxes.map((l) => l.querySelector('input')).filter((i) => i.checked).map((i) => i.value);
    if (notSure()) { later.click(); return; }
    if (chosen.length < boxes.length) { say('Tick each check once you have done it. Not sure? Press “Finish later”.'); return; }
    if (offer && !offer.value()) { say('Please answer: When does this offer end?'); return; }
    if (offer && offer.matches && !offer.matches.checked) { say('Compare our poster and caption with the current terms, then tick that they match.'); return; }
    if (dateInp && !dateInp.value) { say('Enter the date from the article.'); dateInp.focus(); return; }
    done.disabled = true;
    try {
      if (!await saveWords()) {
        sessionStorage.setItem('gep_flash', 'Words saved. They include a figure or an offer: compare it, then tick the checks.');
        route(); return;
      }
      await POST('/api/family/confirm/' + pid, { checked: chosen.concat([...general], offer && offer.matches ? ['renewed_terms'] : []), version: p.version, confirmed_date: dateInp ? dateInp.value : null, offer_end: offer ? offer.value() : null });
      await POST('/api/today/add/' + pid);
      toast('Checked ✓ It is in Today for review.');
      location.hash = '#/';
    } catch (e) { done.disabled = false; out.replaceChildren(errorBox(e)); }
  } }, '✓ Checked – put it in Today');
  const later = h('button', { class: 'btn', onclick: async () => {
    try { await saveWords(); await keepUnsure(); toast('Draft saved.'); location.hash = back[0]; } catch (e) { out.replaceChildren(errorBox(e)); }
  } }, 'Finish later');
  // what to compare with: the current terms when there are newer ones, and every developer file the post shows
  const terms = ((cl.offer || {}).end || {}).terms_asset;
  const originals = [...new Set([terms, ...(p.support && p.support.kind === 'original' ? p.support.assets : [isDev && (p.source || {}).asset_id])])].filter(Boolean);
  const slides = isDev ? ((p.composition || {}).slides || []).length : 0;
  setView(backLink(back[0], back[1]), h('h1', {}, p.title || 'Finish this post'), flashLine(),
    h('div', { class: 'notice warn', role: 'status' }, h('strong', {}, p.hold.action + '. '), p.hold.reason,
      p.hold.code === 'promise' && !p.hold.reason.startsWith('Caption:') ? h('div', { class: 'row' }, h('a', { class: 'btn small', href: editHref }, 'Open the editor')) : null),
    problems.length ? h('div', { class: 'notice bad' }, h('strong', {}, 'Fix this first: '), problems[0],
      h('div', { class: 'row' }, h('a', { class: 'btn small', href: editHref }, 'Open the editor'))) : null,
    h('div', { class: 'grid2 finish' },
      h('div', {},
        [...Array(slides || 1).keys()].map((k) => h('figure', {}, h('img', { src: `/api/posts/${pid}/preview?w=720&v=${p.thumb_v}` + (slides ? `&slide=${k}` : ''), alt: 'Our poster', class: 'review-img' }), h('figcaption', { class: 'small' }, slides ? `Our poster, slide ${k + 1} of ${slides}` : 'Our poster'))),
        originals.map((a) => h('figure', {}, h('img', { src: `/api/developer/${a}/original?w=900`, alt: 'Original developer file', class: 'review-img' }), h('figcaption', { class: 'small' }, (a === terms ? 'The developer’s current terms' : 'The developer’s original') + ' (private, never posted)'))),
        !isDev && p.source ? sourceBox(p.source.url || p.source.stories ? p.source : null, null) : null),
      h('div', {},
        caption ? h('label', { class: 'field' }, 'Caption', h('span', { class: 'hint' }, 'Do not add our phone number: the app adds how to reach us.'), caption) : null,
        link ? [h('label', { class: 'field' }, 'Link to the source', link), h('label', { class: 'field' }, 'Who published it', from)] : null,
        dateInp ? h('label', { class: 'field' }, 'Article date (from the source)', dateInp) : null,
        claimNotes((p.claims || {}).compare),
        boxes,
        offer ? offer.el : null,
        out,
        h('div', { class: 'review-actions' }, done, later),
        h('p', { class: 'small' }, h('a', { href: editHref }, flyer ? 'Cover or crop part of the flyer' : 'Change the poster in the editor'),
          isDev && p.status === 'draft' ? [' · ', h('a', { href: '#/developer', onclick: async (e) => { e.preventDefault(); await DEL('/api/posts/' + pid); toast('Moved to Deleted posts.'); location.hash = '#/developer'; } }, 'Remove this deal')] : null))));
}

// boot
route();
