"""Rendering, uploads, saving, checking and downloading posters."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app import config, db, posts, storage, suggest
from app.content import library
from app.render import developer, engine, palettes
from tests.conftest import jpeg_bytes
from tests.helpers import contacts_seen

FIXTURE = Path(__file__).parent / "fixtures" / "azizi_developer_poster.jpg"


def comp_for(layout: str, palette: str = "navy_gold", fmt: str = "portrait") -> dict:
    t = next(iter(library.TOPICS.values()))
    c = suggest.base_comp(layout, palette, suggest.LAYOUT_BG.get(layout, ["skyline_dusk"])[0],
                          7, suggest.topic_text(t))
    c["format"] = fmt
    return c


def test_requirements_counts():
    assert len(engine.LAYOUTS) >= 8
    assert len(palettes.PALETTES) >= 6
    assert len(library.TOPICS) >= 40


@pytest.mark.parametrize("layout", list(engine.LAYOUTS))
def test_every_layout_exports_1080x1350(layout):
    im, info = engine.render(comp_for(layout), db.get_settings())
    assert im.size == (1080, 1350)
    assert info["min_text_px"] >= 20


def test_square_export():
    im, _ = engine.render(comp_for("skyline", fmt="square"), db.get_settings())
    assert im.size == (1080, 1080)


def test_upload_validation():
    with pytest.raises(storage.UploadError):
        storage.read_upload(b"")
    with pytest.raises(storage.UploadError):
        storage.read_upload(b"not a picture at all")
    with pytest.raises(storage.UploadError):
        storage.read_upload(b"x" * (config.MAX_UPLOAD_BYTES + 1))
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    with pytest.raises(storage.UploadError):
        storage.read_upload(gif.getvalue())
    assert storage.read_upload(jpeg_bytes()).size == (64, 80)


def test_background_upload_needs_permission(client):
    files = {"file": ("a.jpg", jpeg_bytes(), "image/jpeg")}
    assert client.post("/api/assets", files=files, data={"kind": "background"}).status_code == 400
    r = client.post("/api/assets", files=files, data={"kind": "background", "permission": "true"})
    assert r.status_code == 200
    assert r.json()["source"] == "Uploaded by user"


def _ready_post(client) -> dict:
    s = db.get_settings()
    out = suggest.make_suggestions(s, seed=11, usable=True, refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    idea = next(i for i in out["ideas"] if i["kind"] != "carousel")
    r = client.post("/api/posts", json={"kind": "topic", "title": idea["title"], "category": idea["category"],
                                        "composition": idea["composition"], "caption": "Our words.",
                                        "hashtags": idea["hashtags"], "source": idea.get("source") or {}})
    assert r.status_code == 200
    return r.json()


def test_check_download_flow(client):
    p = _ready_post(client)
    pid = p["id"]
    assert client.get(f"/api/posts/{pid}/download").status_code == 400          # not checked yet
    assert client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": [], "version": client.get(f"/api/posts/{pid}").json()["version"]}).status_code == 400
    items = client.get(f"/api/posts/{pid}/checklist").json()["items"]
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in items[:-1]], "version": client.get(f"/api/posts/{pid}").json()["version"]})
    assert r.status_code == 400                                                   # one box missing
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in items], "version": client.get(f"/api/posts/{pid}").json()["version"]})
    assert r.status_code == 200 and r.json()["status"] == "ready"
    d = client.get(f"/api/posts/{pid}/download")
    assert d.status_code == 200
    assert "golden-era_" in d.headers["content-disposition"]
    assert Image.open(io.BytesIO(d.content)).size == (1080, 1350)
    # editing after the check sends it back to draft
    v = client.get(f"/api/posts/{pid}").json()["version"]
    r = client.put(f"/api/posts/{pid}", json={"caption": "Changed", "version": v})
    assert r.json()["status"] == "draft"


def test_placeholder_caption_blocks_approval(client):
    p = _ready_post(client)
    v = p["version"]
    client.put(f"/api/posts/{p['id']}", json={"caption": "Call [name] today", "version": v})
    items = client.get(f"/api/posts/{p['id']}/checklist").json()["items"]
    r = client.post(f"/api/posts/{p['id']}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in items], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
    assert r.status_code == 400 and "placeholder" in r.json()["detail"]


def test_edit_conflict_between_devices(client):
    p = _ready_post(client)
    assert client.put(f"/api/posts/{p['id']}", json={"caption": "A", "version": p["version"]}).status_code == 200
    r = client.put(f"/api/posts/{p['id']}", json={"caption": "B", "version": p["version"]})
    assert r.status_code == 409


def test_posts_survive_restart(client):
    p = _ready_post(client)
    db.reset_connection()
    assert posts.get(p["id"])["caption"] == "Our words."


def test_soft_delete_and_restore(client):
    p = _ready_post(client)
    client.delete(f"/api/posts/{p['id']}")
    assert all(x["id"] != p["id"] for x in client.get("/api/posts").json()["posts"])
    client.post(f"/api/posts/{p['id']}/restore")
    assert any(x["id"] == p["id"] for x in client.get("/api/posts").json()["posts"])


def test_mark_posted_and_calendar(client):
    p = _ready_post(client)
    client.put(f"/api/posts/{p['id']}", json={"planned_date": "2026-12-10", "version": p["version"]})
    cal = client.get("/api/calendar?start=2026-12-07").json()
    day = next(d for d in cal["days"] if d["date"] == "2026-12-10")
    assert [x["id"] for x in day["posts"]] == [p["id"]]
    assert "Nothing is posted automatically" in cal["note"]


def test_replies_edit_and_reset(client):
    reps = client.get("/api/replies").json()["replies"]
    assert len(reps) >= 4
    rid = reps[0]["id"]
    client.put(f"/api/replies/{rid}", json={"body": "My own reply"})
    db.reset_connection()
    again = {r["id"]: r for r in client.get("/api/replies").json()["replies"]}
    assert again[rid]["body"] == "My own reply" and again[rid]["edited"]
    client.delete(f"/api/replies/{rid}")
    assert client.get("/api/replies").json()["replies"][0]["body"] == reps[0]["body"]


def test_suggestions_are_visually_distinct():
    out = suggest.make_suggestions(db.get_settings(), seed=5,
                                   refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    ideas = out["ideas"]
    assert len(ideas) == 4
    assert len({i["composition"]["layout"] for i in ideas}) == 4
    pals = [i["composition"]["palette"] for i in ideas]
    assert set(pals) <= set(palettes.SIGNATURE)          # brand look: signature colours only
    assert len(set(pals)) >= 3


def test_developer_rebrand_keeps_original(client):
    raw = FIXTURE.read_bytes()
    r = client.post("/api/developer/upload", files={"file": ("dev.jpg", raw, "image/jpeg")})
    assert r.status_code == 200
    asset = r.json()["asset"]
    kept = config.DATA_DIR / "originals" / f"upload_{asset['id']}.bin"
    assert kept.read_bytes() == raw                                   # untouched original
    strip = r.json()["suggestion"]
    p = client.post("/api/developer/create", json={"source_asset": asset["id"], "patches": [strip],
                                                   "format": "portrait", "project_name": "Test Tower"}).json()
    comp = client.get(f"/api/posts/{p['id']}").json()["composition"]
    for fmt, size in (("portrait", (1080, 1350)), ("square", (1080, 1080))):
        im, info = developer.render_developer({**comp, "format": fmt}, db.get_settings())
        assert im.size == size
    assert kept.read_bytes() == raw


def test_ai_disabled_templates_still_work(client):
    st = client.get("/api/ai/status").json()
    assert st["enabled"] is False
    r = client.post("/api/ai/background", json={"key": "x", "category": "company"})
    assert r.json()["error"]["code"] == "not_configured"
    out = suggest.make_suggestions(db.get_settings(), seed=8,
                                   refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    assert len(out["ideas"]) == 4


def test_backup_and_restore_round_trip(client, tmp_path):
    from app import backup
    p = _ready_post(client)
    z = backup.make_backup(tmp_path / "out")
    client.delete(f"/api/posts/{p['id']}")
    db.execute("DELETE FROM posts")
    kept = backup.restore(z)
    assert kept and kept.exists()                       # previous data kept, not overwritten
    assert posts.get(p["id"])["caption"] == "Our words."


def test_auto_backup_once_a_day(client):
    from app import backup
    _ready_post(client)
    first = backup.auto_daily()
    assert first is None or first.exists()
    assert backup.auto_daily() is None
    assert len(list((config.DATA_DIR / "backups").glob("auto_*.zip"))) == 1
