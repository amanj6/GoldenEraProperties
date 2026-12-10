// Runs static/phone/engine-worker.mjs's Python calls the way the worker makes them
// (handle_js / push_body_js / take_snapshot_js), in real Pyodide under Node.
// Usage: node tests/phone/worker_in_node.mjs <bundle.zip> <snapshot.zip>
import { loadPyodide } from '../../static/phone/pyodide/pyodide.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const [bundlePath, snapPath] = process.argv.slice(2);
const py = await loadPyodide({ indexURL: path.resolve(here, '../../static/phone/pyodide') + '/' });
await py.loadPackage(['pillow', 'fastapi', 'pydantic', 'starlette', 'anyio', 'httpx'], { messageCallback: () => {} });
py.FS.mkdirTree('/gep');
py.FS.writeFile('/gep/bundle.zip', fs.readFileSync(bundlePath));
py.runPython(`
import os, sys, zipfile
zipfile.ZipFile('/gep/bundle.zip').extractall('/gep/root')
sys.path[:0] = ['/gep/root', '/gep/root/site']
os.environ.update(GEP_PHONE='1', GEP_DATA_DIR='/data/work', GEP_MY_PHOTOS_DIR='/data/work/my-photos',
                  GEP_BASE_DIR='/data/base', GEP_SECRETS_DIR='/data/no-secrets')
os.makedirs('/data/work', exist_ok=True)
`);
const phone = py.pyimport('app.phone');
const toJs = (p) => (p == null ? null : p.toJs({ dict_converter: Object.fromEntries, create_proxies: false }));
const check = (cond, msg) => { if (!cond) { console.error('FAIL', msg); process.exit(1); } console.log('ok', msg); };

check(phone.ready() === false, 'not ready before the first copy');
toJs(phone.take_snapshot_js(new Uint8Array(fs.readFileSync(snapPath))));
check(phone.ready() === true, 'ready after the copy');
let r = toJs(await phone.handle_js('GET', '/api/posts', '[]', null));
check(r.status === 200 && r.body instanceof Uint8Array, 'posts list answered with bytes');
const posts = JSON.parse(new TextDecoder().decode(r.body)).posts;
check(posts.length >= 1, `posts from the laptop copy (${posts.length})`);
const p = posts[0];
r = toJs(await phone.handle_js('PUT', `/api/posts/${p.id}`, JSON.stringify([['content-type', 'application/json']]),
  new TextEncoder().encode(JSON.stringify({ caption: 'Changed in Pyodide', version: p.version }))));
check(r.status === 200, 'edit on the phone');
r = toJs(await phone.handle_js('GET', `/api/posts/${p.id}/thumb`, '[]', null));
check(r.status === 200 && r.body[0] === 0xff, 'thumbnail drawn on the phone');
// an upload through a real multipart form, like the app sends
const form = new FormData();
form.append('file', new Blob([fs.readFileSync(path.resolve(here, '../../photos/landmarks/dubai-marina-yachts.jpg'))], { type: 'image/jpeg' }), 'boat.jpg');
form.append('area', 'Dubai Marina');
form.append('permission', 'true');
const req = new Request('http://x/api/photos/upload', { method: 'POST', body: form });
r = toJs(await phone.handle_js('POST', '/api/photos/upload', JSON.stringify([['content-type', req.headers.get('content-type')]]),
  new Uint8Array(await req.arrayBuffer())));
check(r.status === 200, 'own photo upload on the phone: ' + new TextDecoder().decode(r.body).slice(0, 80));
const pend = toJs(phone.pending());
check(pend.posts === 1 && pend.files === 1, 'pending: 1 post, 1 photo');
const body = toJs(phone.push_body_js());
check(body && body.body instanceof Uint8Array && body.content_type.startsWith('multipart/form-data'), 'push form ready');
fs.writeFileSync(process.argv[4] || '/dev/null', body.body);
fs.writeFileSync((process.argv[4] || '/dev/null') + '.type', body.content_type);
console.log('ALL OK');
