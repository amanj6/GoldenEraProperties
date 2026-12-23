"""Regulatory safeguards correction (23 Dec 2026): the permit rule holds whatever the switches say, its answers are kept
and compared with the advert, its evidence is checked, and a material change asks again. Synthetic permits only.

These are cautious policies of this app, not established legal facts (docs/PROJECT_CONTEXT.md)."""
from __future__ import annotations

import pytest

from app import config, db, permit_qr, permits, posts, sync
from app.content import claims, wording
from app.render import developer
from tests import qr_reader
from tests.helpers import check_deal, comp_for, contacts_seen, flyer
from tests.test_2b_permits import (FACTS, NAMES, OURS, code_file, decide, exempt, hold, new_permit, nothing_gets_out, press, ready, save, settle, start,
                                   switches_on, upload, view)

OFF_PLAN = {"off_plan": True, "location": "Dubai Marina", "project_no": "2345", "escrow_no": "AE-70412986"}


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)


def switched_off(monkeypatch, *names):
    for n in names or ("SINGLE_FLYER_DEALS", "DEAL_PERMITS"):
        monkeypatch.setattr(config, n, False)


def reason(pid):
    return (posts.clearance_hold(posts.get(pid)) or {}).get("reason") or ""


def words(client, pid):
    return view(client, pid)["words"]


# ------------------------------------------------------------------ 1. no switch lifts the rule

def test_the_deal_screen_cannot_approve_without_a_permit_when_permits_are_switched_off(client, monkeypatch):
    switched_off(monkeypatch, "DEAL_PERMITS")
    pid = client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["id"]
    assert save(client, pid, **NAMES).status_code == 200                 # still prepared and saved
    v = view(client, pid)
    assert v["permit"]["hold"]["code"] == "permit" and hold(pid) == "permit"
    assert press(client, pid, v).status_code == 400
    nothing_gets_out(client, pid)


def old_editor(client, **kw):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["asset"]["id"]
    return client.post("/api/developer/create", json={"source_asset": a, "project_name": "Demo Tower"} | kw).json()["id"]


def test_the_old_editor_and_the_usual_steps_cannot_approve_without_a_permit(client, monkeypatch):
    switched_off(monkeypatch)
    pid = old_editor(client)
    check_deal_only(client, pid)
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)
    copy = posts.duplicate(pid)["id"]
    check_deal_only(client, copy)
    nothing_gets_out(client, copy)


def check_deal_only(client, pid):
    """Every tick of the usual steps, and nothing about a permit."""
    from app.content.checks import checklist_for
    p = posts.get(pid)
    return client.post(f"/api/family/confirm/{pid}", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "offer_end": {"choice": "none"}})


@pytest.mark.parametrize("switches", [(), ("DEAL_PERMITS",), ("SINGLE_FLYER_DEALS", "DEAL_PERMITS")])
@pytest.mark.parametrize("body", [
    {"kind": "developer", "category": "developer", "title": "Demo Tower", "caption": "Demo Tower by Sample Developers."},
    {"kind": "create", "category": "education", "title": "A guide", "caption": "A guide."}])
def test_a_flyer_in_a_directly_made_post_is_held_whatever_it_calls_itself(client, monkeypatch, switches, body):
    switched_off(monkeypatch, *switches) if switches else None
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["asset"]["id"]
    pid = client.post("/api/posts", json=body | {"composition": developer.flyer_comp(a), "source": {"asset_id": a}}).json()["id"]
    check_deal_only(client, pid)
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_a_deal_approved_before_this_rule_waits_and_its_files_are_kept(client, monkeypatch):
    pid = ready(client)
    p = posts.get(pid)
    r = dict(p["review"], deal={k: v for k, v in p["review"]["deal"].items() if k not in ("permit", "permit_rule")})
    db.update("posts", "id", pid, {"review": r})                          # as 2A left it
    switched_off(monkeypatch)
    assert hold(pid) == "permit" and (config.DATA_DIR / p["export_file"]).is_file()
    nothing_gets_out(client, pid)
    sync._record_laptop_exports(db._connect())
    assert db.one("SELECT state FROM laptop_exports WHERE post_id=?", (pid,))["state"] == "held"
    db.update("posts", "id", pid, {"status": "posted", "posted_date": "2026-12-01"})
    assert hold(pid) is None                                               # posted history stays as it was


