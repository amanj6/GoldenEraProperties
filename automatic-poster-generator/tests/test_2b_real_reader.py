"""Milestone 2B with the real QR reader package (zxing-cpp, see requirements-qr.txt). Nothing here answers for the reader:
every code is a synthetic one, really drawn, and every answer comes from the package. Skipped where it is not installed."""
from __future__ import annotations

import importlib.metadata
import io
import re

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from app import config, permit_qr, permits, posts, storage
from tests import qr_reader
from tests import test_2b_permits as t
from tests.helpers import azizi_style_flyer, flyer

zxingcpp = pytest.importorskip("zxingcpp", reason="the QR reader package is not installed (requirements-qr.txt)")
OURS, OTHER, AGENT = t.OURS, t.OTHER_CODE, t.AGENT
LONG = "https://permit.example.test/advert?id=" + "7" * 90
demo = t.demo


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    t.switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(permit_qr, "READER", None)                  # the real package, never the stand-in


def art() -> Image.Image:
    return Image.open(io.BytesIO(flyer(1080, 1))).convert("RGB").resize((1080, 1350))


def advert(*items) -> Image.Image:
    im = art()
    for code, at in items:
        im.paste(code, at)
    return im


def patterned(text) -> Image.Image:
    """A code under a fine check pattern, as in busy artwork: readable only in the smaller copy, where the pattern blurs away."""
    m = qr_reader.code(text, px=3).convert("L")
    p = Image.new("L", m.size)
    p.putdata([90 * ((x + y) % 2) for y in range(m.height) for x in range(m.width)])
    return ImageChops.difference(m, p).convert("RGB")


