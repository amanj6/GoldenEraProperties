"""Trust library: client words, team members and closed deals, always with consent."""
from __future__ import annotations

import random

from app import db, posts, suggest, trust
from app.render import engine
from tests.helpers import contacts_seen


def _approve(client, pid, drop=None):
    items = [i["id"] for i in client.get(f"/api/posts/{pid}/checklist").json()["items"] if i["id"] != drop]
    return client.post(f"/api/posts/{pid}/approve", json={"contacts_token": contacts_seen(), "checked": items, "version": client.get(f"/api/posts/{pid}").json()["version"]})


def test_add_list_and_validate(client):
    assert client.post("/api/trust/testimonials", json={"quote": " "}).status_code == 400
    assert client.post("/api/trust/nonsense", json={"quote": "x"}).status_code == 404
    t = client.post("/api/trust/testimonials", json={"quote": "Honest and quick.", "name": "Sara K.",
                                                    "source": "google", "rating": 9, "consent": True}).json()
    assert t["rating"] == 5.0 and t["consent"] == 1 and t["consent_date"]
    d = client.get("/api/trust").json()
    assert len(d["testimonials"]) == 1 and "google" in d["sources"]
    client.delete(f"/api/trust/testimonials/{t['id']}")
    assert client.get("/api/trust").json()["testimonials"] == []


def test_no_post_without_consent(client):
    t = client.post("/api/trust/testimonials", json={"quote": "Great help.", "name": "Ali"}).json()
    assert client.post(f"/api/trust/testimonials/{t['id']}/post").status_code == 400
    assert trust.available("testimonials") == []                       # never suggested either
    client.put(f"/api/trust/testimonials/{t['id']}", json={"consent": True})
    r = client.post(f"/api/trust/testimonials/{t['id']}/post")
    assert r.status_code == 200 and r.json()["composition"]["layout"] == "testimonial"


def test_testimonial_post_needs_consent_checks_and_marks_used(client, monkeypatch):
    t = client.post("/api/trust/testimonials", json={"quote": "They explained every step.", "name": "Priya S.",
                                                    "context": "Bought in Dubai Marina", "consent": True}).json()
    p = client.post(f"/api/trust/testimonials/{t['id']}/post").json()
    ids = [i["id"] for i in client.get(f"/api/posts/{p['id']}/checklist").json()["items"]]
    assert {"client_consent", "client_words", "client_private"} <= set(ids)
    assert _approve(client, p["id"], drop="client_consent").status_code == 400
    r = _approve(client, p["id"])
    assert r.status_code == 400 and "own services wait" in r.json()["detail"]         # a temporary caution (23 Dec 2026)
    monkeypatch.setattr(posts, "purpose_hold", lambda p: None)                          # once it is lifted, all else works as before
    assert _approve(client, p["id"]).status_code == 200
    assert trust.get("testimonials", t["id"])["last_used"]                 # not suggested again for 60 days
    assert trust.available("testimonials") == []


def test_stars_only_for_google_reviews():
    s = db.get_settings()
    base = {"palette": "navy_gold", "background": {"kind": "generated", "gen": "skyline_night", "seed": 1}}
    plain = dict(base, layout="testimonial", text={"quote": "Good.", "name": "A", "rating": 5})
    google = dict(base, layout="testimonial", text={"quote": "Good.", "name": "A", "rating": 5, "rating_source": "google"})
    a, _ = engine.render(plain, s)
    b, _ = engine.render(google, s)
    row = (270, 330)        # where the stars are drawn
    assert a.crop((300, row[0], 780, row[1])).tobytes() != b.crop((300, row[0], 780, row[1])).tobytes()
    no_rating = dict(plain, text={"quote": "Good.", "name": "A"})
    c, _ = engine.render(no_rating, s)
    assert a.tobytes() == c.tobytes()     # a rating without a Google source draws nothing


def test_team_and_deal_posts(client):
    m = client.post("/api/trust/team", json={"name": "Omar Haddad", "role": "Consultant", "languages": "English · Arabic",
                                            "brn": "12345", "consent": True}).json()
    p = client.post(f"/api/trust/team/{m['id']}/post").json()
    assert p["composition"]["layout"] == "team" and "Omar speaks English · Arabic" in p["caption"]
    ids = {i["id"] for i in client.get(f"/api/posts/{p['id']}/checklist").json()["items"]}
    assert {"team_consent", "team_brn"} <= ids
    dl = client.post("/api/trust/deals", json={"area": "Palm Jumeirah", "property_type": "Villa", "month": "May 2026",
                                              "kind": "handover", "consent": True}).json()
    p = client.post(f"/api/trust/deals/{dl['id']}/post").json()
    assert p["composition"]["text"]["headline"] == "Handed over in Palm Jumeirah"
    assert "price" not in p["caption"].lower()
    ids = {i["id"] for i in client.get(f"/api/posts/{p['id']}/checklist").json()["items"]}
    assert {"deal_consent", "deal_private", "deal_true"} <= ids


def test_suggestions_add_a_trust_post_when_there_is_material(client):
    s = db.get_settings()
    none = suggest.make_suggestions(s, seed=4, refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    assert not any(i["kind"] == "trust" for i in none["ideas"])
    client.post("/api/trust/deals", json={"area": "Downtown Dubai", "kind": "sold", "consent": True})
    some = suggest.make_suggestions(s, seed=4, refresh_result={"ok": False, "any_enabled": True, "sources": {}})
    tr = [i for i in some["ideas"] if i["kind"] == "trust"]
    assert len(tr) == 1 and "reputation" in tr[0]["why"] and len(some["ideas"]) == 4


def test_whatsapp_link_from_settings():
    assert engine.whatsapp_url({"phone": "+971 50 150 8601"}) == ""     # phone is never assumed to be WhatsApp
    assert engine.whatsapp_url({"phone": "x", "whatsapp": "00971 55 000 1111",
                                "whatsapp_confirmed": "971550001111"}) == "https://wa.me/971550001111"
    assert engine.whatsapp_url({"whatsapp": "+971 50 150 8601", "whatsapp_confirmed": "971501508601"}) == "https://wa.me/971501508601"
    assert engine.whatsapp_url({"whatsapp": "+971 50 150 8601"}) == ""   # saved but not yet confirmed
    q = engine.qr_image("https://wa.me/971501508601", 250)
    assert 120 <= q.width <= 250 and q.getpixel((0, 0)) == (0, 0, 0)       # finder pattern corner is black