def test_a_teaser_of_an_older_deal_waits_as_well(client, monkeypatch):
    switched_off(monkeypatch)
    pid = old_editor(client)
    made = client.post(f"/api/posts/{pid}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    assert [p["category"] for p in made if p["category"] == "developer"] == [] and len(made) == 1       # none is made any more
    teaser = client.post("/api/posts", json={"title": "Demo Tower", "category": "developer", "caption": "Demo Tower. Ask us.", "composition": comp_for("skyline"), "source": {"from_post": pid}}).json()["id"]
    check_deal_only(client, teaser)
    assert hold(teaser) == "parent" and reason(teaser) == posts.PARENT_PERMIT
    nothing_gets_out(client, teaser)


def test_an_older_deal_can_be_given_its_permit(client, monkeypatch):
    """Simple recovery: the names, the permit, then the same usual steps as before."""
    switched_off(monkeypatch)
    pid = old_editor(client)
    ask = lambda **kw: client.post(f"/api/deals/{pid}/names", json={"version": posts.get(pid)["version"], **NAMES} | kw)      # noqa: E731
    assert ask().status_code == 400                                       # the screens are switched off
    switched_off(monkeypatch), monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True), monkeypatch.setattr(config, "DEAL_PERMITS", True)
    assert ask(project="").status_code == 400 and ask(version=0).status_code == 409
    assert ask().status_code == 200 and hold(pid) == "permit"
    settle(client, pid)
    assert check_deal_only(client, pid).status_code == 200 and hold(pid) is None
    p = posts.get(pid)
    from app.content.checks import checklist_for
    r = client.post(f"/api/posts/{pid}/approve", json={"checked": [i["id"] for i in checklist_for(p, db.get_settings())], "version": p["version"], "contacts_token": contacts_seen()})
    assert r.status_code == 200, r.text
    assert ask().status_code == 400                                       # only once


# ------------------------------------------------------------------ 2. the three answers

@pytest.mark.parametrize("change", [{"scope": None}, {"scope": "unsure"}, {"scope": "both"}, {"scope": "unit"}, {"scope": "unit", "unit": "TBC"}, {"off_plan": None}, {"off_plan": "unsure"}])
def test_an_uncertain_answer_is_never_saved_as_a_permit(client, change):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **change)).status_code == 400
    assert db.query("SELECT id FROM permits") == [] and hold(pid) == "permit"


@pytest.mark.parametrize("extra", [None, "unsure", "no", 0])
def test_the_extra_offer_question_must_be_answered(client, extra):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=extra, new=new_permit(client)).status_code == 400
    assert hold(pid) == "permit"


@pytest.mark.parametrize("line", ["Off-plan. Handover Q4 2028.", "This home is under construction.", "Handover: December 2028", "The tower is still being built.", "Completion expected in 2029", "قيد الإنشاء"])
def test_not_off_plan_beside_such_words_holds(client, line):
    pid = start(client, **FACTS | {"conditions": line})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client)).status_code == 400
    other = start(client)
    settle(client, other)
    assert save(client, other, caption=words(client, other) + "\n\n" + line).status_code == 200
    assert hold(other) in ("permit", "differs")                             # some are already held for not matching the details
    nothing_gets_out(client, other)


def test_a_hashtag_counts_as_well(client):
    pid = start(client)
    settle(client, pid)
    p = posts.get(pid)
    assert client.put(f"/api/posts/{pid}", json={"version": p["version"], "hashtags": "#OffPlanDubai #DubaiProperty"}).status_code == 200
    assert hold(pid) == "permit"


