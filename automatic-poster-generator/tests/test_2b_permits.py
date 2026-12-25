"""Milestone 2B (off by default): Golden Era's own advert permits, their QR code on the finished picture, and the clean
advert. Synthetic flyers, codes and permits only; no reader package, network or real permit is used."""
from __future__ import annotations

import io
import json
from datetime import datetime

import pytest
from PIL import Image, ImageDraw, ImageFilter

from app import config, db, deals, permit_qr, permits, posts, storage, sync
from app.content import claims, offers
from app.content.checks import checklist_for
from app.render import engine, video
from tests import qr_reader
from tests.helpers import azizi_style_flyer, check_deal, comp_for, contacts_seen, drawn_text, flyer

OURS = "https://permit.example.test/advert?id=7100000001"
OTHER_CODE = "https://permit.example.test/advert?id=7100000002"
AGENT = "https://wa.me/971509990000"
NAMES = {"project": "Demo Tower", "developer": "Sample Developers"}
FACTS = {"location": "Dubai Marina", "price": "Starting from AED 1.2 million*", "plan": "60/40 payment plan", "conditions": "*Selected units only."}
ALL = ["facts", "private", "current", "permission"]


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)


def switches_on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", True)
    monkeypatch.setattr(config, "DEAL_PERMITS", True)
    monkeypatch.setattr(permit_qr, "READER", qr_reader.reader)
    monkeypatch.setattr(posts, "downloads_dir", lambda: tmp_path / "Downloads")
    dubai = offers.now().tzinfo
    monkeypatch.setattr(offers, "now", lambda: datetime(2026, 12, 23, 10, 0, tzinfo=dubai))


@pytest.fixture
def clock(monkeypatch):
    dubai = offers.now().tzinfo
    return lambda *a: monkeypatch.setattr(offers, "now", lambda: datetime(*a, tzinfo=dubai))


def upload(client, kind, data):
    return client.post(f"/api/permits/files/{kind}", files={"file": ("x.png", data, "image/png")})


def code_file(text=OURS, **kw):
    return qr_reader.png(qr_reader.code(text, **kw))


def start(client, data=None, **facts):
    r = client.post("/api/deals", files={"file": ("f.jpg", data or flyer(1080, 1), "image/jpeg")})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert save(client, pid, **NAMES, facts=facts or FACTS).status_code == 200
    return pid


def save(client, pid, **kw):
    return client.post(f"/api/deals/{pid}/save", json={"version": posts.get(pid)["version"]} | kw)


def view(client, pid):
    r = client.get(f"/api/deals/{pid}")
    assert r.status_code == 200, r.text
    return r.json()


def new_permit(client, text=OURS, **kw):
    a = upload(client, "code", code_file(text))
    assert a.status_code == 200, a.text
    return {"qr_asset": a.json()["id"], "number": "7100000001", "starts": "2026-12-01", "ends": "2027-03-31",
            "promotion": False, "off_plan": False, "ours": True, "compared": True, "location": "Dubai Marina", "scope": "project"} | kw


def decide(client, pid, **kw):
    return client.post(f"/api/deals/{pid}/permit", json={"version": posts.get(pid)["version"]} | kw)


def settle(client, pid, **kw):
    r = decide(client, pid, choice="qr", covers=True, extra=kw.get("promotion", False), new=new_permit(client, **kw))
    assert r.status_code == 200, r.text
    return posts.get(pid)["review"]["deal"]["permit"]["permit_id"]


def body(v, **kw):
    return {"version": v["version"], "review_token": v["review_token"], "contacts_token": v["contacts_token"], "confirmed": ALL,
            "statement": True, "permit": "checked", "offer_end": {"choice": "none"}} | kw


def press(client, pid, v=None, **kw):
    return client.post(f"/api/deals/{pid}/approve", json=body(v or view(client, pid), **kw))


def ready(client, **kw):
    pid = start(client)
    settle(client, pid, **kw)
    r = press(client, pid)
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    return pid


def saved_picture(pid):
    return Image.open(config.DATA_DIR / posts.get(pid)["export_file"]).convert("RGB")


def exports():
    return sorted(f.name for f in (config.DATA_DIR / "exports").rglob("*") if f.is_file())


def hold(pid):
    return (posts.clearance_hold(posts.get(pid)) or {}).get("code")


def nothing_gets_out(client, pid):
    """Every way to approve or hand over is refused, and nothing is made."""
    before, files = posts.get(pid), exports()
    ids = [i["id"] for i in checklist_for(before, db.get_settings())]
    assert client.post(f"/api/posts/{pid}/approve", json={"checked": ids, "version": before["version"], "contacts_token": contacts_seen()}).status_code >= 400
    with pytest.raises((posts.NotReady, posts.Conflict)):
        posts.approve(pid, ids, deal=True)
    token = posts.release_token(before)
    for path in ("download", "caption"):
        assert client.get(f"/api/posts/{pid}/{path}", params={"token": token}).status_code >= 400
    for path in ("save-to-downloads", "video"):
        assert client.post(f"/api/posts/{pid}/{path}").status_code >= 400
    assert client.post(f"/api/posts/{pid}/posted", json={"date": "2026-12-23"}).status_code >= 400
    assert exports() == files and posts.get(pid)["status"] == before["status"]


# ------------------------------------------------------------------ the simple journey

