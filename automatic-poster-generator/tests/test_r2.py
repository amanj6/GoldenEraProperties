"""R2: backups you can trust (A3), honest Ready / Posted files and thumbnails (A4), clean
copies and reply words (A5), plus regression cases for list points a layout would leave out.
All data is synthetic and lives in the per-test temporary folder (see conftest.py)."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import backup, config, db, enquiries, posts, suggest
from app.content import library, photos
from app.render import engine
from tests.helpers import carousel_comp, check_deal, comp_for, contacts_seen, flyer


# ------------------------------------------------------------------ helpers

def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def make(client, comp, caption="Our words.", kind="create", title="Test post", **extra) -> dict:
    r = client.post("/api/posts", json={"kind": kind, "title": title, "composition": comp, "caption": caption, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def approve(client, pid) -> dict:
    cl = client.get(f"/api/posts/{pid}/checklist").json()
    r = client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in cl["items"]], "version": client.get(f"/api/posts/{pid}").json()["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def ready(client, comp=None, **kw) -> dict:
    p = make(client, comp or comp_for("editorial"), **kw)
    return approve(client, p["id"])


def download(client, pid):
    return client.get(f"/api/posts/{pid}/download")


def slides_of(resp) -> list[tuple[str, bytes]]:
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    return [(n, z.read(n)) for n in z.namelist()]


@pytest.fixture
def no_render(monkeypatch):
    """Any drawing after this point fails the test: downloads must use saved bytes."""
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise AssertionError("a picture was redrawn")
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, boom)
    return calls


def legacy(pid: str, **review_changes) -> None:
    """Make a post look like one approved before R2 (no renderer stamp, no file hashes)."""
    p = posts.get(pid)
    review = {k: v for k, v in p["review"].items() if k not in ("render_version", "export_files")}
    review.update(review_changes)
    db.update("posts", "id", pid, {"review": review})


def old_style_backup(dest: Path) -> Path:
    """A backup exactly as the pre-R2 code made it: no manifest, top-level files only."""
    import sqlite3
    import tempfile
    zpath = dest / "golden-era-backup_old.zip"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "golden_era.db"
        src, dst = sqlite3.connect(str(config.DATA_DIR / "golden_era.db")), sqlite3.connect(str(snap))
        src.backup(dst)
        src.close()
        dst.close()
        with zipfile.ZipFile(zpath, "w") as z:
            z.write(snap, "golden_era.db")
            for sub in backup.PARTS:
                for f in (config.DATA_DIR / sub).glob("*"):
                    if f.is_file():
                        z.write(f, f"{sub}/{f.name}")
    return zpath


def data_listing() -> dict[str, str]:
    root = config.DATA_DIR
    return {f.relative_to(root).as_posix(): sha(f.read_bytes()) for f in root.rglob("*")
            if f.is_file() and "backups" not in f.relative_to(root).parts}


# ======================================================================= A3 backup

def test_backup_has_every_slide_logo_upload_photo_and_a_manifest(client, tmp_path):
    client.post("/api/logo", files={"file": ("logo.png", _logo_png(), "image/png")})
    photos.MY_DIR.mkdir(parents=True, exist_ok=True)
    (photos.MY_DIR / "office.jpg").write_bytes(_jpeg((200, 150), (10, 120, 60)))
    car = ready(client, carousel_comp(4), caption="Swipe caption we wrote.")
    one = ready(client, comp_for("editorial"), caption="Single caption.")
    aid = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080), "image/jpeg")}).json()["asset"]["id"]
    z = backup.make_backup(tmp_path / "out")
    with zipfile.ZipFile(z) as zf:
        names = set(zf.namelist())
        man = json.loads(zf.read("manifest.json"))
        for n, meta in man["files"].items():
            assert sha(zf.read(n)) == meta["sha256"]
    folder = car["export_file"]
    assert [f"{folder}/{k:02d}.png" for k in range(1, 5)] == sorted(n for n in names if n.startswith(folder + "/"))
    assert one["export_file"] in names
    logo = db.one("SELECT filename FROM assets WHERE kind='logo'")["filename"]
    original = db.one("SELECT filename FROM assets WHERE id=?", (aid,))["filename"]
    assert logo in names and original in names and "my-photos/office.jpg" in names
    assert set(man["files"]) == names - {"manifest.json"} and man["missing_at_backup"] == []


def test_restore_round_trip_keeps_order_bytes_captions_and_downloads_without_drawing(client, tmp_path, monkeypatch):
    client.post("/api/logo", files={"file": ("logo.png", _logo_png(), "image/png")})
    car = ready(client, carousel_comp(4), caption="Swipe caption we wrote.")
    one = ready(client, comp_for("editorial"), caption="Single caption.")
    before_zip = slides_of(download(client, car["id"]))
    before_one = download(client, one["id"]).content
    logo_before = db.get_settings()["logo_asset_id"]
    z = backup.make_backup(tmp_path / "out")
    db.execute("DELETE FROM posts")
    shutil.rmtree(config.DATA_DIR / "exports")
    rep = backup.restore_with_report(z)
    assert rep["kept"].exists() and rep["manifest"] and not rep["missing"]
    calls = []
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, _c=calls, **k: _c.append(1) or (_ for _ in ()).throw(AssertionError()))
    assert slides_of(download(client, car["id"])) == before_zip              # same files, same order
    r = download(client, one["id"])
    assert r.content == before_one and r.headers["content-type"] == "image/png"
    assert posts.get(car["id"])["caption"].startswith("Swipe caption we wrote.")
    assert db.get_settings()["logo_asset_id"] == logo_before
    assert client.get(f"/api/posts/{car['id']}/thumb").status_code == 200    # from the saved file
    assert calls == []


def test_old_backup_without_manifest_is_refused_when_it_lost_swipe_slides(client, tmp_path):
    car = ready(client, carousel_comp(3))
    one = ready(client, comp_for("editorial"))
    z = old_style_backup(tmp_path / "old")
    before = data_listing()
    with pytest.raises(backup.RestoreError, match="does not contain 1 picture"):
        backup.restore(z)
    assert data_listing() == before                                          # nothing was changed
    assert not list(config.DATA_DIR.parent.glob("data_before_restore_*"))
    rep = backup.restore_with_report(z, accept_missing=True)                 # explicit choice only
    assert [m["post_id"] for m in rep["missing"]] == [car["id"]] and rep["format"] == 1
    assert download(client, one["id"]).status_code == 200
    r = download(client, car["id"])
    assert r.status_code == 400 and "isn't on this computer" in r.json()["detail"]


def test_old_backup_of_single_pictures_still_restores(client, tmp_path):
    one = ready(client, comp_for("editorial"))
    data = download(client, one["id"]).content
    z = old_style_backup(tmp_path / "old")
    db.execute("DELETE FROM posts")
    rep = backup.restore_with_report(z)
    assert not rep["manifest"] and not rep["missing"]
    assert download(client, one["id"]).content == data


def test_slide_missing_before_backup_is_recorded_and_reported(client, tmp_path, monkeypatch):
    car = ready(client, carousel_comp(3))
    calls = []
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, _c=calls, **k: _c.append(1) or (_ for _ in ()).throw(AssertionError()))
    (config.DATA_DIR / car["export_file"] / "02.png").unlink()
    z = backup.make_backup(tmp_path / "out")
    with zipfile.ZipFile(z) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert man["missing_at_backup"][0]["post_id"] == car["id"]
    rep = backup.restore_with_report(z)                                      # faithful copy: allowed, reported
    assert rep["missing_at_backup"][0]["post_id"] == car["id"] and not rep["missing"]
    r = download(client, car["id"])
    assert r.status_code == 400 and "isn't on this computer" in r.json()["detail"]
    assert calls == []


@pytest.mark.parametrize("damage", ["truncated", "tampered", "file_removed", "unlisted_file", "bad_manifest",
                                    "bad_database", "path_escape"])
def test_damaged_or_incomplete_backup_changes_nothing(client, tmp_path, damage):
    ready(client, carousel_comp(3))
    good = backup.make_backup(tmp_path / "out")
    bad = tmp_path / f"bad_{damage}.zip"
    with zipfile.ZipFile(good) as zf:
        items = {n: zf.read(n) for n in zf.namelist()}
    if damage == "truncated":
        raw = good.read_bytes()
        bad.write_bytes(raw[: len(raw) // 2])
    else:
        if damage == "tampered":
            n = next(k for k in items if k.endswith("02.png"))
            items[n] = items[n][:-10] + b"0123456789"
        elif damage == "file_removed":
            items.pop(next(k for k in items if k.endswith("03.png")))
        elif damage == "unlisted_file":
            items["exports/extra.png"] = b"x"
        elif damage == "bad_manifest":
            items["manifest.json"] = b"{not json"
        elif damage == "bad_database":
            man = json.loads(items["manifest.json"])
            items["golden_era.db"] = b"SQLite format 3\x00" + b"\x00" * 4000
            man["files"]["golden_era.db"] = {"sha256": sha(items["golden_era.db"]), "size": len(items["golden_era.db"])}
            items["manifest.json"] = json.dumps(man).encode()
        elif damage == "path_escape":
            items["../evil.txt"] = b"x"
        with zipfile.ZipFile(bad, "w") as zf:
            for n, b in items.items():
                zf.writestr(n, b)
    before = data_listing()
    with pytest.raises(backup.RestoreError):
        backup.restore(bad)
    assert data_listing() == before
    assert not list(config.DATA_DIR.parent.glob("data_before_restore_*"))
    assert not list(config.DATA_DIR.parent.glob(".restore-*"))              # temporary copy cleaned up


def test_same_name_photo_with_different_content_is_kept_and_reported(client, tmp_path):
    photos.MY_DIR.mkdir(parents=True, exist_ok=True)
    (photos.MY_DIR / "team").mkdir()
    (photos.MY_DIR / "team" / "sara.jpg").write_bytes(_jpeg((120, 160), (200, 20, 20)))
    (photos.MY_DIR / "same.jpg").write_bytes(_jpeg((50, 50), (1, 2, 3)))
    z = backup.make_backup(tmp_path / "out")
    mine = _jpeg((120, 160), (20, 20, 200))                                  # replaced since the backup
    (photos.MY_DIR / "team" / "sara.jpg").write_bytes(mine)
    rep = backup.restore_with_report(z)
    assert (photos.MY_DIR / "team" / "sara.jpg").read_bytes() == mine       # the current photo is never overwritten
    [c] = rep["photo_conflicts"]
    assert c["name"] == "team/sara.jpg" and Path(c["backup_copy"]).read_bytes() != mine
    assert "restored-" in c["backup_copy"] and not (config.DATA_DIR / "my-photos").exists()


def test_restore_into_a_folder_with_newer_work_keeps_that_work(client, tmp_path):
    ready(client, comp_for("editorial"))
    z = backup.make_backup(tmp_path / "out")
    later = make(client, comp_for("insight"), title="Made after the backup")
    kept = backup.restore(z)
    assert posts.get(later["id"]) is None
    import sqlite3
    c = sqlite3.connect(str(kept / "golden_era.db"))
    assert c.execute("SELECT title FROM posts WHERE id=?", (later["id"],)).fetchone()[0] == "Made after the backup"
    c.close()


# ======================================================================= A4 Ready / Posted / thumbnails

@pytest.mark.parametrize("comp", [comp_for("editorial", "light"), comp_for("editorial", None, show_footer=False),
                                  carousel_comp(3, "light")], ids=["light", "show_footer_false", "carousel"])
def test_ready_post_from_before_the_footer_is_archived_until_checked_again(client, comp):
    p = ready(client, comp)
    path = config.DATA_DIR / p["export_file"]
    old = {f.name: f.read_bytes() for f in ([path] if path.is_file() else sorted(path.iterdir()))}
    legacy(p["id"])
    out = client.get(f"/api/posts/{p['id']}").json()
    assert out["needs_recheck"] and out["export_state"] == "needs_recheck" and "before the contact footer" in out["ready_note"]
    assert download(client, p["id"]).status_code == 400
    assert client.post(f"/api/posts/{p['id']}/posted", json={}).status_code == 400
    again = approve(client, p["id"])                                          # a fresh check makes a new version
    assert again["export_file"] != p["export_file"] and not client.get(f"/api/posts/{p['id']}").json()["needs_recheck"]
    assert {f.name: f.read_bytes() for f in ([path] if path.is_file() else sorted(path.iterdir()))} == old
    assert posts.get(p["id"])["review"]["previous_exports"][0]["file"] == p["export_file"]
    assert download(client, p["id"]).status_code == 200


def test_posted_legacy_post_downloads_exact_bytes_and_cannot_be_reapproved(client, monkeypatch):
    p = ready(client, carousel_comp(3))
    client.post(f"/api/posts/{p['id']}/posted", json={"date": "2026-11-01"})
    legacy(p["id"])                                                           # posted before R2: no stamp
    want = slides_of(download(client, p["id"]))
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("redrawn")))
    assert slides_of(download(client, p["id"])) == want
    r = client.post(f"/api/posts/{p['id']}/approve", json={"contacts_token": contacts_seen(), "checked": [], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
    assert r.status_code == 400 and "already posted" in r.json()["detail"]
    assert slides_of(download(client, p["id"])) == want


def test_same_day_reapproval_never_overwrites_the_first_file(client):
    for comp in (comp_for("editorial"), carousel_comp(3)):
        p = ready(client, comp, caption="First words.")
        first = config.DATA_DIR / p["export_file"]
        first_bytes = {f.name: f.read_bytes() for f in ([first] if first.is_file() else sorted(first.iterdir()))}
        q = client.put(f"/api/posts/{p['id']}", json={"composition": {**comp, "palette": "ivory_ink"},
                                                       "version": p["version"]}).json()
        assert q["status"] == "draft"
        second = approve(client, p["id"])
        assert second["export_file"] != p["export_file"]
        assert {f.name: f.read_bytes() for f in ([first] if first.is_file() else sorted(first.iterdir()))} == first_bytes


def test_new_approval_is_stamped_and_stays_current_after_reopening(client):
    p = ready(client, carousel_comp(3))
    rv = posts.get(p["id"])["review"]
    assert rv["render_version"] == engine.RENDER_VERSION and len(rv["export_files"]) == 3
    db.reset_connection()                                                    # reopen the app
    out = client.get(f"/api/posts/{p['id']}").json()
    assert out["status"] == "ready" and not out["needs_recheck"] and out["export_state"] == "current"
    assert out["ready_note"] is None and download(client, p["id"]).status_code == 200


def test_single_picture_and_swipe_post_download_types(client):
    one = ready(client, comp_for("editorial"))
    car = ready(client, carousel_comp(3))
    r1, r2 = download(client, one["id"]), download(client, car["id"])
    assert r1.headers["content-type"] == "image/png" and Image.open(io.BytesIO(r1.content)).size == (1080, 1350)
    assert r2.headers["content-type"] == "application/zip"
    assert [n.rsplit("/", 1)[1] for n, _ in slides_of(r2)] == ["01.png", "02.png", "03.png"]


def test_missing_or_changed_saved_picture_is_held_without_redrawing(client, monkeypatch):
    one = ready(client, comp_for("editorial"))
    car = ready(client, carousel_comp(3))
    calls = []
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, _c=calls, **k: _c.append(1) or (_ for _ in ()).throw(AssertionError()))
    (config.DATA_DIR / one["export_file"]).unlink()
    r = download(client, one["id"])
    assert r.status_code == 400 and "isn't on this computer" in r.json()["detail"]
    f = config.DATA_DIR / car["export_file"] / "02.png"
    f.write_bytes(f.read_bytes()[:-4] + b"\x00\x00\x00\x00")
    r = download(client, car["id"])
    assert r.status_code == 400 and "changed on this computer" in r.json()["detail"]
    assert client.get(f"/api/posts/{one['id']}/thumb").status_code == 200   # a notice tile, not an error
    assert calls == []


def test_developer_post_keeps_its_saved_picture_when_the_upload_is_gone(client, monkeypatch):
    aid = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080), "image/jpeg")}).json()["asset"]["id"]
    p = client.post("/api/developer/create", json={"source_asset": aid, "project_name": "Sample Towers"}).json()
    assert check_deal(client, p["id"]).status_code == 200
    p = approve(client, p["id"])
    want = download(client, p["id"]).content
    draft = client.post("/api/developer/create", json={"source_asset": aid, "project_name": "Sample Towers"}).json()
    (config.DATA_DIR / db.one("SELECT filename FROM assets WHERE id=?", (aid,))["filename"]).unlink()
    with monkeypatch.context() as m:
        m.setattr(engine, "render", lambda *a, **k: (_ for _ in ()).throw(AssertionError("redrawn")))
        assert download(client, p["id"]).content == want
    assert client.get(f"/api/posts/{draft['id']}/thumb").status_code == 200  # "picture missing" card
    assert "missing" in " ".join(client.get(f"/api/posts/{draft['id']}/checklist").json()["problems"]).lower()


def test_draft_thumbnail_follows_real_input_changes_only(client):
    p = make(client, comp_for("editorial"))
    v1 = client.get(f"/api/posts/{p['id']}").json()["thumb_v"]
    t1 = client.get(f"/api/posts/{p['id']}/thumb?v={v1}").content
    client.put(f"/api/posts/{p['id']}/log", json={"metrics": {"reach": 5}, "note": "a note"})
    assert client.get(f"/api/posts/{p['id']}").json()["thumb_v"] == v1      # bookkeeping: same picture
    client.put("/api/settings", json={"phone": "+971 50 999 0000"})         # the footer changes
    v2 = client.get(f"/api/posts/{p['id']}").json()["thumb_v"]
    t2 = client.get(f"/api/posts/{p['id']}/thumb?v={v2}").content
    assert v2 != v1 and t2 != t1
    files = list((config.DATA_DIR / "previews").glob(f"thumb_{p['id']}_*.jpg"))
    assert len(files) == 1                                                   # the stale one is removed


def test_approved_and_posted_thumbnails_come_from_saved_bytes(client, monkeypatch):
    p = ready(client, comp_for("editorial"))
    for name in ("render", "render_all", "render_slide"):
        monkeypatch.setattr(engine, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("redrawn")))
    client.put("/api/settings", json={"phone": "+971 50 999 0000"})
    v = client.get(f"/api/posts/{p['id']}").json()["thumb_v"]
    t = Image.open(io.BytesIO(client.get(f"/api/posts/{p['id']}/thumb?v={v}").content))
    saved = Image.open(config.DATA_DIR / p["export_file"]).convert("RGB").resize(t.size, Image.LANCZOS)
    assert v.startswith("s") and _close(t.convert("RGB"), saved)                  # JPEG thumbnail of the saved file


# ======================================================================= A5 copies and reply words

def test_copy_is_a_clean_draft_with_its_own_reply_word_and_the_same_evidence(client):
    client.put("/api/settings", json={"whatsapp": "+971 50 000 0000", "orn": "12345"})
    src = {"publisher": "Example News", "url": "https://example.test/a", "published": "2026-12-01"}
    p = make(client, comp_for("editorial"), source=src, review={"needs_date": True},
             caption="Our words.\n📞 Call Sara for viewings\nRERA ORN 99999")
    client.put(f"/api/posts/{p['id']}", json={"review_patch": {"confirmed_date": "2026-12-01"}, "version": p["version"]})
    a = approve(client, p["id"])
    client.post(f"/api/posts/{p['id']}/posted", json={"date": "2026-12-02"})
    client.put(f"/api/posts/{p['id']}/log", json={"metrics": {"reach": 900}, "note": "did well"})
    code = a["review"]["cta_code"]
    assert f"“{code}”" in a["caption"] and "RERA ORN 12345" in a["caption"]
    c = client.post(f"/api/posts/{p['id']}/duplicate").json()
    assert c["status"] == "draft" and not c.get("export_file") and not c.get("posted_date")
    assert c["review"]["cta_code"] != code and c["review"]["confirmed_date"] == "2026-12-01"
    assert not {"checked", "checked_at", "statement", "render_version", "export_files"} & set(c["review"])
    assert c["source"] == src and (c.get("metrics") or {}) == {} and not c.get("note")
    assert "📞 Call Sara for viewings" in c["caption"] and "RERA ORN 99999" in c["caption"]
    assert code not in c["caption"] and "RERA ORN 12345" not in c["caption"] and "wa.me" not in c["caption"]
    c2 = client.post(f"/api/posts/{c['id']}/duplicate").json()
    done = approve(client, c2["id"])
    assert done["caption"].count("💬 Message us") == 1 and done["caption"].count("RERA ORN 12345") == 1
    assert done["caption"].count("📞 Call Sara for viewings") == 1
    assert posts.get(p["id"])["status"] == "posted" and posts.get(p["id"])["review"]["cta_code"] == code


def test_reply_word_is_never_reused_even_for_old_deleted_posts(client):
    p = make(client, comp_for("editorial"))
    code = p["review"]["cta_code"]
    db.execute("UPDATE posts SET deleted=1, created_at='2020-01-01T00:00:00' WHERE id=?", (p["id"],))
    q = make(client, comp_for("editorial"))
    assert q["review"]["cta_code"] != code


def test_reply_word_older_than_400_posts_is_still_found(client):
    first = ready(client, comp_for("editorial"))
    code = first["review"]["cta_code"]
    db.execute("UPDATE posts SET created_at='2025-01-01T00:00:00' WHERE id=?", (first["id"],))   # older than the rest
    rows = [(db.new_id(), "2026-12-01T00:00:00") for _ in range(450)]
    for pid, ts in rows:
        db.execute("INSERT INTO posts(id, kind, title, composition, status, review, created_at, updated_at) "
                   "VALUES(?, 'create', 'filler', '{}', 'draft', ?, ?, ?)", (pid, json.dumps({"cta_code": "Z" + pid[:8]}), ts, ts))
    e = client.post("/api/enquiries", json={"channel": "whatsapp", "who": "buyer", "code": code.lower()}).json()
    assert e["post_id"] == first["id"]


def test_ambiguous_reply_word_is_saved_without_a_post(client):
    a = ready(client, comp_for("editorial"), title="A")
    b = ready(client, comp_for("insight"), title="B",
              source={"publisher": "Example News", "url": "https://example.test/report"})   # its sample text states a yield
    legacy(b["id"], cta_code=a["review"]["cta_code"])                       # a copy from before R2
    client.post(f"/api/posts/{a['id']}/posted", json={"date": "2026-12-01"})
    e = client.post("/api/enquiries", json={"channel": "dm", "who": "tenant", "code": a["review"]["cta_code"]}).json()
    assert e["post_id"] is None and len(e["candidates"]) == 2 and "matches 2 posts" in e["match_note"]
    assert enquiries.find_post_by_code(a["review"]["cta_code"]) is None


def test_draft_only_match_is_not_counted_automatically(client):
    d = make(client, comp_for("editorial"))
    e = client.post("/api/enquiries", json={"channel": "call", "who": "buyer", "code": d["review"]["cta_code"]}).json()
    assert e["post_id"] is None and e["candidates"][0]["id"] == d["id"] and "never checked" in e["match_note"]


def test_copy_does_not_move_an_earlier_enquiry(client):
    a = ready(client, comp_for("editorial"))
    e = client.post("/api/enquiries", json={"channel": "dm", "who": "buyer", "code": a["review"]["cta_code"]}).json()
    assert e["post_id"] == a["id"]
    client.post(f"/api/posts/{a['id']}/duplicate")
    assert db.one("SELECT post_id FROM enquiries WHERE id=?", (e["id"],))["post_id"] == a["id"]


# ======================================================================= list points a layout leaves out

@pytest.mark.parametrize("layout,limit", sorted(engine.LIST_LIMITS.items()))
def test_list_layout_reports_points_it_cannot_show(layout, limit):
    s = db.get_settings()
    pts = [f"Point {k}" for k in range(1, limit + 1)]
    ok = comp_for(layout, text={"kicker": "Guide", "headline": "Things to check", "points": pts, "cta": "Ask us",
                                "body": "Short."})
    assert not [w for w in engine.render(ok, s)[1]["warnings"] if w["code"] == "content_dropped"]
    over = comp_for(layout, text={**ok["text"], "points": pts + ["Allow time for valuation"]})
    w = [w for w in engine.render(over, s)[1]["warnings"] if w["code"] == "content_dropped"]
    assert w and "“Allow time for valuation”" in w[0]["message"] and f"room for {limit} points" in w[0]["message"]


def test_ed_mortgage_neighbourhood_is_held_with_a_clear_reason(client):
    t = library.TOPICS["ed-mortgage"]
    comp = suggest.base_comp("neighbourhood", "navy_gold", "marble", 3, suggest.topic_text(t))
    p = make(client, comp, title=t["headline"])
    cl = client.get(f"/api/posts/{p['id']}/checklist").json()
    assert any("Allow time for valuation" in x for x in cl["problems"])
    r = client.post(f"/api/posts/{p['id']}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in cl["items"]], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
    assert r.status_code == 400 and "Allow time for valuation" in r.json()["detail"]


def test_suggestions_only_choose_layouts_with_room_for_every_point():
    import random
    for t in library.TOPICS.values():
        for seed in range(6):
            rng = random.Random(seed)
            idea = suggest.topic_idea(t, suggest._Picker(rng), rng, "test")
            assert engine.fits_points(idea["composition"]["layout"], idea["composition"]["text"]), (t["id"], seed)


# ------------------------------------------------------------------ small helpers

def _jpeg(size, color) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "JPEG")
    return b.getvalue()


def _logo_png() -> bytes:
    im = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    from PIL import ImageDraw
    ImageDraw.Draw(im).ellipse([20, 20, 280, 280], fill=(200, 160, 60, 255))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _close(a: Image.Image, b: Image.Image) -> bool:
    from PIL import ImageChops, ImageStat
    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean) < 8
