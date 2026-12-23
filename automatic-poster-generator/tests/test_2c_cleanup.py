"""Milestone 2C, C4: cleaning one marked decorative area. The "cleaned" pictures come from a drawn stand-in that also
changes pixels outside the area on purpose. Nothing shows that a real model can do this."""
from __future__ import annotations

import base64
import hashlib
import io
import os

import httpx
import pytest
from PIL import Image, ImageChops, ImageDraw

from app import ai_budget, cleanup, cleanup_ai, config, creative, db, flyer_openai, posts, storage
from app.creative import CreativeError
from app.render import developer
from tests import qr_reader
from tests.creative_helpers import fake_ai, ledger, patterned_flyer, png
from tests.test_2b_permits import nothing_gets_out, press, save, settle, start, switches_on

AREA = {"x": 0.38, "y": 0.82, "w": 0.34, "h": 0.08}
KEEP = [{"kind": "picture", "x": 0, "y": 0, "w": 1, "h": 0.5}, {"kind": "terms", "x": 0.1, "y": 0.55, "w": 0.5, "h": 0.11}]
OK = {"area": AREA, "protected": KEEP, "none": ["permit"], "confirmed": list(cleanup.CONFIRM),
      "lines": "Agent Sample\n+971 50 999 0000", "permission": {"by": "Sample Developers, marketing", "date": "2026-12-20", "reference": "email of 20 December"}}


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


@pytest.fixture
def ai(monkeypatch):
    return fake_ai(monkeypatch)


def flyer_png(edit=None):
    im = patterned_flyer()
    if edit:
        edit(im)
    return png(im)


def deal(client, data=None):
    return start(client, data or flyer_png())


def step(client, pid, name, **body):
    return client.post(f"/api/deals/{pid}/cleanup/{name}", json={"version": posts.get(pid)["version"]} | body)


def planned(client, data=None, **kw):
    pid = deal(client, data)
    r = step(client, pid, "plan", **(OK | kw))
    assert r.status_code == 200, r.text
    return pid


def original(pid):
    return storage.load_asset_image(posts.get(pid)["review"]["deal"]["asset_id"]).convert("RGB")


def look(client, pid, **kw):
    v = client.get(f"/api/deals/{pid}/cleanup").json()
    return step(client, pid, "looked", **({"picture": v["request"]["picture"], "confirmed": ["private"]} | kw))


def cleaned(client, ai, pid=None):
    pid = pid or planned(client)
    assert look(client, pid).status_code == 200
    r = cleanup_ai.ask(pid, cleanup_ai.prepare(pid)["picture"])
    assert r["ok"], r
    return pid


def accept(client, pid, **kw):
    v = client.get(f"/api/deals/{pid}/cleanup").json()
    return step(client, pid, "accept", **({"sha256": v["result"]["sha256"], "confirmed": list(cleanup.COMPARED)} | kw))


# ------------------------------------------------------------------ free first

def test_the_free_cover_comes_first_and_is_enough_on_a_plain_area(client):
    def plain(im):
        ImageDraw.Draw(im).rectangle([0, 900, 1200, 1200], fill=(20, 34, 60))
        ImageDraw.Draw(im).rectangle([480, 1008, 840, 1056], fill=(255, 0, 255))
    pid = deal(client, flyer_png(plain))
    before = posts.get(pid)
    r = step(client, pid, "try", area=AREA).json()
    assert r["good"] and r["before"] != r["after"] and posts.get(pid) == before
    assert "free plain cover looks good" in step(client, pid, "plan", **OK).json()["detail"]
    assert not step(client, deal(client), "try", area=AREA).json()["good"]


# ------------------------------------------------------------------ refusals

