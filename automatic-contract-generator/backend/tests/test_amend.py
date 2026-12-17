"""Renewing an uploaded digital PDF in place (synthetic contract only)."""
import hashlib
import io
import re

import pymupdf
import pytest

from app.pdf import amend
from old_contract import old_contract_pdf

CHANGES = [
    {"key": "contract_date", "kind": "date", "old": "2027-01-15", "new": "2027-12-20"},
    {"key": "start_date", "kind": "date", "old": "2027-02-01", "new": "2028-02-01"},
    {"key": "end_date", "kind": "date", "old": "2028-01-31", "new": "2029-01-31"},
    {"key": "annual_rent", "kind": "money", "old": 8500000, "new": 9000000},
    {"key": "contract_value", "kind": "money", "old": 9000050, "new": 9000000},
    {"key": "security_deposit", "kind": "money", "old": 425000, "new": 450000},
]


@pytest.fixture(scope="module")
def old():
    return old_contract_pdf()


@pytest.fixture(scope="module")
def renewed(old):
    before = hashlib.sha256(old).hexdigest()
    out, rep = amend.renew(old, CHANGES)
    assert hashlib.sha256(old).hexdigest() == before  # the original bytes are untouched
    return out, rep


def text(pdf, i=None):
    d = pymupdf.open(stream=pdf, filetype="pdf")
    return " ".join(" ".join(p.get_text("text", sort=True).split()) for n, p in enumerate(d) if i is None or n == i)


def test_reads_form_values(old):
    v = amend.read_values(old)
    assert v["form_pages"] == [1, 2, 3] and v["pages"] == 4
    assert v["values"]["annual_rent"]["value"] == 8500000
    assert v["values"]["start_date"]["value"] == "2027-02-01"


def test_confident_changes_applied_and_old_gone(renewed):
    out, rep = renewed
    st = {(r["key"], r["page"]): r["status"] for r in rep["results"]}
    for k in ("contract_date", "start_date", "end_date", "annual_rent", "contract_value", "security_deposit"):
        assert st[(k, 1)] == "changed", k
    for k in ("start_date", "end_date", "annual_rent", "security_deposit"):
        assert st[(k, 4)] == "changed", k
    all_text = text(out)
    for gone in ("85,000", "15/01/2027", "01/02/2027", "31/01/2028", "90,000.50"):
        assert gone not in all_text
    p4 = text(out, 3)
    assert "AED 4500/- Security Deposit" in p4.replace("\n", " ") or "4500" in p4
    assert "90,000" in p4 and "01/02/2028" in p4 and "31/01/2029" in p4
    # Same format as the old value on each spot.
    assert "4,500" in text(out, 0) and "4500" in p4


def test_unrelated_values_untouched(renewed):
    out, rep = renewed
    p4 = text(out, 3)
    assert "AED 500 per year" in p4
    assert "reference 4250 must" in p4  # same figure as the old deposit, but not next to its wording
    skipped = [r for r in rep["results"] if r["status"] == "skipped"]
    assert len(skipped) == 1 and skipped[0]["key"] == "security_deposit"


def test_rest_of_line_does_not_move(old, renewed):
    out, _ = renewed

    def pos(pdf, word):
        p = pymupdf.open(stream=pdf, filetype="pdf")[3]
        return [round(w[0], 1) for w in p.get_text("words") if w[4] == word]

    for w in ("cheques.", "Security", "agreed"):
        assert pos(old, w) == pos(out, w), w


def test_decision_changes_an_uncertain_place(old):
    occ = [o for o in amend.find(old, CHANGES) if not o.confident]
    assert len(occ) == 1
    out, rep = amend.renew(old, CHANGES, decisions={occ[0].id: "change"})
    assert "reference 4500 must" in text(out, 3)
    assert all(r["status"] == "changed" for r in rep["results"])


def test_signatures_cleared_logo_kept_metadata_scrubbed(old, renewed):
    out, rep = renewed
    d = pymupdf.open(stream=out, filetype="pdf")
    o = pymupdf.open(stream=old, filetype="pdf")
    assert [len(p.get_images()) for p in o] == [3, 0, 2, 3]
    # page 1 keeps only the picture that is partly outside the signature area; page 4 keeps the logo
    assert [len(p.get_images()) for p in d] == [1, 0, 0, 1]
    assert all(not list(p.annots() or []) for p in d)
    assert "20/01/2027" not in text(out, 3) and "16/01/2027" not in text(out)
    assert "LANDLORD SIGNATURE:" in text(out, 3)  # the label a signature overlapped stays whole
    assert any(k["what"] == "picture" for k in rep["kept"])
    # page 1: the dated note and two signatures; page 3: two signatures; page 4: stamp, two signatures, date
    assert sorted((x["page"], x["what"]) for x in rep["signatures"]) == sorted(
        [(1, "FreeText note")] + [(1, "picture (signature or stamp)")] * 2 + [(3, "picture (signature or stamp)")] * 2
        + [(4, "Stamp note"), (4, "date written in a signature area")] + [(4, "picture (signature or stamp)")] * 2)
    assert not any(d.metadata.get(k) for k in ("author", "title", "producer", "creator"))
    assert not d.get_xml_metadata()
    assert b"Synthetic Agent" not in out and b"synthetic/" not in out


def test_widget_value_updated():
    pdf = old_contract_pdf(widget_variant=True)
    out, rep = amend.renew(pdf, [{"key": "security_deposit", "kind": "money", "old": 425000, "new": 450000}])
    d = pymupdf.open(stream=out, filetype="pdf")
    vals = [w.field_value for p in d for w in (p.widgets() or [])]
    assert "4,500" in vals and "4,250" not in vals
    assert any(r["status"] == "changed" and r["id"].count(":w:") for r in rep["results"])


def _one_line(line: str, extra=None) -> bytes:
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 100), line, fontsize=10)
    if extra:
        extra(p)
    return doc.tobytes()


def test_too_long_value_is_not_squeezed():
    pdf = _one_line("Security Deposit AED 4,250 paid")
    out, rep = amend.renew(pdf, [{"key": "security_deposit", "kind": "money", "old": 425000, "new": 125042500}])
    r = rep["results"][0]
    assert r["status"] == "failed" and "longer than the space" in r["reason"]
    assert "AED 4,250 paid" in text(out)


def test_edit_that_would_touch_nearby_print_is_refused():
    # A word printed overlapping the value: removing the value would cut into it.
    pdf = _one_line("Security Deposit AED 4,250", lambda p: p.insert_text((158, 91), "ZZ", fontsize=10))
    out, rep = amend.renew(pdf, [{"key": "security_deposit", "kind": "money", "old": 425000, "new": 450000}])
    r = rep["results"][0]
    assert r["status"] == "failed" and "nearby print" in r["reason"]
    assert "4,250" in text(out)


def test_line_art_under_value_is_kept():
    def box(p):
        p.draw_rect(pymupdf.Rect(140, 88, 200, 104), color=(0, 0, 0), width=0.8)
    pdf = _one_line("Security Deposit AED 4,250", box)
    out, rep = amend.renew(pdf, [{"key": "security_deposit", "kind": "money", "old": 425000, "new": 450000}])
    assert rep["results"][0]["status"] == "changed"
    assert len(pymupdf.open(stream=out, filetype="pdf")[0].get_drawings()) >= 1


def test_tj_number_parser_skips_strings():
    st = b"BT [(a 12 \\) 3)-250.5<3132>40]TJ (77) Tj ET"
    assert [v for *_x, v in amend._tj_numbers(st)] == [-250.5, 40.0]
