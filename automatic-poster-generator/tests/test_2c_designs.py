"""Milestone 2C, C1 and C2 (off by default): deal designs, the app's recommendation, and new designs for regular posts.
Synthetic flyers, pictures and permits only."""
from __future__ import annotations

import json

import pytest
from PIL import Image, ImageDraw

from app import config, creative, db, deals, permits, posts, storage
from app.render import deal_design as dd, developer, engine
from app.render.palettes import PALETTES
from tests import qr_reader
from tests.creative_helpers import add_art, photo
from tests.helpers import carousel_comp, comp_for, drawn_text, flyer
from tests.test_2b_permits import FACTS, OURS, decide, exports, hold, new_permit, nothing_gets_out, press, save, saved_picture, settle, start, switches_on, view


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


DESIGN = {"layout": "story", "frame": "line", "art": {"pattern": "geometric"}}


def put(client, pid, design=None, picture=None, palette="navy_gold", style="clean"):
    return client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": style, "picture": picture} |
                       ({"design": design, "palette": palette} if design is not None else {}))


def designed(client, design=None, picture=None, **kw):
    pid = start(client)
    settle(client, pid)
    r = put(client, pid, design or DESIGN, picture, **kw)
    assert r.status_code == 200, r.text
    return pid


# ------------------------------------------------------------------ the drawn design

@pytest.mark.parametrize("layout", list(dd.LAYOUTS))
@pytest.mark.parametrize("with_picture", [True, False])
def test_every_layout_shows_every_detail_the_code_and_our_contacts(client, layout, with_picture):
    pid = designed(client, {"layout": layout, "frame": "double" if with_picture else "plain", "art": {"pattern": "lines"}}, {"asset_id": photo()} if with_picture else None)
    p = posts.get(pid)
    with drawn_text() as seen:
        im, info = engine.render(p["composition"], db.get_settings())
    dd.verify(im, p["composition"], info, p["composition"]["text"])
    words = " ".join(seen)
    for want in ("Demo Tower", "Sample Developers", *FACTS.values(), "7100000001"):
        assert all(w in words for w in want.split()), want
    assert info["footer"]["h"] >= 40 and info["min_text_px"] >= 20
    assert press(client, pid).status_code == 200
    assert [c.text for c in qr_reader.reader(saved_picture(pid))] == [OURS]


