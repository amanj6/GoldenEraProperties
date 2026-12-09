/* Golden Era Posters – away mode on the phone (loaded before app.js).
 *
 * Decides where each request goes:
 *   laptop on  -> the laptop, as always (and the phone quietly keeps a fresh copy);
 *   laptop off -> the phone's own engine (static/phone/engine-worker.mjs).
 * Away mode needs the secure https address (Tailscale), because phones only allow
 * offline storage on secure pages. On the plain home-Wi-Fi address nothing changes.
 */
(function () {
  'use strict';
  const LS = window.localStorage;
  const TEST = LS.getItem('gep_phone_test') === '1'; // developers: try away mode on http://localhost
  const supported = 'serviceWorker' in navigator && window.isSecureContext && typeof Worker !== 'undefined' &&
    (location.protocol === 'https:' || TEST);

  const NET = {
    supported,
    mode: 'laptop',          // 'laptop' | 'away' | 'syncing'
    ready: LS.getItem('gep_away_ready') === '1',
    lastSync: LS.getItem('gep_last_sync'),
    pending: null,           // {rows, files, posts} while away
    message: null,
    isPhone: null,
  };
  window.GEP_NET = NET;

  // ------------------------------------------------------------------ engine
  let worker = null;
  let engineStart = null;
  let jobId = 0;
  const jobs = new Map();

  function job(type, data = {}, transfer = []) {
    if (!worker) {
      worker = new Worker('/static/phone/engine-worker.mjs', { type: 'module' });
      worker.onmessage = (ev) => {
        const j = jobs.get(ev.data.id);
        if (!j) return;
        jobs.delete(ev.data.id);
        ev.data.ok ? j.resolve(ev.data.result) : j.reject(new Error(ev.data.error));
      };
      worker.onerror = (ev) => { for (const j of jobs.values()) j.reject(new Error(ev.message || 'engine error')); jobs.clear(); };
    }
    return new Promise((resolve, reject) => {
      const id = ++jobId;
      jobs.set(id, { resolve, reject });
      worker.postMessage({ id, type, ...data }, transfer);
    });
  }

  function engine() {
    if (!engineStart) {
      engineStart = job('init').then((r) => { NET.ready = !!r.ready; return r; })
        .catch((e) => { engineStart = null; throw e; });
    }
    return engineStart;
  }

  async function engineFetch(url, opts) {
    const req = new Request(url, opts);
    const body = ['GET', 'HEAD'].includes(req.method) ? null : await req.arrayBuffer();
    await engine();
    if (!NET.ready) throw new Error('This phone has no copy of your posts yet. Open the app once while the laptop is on.');
    const r = await job('request', { method: req.method, url: req.url, headers: [...req.headers], body },
      body ? [body] : []);
    if (req.method !== 'GET') refreshPending();
    return new Response([101, 204, 205, 304].includes(r.status) ? null : r.body, { status: r.status, headers: r.headers });
  }

  // ------------------------------------------------------------------ laptop
  async function laptopFetch(url, opts = {}, ms = 0) {
    const headers = new Headers(opts.headers || {});
    headers.set('x-gep-direct', '1');
    const ctl = new AbortController();
    const t = ms ? setTimeout(() => ctl.abort(), ms) : null;
    try {
      return await fetch(url, { ...opts, headers, credentials: 'same-origin', signal: ctl.signal });
    } finally { if (t) clearTimeout(t); }
  }

  async function ping() {
    try {
      const r = await laptopFetch('/api/status', {}, 5000);
      return r.ok ? await r.json() : null;
    } catch (e) { return null; }
  }

  // ------------------------------------------------------------------ mode
  let started = null;
  async function start() {
    if (!supported) return;
    try {
      await navigator.serviceWorker.register('/sw.js', { scope: '/' });
      if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
    } catch (e) { console.warn('Away mode not available:', e); }
    const st = await ping();
    if (st) {
      NET.isPhone = !st.is_laptop || TEST;
      if (NET.isPhone && st.paired) setTimeout(() => syncNow({ quiet: true }), 1500);
    } else if (NET.ready) {
      goAway();
    }
  }

  function setMode(mode) {
    NET.mode = mode;
    draw();
  }

  function goAway() {
    if (NET.mode === 'away') return;
    setMode('away');
    engine().then(refreshPending).catch((e) => { NET.message = e.message; draw(); });
  }

  async function refreshPending() {
    if (NET.mode !== 'away') return;
    try { NET.pending = await job('pending'); } catch (e) { /* not important */ }
    draw();
  }

  let syncing = null;
  async function syncNow({ quiet = false } = {}) {
    if (!supported) return { ok: false, message: 'Away mode needs the secure (https) address of the app.' };
    if (syncing) return syncing;
    syncing = (async () => {
      const wasAway = NET.mode === 'away';
      const st = await ping();
      if (!st) {
        if (!quiet) NET.message = 'The laptop could not be reached. Is it on, with the app and Tailscale running?';
        draw();
        return { ok: false, message: NET.message };
      }
      if (!st.paired) {
        NET.message = 'Please connect this phone with the PIN first.';
        if (wasAway) setMode('laptop');
        draw();
        return { ok: false, message: NET.message };
      }
      setMode('syncing');
      try {
        await engine();
        const { report } = await job('sync');
        NET.ready = true;
        NET.lastSync = new Date().toISOString();
        LS.setItem('gep_away_ready', '1');
        LS.setItem('gep_last_sync', NET.lastSync);
        NET.pending = null;
        NET.message = describe(report);
        setMode('laptop');
        if (NET.message) setTimeout(() => { NET.message = null; draw(); }, 12000);
        if (wasAway) window.dispatchEvent(new HashChangeEvent('hashchange'));
        return { ok: true, message: NET.message, report };
      } catch (e) {
        NET.message = 'Could not finish sending: ' + e.message + ' Your phone changes are safe and will be sent next time.';
        setMode(wasAway ? 'away' : 'laptop');
        return { ok: false, message: NET.message };
      }
    })();
    try { return await syncing; } finally { syncing = null; }
  }

  function describe(report) {
    if (!report) return null;
    const parts = [];
    const n = (report.things || 0) + report.files;
    if (n) parts.push(`✅ Sent ${n} change${n === 1 ? '' : 's'} from the phone to the laptop.`);
    if (report.copies && report.copies.length) {
      const what = report.copies.join(', ');
      parts.push(`${what.charAt(0).toUpperCase() + what.slice(1)} ${report.copies.length === 1 ? 'was' : 'were'} changed on both the phone and the laptop, so both versions are kept: the phone’s is marked “(phone copy)” in My posts.`);
    }
    if (report.kept_laptop && report.kept_laptop.length) {
      parts.push(`Kept the laptop's version of ${report.kept_laptop.join(', ')} (changed in both places).`);
    }
    return parts.join(' ') || null;
  }

  // Every request from the app (and the pictures, through the service worker) comes here.
  NET.fetch = async function (url, opts = {}) {
    if (!started) started = start();
    await started;
    const method = (opts.method || 'GET').toUpperCase();
    if (NET.mode === 'syncing') await syncing;
    if (NET.mode === 'away') return engineFetch(url, opts);
    try {
      return await laptopFetch(url, opts, 60000);
    } catch (e) {
      if (!supported || !NET.ready || !NET.isPhoneOrUnknown()) throw e;
      goAway();
      if (method === 'GET') return engineFetch(url, opts);
      throw new Error('The laptop stopped answering, so this phone now works on its own. Please tap that button again.');
    }
  };
  NET.isPhoneOrUnknown = () => NET.isPhone !== false;
  NET.syncNow = syncNow;
  NET.tryLaptop = () => syncNow();

  if (supported) {
    navigator.serviceWorker.addEventListener('message', async (ev) => {
      const d = ev.data;
      if (!d || d.type !== 'gep-relay' || !ev.ports[0]) return;
      const port = ev.ports[0];
      try {
        const r = await NET.fetch(d.url, { method: d.method, headers: d.headers.filter(([k]) => k !== 'x-gep-direct'), body: d.body || undefined });
        const body = await r.arrayBuffer();
        port.postMessage({ status: r.status, headers: [...r.headers], body }, [body]);
      } catch (e) {
        port.postMessage({ error: e.message });
      }
    });
    navigator.serviceWorker.startMessages();
    // check again whenever the app comes back to the front
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && NET.ready && !(NET.isEditing && NET.isEditing())) {
        syncNow({ quiet: true });
      }
    });
    setInterval(() => { if (NET.mode === 'laptop' && NET.isPhone && document.visibilityState === 'visible') syncNow({ quiet: true }); }, 5 * 60 * 1000);
    started = start();
  }

  // ------------------------------------------------------------------ banner
  function draw() {
    let bar = document.getElementById('awayBar');
    if (!bar) {
      if (!document.body) { document.addEventListener('DOMContentLoaded', draw, { once: true }); return; }
      bar = document.createElement('div');
      bar.id = 'awayBar';
      bar.setAttribute('role', 'status');
      const header = document.querySelector('.topbar');
      header ? header.after(bar) : document.body.prepend(bar);
    }
    bar.replaceChildren();
    bar.className = 'away-bar';
    const text = (t) => bar.append(Object.assign(document.createElement('span'), { textContent: t }));
    const button = (label, fn) => {
      const b = Object.assign(document.createElement('button'), { className: 'btn small', textContent: label });
      b.onclick = fn;
      bar.append(b);
    };
    if (NET.mode === 'syncing') {
      bar.classList.add('busy');
      text('🔄 Bringing the phone and the laptop in step… please wait a moment.');
    } else if (NET.mode === 'away') {
      bar.classList.add('away');
      const p = NET.pending;
      const n = p ? p.things + p.files : 0;
      text('📴 Laptop off – working on this phone. ' + (n ? `${n} change${n === 1 ? '' : 's'} will be sent when the laptop is on.` : 'Everything you make is saved on this phone.'));
      button('Try the laptop again', () => syncNow());
      if (NET.message) text(' ' + NET.message);
    } else if (NET.message) {
      bar.classList.add('done');
      text(NET.message);
    } else {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
  }
  NET.draw = draw;
})();