def test_a_deal_with_our_permit_is_approved_and_the_saved_picture_carries_the_exact_code(client):
    pid = start(client)
    v = view(client, pid)
    assert v["permit"]["hold"]["code"] == "permit" and v["permit"]["suggestions"] == [] and hold(pid) == "permit"
    r = press(client, pid)
    assert r.status_code == 400 and "permit" in r.json()["detail"]
    nothing_gets_out(client, pid)
    settle(client, pid)
    assert "permit" in posts.get(pid)["composition"] and "permit" not in posts.duplicate(pid)["composition"]
    v = view(client, pid)
    assert v["permit"]["hold"] is None and not v["problems"] and v["permit"]["permit"]["number"] == "7100000001"
    p = press(client, pid, v).json()
    assert p["status"] == "ready" and p["permit_ends"] == "31 March 2027" and p["caption"] == v["caption"]
    found = qr_reader.reader(saved_picture(pid))
    assert [c.text for c in found] == [OURS]
    token = p["release_token"]
    assert client.get(f"/api/posts/{pid}/download", params={"token": token}).status_code == 200
    copied = client.get(f"/api/posts/{pid}/caption", params={"token": token}).json()["text"]
    assert client.post(f"/api/posts/{pid}/save-to-downloads").status_code == 200
    assert next(posts.downloads_dir().rglob("caption.txt")).read_text(encoding="utf-8").strip() == copied.strip()
    assert p["review"]["cta_code"] in copied and "AED 1.2 million*" in copied and "Selected units only" in copied


def test_the_strip_sits_above_the_footer_and_covers_nothing(client):
    pid = start(client)
    settle(client, pid, off_plan=True, location="Dubai Marina", project_no="2345", escrow_no="AE-70412986")
    for style in ("flyer", "clean"):
        assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": style}).status_code == 200
        with drawn_text() as words:
            im, info = engine.render(posts.get(pid)["composition"], db.get_settings())
        boxes = dict(info["boxes"])
        strip, qr = boxes["permit"], boxes["qr:permit"]
        assert strip[3] == im.height - info["footer"]["h"] and strip[0] <= qr[0] and qr[2] <= strip[2] and strip[1] <= qr[1] and qr[3] <= strip[3]
        assert qr[0] > im.width / 2                                      # bottom right
        for name, b in info["boxes"]:
            assert name in ("permit", "qr:permit") or b[3] <= strip[1], name
        said = " ".join(words)
        for x in ("Advert permit 7100000001", "Demo Tower by Sample Developers, Dubai Marina", "Project no. 2345", "Escrow account AE-70412986"):
            assert x in said
        assert not {w["code"] for w in info["warnings"]} & set(posts.BLOCKER_CODES)


def test_off_plan_details_are_required_together(client):
    pid = start(client)
    for missing in ("location", "project_no", "escrow_no"):
        full = {"off_plan": True, "location": "Dubai Marina", "project_no": "2345", "escrow_no": "70412986"} | {missing: ""}
        r = decide(client, pid, choice="qr", covers=True, new=new_permit(client, **full))
        assert r.status_code == 400
    assert db.query("SELECT * FROM permits") == [] and hold(pid) == "permit"


# ------------------------------------------------------------------ saving a permit

@pytest.mark.parametrize("change", [{"ours": None}, {"ours": "true"}, {"number": ""}, {"number": "abc"}, {"starts": ""}, {"ends": "31/03/2027"}, {"ends": "2026-11-30"},
                                    {"starts": "2026-11-01", "ends": "2026-12-22"}, {"promotion": None}, {"off_plan": None}, {"qr_asset": None},
                                    {"location": None}, {"qr_asset": "swap"}])
def test_an_incomplete_or_ended_permit_is_not_saved(client, change):
    pid = start(client)
    new = new_permit(client)
    r = decide(client, pid, choice="qr", covers=True, new=new | ({"qr_asset": upload(client, "document", flyer(900, 5)).json()["id"]} if change == {"qr_asset": "swap"} else change))
    assert r.status_code == 400 and db.query("SELECT * FROM permits") == [] and hold(pid) == "permit"


def test_without_confirming_the_cover_nothing_is_saved(client):
    pid = start(client)
    for covers in (None, False, "yes", 1):
        assert decide(client, pid, choice="qr", covers=covers, new=new_permit(client)).status_code == 400
    assert db.query("SELECT * FROM permits") == []


def test_a_permit_is_saved_once(client):
    pid = start(client)
    settle(client, pid)
    for kw in ({}, {"text": OTHER_CODE}, {"number": "7100000009"}):          # same number, or the same code
        assert decide(client, pid, choice="qr", covers=True, new=new_permit(client, **kw)).status_code == 400
    assert decide(client, pid, choice="qr", covers=True, extra=False, new=new_permit(client, text=OTHER_CODE, number="7100000002")).status_code == 200


def test_the_last_day_counts_in_dubai_and_the_day_after_does_not(client, clock):
    pid = ready(client, ends="2026-12-25")
    clock(2026, 12, 25, 23, 59)
    assert hold(pid) is None
    clock(2026, 12, 26, 0, 0)
    assert hold(pid) == "permit_ended"
    nothing_gets_out(client, pid)
    p = posts.get(pid)
    # it can still be recorded for a day when the permit was valid, and only for such a day
    for day, ok in (("2026-12-26", False), (None, False), ("2026-12-25", True)):
        r = client.post(f"/api/posts/{pid}/posted", json={"date": day, "token": posts.release_token(p), "before_end": True})
        assert (r.status_code == 200) is ok, (day, r.text)


def test_a_permit_that_has_not_started_waits(client, clock):
    pid = start(client)
    r = decide(client, pid, choice="qr", covers=True, new=new_permit(client, starts="2026-12-24"))
    assert r.status_code == 400 and "24 December" in r.json()["detail"]
    settle(client, pid)
    clock(2026, 11, 30, 12, 0)
    assert hold(pid) == "permit"


# ------------------------------------------------------------------ using it again

def test_reuse_is_offered_for_the_same_project_and_asks_only_when_something_changed(client):
    first = ready(client)
    m = posts.get(first)["review"]["deal"]["permit"]["permit_id"]
    again = start(client)                                   # the same flyer and details
    s = view(client, again)["permit"]["suggestions"]
    assert [(x["id"], x["known"]) for x in s] == [(m, True)] and hold(again) == "permit"         # offered, never attached
    assert decide(client, again, choice="qr", permit_id=m).status_code == 200
    assert press(client, again).status_code == 200
    other = start(client, **FACTS | {"price": "Starting from AED 1.3 million*"})
    assert view(client, other)["permit"]["suggestions"][0]["known"] is False
    assert decide(client, other, choice="qr", permit_id=m).status_code == 400
    assert decide(client, other, choice="qr", permit_id=m, covers=True, extra=False).status_code == 200


