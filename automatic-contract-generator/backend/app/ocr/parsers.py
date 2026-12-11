"""Deterministic field matching on extracted text.

Turns page lines into *suggestions*. A suggestion is never applied to the
draft automatically; the user accepts, edits or dismisses it.

Party documents (Emirates ID, passport, trade licence) produce suggestions only
for the role the user said the document belongs to. Documents that label the
parties themselves (Ejari certificate, earlier tenancy contract, title deed)
are mapped by those labels, so an owner's ID can never land in a tenant field.
"""
from __future__ import annotations

import re
import uuid
from datetime import date

from .. import domain
from .template_read import read_page

DOC_TYPES = {
    "emirates_id": "Emirates ID",
    "passport": "Passport",
    "title_deed": "Title deed",
    "ejari": "Ejari certificate",
    "tenancy_contract": "Earlier tenancy contract",
    "trade_licence": "Trade licence",
    "other": "Other document",
}
PARTY_DOCS = {"emirates_id", "passport", "trade_licence"}
ROLES = ("owner", "lessor", "tenant")

EID_RE = re.compile(r"\b(784)[\s\-.]?(\d{4})[\s\-.]?(\d{7})[\s\-.]?(\d)\b")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
LOW_CONFIDENCE = 0.75


def _sid() -> str:
    return uuid.uuid4().hex[:12]


def parse_date(text: str) -> str | None:
    t = text.strip()
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", t)
        if m:
            d, mo, y = map(int, m.groups())  # UAE documents use day/month/year
        else:
            m = re.search(r"\b(\d{1,2})[\s\-/]+([A-Za-z]{3,9})[\s\-/,]+(\d{4})\b", t)
            if not m:
                return None
            d, mon, y = int(m.group(1)), m.group(2)[:3].lower(), int(m.group(3))
            if mon not in MONTHS:
                return None
            mo = MONTHS[mon]
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_money(text: str) -> int | None:
    m = re.search(r"(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)", text.replace(" ", ""))
    if not m:
        return None
    try:
        return domain.parse_money_to_fils(m.group(1))
    except ValueError:
        return None


def normalise_eid(text: str) -> str | None:
    m = EID_RE.search(text)
    return "-".join(m.groups()) if m else None


# Label patterns per target field. Order matters: more specific first.
LABELS: dict[str, list[tuple[str, str]]] = {
    # (regex for the label, field key)
    "tenancy_contract": [
        (r"owner'?s?\s*name", "owner_name"),
        (r"lessor'?s?\s*emirates\s*id", "lessor_eid"),
        (r"lessor'?s?\s*name", "lessor_name"),
        (r"lessor'?s?\s*e-?mail", "lessor_email"),
        (r"lessor'?s?\s*phone", "lessor_phone"),
        (r"tenant'?s?\s*emirates\s*id", "tenant_eid"),
        (r"tenant'?s?\s*name", "tenant_name"),
        (r"tenant'?s?\s*e-?mail", "tenant_email"),
        (r"tenant'?s?\s*phone", "tenant_phone"),
        (r"plot\s*no\.?", "plot_no"),
        (r"makani\s*no\.?", "makani_no"),
        (r"building\s*name", "building_name"),
        (r"property\s*no\.?", "property_no"),
        (r"property\s*type", "property_type"),
        (r"property\s*area\s*\(?s\.?\s*m\)?", "area_sqm"),
        (r"premises\s*no\.?\s*\(?dewa\)?", "dewa_premises_no"),
        (r"location", "location"),
        (r"contract\s*value", "contract_value"),
        (r"annual\s*rent", "annual_rent"),
        (r"security\s*deposit\s*(?:amount)?", "security_deposit"),
        (r"mode\s*of\s*payment", "payment_mode"),
    ],
    "ejari": [
        (r"owner\s*name", "owner_name"),
        (r"lessor\s*name", "lessor_name"),
        (r"tenant\s*name", "tenant_name"),
        (r"(?:contract\s*)?start\s*date|from\s*date", "start_date"),
        (r"(?:contract\s*)?end\s*date|to\s*date", "end_date"),
        (r"annual\s*(?:rent|amount)", "annual_rent"),
        (r"contract\s*(?:value|amount)", "contract_value"),
        (r"security\s*deposit", "security_deposit"),
        (r"premises\s*no\.?\s*\(?dewa\)?|dewa\s*premises\s*(?:no\.?|number)", "dewa_premises_no"),
        (r"plot\s*(?:no\.?|number)", "plot_no"),
        (r"makani\s*(?:no\.?|number)", "makani_no"),
        (r"building\s*name", "building_name"),
        (r"property\s*(?:no\.?|number)|unit\s*(?:no\.?|number)", "property_no"),
        (r"property\s*type", "property_type"),
        (r"property\s*(?:size|area)", "area_sqm"),
        (r"property\s*usage", "property_usage"),
        (r"location|community|area\s*name", "location"),
    ],
    "title_deed": [
        (r"owners?(?:\s*name|\s*and\s*their\s*shares)?", "owner_name"),
        (r"plot\s*(?:no\.?|number)", "plot_no"),
        (r"makani\s*(?:no\.?|number)", "makani_no"),
        (r"building\s*name", "building_name"),
        (r"property\s*(?:no\.?|number)|unit\s*(?:no\.?|number)", "property_no"),
        (r"property\s*type", "property_type"),
        (r"area\s*(?:in\s*)?(?:sq\.?\s*m(?:eters?)?|square\s*met(?:er|re)s?)|area\s*\(?sq\.?\s*m\)?", "area_sqm"),
        (r"community|location", "location"),
    ],
}


