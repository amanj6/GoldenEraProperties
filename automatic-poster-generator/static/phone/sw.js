/* Golden Era Posters – service worker for the phone's away mode.
 * Served by the laptop at /sw.js with the version and file list filled in.
 *
 * - Keeps a copy of the app (pages, scripts, fonts, Dubai photos, Python engine)
 *   so it opens even when the laptop is off.
 * - Every /api/ request is handed to the open app page (static/phone/away.js),
 *   which sends it to the laptop or, when the laptop is off, to the phone's own
 *   engine. Requests marked "x-gep-direct" go straight to the network.
 */
const VERSION = '__VERSION__';
const FILES = __FILES__;
const CACHE = 'gep-' + VERSION;
const NO_BODY = new Set([101, 204, 205, 304]);

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    // one at a time: phones on weak Wi-Fi cope better than with 25 downloads at once
    for (const url of FILES) {
      const r = await fetch(new Request(url, { cache: 'reload', headers: { 'x-gep-direct': '1' } }));
      if (!r.ok) throw new Error('Could not store ' + url);
      await cache.put(url, r);
    }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key.startsWith('gep-') && key !== CACHE) await caches.delete(key);
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || req.headers.get('x-gep-direct')) return;
  if (url.pathname.startsWith('/api/')) { event.respondWith(relay(event)); return; }
  if (req.mode === 'navigate') { event.respondWith(page(req)); return; }
  if (req.method === 'GET' && (url.pathname.startsWith('/static/') || url.pathname.startsWith('/phone/'))) {
    event.respondWith(stored(req));
  }
});

async function stored(req) {
  const hit = await caches.match(req, { ignoreSearch: true, cacheName: CACHE });
  return hit || fetch(req);
}

async function page(req) {
  // the laptop's page when it answers quickly, otherwise the stored copy
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 4000);
    const r = await fetch(req, { signal: ctl.signal });
    clearTimeout(t);
    if (r.ok) return r;
  } catch (e) { /* laptop off */ }
  return (await caches.match('/', { cacheName: CACHE })) || new Response(
    '<h1>Golden Era Posters</h1><p>The laptop is off and this phone has no stored copy of the app yet. ' +
    'Open the app once while the laptop is on.</p>', { status: 503, headers: { 'content-type': 'text/html' } });
}

async function relay(event) {
  const req = event.request;
  let client = event.clientId ? await self.clients.get(event.clientId) : null;
  if (!client) client = (await self.clients.matchAll({ type: 'window' }))[0];
  if (!client) return fetch(req);
  const body = ['GET', 'HEAD'].includes(req.method) ? null : await req.arrayBuffer();
  const ch = new MessageChannel();
  const answer = new Promise((resolve, reject) => {
    ch.port1.onmessage = (m) => resolve(m.data);
    setTimeout(() => reject(new Error('no answer')), 180000);
  });
  client.postMessage({ type: 'gep-relay', method: req.method, url: req.url, headers: [...req.headers], body },
    body ? [ch.port2, body] : [ch.port2]);
  try {
    const r = await answer;
    if (r.error) {
      return new Response(JSON.stringify({ detail: r.error }), { status: 503, headers: { 'content-type': 'application/json' } });
    }
    return new Response(NO_BODY.has(r.status) ? null : r.body, { status: r.status, headers: r.headers });
  } catch (e) {
    return new Response(JSON.stringify({ detail: 'The app did not answer. Please try again.' }),
      { status: 503, headers: { 'content-type': 'application/json' } });
  }
}
