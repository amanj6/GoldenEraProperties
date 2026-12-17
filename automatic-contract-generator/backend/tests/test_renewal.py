"""Renewing contracts made in the app: a copy of the original with new dates and amounts.
Synthetic data only."""
from __future__ import annotations

import copy
import hashlib
from datetime import date

import pymupdf
from conftest import new_draft, review, sign_off
from synthetic import filled_draft, quick_draft

from app import renewal
from app import standard_addendum as std
from app.clauses import custom_clause


def _quick_created(c) -> dict:
    d = c.post("/api/drafts", json={"doc_type": "tenancy", "flow": "quick"}).json()
    data = quick_draft(True)
    data["quick"]["wording"] = d["data"]["quick"]["wording"]
    d = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data}).json()
    return sign_off(c, d)


def _text(pdf: bytes) -> str:
    return " ".join(" ".join(p.get_text().split()) for p in pymupdf.open(stream=pdf, filetype="pdf"))


def _set(c, d, **fields) -> dict:
    data = copy.deepcopy(d["data"])
    for k, v in fields.items():
        data["fields"][k] = {"v": v, "src": {"type": "manual"}}
    r = c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": data})
    assert r.status_code == 200, r.text
    return r.json()


# --- the pieces -----------------------------------------------------------------------

def test_suggested_dates_follow_the_old_end_date():
    s = renewal.suggested_dates("2028-01-31", today=date(2027, 12, 20))
    assert s == {"contract_date": "2027-12-20", "start_date": "2028-02-01", "end_date": "2029-01-31"}
    leap = renewal.suggested_dates("2028-02-28", today=date(2028, 1, 1))
    assert leap["start_date"] == "2028-02-29" and leap["end_date"] == "2029-02-27"
    assert renewal.suggested_dates(None, today=date(2027, 1, 1)) == {"contract_date": "2027-01-01"}


def test_literal_search_finds_whole_values_only():
    forms = renewal.money_forms(8500000)
    assert renewal._find("Rent AED 85,000/- yearly", forms)
    assert not renewal._find("Rent AED 185,000 yearly", forms)
    assert not renewal._find("Rent AED 85,000.50 yearly", forms)
    assert renewal._find("Starts 1st February 2027.", renewal.date_forms("2027-02-01"))
    assert renewal._find("Starts 01/02/2027", renewal.date_forms("2027-02-01"))
    assert not renewal._find("Ref 101/02/20270", renewal.date_forms("2027-02-01"))
    assert renewal.money_forms(5000) == []  # tiny amounts are not searched


# --- Quick contracts --------------------------------------------------------------------

def test_quick_renewal_is_a_linked_copy_and_the_original_is_untouched(make_client):
    c = make_client()
    orig = _quick_created(c)
    before = c.get(f"/api/drafts/{orig['id']}").json()
    kept = c.get(f"/api/drafts/{orig['id']}/kept/contract.pdf").content

    r = c.post(f"/api/drafts/{orig['id']}/renew")
    assert r.status_code == 200, r.text
    nd = r.json()
    assert nd["id"] != orig["id"] and nd["renewal_of"] == orig["id"] and nd["flow"] == "quick"
    assert nd["data"]["quick"]["wording"] == before["data"]["quick"]["wording"]
    assert "signoff" not in nd["data"] and nd["progress"]["state"] != "created"
    f = nd["data"]["fields"]
    assert f["start_date"]["v"] == "2028-02-01" and f["end_date"]["v"] == "2029-01-31"
    assert f["start_date"]["src"]["type"] == "suggested"
    assert f["contract_date"]["v"] == date.today().isoformat()
    assert f["annual_rent"]["v"] == before["data"]["fields"]["annual_rent"]["v"]
    assert f["annual_rent"]["src"] == {"type": "renewal", "label": "Same as last year"}

    s = c.get(f"/api/drafts/{nd['id']}/renewal").json()
    assert s["original"] == {"id": orig["id"], "exists": True, "title": orig["title"]}
    rows = {x["key"]: x for x in s["rows"]}
    assert rows["end_date"]["old"] == "2028-01-31" and rows["end_date"]["new"] == "2029-01-31"
    assert rows["admin_charge"]["old"] == 75000
    assert s["literal"] == []  # the standard wording has no dates or amounts typed in

    # New amounts: the deposit is printed on page 1 and in clause 1 from the one value.
    nd = _set(c, nd, annual_rent=9000000, contract_value=9000000, security_deposit=450000)
    done = sign_off(c, nd)
    pdf = c.get(f"/api/drafts/{done['id']}/kept/contract.pdf").content
    text = _text(pdf)
    assert "AED 4500/- Security Deposit" in text and "01/02/2028" in text and "31/01/2029" in text
    assert "TENANT SIGNATURE:" in text

    # The original record and the PDF kept with it are exactly as before.
    after = c.get(f"/api/drafts/{orig['id']}").json()
    assert after["data"] == before["data"] and after["revision"] == before["revision"]
    assert c.get(f"/api/drafts/{orig['id']}/kept/contract.pdf").content == kept
    assert hashlib.sha256(kept).hexdigest() == before["data"]["signoff"]["file"]["sha256"]


