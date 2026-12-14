"""Photo editor: edges, perspective correction, gentle enhancement, read, retry and clean-up.
Synthetic photos only (generated here)."""
import io

import numpy as np
import pytest
from conftest import new_draft
from PIL import Image, ImageDraw, ImageFilter
from test_ocr import _font, synthetic_id_card

from app.ocr import hold, scan
from app.ocr.extract import ocr_available

TRUE_CORNERS = [(260, 180), (1460, 240), (1420, 1060), (220, 1000)]


def phone_photo(card: bytes | None = None, shadow=True) -> bytes:
    """A document photographed at an angle on a dark desk, with uneven light."""
    import cv2

    doc = Image.open(io.BytesIO(card or synthetic_id_card())).convert("RGB")
    w, h = doc.size
    canvas = (1700, 1250)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32(TRUE_CORNERS)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(np.asarray(doc), m, canvas, borderValue=(55, 50, 45))
    img = Image.fromarray(warped)
    if shadow:
        grad = np.linspace(1.0, 0.55, canvas[0], dtype=np.float32)[None, :, None]
        img = Image.fromarray(np.clip(np.asarray(img).astype(np.float32) * grad, 0, 255).astype(np.uint8))
    img = img.filter(ImageFilter.GaussianBlur(1.0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def test_edges_are_suggested_close_to_the_real_corners():
    img = scan.load(phone_photo(), 40_000_000)
    corners, found = scan.suggest_corners(img)
    assert found
    for (x, y), (tx, ty) in zip(corners, TRUE_CORNERS):
        assert abs(x * img.width - tx) < 40 and abs(y * img.height - ty) < 40


def test_no_document_edges_means_whole_photo():
    img = Image.new("RGB", (800, 600), (200, 200, 200))
    corners, found = scan.suggest_corners(img)
    assert not found and corners == scan.FULL


def test_straighten_rotate_and_bad_corners():
    img = scan.load(phone_photo(), 40_000_000)
    corners, _ = scan.suggest_corners(img)
    flat = scan.straighten(img, corners)
    assert 1.4 < flat.width / flat.height < 1.75  # the card's 1400x880 shape comes back
    turned = scan.straighten(img, corners, rotate=90)
    assert turned.width < turned.height
    with pytest.raises(scan.ScanError):
        scan.straighten(img, [[0.1, 0.1], [0.11, 0.1], [0.11, 0.11], [0.1, 0.11]])
    with pytest.raises(scan.ScanError):
        scan.straighten(img, [[0, 0], [2, 0], [1, 1], [0, 1]])
    with pytest.raises(scan.ScanError):
        scan.straighten(img, corners, rotate=45)


def test_gentle_enhancement_keeps_faint_marks():
    """Faint grey digits and punctuation on a shadowed page must survive: never pure black/white."""
    img = Image.new("RGB", (1200, 400), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 60), "Rent: 85,000.50; Deposit 4,250.", fill=(175, 175, 175), font=_font(48))
    d.text((40, 220), "Plot 0012-345", fill=(30, 30, 30), font=_font(48))
    grad = np.linspace(1.0, 0.6, 1200, dtype=np.float32)[None, :, None]
    img = Image.fromarray((np.asarray(img).astype(np.float32) * grad).astype(np.uint8))
    out = scan.enhance_gentle(img)
    arr = np.asarray(out)
    assert out.mode == "L"
    assert len(np.unique(arr)) > 20  # not binarised
    faint = arr[60:120, 40:1100]
    paper = arr[300:380, 40:1100]
    # The faint row still differs clearly from the paper, and the shadow is mostly gone.
    assert paper.mean() - faint.min() > 60
    assert abs(arr[300:380, 40:200].mean() - arr[300:380, 1000:1150].mean()) < 25
    if ocr_available():
        import pytesseract

        text = pytesseract.image_to_string(out)
        assert "85,000.50" in text and "4,250" in text


def _add(c, d, data: bytes, name="photo.jpg", ctype="image/jpeg"):
    return c.post(f"/api/drafts/{d['id']}/scans", files=[("file", (name, data, ctype))], json=None)


@pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")
def test_photo_edit_read_retry_and_delete(make_client, app_env):
    c = make_client()
    d = new_draft(c)
    r = _add(c, d, phone_photo())
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["kind"] == "image" and up["edges_found"] and up["preview"]
    hid = up["hold_id"]
    edit = {"corners": up["corners"], "rotate": 0, "tilt": 0, "enhance": "gentle"}
    pv = c.post(f"/api/drafts/{d['id']}/scans/{hid}/preview", json=edit)
    assert pv.status_code == 200 and pv.json()["width"] > pv.json()["height"]

    body = {"doc_type": "emirates_id", "role": "tenant", "language": "en", "edit": edit}
    rd = c.post(f"/api/drafts/{d['id']}/scans/{hid}/read", json=body)
    assert rd.status_code == 200, rd.text
    res = rd.json()["result"]
    assert res["status"] == "done" and res["note"] == "edited photo (enhanced)"
    sugg = rd.json()["draft"]["data"]["suggestions"]
    vals = {s["field"]: s["value"] for s in sugg}
    assert vals.get("tenant_eid") == "784-1990-0000002-2"
    assert all(s["field"].startswith("tenant_") for s in sugg if s["value"])

    # Retry with the original photo: the first read's open suggestions are replaced, not doubled.
    body2 = {**body, "edit": None, "retry_of": res["id"]}
    rd2 = c.post(f"/api/drafts/{d['id']}/scans/{hid}/read", json=body2)
    assert rd2.status_code == 200, rd2.text
    data2 = rd2.json()["draft"]["data"]
    assert rd2.json()["result"]["note"] == "original photo"
    assert not [s for s in data2["suggestions"] if s["upload_id"] == res["id"]]
    assert [u["id"] for u in data2["uploads"]] == [rd2.json()["result"]["id"]]

    # Another draft or another account can't use the held original.
    d2 = new_draft(c)
    assert c.post(f"/api/drafts/{d2['id']}/scans/{hid}/read", json=body).status_code == 410
    other = make_client("other@example.test")
    assert other.post(f"/api/drafts/{d['id']}/scans/{hid}/read", json=body).status_code == 404

    # Done: the original is deleted at once, and nothing is left in the temp folder.
    assert c.delete(f"/api/drafts/{d['id']}/scans/{hid}").status_code == 200
    assert c.post(f"/api/drafts/{d['id']}/scans/{hid}/read", json=body).status_code == 410
    assert not list((app_env / "data" / "tmp").glob("hold-*"))
    assert not list((app_env / "data" / "tmp").glob("up-*"))


def test_held_files_expire_and_pdfs_skip_the_editor(make_client, app_env):
    from test_ocr import synthetic_contract_pdf

    c = make_client()
    d = new_draft(c)
    r = _add(c, d, synthetic_contract_pdf(), "old.pdf", "application/pdf")
    assert r.status_code == 200 and r.json()["kind"] == "pdf" and "preview" not in r.json()
    assert hold.sweep(0) == 2  # data + meta
    body = {"doc_type": "tenancy_contract", "language": "en"}
    assert c.post(f"/api/drafts/{d['id']}/scans/{r.json()['hold_id']}/read", json=body).status_code == 410


def test_heic_and_unsupported_files_get_clear_messages(make_client):
    c = make_client()
    d = new_draft(c)
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 200
    r = _add(c, d, heic, "IMG_0001.jpg", "image/jpeg")  # renamed: caught by its content
    assert r.status_code == 422 and "HEIC" in r.json()["detail"] and "JPEG" in r.json()["detail"]
    r = _add(c, d, b"GIF89a" + b"\x00" * 100, "x.gif", "image/gif")
    assert r.status_code == 422 and "PDF" in r.json()["detail"]


@pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")
def test_enhancement_is_off_unless_asked_for(make_client, app_env):
    """An edit that doesn't say otherwise is straightened only: gentle enhancement is opt-in."""
    c = make_client()
    d = new_draft(c)
    up = _add(c, d, phone_photo()).json()
    edit = {"corners": up["corners"], "rotate": 0, "tilt": 0}  # no "enhance" given
    body = {"doc_type": "emirates_id", "role": "tenant", "language": "en", "edit": edit}
    rd = c.post(f"/api/drafts/{d['id']}/scans/{up['hold_id']}/read", json=body)
    assert rd.status_code == 200, rd.text
    assert rd.json()["result"]["note"] == "edited photo"
