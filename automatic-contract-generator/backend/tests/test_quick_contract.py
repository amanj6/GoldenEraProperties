"""Quick contract: the official form plus the sample-based standard addendum. Synthetic data only."""
from __future__ import annotations

import base64
import re

import pymupdf
import pytest
from conftest import new_draft
from synthetic import quick_draft

from app import standard_addendum as std
from app.pdf import render as R

NUM = re.compile(r"^(\d+)\.$")


def _addendum_text(pdf: bytes) -> list[str]:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    return [doc[i].get_text() for i in range(3, doc.page_count)]


def _numbers(pdf: bytes) -> list[int]:
    """Clause numbers: the words printed in the left margin of the addendum pages."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    out = []
    for i in range(3, doc.page_count):
        for w in sorted(doc[i].get_text("words"), key=lambda w: (w[1], w[0])):
            if w[0] < R.StandardAddendumLayout.LEFT + 4 and (m := NUM.match(w[4])):
                out.append(int(m.group(1)))
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


@pytest.mark.parametrize("furnished,count", [(True, 23), (False, 21)])
def test_clause_counts_and_conditional_clauses(furnished, count):
    res = R.render(quick_draft(furnished), "print")
    assert res.pages == 4 and res.addendum_pages == 1
    pages = _addendum_text(res.pdf)
    assert _numbers(res.pdf) == list(range(1, count + 1))
    text = _norm(" ".join(pages))
    assert ("property is furnished and after expiration" in text) is furnished
    assert ("handed over with the following item to the tenant" in text) is furnished
    assert ("TV, Refrigerator, Double bed, Mattress." in text) is furnished
    assert "will take effect from" not in text  # sample clause 19 is never printed
    assert text.startswith("ADDENDUM - APT NO 0907, EXAMPLE TOWER A, SAMPLE DISTRICT, DUBAI, UAE")
    assert "We understand and accept all the terms and conditions mentioned above." in text
    assert "TENANT SIGNATURE:" in text and "LANDLORD SIGNATURE:" in text
    # Clause 1 prints the shared deposit, clause "admin" the yearly admin charge.
    assert "1. AED 4250/- Security Deposit held by the Landlord" in _norm(pages[0].replace("\n", " ")) or \
        "AED 4250/- Security Deposit held by the Landlord" in text
    assert "AED 750 will be paid by the tenant for the administration charges" in text


def test_page3_note_and_blank_signatures():
    res = R.render(quick_draft(True), "print")
    doc = pymupdf.open(stream=res.pdf, filetype="pdf")
    assert std.PAGE3_NOTE in doc[2].get_text()
    # Nothing is written after the signature labels: no names, no dates.
    add = doc[3]
    t = add.search_for("TENANT SIGNATURE:")[0]
    band = pymupdf.Rect(0, t.y0 - 6, add.rect.width, add.rect.height)
    assert _norm(add.get_text("text", clip=band)) == "TENANT SIGNATURE: LANDLORD SIGNATURE:"


def test_one_deposit_value_on_form_and_addendum():
    d = quick_draft(True)
    d["fields"]["security_deposit"]["v"] = 512300  # AED 5,123
    res = R.render(d, "print")
    doc = pymupdf.open(stream=res.pdf, filetype="pdf")
    assert "5,123" in doc[0].get_text()
    assert "AED 5123/- Security Deposit" in _norm(doc[3].get_text())
    assert "4250" not in doc[3].get_text() and "4,250" not in doc[0].get_text()


def test_standard_wording_has_no_contract_specific_details():
    """Only generic clause text is built in: no dates, apartment numbers or deposit amounts."""
    for kind, lines in std.DEFAULT.items():
        text = " ".join(lines)
        assert not re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", text)
        assert "APT NO" not in text
        for line in lines:
            if "Security Deposit held" in line:
                assert "{deposit}" in line
            if "administration charges" in line:
                assert "{admin_charge}" in line
    assert std.wording_problems(std.default_wording()) == []


def test_missing_parts_are_flagged_not_guessed():
    d = quick_draft(True)
    d["fields"]["building_name"]["v"] = None
    b = std.build(d)
    assert "EXAMPLE TOWER" not in b["header"] and b["address_missing"] == ["Building name"]
    d["quick"]["admin_charge"] = None
    d["quick"]["items"] = []
    msgs = " ".join(p["message"] for p in std.problems(d))
    assert "admin charge" in msgs and "no items are listed" in msgs and "Building name" in msgs
    assert "[admin charge amount]" in " ".join(std.build(d)["clauses"])


def test_furnished_with_no_items_can_be_left_blank_explicitly():
    d = quick_draft(True, items=[])
    assert any("no items" in p["message"] for p in std.problems(d))
    d["quick"]["no_item_list"] = True
    assert not any("no items" in p["message"] for p in std.problems(d))
    assert std.build(d)["item_line"].startswith("- ___")


def test_long_values_stay_legible_and_overflow_instead_of_clipping():
    custom = [f"Synthetic extra item number {i} with a fairly long description" for i in range(45)]
    d = quick_draft(True, items=list(std.ITEMS), custom=custom)
    d["quick"]["address_override"] = "Villa 12, A Very Long Synthetic Community Name, Phase Two, Sample District"
    res = R.render(d, "print")
    assert res.addendum_pages >= 2 and res.pages == 3 + res.addendum_pages
    doc = pymupdf.open(stream=res.pdf, filetype="pdf")
    sizes = {round(s["size"], 1) for i in range(3, doc.page_count) for b in doc[i].get_text("dict")["blocks"]
             for line in b.get("lines", []) for s in line["spans"]}
    assert min(sizes) >= 7.5  # page numbers 7.5; body text never below 8
    body = {x for x in sizes if x > 7.5}
    assert min(body) >= 8.0
    head = std.build(d)["header"] + " (continued)"
    text = " ".join(doc[i].get_text() for i in range(3, doc.page_count))
    text = _norm(re.sub(r"Addendum page \d+ of \d+", " ", text).replace(head, " "))
    for item in custom:
        assert item in text
    for clause in std.build(d)["clauses"]:
        assert _norm(clause) in text
    assert "VILLA 12, A VERY LONG SYNTHETIC COMMUNITY NAME" in text


# --- API ------------------------------------------------------------------------------

def _quick(c) -> dict:
    r = c.post("/api/drafts", json={"doc_type": "tenancy", "flow": "quick"})
    assert r.status_code == 200, r.text
    return r.json()


def _fill(c, d, furnished=True) -> dict:
    data = quick_draft(furnished)
    data["quick"]["wording"] = d["data"]["quick"]["wording"]
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    assert r.status_code == 200, r.text
    return r.json()


def test_new_quick_draft_copies_wording_and_suggests_today(make_client):
    c = make_client()
    d = _quick(c)
    assert d["data"]["flow"] == "quick"
    assert d["data"]["quick"]["wording"] == std.default_wording()
    assert d["data"]["fields"]["contract_date"]["src"]["type"] == "suggested"
    # The client can't switch a draft's workflow or rewrite the wording copy by saving.
    data = dict(d["data"], flow="full")
    data["quick"] = dict(d["data"]["quick"], wording={"furnished": ["x {items}"], "unfurnished": ["y"]})
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    assert r["data"]["flow"] == "quick" and r["data"]["quick"]["wording"] == std.default_wording()
    # A flexible draft never becomes quick from a save either.
    f = new_draft(c)
    r = c.put(f"/api/drafts/{f['id']}", json={"revision": f["revision"], "data": dict(f["data"], flow="quick",
                                                                                     quick={"items": ["TV"]})})
    assert "flow" not in r.json()["data"] and "quick" not in r.json()["data"]


def test_quick_review_signoff_and_change_needs_new_confirmation(make_client):
    c = make_client()
    d = _fill(c, _quick(c))
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    assert rv["blockers"] == [], rv["blockers"]
    keys = {i["key"] for i in rv["items"]}
    assert {"quick.header", "quick.admin_charge", "quick.items", "quick.clause.1", "quick.clause.23"} <= keys
    s = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"], "review_hash": rv["review_hash"]})
    assert s.status_code == 200, s.text
    d = s.json()
    assert d["progress"]["state"] == "created"
    for change in ({"admin_charge": "800"}, {"items": ["TV"]}, {"address_override": "Synthetic address"}):
        data = dict(d["data"])
        data["quick"] = dict(d["data"]["quick"], **change)
        d2 = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
        so = c.get(f"/api/drafts/{d['id']}/review").json()["signoff"]
        assert not so["signed"] and so["changed"], change
        # put it back: signed again without a new confirmation
        back = c.put(f"/api/drafts/{d['id']}", json={"revision": d2["revision"], "data": d["data"]}).json()
        assert c.get(f"/api/drafts/{d['id']}/review").json()["signoff"]["signed"]
        d = back


def test_preview_pages_match_the_download(make_client):
    c = make_client()
    d = _fill(c, _quick(c))
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    d = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"],
                                                       "review_hash": rv["review_hash"]}).json()
    pv = c.post(f"/api/drafts/{d['id']}/preview", json={"revision": d["revision"]}).json()
    pdf = c.post(f"/api/drafts/{d['id']}/export/print", json={"revision": d["revision"]}).content
    shown = [base64.b64decode(p) for p in pv["pages"]]
    assert shown == R.preview_pngs(pdf, dpi=80)
    assert len(shown) == 4


def test_word_export_has_the_same_clauses(make_client):
    import io

    from docx import Document

    c = make_client()
    d = _fill(c, _quick(c), furnished=False)
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    d = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"],
                                                       "review_hash": rv["review_hash"]}).json()
    content = c.post(f"/api/drafts/{d['id']}/export/docx", json={"revision": d["revision"]}).content
    text = "\n".join(p.text for p in Document(io.BytesIO(content)).paragraphs)
    assert "ADDENDUM - APT NO 0907" in text
    assert text.count("\t") >= 21 and "21.\t" in text and "22.\t" not in text


def test_standard_editor_snapshots_and_reset(make_client):
    c = make_client()
    old = _quick(c)
    w = c.get("/api/standard-addendum").json()
    assert w["is_default"] and w["wording"] == std.default_wording()
    edited = w["wording"]
    edited["unfurnished"] = edited["unfurnished"] + ["A synthetic extra line for testing."]
    r = c.put("/api/standard-addendum", json={"wording": edited})
    assert r.status_code == 200 and not r.json()["is_default"]
    new = _quick(c)
    assert new["data"]["quick"]["wording"]["unfurnished"][-1] == "A synthetic extra line for testing."
    old = c.get(f"/api/drafts/{old['id']}").json()
    assert old["data"]["quick"]["wording"] == std.default_wording()  # unchanged until the user chooses
    old = c.post(f"/api/drafts/{old['id']}/quick/use-current-wording", json={"revision": old["revision"]}).json()
    assert old["data"]["quick"]["wording"]["unfurnished"][-1] == "A synthetic extra line for testing."
    # Validation: unknown placeholder, {items} misplaced or missing.
    bad = {"furnished": ["AED {rent} a {items}"], "unfurnished": ["x"]}
    assert c.put("/api/standard-addendum", json={"wording": bad}).status_code == 422
    assert c.put("/api/standard-addendum", json={"wording": {"furnished": ["{items} first"],
                                                             "unfurnished": ["x"]}}).status_code == 422
    assert c.put("/api/standard-addendum", json={"wording": {"furnished": ["no list"],
                                                             "unfurnished": ["x"]}}).status_code == 422
    warn = c.put("/api/standard-addendum", json={"wording": {"furnished": ["a {items}"], "unfurnished": ["b"]}})
    assert warn.status_code == 200 and any("deposit" in x for x in warn.json()["warnings"])
    r = c.post("/api/standard-addendum/reset").json()
    assert r["is_default"] and c.get("/api/standard-addendum").json()["is_default"]
    # Another account never sees this one's wording.
    c2 = make_client(email="other@example.test")
    assert c2.get("/api/standard-addendum").json()["is_default"]


@pytest.mark.skipif(not __import__("app.ocr.extract", fromlist=["x"]).ocr_available(),
                    reason="Tesseract is not installed")
def test_use_all_fills_empty_fields_and_never_overwrites(make_client):
    from test_ocr import synthetic_contract_pdf, upload

    c = make_client()
    d = _quick(c)
    data = d["data"]
    data["fields"]["building_name"] = {"v": "Typed Building", "src": {"type": "manual"}}
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    r = upload(c, d, [("contract.pdf", synthetic_contract_pdf(), "application/pdf")], "tenancy_contract")
    d = r.json()["draft"]
    up = r.json()["results"][0]["id"]
    r = c.post(f"/api/drafts/{d['id']}/suggestions/accept-all", json={"revision": d["revision"], "upload_id": up})
    assert r.status_code == 200, r.text
    j = r.json()
    f = j["data"]["fields"]
    assert f["building_name"]["v"] == "Typed Building"  # kept
    assert "Building name" in j["left"]
    assert f["tenant_name"]["v"] and f["tenant_name"]["src"]["type"] == "document"
    assert f["plot_no"]["v"] == "0012-345"
    # The differing value is still offered as a choice.
    assert any(s["field"] == "building_name" and s["status"] == "pending" for s in j["data"]["suggestions"])


def test_too_many_extra_items_is_refused_not_cut(make_client):
    c = make_client()
    d = _quick(c)
    data = d["data"]
    data["quick"] = dict(data["quick"], custom_items=[f"Synthetic item {i}" for i in range(101)])
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    assert r.status_code == 422 and "100" in r.text


def test_created_contract_pdf_is_kept_for_its_owner_only(make_client, app_env):
    import hashlib

    from app import config

    c = make_client()
    d = _fill(c, _quick(c))
    assert c.get(f"/api/drafts/{d['id']}/kept/contract.pdf").status_code == 404  # not created yet
    rv = c.get(f"/api/drafts/{d['id']}/review").json()
    d = c.post(f"/api/drafts/{d['id']}/signoff", json={"revision": rv["revision"],
                                                       "review_hash": rv["review_hash"]}).json()
    meta = c.get(f"/api/drafts/{d['id']}").json()["data"]["signoff"]["file"]
    r = c.get(f"/api/drafts/{d['id']}/kept/contract.pdf")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert hashlib.sha256(r.content).hexdigest() == meta["sha256"]
    export = c.post(f"/api/drafts/{d['id']}/export/print", json={"revision": d["revision"]}).content
    kept = pymupdf.open(stream=r.content, filetype="pdf")
    now = pymupdf.open(stream=export, filetype="pdf")
    assert [p.get_text() for p in kept] == [p.get_text() for p in now]
    folder = config.settings.data_dir / "contract-files" / d["id"]
    assert folder.is_dir()
    other = make_client("other@example.test")
    assert other.get(f"/api/drafts/{d['id']}/kept/contract.pdf").status_code == 404
    assert c.delete(f"/api/drafts/{d['id']}").status_code == 200
    assert not folder.exists()


def test_saved_property_items_fill_an_empty_quick_list_marked_to_check(make_client):
    c = make_client()
    d = _quick(c)
    p = c.post("/api/properties", json={"data": {"label": "Synthetic unit", "fields": {}, "furnishing": "furnished",
                                                 "utilities": [], "keys": [], "handover_notes": "",
                                                 "inventory": [{"item": "tv", "qty": "1", "condition": ""},
                                                               {"item": "Synthetic lamp", "qty": "2",
                                                                "condition": ""}]}})
    assert p.status_code == 200, p.text
    r = c.post(f"/api/drafts/{d['id']}/apply-property", json={"revision": d["revision"],
                                                              "property_id": p.json()["id"], "overwrite": False})
    assert r.status_code == 200, r.text
    q = r.json()["data"]["quick"]
    assert q["items"] == ["TV"] and q["custom_items"] == ["Synthetic lamp"] and q["items_from_profile"]