def test_only_created_contracts_can_be_renewed_by_their_owner(make_client):
    c = make_client()
    d = new_draft(c, filled_draft())
    r = c.post(f"/api/drafts/{d['id']}/renew")
    assert r.status_code == 409
    orig = _quick_created(c)
    other = make_client("other@example.test")
    assert other.post(f"/api/drafts/{orig['id']}/renew").status_code == 404
    assert c.get(f"/api/drafts/{orig['id']}/renewal").status_code == 404  # not a renewal itself


def test_renewal_links_and_wording_cannot_be_changed_by_a_save(make_client):
    c = make_client()
    nd = c.post(f"/api/drafts/{_quick_created(c)['id']}/renew").json()
    data = copy.deepcopy(nd["data"])
    data["renewal_of"] = "0" * 32
    data["renewal"] = {"old": {}}
    data["quick"]["wording"] = {"furnished": ["x {items}"], "unfurnished": ["y"]}
    r = c.put(f"/api/drafts/{nd['id']}", json={"revision": nd["revision"], "data": data}).json()
    assert r["data"]["renewal_of"] == nd["data"]["renewal_of"]
    assert r["data"]["renewal"] == nd["data"]["renewal"]
    assert r["data"]["quick"]["wording"] == std.default_wording()


# --- Flexible contracts ------------------------------------------------------------------

def test_flexible_renewal_keeps_clauses_word_for_word_and_flags_typed_values(make_client):
    c = make_client()
    data = filled_draft(furnished=False)
    literal = ("The rent of AED 85,000 is paid in four cheques from 01/02/2027. "
               "A parking fee of AED 1,200 is separate.")
    data["clauses"].append(custom_clause("Synthetic payment note", literal))
    orig = sign_off(c, new_draft(c, data))
    clauses_before = c.get(f"/api/drafts/{orig['id']}").json()["data"]["clauses"]

    nd = c.post(f"/api/drafts/{orig['id']}/renew").json()
    assert nd["flow"] == "full"
    assert [(x["id"], x["text"], x["vars"], x["included"]) for x in nd["data"]["clauses"]] == \
        [(x["id"], x["text"], x["vars"], x["included"]) for x in clauses_before]

    s = c.get(f"/api/drafts/{nd['id']}/renewal").json()
    found = {(x["key"], x["found"]) for x in s["literal"]}
    assert ("annual_rent", "85,000") in found and ("start_date", "01/02/2027") in found
    assert all(x["where"].startswith("Additional term") and x["target"].startswith("clause:") for x in s["literal"])
    assert not any(x["found"] == "1,200" for x in s["literal"])  # an unrelated amount is not listed
    assert "admin_charge" not in {x["key"] for x in s["rows"]}

    # Nothing in the wording was changed automatically; a bound value (deposit) follows the new figure.
    nd = _set(c, nd, security_deposit=500000)
    rv = review(c, nd)
    texts = " ".join(i["value"] for i in rv["items"] if i["key"].startswith("clause:"))
    assert literal in texts and "AED 5,000" in texts
