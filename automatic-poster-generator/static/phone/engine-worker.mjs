// The phone's own engine for away mode: the app's Python code running in a
// background worker (Pyodide). Data lives in /data, kept in the phone's storage.
// One job at a time, so a sync can never mix with an edit.
import { loadPyodide } from './pyodide/pyodide.mjs';

const PACKAGES = ['pillow', 'fastapi', 'pydantic', 'starlette', 'anyio', 'httpx'];
let py = null;
let phone = null;
let queue = Promise.resolve();
let saveTimer = null;

function oneAtATime(fn) {
  const run = queue.then(fn, fn);
  queue = run.catch(() => {});
  return run;
}

function syncfs(populate) {
  return new Promise((resolve, reject) => py.FS.syncfs(populate, (err) => (err ? reject(err) : resolve())));
}

async function save() {
  clearTimeout(saveTimer);
  await syncfs(false);
}

function saveSoon() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => oneAtATime(save), 1500);
}

const toJs = (p) => {
  if (p === null || p === undefined) return null;
  const v = p.toJs({ dict_converter: Object.fromEntries, create_proxies: false });
  if (p.destroy) p.destroy();
  return v;
};

async function init() {
  if (phone) return { ready: phone.ready() };
  py = await loadPyodide({ indexURL: new URL('./pyodide/', import.meta.url).href });
  await py.loadPackage(PACKAGES, { messageCallback: () => {} });
  const r = await fetch('/phone/bundle.zip');
  if (!r.ok) throw new Error('The app files are missing on this phone.');
  py.FS.mkdirTree('/gep');
  py.FS.writeFile('/gep/bundle.zip', new Uint8Array(await r.arrayBuffer()));
  py.FS.mkdirTree('/data');
  py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data');
  await syncfs(true);
  py.runPython(`
import os, sys, zipfile, shutil
shutil.rmtree('/gep/root', ignore_errors=True)
zipfile.ZipFile('/gep/bundle.zip').extractall('/gep/root')
os.remove('/gep/bundle.zip')
sys.path[:0] = ['/gep/root', '/gep/root/site']
os.environ.update(GEP_PHONE='1', GEP_DATA_DIR='/data/work', GEP_MY_PHOTOS_DIR='/data/work/my-photos',
                  GEP_BASE_DIR='/data/base', GEP_SECRETS_DIR='/data/no-secrets')
os.makedirs('/data/work', exist_ok=True)
`);
  phone = py.pyimport('app.phone');
  return { ready: phone.ready() };
}

async function request({ method, url, headers, body }) {
  const u = new URL(url, self.location.origin);
  const res = await phone.handle_js(method, u.pathname + u.search, JSON.stringify(headers || []),
    body ? new Uint8Array(body) : null);
  const out = toJs(res);
  if (method === 'GET' || method === 'HEAD') saveSoon(); else await save();
  const buf = out.body.buffer.slice(out.body.byteOffset, out.body.byteOffset + out.body.byteLength);
  return { status: out.status, headers: out.headers, body: buf };
}

async function direct(url, opts = {}) {
  const r = await fetch(url, { ...opts, credentials: 'same-origin', headers: { ...(opts.headers || {}), 'x-gep-direct': '1' } });
  if (r.status === 401) throw new Error('This phone needs the PIN again: open Settings on the laptop, then enter the PIN here.');
  if (!r.ok) {
    let msg = `The laptop answered with an error (${r.status}).`;
    try { msg = (await r.json()).detail || msg; } catch (e) { /* not json */ }
    throw new Error(msg);
  }
  return r;
}

async function sync() {
  // 1) send the phone's changes (nothing is replaced until the laptop has them)
  let report = null;
  const body = toJs(phone.push_body_js());
  if (body) {
    const r = await direct('/api/sync/push', { method: 'POST', headers: { 'content-type': body.content_type }, body: body.body });
    report = await r.json();
  }
  // 2) take a fresh copy of everything from the laptop (pictures come in batches)
  for (let round = 0; round < 200; round++) {
    const have = JSON.parse(phone.have_files());
    const r = await direct('/api/sync/snapshot', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ have }) });
    const snap = new Uint8Array(await r.arrayBuffer());
    const got = toJs(phone.take_snapshot_js(snap));
    await save();
    if (!got.partial) break;
  }
  return { report, ready: phone.ready() };
}

const handlers = {
  init: () => init(),
  request: (m) => request(m),
  pending: () => toJs(phone.pending()),
  sync: () => sync(),
};

self.onmessage = async (ev) => {
  const { id, type } = ev.data;
  try {
    if (!handlers[type]) throw new Error('unknown job ' + type);
    const result = await oneAtATime(() => (type === 'init' || phone ? handlers[type](ev.data) : init().then(() => handlers[type](ev.data))));
    const transfer = result && result.body instanceof ArrayBuffer ? [result.body] : [];
    self.postMessage({ id, ok: true, result }, transfer);
  } catch (e) {
    self.postMessage({ id, ok: false, error: String((e && e.message) || e).slice(-600) });
  }
};