@pytest.mark.parametrize("names", [{"project": "Demo Tower 2"}, {"developer": "Another Developer"}])
def test_another_project_or_developer_never_gets_the_permit(client, names):
    m = posts.get(ready(client))["review"]["deal"]["permit"]["permit_id"]
    pid = start(client)
    save(client, pid, **names)
    assert view(client, pid)["permit"]["suggestions"] == []
    assert decide(client, pid, choice="qr", permit_id=m, covers=True).status_code == 400 and hold(pid) == "permit"


def test_case_and_spaces_do_not_make_another_project(client):
    m = posts.get(ready(client))["review"]["deal"]["permit"]["permit_id"]
    pid = start(client)
    save(client, pid, project="demo  TOWER")
    assert [x["id"] for x in view(client, pid)["permit"]["suggestions"]] == [m]


@pytest.mark.parametrize("change", [{"project": "Demo Tower 2"}, {"facts": FACTS | {"price": "Starting from AED 1.1 million*"}}, {"facts": FACTS | {"conditions": "*Two units only."}}])
def test_changing_the_deal_afterwards_asks_about_the_permit_again(client, change):
    pid = ready(client)
    assert save(client, pid, **change).status_code in (200, 409)
    if posts.get(pid)["status"] == "ready":                  # an approved deal is changed through its editor or a copy
        pid = posts.duplicate(pid)["id"]
        assert hold(pid) == "permit"
        settle_id = db.query("SELECT id FROM permits")[0]["id"]
        assert decide(client, pid, choice="qr", permit_id=settle_id, covers=True).status_code == 200
        assert save(client, pid, **change).status_code == 200
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_a_promotion_needs_a_permit_for_a_promotion(client):
    pid = start(client, **FACTS | {"offer": "10% discount"})
    r = decide(client, pid, choice="qr", covers=True, extra=True, new=new_permit(client))
    assert r.status_code == 400 and "promotion" in r.json()["detail"] and db.query("SELECT * FROM permits") == []
    settle(client, pid, promotion=True)
    assert hold(pid) == "deal"
    plain = start(client)
    m = db.query("SELECT id FROM permits")[0]["id"]
    assert decide(client, plain, choice="qr", permit_id=m, covers=True, extra=False).status_code == 200


def test_promotion_words_in_the_caption_count_too(client):
    pid = start(client)
    settle(client, pid)
    assert save(client, pid, caption=view(client, pid)["words"] + "\n\nRegistration waived this month.").status_code == 200
    assert posts.permit_hold(posts.get(pid), claims.deal_of(posts.get(pid)))["reason"] == permits.PROMOTION


def test_a_stopped_permit_stops_every_advert_that_uses_it(client):
    pid = ready(client)
    m = posts.get(pid)["review"]["deal"]["permit"]["permit_id"]
    assert client.post(f"/api/permits/{m}/stop").status_code == 200 and client.post("/api/permits/nope/stop").status_code == 404
    assert hold(pid) == "permit_ended"
    nothing_gets_out(client, pid)
    assert view(client, pid)["permit"]["suggestions"] == []


def test_changed_permit_files_are_noticed(client):
    pid = start(client)
    settle(client, pid)
    assert hold(pid) == "deal"
    a = db.one("SELECT * FROM assets WHERE id=?", (posts.get(pid)["composition"]["permit"]["asset_id"],))
    qr_reader.code(OTHER_CODE).save(storage.asset_path(a), "PNG")
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


# ------------------------------------------------------------------ the three choices

def exempt(client, **kw):
    return {"choice": "exempt", "doc_asset": upload(client, "document", flyer(700, 9)).json()["id"], "reference": "DLD case 12345",
            "confirmed_by": "DLD advertising desk", "number": "7100000001", "covers": True, "off_plan": False, "extra": False} | kw


def test_no_qr_only_with_a_written_confirmation(client, clock):
    pid = start(client)
    good = exempt(client, ends="2026-12-31")
    for bad in ({"doc_asset": None}, {"reference": ""}, {"reference": "phone call"}, {"confirmed_by": ""}, {"covers": None}, {"number": ""}, {"ends": "2026-12-22"}, {"doc_asset": posts.get(pid)["composition"]["source_asset"]}):
        assert decide(client, pid, **good | bad).status_code == 400, bad
    assert hold(pid) == "permit"
    assert decide(client, pid, **good).status_code == 200
    with drawn_text() as words:
        v = view(client, pid)
    assert any("Advert permit 7100000001" in w for w in words) and not v["problems"]
    p = press(client, pid, v)
    assert p.status_code == 200 and qr_reader.reader(saved_picture(pid)) == []
    clock(2027, 1, 1, 0, 0)
    assert hold(pid) == "permit_ended"
    nothing_gets_out(client, pid)


def test_an_exemption_is_for_one_advert_only(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client, number="", no_number=True)).status_code == 200
    assert posts.get(pid)["composition"]["permit"] == {"lines": ["Demo Tower by Sample Developers, Dubai Marina"]} and hold(pid) == "deal"
    q = posts.duplicate(pid)
    assert "permit" not in q["review"]["deal"] and "permit" not in q["composition"] and hold(q["id"]) == "permit"
    save(client, pid, facts={"price": "From AED 2 million"})
    assert hold(pid) == "permit"


def test_not_sure_is_kept_and_holds(client):
    pid = start(client)
    settle(client, pid)
    assert decide(client, pid, choice="unsure").status_code == 200
    p = posts.get(pid)
    assert "permit" not in p["composition"] and hold(pid) == "unsure"
    nothing_gets_out(client, pid)
    assert [x["id"] for x in client.get("/api/developer/deals").json()["held"]] == [pid]
    assert decide(client, pid, choice="something").status_code == 400
    m = db.query("SELECT id FROM permits")[0]["id"]
    assert decide(client, pid, choice="qr", permit_id=m).status_code == 200 and hold(pid) == "deal"


