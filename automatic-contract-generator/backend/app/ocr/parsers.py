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
import statistics
import uuid
from datetime import date

from .. import domain
from . import mrz as mrzlib
from .template_read import read_page

DOC_TYPES = {
    "emirates_id": "Emirates ID",
    "passport": "Passport or ID card (other country)",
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


_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5",
                            "s": "5", "B": "8", "Z": "2", "G": "6"})


# Tesseract sometimes lays a run of digits and dashes out right to left, as it would Arabic:
# "784-1990-1234567-1" comes back as "1-1234567-1990-784". Only that exact reversed shape (groups
# of 1, 7, 4 and 3 digits ending in 784) is put back in order; no digit is changed.
_EID_REVERSED = re.compile(r"(?<![\d-])(\d)\s?-\s?(\d{7})\s?-\s?(\d{4})\s?-\s?(784)(?![\d-])")


def normalise_eid(text: str) -> str | None:
    m = EID_RE.search(text)
    if not m and (r := _EID_REVERSED.search(text)):
        return f"{r.group(4)}-{r.group(3)}-{r.group(2)}-{r.group(1)}"
    if not m:
        # Separators misread or a stray space inside a group: take the 15 digits that follow 784.
        run = re.search(r"7\s?[8B]\s?[4A](?:[\s\-.]*[\dOoQDIl|SsBZG]){12}", text)
        if run:
            digits = re.sub(r"\D", "", run.group(0).replace("B", "8").replace("A", "4").translate(_DIGIT_FIX))
            if len(digits) == 15 and digits.startswith("784"):
                return f"{digits[:3]}-{digits[3:7]}-{digits[7:14]}-{digits[14]}"
        # OCR often reads 0 as O, 1 as I or l, 5 as S... inside the number: fix only within a run
        # that starts like an Emirates ID.
        run = re.search(r"7\s?[8B]\s?[4A][\dOoQDIl|SsBZG\s\-.]{12,22}", text)
        if run:
            m = EID_RE.search(run.group(0).replace("B", "8", 1).translate(_DIGIT_FIX).replace("A", "4"))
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
    target = {"owner": "owner_name", "lessor": "lessor_name", "tenant": "tenant_name"}[role]
    if doc_type == "emirates_id":
        return [(r"(?:full\s*)?name", target)]
    if doc_type == "passport":
        return [(r"(?:full\s*)?name|name\s*of\s*holder", target)]
    if doc_type == "trade_licence":
        if role == "owner":
            return [(r"(?:trade|company|business)\s*name", "owner_name")]
        return [
            (r"(?:trade|company|business)\s*name", f"{role}_name"),
            (r"licen[cs]e\s*(?:no\.?|number)", f"{role}_licence_no"),
            (r"(?:licensing\s*authority|issuing\s*authority|issued\s*by)", f"{role}_licensing_authority"),
        ]
    return []


def english(text: str) -> str:
    """Keep English (Latin-script) text only: Arabic and other scripts are removed."""
    return re.sub(r"\s{2,}", " ", re.sub(r"[^\x00-\u024F\u2010-\u2027]", " ", text or "")).strip()


_LABELISH = {"type", "usage", "size", "no", "number", "name", "premises", "dewa", "property", "plot", "building",
             "area", "location", "unit", "owner", "owners", "tenant", "lessor", "landlord", "makani", "s", "date",
             "contract", "value", "rent", "annual", "security", "deposit", "nationality", "community", "floor"}


def _label_list(raw: str) -> bool:
    """A row of column headings ("No.(s) / Type / Usage / Size / DEWA Premises No.") is not a value."""
    words = re.findall(r"[A-Za-z]+", raw)
    return "/" in raw and len(words) >= 2 and sum(w.lower() in _LABELISH for w in words) >= 0.5 * len(words)


def _clean_value(field: str, raw: str):
    raw = english(raw).strip(" :.-|_/\t")
    if not raw or _label_list(raw):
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
        return m.group(0).strip() if m and re.search(r"\d", m.group(0)) else None
    if field in ("owner_name", "lessor_name", "tenant_name"):
        # A name has letters, isn't another label, and has no digits.
        if re.search(r"\d", raw) or not re.search(r"[A-Za-z]{2}", raw) or \
                re.fullmatch(r"(?i)(nationality|date.*|sex|gender|signature|card.*|id.*|number|no\.?)", raw):
            return None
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
            nxt = lines[idx + 1]["text"] if idx + 1 < len(lines) else ""
            if not raw.strip() and nxt and not nxt.rstrip().endswith(":") \
                    and not any(r2.match(nxt) for r2, _ in compiled):
                raw = nxt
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
            if domain.FIELD_BY_KEY[key].kind == "date":
                note = "Read as day/month/year."
            out.append(_sugg(key, value, conf, page, doc_label, src_line, method, note=note))
            break
    return out


