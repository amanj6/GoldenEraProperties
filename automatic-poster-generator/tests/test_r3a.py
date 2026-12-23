"""R3A: one shared validation, run on the pictures that are actually drawn and the caption that
would be posted. The check screen, approval and every route that makes a new saved picture use
the same result. Blockers hold a post; advice never does. Older checklist fields stay as they were."""
from __future__ import annotations

import io
import socket

import pytest
from PIL import Image

from app import config, db, posts
from app.render import engine
from app.content import purpose
from tests.helpers import carousel_comp, check_deal, comp_for, contacts_seen, flyer


def make(client, comp, caption="Clear words for the caption.", kind="create", title="R3A", **extra) -> dict:
    r = client.post("/api/posts", json={"kind": kind, "title": title, "composition": comp, "caption": caption} | extra)
    assert r.status_code == 200, r.text
    return r.json()


def checklist(client, pid) -> dict:
    r = client.get(f"/api/posts/{pid}/checklist")
    assert r.status_code == 200, r.text
    return r.json()


def approve(client, pid):
    items = [i["id"] for i in checklist(client, pid)["items"]]
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"]})


def exports() -> set:
    return {f.name for f in (config.DATA_DIR / "exports").iterdir()} if (config.DATA_DIR / "exports").exists() else set()


def codes(lst) -> set:
    return {x["code"] for x in lst}


def assert_held(client, pid, code, slide=None):
    """Review, approval and a new saved picture all agree: the post is held, nothing is saved."""
    before = exports()
    cl = checklist(client, pid)
    assert {"items", "problems", "warnings"} <= set(cl)           # the older fields are kept
    hit = [b for b in cl["blockers"] if b["code"] == code]
    assert hit, cl["blockers"]
    if slide:
        assert hit[0].get("slide") == slide and f"Slide {slide}" in hit[0]["message"]
    assert hit[0]["message"] in cl["problems"]                     # the check screen shows it, unchanged UI
    r = approve(client, pid)
    assert r.status_code == 400 and r.json()["detail"] in (cl["problems"][0], purpose.LISTING, purpose.SERVICES)
    assert posts.get(pid)["status"] == "draft"
    with pytest.raises(posts.NotReady):                            # the laptop-after-phone-check route
        posts.render_export(pid)
    assert exports() == before                                     # nothing partial was saved
    return cl


# ------------------------------------------------------------------ the shared result

def test_checklist_keeps_old_fields_and_adds_the_shared_result(client):
    p = make(client, carousel_comp(4))
    cl = checklist(client, p["id"])
    assert {"items", "problems", "warnings", "review", "slides", "needs_date"} <= set(cl)
    assert cl["blockers"] == [] and cl["problems"] == []
    ev = cl["evidence"]
    assert len(ev["slides"]) == 4 and all(s["size"] == [1080, 1350] and s["own_words_drawn"] > 0 for s in ev["slides"])
    assert ev["render_inputs"] == posts.render_inputs_key(posts.get(p["id"]))
    # the evidence describes the very pictures that are drawn
    images, _ = engine.render_all(posts.get(p["id"])["composition"], db.get_settings())
    import hashlib
    assert [s["sha256"] for s in ev["slides"]] == [hashlib.sha256(im.tobytes()).hexdigest() for im in images]
    assert approve(client, p["id"]).status_code == 200


def test_blank_inner_slide_with_a_valid_footer_is_held_everywhere(client):
    comp = carousel_comp(4)
    comp["slides"][2] = {"layout": "step", "text": {}}             # the footer and everything else is fine
    p = make(client, comp)
    cl = assert_held(client, p["id"], "blank", slide=3)
    assert cl["evidence"]["slides"][2]["own_words_drawn"] == 0
    assert all(s["own_words_drawn"] > 0 for i, s in enumerate(cl["evidence"]["slides"]) if i != 2)
    # once the slide has its words, it can be approved and all slides are saved
    comp["slides"][2] = {"layout": "step", "text": {"headline": "Step 2", "body": "Short and clear."}}
    p = client.put(f"/api/posts/{p['id']}", json={"composition": comp, "version": p["version"]}).json()
    assert approve(client, p["id"]).status_code == 200
    assert len(posts._export_images(config.DATA_DIR / posts.get(p["id"])["export_file"])) == 4


def test_truncated_inner_slide_is_held(client):
    comp = carousel_comp(4)
    comp["slides"][1]["text"]["headline"] = " ".join(["Remarkably long headline words"] * 12)
    p = make(client, comp)
    assert_held(client, p["id"], "truncated", slide=2)


