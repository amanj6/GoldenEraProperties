"""Milestone 2C, C3: artwork, scenes and design suggestions with an offline stand-in. Nothing here is made by AI, and
nothing shows what a real model would make, accept or cost."""
from __future__ import annotations

import json
import subprocess
import sys

import httpx
import pytest

from app import ai_budget, ai_jobs, ai_trial, backup, config, creative, creative_ai as ca, creative_box as box, db, posts
from app.creative import ART, SCENE
from app.providers import openai_api, openai_mock
from app.render import engine
from tests import qr_reader
from tests.creative_helpers import add_art, art_png, fake_ai, ledger, photo, png
from tests.helpers import comp_for, contacts_seen, flyer
from tests.test_2b_permits import nothing_gets_out, press, save, settle, start, switches_on
from tests.test_2c_designs import DESIGN, put

TICKS = {k: list(v) for k, v in creative.CONFIRM.items()}


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


@pytest.fixture
def ai(monkeypatch):
    return fake_ai(monkeypatch)


def made(ai, role=ART, theme="geometric", palette="navy_gold", **kw):
    r = ca.ask_picture(role, theme, palette, **kw)
    assert r["ok"], r
    for b in list(ai.batches):
        ai.finish(b)
    ca.recover()
    return r["key"]


def billable(ai):
    return [c for c in ai.calls if c[0] == "POST" and ("batches" in c[1] or "responses" in c[1] or "images" in c[1])]


def use(client, key, ok=True, **kw):
    w = next(a for a in client.get("/api/artwork").json()["waiting"] if a["key"] == key)
    return client.post(f"/api/artwork/waiting/{key}", json={"use": ok, "sha256": w["sha256"], "confirmed": TICKS[w["role"]]} | kw)


# ------------------------------------------------------------------ money: the existing ledger, once

def test_artwork_is_asked_for_once_and_reused_by_every_advert(client, ai):
    key = made(ai)
    n = len(billable(ai))
    assert n == 1 and ca.ask_picture(ART, "geometric", "navy_gold")["waiting"] == key
    assert use(client, key).status_code == 200
    a = creative.find(key)
    for i in range(2):
        pid = start(client, None, price=f"AED {i + 1} million")
        assert put(client, pid, DESIGN | {"art": {"asset_id": a["id"]}}).status_code == 200
        save(client, pid, facts={"price": f"AED {i + 3} million"})
    assert ca.ask_picture(ART, "geometric", "navy_gold")["reused"] == a["id"] and len(billable(ai)) == n
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "settled" and s["envelope"] == "pilot" and 0 < s["actual"] <= s["reserved"]


def test_a_picture_that_was_turned_down_or_stopped_is_not_bought_again(client, ai):
    key = made(ai)
    assert use(client, key, ok=False, confirmed=[]).status_code == 200 and not creative.find(key)
    assert ca.ask_picture(ART, "geometric", "navy_gold")["code"] == "decided"
    ca.recover()
    assert not box.waiting() and len(billable(ai)) == 1
    second = made(ai, variant=2)                                     # only on purpose
    use(client, second)
    assert client.post(f"/api/artwork/{creative.find(second)['id']}/stop", json={}).status_code == 200
    assert ca.ask_picture(ART, "geometric", "navy_gold", variant=2)["code"] == "decided" and len(billable(ai)) == 2


def test_repeating_while_a_request_is_open_sends_nothing(ai):
    assert ca.ask_picture(ART, "rays", "navy_gold")["ok"]
    r = ca.ask_picture(ART, "rays", "navy_gold")
    assert not r["ok"] and len(billable(ai)) == 1
    assert len(ledger("SELECT * FROM ai_spend")) == 1


def test_recovery_after_a_stop_never_sends_again(client, ai):
    r = ca.ask_picture(ART, "waves", "navy_gold")
    n = len(billable(ai))
    assert ca.recover()["now_waiting"] == 0
    for b in list(ai.batches):
        ai.finish(b)
    assert ca.recover()["now_waiting"] == 1 and ca.recover()["now_waiting"] == 0
    assert box.is_waiting(r["key"]) and len(billable(ai)) == n


def test_the_pilot_limit_also_stops_artwork_and_free_designs_remain(client, ai):
    with ai_budget.tx() as c:
        ai_budget.reserve(c, "pilot", "image", int(0.95 * ai_budget.USD), "test", 0, db.get_settings())
    r = ca.ask_picture(ART, "waves", "navy_gold")
    assert not r["ok"] and not billable(ai)
    pid = start(client)
    assert client.get(f"/api/deals/{pid}/designs").json()["designs"]


