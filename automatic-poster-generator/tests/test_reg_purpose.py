"""Regulatory safeguards correction: regular posts and our own listings cannot get round the property safeguards.
Education, market news and area guides stay free; services adverts and listings are kept but held for now (a temporary
policy of this app, not an established rule). Synthetic data only."""
from __future__ import annotations

import pytest

from app import db, permits, posts, suggest, today
from app.content import carousels, library, purpose
from app.content.checks import checklist_for
from tests.helpers import comp_for, contacts_seen
from tests.test_2b_permits import NAMES, nothing_gets_out, save, start, switches_on


@pytest.fixture(autouse=True)
def _downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads")


def text_comp(layout="editorial", **text):
    return comp_for(layout) | {"text": text or {"headline": "A short guide", "body": "What to check first."}}


def make(client, caption="A short guide for buyers.", category="education", comp=None, **kw):
    r = client.post("/api/posts", json={"kind": "create", "title": "A guide", "category": category, "caption": caption, "hashtags": ["#DubaiProperty"], "composition": comp or text_comp()} | kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def held(pid):
    return posts.clearance_hold(posts.get(pid)) or {}


def approve(client, pid):
    p = posts.get(pid)
    return client.post(f"/api/posts/{pid}/approve", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()})


def answer(client, pid, kind, **kw):
    return client.post(f"/api/posts/{pid}/purpose", json={"version": posts.get(pid)["version"], "kind": kind} | kw)


def edit(client, pid, **kw):
    r = client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"]} | kw)
    assert r.status_code == 200, r.text


def built_in(client, t):
    i = suggest.topic_idea(t, suggest._Picker(__import__("random").Random(1)), __import__("random").Random(1), "") if "layouts" in t else \
        suggest.carousel_idea(t, suggest._Picker(__import__("random").Random(1)), __import__("random").Random(1), "")
    return posts.create({k: i[k] for k in ("kind", "title", "category", "topic_id", "composition", "caption", "hashtags")} | {"source": i.get("source") or {}, "review": i.get("review") or {}})["id"]


# ------------------------------------------------------------------ what stays free

def test_every_built_in_guide_stays_free_and_every_services_idea_waits(client):
    for t in [*library.TOPICS.values(), *carousels.CAROUSELS.values(), *carousels.TOPIC_CAROUSELS.values()]:
        i = (suggest.topic_idea if "layouts" in t else suggest.carousel_idea)(t, suggest._Picker(__import__("random").Random(1)), __import__("random").Random(1), "")
        p = {"id": "x", "status": "draft", "review": {}} | {k: i[k] for k in ("kind", "title", "category", "topic_id", "composition", "caption", "hashtags")}
        why = purpose.hold(p, i["caption"])
        assert (why or (None,))[0] == ("policy_services" if t["category"] == "company" else None), (t["id"], why)


def test_a_guide_is_approved_as_before(client):
    pid = built_in(client, library.TOPICS["ed-buying-steps"])
    assert held(pid) == {} and approve(client, pid).status_code == 200


NEWS = {"id": "n1", "adapter": "example_feed", "title": "Dubai developer launches villas from AED 3 million", "publisher": "Example News", "url": "https://example.test/n1", "published_at": "2026-12-20",
        "summary": "The first phase opens next year.", "category": "property", "retrieved_at": "2026-12-20T08:00:00+00:00"}


def news_post(client, item=NEWS):
    cols = {r[1] for r in db._connect().execute("PRAGMA table_info(news_items)")}
    db.insert("news_items", {k: v for k, v in item.items() if k in cols})
    i = suggest.news_idea(item, suggest._Picker(__import__("random").Random(1)), __import__("random").Random(1))
    return posts.create({k: i[k] for k in ("kind", "title", "category", "news_id", "composition", "caption", "hashtags", "source", "review")})["id"]