@pytest.mark.parametrize("frame", list(dd.FRAMES))
def test_a_frame_never_covers_or_alters_the_property_picture(client, frame):
    pid = designed(client, {"layout": "framed", "frame": frame, "art": {"pattern": "rays"}}, {"asset_id": photo()})
    comp = posts.get(pid)["composition"]
    im, info = engine.render(comp, db.get_settings())
    dd.verify(im, comp, info, comp["text"])
    x, y, w, h = info["image_box"]
    source = engine.cover(storage.load_asset_image(comp["picture"]["asset_id"]).convert("RGB"), (w, h))
    assert im.getpixel((x + w // 2, y + h // 2)) == source.getpixel((w // 2, h // 2))


def spoil_logo_on_picture(im, info):
    x, y, w, h = info["image_box"]
    ImageDraw.Draw(im).rectangle([x + 30, y + 30, x + 110, y + 60], fill=(255, 255, 255))


def spoil_tone(im, info):
    x, y, w, h = info["image_box"]
    im.paste(Image.eval(im.crop((x, y, x + w, y + h)), lambda v: min(255, v + 25)), (x, y))


def spoil_words(im, info):
    b = next(b for n, b in info["boxes"] if n.startswith("text:"))
    im.paste((30, 30, 30), tuple(int(v) for v in b))


@pytest.mark.parametrize("spoil", [spoil_logo_on_picture, spoil_tone, spoil_words, "words", "box"])
def test_the_finished_advert_is_refused_when_the_picture_or_a_word_was_touched(client, monkeypatch, spoil):
    pid = designed(client, picture={"asset_id": photo()})
    real = dd.render

    def broken(*a):
        im, info = real(*a)
        if spoil == "words":
            info["words"] = [w for w in info["words"] if w != "Demo Tower"]
        elif spoil == "box":
            info["boxes"] = info["boxes"] + [info["boxes"][0]]
        else:
            spoil(im, info)
        return im, info
    monkeypatch.setattr(dd, "render", broken)
    before = exports()
    assert press(client, pid).status_code >= 400
    assert posts.get(pid)["status"] == "draft" and exports() == before


LONGEST = {k: ("Long wording here " * 40)[:n].strip() for k, n in (("location", 118), ("price", 158), ("plan", 158), ("offer", 198), ("conditions", 498))}


def test_the_longest_details_are_shown_whole_and_readable(client):
    pid = start(client, **LONGEST)
    p = posts.get(pid)
    offered = client.get(f"/api/deals/{pid}/designs").json()["designs"]
    assert offered
    for o in offered:
        comp = permits.composed(p["composition"] | {"style": "clean", "picture": None, "palette": o["palette"], "design": o["design"]}, p["review"]["deal"])
        im, info = developer.render_developer(comp, db.get_settings())
        dd.verify(im, comp, info, comp["text"])
        assert info["min_text_px"] >= 20
    settle(client, pid, promotion=True, location=LONGEST["location"])                               # the permit strip takes the room that is missing now
    assert client.get(f"/api/deals/{pid}/designs").json()["designs"] == []


def test_a_design_without_room_for_every_detail_is_never_offered_or_approved(client, monkeypatch):
    pid = designed(client)
    real = developer._fit_lines
    monkeypatch.setattr(developer, "_fit_lines", lambda *a: (*real(*a)[:2], False))
    assert client.get(f"/api/deals/{pid}/designs").json()["designs"] == []
    nothing_gets_out(client, pid)
    assert press(client, pid).status_code >= 400


# ------------------------------------------------------------------ the recipe can hold nothing else

BAD = [{"layout": "poster", "frame": "line", "art": {"pattern": "lines"}}, {"layout": "top", "frame": "glow", "art": {"pattern": "lines"}},
       {"layout": "top", "frame": "line", "art": {"pattern": "skyline_dusk"}}, {"layout": "top", "frame": "line", "art": {"pattern": "lines"}, "text": "Sea view"},
       {"layout": "top", "frame": "line", "art": {"asset_id": "nope"}}, {"layout": "top", "frame": "line"}, {"layout": ["top"], "frame": "line", "art": {"pattern": "lines"}}, "top"]


@pytest.mark.parametrize("bad", BAD)
def test_an_unknown_design_is_refused_and_can_never_be_approved(client, bad):
    pid = designed(client)
    version = posts.get(pid)["version"]
    assert put(client, pid, bad).status_code == 400 and posts.get(pid)["version"] == version
    p = posts.get(pid)
    asked = lambda: permits.hold(posts.get(pid), posts.get(pid)["review"]["deal"], posts._own_words(posts.get(pid)))      # noqa: E731
    assert not asked()
    db.update("posts", "id", pid, {"composition": p["composition"] | {"design": bad}})
    assert asked(), "the saved design is checked again, not only on the way in"
    nothing_gets_out(client, pid)
    assert press(client, pid, {**body_of(client, pid)}).status_code >= 400


def body_of(client, pid):
    v = view(client, pid)
    return {k: v[k] for k in ("version", "review_token", "contacts_token")}


def test_a_genuine_photo_is_not_accepted_as_decoration(client):
    pid = designed(client)
    assert put(client, pid, DESIGN | {"art": {"asset_id": photo()}}).status_code == 400
    assert put(client, pid, DESIGN, palette="rainbow").status_code == 400


def test_changing_the_design_never_changes_a_fact_and_needs_every_check_again(client):
    pid = designed(client)
    assert press(client, pid).status_code == 200
    before = posts.get(pid)
    assert put(client, pid, DESIGN | {"layout": "panel"}, palette="burgundy_cream").status_code == 200
    after = posts.get(pid)
    assert after["status"] == "draft" and hold(pid)
    assert after["composition"]["text"] == before["composition"]["text"] and after["composition"]["permit"] == before["composition"]["permit"]
    assert after["caption"] == before["caption"] and after["review"]["deal"]["facts"] == before["review"]["deal"]["facts"]
    token = posts.release_token(before)
    assert client.get(f"/api/posts/{pid}/download", params={"token": token}).status_code >= 400


def test_a_changed_price_is_drawn_again_in_the_same_design(client):
    pid = designed(client)
    assert save(client, pid, facts=FACTS | {"price": "Starting from AED 1.3 million*"}).status_code == 200
    comp = posts.get(pid)["composition"]
    assert comp["design"] == DESIGN and comp["text"]["price"] == "Starting from AED 1.3 million*"


def test_the_switch_off_changes_nothing_for_2b_and_keeps_a_designed_deal_working(client, monkeypatch):
    pid = designed(client)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", False)
    assert not view(client, pid)["design"].get("creative")
    assert client.get(f"/api/deals/{pid}/designs").status_code == 400 and put(client, pid, DESIGN).status_code == 400
    assert press(client, pid).status_code == 200                    # it was made before; its rules still run
    old = start(client, flyer(1080, 5))
    settle(client, old, text="https://permit.example.test/advert?id=7100000003", number="7100000003")
    assert put(client, old).status_code == 200 and "design" not in posts.get(old)["composition"]


def test_2b_rules_still_hold_a_designed_advert(client):
    pid = start(client)
    assert put(client, pid, DESIGN).status_code == 200
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client)).status_code == 200
    comp = posts.get(pid)["composition"]
    db.update("posts", "id", pid, {"composition": comp | {"text": comp["text"] | {"price": "AED 1 million"}}})
    nothing_gets_out(client, pid)