def test_the_delivered_app_refuses_every_live_creative_request(ai, monkeypatch):
    def never(request):
        raise AssertionError("sent")
    live = httpx.HTTPTransport()
    monkeypatch.setattr(live, "handle_request", never)
    assert ai_budget.CREATIVE_APPROVED is False and openai_api.LIVE_AUTHORISED is False and openai_api.PILOT_MANIFEST is None
    assert ca.ask_picture(ART, "waves", "navy_gold", transport=live)["code"] == "not_approved"
    assert ca.ask_recipe("deal", {"details": [], "words": "few", "picture": False}, transport=live)["code"] == "not_approved"
    monkeypatch.setattr(ai_budget, "CREATIVE_APPROVED", True)         # even then the older locks hold
    assert not ca.ask_picture(ART, "waves", "navy_gold", transport=live)["ok"] and not ledger("SELECT * FROM ai_spend")


def test_the_web_app_never_loads_the_part_that_can_send():
    code = ("import sys, app.main; print([m for m in ('app.creative_ai', 'app.cleanup_ai', 'app.flyer_openai', 'app.ai_jobs', 'app.ai_budget') if m in sys.modules])")
    env = {"PATH": "/usr/bin", "GEP_DATA_DIR": str(config.DATA_DIR), "GEP_SECRETS_DIR": str(config.secrets_dir()), "GEP_CREATIVE_DESIGN": "1"}
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=config.APP_ROOT, env=env, capture_output=True, text=True)
    assert r.stdout.strip() == "[]", r.stderr


# ------------------------------------------------------------------ what is asked

def test_no_request_contains_anything_about_an_advert(client, ai):
    start(client)
    for role in creative.THEMES:
        for theme in creative.THEMES[role]:
            for pal in ca._COLOURS:
                text = ca.prompt(role, theme, pal)
                assert not any(w in text for w in ("Demo Tower", "Sample Developers", "AED", "Marina", "Dubai", "+971", "http"))
    assert "no buildings, skyline" in ca.prompt(ART, "waves", "navy_gold").replace("Pattern only: ", "")
    shape = creative.shape_of({"facts": {"price": "AED 1.2 million", "location": "Dubai Marina"}, "project": "Demo Tower"}, None)
    sent = json.dumps(ca.recipe_body("deal", shape))
    assert not any(w in sent for w in ("1.2", "Marina", "Demo Tower"))


def test_the_prompt_lists_cover_every_theme_and_palette():
    from app.render.palettes import PALETTES
    assert set(ca._LOOK) == set(creative.THEMES[ART]) and set(ca._SCENE) == set(creative.THEMES[SCENE]) and set(ca._COLOURS) <= set(PALETTES)


# ------------------------------------------------------------------ waiting, accepting, promotion

def test_a_waiting_picture_is_nowhere_in_the_app_until_a_person_accepts_it(client, ai):
    key = made(ai)
    assert not db.query("SELECT 1 FROM assets WHERE kind IN ('deco_art','scene')") and creative.library() == []
    f = backup.create() if hasattr(backup, "create") else None
    assert f is None or key not in str(f)
    assert not list(config.DATA_DIR.rglob(f"*{key}*"))
    assert client.get(f"/api/artwork/waiting/{key}").content[:4] == b"\x89PNG"


@pytest.mark.parametrize("wrong", [{"confirmed": []}, {"confirmed": ["abstract"]}, {"confirmed": "abstract clear"}, {"sha256": "0" * 64}, {"sha256": None}, {"use": "yes"}, {"use": 1}])
def test_accepting_needs_both_statements_about_exactly_the_shown_picture(client, ai, wrong):
    key = made(ai)
    assert use(client, key, **wrong).status_code == 400
    assert creative.library() == [] and box.is_waiting(key)


def test_a_waiting_file_changed_on_disk_cannot_be_accepted(client, ai):
    key = made(ai)
    (config.ai_trial_dir() / "creative" / "waiting" / f"{key}.png").write_bytes(art_png(9))
    assert client.get(f"/api/artwork/waiting/{key}").status_code == 400 and use(client, key).status_code == 400