def test_an_old_page_cannot_change_the_permit(client):
    pid = start(client)
    old = posts.get(pid)["version"]
    settle(client, pid)
    assert client.post(f"/api/deals/{pid}/permit", json={"version": old, "choice": "unsure"}).status_code == 409
    v = view(client, pid)
    assert decide(client, pid, choice="unsure").status_code == 200
    assert press(client, pid, v).status_code in (400, 409) and posts.get(pid)["status"] == "draft"


def test_the_scan_tick_is_asked_for_each_approval(client):
    """Only for a written confirmation: a QR code is checked by the app itself (tests/test_reg_permits.py)."""
    pid = start(client)
    assert decide(client, pid, **exempt(client)).status_code == 200
    for answer in (None, "", True):
        assert press(client, pid, permit=answer).status_code == 400
    assert press(client, pid, permit="unsure").status_code == 200 and posts.get(pid)["status"] == "draft" and hold(pid) == "unsure"


# ------------------------------------------------------------------ reading the code

@pytest.mark.parametrize("text", [AGENT, "tel:+971509990000", "BEGIN:VCARD\nFN:X\nEND:VCARD", "WIFI:S:x;;", "mailto:a@example.test", "https://instagram.com/x", "http://192.168.1.4/p",
                                  "https://localhost/p", "just words", "javascript:alert(1)", permit_qr.SAMPLE_TEXT, "https://web.whatsapp.com/x"])
def test_a_code_that_is_no_permit_page_is_refused(client, text):
    r = upload(client, "code", code_file(text))
    assert r.status_code == 400 and "99" not in r.json()["detail"]


def test_the_site_is_named_but_never_called_verified(client):
    a = upload(client, "code", code_file(OURS)).json()
    assert (a["site"], a["official"]) == ("permit.example.test", False)
    b = upload(client, "code", code_file("https://eservices.dubailand.gov.ae/p?id=1")).json()
    assert b["official"] is True
    for fake in ("https://dubailand.gov.ae.example.test/p", "https://notdubailand.gov.ae/p", "http://dubailand.gov.ae/p", "https://dubailand.gov.ae@example.test/p"):
        assert upload(client, "code", code_file(fake)).json()["official"] is False


def test_pictures_without_one_clear_code_are_refused(client):
    two = Image.new("RGB", (900, 450), "white")
    two.paste(qr_reader.code(OURS), (0, 0))
    two.paste(qr_reader.code(OTHER_CODE), (450, 0))
    half = qr_reader.code(OURS)
    ImageDraw.Draw(half).rectangle([130, 130, 260, 260], fill="white")
    for im in (Image.new("RGB", (400, 400), "white"), two, half, qr_reader.code(OURS, px=2).filter(ImageFilter.GaussianBlur(4))):
        assert upload(client, "code", qr_reader.png(im)).status_code == 400


def test_the_issued_file_is_kept_exactly_and_its_code_without_loss(client):
    data = code_file(OURS)
    a = upload(client, "code", data).json()
    assert (config.DATA_DIR / "originals" / f"upload_{a['id']}.bin").read_bytes() == data
    kept = storage.load_asset_image(a["id"]).convert("RGB")
    assert kept.tobytes() == qr_reader.code(OURS, border=0).tobytes()


def test_without_a_reader_everything_waits(client, monkeypatch):
    pid = start(client)
    settle(client, pid)
    v = view(client, pid)
    monkeypatch.setattr(permit_qr, "READER", None)
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *a, **k: (_ for _ in ()).throw(ImportError(name)) if name == "zxingcpp" else real(name, *a, **k))
    assert permit_qr.MISSING in view(client, pid)["problems"]
    r = press(client, pid, v)
    assert r.status_code == 400 and r.json()["detail"] == permit_qr.MISSING and exports() == [] and posts.get(pid)["status"] == "draft"
    assert upload(client, "code", code_file()).json()["detail"] == permit_qr.MISSING


def test_the_phone_copy_never_reads_codes(monkeypatch):
    monkeypatch.setattr(config, "PHONE_MODE", True)
    with pytest.raises(permit_qr.ReaderMissing, match="laptop"):
        permit_qr.read(qr_reader.code(OURS))


@pytest.mark.parametrize("answer", ["none", "other", "crash"])
def test_an_unreadable_or_wrong_code_on_the_saved_file_is_never_saved(client, monkeypatch, answer):
    pid = start(client)
    settle(client, pid)
    v = view(client, pid)

    def broken(im):
        if answer == "crash":
            raise RuntimeError("private words")
        return [] if answer == "none" else [permit_qr.Code(OTHER_CODE, (0, 0, 9, 9))]
    monkeypatch.setattr(permit_qr, "READER", broken)
    r = press(client, pid, v)
    assert r.status_code == 400 and "private words" not in r.text and exports() == [] and posts.get(pid)["status"] == "draft"


def test_only_reading_the_small_copy_fails(client, monkeypatch):
    pid = start(client)
    settle(client, pid)
    v = view(client, pid)
    monkeypatch.setattr(permit_qr, "READER", lambda im: qr_reader.reader(im) if im.width >= 1080 else [])
    assert press(client, pid, v).status_code == 400 and exports() == []


def flyer_with(text, at=(760, 640)):
    im = Image.open(io.BytesIO(flyer(1080, 1))).convert("RGB")
    im.paste(qr_reader.code(text, px=7), at)
    return qr_reader.png(im)


@pytest.mark.parametrize("text", [AGENT, OTHER_CODE])
def test_another_code_on_the_flyer_holds_until_it_is_gone(client, text):
    pid = start(client, flyer_with(text))
    settle(client, pid)
    v = view(client, pid)
    assert v["problems"] and "another QR code" in v["problems"][0]
    assert press(client, pid, v).status_code == 400 and exports() == []
    comp = posts.get(pid)["composition"] | {"patches": [{"x": 0.68, "y": 0.57, "w": 0.31, "h": 0.31, "mode": "solid"}]}
    assert client.put(f"/api/posts/{pid}", json={"composition": comp, "version": posts.get(pid)["version"]}).status_code == 200
    assert not view(client, pid)["problems"] and press(client, pid).status_code == 200