def test_ordinary_news_is_not_asked_and_an_offer_in_a_headline_is_asked_once(client):
    pid = news_post(client, NEWS | {"id": "n2", "title": "Dubai rents rose 4% in Q3 2026", "url": "https://example.test/n2"})
    assert held(pid).get("code") != "purpose"
    pid = news_post(client)
    assert held(pid)["code"] == "purpose"
    assert answer(client, pid, "general").status_code == 200                # a reported story, with its source
    assert held(pid).get("code") != "purpose"
    p = posts.get(pid)
    edit(client, pid, caption=p["caption"] + "\n\nVillas from AED 3 million. Register your interest with us.")       # now it is our advert
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


# ------------------------------------------------------------------ a specific property

ADVERTS = ["2-bed apartment for sale in Dubai Marina.", "Just listed: a villa in Mirdif.", "Studios from AED 900,000 at Demo Heights.", "Only 3 units left!", "Book your unit today.",
           "Register your interest in this new tower.", "Apartment for rent, AED 80,000 a year.", "Advert permit no. 7100000001", "1-bed homes starting at AED 1.1 million, 60/40 payment plan."]


@pytest.mark.parametrize("line", ADVERTS)
@pytest.mark.parametrize("category", ["education", "news", "market", "location", None])
def test_an_advert_cannot_pass_as_a_general_post(client, line, category):
    pid = make(client, line, category)
    assert held(pid)["code"] == "purpose"
    assert answer(client, pid, "general").status_code == 400                  # a false statement does not help
    assert answer(client, pid, "property").status_code == 200
    assert held(pid)["reason"] == purpose.PROPERTY
    nothing_gets_out(client, pid)


def test_a_price_and_a_home_in_two_fields_of_one_picture_count(client):
    pid = make(client, comp=text_comp(headline="Two-bedroom apartment", body="From AED 1.9 million"))
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


HINTS = ["Discover Sunrise Heights, a new address by the water.", "Introducing a new community by Emaar.", "Now launching in Dubai South.", "Ask us for the brochure and floor plans."]


@pytest.mark.parametrize("line", HINTS)
def test_a_hint_of_a_project_is_asked_once_and_not_sure_holds(client, line):
    pid = make(client, line)
    assert held(pid)["code"] == "purpose"
    nothing_gets_out(client, pid)
    assert answer(client, pid, "unsure").status_code == 200 and held(pid)["code"] == "purpose"
    assert answer(client, pid, "general").status_code == 200 and held(pid) == {}
    copy = posts.duplicate(pid)["id"]
    assert held(copy) == {}                                                  # the same words are not asked about again
    edit(client, pid, caption=line.upper().replace(".", "!"))
    assert held(pid) == {}
    edit(client, pid, caption=line + " Sea views.")
    assert held(pid)["code"] == "purpose"


