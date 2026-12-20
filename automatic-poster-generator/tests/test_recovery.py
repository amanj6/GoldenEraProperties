"""B6: recovery when a swipe post's middle slide is missing. A backup whose own list of files
simply lacks slide 2 (an old or partial copy) is refused unless the owner explicitly accepts
missing pictures; after an accepted restore the post is never offered as Ready, no partial
carousel can be downloaded or posted, and nothing is redrawn. Synthetic data only."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app import backup, config, db, posts
from app.content import photos
from app.render import engine
from tests.helpers import carousel_comp, comp_for
from tests.test_r2 import _jpeg, _logo_png, approve, data_listing, download, make, ready

ROOT = Path(__file__).resolve().parent.parent


def _without_middle_slide(good: Path, out: Path, car: dict) -> Path:
    """The same backup, with slide 02 left out of both the files and the manifest."""
    with zipfile.ZipFile(good) as zf:
        items = {n: zf.read(n) for n in zf.namelist()}
    gone = f"{car['export_file']}/02.png"
    items.pop(gone)
    man = json.loads(items["manifest.json"])
    man["files"].pop(gone)
    items["manifest.json"] = json.dumps(man).encode()
    with zipfile.ZipFile(out, "w") as zf:
        for n, b in items.items():
            zf.writestr(n, b)
    return out


def _photos_listing() -> dict:
    root = photos.MY_DIR
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()} if root.exists() else {}


@pytest.fixture
def scene(client, tmp_path):
    client.post("/api/logo", files={"file": ("logo.png", _logo_png(), "image/png")})
    photos.MY_DIR.mkdir(parents=True, exist_ok=True)
    (photos.MY_DIR / "office.jpg").write_bytes(_jpeg((200, 150), (10, 120, 60)))
    src = {"publisher": "Example News", "url": "https://example.test/a", "published": "2026-12-01"}
    car = ready(client, carousel_comp(4), caption="Swipe caption we wrote.")
    one = ready(client, comp_for("editorial"), caption="Single caption.", source=src)
    good = backup.make_backup(tmp_path / "out")
    bad = _without_middle_slide(good, tmp_path / "partial.zip", car)
    return {"car": car, "one": one, "good": good, "bad": bad, "one_bytes": download(client, one["id"]).content,
            "logo": db.get_settings()["logo_asset_id"], "src": src}


def test_missing_middle_slide_is_refused_without_changing_anything(client, scene):
    before, before_photos = data_listing(), _photos_listing()
    with pytest.raises(backup.RestoreError, match="does not contain 1 picture"):
        backup.restore(scene["bad"])
    assert data_listing() == before and _photos_listing() == before_photos
    assert not list(config.DATA_DIR.parent.glob("data_before_restore_*"))


def test_accepted_incomplete_restore_never_offers_a_partial_carousel(client, scene, monkeypatch, tmp_path):
    db.execute("DELETE FROM posts")
    rep = backup.restore_with_report(scene["bad"], accept_missing=True)
    assert [m["post_id"] for m in rep["missing"]] == [scene["car"]["id"]]
    calls = []
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, _c=calls, **k: _c.append(1) or (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    cid = scene["car"]["id"]
    p = client.get(f"/api/posts/{cid}").json()
    assert p["export_state"] == "missing" and p["ready_note"]
    assert download(client, cid).status_code == 400
    for n in (1, 2, 3, 4):
        assert client.get(f"/api/posts/{cid}/slides/{n}").status_code == 400
    assert client.post(f"/api/posts/{cid}/save-to-downloads").status_code == 400
    assert client.get(f"/api/posts/{cid}/video").status_code in (400, 404)
    assert client.post(f"/api/posts/{cid}/posted", json={"date": "2026-12-01"}).status_code == 400
    assert not (tmp_path / "home" / "Downloads").exists()
    # everything else came back exactly: the other post, its caption and source, the logo, the photo
    assert download(client, scene["one"]["id"]).content == scene["one_bytes"]
    one = posts.get(scene["one"]["id"])
    assert one["caption"].startswith("Single caption.") and one["source"] == scene["src"]
    assert db.get_settings()["logo_asset_id"] == scene["logo"]
    assert (photos.MY_DIR / "office.jpg").exists()
    assert calls == []                                                   # nothing was redrawn


def test_a_fresh_check_after_incomplete_restore_makes_a_complete_new_carousel(client, scene):
    db.execute("DELETE FROM posts")
    backup.restore_with_report(scene["bad"], accept_missing=True)
    cid = scene["car"]["id"]
    again = approve(client, cid)
    assert again["export_file"] != scene["car"]["export_file"]          # a new file; the partial one is left alone
    assert len(zipfile.ZipFile(__import__("io").BytesIO(download(client, cid).content)).namelist()) == 4


def test_command_line_restore_refuses_then_accepts_with_the_flag(scene, tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GEP_")}
    env.update({"GEP_DATA_DIR": str(tmp_path / "cli" / "data"), "GEP_MY_PHOTOS_DIR": str(tmp_path / "cli" / "photos"),
                "GEP_SECRETS_DIR": str(tmp_path / "cli" / "secrets"), "HOME": str(tmp_path / "cli" / "home")})
    cmd = [sys.executable, "-m", "app.backup", "restore", str(scene["bad"])]
    r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and "--accept-missing" in (r.stdout + r.stderr)
    assert not (tmp_path / "cli" / "data" / "golden_era.db").exists()
    r = subprocess.run(cmd + ["--accept-missing"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "Missing picture:" in r.stdout and (tmp_path / "cli" / "data" / "golden_era.db").exists()


def test_ready_post_with_missing_pictures_cannot_be_marked_posted(client):
    car = ready(client, carousel_comp(3))
    (config.DATA_DIR / car["export_file"] / "02.png").unlink()
    r = client.post(f"/api/posts/{car['id']}/posted", json={"date": "2026-12-01"})
    assert r.status_code == 400 and "isn't on this computer" in r.json()["detail"]
    assert posts.get(car["id"])["status"] == "ready"
