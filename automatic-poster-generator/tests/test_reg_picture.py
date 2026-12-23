"""Regulatory safeguards correction: the saved picture itself is looked at for every mandatory item, on all seven deal
designs. The renderer's own notes about what it drew are never enough. Synthetic flyers and permits only."""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw, ImageFilter

from app import company, config, db, permits, posts
from app.render import deal_design as dd, developer, engine, proof
from app.render.palettes import PALETTES
from tests import qr_reader
from tests.creative_helpers import photo
from tests.test_2b_permits import OURS, exports, press, save, saved_picture, settle, start, switches_on, view

OFF_PLAN = {"off_plan": True, "location": "Dubai Marina", "project_no": "2345", "escrow_no": "AE-70412986"}
DESIGNS = ["flyer", "clean", *dd.LAYOUTS]
ITEMS = ["company", "number", "names", "project_no", "escrow_no"]           # "names": project, developer and location on one line


@pytest.fixture(autouse=True)
def _on(tmp_path, monkeypatch):
    switches_on(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CREATIVE_DESIGN", True)


def advert(client, look="flyer", palette="navy_gold", names=None, picture=True, **permit):
    pid = start(client)
    if names:
        assert save(client, pid, **names).status_code == 200
    settle(client, pid, **OFF_PLAN | permit)
    if look != "flyer":
        body = {"version": posts.get(pid)["version"], "style": "clean", "picture": {"asset_id": photo()} if picture else None}
        body |= {"design": {"layout": look, "frame": "line", "art": {"pattern": "geometric"}}, "palette": palette} if look != "clean" else {}
        r = client.post(f"/api/deals/{pid}/design", json=body)
        assert r.status_code == 200, r.text
    return pid


def drawn(pid):
    im, _ = engine.render(posts.get(pid)["composition"], db.get_settings())
    return im


def deal(pid):
    return posts.get(pid)["review"]["deal"]


def looked(im, pid):
    proof.check(im, posts.get(pid)["composition"], permits.shown(deal(pid)), db.get_settings())


def jpeg(im, q=95, size=None):
    b = io.BytesIO()
    (im.resize(size, Image.LANCZOS) if size else im).save(b, "JPEG", quality=q)
    return Image.open(io.BytesIO(b.getvalue())).convert("RGB")


LONG = {"project": "The Residences at Sample Creek Gardens Phase Two East Wing", "developer": "Sample International Property Development Company"}


# ------------------------------------------------------------------ all eight items on all seven designs

@pytest.mark.parametrize("fmt", ["png", "jpg"])
@pytest.mark.parametrize("look", DESIGNS)
def test_all_eight_items_are_on_the_saved_file(client, look, fmt):
    db.set_settings({"export_format": fmt})
    pid = advert(client, look)
    assert [k for k, *_ in permits.shown(deal(pid))] == ITEMS
    r = press(client, pid)
    assert r.status_code == 200, r.text
    im = saved_picture(pid)
    looked(im, pid)
    assert [c.text for c in qr_reader.reader(im)] == [OURS]


@pytest.mark.parametrize("look", DESIGNS)
def test_long_names_are_shown_whole(client, look):
    pid = advert(client, look, names=LONG, location="Dubai Marina", picture=look not in ("side", "framed", "panel", "story"))
    r = press(client, pid)
    if r.status_code != 200:                                                # a design without room holds; it never shortens
        assert "too many words" in r.text or "every detail" in r.text, r.text
        return
    looked(saved_picture(pid), pid)


def test_normal_compression_and_resizing_are_accepted(client):
    pid = advert(client)
    im = drawn(pid)
    for ok in (im, jpeg(im, 95), jpeg(im, 80), jpeg(im, 60), jpeg(jpeg(im, 90), 75), jpeg(im, 80, (1350, 1688)), jpeg(im, 80, (810, 1012)).resize(im.size, Image.LANCZOS)):
        looked(ok.resize(im.size, Image.LANCZOS), pid)


@pytest.mark.parametrize("palette", list(PALETTES))
def test_every_colour_passes(client, palette):
    pid = advert(client, "story", palette=palette)
    looked(jpeg(drawn(pid), 80), pid)


@pytest.mark.parametrize("fmt", ["portrait", "square", "original"])
def test_every_flyer_shape_passes(client, fmt):
    pid = advert(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"version": p["version"], "composition": p["composition"] | {"format": fmt}})
    looked(drawn(pid), pid)