def test_text_the_layout_had_no_room_for_is_held(client):
    comp = comp_for("listing", qr={"asset_id": None})
    comp["text"] = {"kicker": "Just listed", "headline": "2-bed apartment", "area": "in Dubai Marina",
                    "details": "2 beds · 2 baths · 1,250 sq ft", "price": "AED 2,400,000",
                    "cta": "Message us for details"}
    p = make(client, comp)
    cl = checklist(client, p["id"])
    om = [b for b in cl["blockers"] if b["code"] == "content_omitted"]
    assert om and "call to action" in om[0]["message"]
    assert cl["evidence"]["slides"][0]["omitted"] == ["cta"]


def test_list_points_left_out_are_held(client):
    comp = comp_for("checklist")
    comp["text"]["points"] = [f"Point number {i}" for i in range(1, 15)]
    p = make(client, comp)
    assert_held(client, p["id"], "content_dropped")


def test_placeholder_logo_is_held(client, monkeypatch):
    monkeypatch.setattr(engine, "_logo_image", lambda *a, **k: None)
    p = make(client, comp_for("editorial"))
    assert_held(client, p["id"], "logo_placeholder")


@pytest.mark.parametrize("key,value", [("email", "info at goldenera"), ("phone", "12"), ("website", "golden era")])
def test_invalid_mandatory_contacts_are_held(client, key, value):
    db.set_settings({key: value})
    p = make(client, comp_for("editorial"))
    cl = assert_held(client, p["id"], "contacts")
    assert key in cl["blockers"][0]["message"]


def test_missing_contact_is_held(client):
    db.set_settings({"email": ""})
    p = make(client, comp_for("editorial"))
    assert_held(client, p["id"], "contacts")


def test_missing_chosen_photo_is_held(client):
    comp = comp_for("editorial", background={"kind": "photo", "photo_id": "gone-photo"})
    p = make(client, comp)
    assert_held(client, p["id"], "missing_image")


def test_unresolved_placeholders_are_held(client):
    comp = comp_for("editorial")
    comp["text"]["headline"] = "Prices in [area]"
    p = make(client, comp)
    assert_held(client, p["id"], "placeholder")
    p2 = make(client, comp_for("editorial"), caption="Call us about [project name].")
    assert_held(client, p2["id"], "placeholder")


def test_wrong_size_is_held(client, monkeypatch):
    p = make(client, comp_for("editorial"))
    real = engine.render_all

    def small(comp, settings, size=None):
        ims, info = real(comp, settings, size)
        return [im.resize((1000, 1000)) for im in ims], info
    monkeypatch.setattr(engine, "render_all", small)
    assert_held(client, p["id"], "size")


@pytest.mark.parametrize("n", [1, 21])
def test_wrong_slide_count_is_held(client, n):
    comp = carousel_comp(3)
    comp["slides"] = ([{"layout": "cover", "text": {"headline": "Only one"}}] if n == 1 else
                      [{"layout": "step", "text": {"headline": f"Step {k}"}} for k in range(n)])
    p = make(client, comp)
    assert_held(client, p["id"], "slide_count")


def test_flat_developer_picture_is_held_and_a_real_one_is_not(client):
    buf = io.BytesIO()
    Image.new("RGB", (1080, 1080), (30, 40, 60)).save(buf, "PNG")
    blank = client.post("/api/developer/upload", files={"file": ("b.png", buf.getvalue(), "image/png")}).json()["asset"]
    p = client.post("/api/developer/create", json={"source_asset": blank["id"], "project_name": "Test Tower"}).json()
    before, cl = exports(), checklist(client, p["id"])
    hit = [b for b in cl["blockers"] if b["code"] == "blank"]
    assert hit and hit[0]["message"] in cl["problems"]
    r = check_deal(client, p["id"])                 # ticks never clear a problem the app can see
    assert r.status_code == 400 and hit[0]["message"] in r.json()["detail"]
    assert approve(client, p["id"]).status_code == 400 and posts.get(p["id"])["status"] == "draft"
    with pytest.raises(posts.NotReady):
        posts.render_export(p["id"])
    assert exports() == before                      # nothing partial was saved
    real = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080), "image/jpeg")}).json()["asset"]
    p = client.post("/api/developer/create", json={"source_asset": real["id"], "project_name": "Test Tower"}).json()
    assert check_deal(client, p["id"]).status_code == 200
    cl = checklist(client, p["id"])
    assert cl["blockers"] == [] and approve(client, p["id"]).status_code == 200


# ------------------------------------------------------------------ advice never holds