def _role_labels(role: str, doc_type: str) -> list[tuple[str, str]]:
    if doc_type == "emirates_id":
        target = {"owner": "owner_name", "lessor": "lessor_name", "tenant": "tenant_name"}[role]
        return [(r"name", target)]
    if doc_type == "trade_licence":
        if role == "owner":
            return [(r"(?:trade|company|business)\s*name", "owner_name")]
        return [
            (r"(?:trade|company|business)\s*name", f"{role}_name"),
            (r"licen[cs]e\s*(?:no\.?|number)", f"{role}_licence_no"),
            (r"(?:licensing\s*authority|issuing\s*authority|issued\s*by)", f"{role}_licensing_authority"),
        ]
    return []


def _clean_value(field: str, raw: str):
    raw = raw.strip(" :.-|\t")
    if not raw:
        return None
    f = domain.FIELD_BY_KEY[field]
    if f.kind == "money":
        return parse_money(raw)
    if f.kind == "date":
        return parse_date(raw)
    if f.kind == "eid":
        return normalise_eid(raw)
    if f.kind == "usage":
        low = raw.lower()
        hits = [u for u in domain.USAGES if u in low]
        return hits[0] if len(hits) == 1 else None
    if f.kind == "area":
        m = re.search(r"\d+(?:[.,]\d+)?", raw)
        return m.group(0).replace(",", ".") if m else None
    if f.kind == "email":
        m = re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+", raw)
        return m.group(0).lower() if m else None
    if f.kind == "phone":
        m = re.search(r"\+?\d[\d\s\-()]{6,}\d", raw)
        return m.group(0).strip() if m else None
    if f.kind == "digits":
        m = re.search(r"[A-Za-z0-9][A-Za-z0-9\-/ ]*[A-Za-z0-9]|\d", raw)
        return m.group(0).strip() if m else None
    # plain text: keep exactly as read (no case changes or translation)
    return raw[:200]


def _split_columns(lines: list[dict], labels: list[tuple[str, str]]) -> list[dict]:
    """Two-column layouts often come out as one text line ("Tenant Name: A | Owner Name: B").
    Split a line where another known label followed by a colon starts."""
    mid = re.compile(r"(?:\s{2,}|\s*[|│]\s*|\s+)(?=(?:" + "|".join(p for p, _ in labels) + r")\s*:)", re.I)
    out = []
    for ln in lines:
        parts = [x.strip(" |│\t") for x in mid.split(ln["text"]) if x and x.strip(" |│\t")]
        out += [{**ln, "text": t} for t in parts] if len(parts) > 1 else [ln]
    return out


