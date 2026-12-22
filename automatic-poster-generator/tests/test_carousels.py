"""Swipe posts (carousels): rendering every slide, checking, downloading, saving."""
from __future__ import annotations

import io
import zipfile

import pytest
from PIL import Image

from app import db, posts
from app.content.carousels import CAROUSELS
from app.render import engine, palettes
from tests.helpers import contacts_seen

BAD = {"truncated", "small_text", "missing_background"}


@pytest.mark.parametrize("cid", list(CAROUSELS))
def test_every_library_swipe_post_renders_cleanly(client, cid):
    p = client.post(f"/api/carousels/{cid}/post").json()
    comp = p["composition"]
    images, info = engine.render_all(comp, db.get_settings())
    assert len(images) == len(CAROUSELS[cid]["slides"]) >= 4
    assert all(im.size == (1080, 1350) for im in images)
    assert not [w for w in info["warnings"] if w["code"] in BAD], info["warnings"]
    assert comp["palette"] in palettes.SIGNATURE and palettes.PALETTES[comp["palette"]]["dark"]


def test_slide_comp_shares_the_look_and_numbers_slides():
    comp = {"palette": "burgundy_cream", "background": {"kind": "photo", "photo_id": "dubai-marina-night"},
            "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "qr": {"ref": "Permit 1"},
            "slides": [{"layout": "cover", "text": {"headline": "A"}}, {"layout": "step", "text": {"headline": "B"}},
                       {"layout": "end", "text": {}}]}
    first, inner, last = (engine.slide_comp(comp, i) for i in range(3))
    assert first["_slide"] == [0, 3] and last["_slide"] == [2, 3]
    assert all(c["palette"] == "burgundy_cream" and c["background"]["photo_id"] == "dubai-marina-night"
               for c in (first, inner, last))
    s = db.get_settings()                          # R1: the contact footer is on every slide
    assert all(engine.render_slide(comp, i, s)[1]["footer"]["h"] > 0 for i in range(3))
    assert "qr" not in inner and first["qr"]["ref"] == "Permit 1"       # permit on first and last slide
    assert inner["logo"]["w"] < 0.13 and inner["show_wordmark"] is False
    # the plain render of a swipe post is its cover
    cover, _ = engine.render(comp, db.get_settings())
    again, _ = engine.render_slide(comp, 0, db.get_settings())
    assert cover.tobytes() == again.tobytes()


def _approve(client, pid):
    items = [i["id"] for i in client.get(f"/api/posts/{pid}/checklist").json()["items"]]
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"]})


def test_swipe_post_check_and_download_all_slides(client):
    p = client.post("/api/carousels/car-buy-steps/post").json()
    n = len(p["composition"]["slides"])
    cl = client.get(f"/api/posts/{p['id']}/checklist").json()
    assert cl["slides"] == n and any(i["id"] == "all_slides" for i in cl["items"])
    assert not any(i["id"] == "whatsapp" for i in cl["items"])      # no WhatsApp number set: no code
    r = _approve(client, p["id"])
    assert r.status_code == 200, r.text
    d = client.get(f"/api/posts/{p['id']}/download")
    assert d.status_code == 200 and d.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(d.content))
    names = sorted(z.namelist())
    assert len(names) == n and names[0].endswith("/01.png")
    assert all(Image.open(io.BytesIO(z.read(nm))).size == (1080, 1350) for nm in names)
    one = client.get(f"/api/posts/{p['id']}/slides/2")
    assert one.status_code == 200 and Image.open(io.BytesIO(one.content)).size == (1080, 1350)
    assert client.get(f"/api/posts/{p['id']}/slides/{n + 1}").status_code == 404


def test_template_placeholders_block_checking(client):
    p = client.post("/api/carousels/car-market-template/post").json()
    cl = client.get(f"/api/posts/{p['id']}/checklist").json()
    assert any("placeholder" in x for x in cl["problems"])
    assert _approve(client, p["id"]).status_code == 400


def test_save_to_downloads_on_laptop_only(client, tmp_path, monkeypatch):
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads" / "Golden Era")
    p = client.post("/api/carousels/car-rent-vs-buy/post").json()
    assert client.post(f"/api/posts/{p['id']}/save-to-downloads").status_code == 400     # not checked yet
    _approve(client, p["id"])
    lan = {"x-test-remote": "192.168.1.60"}
    pin = client.get("/api/admin/network").json()["pin"]
    client.post("/api/pair", json={"pin": pin}, headers=lan)
    assert client.post(f"/api/posts/{p['id']}/save-to-downloads", headers=lan).status_code == 403   # phone
    r = client.post(f"/api/posts/{p['id']}/save-to-downloads")
    assert r.status_code == 200
    files = r.json()["files"]
    assert "caption.txt" in files and sum(f.endswith(".png") for f in files) == len(p["composition"]["slides"])
    caption = (tmp_path / "Downloads" / "Golden Era" / r.json()["folder"].split("/")[-1] / "caption.txt").read_text()
    assert "Rent or buy?" in caption and "Wikimedia Commons" in caption     # photo credit added on approval


def test_suggestions_include_one_swipe_post():
    from app import suggest
    out = suggest.make_suggestions(db.get_settings(), seed=3,
                                   refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    car = [i for i in out["ideas"] if i["kind"] == "carousel"]
    assert len(car) == 1 and car[0]["label"].startswith("Swipe post")
    assert not CAROUSELS[car[0]["topic_id"]]["template"]                 # templates are never auto-suggested


def test_headline_nudge_and_orn_line():
    s = dict(db.get_settings(), orn="12345")
    comp = {"layout": "skyline", "palette": "navy_gold", "background": {"kind": "generated", "gen": "skyline_dusk", "seed": 1},
            "text": {"headline": "This is a very long headline that has far too many words for a phone"}}
    _, info = engine.render(comp, s)
    assert any(w["code"] == "long_headline" for w in info["warnings"])
    comp["text"]["headline"] = "Short and clear"
    _, info = engine.render(comp, s)
    assert not any(w["code"] == "long_headline" for w in info["warnings"])