def faint(text) -> Image.Image:
    """Very light grey on white: readable in full size, lost in the smaller compressed copy."""
    return qr_reader.code(text, px=6).point(lambda v: 225 + v * 30 // 255)


def texts(im):
    return [c.text for c in permit_qr.read(im)]


def both(im):
    return texts(im), texts(permit_qr.small_copy(im))


def test_the_pinned_version_is_the_one_in_use():
    pinned = re.search(r"^zxing-cpp==(\S+)", (config.APP_ROOT / "requirements-qr.txt").read_text(), re.M)[1]
    assert importlib.metadata.version("zxing-cpp") == pinned and permit_qr.READER is None


# ------------------------------------------------------------------ cutting out the issued code

@pytest.mark.parametrize("px", [2, 3, 5, 8, 13])
@pytest.mark.parametrize("text", [OURS, permit_qr.SAMPLE_TEXT, LONG])
def test_the_issued_code_is_found_and_cut_out_exactly(text, px):
    im, bare = qr_reader.code(text, px=px), qr_reader.code(text, px=px, border=0)
    found = permit_qr.read(im)
    edge = 4 * px
    assert [(c.text, c.box, c.straight) for c in found] == [(text, (edge, edge, im.width - edge, im.height - edge), True)]
    got = permit_qr.issued(im)
    assert got["text"] == text and got["modules"] == bare.width // px
    assert got["code"].size == bare.size and got["code"].tobytes() == bare.tobytes()            # nothing added, lost or redrawn


@pytest.mark.parametrize("border", [0, 1, 4])
@pytest.mark.parametrize("text", [OURS, LONG])
def test_our_card_restores_the_clear_margin_and_whole_squares(text, border):
    got = permit_qr.issued(qr_reader.code(text, px=7, border=border))
    side, n = got["side"], got["modules"]
    assert permit_qr.MIN_SIDE <= side <= permit_qr.MAX_SIDE and side % n == 0
    card = permit_qr.card(got["code"], side, n)
    margin = 4 * side // n
    assert card.size == (side + 2 * margin,) * 2
    dark = ImageChops.invert(card.convert("L")).point(lambda v: 255 if v > 60 else 0).getbbox()
    assert dark == (margin, margin, margin + side, margin + side)                               # white all round, code in full
    assert both(advert((card, (700, 900)))) == ([text], [text])


@pytest.mark.parametrize("quality", [90, 50, 20])
def test_a_compressed_screenshot_of_the_code_is_accepted(quality):
    b = io.BytesIO()
    qr_reader.code(OURS).save(b, "JPEG", quality=quality)
    assert permit_qr.issued(Image.open(b))["text"] == OURS


def _damaged():
    im = qr_reader.code(OURS)
    ImageDraw.Draw(im).rectangle([130, 130, 260, 260], fill="white")
    return im


@pytest.mark.parametrize("make, why", [
    (lambda: Image.new("RGB", (400, 400), "white"), permit_qr.NO_CODE),
    (_damaged, permit_qr.NO_CODE),
    (lambda: qr_reader.code(OURS).filter(ImageFilter.GaussianBlur(7)), permit_qr.NO_CODE),
    (lambda: qr_reader.code(OURS).rotate(4, expand=True, fillcolor="white", resample=Image.BICUBIC), permit_qr.TILTED),
    (lambda: qr_reader.code(OURS).rotate(30, expand=True, fillcolor="white", resample=Image.BICUBIC), permit_qr.TILTED),
    (lambda: qr_reader.code(OURS).rotate(90, expand=True), permit_qr.TILTED),
    (lambda: qr_reader.code(OURS).rotate(180), permit_qr.TILTED),
    (lambda: advert((qr_reader.code(OURS), (50, 50)), (qr_reader.code(OTHER), (600, 600))), permit_qr.SEVERAL),
    (lambda: advert((qr_reader.code(OURS), (50, 50)), (qr_reader.code(OURS), (600, 600))), permit_qr.SEVERAL)])
def test_an_unusable_picture_of_the_code_is_refused(make, why):
    with pytest.raises(permit_qr.QrError) as e:
        permit_qr.issued(make())
    assert str(e.value) == why


def test_a_code_too_blurred_for_an_advert_is_refused():
    im = qr_reader.code(OURS).filter(ImageFilter.GaussianBlur(4))
    assert texts(im) == [OURS]                                       # readable once, alone and large, but not safely on an advert
    with pytest.raises(permit_qr.QrError, match="too small or blurred"):
        permit_qr.issued(im)


# ------------------------------------------------------------------ what the real reader reports

def test_identical_codes_are_reported_separately():
    im = advert((qr_reader.code(OURS, px=6), (60, 60)), (qr_reader.code(OURS, px=6), (760, 60)), (qr_reader.code(OURS, px=4), (400, 900)))
    for picture in (im, permit_qr.small_copy(im)):
        found = permit_qr.read(picture)
        assert [c.text for c in found] == [OURS] * 3 and len({c.box for c in found}) == 3


@pytest.mark.parametrize("name", ["MicroQRCode", "DataMatrix", "Aztec"])
def test_related_square_codes_count_too(name):
    code = zxingcpp.create_barcode("12345", getattr(zxingcpp.BarcodeFormat, name)).to_image(scale=8)
    im = advert((Image.fromarray(code).convert("RGB") if not isinstance(code, Image.Image) else code.convert("RGB"), (500, 500)))
    assert texts(im) == ["12345"]
    with pytest.raises(permit_qr.QrError, match="another QR code"):
        permit_qr.check(im, None)


def card():
    got = permit_qr.issued(qr_reader.code(OURS))
    return permit_qr.card(got["code"], got["side"], got["modules"])


CASES = {
    "right": (lambda: advert((card(), (780, 1000))), ([OURS], [OURS]), True, False),
    "none": (art, ([], []), False, True),
    "twice": (lambda: advert((card(), (780, 1000)), (card(), (100, 100))), ([OURS] * 2, [OURS] * 2), False, False),
    "twice, one small": (lambda: advert((card(), (780, 1000)), (qr_reader.code(OURS, px=3), (100, 100))), ([OURS] * 2, [OURS] * 2), False, False),
    "another as well": (lambda: advert((card(), (780, 1000)), (qr_reader.code(AGENT, px=5), (100, 100))), ([OURS, AGENT], [OURS, AGENT]), False, False),
    "only another": (lambda: advert((qr_reader.code(OTHER, px=6), (100, 100))), ([OTHER], [OTHER]), False, False),
    "only another, turned": (lambda: advert((qr_reader.code(AGENT, px=6).rotate(30, expand=True, fillcolor="white"), (100, 100))), ([AGENT], [AGENT]), False, False),
    "only another, light on dark": (lambda: advert((ImageChops.invert(qr_reader.code(AGENT, px=6)), (100, 100))), ([AGENT], [AGENT]), False, False),
    "another, small copy only": (lambda: advert((card(), (780, 1000)), (patterned(AGENT), (100, 100))), ([OURS], [OURS, AGENT]), False, False),
    "only another, small copy only": (lambda: advert((patterned(AGENT), (500, 400))), ([], [AGENT]), False, False),
    "twice, small copy only": (lambda: advert((card(), (780, 1000)), (patterned(OURS), (100, 100))), ([OURS], [OURS] * 2), False, False),
    "right, but full size only": (lambda: advert((faint(OURS), (700, 600))), ([OURS], []), False, False),
    "right, but small copy only": (lambda: advert((patterned(OURS), (500, 400))), ([], [OURS]), False, False),
    "twice, full size only": (lambda: advert((card(), (780, 1000)), (faint(OURS), (100, 100))), ([OURS] * 2, [OURS]), False, False),
    "damaged": (lambda: advert((_damaged(), (500, 400))), ([], []), False, True)}


@pytest.mark.parametrize("name", CASES)
def test_the_finished_advert_rule_with_really_drawn_codes(name):
    make, seen, with_permit, exempt = CASES[name]
    im = make()
    assert tuple(sorted(x) for x in both(im)) == tuple(sorted(x) for x in seen)                   # what the real reader finds
    for want, ok in ((permit_qr.digest(OURS), with_permit), (None, exempt)):
        if ok:
            permit_qr.check(im, want)
        else:
            with pytest.raises(permit_qr.QrError):
                permit_qr.check(im, want)


def test_an_error_inside_the_real_reader_is_never_taken_as_no_code(monkeypatch):
    real = zxingcpp.read_barcodes
    monkeypatch.setattr(zxingcpp, "read_barcodes", lambda im: real(im, formats="no such format"))      # the package itself refuses
    for want in (None, permit_qr.digest(OURS)):
        with pytest.raises(permit_qr.QrError, match="could not be checked"):
            permit_qr.check(art(), want)


# ------------------------------------------------------------------ whole adverts, from upload to the saved file

def on_flyer(text, at=(760, 640), px=7):
    im = Image.open(io.BytesIO(flyer(1080, 1))).convert("RGB")
    im.paste(qr_reader.code(text, px=px), at)
    return qr_reader.png(im)


def shape(client, pid, look):
    if look.startswith("clean"):
        pic = {"picture": {"x": 0.0, "y": 0.0, "w": 1.0, "h": 0.6}} if look == "clean with picture" else {}
        r = client.post(f"/api/deals/{pid}/design", json={"version": posts.get(pid)["version"], "style": "clean"} | pic)
    elif look == "covered":
        comp = posts.get(pid)["composition"] | {"patches": [{"x": 0.68, "y": 0.57, "w": 0.31, "h": 0.31, "mode": "solid"}]}
        r = client.put(f"/api/posts/{pid}", json={"composition": comp, "version": posts.get(pid)["version"]})
    else:
        return
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("ext", ["png", "jpg"])
@pytest.mark.parametrize("look", ["flyer", "text flyer", "covered", "clean", "clean with picture"])
def test_an_approved_advert_carries_exactly_our_code(client, look, ext):
    assert client.put("/api/settings", json={"export_format": ext}).status_code == 200
    pid = t.start(client, on_flyer(AGENT) if look == "covered" else azizi_style_flyer() if look == "text flyer" else None)
    t.settle(client, pid, promotion=True)
    shape(client, pid, look)
    v = t.view(client, pid)
    assert not v["problems"], v["problems"]
    r = t.press(client, pid, v)
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    assert posts.get(pid)["export_file"].endswith(ext)
    im = t.saved_picture(pid)
    assert both(im) == ([OURS], [OURS])
    code = permit_qr.read(im)[0]
    strip = storage.load_asset_image(posts.get(pid)["composition"]["permit"]["asset_id"])
    side = posts.get(pid)["composition"]["permit"]["side"]
    assert code.straight and all(abs(d - side) <= 1 for d in (code.box[2] - code.box[0], code.box[3] - code.box[1])) and strip.size == (264, 264)
    for width in (720, 540):                                          # as passed on by phone
        b = io.BytesIO()
        im.resize((width, round(im.height * width / im.width)), Image.LANCZOS).save(b, "JPEG", quality=70)
        assert texts(Image.open(b)) == [OURS]


@pytest.mark.parametrize("look", ["flyer", "clean"])
def test_an_exempt_advert_is_approved_without_any_code(client, look):
    pid = t.decided(client, "exempt")
    shape(client, pid, look)
    if look == "clean":                                               # the confirmation is for these exact words and this design
        t.decide(client, pid, **t.exempt(client))
    r = t.press(client, pid)
    assert r.status_code == 200, r.text
    assert both(t.saved_picture(pid)) == ([], [])


@pytest.mark.parametrize("choice, text, words", [("qr", OURS, "more than once"), ("qr", AGENT, "another QR code"), ("qr", OTHER, "another QR code"),
                                                 ("exempt", OURS, "another QR code"), ("exempt", AGENT, "another QR code")])
def test_a_flyer_with_a_code_too_many_is_refused(client, choice, text, words):
    pid = t.decided(client, choice, on_flyer(text))
    t.refused(client, pid, words)
    t.nothing_gets_out(client, pid)


@pytest.mark.parametrize("text", [OURS, OTHER])
def test_the_clean_design_leaves_the_flyers_code_behind(client, text):
    pid = t.decided(client, "qr", on_flyer(text))
    shape(client, pid, "clean")
    assert t.press(client, pid).status_code == 200 and both(t.saved_picture(pid)) == ([OURS], [OURS])


def test_uploading_the_code_is_checked_by_the_real_reader(client):
    assert t.upload(client, "code", t.code_file()).status_code == 200
    for bad in (_damaged(), qr_reader.code(OURS).rotate(8, expand=True, fillcolor="white"), qr_reader.code(AGENT), flyer_picture()):
        assert t.upload(client, "code", qr_reader.png(bad)).status_code == 400


def flyer_picture():
    return Image.open(io.BytesIO(azizi_style_flyer())).convert("RGB")


@pytest.mark.parametrize("look", ["flyer", "clean"])
def test_a_sample_stays_unapprovable_with_the_real_reader(client, demo, look):
    assert t.upload(client, "code", t.code_file(OURS)).status_code == 400
    pid = t.start(client)
    t.settle(client, pid, text=permit_qr.SAMPLE_TEXT)
    shape(client, pid, look)
    v = t.view(client, pid)
    assert not v["problems"] and v["permit"]["hold"]["code"] == "permit_sample"             # the code itself reads well
    r = t.press(client, pid, v)
    assert r.status_code == 400 and r.json()["detail"] == permits.SAMPLE and t.exports() == []
    t.nothing_gets_out(client, pid)