def _match_rows(words: list, labels: list[tuple[str, str]], page: int, doc_label: str, method: str) -> list[dict]:
    """Pair labels with values by position on the page: certificates and title deeds are tables
    (a label at the left of a row, its value further right), and text order often lists the values
    in a different order from the labels. A value that wraps onto lines just above and below its
    label's row (long names) is taken whole. Returns only the fields it could pair."""
    ocr = method != "pdf-text"

    def junk(w) -> bool:
        # OCR turns other-script print (Arabic labels beside the English ones) into short, unsure
        # Latin "words"; they aren't part of a value. Digital text is never dropped here.
        if not ocr or float(w[5]) >= 1.0:
            return False
        t = re.sub(r"[^A-Za-z0-9]", "", english(str(w[4])))
        # Only very unsure words, or short unsure all-lowercase ones ("aa", "aaa"): a short real
        # word in a value ("New", "B2") is capitalised or has digits, and is kept.
        return float(w[5]) < 0.5 or (len(t) <= 3 and t.islower() and float(w[5]) < 0.75)

    ws = [w for w in words if english(str(w[4])) and not junk(w)]
    dropped = [w for w in words if english(str(w[4])) and junk(w)]
    if len(ws) < 4:
        return []
    h = statistics.median(w[3] - w[1] for w in ws) or 1.0
    yc = lambda w: (w[1] + w[3]) / 2  # noqa: E731
    def same_line(w, line):
        y = statistics.median(yc(x) for x in line)
        lh = statistics.median(x[3] - x[1] for x in line)
        return abs(yc(w) - y) <= 0.5 * max(min(w[3] - w[1], 3 * h), min(lh, 3 * h), h)

    rows: list[list] = []
    for w in sorted(ws, key=yc):
        if rows and same_line(w, rows[-1]):
            rows[-1].append(w)
        else:
            rows.append([w])
    rows = [sorted(r, key=lambda w: w[0]) for r in rows]
    compiled = [(re.compile(rf"^(?:{pat})(?:\s*/\s*[a-z]{{1,8}}\.?)?\s*:?$", re.I), key) for pat, key in labels]
    found = []  # (key, x1, y, ids of label words)
    for row in rows:
        i = 0
        while i < len(row):
            # A label starts a row, or follows a clear gap (second column).
            if i and row[i][0] - row[i - 1][2] < 1.5 * h:
                i += 1
                continue
            best = None
            for j in range(i, min(i + 6, len(row))):
                if j > i and row[j][0] - row[j - 1][2] > 1.5 * h:
                    break
                text = english(" ".join(str(w[4]) for w in row[i:j + 1]))
                # The label must be complete. A label of two or more words counts as it is; a one-word
                # label ("Owners", "Location") needs its colon or the form's ____ leader, because
                # "Owners" alone is also the start of "Owners numbers and their shares".
                nxt = str(row[j + 1][4]) if j + 1 < len(row) else ""
                ends = (text.endswith(":") or len(re.findall(r"[A-Z][a-z]+|[a-z]{2,}|[A-Z]{2,}", text)) >= 2
                        or nxt.startswith("_"))  # the form's ____ leader
                for rx, key in compiled:
                    if ends and rx.match(text):
                        best = (j, key)
            if best:
                j, key = best
                found.append((key, row[j][2], statistics.mean(yc(w) for w in row[i:j + 1]),
                              {id(w) for w in row[i:j + 1]}))
                i = j + 1
            else:
                i += 1
    if not found:
        return []
    label_ids = set().union(*(f[3] for f in found))
    by_id = {id(w): w for w in ws}
    free = sorted((w for w in ws if id(w) not in label_ids), key=lambda w: w[0])
    # Follow each label's own line word by word, so a tilted line (an unstraightened photo) is
    # taken whole even where it has drifted a line height away from the label.
    chains = []
    for _, x1, _, ids in found:
        last = max((by_id[i] for i in ids), key=lambda w: w[2])
        chain = set()
        for w in free:
            if w[0] < x1 - 1:
                continue
            if abs(yc(w) - yc(last)) <= 0.5 * h and (not chain or w[0] - last[2] <= 4 * h):
                chain.add(id(w))
                last = w
        chains.append(chain)
    taken: dict[int, list] = {}
    for w in free:
        cands = [(0 if id(w) in chains[n] else round(abs(yc(w) - y) / (0.5 * h)), w[0] - x1, n)
                 for n, (_, x1, y, _) in enumerate(found)
                 if w[0] >= x1 - 1 and (id(w) in chains[n] or abs(yc(w) - y) <= 0.9 * h)]
        if cands:
            taken.setdefault(min(cands)[2], []).append(w)
    out, seen = [], set()
    for n, (key, x1, y, _) in enumerate(found):
        vw = taken.get(n)
        if not vw or key in seen:
            continue
        # Per line of the value: left to right, stopping at a wide gap (the next, unknown column).
        own = [w for w in vw if id(w) in chains[n]]
        lines: list[list] = []
        for w in sorted((w for w in vw if id(w) not in chains[n]), key=yc):
            if lines and same_line(w, lines[-1]):
                lines[-1].append(w)
            else:
                lines.append([w])
        if own:  # the label's own line, in its place among any wrapped lines above and below
            y_own = statistics.median(yc(w) for w in own)
            lines = [ln for ln in lines if yc(ln[0]) < y_own] + [own] + [ln for ln in lines if yc(ln[0]) >= y_own]
        parts = []
        for ln in lines:
            ln.sort(key=lambda w: w[0])
            keep = [ln[0]]
            for a, b in zip(ln, ln[1:]):
                if b[0] - a[2] > 4 * h:
                    break
                keep.append(b)
            parts.append(keep)
        raw = " ".join(english(str(w[4])) for part in parts for w in part)
        value = _clean_value(key, _strip_next_label(raw))
        if value in (None, ""):
            continue
        seen.add(key)
        conf = min(float(w[5]) for part in parts for w in part)
        note = "Read as day/month/year." if domain.FIELD_BY_KEY[key].kind == "date" else ""
        if len(parts) > 1:
            note = (note + " " if note else "") + f"Written over {len(parts)} lines on the document: check it's complete."
        # Unclear marks left out right beside or inside the value: it may be incomplete, so it
        # is flagged for review rather than shown as if whole.
        allv = [w for part in parts for w in part]
        # Up to where the next label on this line starts (or the page edge).
        x_end = min([min(by_id[i][0] for i in ids2) for m, (_, _, y2, ids2) in enumerate(found)
                     if m != n and abs(y2 - y) <= 0.5 * h and min(by_id[i][0] for i in ids2) > x1] or [float("inf")])
        if any(min(abs(yc(d) - yc(v)) for v in allv) <= 0.5 * h and x1 - 1 <= d[0] < x_end for d in dropped):
            conf = min(conf, 0.45)
            note = (note + " " if note else "") + "Unclear marks next to this value were left out: check it's complete."
        out.append(_sugg(key, value, conf, page, doc_label, raw, method, note=note, match="row"))
    return out