@pytest.mark.parametrize("line", ["Not off-plan: move in today.", "Handed over in 2023.", "60/40 payment plan"])
def test_harmless_words_do_not_contradict_a_finished_building(client, line):
    pid = start(client)
    save(client, pid, caption="Demo Tower by Sample Developers, Dubai Marina\nPrice: Starting from AED 1.2 million*\n" + line)
    p = posts.get(pid)
    assert permits.conflict({"scope": "project", "off_plan": 0, "location": "Dubai Marina", "answers": {"scope": "project"}}, claims.deal_of(p), posts._own_words(p)) is None


def test_ready_to_move_in_beside_an_off_plan_permit_holds(client):
    pid = start(client, **FACTS | {"conditions": "Ready to move in."})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN)).status_code == 400


OFFERS = ["Save AED 100,000", "DLD fee paid by developer", "50% DLD fee", "0% interest for 3 years", "No service charge for 5 years", "Limited-time offer", "Special launch offer",
          "Early bird price", "Furniture package included", "Golden visa included", "Price reduced", "خصم خاص", "10% off", "Free parking"]


@pytest.mark.parametrize("line", OFFERS)
def test_no_extra_offer_beside_such_words_holds(client, line):
    pid = start(client, **FACTS | {"conditions": line})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client)).status_code == 400
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client)).status_code == 400          # an ordinary permit
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client, promotion=True)).status_code == 200
    assert hold(pid) == "deal"


def test_an_extra_offer_the_app_cannot_recognise_still_needs_the_right_permit(client):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client)).status_code == 400
    assert hold(pid) == "permit"


def test_an_ordinary_payment_plan_is_no_extra_offer(client):
    pid = start(client, location="Dubai Marina", plan="1% monthly payment plan")
    settle(client, pid)
    assert hold(pid) == "deal"


@pytest.mark.parametrize("scope, unit, line, ok", [
    ("project", "", "Unit 1204 is available.", False), ("project", "", "Apartment no. 1204", False), ("project", "", "Two bedrooms.", True), ("project", "", "Villa 3 bedrooms", True),
    ("unit", "1204", "Unit 1204 is available.", True), ("unit", "1204", "Unit 1205 is available.", False), ("unit", "1204", "Units 1204 and unit 1205.", False), ("unit", "1204", "A lovely home.", False)])
def test_the_permit_covers_the_project_or_one_unit(client, scope, unit, line, ok):
    pid = start(client, **FACTS | {"conditions": line})
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, scope=scope, unit=unit))
    assert (r.status_code == 200) is ok, r.text
    assert (hold(pid) == "deal") is ok


def test_the_answers_are_asked_once(client):
    pid = start(client)
    m = settle(client, pid, **OFF_PLAN)
    copy = posts.duplicate(pid)["id"]
    s = view(client, copy)["permit"]["suggestions"]
    assert [x["id"] for x in s] == [m] and s[0]["known"] and s[0]["scope"] == "project" and s[0]["off_plan"] is True and s[0]["extra"] is False
    assert decide(client, copy, choice="qr", permit_id=m).status_code == 200           # nothing is asked again
    assert hold(copy) == "deal"


def test_a_permit_saved_before_these_questions_must_be_added_again(client):
    pid = start(client)
    m = settle(client, pid)
    db.execute("UPDATE permits SET answers='{}' WHERE id=?", (m,))
    assert hold(pid) == "permit" and view(client, pid)["permit"]["suggestions"] == []
    nothing_gets_out(client, pid)


def test_an_older_database_gets_the_new_column_and_keeps_its_permits(client):
    m = settle(client, start(client))
    c = db._connect()
    c.execute("ALTER TABLE permits DROP COLUMN answers")
    db.reset_connection()
    row = permits.get(m)
    assert row["number"] == "7100000001" and row["answers"] == {}


# ------------------------------------------------------------------ 4. evidence

@pytest.mark.parametrize("field, bad", [(f, v) for f in ("number", "project_no", "escrow_no") for v in ("TBC", "N/A", "00", "11", "0000000", "123456", "111-111")] +
                         [("location", v) for v in ("TBC", "N/A", "-", "to be confirmed", "Dubai", "UAE", "xx", "123")])