def _match_labels(lines: list[dict], labels: list[tuple[str, str]], page: int, doc_label: str,
                  method: str) -> list[dict]:
    out = []
    lines = _split_columns(lines, labels)
    compiled = [(re.compile(rf"^\s*(?:{pat})\s*[:\-]?\s*(.*)$", re.I), key) for pat, key in labels]
    used = set()
    for idx, line in enumerate(lines):
        text = line["text"]
        for rx, key in compiled:
            m = rx.match(text)
            if not m:
                continue
            raw = m.group(1)
            src_line = text
            conf = line["conf"]
            # Value may be on the next line when the label stands alone.
            if not raw.strip() and idx + 1 < len(lines):
                raw = lines[idx + 1]["text"]
                src_line = f"{text} / {raw}"
                conf = min(conf, lines[idx + 1]["conf"]) * 0.9
            value = _clean_value(key, _strip_next_label(raw))
            if value in (None, ""):
                out.append(_sugg(key, None, 0.0, page, doc_label, src_line, method,
                                 note="Label found but the value couldn't be read."))
                break
            sig = (key, str(value))
            if sig in used:
                break
            used.add(sig)
            note = ""
            if isinstance(value, str) and domain.has_arabic(value):
                note = "Arabic text: kept as read. The form needs the English version; not translated."
            if domain.FIELD_BY_KEY[key].kind == "date":
                note = "Read as day/month/year."
            out.append(_sugg(key, value, conf, page, doc_label, src_line, method, note=note))
            break
    return out


_ALL_LABEL_WORDS = re.compile(
    r"\s+(?:lessor|tenant|owner|plot|makani|building|property|premises|contract|annual|security|mode|"
    r"licen[cs]e|licensing|location|e-?mail|phone)\b.*$", re.I)


def _strip_next_label(raw: str) -> str:
    """Two-column layouts put a second label on the same line; cut the value there."""
    return _ALL_LABEL_WORDS.sub("", raw) if len(raw) > 3 else raw


# How a value was matched to a field. The read quality (digital text or OCR confidence) is
# multiplied by this, so a loose match is never reported as high confidence even when the
# text itself was read perfectly.
MATCH_WEIGHT = {"box": 0.95, "mrz": 0.9, "label": 0.8, "pattern": 0.7}
MATCH_TEXT = {
    "box": "Found in the {field} box of the tenancy form",
    "mrz": "Read from the passport's machine-readable lines",
    "label": "Found next to a “{field}” label",
    "pattern": "Looks like a {field}, found on the page (not next to a label)",
}


def _sugg(field, value, conf, page, doc_label, snippet, method, note="", match="label"):
    read = float(conf)
    conf = read * MATCH_WEIGHT.get(match, 0.7)
    label = domain.FIELD_BY_KEY[field].label if field in domain.FIELD_BY_KEY else field
    return {
        "id": _sid(),
        "field": field,
        "value": value,
        "confidence": round(conf, 2),
        "read": "digital text" if method == "pdf-text" else f"photo/scan, OCR {round(read * 100)}%",
        "match": match,
        "where": MATCH_TEXT.get(match, "").format(field=label),
        "low_confidence": value is None or conf < LOW_CONFIDENCE,
        "unreadable": value is None,
        "page": page,
        "source": doc_label,
        "method": method,
        "snippet": snippet[:160],
        "note": note,
        "status": "pending",
    }


