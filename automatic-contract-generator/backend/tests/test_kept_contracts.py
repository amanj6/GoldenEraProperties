"""Uploaded old contracts kept unchanged, renewed on a copy (synthetic files only)."""
import hashlib
import io
import os
import stat

import pymupdf
import pytest
from PIL import Image

from old_contract import old_contract_pdf


@pytest.fixture(scope="module")
def old_pdf():
    return old_contract_pdf()


def _upload(c, files):
    return c.post("/api/contracts/upload", files=[("files", f) for f in files])


def test_upload_keeps_original_and_reads_values(make_client, old_pdf, app_env):
    c = make_client()
    r = _upload(c, [("old.pdf", old_pdf, "application/pdf")])
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["kind"] == "uploaded" and rec["pages"] == 4 and rec["status"] == "ready"
    assert rec["data"]["values"]["annual_rent"]["value"] == 8500000
    assert "0907" in rec["title"]
    # Kept exactly as uploaded, owner-only, not cached.
    f = c.get(f"/api/contracts/{rec['id']}/files/original-1.pdf")
    assert f.status_code == 200 and f.content == old_pdf and f.headers["cache-control"] == "no-store"
    assert c.get(f"/api/contracts/{rec['id']}/files/source-1.png").headers["content-type"] == "image/png"
    other = make_client("other@example.test")
    assert other.get(f"/api/contracts/{rec['id']}/files/original-1.pdf").status_code == 404
    assert other.get(f"/api/contracts/{rec['id']}").status_code == 404
    if os.name != "nt":
        from app import contract_files

        d = contract_files.folder(rec["id"])
        assert stat.S_IMODE(d.stat().st_mode) == 0o700
        assert stat.S_IMODE((d / "original-1.pdf").stat().st_mode) == 0o600


def test_limits_and_types(make_client, monkeypatch):
    from app import config

    c = make_client()
    monkeypatch.setenv("MAX_CONTRACT_PAGES", "2")
    config.reload_settings()
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page().insert_text((50, 50), "Synthetic page", fontsize=11)
    r = _upload(c, [("long.pdf", doc.tobytes(), "application/pdf")])
    assert r.status_code == 422 and "at most 2" in r.json()["detail"]
    r = _upload(c, [("a.pdf", doc.tobytes(), "application/pdf"), ("b.pdf", doc.tobytes(), "application/pdf")])
    assert r.status_code == 422
    assert c.get("/api/contracts").json() == []  # nothing half-kept
    from app import contract_files

    assert not any(contract_files.root().iterdir())


def test_photos_become_pages_in_order(make_client):
    c = make_client()
    pics = []
    for colour in ((250, 250, 250), (200, 200, 200)):
        buf = io.BytesIO()
        Image.new("RGB", (600, 800), colour).save(buf, "JPEG")
        pics.append((f"p{len(pics)}.jpg", buf.getvalue(), "image/jpeg"))
    r = _upload(c, pics)
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["pages"] == 2 and rec["status"] == "needs_checking" and rec["data"]["scan_pages"] == [1, 2]
    assert len(rec["data"]["files"]) == 2


def test_renew_upload_end_to_end(make_client, old_pdf):
    c = make_client()
    rec = _upload(c, [("old.pdf", old_pdf, "application/pdf")]).json()
    r = c.post(f"/api/contracts/{rec['id']}/renew")
    assert r.status_code == 200, r.text
    ren = r.json()
    rows = ren["data"]["rows"]
    assert rows["start_date"]["new"] == "2028-02-01" and rows["end_date"]["new"] == "2029-01-31"
    assert rows["annual_rent"]["new"] == 8500000 and rows["annual_rent"]["src"] == "same as last year"
    assert rows["admin_charge"]["old"] is None and rows["admin_charge"]["new"] is None  # never invented

    r = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "rows": {
        "annual_rent": {"new": "90,000"}, "contract_value": {"new": 9000000}, "security_deposit": {"new": "4,500"},
        "contract_date": {"new": "2027-12-20"}}})
    assert r.status_code == 200, r.text
    ren = r.json()
    s = ren["summary"]
    keys = {g["key"] for g in s["changed"]}
    assert {"start_date", "end_date", "annual_rent", "contract_value", "security_deposit", "contract_date"} <= keys
    assert len(s["decide"]) == 1 and s["decide"][0]["key"] == "security_deposit"
    assert s["failed"] == [] and len(s["signatures"]) >= 6

    # A decision to change the uncertain place remakes the preview.
    did = s["decide"][0]["id"]
    ren = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "decisions": {did: "change"}}).json()
    assert ren["summary"]["decide"] == []

    # Confirm exactly what was shown; the original upload is unchanged.
    prev = c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").content
    assert c.get(f"/api/contracts/{ren['id']}/files/contract.pdf").status_code == 404
    bad = c.post(f"/api/contracts/{ren['id']}/confirm", {"revision": ren["revision"], "sha256": "0" * 64})
    assert bad.status_code == 409
    ok = c.post(f"/api/contracts/{ren['id']}/confirm",
                {"revision": ren["revision"], "sha256": hashlib.sha256(prev).hexdigest()})
    assert ok.status_code == 200 and ok.json()["confirmed_at"]
    out = c.get(f"/api/contracts/{ren['id']}/files/contract.pdf").content
    assert out == prev
    text = " ".join(p.get_text("text") for p in pymupdf.open(stream=out, filetype="pdf"))
    assert "85,000" not in text and "90,000" in text
    assert c.get(f"/api/contracts/{rec['id']}/files/original-1.pdf").content == old_pdf

    # A later change needs the confirmation again.
    again = c.put(f"/api/contracts/{ren['id']}", {"revision": ok.json()["revision"],
                                                   "rows": {"annual_rent": {"new": "91,000"}}}).json()
    assert again["confirmed_at"] is None
    assert c.get(f"/api/contracts/{ren['id']}/files/contract.pdf").status_code == 404

    # The original can't be edited; deleting it leaves the renewal's own files.
    assert c.put(f"/api/contracts/{rec['id']}", {"revision": 1}).status_code == 409
    assert c.delete(f"/api/contracts/{rec['id']}").status_code == 200
    assert c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").status_code == 200