def test_placeholders_are_refused(client, field, bad):
    pid = start(client, **{k: v for k, v in FACTS.items() if k != "location"})
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN | {field: bad})).status_code == 400
    assert db.query("SELECT id FROM permits") == []


def test_one_number_typed_everywhere_is_refused(client):
    assert decide(client, start(client), choice="qr", covers=True, extra=False, new=new_permit(client, **OFF_PLAN | {"project_no": "7100000001"})).status_code == 400


def test_the_document_must_be_a_document(client):
    from PIL import Image
    pid = start(client)
    for data in (qr_reader.png(Image.new("RGB", (800, 1000), (255, 255, 255))), code_file(), flyer(1080, 1)):      # empty, the code itself, the flyer itself
        d = upload(client, "document", data)
        new = new_permit(client) | {"doc_asset": d.json().get("id")}
        assert decide(client, pid, choice="qr", covers=True, extra=False, new=new).status_code == 400
    assert hold(pid) == "permit"


@pytest.mark.parametrize("missing", ["compared", "ours"])
def test_a_person_must_have_compared_the_evidence(client, missing):
    assert decide(client, start(client), choice="qr", covers=True, extra=False, new=new_permit(client) | {missing: None}).status_code == 400


def test_a_number_that_is_not_the_one_in_the_code_needs_its_own_answer(client):
    pid = start(client)
    new = new_permit(client, number="7100000009")
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new)
    assert r.status_code == 400 and "number" in r.json()["detail"]
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new | {"number_checked": True}).status_code == 200


def test_the_address_in_the_code_is_shown_once_and_never_stored(client):
    r = upload(client, "code", code_file()).json()
    assert r["address"] == OURS
    assert "permit.example.test/advert" not in str(db.one("SELECT * FROM assets WHERE id=?", (r["id"],)))


@pytest.mark.parametrize("permit, advert, result", [
    ("Dubai Marina", "Dubai Marina", "same"), ("Dubai Marina, Dubai", "dubai marina", "same"), ("JVC", "Jumeirah Village Circle", "same"), ("JVC", "Dubai Marina", "differs"),
    ("Business Bay", "Business Bay, Abu Dhabi", "differs"), ("Sunset Bay Phase 2", "Sunset Bay", "ask"), ("Marina District", "Dubai Marina", "ask"), ("Al Sample District", "Sample Bay", "ask")])
def test_places_are_compared(permit, advert, result):
    assert permits.place(permit, advert) == result


def test_another_place_holds_and_two_names_of_one_place_are_asked_once(client):
    pid = start(client)
    assert decide(client, pid, choice="qr", covers=True, extra=False, same_place=True, new=new_permit(client, location="JVC")).status_code == 400       # known to be elsewhere
    other = start(client, **FACTS | {"location": "Sample Bay"})
    new = new_permit(client, location="Al Sample District")
    assert decide(client, other, choice="qr", covers=True, extra=False, new=new).status_code == 400
    assert decide(client, other, choice="qr", covers=True, extra=False, same_place=True, new=new).status_code == 200
    assert hold(other) == "deal"
    m = posts.get(other)["review"]["deal"]["permit"]["permit_id"]
    copy = posts.duplicate(other)["id"]
    assert decide(client, copy, choice="qr", permit_id=m).status_code == 200


def test_a_place_only_in_the_caption_is_compared_too(client):
    pid = start(client, price="Starting from AED 1.2 million*")
    save(client, pid, caption="Demo Tower by Sample Developers in Business Bay\nPrice: Starting from AED 1.2 million*")
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, location="Dubai Marina")).status_code == 400


# ------------------------------------------------------------------ 5. what asks again

CAPTION = "Demo Tower by Sample Developers, Dubai Marina.\nPrice: Starting from AED 1.2 million*\n60/40 payment plan\n*Selected units only.\n\nAsk us about it."


def with_caption(client):
    pid = start(client)
    assert save(client, pid, caption=CAPTION).status_code == 200
    settle(client, pid)
    assert hold(pid) == "deal"
    return pid