def small_only(*extra):
    """A reader that also finds these codes, but only on the smaller, compressed copy."""
    return lambda im: qr_reader.reader(im) + ([] if im.width >= 1080 else [permit_qr.Code(t, (0, 0, 90, 90)) for t in extra])


def decided(client, choice, data=None):
    """A deal with our permit's code, or with a documented exemption, that is otherwise complete."""
    pid = start(client, data)
    if choice == "qr":
        settle(client, pid)
    else:
        assert decide(client, pid, **exempt(client)).status_code == 200
    return pid


def refused(client, pid, words):
    v = view(client, pid)
    assert any(words in x for x in v["problems"]), v["problems"]
    r = press(client, pid, v)
    assert r.status_code == 400 and words in r.json()["detail"], r.text
    assert exports() == [] and posts.get(pid)["status"] == "draft"


@pytest.mark.parametrize("choice", ["qr", "exempt"])
def test_an_unwanted_code_found_only_in_the_small_copy_is_refused(client, monkeypatch, choice):
    pid = decided(client, choice)
    monkeypatch.setattr(permit_qr, "READER", small_only(AGENT))
    refused(client, pid, "another QR code")


def test_the_issued_code_twice_on_the_advert_is_refused(client):
    refused(client, decided(client, "qr", flyer_with(OURS)), "more than once")


def test_the_issued_code_twice_only_in_the_small_copy_is_refused(client, monkeypatch):
    pid = decided(client, "qr")
    monkeypatch.setattr(permit_qr, "READER", small_only(OURS))
    refused(client, pid, "more than once")


def test_an_exempt_advert_with_a_code_is_refused(client):
    refused(client, decided(client, "exempt", flyer_with(OURS)), "another QR code")


@pytest.mark.parametrize("choice", ["qr", "exempt"])
@pytest.mark.parametrize("fails", ["full", "small"])
def test_a_reader_failure_on_either_version_is_refused(client, monkeypatch, choice, fails):
    pid = decided(client, choice)

    def broken(im):
        if (im.width >= 1080) is (fails == "full"):
            raise RuntimeError("private words")
        return qr_reader.reader(im)
    monkeypatch.setattr(permit_qr, "READER", broken)
    refused(client, pid, "could not be checked")


@pytest.mark.parametrize("choice, codes", [("qr", [OURS]), ("exempt", [])])
def test_a_proper_advert_passes_and_both_versions_are_read(client, monkeypatch, choice, codes):
    pid, seen = decided(client, choice), []

    def spy(im):
        found = qr_reader.reader(im)
        seen.append((im.width, [c.text for c in found]))
        return found
    v = view(client, pid)
    assert not v["problems"]
    monkeypatch.setattr(permit_qr, "READER", spy)
    r = press(client, pid, v)
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    assert seen[-2:] == [(1080, codes), (720, codes)]


FULL = (1080, 1350)


@pytest.mark.parametrize("want, full, small, ok", [
    (OURS, [OURS], [OURS], True), (None, [], [], True),
    (OURS, [], [OURS], False), (OURS, [OURS], [], False), (OURS, [], [], False),
    (OURS, [OURS, OURS], [OURS], False), (OURS, [OURS], [OURS, OURS], False), (OURS, [OURS, OURS], [OURS, OURS], False),
    (OURS, [OURS, AGENT], [OURS], False), (OURS, [OURS], [AGENT, OURS], False), (OURS, [OURS], [AGENT], False), (OURS, [OTHER_CODE], [OTHER_CODE], False),
    (None, [AGENT], [], False), (None, [], [AGENT], False), (None, [OURS], [OURS], False), (None, [], [""], False)])
def test_exactly_one_issued_code_or_none_at_all_in_each_version(monkeypatch, want, full, small, ok):
    monkeypatch.setattr(permit_qr, "READER", lambda im: [permit_qr.Code(t, (0, 0, 9, 9)) for t in (full if im.size == FULL else small)])
    run = lambda: permit_qr.check(Image.new("RGB", FULL), want and permit_qr.digest(want))      # noqa: E731
    if ok:
        run()
    else:
        with pytest.raises(permit_qr.QrError):
            run()


def test_the_clean_advert_leaves_another_code_behind(client):
    pid = start(client, flyer_with(OTHER_CODE))
    settle(client, pid)
    assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "clean"}).status_code == 200
    assert press(client, pid).status_code == 200 and [c.text for c in qr_reader.reader(saved_picture(pid))] == [OURS]


# ------------------------------------------------------------------ nothing else gets round it

def test_a_design_cannot_carry_its_own_permit(client):
    pid = start(client)
    fake = {"asset_id": upload(client, "code", code_file()).json()["id"], "side": 200, "modules": 29, "number": "999", "lines": []}
    comp = posts.get(pid)["composition"]
    client.put(f"/api/posts/{pid}", json={"composition": comp | {"permit": fake}, "version": posts.get(pid)["version"]})
    assert "permit" not in posts.get(pid)["composition"] and hold(pid) == "permit"
    settle(client, pid)
    client.put(f"/api/posts/{pid}", json={"composition": comp | {"permit": fake | {"number": "1"}}, "version": posts.get(pid)["version"]})
    assert posts.get(pid)["composition"]["permit"]["number"] == "7100000001"
    db.update("posts", "id", pid, {"composition": posts.get(pid)["composition"] | {"permit": fake}})       # however it got there
    assert hold(pid) == "permit"
    for extra in ({"permit": fake}, {"style": "clean", "text": {"project": "X", "price": "AED 1"}}):
        p = client.post("/api/posts", json={"kind": "create", "title": "x", "caption": "Hello", "composition": comp_for("editorial") | extra}).json()
        assert p["hold"]["code"] in ("permit", "purpose")                   # a typed price is named first ...
        assert posts.permit_hold(posts.get(p["id"]), None)["code"] == "permit"      # ... and the permit rule holds it by itself