# ------------------------------------------------------------------ faults that must be noticed

def rows(pid, im):
    return {r.key: r for r in proof.rows(im.size, posts.get(pid)["composition"], permits.shown(deal(pid)), db.get_settings())}


@pytest.mark.parametrize("look", DESIGNS)
@pytest.mark.parametrize("item", ITEMS)
def test_a_missing_item_is_noticed_on_every_design(client, look, item):
    pid = advert(client, look)
    im = drawn(pid)
    x0, y0, x1, y1 = rows(pid, im)[item].box
    ImageDraw.Draw(im).rectangle([x0, y0, x1, y1], fill=im.getpixel((x1 + 3, y0 + 1)))
    with pytest.raises(proof.NotShown):
        looked(im, pid)


def spot(im, box):
    x0, y0, x1, y1 = box
    w = x1 - x0
    ImageDraw.Draw(im).rectangle([x0 + w * .4, y0, x0 + w * .5, y1], fill=(200, 160, 70))


def faint(im, box):
    im.paste(Image.blend(im.crop(box), Image.new("RGB", (box[2] - box[0], box[3] - box[1]), im.getpixel((box[2] + 3, box[1] + 1))), 0.75), box[:2])


def clipped(im, box):
    x0, y0, x1, y1 = box
    ImageDraw.Draw(im).rectangle([x0, (y0 + y1) // 2, x1, y1], fill=im.getpixel((x1 + 3, y0 + 1)))


def blurred(im, box):
    im.paste(im.crop(box).filter(ImageFilter.GaussianBlur(6)), box[:2])


def moved(im, box):
    x0, y0, x1, y1 = box
    part, bg = im.crop(box), im.getpixel((x1 + 3, y0 + 1))
    ImageDraw.Draw(im).rectangle(box, fill=bg)
    im.paste(part, (x0 - 60 if x0 > 60 else x0 + 14, y0))


@pytest.mark.parametrize("fault", [spot, faint, clipped, blurred, moved])
@pytest.mark.parametrize("item", ITEMS)
@pytest.mark.parametrize("quality", [None, 80])
def test_a_covered_faint_clipped_or_blurred_item_is_noticed(client, fault, item, quality):
    pid = advert(client)
    im = drawn(pid)
    fault(im, tuple(int(v) for v in rows(pid, im)[item].box))
    with pytest.raises(proof.NotShown):
        looked(jpeg(im, quality) if quality else im, pid)


@pytest.mark.parametrize("line, wrong", [("Advert permit 7100000001", "Advert permit 7100000007"), ("Project no. 2345", "Project no. 2346"), ("Escrow account AE-70412986", "Escrow account AE-70412936"),
                                         ("Demo Tower by Sample Developers, Dubai Marina", "Demo Tower by Sample Developers, Dubai Harbor")])
def test_a_wrong_character_is_noticed(client, monkeypatch, line, wrong):
    pid = advert(client)
    real = engine.text_box
    monkeypatch.setattr(engine, "text_box", lambda ctx, text, *a, **k: real(ctx, wrong if text == line else text, *a, **k))
    im = drawn(pid)
    for v in (im, jpeg(im, 80)):
        with pytest.raises(proof.NotShown):
            looked(v, pid)


@pytest.mark.parametrize("drop", ["Advert permit", "Demo Tower by", "Project no.", "Escrow account", company.LEGAL_NAME])
@pytest.mark.parametrize("look", DESIGNS)
def test_the_renderers_own_notes_are_never_enough(client, monkeypatch, look, drop):
    """The words are reported as drawn, but the pixels are not there: nothing is saved."""
    pid = advert(client, look)
    v = view(client, pid)
    real = engine.text_box

    def silent(ctx, text, *a, **k):
        if str(text).startswith(drop):
            ctx.drawn_texts.append(str(text))
            return a[1][1]
        return real(ctx, text, *a, **k)
    monkeypatch.setattr(engine, "text_box", silent)
    before = exports()
    assert view(client, pid)["problems"]
    assert press(client, pid, v).status_code >= 400
    assert exports() == before and posts.get(pid)["status"] == "draft"


def test_letters_our_fonts_cannot_draw_are_held(client):
    pid = advert(client, names={"project": "برج دبي", "developer": "Sample Developers"})
    assert press(client, pid).status_code >= 400
    assert "cannot show" in " ".join(view(client, pid)["problems"])


@pytest.mark.parametrize("gone", ["number", "location", "project_no", "escrow_no"])
def test_a_permit_with_an_empty_item_is_held(client, gone):
    pid = advert(client)
    db.execute(f"UPDATE permits SET {gone}=''")
    p = posts.get(pid)
    db.update("posts", "id", pid, {"composition": permits.composed(p["composition"], deal(pid))})
    assert (posts.clearance_hold(posts.get(pid)) or {}).get("code") == "permit"
    assert press(client, pid).status_code >= 400


# ------------------------------------------------------------------ the company identity

def test_an_editable_brand_setting_cannot_change_the_company_name(client):
    assert company.LEGAL_NAME == "GOLDEN ERA PROPERTIES LLC"
    client.put("/api/settings", json={"wordmark_1": "OTHER", "wordmark_2": "BROKERS", "company_name": "Other Brokers"})
    pid = advert(client)
    assert press(client, pid).status_code == 200
    looked(saved_picture(pid), pid)


@pytest.mark.parametrize("change", [{"logo_mode": "none"}, {"logo_mode": "overlay", "show_wordmark": False}])
def test_a_design_cannot_leave_the_company_header_out(client, change):
    pid = advert(client)
    p = posts.get(pid)
    client.put(f"/api/posts/{pid}", json={"version": p["version"], "composition": p["composition"] | change})
    assert posts.get(pid)["composition"]["logo_mode"] == "bar"
    db.update("posts", "id", pid, {"composition": posts.get(pid)["composition"] | change})        # written past the app's own route
    assert (posts.clearance_hold(posts.get(pid)) or {}).get("code") == "permit"
    assert press(client, pid).status_code >= 400
    assert developer.flyer_comp("x")["logo_mode"] == "bar"


def test_the_smaller_copy_is_looked_at_as_well(client, monkeypatch):
    pid = advert(client)
    im = drawn(pid)
    looked(im, pid)
    monkeypatch.setattr(proof.permit_qr, "small_copy", lambda im: Image.new("RGB", (540, 675), (255, 255, 255)))
    with pytest.raises(proof.NotShown):
        looked(im, pid)


def test_a_line_that_is_a_little_faint_everywhere_is_noticed(client, monkeypatch):
    """Each letter alone is still within its limit; the line as a whole is not."""
    row = proof.Row("number", [("Advert permit 7100000001", 10, 10)], ("sans", 30), (0, 0, 0), (255, 255, 255), (10, 10, 420, 50))
    im = Image.new("RGB", (500, 70), "white")
    ImageDraw.Draw(im).text((10, 10), "Advert permit 7100000001", font=engine.font("sans", 30), fill=(51, 51, 51))
    letter, line = proof._differs(row, im)
    assert letter < proof.LETTER and line > proof.LINE
    monkeypatch.setattr(proof, "rows", lambda *a: [row])
    with pytest.raises(proof.NotShown):
        proof.check(im, {}, [], {})


def test_words_without_room_are_refused_not_cut():
    with pytest.raises(proof.NotShown, match="too many words"):
        proof._row("names", "A very long project name " * 4, ("sans", 24, 10, 10, 300, 40), (0, 0, 0), (255, 255, 255))