def test_accepted_artwork_records_where_it_came_from(client, ai):
    key = made(ai)
    use(client, key)
    m = creative.find(key)["meta"]
    assert m["role"] == ART and m["stand_in"] is True and m["request_ref"] == ledger("SELECT id FROM ai_job_items")[0]["id"] and m["requested_at"] and m["accepted_at"]
    assert m["sha256"] == creative.file_hash(creative.find(key)) and m["confirmed"] == ["abstract", "clear"]


def about(**kw):
    return {"role": ART, "theme": "waves", "palette": "navy_gold", "shape": "tall", "version": "creative-1", "key": "a" * 24, "stand_in": False} | kw


@pytest.mark.parametrize("picture", [lambda: art_png(1, (800, 1000)), lambda: art_png(1, (1280, 1024)),
                                     lambda: png(__import__("PIL.Image", fromlist=["Image"]).new("RGB", (1024, 1280), (9, 9, 9)))])
def test_pictures_of_the_wrong_shape_or_empty_ones_are_refused(picture):
    with pytest.raises(creative.CreativeError):
        creative.accept(picture(), about(), TICKS[ART])


def test_a_picture_with_a_code_or_an_unknown_role_is_refused():
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(art_png())).convert("RGB")
    im.paste(qr_reader.code("https://wa.me/971509990000"), (300, 300))
    with pytest.raises(creative.CreativeError, match="QR"):
        creative.accept(png(im), about(), TICKS[ART])
    for bad in ({"role": "poster"}, {"role": "clean_patch"}, {"theme": "skyline"}):
        with pytest.raises(creative.CreativeError):
            creative.accept(art_png(), about(**bad), TICKS[ART])


def test_stand_ins_can_never_enter_the_real_data_folder(client, ai, monkeypatch, tmp_path):
    key = made(ai)
    monkeypatch.setattr(config, "APP_ROOT", tmp_path)                  # the test folder now is "the app's own data"
    assert not creative.demo_folder()
    with pytest.raises(creative.CreativeError, match="demonstration"):
        creative.accept(art_png(), about(stand_in=True), TICKS[ART])
    with pytest.raises(creative.CreativeError):
        creative.accept(art_png(), about(stand_in=None), TICKS[ART])   # unclear counts as a stand-in
    assert box.is_waiting(key)


# ------------------------------------------------------------------ where artwork may be used

def deal_with(client, art_id):
    pid = start(client)
    settle(client, pid)
    assert put(client, pid, DESIGN | {"art": {"asset_id": art_id}}).status_code == 200
    return pid


def test_a_stand_in_is_marked_on_the_picture_and_never_approved(client, ai):
    key = made(ai)
    use(client, key)
    pid = deal_with(client, creative.find(key)["id"])
    from tests.helpers import drawn_text
    with drawn_text() as seen:
        engine.render(posts.get(pid)["composition"], db.get_settings())
    assert any("STAND-IN" in s for s in seen)
    nothing_gets_out(client, pid)
    assert press(client, pid).status_code >= 400


def test_accepted_decoration_can_be_approved_on_a_deal(client):
    pid = deal_with(client, add_art()["id"])
    assert press(client, pid).status_code == 200


def test_a_scene_can_never_be_on_a_deal(client):
    s = add_art(SCENE, "keys")
    pid = start(client)
    settle(client, pid)
    assert put(client, pid, DESIGN | {"art": {"asset_id": s["id"]}}).status_code == 400
    assert put(client, pid, DESIGN, {"asset_id": s["id"]}).status_code == 400
    assert put(client, pid, DESIGN, {"asset_id": add_art()["id"]}).status_code == 400       # nor decoration as the property
    comp = posts.get(pid)["composition"]
    for sneak in ({"picture": {"asset_id": add_art(theme="mosaic")["id"]}, "style": "clean"}, {"picture": {"asset_id": s["id"]}, "style": "clean"}, {"design": DESIGN | {"art": {"asset_id": s["id"]}}, "style": "clean"}, {"background": {"kind": "asset", "asset_id": s["id"]}}):
        db.update("posts", "id", pid, {"composition": comp | sneak})
        assert creative.hold(posts.get(pid))[0] == "art"
        nothing_gets_out(client, pid)
    teaser = regular(s, category="education")
    assert creative.hold(teaser) is None and creative.hold(teaser | {"review": {"from_deal": pid}, "source": {"from_post": pid}}) == ("art", creative.NOT_DEAL)


def regular(scene, **kw):
    text = kw.pop("text", {"headline": "Thinking of moving?", "cta": "Message us"})
    return posts.create({"title": "Moving", "category": "education", "caption": "Reply MOVE and we will help.",
                         "composition": comp_for("editorial", text=text, background={"kind": "asset", "asset_id": scene["id"]}) | kw.pop("comp", {})} | kw)