@pytest.mark.parametrize("change,why", [
    ({"area": {"x": 0.3, "y": 0.4, "w": 0.2, "h": 0.2}}, "property picture"), ({"area": {"x": 0.3, "y": 0.505, "w": 0.2, "h": 0.03}}, "property picture"),
    ({"area": {"x": 0.55, "y": 0.6, "w": 0.2, "h": 0.03}}, "prices"), ({"protected": KEEP + [{"kind": "permit", "x": 0.7, "y": 0.8, "w": 0.2, "h": 0.1}], "none": []}, "permit"),
    ({"area": {"x": 0, "y": 0.7, "w": 1, "h": 0.2}}, "too large"), ({"area": None}, "Mark the area"), ({"area": {"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.05}}, "Mark the area"),
    ({"area": {"x": float("inf"), "y": 0.9, "w": 0.1, "h": 0.05}}, "Mark the area"), ({"none": []}, "permit"), ({"none": ["permit", "terms"]}, "prices"),
    ({"protected": [], "none": ["permit"]}, "property picture"), ({"protected": "x"}, "Mark"), ({"protected": KEEP + [{"kind": "other", "x": 0, "y": 0, "w": 1, "h": 1}]}, "Mark"),
    ({"lines": ""}, "Type every line"), ({"lines": "Agent Sample\nPermit 7100000009"}, "more than the agent"), ({"lines": "*T&Cs apply"}, "more than the agent"),
    ({"lines": "AED 1.2 million"}, "more than the agent"), ({"lines": "\u0634\u0631\u0648\u0637"}, "cannot check these letters"),
    ({"permission": None}, "gave permission"), ({"permission": {"by": "x", "date": "2026-12-20", "reference": " "}}, "gave permission"), ({"permission": {"by": "x", "date": "2027-01-01", "reference": "y"}}, "gave permission"),
    ({"confirmed": ["decorative", "marked", "edit"]}, "tick each"), ({"confirmed": ["decorative", "marked"]}, "tick each"), ({"confirmed": []}, "tick each"), ({"confirmed": "decorative marked permission"}, "tick each")])
def test_areas_that_may_not_be_touched_are_refused(client, change, why):
    pid = deal(client)
    before = posts.get(pid)
    body = OK | change
    with pytest.raises((CreativeError, ValueError)) if change.get("area") and change["area"]["x"] == float("inf") else _none():
        if change.get("area") and change["area"]["x"] == float("inf"):
            cleanup.check(before, before["review"]["deal"], body)
        r = step(client, pid, "plan", **body)
        assert r.status_code == 400 and why in r.json()["detail"], r.text
    assert posts.get(pid) == before


class _none:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_a_code_or_a_photo_in_the_area_is_refused_even_when_nobody_marked_it(client):
    pid = deal(client, flyer_png(lambda im: im.paste(qr_reader.code("https://permit.example.test/x", px=4), (870, 970))))
    assert "QR code" in step(client, pid, "plan", **OK).json()["detail"]
    import random
    r = random.Random(4)

    def noisy(im):
        small = Image.new("RGB", (60, 20))
        small.putdata([(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(1200)])
        im.paste(small.resize((1200, 400), Image.BICUBIC), (0, 800))
    assert "photograph" in step(client, deal(client, flyer_png(noisy)), "plan", **OK).json()["detail"]


def test_no_reader_means_no_cleanup(client, monkeypatch):
    from app import permit_qr
    pid = deal(client)

    def broken(im):
        raise permit_qr.QrError("no reader")
    monkeypatch.setattr(permit_qr, "read", broken)
    assert step(client, pid, "plan", **OK).status_code == 400


# ------------------------------------------------------------------ what would leave the laptop

def test_the_request_picture_never_contains_the_marked_covered_or_protected_parts(client):
    pid = deal(client, flyer_png(lambda im: (ImageDraw.Draw(im).rectangle([300, 960, 420, 975], fill=(0, 255, 0)), ImageDraw.Draw(im).rectangle([880, 1000, 960, 1060], fill=(255, 255, 0)))))
    p = posts.get(pid)
    posts.update(pid, {"composition": p["composition"] | {"patches": [{"x": 0.24, "y": 0.79, "w": 0.12, "h": 0.03, "mode": "smooth"}]}}, p["version"])
    keep = KEEP + [{"kind": "permit", "x": 0.73, "y": 0.83, "w": 0.08, "h": 0.06}]
    assert step(client, pid, "plan", **(OK | {"protected": keep, "none": []})).status_code == 200
    look = cleanup_ai.prepare(pid)
    im = Image.open(look["look_at"])
    assert im.size == (1024, 1280) and im.info == {} and look["sent"] is False
    seen = set(im.convert("RGB").getdata())
    for pure in ((255, 0, 255), (0, 255, 0), (255, 255, 0)):
        assert not any(all(abs(a - b) < 90 for a, b in zip(px, pure)) for px in seen), pure
    x0, y0, x1, y1 = cleanup._on_request(original(pid).size, list(AREA.values()))
    assert im.crop((x0, y0, x1, y1)).getextrema() == ((127, 127),) * 3
    assert os.stat(look["look_at"]).st_mode & 0o077 == 0


def test_the_stand_in_request_carries_only_the_checked_picture(client, ai):
    pid = planned(client)
    look(client, pid)
    shown = cleanup_ai.prepare(pid)
    cleanup_ai.ask(pid, shown["picture"])
    (body,) = [b for b in ai.sent if b.get("images")]
    data = base64.b64decode(body["images"][0]["image_url"].split(",", 1)[1])
    assert hashlib.sha256(data).hexdigest() == shown["picture"] and body["prompt"] == cleanup_ai.PROMPT
    assert "Demo Tower" not in str(body)[:3000] and pid not in str({k: v for k, v in body.items() if k != "images"})


def test_nothing_is_sent_until_a_person_saw_nothing_private_on_the_exact_picture(client, ai):
    pid = planned(client)
    pic = cleanup_ai.prepare(pid)["picture"]
    assert cleanup_ai.ask(pid, pic)["code"] == "not_looked"
    for wrong in ({"confirmed": []}, {"picture": "0" * 64}, {"version": 1}):
        assert look(client, pid, **wrong).status_code >= 400
    assert look(client, pid).status_code == 200
    p = posts.get(pid)                                                # another cover changes the picture: look again
    assert "999" not in str(p["review"]["deal"])                      # the typed contact lines are not kept
    posts.update(pid, {"composition": p["composition"] | {"patches": [{"x": 0.3, "y": 0.79, "w": 0.2, "h": 0.02, "mode": "smooth"}]}}, p["version"])
    new = cleanup_ai.prepare(pid)["picture"]
    assert new != pic and cleanup_ai.ask(pid, new)["code"] == "not_looked" and not ai.calls


def test_an_unfilled_or_busier_answer_is_refused_even_when_its_colours_fit(monkeypatch):
    ramp = Image.linear_gradient("L").rotate(90).resize((1200, 1200))
    im = Image.merge("RGB", (ramp, ramp, Image.new("L", ramp.size, 90)))          # many shades are normal here, but not the flat grey
    monkeypatch.setattr(cleanup, "_original", lambda d: im.copy())
    area = [0.3, 0.4, 0.4, 0.08]
    box = cleanup._on_request(im.size, area)
    size = (box[2] - box[0], box[3] - box[1])

    def back(new):
        out = Image.new("RGB", cleanup.SIZE)
        out.paste(new.resize(size), box[:2])
        return answer(out)
    good = im.crop(cleanup._px(area, im.size))
    cleanup.area_pixels({}, {"area": area}, back(good))
    part = good.copy()
    part.paste(cleanup.HIDDEN, (0, 0, part.width // 4, part.height))
    with pytest.raises(CreativeError, match="empty"):
        cleanup.area_pixels({}, {"area": area}, back(part))
    busy = good.copy()
    for x in range(0, busy.width, 24):
        ImageDraw.Draw(busy).rectangle([x, 0, x + 11, busy.height], fill=(100, 100, 90) if (x // 24) % 2 else (165, 165, 90))
    with pytest.raises(CreativeError, match="added"):
        cleanup.area_pixels({}, {"area": area}, back(busy))


def test_a_code_or_a_small_figure_in_the_answer_is_refused(client):
    pid = planned(client)
    d = posts.get(pid)["review"]["deal"]
    plan, im = cleanup.plan_of(d), original(pid)
    good = im.crop(cleanup._px([0.38, 0.9133, 0.34, 0.08], im.size))
    box = cleanup._on_request(im.size, plan["area"])

    def back(edit):
        new = good.copy()
        edit(new)
        out = Image.new("RGB", cleanup.SIZE)
        out.paste(new.resize((box[2] - box[0], box[3] - box[1])), box[:2])
        return answer(out)
    cleanup.area_pixels(d, plan, back(lambda n: None))
    with pytest.raises(CreativeError, match="added"):
        cleanup.area_pixels(d, plan, back(lambda n: ImageDraw.Draw(n).rectangle([60, 30, 84, 48], fill=(255, 255, 255))))
    code = qr_reader.code("https://wa.me/1", px=3, border=3)
    with pytest.raises(CreativeError):
        cleanup.area_pixels(d, plan, back(lambda n: n.paste(code, (40, 2))))


def test_an_unseen_or_changed_picture_sends_nothing(client, ai):
    pid = planned(client)
    assert cleanup_ai.ask(pid, "0" * 64)["code"] == "changed" and not ai.calls


def test_live_clean_up_is_refused(client, monkeypatch):
    pid = planned(client)
    db.set_settings({"openai_enabled": True})
    r = cleanup_ai.ask(pid, cleanup_ai.prepare(pid)["picture"], transport=httpx.HTTPTransport())
    assert r["code"] == "not_approved" and not r["sent"]


def test_without_private_storage_nothing_is_prepared_or_sent(client, ai, monkeypatch):
    pid = planned(client)
    look(client, pid)

    def no(*a, **k):
        raise ai_budget.BudgetRefused("not_private", "This folder is not private.")
    monkeypatch.setattr(flyer_openai, "private_write", no)
    with pytest.raises(ai_budget.BudgetRefused):
        cleanup_ai.prepare(pid)
    p = posts.get(pid)
    pic = hashlib.sha256(cleanup.request_picture(p, p["review"]["deal"], cleanup.plan_of(p["review"]["deal"]))).hexdigest()
    assert not cleanup_ai.ask(pid, pic)["ok"] and not ai.calls


# ------------------------------------------------------------------ what comes back

def test_only_the_marked_area_changes_and_every_other_pixel_is_the_original(client, ai):
    pid = cleaned(client, ai)
    assert accept(client, pid).status_code == 200
    p = posts.get(pid)
    im = original(pid)
    out = developer.apply_patches(im, p["composition"]["patches"])
    x0, y0, x1, y1 = cleanup._px(list(AREA.values()), im.size)
    diff = ImageChops.difference(im, out)
    box = diff.getbbox()
    assert box[0] >= x0 and box[1] >= y0 and box[2] <= x1 and box[3] <= y1
    assert (255, 0, 255) not in set(out.getdata())                    # the agent's details are gone
    assert "cleanup" not in p["review"]["deal"] and p["status"] == "draft"


@pytest.mark.parametrize("wrong", [{"confirmed": []}, {"confirmed": ["same"]}, {"sha256": "0" * 64}, {"version": 1}])
def test_a_person_must_compare_exactly_this_result(client, ai, wrong):
    pid = cleaned(client, ai)
    before = posts.get(pid)
    assert accept(client, pid, **wrong).status_code >= 400 and posts.get(pid) == before


def answer(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def test_unsuitable_answers_are_not_used(client):
    pid = planned(client)
    p = posts.get(pid)
    d = p["review"]["deal"]
    plan = cleanup.plan_of(d)
    sent = Image.open(io.BytesIO(cleanup.request_picture(p, d, plan))).convert("RGB")
    box = cleanup._on_request(original(pid).size, plan["area"])
    white, words, partly = sent.copy(), sent.copy(), sent.copy()
    partly.paste((85, 77, 60), (box[0], box[1], box[2], box[3] - (box[3] - box[1]) // 5))        # one fifth still unfilled
    white.paste((255, 255, 255), box)
    dr = ImageDraw.Draw(words)
    dr.rectangle(box, fill=(85, 77, 60))
    for x in range(box[0], box[2], 14):
        dr.rectangle([x, box[1], x + 6, box[3]], fill=(255, 255, 255) if (x // 14) % 2 else (0, 0, 0))
    for bad in (sent, white, words, partly, sent.resize((512, 640))):
        with pytest.raises(CreativeError):
            cleanup.area_pixels(d, plan, answer(bad))
    with pytest.raises(CreativeError):
        cleanup.area_pixels(d, plan, b"not a picture")


def test_a_stand_in_result_never_reaches_a_customer(client, ai):
    pid = cleaned(client, ai)
    accept(client, pid)
    settle(client, pid)
    nothing_gets_out(client, pid)
    assert press(client, pid).status_code >= 400


def genuine(pid):
    """Test only: treat the accepted area as if it were not a stand-in, to reach the remaining rules."""
    (a,) = db.query("SELECT * FROM assets WHERE kind='clean_patch'")
    db.update("assets", "id", a["id"], {"meta": a["meta"] | {"stand_in": False}})
    return a["id"]


def test_the_whole_advert_is_still_checked_and_the_area_belongs_to_one_place_on_one_flyer(client, ai):
    pid = cleaned(client, ai)
    accept(client, pid)
    aid = genuine(pid)
    settle(client, pid)
    assert press(client, pid).status_code == 200
    p = posts.get(pid)
    moved = [dict(b, x=0.1) if b.get("mode") == "clean" else b for b in p["composition"]["patches"]]
    assert creative.hold(p | {"composition": p["composition"] | {"patches": moved}})
    other = start(client, flyer_png(lambda im: im.putpixel((5, 5), (1, 2, 3))))
    q = posts.get(other)
    assert creative.hold(q | {"composition": q["composition"] | {"patches": [dict(AREA, mode="clean", asset_id=aid)]}})
    assert creative.hold(q | {"composition": q["composition"] | {"background": {"kind": "asset", "asset_id": aid}}})


# ------------------------------------------------------------------ once, and only once

def test_a_changed_caption_price_or_permit_never_asks_again(client, ai):
    pid = cleaned(client, ai)
    n = len(ai.sent)
    save(client, pid, facts={"price": "AED 9 million"})
    settle(client, pid)
    assert cleanup_ai.ask(pid, "x")["reused"] and len(ai.sent) == n
    assert client.get(f"/api/deals/{pid}/cleanup").json()["result"]
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "settled" and s["envelope"] == "pilot"
    (i,) = ledger("SELECT body FROM ai_job_items")
    assert "image_url" not in i["body"] and "base64" not in i["body"]


def test_an_unclear_answer_is_held_and_never_repeated(client, ai, monkeypatch):
    from app.providers import openai_api
    pid = planned(client)
    look(client, pid)
    pic = cleanup_ai.prepare(pid)["picture"]
    calls = []

    def drop(request):
        calls.append(request.url.path)
        raise httpx.ReadTimeout("gone", request=request)
    monkeypatch.setattr(openai_api, "TRANSPORT", httpx.MockTransport(drop))
    assert not cleanup_ai.ask(pid, pic)["ok"]
    assert not cleanup_ai.ask(pid, pic)["ok"] and len(calls) == 1
    (s,) = ledger("SELECT * FROM ai_spend")
    assert s["state"] == "unresolved" and s["reserved"] > 0


def test_a_result_that_others_could_read_or_that_changed_is_not_used(client, ai):
    pid = cleaned(client, ai)
    f = cleanup.result_file(posts.get(pid)["review"]["deal"]["cleanup"]["key"])
    os.chmod(f, 0o644)
    assert client.get(f"/api/deals/{pid}/cleanup").json()["result"] is None
    os.chmod(f, 0o600)
    f.write_bytes(f.read_bytes() + b"x")
    assert client.get(f"/api/deals/{pid}/cleanup").json()["result"] is None


def test_the_private_files_can_be_deleted(client, ai):
    pid = cleaned(client, ai)
    assert cleanup_ai.tidy(pid)["deleted"] == 3 and client.get(f"/api/deals/{pid}/cleanup").json()["result"] is None


def test_switched_off_there_is_no_clean_up(client, monkeypatch):
    pid = planned(client)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", False)
    assert client.get(f"/api/deals/{pid}/cleanup").status_code == 400 and step(client, pid, "plan", **OK).status_code == 400
    with pytest.raises(CreativeError):
        cleanup_ai.prepare(pid)
