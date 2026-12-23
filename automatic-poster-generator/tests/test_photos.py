"""Real Dubai photos: licences, credits, own photos folder."""
from __future__ import annotations

import random

import pytest
from PIL import Image

from app import db, posts, suggest
from app.content import photos
from app.render import engine
from tests.conftest import jpeg_bytes


@pytest.fixture
def my_dir(tmp_path, monkeypatch):
    root = tmp_path / "photos"
    (root / "my-photos").mkdir(parents=True)
    monkeypatch.setattr(photos, "PHOTOS_ROOT", root)
    monkeypatch.setattr(photos, "MY_DIR", root / "my-photos")
    return root / "my-photos"


def test_bundled_photos_are_real_files_with_allowed_licences():
    landmarks = [p for p in photos.all_photos() if not p.get("own")]
    assert len(landmarks) >= 25
    for p in landmarks:
        assert photos.path(p["id"]) is not None, p["id"]
        lic = p["license"].upper()
        assert lic.startswith(("CC0", "PUBLIC DOMAIN", "CC BY ")) and "SA" not in lic, (p["id"], lic)
        assert p["author"] and p["source_url"].startswith("https://commons.wikimedia.org/")
        im = photos.load(p["id"])
        assert min(im.size) >= 1350 or max(im.size) >= 2000   # sharp enough for 1080x1350


def test_landmarks_cover_key_areas():
    tags = {t for p in photos.all_photos() for t in p["tags"]}
    for t in ("downtown", "marina", "palm", "business-bay", "creek", "szr", "jbr"):
        assert t in tags


def test_matching_by_headline():
    rng = random.Random(1)
    assert "marina" in photos.choose("Dubai Marina rents rise", "news", rng)["tags"]
    assert "palm" in photos.choose("New villas on Palm Jumeirah", "news", rng)["tags"]
    assert "szr" in photos.choose("Dubai Metro Blue Line milestone", "news", rng)["tags"]


def test_photo_poster_has_credit_and_size():
    comp = suggest.base_comp("skyline", "navy_gold", "skyline_dusk", 1, {"headline": "Test", "cta": "Ask us"})
    comp["background"] = {"kind": "photo", "photo_id": "burj-khalifa-sunset"}
    im, info = engine.render(comp, db.get_settings())
    assert im.size == (1080, 1350) and info["warnings"] == []


def test_suggestions_use_distinct_real_photos():
    out = suggest.make_suggestions(db.get_settings(), seed=3,
                                   refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    ids = [i["composition"]["background"].get("photo_id") for i in out["ideas"]]
    assert all(ids) and len(set(ids)) == 4
    assert all(i["composition"]["background"]["kind"] == "photo" for i in out["ideas"])


def test_caption_gets_photographer_credit_on_approval(client):
    comp = suggest.base_comp("skyline", "navy_gold", "skyline_dusk", 1, {"headline": "Test", "cta": "Ask us"})
    comp["background"] = {"kind": "photo", "photo_id": "burj-khalifa-sunset"}
    p = posts.create({"kind": "topic", "title": "T", "category": "education", "composition": comp,
                      "caption": "Our words.", "hashtags": []})
    items = [i["id"] for i in posts.checklist(p["id"])["items"]]
    done = posts.approve(p["id"], items)
    meta = photos.get("burj-khalifa-sunset")
    assert meta["author"] in done["caption"] and "CC BY 2.0" in done["caption"]
    # switching to a CC0 photo replaces the credit instead of stacking them
    comp["background"] = {"kind": "photo", "photo_id": "downtown-night-reflection"}
    posts.update(p["id"], {"composition": comp}, None)
    done = posts.approve(p["id"], items)
    assert done["caption"].count("Photo:") == 1 and meta["author"] not in done["caption"]


def test_own_photos_are_found_and_preferred(my_dir):
    (my_dir / "Dubai Marina").mkdir()
    Image.new("RGB", (2000, 1500), (10, 80, 120)).save(my_dir / "Dubai Marina" / "evening walk.jpg")
    own = photos.my_photos()
    assert len(own) == 1 and own[0]["own"] and "marina" in own[0]["tags"]
    assert photos.credit_line(own[0]) is None
    pick = photos.choose("Dubai Marina apartments", "location", random.Random(2))
    assert pick["own"]
    comp = suggest.base_comp("neighbourhood", "navy_gold", "skyline_dusk", 1, {"headline": "Marina"})
    comp["background"] = {"kind": "photo", "photo_id": own[0]["id"]}
    im, info = engine.render(comp, db.get_settings())
    assert info["warnings"] == []


def test_upload_saves_into_my_photos_folder(client, my_dir):
    r = client.post("/api/photos/upload", files={"file": ("x.jpg", jpeg_bytes((1600, 1200)), "image/jpeg")},
                    data={"area": "Palm Jumeirah"})
    assert r.status_code == 400                                   # permission box not ticked
    r = client.post("/api/photos/upload", files={"file": ("Beach Day.jpg", jpeg_bytes((1600, 1200)), "image/jpeg")},
                    data={"area": "Palm Jumeirah", "permission": "true"})
    assert r.status_code == 200
    saved = list((my_dir / "Palm Jumeirah").glob("beach-day-*.jpg"))
    assert len(saved) == 1
    assert "palm" in r.json()["photo"]["tags"]
    assert client.get(f"/api/photos/{r.json()['photo']['id']}/thumb").status_code == 200


def test_photo_ids_cannot_escape_the_folder(my_dir):
    assert photos.path("../../app/config") is None
    assert photos.load("my--..-..-secret") is None


def test_backup_includes_own_photos(client, my_dir, tmp_path):
    from app import backup
    (my_dir / "JBR").mkdir()
    (my_dir / "JBR" / "beach.jpg").write_bytes(jpeg_bytes())
    z = backup.make_backup(tmp_path / "b")
    (my_dir / "JBR" / "beach.jpg").unlink()
    backup.restore(z)
    assert (my_dir / "JBR" / "beach.jpg").exists()
