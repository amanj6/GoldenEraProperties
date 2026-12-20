"""Runs the phone's offline engine in real Pyodide (the same runtime the phone uses),
through Node.js. Skipped when Node.js is not installed."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app import phone_assets

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not NODE, reason="Node.js is not installed")


def run(script, *args):
    r = subprocess.run([NODE, str(ROOT / "tests" / "phone" / script), *map(str, args)],
                       capture_output=True, text=True, timeout=240)
    return r.returncode, r.stdout + r.stderr[-3000:]


def test_engine_answers_like_the_laptop(tmp_path):
    bundle = tmp_path / "bundle.zip"
    bundle.write_bytes(phone_assets.bundle())
    code, out = run("engine_in_pyodide.mjs", bundle)
    assert code == 0, out
    assert '"status": [200, true]' in out and '"admin": 403' in out and '"away"' in out
    assert '"round3": [200, 200, 200, 200, 200, 1]' in out, out
    assert '"today_phone": [200, true, 200, 200, 1, 400, true, 200]' in out, out
    import json
    res = json.loads(next(ln for ln in out.splitlines() if ln.startswith("{")))
    foot = res["footer"]
    from app.render import engine
    assert foot["size"] == [1080, 1350] and foot["h"] > 0
    assert foot["type_px"] == foot["drawn_px"] == engine.FOOTER_TYPE_PX      # the phone uses the chosen size
    for c in ("+971 50 150 8601", "info@goldeneraproperties.com", "https://goldeneraproperties.com"):
        assert c in foot["texts"] and c in foot["inner_texts"] and c in foot["developer_texts"], foot


def test_phone_cycle_in_pyodide_reaches_the_laptop(tmp_path, client):
    comp = client.post("/api/suggest", json={"seed": 1}).json()["ideas"][0]["composition"]
    client.post("/api/posts", json={"composition": comp, "title": "From laptop"})
    snap, bundle, push = tmp_path / "snap.zip", tmp_path / "bundle.zip", tmp_path / "push.bin"
    snap.write_bytes(client.post("/api/sync/snapshot", json={}).content)
    bundle.write_bytes(phone_assets.bundle())
    code, out = run("worker_in_node.mjs", bundle, snap, push)
    assert code == 0 and "ALL OK" in out, out
    from app.content import photos
    r = client.post("/api/sync/push", content=push.read_bytes(),
                    headers={"content-type": Path(str(push) + ".type").read_text()})
    assert r.status_code == 200 and r.json()["applied"] >= 1 and r.json()["files"] == 1
    assert [p["caption"] for p in client.get("/api/posts").json()["posts"]] == ["Changed in Pyodide"]
    assert list(photos.MY_DIR.rglob("boat-*.jpg"))