# Where a second label starts on the same line (two-column layouts), the value ends. Only a real
# label counts: a known label PHRASE ("Owner Name", "Building Name", "Annual Rent"), or a known label
# word followed by a colon ("Location:", "Nationality:"). A single word such as "Tenant", "Owner" or
# "Property" inside a value ("Owner Properties LLC", "Dummy O'Neil Tenant") never cuts it.
_LABEL_PHRASES = (
    r"(?:owner|lessor|landlord|tenant)'?s?\s+(?:name|emirates\s+id|e-?mail|phone|number)",
    r"(?:plot|makani|property|unit|premises|licen[cs]e)\s+no\b\.?", r"(?:plot|makani|property|unit)\s+number",
    r"building\s+name", r"property\s+(?:type|area|size|usage)", r"premises\s+no", r"contract\s+(?:value|period|amount)",
    r"annual\s+(?:rent|amount)", r"security\s+deposit", r"mode\s+of\s+payment", r"licensing\s+authority",
    r"(?:contract\s+)?(?:start|end)\s+date", r"area\s+in\s+sq", r"owners\s+and\s+their\s+shares",
)
_LABEL_WORDS = (r"owners?|lessor|landlord|tenant|plot|makani|building|property|premises|contract|annual|security|"
                r"location|community|e-?mail|phone|mobile|nationality|usage|unit|area|date|sex|gender")