def test_other_layouts_and_slides_cannot_drop_the_permit(client):
    pid = start(client)
    settle(client, pid)
    src = posts.get(pid)["composition"]["source_asset"]
    for comp in (comp_for("editorial", background={"kind": "asset", "asset_id": src}), posts.get(pid)["composition"] | {"slides": [{"layout": "cover"}, {"layout": "end"}]}):
        client.put(f"/api/posts/{pid}", json={"composition": comp, "version": posts.get(pid)["version"]})
        assert hold(pid) in ("permit", "original")
        nothing_gets_out(client, pid)


def test_a_new_post_with_the_same_flyer_keeps_the_rule(client):
    src = posts.get(start(client))["composition"]["source_asset"]
    p = client.post("/api/posts", json={"kind": "create", "title": "x", "caption": "Hello", "composition": comp_for("editorial", background={"kind": "asset", "asset_id": src})}).json()
    assert p["status"] == "draft" and p["hold"]
    nothing_gets_out(client, p["id"])


def test_the_usual_steps_need_the_permit_as_well(client):
    pid = start(client)
    db.update("assets", "id", posts.get(pid)["composition"]["source_asset"], {"meta": db.one("SELECT meta FROM assets WHERE id=?", (posts.get(pid)["composition"]["source_asset"],))["meta"]})
    p = posts.get(pid)
    deals._write(p, dict(p["review"]["deal"], attention={"kind": "cover", "look_for": ["A phone number"], "artwork": posts.artwork({})}))
    assert client.post(f"/api/deals/{pid}/usual-steps", json={"version": posts.get(pid)["version"]}).status_code == 200
    check_deal(client, pid, settle=False)
    assert hold(pid) in ("permit", "cover") and posts.get(pid)["status"] == "draft"
    nothing_gets_out(client, pid)
    settle(client, pid)
    assert check_deal(client, pid).status_code == 200 and hold(pid) is None
    ids = [i["id"] for i in checklist_for(posts.get(pid), db.get_settings())]
    q = posts.approve(pid, ids)
    assert q["status"] == "ready" and [c.text for c in qr_reader.reader(saved_picture(pid))] == [OURS]


def test_the_editor_starts_a_deal_with_the_rule(client):
    a = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(1080, 3), "image/jpeg")}).json()["asset"]
    p = client.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "Demo Tower", "patches": [{"x": 0, "y": .9, "w": 1, "h": .1}]}).json()
    assert p["deal_route"] == "direct" and p["review"]["deal"]["permit_rule"] and p["composition"]["patches"] and p["title"] == "Demo Tower"
    nothing_gets_out(client, p["id"])


def test_a_teaser_cannot_go_out_without_its_own_permit(client):
    pid = ready(client)
    made = client.post(f"/api/posts/{pid}/derive", json={"project_name": "Demo Tower"}).json()["posts"]
    assert [m["category"] == "developer" for m in made] == [False]        # only the general lesson is made
    lesson = made[0]["id"]
    teaser = client.post("/api/posts", json={"kind": "derived", "title": "Teaser", "category": "developer", "caption": "Interested in Demo Tower?",
                                             "composition": comp_for("skyline"), "source": {"from_post": pid}}).json()["id"]
    check_deal(client, teaser)
    assert posts.clearance_hold(posts.get(teaser))["reason"] == posts.PARENT_PERMIT
    nothing_gets_out(client, teaser)
    assert hold(lesson) is None


def test_switching_off_never_clears_a_deal(client, monkeypatch):
    waiting, done = start(client), ready(client)
    monkeypatch.setattr(config, "DEAL_PERMITS", False)
    assert hold(waiting) == "permit" and hold(done) is None
    nothing_gets_out(client, waiting)
    assert press(client, waiting).status_code == 400
    assert decide(client, waiting, choice="unsure").status_code == 400
    assert upload(client, "code", code_file()).status_code == 400
    copy = posts.duplicate(waiting)["id"]
    assert hold(copy) == "permit"
    m = posts.get(done)["review"]["deal"]["permit"]["permit_id"]
    permits.withdraw(m)
    assert hold(done) == "permit_ended"


def test_with_the_switch_off_a_deal_is_kept_but_waits(client, monkeypatch):
    """Changed on 23 Dec 2026 (regulatory correction): the switch hides the permit screens; it never lifts the rule."""
    monkeypatch.setattr(config, "DEAL_PERMITS", False)
    r = client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()
    pid = r["id"]
    assert r["review"]["deal"]["permit_rule"] and set(r["composition"]) == set(__import__("app.render.developer", fromlist=["x"]).flyer_comp("x"))
    assert save(client, pid, facts=FACTS).status_code == 400            # details stay switched off as well
    assert save(client, pid, **NAMES).status_code == 200
    v = view(client, pid)
    assert v["permit"]["on"] is False and v["permit"]["hold"]["code"] == "permit" and v["design"] is None and v["details"] is False
    monkeypatch.setattr(permit_qr, "READER", lambda im: pytest.fail("read"))
    r = press(client, pid, v)
    assert r.status_code == 400 and permits.NOW_OFF in r.json()["detail"]
    nothing_gets_out(client, pid)
    assert client.post(f"/api/deals/{pid}/design", json={"version": 1, "style": "clean"}).status_code == 400


def test_it_needs_the_deal_screen_switch_too(client, monkeypatch):
    monkeypatch.setattr(config, "SINGLE_FLYER_DEALS", False)
    assert not permits.on() and upload(client, "code", code_file()).status_code == 400