def test_a_scene_always_says_illustrative_on_a_regular_post(client):
    s = add_art(SCENE, "keys")
    p = regular(s, comp={"illustrative_tag": False})
    from tests.helpers import drawn_text
    with drawn_text() as seen:
        im, info = engine.render(p["composition"], db.get_settings())
    assert any("llustrative" in t for t in seen) and creative.hold(p) is None
    assert not posts.validate_rendered(p, db.get_settings(), [im], info)["blockers"]
    unmarked = info | {"boxes": [b for b in info["boxes"] if b[0] != "tag"]}
    assert "scene" in [b["code"] for b in posts.validate_rendered(p, db.get_settings(), [im], unmarked)["blockers"]]


@pytest.mark.parametrize("layout", [n for n in creative.PLAIN_LAYOUTS if creative.suits(n, "scene", False)])
def test_the_illustrative_label_never_lies_on_words_or_the_logo(client, layout):
    from PIL import ImageChops
    from PIL import Image, ImageOps
    calm = png(ImageOps.colorize(Image.linear_gradient("L").resize((1024, 1280)), (120, 90, 60), (200, 170, 130)))
    p = regular(add_art(SCENE, "keys", picture=calm), comp={"layout": layout}, text={"kicker": "Guide", "headline": "Thinking of moving to a new home?", "cta": "Reply MOVE"})
    comp = p["composition"]
    marked, info = engine.render(comp, db.get_settings())
    x0, y0, x1, y1 = next(b for n, b in info["boxes"] if n == "tag")
    real = engine.draw_illustrative_tag
    engine.draw_illustrative_tag = lambda ctx: None
    try:
        plain, _ = engine.render(comp, db.get_settings())
    finally:
        engine.draw_illustrative_tag = real
    assert ImageChops.difference(marked, plain).getbbox()
    lo, hi = plain.crop((x0, y0, x1, y1)).convert("L").getextrema()
    assert hi - lo < 70, "something is drawn where the label goes"


@pytest.mark.parametrize("words", ["2-bed, sea view, AED 1.2M, call now", "Two bedroom homes", "Studios from 700,000", "1,200 sq ft", "60/40 payment plan", "Handover soon", "Golf views", "Only 3 homes left",
                                   "Near the Burj", "Homes for sale", "\u062f\u0628\u064a \u0645\u0627\u0631\u064a\u0646\u0627", "10% off"])
def test_a_scene_is_refused_beside_an_offer_a_landmark_or_letters_the_app_cannot_check(client, words):
    s = add_art(SCENE, "keys")
    assert creative.hold(regular(s)) is None
    assert creative.hold(regular(s, caption=words))[0] == "art" and creative.hold(regular(s, text={"headline": words}))[0] == "art"


@pytest.mark.parametrize("change", [{"caption": "Homes in Dubai Marina"}, {"title": "Palm Jumeirah homes"}, {"hashtags": "#DubaiMarina"}, {"text": {"headline": "Demo Tower"}}, {"category": "location"}])
def test_a_scene_is_refused_on_a_post_that_names_a_place_or_project(client, change):
    start(client)                                                        # so that "Demo Tower" is a known project
    p = regular(add_art(SCENE, "keys"), **change)
    assert creative.hold(p)[0] == "art"
    r = client.post(f"/api/posts/{p['id']}/approve", json={"checked": [i["id"] for i in __import__("app.content.checks", fromlist=["x"]).checklist_for(p, db.get_settings())],
                                                              "version": p["version"], "contacts_token": contacts_seen()})
    assert r.status_code >= 400 and posts.get(p["id"])["status"] == "draft"


def test_stopping_or_changing_artwork_holds_unposted_posts(client):
    a = add_art()
    pid = deal_with(client, a["id"])
    creative.withdraw(a["id"])
    nothing_gets_out(client, pid)
    assert creative.hold(posts.get(pid)) == ("art", creative.STOPPED) and creative.hold(posts.get(pid), ended_ok=True) is None
    b = add_art(theme="marble", seed=5)
    other = start(client, flyer(1080, 8))
    settle(client, other, text="https://permit.example.test/advert?id=7100000009", number="7100000009")
    assert put(client, other, DESIGN | {"art": {"asset_id": b["id"]}}).status_code == 200
    from app import storage
    storage.asset_path(b).write_bytes(art_png(20))
    assert press(client, other).status_code >= 400


