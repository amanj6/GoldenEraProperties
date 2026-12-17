"""Upload types are judged by the file's contents, never its name or the browser's type.

All images here are made up on the spot (plain shapes); the one HEIC fixture is a 300x200
synthetic picture with a black block in the top-left corner, made with macOS `sips`.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.ocr.extract import UploadRejected, prepare_upload, sniff

FIX = Path(__file__).parent / "fixtures"


def _picture(fmt: str, size=(300, 200), **save) -> bytes:
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle([0, 0, 60, 40], fill="black")  # marks the top-left corner
    buf = io.BytesIO()
    im.save(buf, fmt, **save)
    return buf.getvalue()


def _dark_corner_is_top_left(png: bytes, size=(300, 200)) -> bool:
    im = Image.open(io.BytesIO(png)).convert("L")
    return im.size == size and im.getpixel((10, 10)) < 60 and im.getpixel((size[0] - 10, size[1] - 10)) > 200


def _add(c, d, data: bytes, name: str, ctype: str):
    return c.post(f"/api/drafts/{d['id']}/scans", files=[("file", (name, data, ctype))], json=None)


@pytest.mark.parametrize("fmt,kind", [("JPEG", "jpeg"), ("PNG", "png"), ("WEBP", "webp"), ("AVIF", "avif")])
def test_sniff_by_content(fmt, kind):
    assert sniff(_picture(fmt)[:16]) == kind


def test_sniff_heic_fixture():
    assert sniff((FIX / "synthetic_landscape.heic").read_bytes()[:16]) == "heic"


@pytest.mark.parametrize("fmt", ["AVIF", "WEBP"])
def test_avif_and_webp_become_lossless_upright_png(fmt):
    kind, out = prepare_upload(_picture(fmt, quality=95), "picture.jpeg")  # misleading name on purpose
    assert kind == "png" and out.startswith(b"\x89PNG")
    assert _dark_corner_is_top_left(out)


def test_heic_is_converted_on_the_server():
    kind, out = prepare_upload((FIX / "synthetic_landscape.heic").read_bytes(), "IMG_0001.HEIC")
    assert kind == "png" and _dark_corner_is_top_left(out)


def test_exif_orientation_is_applied_once():
    # Stored sideways (200x300) with EXIF "rotate 90 CW to view" (orientation 6), as phones do.
    im = Image.open(io.BytesIO(_picture("PNG"))).transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    im.save(buf, "WEBP", exif=exif, lossless=True)
    kind, out = prepare_upload(buf.getvalue(), "x.webp")
    assert _dark_corner_is_top_left(out)


def test_jpeg_and_png_pass_through_unchanged():
    for fmt, kind in (("JPEG", "jpeg"), ("PNG", "png")):
        data = _picture(fmt)
        assert prepare_upload(data, "a.bin") == (kind, data)


def test_broken_heic_gets_the_workaround_message():
    with pytest.raises(UploadRejected) as e:
        prepare_upload(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 200, "a.jpg")
    assert "HEIC" in str(e.value) and "JPEG" in str(e.value)


def test_unknown_content_is_refused_whatever_its_name():
    with pytest.raises(UploadRejected) as e:
        prepare_upload(b"GIF89a" + b"\x00" * 100, "photo.jpg")
    assert "accepted" in str(e.value)


@pytest.mark.parametrize("fmt,name,ctype", [
    ("AVIF", "ABCDEF.jpeg", "image/jpeg"),  # the reported case: an AVIF web image named .jpeg
    ("WEBP", "scan.png", "image/png"),
    ("PNG", "photo.jpg", "image/jpeg"),
    ("JPEG", "photo.png", "image/png"),
])
def test_photo_editor_accepts_misnamed_images(make_client, fmt, name, ctype):
    from conftest import new_draft

    c = make_client()
    d = new_draft(c)
    r = _add(c, d, _picture(fmt), name, ctype)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "image" and (j["width"], j["height"]) == (300, 200)


def test_photo_editor_accepts_heic(make_client):
    from conftest import new_draft

    c = make_client()
    d = new_draft(c)
    r = _add(c, d, (FIX / "synthetic_landscape.heic").read_bytes(), "IMG_0001.HEIC", "image/heic")
    assert r.status_code == 200, r.text
    assert (r.json()["width"], r.json()["height"]) == (300, 200)


def test_pdf_with_an_image_name_is_still_a_pdf(make_client):
    import pymupdf
    from conftest import new_draft

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Synthetic page")
    c = make_client()
    d = new_draft(c)
    r = _add(c, d, doc.tobytes(), "scan.png", "image/png")
    assert r.status_code == 200 and r.json()["kind"] == "pdf"