@pytest.mark.parametrize("new", [CAPTION.replace("Ask us about it.", "Ask us about it!"), CAPTION.replace("\n\n", "\n"), CAPTION.replace("Ask us", "ASK US"), CAPTION.replace("Ask us", "✨ Ask  us"),
                                 CAPTION.replace("Dubai Marina.", "Dubai Marina")])
def test_formatting_alone_does_not_ask_about_the_permit_again(client, new):
    pid = with_caption(client)
    assert save(client, pid, caption=new).status_code == 200
    assert hold(pid) == "deal"


@pytest.mark.parametrize("new", [CAPTION + " Unit 1204.", CAPTION.replace("Ask us about it.", "Ask us about them."), CAPTION + "\n🚫 fees", CAPTION.replace("Ask us about it.", "Ask us about a home by the water."),
                                 CAPTION + "\nNo, fees apply."])
def test_any_other_change_of_words_asks_again(client, new):
    pid = with_caption(client)
    assert save(client, pid, caption=new).status_code == 200
    p = posts.get(pid)
    assert hold(pid) in ("permit", "differs") and permits.hold(p, claims.deal_of(p), posts._own_words(p))[0] == "permit"
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("a, b, same", [
    ("No fees apply.", "No, fees apply.", False), ("Ready now", "ready  NOW!", True), ("AED 1.2 million", "AED 12 million", False), ("AED 1,200", "AED 1.200", False), ("from 8%", "from 8", False),
    ("🏡 Homes", "Homes", True), ("❌ Homes", "Homes", False), ("Not included", "Now included", False), ("Emaar", "Emar", False), ("two homes", "two home", False), ("A - B", "A – B", True), ("Free?", "Free", False)])
def test_what_counts_as_the_same_wording(a, b, same):
    assert (wording.key(a) == wording.key(b)) is same


def test_a_changed_title_or_hashtag_asks_again(client):
    pid = with_caption(client)
    client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"], "hashtags": "#DubaiProperty #GoldenEraProperties #SeaView"})
    assert hold(pid) == "permit"


# ------------------------------------------------------------------ 7. exemptions

@pytest.mark.parametrize("off_plan", [True, None, "unsure"])
def test_an_exemption_for_an_off_plan_or_unclear_advert_waits(client, off_plan):
    pid = start(client)
    r = decide(client, pid, **exempt(client, off_plan=off_plan))
    if off_plan is True:                    # kept, so nothing has to be typed again later
        assert r.status_code == 200 and hold(pid) == "permit_policy" and permits.OFF_PLAN_EXEMPT == reason(pid)
        assert view(client, pid)["permit"]["exempt"]["reference"] == "DLD case 12345"
    else:
        assert r.status_code == 400 and hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_an_exemption_beside_off_plan_words_waits(client):
    pid = start(client, **FACTS | {"conditions": "Off-plan. Handover Q4 2028."})
    assert decide(client, pid, **exempt(client)).status_code == 400
    nothing_gets_out(client, pid)


def test_an_older_exemption_without_that_answer_waits(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client)).status_code == 200 and hold(pid) == "deal"
    p = posts.get(pid)
    r = p["review"]
    r["deal"]["permit"].pop("off_plan")
    db.update("posts", "id", pid, {"review": r})
    assert hold(pid) == "permit"


def test_an_exempt_advert_still_shows_who_and_where(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client, number="", no_number=True)).status_code == 200
    assert posts.get(pid)["composition"]["permit"]["lines"] == ["Demo Tower by Sample Developers, Dubai Marina"]
    assert press(client, pid).status_code == 200


# ------------------------------------------------------------------ private demonstrations stay possible

def test_a_demonstration_with_every_answer_is_stamped_and_never_approved(client, monkeypatch):
    monkeypatch.setattr(config, "PERMIT_DEMO", True)
    pid = start(client)
    settle(client, pid, text=permit_qr.SAMPLE_TEXT, **OFF_PLAN)
    assert view(client, pid)["problems"] == [] and hold(pid) == "permit_sample"
    nothing_gets_out(client, pid)


