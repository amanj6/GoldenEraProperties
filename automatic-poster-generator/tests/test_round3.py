"""Round 3: lighter frame and short hooks, reply words in captions, the enquiry log,
our own listings (permit required), the new layouts and the weekly plan."""
from __future__ import annotations

import random

from app import db, enquiries, listings, posts, suggest
from app.content import pillars
from app.news import drafts
from app.render import engine
from tests.helpers import contacts_seen

from .conftest import jpeg_bytes


def _upload(client, kind="background", size=(900, 1100)):
    r = client.post("/api/assets", files={"file": ("p.jpg", jpeg_bytes(size, (120, 140, 160)), "image/jpeg")},
                    data={"kind": kind, "permission": "true"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _listing(client, **kw):
    data = {"purpose": "sale", "area": "Dubai Marina", "property_type": "Apartment", "bedrooms": "2",
            "size_sqft": "1250", "price": "2400000", "permit": "7123456789",
            "photo_ids": [_upload(client), _upload(client)]}
    data.update(kw)
    return client.post("/api/listings", json=data)


# ---------------------------------------------------------------- frame and hooks

def test_light_frame_keeps_a_small_logo_and_the_contact_footer():
    # R1: the light frame now only means a small logo badge; the contact footer is on every poster
    s = db.get_settings()
    comp = suggest.base_comp("editorial", "navy_gold", "skyline_dusk", 1, {"headline": "Short hook"})
    _, _, light = engine._render_one(comp, s, (1080, 1350))
    assert light.light and light.compact_logo and light.footer_h > 0
    assert light.content_bottom == 1350 - light.footer_h
    old = dict(comp)
    old.pop("brand_level")
    _, _, full = engine._render_one(old, s, (1080, 1350))
    assert not full.light and full.footer_h == light.footer_h      # one shared footer
    # listing, end and developer posts keep the contact bar
    li = dict(comp, layout="listing")
    _, _, framed = engine._render_one(li, s, (1080, 1350))
    assert framed.footer_h > 0 and framed.compact_logo


def test_cover_hook_limit_is_eight_words():
    s = db.get_settings()
    comp = suggest.base_comp("editorial", "navy_gold", "skyline_dusk", 1,
                             {"headline": "One two three four five six seven eight nine"})
    _, info, _ = engine._render_one(comp, s, (1080, 1350))
    assert any(w["code"] == "long_headline" and "8 words" in w["message"] for w in info["warnings"])
    comp["text"]["headline"] = "One two three four five six seven eight"
    _, info, _ = engine._render_one(comp, s, (1080, 1350))
    assert not any(w["code"] == "long_headline" for w in info["warnings"])


def test_short_hook_uses_the_publishers_own_words():
    t = "Dubai rental market set for record-breaking year as top 10 most popular areas revealed"
    assert drafts.short_hook(t) == "Dubai rental market set for record-breaking year"
    assert drafts.short_hook("Short headline stays") == "Short headline stays"
    long_no_break = "Dubai Metro Blue Line construction reaches new milestone near Dubai Creek Harbour homes"
    assert drafts.short_hook(long_no_break) == long_no_break   # never reworded
    text = drafts.news_text({"title": t, "summary": "", "publisher": "X"})["text"]
    assert text["headline"] == "Dubai rental market set for record-breaking year" and text["body"] == t


# ---------------------------------------------------------------- captions

def test_reply_words_are_unique_and_end_up_in_the_caption(client):
    comp = suggest.base_comp("neighbourhood", "navy_gold", "skyline_dusk", 1, {"area": "Dubai Marina", "headline": "Life by the water"})
    a = posts.create({"title": "a", "category": "location", "composition": comp, "caption": "Hello."})
    b = posts.create({"title": "b", "category": "location", "composition": comp, "caption": "Hello."})
    assert a["review"]["cta_code"] == "MARINA" and b["review"]["cta_code"] == "MARINA2"
    s = dict(db.get_settings(), whatsapp="+971 50 000 0000", whatsapp_confirmed="971500000000", orn="12345")
    cap = posts.final_caption(a, s)
    assert "Message us “MARINA”" in cap and "wa.me/971500000000?text=" in cap and "RERA ORN 12345" in cap
    assert "📞 " not in cap                          # R1: the contacts are in every picture's footer
    assert posts.final_caption({**a, "caption": cap}, s) == cap   # running it twice changes nothing


def test_no_whatsapp_link_without_a_confirmed_number():
    p = {"caption": "Hi", "review": {"cta_code": "GUIDE"}, "composition": {"brand_level": "light"}}
    cap = posts.final_caption(p, {"phone": "+971 50 150 8601", "whatsapp": ""})
    assert "wa.me" not in cap and "GUIDE" in cap


# ---------------------------------------------------------------- enquiry log

def test_enquiry_log_links_by_reply_word_and_feeds_insights(client):
    comp = suggest.base_comp("editorial", "navy_gold", "skyline_dusk", 1, {"headline": "Buying costs"})
    p = posts.create({"title": "guide", "category": "education", "composition": comp, "caption": "x"})
    db.update("posts", "id", p["id"], {"status": "posted", "posted_date": "2026-12-01"})
    code = posts.get(p["id"])["review"]["cta_code"]
    r = client.post("/api/enquiries", json={"code": code.lower(), "channel": "whatsapp", "who": "buyer"})
    assert r.status_code == 200 and r.json()["post_id"] == p["id"]
    client.post("/api/enquiries", json={"channel": "call", "who": "tenant"})
    assert client.post("/api/enquiries", json={"channel": "pigeon", "who": "buyer"}).status_code == 400
    d = client.get("/api/enquiries").json()
    assert d["summary"]["total"] == 2 and d["summary"]["unknown_post"] == 1
    assert d["summary"]["by_pillar"] == {"explain": 1} and d["summary"]["posts_by_pillar"]["explain"] == 1
    client.delete(f"/api/enquiries/{d['recent'][0]['id']}")
    assert client.get("/api/enquiries").json()["summary"]["total"] == 1


# ---------------------------------------------------------------- listings

def test_listing_needs_photo_and_permit(client):
    r = client.post("/api/listings", json={"purpose": "sale", "area": "JVC"})
    assert r.status_code == 400 and "photo" in r.json()["detail"] and "permit" in r.json()["detail"]
    assert _listing(client, purpose="lease").status_code == 400


def test_listing_ideas_and_permit_qr_blocks_approval(client):
    li = _listing(client).json()
    assert li["photo_ids"] and listings.price_line(li) == "AED 2,400,000"
    ideas = client.get(f"/api/listings/{li['id']}/ideas").json()["ideas"]
    assert [i["composition"].get("layout") for i in ideas] == ["listing", "cover"]
    assert ideas[1]["composition"]["slides"][1]["layout"] == "listing_photo"
    hero = ideas[0]
    assert hero["composition"]["text"]["headline"] == "2-bed apartment" and "[Add" in hero["caption"]
    p = client.post("/api/posts", json={k: hero[k] for k in ("title", "category", "composition", "caption",
                                                              "hashtags", "source")}).json()
    assert p["review"]["cta_code"] == "MARINA"
    cl = client.get(f"/api/posts/{p['id']}/checklist").json()
    assert any("permit QR" in x for x in cl["problems"])
    assert {"listing_permit", "listing_photos", "listing_current", "listing_private"} <= {i["id"] for i in cl["items"]}
    # with the QR code and a real sentence, it can be finished
    qr = _upload(client, "qr", (200, 200))
    comp = dict(p["composition"], qr={"asset_id": qr, "ref": "Permit 7123456789"})
    cap = p["caption"].replace("[Add one or two true sentences about this home: the view, the layout, what is nearby]",
                               "Bright corner unit near the tram.")
    p = client.put(f"/api/posts/{p['id']}", json={"composition": comp, "caption": cap, "version": p["version"]}).json()
    cl = client.get(f"/api/posts/{p['id']}/checklist").json()
    assert cl["problems"] == []
    r = client.post(f"/api/posts/{p['id']}/approve", json={"contacts_token": contacts_seen(), "checked": [i["id"] for i in cl["items"]], "version": client.get(f"/api/posts/{p['id']}").json()["version"]})
    # every check is done, and it still waits: a temporary policy for our own listings (23 Dec 2026)
    assert r.status_code == 400 and "wait for now" in r.json()["detail"]
    kept = client.get(f"/api/posts/{p['id']}").json()
    assert kept["status"] == "draft" and "Bright corner unit" in kept["caption"]
    assert "Message us “MARINA”" in posts.final_caption(posts.get(p["id"]))


def test_sold_listing_gives_a_big_word_post(client):
    li = _listing(client).json()
    client.put(f"/api/listings/{li['id']}", json={"status": "sold"})
    ideas = client.get(f"/api/listings/{li['id']}/ideas").json()["ideas"]
    assert len(ideas) == 1 and ideas[0]["composition"]["layout"] == "bigword"
    assert ideas[0]["composition"]["text"]["figure"] == "SOLD" and "qr" not in ideas[0]["composition"]


# ---------------------------------------------------------------- new layouts

def test_new_layouts_render_without_small_text():
    s = db.get_settings()
    cases = {
        "bigword": {"kicker": "Buyer guide", "figure": "4 checks", "headline": "before you pay a deposit", "cta": "Ask us"},
        "ask_expert": {"headline": "Should I buy off-plan or ready?", "body": "It depends on when you need the home.",
                       "name": "Ramesh J.", "role": "Founder"},
        "market_notes": {"period": "November 2026", "figure": "12,345", "figure_label": "homes sold",
                         "headline": "A busy month", "source_line": "Source: DLD, 1 Dec 2026", "cta": "Ask us"},
    }
    for layout, text in cases.items():
        comp = suggest.base_comp(layout, "navy_gold", "geometric", 1, text)
        _, info, _ = engine._render_one(comp, s, (1080, 1350))
        codes = {w["code"] for w in info["warnings"]}
        assert not codes & {"small_text", "truncated"}, (layout, info["warnings"])
    comp = suggest.base_comp("market_notes", "navy_gold", "geometric", 1, {"figure": "5%"})
    _, info, _ = engine._render_one(comp, s, (1080, 1350))
    assert any(w["code"] == "market_source" for w in info["warnings"])


# ---------------------------------------------------------------- weekly plan

def test_week_plan_and_pillars(client):
    assert pillars.week_status([])["missing"] == ["explain", "property", "market", "trust"]
    rows = [{"category": "education", "composition": {}}, {"category": "listing", "composition": {"layout": "listing"}}]
    st = pillars.week_status(rows)
    assert [s["done"] for s in st["slots"]] == [True, True, False]
    assert pillars.pillar_of({"category": "company", "composition": {"layout": "team"}}) == "trust"
    d = client.get("/api/calendar").json()
    assert len(d["plan"]["slots"]) == 3


def test_suggestions_offer_a_listing_when_the_week_has_no_property_post(client):
    li = _listing(client).json()
    out = suggest.make_suggestions(db.get_settings(), seed=3, refresh_result={"ok": False, "any_enabled": True})
    assert any(i["category"] == "listing" for i in out["ideas"]), [i["category"] for i in out["ideas"]]
    assert "property" in out["week"]["missing"]
    assert any(i.get("source", {}) and (i["source"] or {}).get("listing", {}).get("id") == li["id"] for i in out["ideas"])