def test_advice_is_shown_but_does_not_hold(client):
    comp = comp_for("editorial")
    comp["text"]["headline"] = "A headline that is clearly longer than the ten words we suggest using"
    p = make(client, comp)
    cl = checklist(client, p["id"])
    assert cl["blockers"] == [] and {"long_headline", "fallback_art"} <= codes(cl["advice"])
    assert approve(client, p["id"]).status_code == 200


def test_uploaded_photo_background_gets_no_drawn_background_tip(client):
    r = client.post("/api/assets", files={"file": ("p.jpg", flyer(1200), "image/jpeg")},
                    data={"kind": "background", "permission": "true"})
    comp = comp_for("editorial", background={"kind": "asset", "asset_id": r.json()["id"]})
    p = make(client, comp)
    assert "fallback_art" not in codes(checklist(client, p["id"])["advice"])


def test_old_draft_with_text_that_never_fitted_can_be_fixed_without_losing_other_words(client):
    """An old property advert draft still carries a call to action that has no room. The hold
    names it; clearing just that box lets it through, and every other word is kept."""
    comp = comp_for("listing", qr={"asset_id": None})
    comp["text"] = {"kicker": "Just listed", "headline": "2-bed apartment", "area": "in Dubai Marina",
                    "details": "2 beds · 2 baths · 1,250 sq ft", "price": "AED 2,400,000",
                    "cta": "Message us for details"}
    qr = client.post("/api/assets", files={"file": ("q.png", flyer(300), "image/jpeg")},
                     data={"kind": "qr", "permission": "true"}).json()["id"]
    comp["qr"] = {"asset_id": qr, "ref": "Permit 7123456789"}
    p = make(client, comp, caption="Bright corner unit near the tram.")
    cl = checklist(client, p["id"])
    assert [b["code"] for b in cl["blockers"]] == ["content_omitted"]
    assert "remove it in the editor" in cl["blockers"][0]["message"]
    text = dict(comp["text"]); text.pop("cta")
    p = client.put(f"/api/posts/{p['id']}", json={"composition": dict(comp, text=text), "version": p["version"]}).json()
    assert checklist(client, p["id"])["blockers"] == []
    r = approve(client, p["id"])                    # our own listings wait for now (23 Dec 2026), whole and editable
    assert r.status_code == 400 and r.json()["detail"] == purpose.LISTING
    kept = posts.get(p["id"])
    assert kept["composition"]["text"] == text and "Bright corner unit near the tram." in kept["caption"]


def test_minimal_valid_posts_pass(client):
    """Counterexamples: short, plain posts are not held for being short."""
    p = make(client, comp_for("editorial", text={"headline": "Dubai Marina"}))
    assert checklist(client, p["id"])["blockers"] == []
    c = carousel_comp(2)
    p2 = make(client, c)
    assert checklist(client, p2["id"])["blockers"] == []
    assert approve(client, p["id"]).status_code == 200 and approve(client, p2["id"]).status_code == 200


def test_library_posts_are_not_held(client):
    """Library topics and swipe posts, as the app suggests them, pass the shared checks."""
    from app import suggest
    from app.content import carousels, library
    s = db.get_settings()
    held = []
    for t in library.TOPICS.values():
        for lay in (t["layouts"] or ["editorial"])[:2]:
            comp = suggest.base_comp(lay, "navy_gold", "skyline_dusk", 7, suggest.topic_text(t))
            ims, info = engine.render_all(comp, s)
            v = posts.validate_rendered({"composition": comp, "caption": "Words.", "review": {},
                                          "source": t.get("source")}, s, ims, info)
            held += [(t["id"], lay, b["code"]) for b in v["blockers"]]
    for c in carousels.CAROUSELS.values():
        comp = suggest.base_comp("cover", "navy_gold", "skyline_dusk", 7, {})
        comp["slides"] = c["slides"]
        ims, info = engine.render_all(comp, s)
        v = posts.validate_rendered({"composition": comp, "caption": "Words.", "review": {}}, s, ims, info)
        held += [(c["id"], b["code"]) for b in v["blockers"]]
    # the only holds are deliberate ones from before R3A: the mortgage topic's fourth point does not
    # fit the neighbourhood layout (R2), and the market template has [placeholders] to fill in
    assert held == [("ed-mortgage", "neighbourhood", "content_dropped"), ("car-market-template", "placeholder")]


# ------------------------------------------------------------------ route parity and safety

def test_posted_pictures_are_never_revalidated_or_redrawn(client):
    p = make(client, comp_for("editorial"))
    assert approve(client, p["id"]).status_code == 200
    assert client.post(f"/api/posts/{p['id']}/posted", json={}).status_code == 200
    before = posts.get(p["id"])["review"]["export_files"]
    db.set_settings({"email": "broken"})                          # would now be held for a new picture
    r = client.get(f"/api/posts/{p['id']}/download")
    assert r.status_code == 200
    assert posts._file_hashes(posts.get(p["id"])["export_file"]) == before