_NEXT_LABEL = re.compile(r"(?:\s*[|\u2502]\s*|\s+)(?:(?:" + "|".join(_LABEL_PHRASES) + r")\b|(?:" + _LABEL_WORDS
                         + r")(?:'?s)?\s*(?::|_{2,}|\s_))", re.I)  # "Location:" or "Location ____" (a form's leader)


def _strip_next_label(raw: str) -> str:
    """Two-column layouts put a second label on the same line; cut the value where it starts."""
    if len(raw) <= 3:
        return raw
    m = _NEXT_LABEL.search(raw)
    return raw[:m.start()].rstrip(" |\u2502:-") if m else raw


# How a value was matched to a field. The read quality (digital text or OCR confidence) is
# multiplied by this, so a loose match is never reported as high confidence even when the
# text itself was read perfectly.
MATCH_WEIGHT = {"box": 0.95, "mrz": 0.9, "label": 0.8, "row": 0.8, "pattern": 0.7}
MATCH_TEXT = {
    "box": "Found in the {field} box of the tenancy form",
    "mrz": "Read from the machine-readable lines (the <<< rows) of the passport or ID card",
    "label": "Found next to a “{field}” label",
    "row": "Found in the same row as a “{field}” label",
    "pattern": "Looks like a {field}, found on the page (not next to a label)",
}


def _read_text(method: str, read: float) -> str:
    if method == "pdf-text" or (method == "pdf-text+ocr" and read >= 1.0):
        return "digital text"
    if method == "pdf-text+ocr":
        return "picture inside the PDF"
    return "photo or scan"