def test_library_artwork_cannot_come_back_as_a_genuine_photo(client):
    from app import storage
    a = add_art(SCENE, "keys")
    data = storage.asset_path(a).read_bytes()
    r = client.post("/api/assets", files={"file": ("photo.png", data, "image/png")}, data={"kind": "background", "permission": "true"})
    assert r.status_code >= 400
    from PIL import Image
    import io
    b = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").resize((800, 1000)).save(b, "JPEG", quality=70)
    assert client.post("/api/assets", files={"file": ("p.jpg", b.getvalue(), "image/jpeg")}, data={"kind": "background", "permission": "true"}).status_code >= 400
    assert client.post("/api/assets", files={"file": ("p.png", png(__import__("tests.creative_helpers", fromlist=["villa"]).villa()), "image/png")},
                       data={"kind": "background", "permission": "true"}).status_code == 200


# ------------------------------------------------------------------ suggestions (recipes)

SHAPE = {"details": ["price"], "words": "few", "picture": False}
ROW = {"layout": "panel", "frame": "plain", "art": "rays", "palette": "navy_gold"}


def test_a_suggestion_is_used_for_every_deal_of_that_shape(client, ai):
    ai.copy_output = {"designs": [ROW]}
    pid = start(client, None, price="AED 1 million")
    d = posts.get(pid)["review"]["deal"]
    shape = creative.shape_of(d, None)
    assert ca.ask_recipe("deal", shape)["ok"] and ca.ask_recipe("deal", shape)["reused"]
    first = client.get(f"/api/deals/{pid}/designs").json()["designs"][0]
    assert first["by"] == "stand-in suggestion, not AI" and first["design"]["layout"] == "panel"
    save(client, pid, facts={"price": "AED 2 million"})
    assert creative.shape_of(posts.get(pid)["review"]["deal"], None) == shape and len(billable(ai)) == 1


@pytest.mark.parametrize("answer", [{"designs": []}, {"designs": [ROW | {"text": "Sea view"}]}, {"designs": [ROW | {"layout": "poster"}]}, {"designs": [ROW] * 4},
                                    {"designs": [ROW], "caption": "x"}, {"designs": [{"layout": "panel"}]}, {"designs": [ROW | {"art": ["rays"]}]}, []])
def test_an_answer_with_anything_unknown_is_not_used_and_the_free_designs_remain(client, ai, answer):
    ai.copy_output = answer
    pid = start(client, None, price="AED 1 million")
    shape = creative.shape_of(posts.get(pid)["review"]["deal"], None)
    ca.ask_recipe("deal", shape)
    assert box.recipe("deal", shape) is None
    got = client.get(f"/api/deals/{pid}/designs").json()["designs"]
    assert got and all(o["by"] == "app" for o in got)
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "settled"                                     # the cost is still recorded


def test_a_saved_suggestion_changed_on_disk_is_checked_again(client, ai):
    ai.copy_output = {"designs": [ROW]}
    assert ca.ask_recipe("deal", SHAPE)["ok"]
    assert box.recipe("deal", SHAPE)
    (f,) = (config.ai_trial_dir() / "creative" / "recipes").glob("*.json")
    f.write_text(json.dumps(json.loads(f.read_text()) | {"designs": [ROW | {"layout": "poster"}]}))
    assert box.recipe("deal", SHAPE) is None


def test_the_phone_copy_has_no_artwork_desk(client, ai, monkeypatch):
    key = made(ai)
    monkeypatch.setattr(config, "PHONE_MODE", True)
    assert box.waiting() == [] and box.recipe("deal", SHAPE) is None
    with pytest.raises(creative.CreativeError):
        box.decide(key, True, TICKS[ART], "x")


def test_the_artwork_page_is_empty_when_switched_off(client, ai, monkeypatch):
    made(ai)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", False)
    assert client.get("/api/artwork").json() == {"on": False, "waiting": [], "library": []}
    assert ca.ask_picture(ART, "marble", "navy_gold")["code"] == "off"


def test_command_window_reuses_a_photo_free_path(client, ai):
    p = posts.create({"title": "x", "category": "education", "caption": "c", "composition": comp_for("editorial", background={"kind": "asset", "asset_id": photo()})})
    shape = creative.regular_shape(p)
    assert shape["photo"] and box.allowed("regular", shape)["background"] == ["keep"]
    assert ai_trial.results() == [] and ai_jobs and openai_mock