def test_validation_makes_no_network_calls(client, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network call during validation")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    p = make(client, carousel_comp(3))
    checklist(client, p["id"])
    assert approve(client, p["id"]).status_code == 200


# ------------------------------------------------------------------ exact re-upload of our own poster

def _export_bytes(pid) -> bytes:
    f = posts._export_images(config.DATA_DIR / posts.get(pid)["export_file"])[0]
    return f.read_bytes()


def test_exact_reupload_of_our_own_poster_is_held(client):
    p = make(client, comp_for("editorial"))
    assert approve(client, p["id"]).status_code == 200
    data = _export_bytes(p["id"])
    r = client.post("/api/developer/upload", files={"file": ("ours.png", data, "image/png")})
    assert r.status_code == 400 and "one of our own finished posters" in r.json()["detail"]
    assert not db.query("SELECT id FROM assets WHERE kind='developer_original'")   # nothing was stored
    # an earlier version (after a new approval) and a posted picture are recognised too
    first = data
    comp = dict(posts.get(p["id"])["composition"], palette="ivory_ink")
    client.put(f"/api/posts/{p['id']}", json={"composition": comp, "version": posts.get(p["id"])["version"]})
    assert approve(client, p["id"]).status_code == 200
    assert client.post("/api/developer/upload", files={"file": ("old.png", first, "image/png")}).status_code == 400
    client.post(f"/api/posts/{p['id']}/posted", json={})
    assert client.post("/api/developer/upload",
                       files={"file": ("posted.png", _export_bytes(p["id"]), "image/png")}).status_code == 400


def test_recompressed_copy_is_not_recognised(client):
    """Documented limit: only an exact copy is caught. A copy that WhatsApp or Instagram has
    compressed again (here: saved as JPEG) is accepted like any other picture."""
    p = make(client, comp_for("editorial"))
    assert approve(client, p["id"]).status_code == 200
    buf = io.BytesIO()
    Image.open(io.BytesIO(_export_bytes(p["id"]))).convert("RGB").save(buf, "JPEG", quality=80)
    assert client.post("/api/developer/upload", files={"file": ("c.jpg", buf.getvalue(), "image/jpeg")}).status_code == 200


def test_developer_artwork_upload_still_works(client):
    r = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080), "image/jpeg")})
    assert r.status_code == 200 and r.json()["asset"]["id"]


# ------------------------------------------------------------------ the six held footer samples
# The R1 footer sweep filled every text field on every layout. On these six layouts one field
# never had room and was silently left out. The original inputs stay as negative cases; the same
# inputs without that one field are the positive cases. (Identical pixels after dropping a field
# do not mean the original fitted: it was held because it did not.)
HELD_SAMPLES = [("neighbourhood", "body"), ("services", "body"), ("team", "body"),
                ("listing", "cta"), ("bigword", "body"), ("cover", "body")]


SOURCE = {"publisher": "Example News", "url": "https://example.test/report"}   # the sample text states a yield


def _sample(client, layout):
    extra = {}
    if layout == "listing":
        qr = client.post("/api/assets", files={"file": ("q.jpg", flyer(300), "image/jpeg")},
                         data={"kind": "qr", "permission": "true"}).json()["id"]
        extra = {"qr": {"asset_id": qr, "ref": "Permit TEST-0001", "pos": "bottom-right"}}
    return comp_for(layout, **extra)


@pytest.mark.parametrize("layout,field", HELD_SAMPLES)
def test_original_full_sample_is_held(client, layout, field):
    db.set_settings({"orn": "12345"})
    p = make(client, _sample(client, layout), source=SOURCE)
    cl = assert_held(client, p["id"], "content_omitted")
    assert cl["evidence"]["slides"][0]["omitted"] == [field]
    assert engine.FIELD_NAMES[field] in cl["blockers"][0]["message"]


@pytest.mark.parametrize("layout,field", HELD_SAMPLES)
def test_reduced_sample_is_approved(client, layout, field):
    db.set_settings({"orn": "12345"})
    comp = _sample(client, layout)
    comp["text"] = {k: v for k, v in comp["text"].items() if k != field}
    p = make(client, comp, source=SOURCE)
    assert checklist(client, p["id"])["blockers"] == []
    r = approve(client, p["id"])
    waits = {"listing": purpose.LISTING, "team": purpose.SERVICES}.get(layout)            # held for another reason for now (23 Dec 2026)
    assert (r.status_code == 400 and r.json()["detail"] == waits) if waits else r.status_code == 200