def test_typed_old_value_is_searched(make_client):
    """A value the form reader didn't find can be typed in; it is then searched for."""
    c = make_client()
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 100), "Admin charges of AED 1,050 are paid at every renewal.", fontsize=11)
    rec = _upload(c, [("plain.pdf", doc.tobytes(), "application/pdf")]).json()
    assert rec["status"] == "needs_checking"
    ren = c.post(f"/api/contracts/{rec['id']}/renew").json()
    ren = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "rows": {
        "admin_charge": {"old": "1,050", "new": "1,100"}}}).json()
    assert [g["key"] for g in ren["summary"]["changed"]] == ["admin_charge"]
    prev = c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").content
    assert "AED 1,100 are" in pymupdf.open(stream=prev, filetype="pdf")[0].get_text("text", sort=True)


def test_kept_files_in_encrypted_backup(make_client, old_pdf, app_env):
    from app import backup

    c = make_client()
    rec = _upload(c, [("old.pdf", old_pdf, "application/pdf")]).json()
    path = backup.make_backup(app_env / "bk", "synthetic-backup-passphrase")
    assert b"%PDF" not in path.read_bytes()
    pl = backup.load_backup(path, "synthetic-backup-passphrase")
    assert pl["counts"]["kept files"] >= 3 and rec["id"] in pl["files"]
    _, counts = backup.restore_into(pl, into=app_env / "restored")
    assert counts["kept_contracts"] == 1 and counts["kept files"] == pl["counts"]["kept files"]
    assert (app_env / "restored" / "contract-files" / rec["id"] / "original-1.pdf").read_bytes() == old_pdf
    pl["files"][rec["id"]]["original-1.pdf"] = pl["files"][rec["id"]]["source.pdf"][:-8] + "AAAAAAA="
    with pytest.raises(backup.BackupError):
        backup.load_backup(_reencrypt(pl, app_env), "synthetic-backup-passphrase")


def _reencrypt(pl, app_env):
    import json

    from app import backup

    p = app_env / "tampered.gepbak"
    p.write_bytes(backup.encrypt(json.dumps(pl).encode(), "synthetic-backup-passphrase"))
    return p


@pytest.mark.skipif(__import__("shutil").which("tesseract") is None, reason="Tesseract is not installed")
def test_photos_of_pages_renewed(make_client, old_pdf):
    """Photos of each page (synthetic): values are changed in the pictures and must be checked."""
    c = make_client()
    src = pymupdf.open(stream=old_pdf, filetype="pdf")
    photos = []
    for i, page in enumerate(src):
        pix = page.get_pixmap(dpi=150, alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(0.8, fillcolor=(255, 255, 255))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        photos.append((f"page{i + 1}.jpg", buf.getvalue(), "image/jpeg"))
    rec = _upload(c, photos).json()
    assert rec["status"] == "needs_checking" and rec["data"]["scan_pages"] == [1, 2, 3, 4]
    ren = c.post(f"/api/contracts/{rec['id']}/renew").json()
    # Nothing was read from the form text, so the old values are typed in to be searched for.
    ren = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "rows": {
        "annual_rent": {"old": "85,000", "new": "90,000"}, "end_date": {"old": "2028-01-31", "new": "2029-01-31"}}}).json()
    s = ren["summary"]
    assert {g["key"] for g in s["changed"]} >= {"annual_rent", "end_date"}
    assert s["scan_pages"] == [1, 2, 3, 4]
    prev = c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").content
    assert sum(len(p.get_text()) for p in pymupdf.open(stream=prev, filetype="pdf")) == 0


def test_pointing_and_blanking_through_the_api(make_client):
    c = make_client()
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 100), "Rent of AED 85,000 yearly.", fontsize=11)
    p.insert_text((50, 200), "Witness: J. Synthetic", fontsize=11)
    rec = _upload(c, [("p.pdf", doc.tobytes(), "application/pdf")]).json()
    ren = c.post(f"/api/contracts/{rec['id']}/renew").json()
    r = pymupdf.open(stream=doc.tobytes())[0].search_for("85,000")[0]
    ren = c.put(f"/api/contracts/{ren['id']}", {
        "revision": ren["revision"], "rows": {"annual_rent": {"old": "85,000", "new": "90,000"}},
        "manual": [{"page": 1, "rect": list(r), "key": "annual_rent"}],
        "blank": [{"page": 1, "rect": [40, 185, 300, 205]}]}).json()
    prev = c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").content
    t = pymupdf.open(stream=prev, filetype="pdf")[0].get_text("text", sort=True)
    assert "90,000" in t and "Witness" not in t
    assert ren["data"]["blank"] and ren["data"]["manual"][0]["key"] == "annual_rent"
    bad = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "blank": [{"page": 9, "rect": [1, 1, 50, 50]}]})
    assert bad.status_code == 422
    # Taking the blanked area away again brings the text back.
    ren = c.put(f"/api/contracts/{ren['id']}", {"revision": ren["revision"], "blank": []}).json()
    prev = c.get(f"/api/contracts/{ren['id']}/files/preview.pdf").content
    assert "Witness" in pymupdf.open(stream=prev, filetype="pdf")[0].get_text("text")