def test_a_saved_project_name_is_recognised(client, tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    save(client, start(client), project="Qamar", developer=NAMES["developer"])
    assert held(make(client, "Life at Qamar is calm."))["code"] == "purpose"


def test_an_uploaded_picture_or_permit_code_in_a_general_post_is_asked_about(client):
    from app import storage
    from PIL import Image
    a = storage.save_asset(Image.new("RGB", (900, 900), (9, 90, 60)), "background")["id"]
    comp = text_comp() | {"background": {"kind": "asset", "asset_id": a}}
    assert held(make(client, comp=comp))["code"] == "purpose"
    assert held(make(client, comp=text_comp() | {"qr": {"asset_id": a}}))["code"] == "purpose"


@pytest.mark.parametrize("line", ["Transfer fees, agency fees and service charges are extra.", "Off-plan or ready? Compare the payment plan with your savings.", "Compare Dubai Marina and Downtown.",
                                  "The average price of a villa rose in 2025.", "Trustee fees start from AED 4,000."])
def test_ordinary_teaching_words_need_one_answer_and_are_then_free(client, line):
    pid = make(client, line)                       # typed by a person: the app cannot know, so it asks once (24 Dec 2026)
    assert held(pid)["code"] == "purpose"
    assert answer(client, pid, "general").status_code == 200
    assert held(pid).get("code") not in ("purpose", "policy_services")


# ------------------------------------------------------------------ built-in posts after an edit

@pytest.mark.parametrize("change", [{"caption": ADVERTS[0]}, {"title": "Villa for sale in Mirdif"}, {"hashtags": "#ForSale #DemoHeights"},
                                    {"caption": "List your home with us. Free valuation."}])
def test_a_built_in_guide_loses_its_class_with_such_an_edit(client, change):
    pid = built_in(client, library.TOPICS["ed-buying-steps"])
    assert approve(client, pid).status_code == 200
    edit(client, pid, **change)
    assert held(pid)["code"] in ("purpose", "policy_services")
    nothing_gets_out(client, pid)


def test_mere_formatting_keeps_a_guide_free_and_new_words_are_asked_about_once(client):
    pid = built_in(client, library.TOPICS["lo-marina"])
    words = posts.get(pid)["caption"]
    edit(client, pid, caption="  " + words.upper().replace("\n\n", "\n") + " 🙂")
    assert held(pid) == {}
    edit(client, pid, caption=words + "\n\nHave a lovely weekend.")
    assert held(pid)["code"] == "purpose" and held(pid)["reason"] == purpose.ASK_OWN
    assert answer(client, pid, "general").status_code == 200 and held(pid) == {}
    edit(client, pid, caption=words)                                        # the app's own words again
    assert held(pid) == {}


# ------------------------------------------------------------------ our services

SERVICES = ["List your property with us.", "Sell your home with us.", "Why families choose us", "Get a free valuation of your home."]


@pytest.mark.parametrize("line", SERVICES)
def test_a_services_advert_waits_whatever_it_is_called(client, line):
    pid = make(client, line)
    assert held(pid)["code"] in ("policy_services", "purpose")
    assert answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


def test_a_services_idea_cannot_be_renamed_into_a_guide(client):
    t = library.TOPICS["co-landlords"]
    pid = built_in(client, t)
    assert held(pid)["code"] == "policy_services" and held(pid)["reason"] == purpose.SERVICES
    edit(client, pid, category="education")
    assert held(pid)["code"] == "policy_services"
    assert held(make(client, t["caption"]))["code"] == "policy_services"        # the same words in a new post
    nothing_gets_out(client, pid)
    edit(client, pid, note="kept")                                          # still editable and kept
    copy = posts.duplicate(pid)["id"]
    assert held(copy)["code"] == "policy_services"


@pytest.mark.parametrize("layout", ["testimonial", "review", "team", "deal"])
def test_client_and_team_posts_wait_too(client, layout):
    pid = make(client, "Thank you.", comp=comp_for(layout))
    assert held(pid)["code"] == "policy_services"
    nothing_gets_out(client, pid)


def test_the_reasons_say_that_this_is_our_own_caution():
    for text in (purpose.SERVICES, purpose.LISTING, permits.OFF_PLAN_EXEMPT):
        assert "our own caution" in text and "not a confirmed rule" in text


# ------------------------------------------------------------------ our own listings

def listing(client, **kw):
    from app import storage
    from PIL import Image
    a = storage.save_asset(Image.new("RGB", (1200, 1500), (120, 130, 140)), "background")["id"]
    q = storage.save_asset(Image.new("RGB", (200, 200), (255, 255, 255)), "qr")["id"]
    r = client.post("/api/listings", json={"purpose": "sale", "area": "Dubai Marina", "property_type": "Apartment", "bedrooms": "2", "price": "1950000", "permit": "7100000001", "permit_qr_id": q, "photo_ids": [a]} | kw)
    assert r.status_code == 200, r.text
    return r.json()["id"] if "id" in r.json() else r.json()["listing"]["id"]


@pytest.mark.parametrize("kw", [{}, {"purpose": "rent"}, {"features": "Off-plan, handover 2028"}])
def test_listing_adverts_are_kept_editable_and_held(client, kw):
    lid = listing(client, **kw)
    li = __import__("app.listings", fromlist=["x"]).get(lid)
    for i in suggest.listing_ideas(li, db.get_settings()):
        pid = posts.create({k: i[k] for k in ("kind", "title", "category", "composition", "caption", "hashtags", "source")})["id"]
        edit(client, pid, caption="A lovely home.", category="education")
        assert held(pid)["code"] == "policy_listing" and held(pid)["reason"] == purpose.LISTING
        nothing_gets_out(client, pid)
    assert client.put(f"/api/listings/{lid}", json={"price": "2000000"}).status_code == 200


# ------------------------------------------------------------------ saved content, Today and the phone

def test_a_services_post_approved_before_waits_and_posted_history_stays(client):
    pid = built_in(client, library.TOPICS["ed-costs"])
    assert approve(client, pid).status_code == 200
    db.update("posts", "id", pid, {"topic_id": "co-team"})                     # as an older Ready services post
    assert held(pid)["code"] == "policy_services" and today.hold(posts.get(pid))["code"] == "policy_services"
    nothing_gets_out(client, pid)
    db.update("posts", "id", pid, {"status": "posted", "posted_date": "2026-12-01"})
    assert held(pid) == {}


def test_today_is_filled_with_ideas_that_can_be_used(client):
    for seed in range(12):
        ideas = suggest.make_suggestions(db.get_settings(), seed=seed, refresh_result={"ok": True, "any_enabled": True, "sources": {}}, usable=True)["ideas"]
        assert len(ideas) == 4
        assert not [i["title"] for i in ideas if purpose.hold({"review": {}} | i, i["caption"])]


def test_the_answer_needs_the_version_on_the_screen_and_is_kept_out_of_requests(client):
    pid = make(client, HINTS[0])
    assert answer(client, pid, "general", version=0).status_code == 409 and answer(client, pid, "anything").status_code == 400
    r = client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"], "review_patch": {"purpose": {"kind": "general"}}})
    assert r.status_code >= 400 and held(pid)["code"] == "purpose"


# ------------------------------------------------------------------ found by the independent check (23 Dec 2026)

@pytest.mark.parametrize("line", ["2-bed apartment in JVC.\nAED 1,200,000", "Villa in Mirdif. AED 3.4 million.", "Apartment in Dubai Marina\nPrice: AED 950,000", "Studio, JVC | AED 700,000"])
def test_a_home_with_its_price_beside_it_is_an_advert(client, line):
    pid = make(client, line)
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("body", ["2-BED APARTMENT\nFOR\nSALE", "JUST\nLISTED", "Book\nyour viewing"])
def test_an_advert_split_over_lines_is_still_one(client, body):
    pid = make(client, comp=text_comp(headline="Dubai", body=body))
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("line", ["The average apartment price in Dubai:\nAED 1,500,000", "Median villa rent last year.\nAED 180,000"])
def test_market_figures_can_still_be_called_general(client, line):
    pid = make(client, line)
    assert held(pid).get("code") in (None, "purpose") and (not held(pid) or answer(client, pid, "general").status_code == 200)


def test_a_home_with_a_price_typed_into_a_built_in_guide_is_an_advert(client):
    pid = built_in(client, library.TOPICS["ed-buying-steps"])
    edit(client, pid, caption=posts.get(pid)["caption"] + "\n\nStudios from AED 900,000 at Demo Heights")
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


def test_a_listing_stays_a_listing_after_every_trace_is_edited_away(client):
    li = __import__("app.listings", fromlist=["x"]).get(listing(client))
    i = suggest.listing_ideas(li, db.get_settings())[0]
    pid = posts.create({k: i[k] for k in ("kind", "title", "category", "composition", "caption", "hashtags")} | {"source": i.get("source") or {}, "review": i.get("review") or {}})["id"]
    edit(client, pid, title="A guide", caption="A short guide.", category="education", source={}, composition=text_comp())
    assert held(pid)["code"] == "policy_listing"
    assert held(posts.duplicate(pid)["id"])["code"] == "policy_listing"