def test_a_deal_from_before_needs_a_permit_once_it_is_switched_on(client, monkeypatch):
    monkeypatch.setattr(config, "DEAL_PERMITS", False)
    pid = client.post("/api/deals", files={"file": ("f.jpg", flyer(1080, 1), "image/jpeg")}).json()["id"]
    save(client, pid, **NAMES)
    assert press(client, pid).status_code == 400 and hold(pid) == "permit"           # it waited before, too
    monkeypatch.setattr(config, "DEAL_PERMITS", True)
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_a_phone_approval_is_checked_against_the_laptops_permits(client):
    pid = start(client)
    row = db._connect().execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    base = dict(row)
    review = json.loads(base["review"])
    review["deal"]["permit"] = {"choice": "qr", "permit_id": "made-up", "for": permits.cover_key(review["deal"], "")}
    sync.apply_push("push-1", [{"table": "posts", "key": pid, "base": base, "phone": base | {"status": "ready", "review": json.dumps(review)}}], {})
    assert exports() == [] and hold(pid) == "permit"
    with pytest.raises(sync.SyncError):
        sync.apply_push("push-2", [{"table": "permits", "key": "x", "base": None, "phone": {"id": "x"}}], {})


def test_a_deleted_deal_and_posted_history(client, clock):
    pid = ready(client)
    p = posts.get(pid)
    assert client.post(f"/api/posts/{pid}/posted", json={"date": "2026-12-23", "token": posts.release_token(p)}).status_code == 200
    clock(2028, 1, 1, 0, 0)
    assert posts.clearance_hold(posts.get(pid)) is None and decide(client, pid, choice="unsure").status_code == 400
    other = start(client)
    posts.soft_delete(other)
    assert decide(client, other, choice="unsure").status_code == 404


# ------------------------------------------------------------------ samples

@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(config, "PERMIT_DEMO", True)


def test_a_sample_is_stamped_and_can_never_be_approved(client, demo, monkeypatch):
    pid = start(client)
    assert upload(client, "code", code_file(OURS)).status_code == 400            # no genuine-looking code in a demonstration
    settle(client, pid, text=permit_qr.SAMPLE_TEXT)
    for style in ("flyer", "clean"):
        assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": style}).status_code == 200
        with drawn_text() as words:
            v = view(client, pid)
        assert "SAMPLE — NOT FOR POSTING" in words and not v["problems"]
        assert v["permit"]["hold"]["code"] == "permit_sample"
        r = press(client, pid, v)
        assert r.status_code == 400 and r.json()["detail"] == permits.SAMPLE
        nothing_gets_out(client, pid)
    monkeypatch.setattr(config, "PERMIT_DEMO", False)                            # opened as a normal app later
    assert hold(pid) == "permit_sample" and view(client, pid)["permit"]["suggestions"] == []
    nothing_gets_out(client, pid)
    m = db.query("SELECT id FROM permits")[0]["id"]
    assert decide(client, start(client), choice="qr", permit_id=m, covers=True).status_code == 400


def test_a_sample_exemption_stays_a_sample(client, demo, monkeypatch):
    pid = start(client)
    assert decide(client, pid, **exempt(client)).status_code == 200
    monkeypatch.setattr(config, "PERMIT_DEMO", False)
    assert hold(pid) == "permit_sample"


def test_samples_are_refused_in_the_apps_own_data_folder(demo, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", config.APP_ROOT / "data")
    assert permits.demo() is False


# ------------------------------------------------------------------ the clean advert

def clean(client, pid, picture=None):
    r = client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "clean", "picture": picture})
    assert r.status_code == 200, r.text
    with drawn_text() as words:
        im, info = engine.render(posts.get(pid)["composition"], db.get_settings())
    return im, info, " ".join(words)


def test_the_clean_advert_shows_every_detail_word_for_word(client):
    facts = {"location": "Dubai Marina", "price": "Starting from AED 1,234,567*", "plan": "60/40 post-handover plan for selected units", "offer": "Up to 5% discount† on the first ten homes",
             "conditions": "*Studios only, excluding registration fees.\n†Until 31 January 2027. Terms apply."}
    pid = start(client, **facts)
    settle(client, pid, promotion=True)
    im, info, words = clean(client, pid, {"x": 0, "y": 0.2, "w": 1, "h": 0.4})
    flat = " ".join(words.split())
    for v in facts.values():
        for part in v.split("\n"):
            assert part in flat, part
    assert "Demo Tower" in flat and "by Sample Developers" in flat and im.size == (1080, 1350)
    assert info["min_text_px"] >= 22 and not {w["code"] for w in info["warnings"]} & set(posts.BLOCKER_CODES)
    caption = posts.final_caption(posts.get(pid))
    assert all(part in caption for v in facts.values() for part in v.split("\n"))
    assert press(client, pid, offer_end={"choice": "date", "date": "2027-01-31"}).status_code == 200


def test_the_clean_advert_follows_the_details(client):
    pid = start(client)
    clean(client, pid)
    save(client, pid, facts=FACTS | {"price": "Starting from AED 2 million*"})
    assert posts.get(pid)["composition"]["text"]["price"] == "Starting from AED 2 million*"
    comp = posts.get(pid)["composition"]
    client.put(f"/api/posts/{pid}", json={"composition": comp | {"text": comp["text"] | {"price": "AED 1"}}, "version": posts.get(pid)["version"]})
    assert posts.get(pid)["composition"]["text"]["price"] == "Starting from AED 2 million*"


def test_too_many_words_are_held_never_shortened(client):
    pid = start(client, location="A" + "a long place name " * 6, price="From AED 1 million " + "with many words " * 8, plan="60/40 " + "over many months " * 8, offer="Offer " + "of many things " * 12,
                conditions="Only for selected homes and buyers. " * 13)
    settle(client, pid, promotion=True, location=posts.get(pid)["review"]["deal"]["facts"]["location"])
    _, info, words = clean(client, pid)
    assert "truncated" in {w["code"] for w in info["warnings"]}
    v = view(client, pid)
    assert "flyer design" in v["problems"][0] and press(client, pid, v).status_code == 400


def test_letters_the_design_cannot_draw_are_held(client):
    pid = start(client, price="AED 1 million", conditions="تطبق الشروط")
    settle(client, pid)
    _, info, _ = clean(client, pid)
    assert "content_omitted" in {w["code"] for w in info["warnings"]} and view(client, pid)["problems"]