def test_no_request_or_setting_can_lift_the_rule(client, monkeypatch):
    pid = start(client)
    p = posts.get(pid)
    for extra in ({"review": {"deal": None}}, {"review_patch": {"purpose": {"kind": "general"}}}, {"kind": "create"}, {"category": "education"}, {"source": {}}):
        client.put(f"/api/posts/{pid}", json={"version": posts.get(pid)["version"]} | extra)
        assert hold(pid) in ("permit", "original")
    client.put("/api/settings", json={"permits": False, "deal_permits": False, "single_flyer_deals": False, "require_permits": False})
    assert hold(pid) in ("permit", "original") and p
    r = client.post("/api/posts", json={"title": "x", "caption": "x", "composition": comp_for("skyline"), "review": {"purpose": {"kind": "general"}}}).json()
    assert "purpose" not in posts.get(r["id"])["review"]


# ------------------------------------------------------------------ found by the independent check (23 Dec 2026)

def test_a_later_yes_to_an_extra_offer_ends_the_earlier_no(client):
    pid = ready(client)
    m = posts.get(pid)["review"]["deal"]["permit"]["permit_id"]
    r = decide(client, pid, choice="qr", permit_id=m, covers=True, extra=True)
    assert r.status_code == 400 and "promotion" in r.json()["detail"]      # this permit cannot be used for an extra offer...
    assert hold(pid)                                                       # ...and the earlier approval no longer stands
    nothing_gets_out(client, pid)
    assert decide(client, pid, choice="qr", permit_id=m, extra=False, covers=True).status_code == 200 and press(client, pid).status_code == 200


def test_a_yes_on_the_same_words_elsewhere_counts_for_every_copy(client):
    first = start(client)
    m = settle(client, first, promotion=True)                              # a permit for a promotion, extra answered yes
    assert decide(client, first, choice="qr", permit_id=m, covers=True, extra=False).status_code == 200
    copy = posts.duplicate(first)["id"]
    assert hold(first) == "deal" and hold(copy) == "permit"               # a copy confirms its permit itself
    assert decide(client, copy, choice="qr", permit_id=m, covers=True, extra=True).status_code == 200
    assert hold(first) == "permit"
    nothing_gets_out(client, first)


@pytest.mark.parametrize("line", ["Move to Business Bay.", "Welcome to Downtown Dubai.", "From Business Bay with love."])
def test_an_area_after_to_or_from_is_still_another_place(client, line):
    pid = start(client)
    settle(client, pid)
    assert save(client, pid, caption=words(client, pid) + "\n" + line).status_code == 200
    d = claims.deal_of(posts.get(pid))
    assert permits.conflict(permits.get(d["permit"]["permit_id"]), d, line)
    assert hold(pid) in ("permit", "differs")
    nothing_gets_out(client, pid)


@pytest.mark.parametrize("line", ["10 minutes to Downtown Dubai.", "Close to Business Bay.", "Views of Palm Jumeirah.", "A short drive from Business Bay."])
def test_what_is_nearby_is_not_the_location(client, line):
    pid = start(client)
    settle(client, pid)
    d = claims.deal_of(posts.get(pid))
    assert permits.conflict(permits.get(d["permit"]["permit_id"]), d, line) is None


def test_stars_say_something():
    from app.content import wording
    assert wording.key("5⭐ hotel living") != wording.key("5 hotel living") and wording.key("Demo Tower ⭐⭐⭐⭐⭐") != wording.key("Demo Tower")


@pytest.mark.parametrize("offer", ["10% discount.", "4% DLD fee waived.", "Free furniture package."])
def test_no_extra_is_refused_at_once_when_the_words_offer_one(client, offer):
    pid = start(client)
    assert save(client, pid, caption=words(client, pid) + "\n" + offer).status_code == 200
    r = decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, promotion=True))
    assert r.status_code == 400 and "extra offer" in r.json()["detail"]


@pytest.mark.parametrize("ch", [*"abcdefghijklmnopqrstuvwxyz0123456789,?%+-*/&:;()"])
def test_no_single_character_is_ever_ignored(ch):
    assert wording.key(f"Demo pq{ch}rs Tower") != wording.key("Demo pqrs Tower")