# ------------------------------------------------------------------ keep the flyer, or make our own

def test_a_clear_flyer_is_kept_and_a_patchy_or_small_one_is_rebuilt(client):
    pid = start(client, flyer(1400, 3))
    assert view(client, pid)["design"]["method"] == "adapt"
    p = posts.get(pid)
    d = p["review"]["deal"]
    covered = p | {"composition": p["composition"] | {"patches": [{"x": 0, "y": 0.7, "w": 1, "h": 0.25, "mode": "smooth"}]}}
    assert creative.recommend(covered, d)["method"] == "rebuild"
    assert creative.recommend(p, d | {"attention": ["agent"]})["method"] == "rebuild"
    assert creative.recommend(covered, d | {"facts": {}})["method"] == "hold"
    settle(client, pid)                                               # a square flyer above the permit strip is still kept
    assert view(client, pid)["design"]["method"] == "adapt"
    tall = p | {"composition": p["composition"]}
    a = db.one("SELECT * FROM assets WHERE id=?", (d["asset_id"],))
    db.update("assets", "id", a["id"], {"height": a["width"] * 16 // 9})
    assert creative.recommend(tall, d | {"permit": {"choice": "qr"}})["method"] == "rebuild"
    db.update("assets", "id", a["id"], {"height": a["height"]})
    small = start(client, flyer(640, 9))
    v = view(client, small)["design"]
    assert v["method"] == "rebuild" and v["why"]


def test_free_designs_need_no_provider_are_repeatable_and_change_nothing(client):
    pid = start(client)
    before = posts.get(pid)
    a, b = (client.get(f"/api/deals/{pid}/designs").json() for _ in range(2))
    assert a == b and len(a["designs"]) >= 3 and posts.get(pid) == before
    assert len({json.dumps(o["design"]) + o["palette"] for o in a["designs"]}) == len(a["designs"]) and all(o["by"] == "app" and not o["stand_in"] for o in a["designs"])
    o = a["designs"][0]
    assert put(client, pid, o["design"], o["picture"], o["palette"]).status_code == 200


def test_designs_that_would_cut_away_most_of_the_picture_come_last_or_not_at_all(client):
    pid = designed(client, picture={"asset_id": photo()})
    shown = [o["shown"] for o in client.get(f"/api/deals/{pid}/designs").json()["designs"]]
    assert shown == sorted(shown, reverse=True) and shown[0] >= 0.5


# ------------------------------------------------------------------ regular posts

WORDS = {"kicker": "Dubai market", "headline": "What buyers should check", "body": "A short explanation that fits on two lines.", "cta": "Message us to learn more"}


def post(comp=None, **kw):
    comp = comp or comp_for("editorial", text=WORDS)
    return posts.create({"title": "Rent or buy?", "category": "education", "caption": "A short guide. Reply GUIDE.", "composition": comp} | kw)


def test_a_regular_post_gets_new_designs_with_the_same_words(client):
    p = post()
    r = client.get(f"/api/posts/{p['id']}/designs")
    assert r.status_code == 200, r.text
    got = r.json()["designs"]
    assert len(got) >= 2 and posts.get(p["id"])["version"] == p["version"]
    o = got[0]
    r = client.post(f"/api/posts/{p['id']}/design", json={k: o[k] for k in ("layout", "palette", "background")} | {"version": p["version"]})
    assert r.status_code == 200, r.text
    q = posts.get(p["id"])
    assert q["composition"]["text"] == p["composition"]["text"] and q["caption"] == p["caption"] and q["status"] == "draft"
    assert q["composition"]["layout"] == o["layout"] and q["composition"].get("contact") == p["composition"].get("contact")
    assert client.post(f"/api/posts/{p['id']}/design", json={k: o[k] for k in ("layout", "palette", "background")} | {"version": p["version"]}).status_code == 409


def test_a_genuine_photo_stays_on_a_regular_post(client):
    bg = {"kind": "asset", "asset_id": photo()}
    p = post(comp_for("editorial", text=WORDS, background=bg))
    assert creative.regular_comp(p, {"layout": "insight", "palette": "navy_gold", "background": "geometric"})["background"] == bg
    assert not {"bigword", "market_notes"} & set(creative.regular_shape(p)["layouts"])
    got = client.get(f"/api/posts/{p['id']}/designs").json()["designs"]
    assert got
    for o in got:
        assert o["background"] == "keep" and o["layout"] not in ("bigword", "market_notes")
    r = client.post(f"/api/posts/{p['id']}/design", json={"layout": "bigword", "palette": "navy_gold", "background": "keep", "version": p["version"]})
    assert r.status_code == 400                                       # that design shows no picture, so the photo would vanish
    assert client.post(f"/api/posts/{p['id']}/design", json={"layout": "insight", "palette": "navy_gold", "background": "geometric", "version": p["version"]}).status_code == 400
    assert posts.get(p["id"])["composition"]["background"] == bg


@pytest.mark.parametrize("layout,back,photo_there,ok", [("editorial", "geometric", False, False), ("editorial", "scene", False, True), ("editorial", "keep", True, True),
                                                       ("bigword", "geometric", False, True), ("bigword", "scene", False, False), ("market_notes", "library", False, False), ("bigword", "keep", True, False)])
def test_a_picture_window_is_never_empty_and_a_picture_never_vanishes(layout, back, photo_there, ok):
    assert creative.suits(layout, back, photo_there) is ok


@pytest.mark.parametrize("bad", [{"layout": "editorial"}, {"layout": "listing"}, {"layout": "developer"}, {"palette": "rainbow"}, {"background": "skyline_dusk"}, {"background": None}])
def test_a_regular_design_outside_the_lists_is_refused(client, bad):
    p = post()
    r = client.post(f"/api/posts/{p['id']}/design", json={"layout": "insight", "palette": "navy_gold", "background": "geometric", "version": p["version"]} | bad)
    assert r.status_code == 400 and posts.get(p["id"])["version"] == p["version"]


def test_posts_that_must_keep_their_design_are_refused(client):
    ids = [post(carousel_comp())["id"], post(category="listing")["id"], post(category="testimonial")["id"], start(client)]
    gone = post()["id"]
    db.update("posts", "id", gone, {"deleted": 1})
    done = post()["id"]
    db.update("posts", "id", done, {"status": "posted"})
    for pid in [*ids, gone, done]:
        assert client.get(f"/api/posts/{pid}/designs").status_code >= 400, pid
        assert client.post(f"/api/posts/{pid}/design", json={"layout": "insight", "palette": "navy_gold", "background": "geometric", "version": 1}).status_code >= 400


def test_regular_designs_are_off_without_the_switch(client, monkeypatch):
    p = post()
    monkeypatch.setattr(config, "CREATIVE_DESIGN", False)
    assert client.get(f"/api/posts/{p['id']}/designs").status_code == 400
    assert client.post(f"/api/posts/{p['id']}/design", json={"layout": "insight", "palette": "navy_gold", "background": "geometric", "version": p["version"]}).status_code == 400
    assert client.get("/api/status").json()["designs"] is False


def test_every_palette_keeps_deal_words_readable_over_decoration(client):
    art = add_art()
    pid = start(client)
    for palette in PALETTES:
        for a in ({"pattern": "geometric"}, {"asset_id": art["id"]}):
            comp = permits.composed(posts.get(pid)["composition"] | {"style": "clean", "picture": None, "palette": palette, "design": {"layout": "top", "frame": "plain", "art": a}},
                                    posts.get(pid)["review"]["deal"])
            im, info = engine.render(comp, db.get_settings())
            dd.verify(im, comp, info, comp["text"])


def test_nothing_new_is_on_by_default():
    text = (config.APP_ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert 'CREATIVE_DESIGN = os.environ.get("GEP_CREATIVE_DESIGN"' in text
    assert deals.permits.composed({"style": "clean"}, {"project": "A", "developer": "B"}).get("design") is None
