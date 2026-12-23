// Runs the phone's offline engine in real Pyodide under Node (same files the phone uses).
// Usage: node tests/phone/engine_in_pyodide.mjs <bundle.zip> <scratch-dir>
import { loadPyodide } from '../../static/phone/pyodide/pyodide.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const indexURL = path.resolve(here, '../../static/phone/pyodide') + '/';
const [bundlePath] = process.argv.slice(2);
const t0 = Date.now();
const py = await loadPyodide({ indexURL });
await py.loadPackage(['pillow', 'fastapi', 'pydantic', 'starlette', 'anyio', 'httpx'], { messageCallback: () => {} }).catch(e => { console.error('loadPackage', e.message); });
console.log('pyodide ready', Date.now() - t0, 'ms');
py.FS.mkdirTree('/gep');
py.FS.writeFile('/gep/bundle.zip', fs.readFileSync(bundlePath));
let out;
try { out = await py.runPythonAsync(`
import zipfile, sys, os, json, time
zipfile.ZipFile('/gep/bundle.zip').extractall('/gep/root')
sys.path[:0] = ['/gep/root', '/gep/root/site']
os.environ.update(GEP_PHONE='1', GEP_DATA_DIR='/data/work', GEP_MY_PHOTOS_DIR='/data/work/my-photos', GEP_SECRETS_DIR='/data/secrets')
t=time.time()
from app import phone
res = {'import_s': round(time.time()-t,2)}
async def call(m, u, body=None):
    hdr = [('content-type','application/json')] if body is not None else []
    r = await phone.handle(m, u, hdr, json.dumps(body).encode() if body is not None else None)
    return r
r = await call('GET','/api/status'); res['status'] = (r['status'], json.loads(r['body'])['away'])
t=time.time(); r = await call('POST','/api/suggest', {}); s = json.loads(r['body'])
res['suggest'] = (r['status'], s.get('news',{}).get('state'), len(s.get('ideas',[])), round(time.time()-t,2))
comp = s['ideas'][0]['composition']
t=time.time(); r = await call('POST','/api/render', {'composition': comp, 'width': 540}); 
res['render'] = (r['status'], len(r['body']), round(time.time()-t,2))
# R1: the phone engine draws the same shared contact footer, on a poster and on an inner slide
from app.render import engine as _eng
from app import db as _db
_s = _db.get_settings()
_im, _info = _eng.render(comp, _s)
_slides = {'layout': 'cover', 'palette': 'navy_gold', 'brand_level': 'light', 'slides': [{'layout': 'cover', 'text': {'headline': 'A'}}, {'layout': 'step', 'show_footer': False, 'text': {'headline': 'B'}}, {'layout': 'end', 'text': {}}]}
_im2, _info2 = _eng.render_slide(_slides, 1, _s)
_im3, _info3 = _eng.render({'layout': 'developer', 'source_asset': 'missing', 'format': 'portrait', 'palette': 'navy_gold'}, _s)
res['footer'] = {'size': list(_im.size), 'h': _info['footer']['h'], 'type_px': _eng.FOOTER_TYPE_PX, 'drawn_px': _info['footer']['size'], 'texts': _info['footer']['texts'], 'inner_texts': _info2['footer']['texts'], 'developer_texts': _info3['footer']['texts']}
r = await call('POST','/api/posts', {'composition': comp, 'title': 'Phone test', 'caption': 'hi'})
pid = json.loads(r['body']).get('id'); res['create'] = (r['status'], pid)
r = await call('GET', f'/api/posts/{pid}/thumb'); res['thumb'] = (r['status'], r['body'][:3])
r3 = []
for lay, txt in (('bigword', {'figure': 'SOLD', 'headline': 'In Dubai Marina'}), ('ask_expert', {'headline': 'Off-plan or ready?', 'body': 'It depends.', 'name': 'R J'}),
                 ('market_notes', {'period': 'Nov 2026', 'figure': '5%', 'source_line': 'Source: X'}), ('listing', {'kicker': 'For rent', 'headline': '2-bed apartment'})):
    c2 = dict(comp, layout=lay, text=txt, brand_level='light'); c2.pop('slides', None)
    r = await call('POST','/api/render', {'composition': c2, 'width': 400}); r3.append(r['status'])
r = await call('POST','/api/enquiries', {'channel': 'call', 'who': 'buyer'}); r3.append(r['status'])
r = await call('GET','/api/enquiries'); r3.append(json.loads(r['body'])['summary']['total'])
res['round3'] = r3
r = await call('GET','/api/admin/network'); res['admin'] = r['status']
r = await call('POST', f'/api/posts/{pid}/video'); res['video'] = (r['status'], json.loads(r['body'])['detail'][:40])
# 0B: Today works on the phone (offline), and the phone never marks a post Posted without a
# laptop-confirmed export of that exact version
tt = []
r = await call('POST', '/api/today/prepare', {}); tt.append(r['status'])
items = json.loads(r['body'])['batch']['items']; tt.append(len(items) > 0)
r = await call('POST', f"/api/today/items/{items[0]['id']}/open"); tt.append(r['status'])
r = await call('POST', f"/api/today/items/{items[0]['id']}/open"); tt.append(r['status'])
from app import posts as _posts
tt.append(len([p for p in _posts.list_posts() if (p.get('review') or {}).get('today_item') == items[0]['id']]))
# Typed words need one answer first; the phone engine has the same rule and the same request
assert (_posts.purpose_hold(_posts.get(pid)) or {}).get('code') == 'purpose'
r = await call('POST', f'/api/posts/{pid}/purpose', {'version': _posts.get(pid)['version'], 'kind': 'general'}); assert r['status'] == 200
_p = _posts.get(pid)
_db.update('posts', 'id', pid, {'status': 'ready', 'export_file': 'exports/x.png', 'version': _p['version'] + 1,
                                'review': dict(_p['review'] or {}, render_version=_eng.RENDER_VERSION)})
r = await call('POST', f'/api/posts/{pid}/posted', {}); tt.append(r['status']); tt.append('laptop' in json.loads(r['body'])['detail'])
_db.execute('CREATE TABLE IF NOT EXISTS laptop_exports (post_id TEXT PRIMARY KEY, version INTEGER, state TEXT)')
_db.execute('INSERT INTO laptop_exports VALUES(?,?,?)', (pid, _posts.get(pid)['version'], 'current'))
r = await call('POST', f'/api/posts/{pid}/posted', {}); tt.append(r['status'])
res['today_phone'] = tt
json.dumps(res, default=str)
`); } catch (e) { console.error('PYTHON ERROR:', String(e.message).slice(-3000)); process.exit(1); }
console.log(out);
console.log('total', Date.now() - t0, 'ms');