def _sugg(field, value, conf, page, doc_label, snippet, method, note="", match="label"):
    read = float(conf)
    conf = read * MATCH_WEIGHT.get(match, 0.7)
    label = domain.FIELD_BY_KEY[field].label if field in domain.FIELD_BY_KEY else field
    return {
        "id": _sid(),
        "field": field,
        "value": value,
        "confidence": round(conf, 2),
        # How it was read, in words. No percentage: a reading score says nothing about whether
        # the right text went to the right field.
        "read": _read_text(method, read),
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


_ID_NO_LABEL = re.compile(
    r"(?i)\b(?:passport|document|doc\.?|identity\s*card|id\s*card|card|id|national\s*id|personal)\s*"
    r"(?:no\.?|number|num\.?|#)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9 \-]{3,24}[A-Z0-9])")


def _mrz_suggestions(lines: list[dict], role: str, doc_type: str, pno: int, doc_label: str,
                     method: str) -> tuple[list[dict], bool]:
    """Name and ID number from the machine-readable lines of a passport or ID card."""
    texts = [ln["text"] for ln in lines if ln.get("mrz")] or [ln["text"] for ln in lines]
    m = mrzlib.find(texts)
    if not m:
        return [], False
    out = []
    snip = m["raw"].replace("\n", " / ")
    checked = "The printed check digits match." if m["checks_ok"] else \
        "Some check digits don't match: compare it with the document carefully."
    name = mrzlib.full_name(m)
    if name:
        out.append(_sugg(f"{role}_name", name, 0.95 if m["checks_ok"] else 0.7, pno, doc_label, snip, method,
                         match="mrz", note="From the machine-readable lines (capitals, no accents). "
                                           "Check the spelling against the document."))
    if role in ("lessor", "tenant"):
        if doc_type == "emirates_id" and m.get("emirates_id"):
            s = _sugg(f"{role}_eid", m["emirates_id"], 0.95 if m["checks_ok"] else 0.7, pno, doc_label, snip,
                      method, match="mrz", note=checked)
            s["id_type"] = "emirates_id"
            out.append(s)
        elif doc_type == "passport" and m["number"]:
            s = _sugg(f"{role}_eid", m["number"], 0.99 if m["number_ok"] else 0.5, pno, doc_label, snip, method,
                      match="mrz", note=("The number's check digit matches." if m["number_ok"] else
                                         "The number's check digit doesn't match: compare it with the document."))
            s.update({"id_type": "other", "id_doc": m["doc"], "id_country": mrzlib.country(m["issuer"])})
            out.append(s)
    return out, True


def _surname_given(lines: list[dict], role: str, pno: int, doc_label: str, method: str) -> list[dict]:
    """Passports without readable machine lines: "Surname" and "Given names" labels."""
    def after(rx):
        for i, ln in enumerate(lines):
            m = re.match(rf"(?i)^\s*(?:{rx})\s*[:/]?\s*(.*)$", english(ln["text"]))
            if m:
                val = m.group(1).strip() or (english(lines[i + 1]["text"]) if i + 1 < len(lines) else "")
                if val and not re.search(r"\d", val) and re.search(r"[A-Za-z]{2}", val):
                    return val, ln["conf"], ln["text"]
        return None
    sur, giv = after(r"surname|last\s*name|family\s*name"), after(r"given\s*names?|first\s*names?")
    if not sur:
        return []
    name = " ".join(x for x in [giv[0] if giv else "", sur[0]] if x)
    conf = min(sur[1], giv[1] if giv else sur[1])
    return [_sugg(f"{role}_name", name, conf, pno, doc_label, f"{sur[2]} / {giv[2] if giv else ''}", method,
                  note="Joined from the Surname and Given names boxes: check the order and spelling.")]


def _other_id_number(lines: list[dict], role: str, pno: int, doc_label: str, method: str) -> list[dict]:
    """Passport / ID number next to a label, for documents without machine-readable lines."""
    is_passport = any("passport" in ln["text"].lower() for ln in lines)
    for idx, ln in enumerate(lines):
        m = _ID_NO_LABEL.search(english(ln["text"]))
        raw, snip, conf = (m.group(1), ln["text"], ln["conf"]) if m else (None, ln["text"], ln["conf"])
        if not m and re.search(r"(?i)(passport|document|card|id)\s*(no\.?|number)\s*$", ln["text"]) \
                and idx + 1 < len(lines):
            raw, snip = lines[idx + 1]["text"], f"{ln['text']} / {lines[idx + 1]['text']}"
            conf = min(conf, lines[idx + 1]["conf"]) * 0.9
        if not raw:
            continue
        value = english(raw).strip()
        if domain.other_id_problem(value):
            continue
        s = _sugg(f"{role}_eid", value, conf, pno, doc_label, snip, method,
                  note="Found next to a number label. Choose the document type and country if needed.")
        s.update({"id_type": "other", "id_doc": "passport" if is_passport else "national_id"})
        return [s]
    return []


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
        ocr = method != "pdf-text" and (method != "pdf-text+ocr" or v["conf"] < 1.0)
        if ocr:
            note = (note + " " if note else "") + "Read from a photo or scan: check it against the document."
        if v.get("faint"):
            note = (note + " " if note else "") + "Printed faintly: check every character against the document."
        if v.get("mixed"):
            note = (note + " " if note else "") + ("Part of this may be faint background print (such as a watermark)"
                                                   " read together with the value: check where the value ends.")
        if value in (None, ""):
            if ocr and v["conf"] < 0.6 and not v.get("faint"):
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
            out += _match_labels([ln for ln in lines if not ln.get("mrz")], _role_labels(role, doc_type), pno,
                                 doc_label, method)
            if doc_type in ("emirates_id", "passport"):
                found, has_mrz = _mrz_suggestions(lines, role, doc_type, pno, doc_label, method)
                out += found
                if doc_type == "emirates_id" and role in ("lessor", "tenant"):
                    for ln in lines:
                        if ln.get("mrz"):
                            continue
                        eid = normalise_eid(ln["text"])
                        if eid:
                            s = _sugg(f"{role}_eid", eid, ln["conf"], pno, doc_label, ln["text"], method,
                                      match="pattern")
                            s["id_type"] = "emirates_id"
                            out.append(s)
                            break
                plain = [ln for ln in lines if not ln.get("mrz")]
                if doc_type == "passport" and not any(x["field"] == f"{role}_name" for x in found):
                    out += _surname_given(plain, role, pno, doc_label, method)
                if doc_type == "passport" and role in ("lessor", "tenant") and \
                        not any(x["field"] == f"{role}_eid" for x in found):
                    out += _other_id_number(plain, role, pno, doc_label, method)
        elif doc_type == "tenancy_contract" and (boxed := read_page(page)) is not None \
                and any(not k.startswith("_") for k in boxed["fields"]):
            out += _box_suggestions(boxed, pno, doc_label, method)
        elif doc_type in LABELS:
            # Pairing by position first; reading order only for the fields that didn't pair.
            by_row = _match_rows(page.get("words") or [], LABELS[doc_type], pno, doc_label, method)
            paired = {x["field"] for x in by_row}
            out += by_row + [x for x in _match_labels(lines, LABELS[doc_type], pno, doc_label, method)
                             if x["field"] not in paired]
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