def test_which_pictures_a_clean_advert_may_use(client):
    pid = start(client)
    other = client.post("/api/developer/upload", files={"file": ("f.jpg", flyer(900, 8), "image/jpeg")}).json()["asset"]["id"]
    own = client.post("/api/assets", files={"file": ("p.jpg", flyer(1200, 4), "image/jpeg")}, data={"kind": "background", "permission": "true"}).json()["id"]
    for bad in ({"asset_id": other}, {"asset_id": "nope"}, {"x": 0, "y": 0, "w": 2, "h": 1}, {"x": 0, "y": 0, "w": 0.01, "h": 1}, {"x": 0}, "x", {"x": 0, "y": 0, "w": 1, "h": float("1e9")}):
        assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "clean", "picture": bad}).status_code == 400, bad
    im, info, _ = clean(client, pid, {"asset_id": own})
    assert info["image_box"]
    settle(client, pid)
    p = posts.get(pid)
    db.update("posts", "id", pid, {"composition": p["composition"] | {"picture": {"asset_id": other}}})
    assert hold(pid) == "permit"


def test_a_missing_picture_is_a_problem_not_an_empty_space(client):
    pid = start(client)
    own = client.post("/api/assets", files={"file": ("p.jpg", flyer(1200, 4), "image/jpeg")}, data={"kind": "background", "permission": "true"}).json()
    clean(client, pid, {"asset_id": own["id"]})
    settle(client, pid)
    (config.DATA_DIR / own["filename"]).unlink()
    v = view(client, pid)
    assert v["problems"] and press(client, pid, v).status_code == 400


def test_a_crop_never_shows_what_was_covered(client):
    pid = start(client, azizi_style_flyer(1080))
    comp = posts.get(pid)["composition"] | {"patches": [{"x": 0, "y": 0.86, "w": 1, "h": 0.14, "mode": "colour", "color": "#00ff00"}]}
    client.put(f"/api/posts/{pid}", json={"composition": comp, "version": posts.get(pid)["version"]})
    im, info, _ = clean(client, pid, {"x": 0, "y": 0.9, "w": 1, "h": 0.1})
    x, y, w, h = info["image_box"]
    assert im.getpixel((w // 2, y + h // 2)) == (0, 255, 0)


def test_a_warning_from_a_reading_is_still_answered_by_name(client):
    pid = start(client, azizi_style_flyer(1080))
    settle(client, pid)
    p = posts.get(pid)
    deals._write(p, dict(p["review"]["deal"], attention={"kind": "cover", "look_for": ["Push your clients now"], "artwork": posts.artwork({})}))
    assert view(client, pid)["design"]["recommend"] == "clean" and not view(client, pid)["attention_open"]
    clean(client, pid, {"x": 0, "y": 0, "w": 1, "h": 1})
    assert not view(client, pid)["attention_open"]                 # the whole flyer is still shown
    clean(client, pid)
    v = view(client, pid)
    assert v["attention_open"] and press(client, pid, v).status_code == 400
    assert press(client, pid, confirmed=ALL + ["findings"]).status_code == 200


def test_the_app_recommends_and_never_switches_by_itself(client):
    pid = start(client)
    v = view(client, pid)
    assert v["design"]["style"] == "flyer" and "style" not in posts.get(pid)["composition"]
    clean(client, pid)
    assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "flyer"}).status_code == 200
    assert not {"style", "text", "picture"} & set(posts.get(pid)["composition"])


def test_changing_the_design_after_checking_needs_approval_again(client):
    pid = ready(client)
    assert client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "clean"}).status_code == 200
    p = posts.get(pid)
    assert p["status"] == "draft" and hold(pid) == "deal"
    nothing_gets_out(client, pid)


def test_no_video_is_made_of_either_design(client, tmp_path):
    for style in ({}, {"style": "clean"}):
        with pytest.raises(video.VideoUnavailable):
            video.make_video({"layout": "developer"} | style, {}, tmp_path / "x.mp4")


# ------------------------------------------------------------------ found by the independent check

def test_an_exemption_covers_these_very_words(client):
    pid = start(client)
    assert decide(client, pid, **exempt(client)).status_code == 200 and hold(pid) == "deal"
    assert save(client, pid, caption=view(client, pid)["words"] + "\n\nA lovely home by the water.").status_code == 200
    assert hold(pid) == "permit"
    nothing_gets_out(client, pid)


def test_own_words_without_details_are_part_of_what_the_permit_covers(client):
    pid = start(client, location="")
    settle(client, pid)
    assert hold(pid) == "deal"
    assert save(client, pid, caption="Demo Tower by Sample Developers. Homes from AED 900,000.").status_code == 200
    assert hold(pid) == "permit"


def test_an_ended_permit_does_not_hide_a_missing_promotion(client, clock):
    pid = start(client)
    settle(client, pid)
    save(client, pid, caption=view(client, pid)["words"] + "\n\nRegistration waived.")
    clock(2027, 6, 1, 12, 0)
    p = posts.get(pid)
    assert permits.hold(p, claims.deal_of(p), posts._own_words(p), ended_ok=True) == ("permit", permits.PROMOTION)


def test_it_cannot_be_recorded_as_posted_before_the_permit_began(client):
    pid = ready(client, starts="2026-12-20")
    send = lambda day: client.post(f"/api/posts/{pid}/posted", json={"date": day, "token": posts.release_token(posts.get(pid))}).status_code      # noqa: E731
    assert send("2026-12-19") == 400 and send("2026-12-20") == 200


def test_a_post_made_before_the_permit_was_stopped_can_still_be_recorded(client, clock):
    pid = ready(client)
    permits.withdraw(posts.get(pid)["review"]["deal"]["permit"]["permit_id"])
    clock(2026, 12, 26, 12, 0)
    send = lambda day, before: client.post(f"/api/posts/{pid}/posted", json={"date": day, "token": posts.release_token(posts.get(pid)), "before_end": before}).status_code      # noqa: E731
    stopped = permits.last_day(claims.deal_of(posts.get(pid)))
    assert send("2026-12-26", False) == 400
    assert stopped == "2026-12-23" and send("2026-12-26", True) == 400
    assert send(stopped, True) == 200