def _mrz_name(lines: list[dict]) -> tuple[str, float, str] | None:
    for ln in lines:
        t = ln["text"].replace(" ", "")
        if t.startswith("P<") and len(t) >= 30 and "<<" in t:
            body = t[5:]
            sur, _, given = body.partition("<<")
            given = given.split("<<")[0]
            name = " ".join([given.replace("<", " ").strip(), sur.replace("<", " ").strip()]).strip()
            if name:
                return name, ln["conf"], ln["text"]
    return None


def _box_suggestions(boxed: dict, pno: int, doc_label: str, method: str) -> list[dict]:
    """Suggestions from the value boxes of the Dubai tenancy form. An empty box gives nothing;
    a box whose text can't be parsed for its field is reported as unreadable, never guessed."""
    out = []
    for key, v in boxed["fields"].items():
        if key not in domain.FIELD_BY_KEY:
            continue
        value = _clean_value(key, v["text"])
        note = ""
        if domain.FIELD_BY_KEY[key].kind == "date":
            note = "Read as day/month/year."
        if isinstance(value, str) and domain.has_arabic(value):
            note = "Arabic text: kept as read. The form needs the English version; not translated."
        if method != "pdf-text":
            note = (note + " " if note else "") + "Read from a photo or scan: check it against the document."
        if value in (None, ""):
            if method != "pdf-text" and v["conf"] < 0.6:
                continue  # OCR noise in an empty box, not a value
            out.append(_sugg(key, None, 0.0, pno, doc_label, v["text"], method, match="box",
                             note="Something is written in this box but it couldn't be read as this field."))
        else:
            out.append(_sugg(key, value, v["conf"], pno, doc_label, v["text"], method, note=note, match="box"))
    return out


def suggestions_for(doc_type: str, role: str | None, extraction: dict, doc_label: str) -> list[dict]:
    """Build suggestions for one uploaded document."""
    out: list[dict] = []
    for page in extraction.get("pages", []):
        lines = page["lines"]
        pno = page["page"]
        method = page["method"]
        if doc_type in PARTY_DOCS:
            if role not in ROLES:
                continue
            out += _match_labels(lines, _role_labels(role, doc_type), pno, doc_label, method)
            if doc_type == "emirates_id" and role in ("lessor", "tenant"):
                for ln in lines:
                    eid = normalise_eid(ln["text"])
                    if eid:
                        out.append(_sugg(f"{role}_eid", eid, ln["conf"], pno, doc_label, ln["text"], method,
                                         match="pattern"))
                        break
            if doc_type == "passport":
                mrz = _mrz_name(lines)
                if mrz:
                    name, conf, snip = mrz
                    out.append(_sugg(f"{role}_name", name, conf, pno, doc_label, snip, method,
                                     note="From the passport's machine-readable line (capitals, no accents). "
                                          "Check spelling against the document.", match="mrz"))
        elif doc_type == "tenancy_contract" and (boxed := read_page(page)) is not None \
                and any(not k.startswith("_") for k in boxed["fields"]):
            out += _box_suggestions(boxed, pno, doc_label, method)
        elif doc_type in LABELS:
            out += _match_labels(lines, LABELS[doc_type], pno, doc_label, method)
            if doc_type in ("tenancy_contract",):
                # Contract period "From .. To .." on one line
                for ln in lines:
                    if re.search(r"contract\s*period", ln["text"], re.I):
                        ds = re.findall(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{4}-\d{2}-\d{2}", ln["text"])
                        if len(ds) >= 2:
                            out.append(_sugg("start_date", parse_date(ds[0]), ln["conf"], pno, doc_label,
                                             ln["text"], method, note="Read as day/month/year."))
                            out.append(_sugg("end_date", parse_date(ds[1]), ln["conf"], pno, doc_label,
                                             ln["text"], method, note="Read as day/month/year."))
        # 'other': no automatic matching; the text is still shown to the user.
    # Drop exact duplicates (same field+value), keeping the most confident.
    best: dict[tuple, dict] = {}
    for s in out:
        k = (s["field"], str(s["value"]))
        if k not in best or s["confidence"] > best[k]["confidence"]:
            best[k] = s
    return list(best.values())
