"""The facts of a one-picture developer deal, and the caption made from them (Milestone 2A, Stage 1a).

Every fact is kept as wording printed on the flyer ("Starting from AED 1.2 million*"), never as a number the
app worked out, so a currency, a "from" or a condition cannot get lost on the way to the caption. This file
only handles text: no AI, no network, no database. Nothing here is a check by a person.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

# In the order the caption uses them. The project and developer names keep their own rules (app/deals.py).
LABELS = {"location": "location", "price": "price", "plan": "payment plan", "offer": "offer", "conditions": "conditions"}
FIELDS = tuple(LABELS)
MAX = {"location": 120, "price": 160, "plan": 160, "offer": 200, "conditions": 500}

_PHONE = re.compile(r"\+?\d(?:[\s\-().\u2010-\u2015]{0,3}\d){8,}|\+\s?\d[\d\s\-()]{6,}|\b800[\s\-]?\d{3,}\b|\b(?:600|800)[\s\-][A-Z]{3,}\b")
_EMAIL = re.compile(r"[^\s@]+\s?@\s?[^\s@]+\.[A-Za-z]{2,}")
_WEB = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w-]+\.(?:com|ae|net|org|io|me|co|link|ly|app|info|estate|properties)\b(?:/\S*)?|(?<!\w)@[A-Za-z][\w.]{2,}", re.I)
_REACH = re.compile(r"\b(?:whats\s?app|call|phone|tel|mobile|mob|contact|text|dm|e-?mail)\b\s*(?:us|me|now|today|on|at|:|no\b|number)", re.I)
_LICENCE = re.compile(r"\b(?:BRN|ORN|RERA (?:no|number|id))\b", re.I)
BROKER = re.compile(r"\b(?:commissions?|brokers?|brokerages?|co-?brok\w*|agents?|channel partners?|"
                    r"(?:push|inform|tell|share with|send to|update|call|bring) (?:your|all) (?:clients?|customers?|buyers?|investors?)|"
                    r"your (?:clients?|buyers?|investors?)|internal (?:use|only)|not for (?:public|clients?|customers?)|"
                    r"referral fees?|spiffs?)\b|عمول|وسيط|وسطاء|سمسار|سماسر", re.I)

_CUR = r"(?:AED|Dhs?\.?|dirhams?|USD|US\$|EUR|GBP|SAR|INR|QAR|[$€£₹]|د\.?\s?إ\.?)"
_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
_MULT = r"(?:thousand|k|million|mn|mil|m|billion|bn|b)\b"
_MONEY = re.compile(rf"(?<![A-Za-z])(?P<c1>{_CUR})\s?(?P<n1>{_NUM})\s?(?P<m1>{_MULT})?|(?P<n2>{_NUM})\s?(?P<m2>{_MULT})?\s?(?P<c2>{_CUR})(?!\w)", re.I)
_PCT = re.compile(r"(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?:%|٪|per\s?cent\b)", re.I)
_RATIO = re.compile(r"(?<![\d/.,])\d{1,2}(?:\s?/\s?\d{1,2}){1,4}(?![\d/])|(?<![\d:])\d0:\d0(?![\d:])")
_LIMIT = re.compile(r"\b(?:from|starting|starts|start|up to|as (?:low|little|much) as|approx(?:imately|\.)?|about|around|circa|over|"
                    r"more than|less than|under|below|above|minimum|min\.?|maximum|max\.?|only|selected|select|limited|subject to|"
                    r"excluding|excl\.?|including|incl\.?|per|gross|net|estimated|est\.?|indicative|on handover|post[- ]handover|"
                    r"before|until|till|if|when|except|plus)\b|[*†‡^]|ابتداء|تبدأ|يبدأ|حتى|تصل|يصل|لغاية", re.I)
_MARK = re.compile(r"\*+|†+|‡+|\^+|[¹²³⁴⁵]")
_SCALE = {"thousand": 10 ** 3, "k": 10 ** 3, "million": 10 ** 6, "mn": 10 ** 6, "mil": 10 ** 6, "m": 10 ** 6,
          "billion": 10 ** 9, "bn": 10 ** 9, "b": 10 ** 9}


class FactError(ValueError):
    """A fact that may not go into a public caption, in plain words."""


def tidy(v, lines: bool = False) -> str:
    """Ordinary spaces and no invisible or direction-changing characters. With lines, line breaks stay."""
    t = unicodedata.normalize("NFC", v if isinstance(v, str) else "")
    t = "".join(ch if ch == "\n" and lines else " " if unicodedata.category(ch) in ("Cc", "Zs", "Zl", "Zp")
                else "" if unicodedata.category(ch) in ("Cf", "Co", "Cs", "Cn") else ch for ch in t)
    return "\n".join(x for x in (" ".join(ln.split()) for ln in t.split("\n")) if x)


def private(text: str) -> str | None:
    """"contact" or "broker" when the wording is not for customers, else None."""
    if _PHONE.search(_MONEY.sub(" ", text)) or _EMAIL.search(text) or _WEB.search(text) \
            or _REACH.search(text) or _LICENCE.search(text):
        return "contact"
    return "broker" if BROKER.search(text) else None


def clean(field: str, v) -> str:
    """One fact as a person typed it, checked. Empty is always fine: a missing fact is simply left out."""
    if field not in LABELS:
        raise FactError("That is not one of the deal’s details.")
    if v is not None and not isinstance(v, str):
        raise FactError(f"Please type the {LABELS[field]} as words.")
    t = tidy(v, lines=field == "conditions")
    if not t:
        return ""
    if len(t) > MAX[field]:
        raise FactError(f"The {LABELS[field]} is too long. Keep it under {MAX[field]} characters.")
    if re.search(r"[\[\]<>]", t):
        raise FactError(f"Please type the {LABELS[field]} without brackets, or leave it empty.")
    kind = private(t)
    if kind == "contact":
        raise FactError(f"The {LABELS[field]} has a contact detail in it. Leave that out: the app adds our own.")
    if kind == "broker":
        raise FactError(f"The {LABELS[field]} has wording meant for agents. Leave that out: customers will read this.")
    if field == "price" and re.search(r"\d", t) and not _MONEY.search(t):
        raise FactError("Add the currency to the price as it is printed, for example AED.")
    return t


# ------------------------------------------------------------------ the caption

def caption(project: str, dev: str, facts: dict | None = None) -> str:
    """The app's own words. With no facts it is exactly the neutral caption deals always had."""
    who = f"{project or '[Project name]'} by {dev or '[developer]'}"
    f = {k: (facts or {}).get(k) for k in FIELDS if (facts or {}).get(k)}
    if not f:
        return (f"{who} – ask us for the official details, current offer terms "
                "and payment plan.\n\nMessage us for more information.")
    lines = [who + (f", {f['location']}" if f.get("location") else "")]
    lines += [f[k] if name.lower() in f[k].lower() else f"{name}: {f[k]}" for k, name in (("price", "Price"), ("plan", "Payment plan"), ("offer", "Offer"), ("conditions", "Conditions")) if f.get(k)]
    return "\n".join(lines) + "\n\nAsk us for the official details and current terms.\n\nMessage us for more information."


# ------------------------------------------------------------------ do the caption and the facts agree?

def _amount(n: str, mult: str | None) -> str:
    try:
        return format((Decimal(n.replace(",", "")) * _SCALE.get((mult or "").lower(), 1)).normalize(), "f")
    except InvalidOperation:
        return n


def _currency(c: str) -> str:
    c = c.lower().rstrip(".")
    if c in ("aed", "dh", "dhs", "dirham", "dirhams") or "د" in c:
        return "AED"
    return {"us$": "USD", "$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}.get(c, c.upper())


# A caption someone wrote is not interpreted. Terms in it have to repeat the details as they are printed (another way
# of writing the same amount is fine), with only neutral words in the same clause. Anything else waits for
# a person, who can always have the caption made from the details again.

_SCALES = {"thousand", "million", "billion", "lakh", "lakhs", "crore", "crores"}
_MONEY_WORDS = {"aed", "dh", "dhs", "dirham", "dirhams", "usd", "eur", "gbp", "sar", "inr", "qar", "dollar", "dollars", "percent", "%", "$", "€", "£", "₹"}
# The only other words allowed in one clause with a price, payment plan or offer ...
_NEUTRAL = set("""a an the at in for with and by is are your our you we us this new get enjoy ask about message contact call here see available home homes apartment
    apartments villa villas townhouse townhouses property properties residence residences project development price prices priced payment plan offer offers conditions dubai""".split())
# ... and what may not be one of the two nearest words across a comma or a line break ("Up to" / "AED 1.2 million").
_ODD = set("""not no never without excluding except instead from up under over below above more less minimum min maximum max only fixed final exactly just around approximately
    approx nearly almost estimated average was were previously until till before after plus extra per between guaranteed all any every lowest save saving off or half double
    doubled twice negotiable reduced discounted each monthly yearly annually upwards onwards if unless subject + ~ ≈ < > ≤ ≥""".split())
_NEAR = {"near", "nearby", "close", "minutes", "minute", "mins", "min", "next", "opposite", "beside", "outside", "not"}
# Commercial words that may only stand in the caption as part of a printed detail.
_TERMS = set("""discount discounted waiver waived waive yield roi rental return instalment installment deposit handover dld fee cashback refund refundable free
    guaranteed guarantee mortgage finance financing commission tax vat booking bonus gift voucher profit income appreciation fixed lowest cheapest furnished
    negotiable half double pay paid nothing zero charge money earn grow extend extended extension ready visa""".split())
_HARMLESS = {("feel", "free"), ("ready", "to"), ("booking", "a"), ("any", "questions"), ("any", "question"), ("any", "time")}
_WIDER = {"all", "any", "every", "each", "entire", "whole"}      # with terms in the caption, these can cancel "selected units only"
_HOME_SIZE = re.compile(r"\b(?:studios?|bed(?:room)?s?|br|bhk)\b", re.I)
_ARABIC_TERMS = re.compile("رسوم|عائد|عوائد|مضمون|ضمان|خصم|مجان|ابتداء|حتى|بالمئة|بالمائة|مليون|ألف|درهم|دفعة|مقدم|تقسيط|أقساط|تسليم|عمول|مفروش|جاهز")
# Well-known areas; names on one line are the same place. A longer name is always recognised before a shorter one.
_AREAS = [n.split("/") for n in """downtown dubai/downtown;dubai marina/marina;palm jumeirah;palm jebel ali;jebel ali;jumeirah beach residence/jbr;business bay
    dubai creek harbour/creek harbour;dubai creek;dubai hills estate/dubai hills;jumeirah village circle/jvc;jumeirah village triangle/jvt
    jumeirah lakes towers/jumeirah lake towers/jlt;jumeirah;difc;city walk;bluewaters;arabian ranches;damac hills;dubai south;dubai islands
    dubai silicon oasis;al furjan;al barsha;barsha heights;meydan;sobha hartland;dubai harbour;emaar beachfront;motor city;dubai sports city;town square
    mirdif;deira;bur dubai;al jaddaf;umm suqeim;expo city;tilal al ghaf;international city;discovery gardens;arjan;dubailand;emirates hills
    sheikh zayed road;abu dhabi;sharjah;ajman;ras al khaimah""".replace("\n    ", ";").split(";")]

_TOKEN = re.compile(rf"(?P<money>{_MONEY.pattern})|(?P<pct>{_PCT.pattern})|(?P<ratio>{_RATIO.pattern})|(?<!\d)(?P<a>\d{{1,2}})\s?[-\u2010-\u2015]\s?(?P<b>\d{{1,2}})(?![\d,.%])|"
                    rf"(?P<big>(?P<n3>{_NUM})\s?(?P<m3>{_MULT}))|(?P<num>{_NUM})|(?P<word>[^\W\d_]+(?:['’][^\W\d_]+)?)|(?P<sym>[+~≈<>≤≥%$€£₹])|(?P<stop>[.,;|•!?()\n،؛؟])", re.I)
_OWN_NUMBERS = re.compile(r"(?<![\d.,])(?:\+|0)\d(?:[\s\-()]{0,2}\d){7,13}|\b(?:(?:dld|rera|advert|trakheesi)\s+)?(?:permit|orn|brn)\s*(?:number|no\.?|#)?\s*:?\s*\d+", re.I)
_ASK = re.compile(r"\b(ask|message|talk|know|learn|hear|enquire|inquire|details|more|speak)(\s+(?:to\s+)?us)?(\s+more)?\s+about\b", re.I)
_START = re.compile(r"\bstart(?:s|ing)?\s+(?:from|at)\b", re.I)


def _tokens(text: str) -> list[dict]:
    """The wording as comparable pieces: {key, kind, at, to, part, sentence}. Amounts have one spelling; part counts clauses."""
    same = lambda m: " " * len(m.group(0))      # noqa: E731  (positions stay those of the printed text)
    text = _OWN_NUMBERS.sub(same, _WEB.sub(same, _EMAIL.sub(same, text)))
    text = _START.sub(lambda m: "from".rjust(len(m.group(0))), _ASK.sub(same, text))
    out, part, sentence = [], 0, 0
    for m in _TOKEN.finditer(text):
        kind, at = m.lastgroup, m.start()
        if m["stop"]:
            part, sentence = part + 1, sentence + (m["stop"] in ".!?؟")
            continue
        if m["money"]:
            kind, key = "money", f"{_currency(m['c1'] or m['c2'])} {_amount(m['n1'] or m['n2'], m['m1'] or m['m2'])}"
        elif m["pct"]:
            kind, key = "pct", _amount(m["n"], None) + "%"
        elif m["ratio"]:
            kind, key = "ratio", re.sub(r"\s", "", m["ratio"]).replace(":", "/")
        elif m["a"]:
            if int(m["a"]) + int(m["b"]) == 100:
                kind, key = "ratio", f"{m['a']}/{m['b']}"
            else:
                out.append({"key": m["a"], "kind": "num", "at": at, "to": at + len(m["a"]), "part": part, "sentence": sentence})
                kind, key, at = "num", m["b"], m.start("b")
        elif m["big"]:
            kind, key = "big", _amount(m["n3"], m["m3"])
        elif m["num"]:
            kind, key = "num", _amount(m["num"], None)
        else:
            kind, key = ("word", m["word"].casefold()) if m["word"] else ("sym", m["sym"])
        out.append({"key": key, "kind": kind, "at": at, "to": m.end(), "part": part, "sentence": sentence})
    return out


def _places(want: list[str], toks: list[dict]) -> list[tuple[int, int]]:
    keys, n = [t["key"] for t in toks], len(want)
    return [(i, i + n) for i in range(len(keys) - n + 1) if keys[i:i + n] == want] if n else []


def _core(field: str, text: str) -> list[str]:
    """A detail without its own label: "60/40 payment plan" may be written "60/40"."""
    keys = [t["key"] for t in _tokens(text)]
    label = {"price": [["price"], ["prices"]], "plan": [["payment", "plan"], ["plan"]], "offer": [["offer"]], "conditions": [["conditions"]]}.get(field, [])
    for w in label:
        if len(keys) > len(w) and any(re.search(r"\d", k) for k in keys):
            keys = keys[len(w):] if keys[:len(w)] == w else keys[:-len(w)] if keys[-len(w):] == w else keys
    return keys


_AGAIN = " Repeat the details as they are printed, or make the caption from them again."


def differs(project: str, dev: str, facts: dict | None, words: str, end: str | None = None) -> str | None:
    """Why the caption and the stored facts do not agree, or None. Leaving a fact out is fine; so is another way of
    writing the same amount. Deals without facts are not asked. end is the last day a person confirmed."""
    f = {k: v for k, v in (facts or {}).items() if k in LABELS and v}
    if not f:
        return None
    if end:
        for line in "\n".join(f.values()).split("\n"):
            printed = end_date(line) if _DEADLINE.search(line) else None
            if printed and printed != end:
                return f"The details say “{line[:120]}”, which is not the end date that was answered. Correct whichever is wrong."
    if words == caption(project, dev, f):
        return None
    toks, terms_said, price_said = _tokens(words), False, False
    said = lambda a, b: " ".join(words[toks[a]["at"]:toks[b - 1]["to"]].split())      # noqa: E731
    mask: list[str | None] = [None] * len(toks)
    for kind, names in (("place", [f.get("location")]), ("name", [project, dev])):
        for n in filter(None, names):
            for a, b in _places([t["key"] for t in _tokens(n)], toks):
                mask[a:b] = [kind] * (b - a)
    spots = []
    for k in ("price", "plan", "offer", "conditions"):
        for line in (f.get(k) or "").split("\n"):
            for a, b in _places(_core(k, line), toks):
                spots.append((a, b, k != "conditions"))
                terms_said, price_said = terms_said or k != "conditions", price_said or k == "price"
    for a, b, _ in spots:
        mask[a:b] = ["fact"] * (b - a)
    amounts = {t["key"] for v in (project, dev, *f.values()) for t in _tokens(v or "")}
    for i, t in enumerate(toks):
        if mask[i]:
            continue
        number, after_price = t["kind"] == "num", any(x["key"] in ("price", "prices", "priced") for x in toks[max(0, i - 2):i])
        if t["kind"] in ("money", "pct", "ratio", "big") or t["key"] in _SCALES | _MONEY_WORDS or \
                (number and (after_price or (len(t["key"].split(".")[0]) >= 4 and not re.fullmatch(r"20\d\d", t["key"])))):
            if t["key"] in amounts:
                return f"The caption uses “{said(i, i + 1)}” in another way than the details do.{_AGAIN}"
            return f"The caption says “{said(i, i + 1)}”, which is not in the details of this deal.{_AGAIN}"
    beside = {toks[i]["part"] for a, b, term in spots if term for i in range(a, b)}
    for i, t in enumerate(toks):
        if mask[i]:
            continue
        w, next_word = t["key"], toks[i + 1]["key"] if i + 1 < len(toks) else ""
        if t["part"] in beside and w not in _NEUTRAL:
            return f"The caption puts “{said(i, i + 1)}” beside a price, payment plan or offer, which the details do not.{_AGAIN}"
        if (w, next_word) in _HARMLESS or (i and (toks[i - 1]["key"], w) in _HARMLESS):
            continue
        if terms_said and (w in _WIDER or (_HOME_SIZE.fullmatch(w) and price_said and not _HOME_SIZE.search(" ".join(f.values())))):
            return f"The caption adds “{said(max(0, i - 1), i + 1)}” to the terms, which the details do not say.{_AGAIN}"
        term = (w in _TERMS or w.removesuffix("s") in _TERMS or _ARABIC_TERMS.search(w) or (w == "down" and next_word == "payment")
                or (w == "move" and next_word in ("in", "into")))
        if term:
            return f"The caption adds “{said(i, i + 1)}”, which the details do not say like that.{_AGAIN}"
    for a, b, _ in spots:
        for near in ([a - 1, a - 2], [b, b + 1]):
            for i in near:
                if not 0 <= i < len(toks) or mask[i] or toks[i]["sentence"] != toks[a if i < a else b - 1]["sentence"] or toks[i]["part"] != toks[near[0]]["part"]:
                    break
                if toks[i]["key"] in _ODD:
                    return f"In the caption, “{said(min(i, a), max(i + 1, b))}” says something else than the details.{_AGAIN}"
    return _elsewhere(f, words, toks, mask) or _other_day(f, words, end) or _unconditioned(f, words, toks, terms_said)


def _areas(keys: list[str]) -> list[tuple[int, int, int]]:
    """(which area, first piece, end) for every well-known area named."""
    keys, out = list(keys), []
    for n, which in sorted(((name.split(), i) for i, names in enumerate(_AREAS) for name in names), key=lambda x: -len(x[0])):
        for i in range(len(keys) - len(n) + 1):
            if keys[i:i + len(n)] == n:
                keys[i:i + len(n)] = [""] * len(n)
                out.append((which, i, i + len(n)))
    return out


def _elsewhere(f: dict, words: str, toks: list[dict], mask: list) -> str | None:
    """Another well-known area than the stored location, or the location only as something nearby."""
    if not f.get("location"):
        return None
    for i, m in enumerate(mask):
        if m == "place" and any(t["key"] in _NEAR and toks[toks.index(t) + 1]["key"] != "miss" and t["part"] == toks[i]["part"] for t in toks[max(0, i - 3):i]):
            return f"The caption does not give the location as “{f['location']}”.{_AGAIN}"
    known = {w for v in f.values() for w, _, _ in _areas([t["key"] for t in _tokens(v)])}
    for w, a, b in _areas(["" if m == "name" else t["key"] for t, m in zip(toks, mask)]):
        if w not in known:
            return f"The caption names “{words[toks[a]['at']:toks[b - 1]['to']]}”, but the location in the details is “{f['location']}”.{_AGAIN}"
    return None


def _days(text: str) -> list[tuple[str, set]]:
    """Every date with a month and a day: (as printed, what it can mean as (year or None, month, day))."""
    out = [(m.group(0), {(int(m[3]) if m[3] else None, _MONTHS[m[2][:3].lower()], int(m[1]))}) for m in _DAY_MONTH.finditer(text)]
    out += [(m.group(0), {(int(m[3]) if m[3] else None, _MONTHS[m[1][:3].lower()], int(m[2]))}) for m in _MONTH_DAY.finditer(_DAY_MONTH.sub(" ", text))]
    out += [(m.group(0), {(int(m[1]), int(m[2]), int(m[3]))}) for m in _ISO.finditer(text)]
    for m in re.finditer(r"(?<![\d/.\-])(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d\d)(?![\d/])", text):
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        out.append((m.group(0), {(y, int(m[2]), int(m[1])), (y, int(m[1]), int(m[2]))}))
    return out


def _other_day(f: dict, words: str, end: str | None) -> str | None:
    """A date in the caption that is neither in the details nor the confirmed end date, when there is one to compare."""
    known = [d for v in f.values() for _, ds in _days(v) for d in ds] + ([tuple(int(x) for x in end.split("-"))] if end else [])
    same = lambda a, b: a[1:] == b[1:] and (a[0] == b[0] or None in (a[0], b[0]))      # noqa: E731
    for shown, ds in _days(words) if known else []:
        if not any(same(a, b) for a in ds for b in known):
            return f"The caption gives the date “{shown}”, which is not the date in the details or the end of the offer.{_AGAIN}"
    return None


def _unconditioned(f: dict, words: str, toks: list[dict], terms_said: bool) -> str | None:
    if not terms_said:
        return None
    lines = [_core("conditions", x) for x in (f.get("conditions") or "").split("\n")]
    if any(w and not _places(w, toks) for w in lines):
        return "The caption gives terms without the conditions in the details. Add the conditions to the words, or take the terms out."
    if not f.get("conditions") and marks("".join(f.get(k) or "" for k in ("price", "plan", "offer"))) - marks(words):
        return f"The caption leaves out the footnote sign in the details.{_AGAIN}"
    return None


# ------------------------------------------------------------------ wording that is safe to suggest

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\.?,?\s+(20\d\d)\b", re.I)
_MDY = re.compile(rf"\b{_MON}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b\.?(?:,?\s+(20\d\d)\b)?", re.I)
_MONTH_DAY = re.compile(rf"\b{_MON}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s?%)(?:,?\s+(20\d\d)\b)?", re.I)
_DEADLINE = re.compile(r"^(?!.*\b(?:hand\s?over|complet\w+|ready|from)\b).*\b(?:ends?|ending|expir\w+|until|till|valid|deadline|last day|before|by)\b", re.I)


def end_date(text: str) -> str | None:
    """The one full date in the wording, or None. A date without a year, or one like 05/01/2027 that can be read
    two ways, is never guessed."""
    found = [(y, _MONTHS[m[:3].lower()], d) for d, m, y in _DMY.findall(text)]
    found += [(y, _MONTHS[m[:3].lower()], d) for m, d, y in _MDY.findall(text)]
    found += _ISO.findall(text)
    days = set()
    for y, m, d in found:
        try:
            days.add(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            return None
    rest = _ISO.sub(" ", _MDY.sub(" ", _DMY.sub(" ", text)))
    if len(days) != 1 or re.search(r"\d{1,2}[/.\-]\d{1,2}", rest) or re.search(r"\b20\d\d\b", rest):
        return None
    return days.pop()


def limits(text: str) -> set[str]:
    """Words and signs that limit a claim, to notice when a suggestion lost one of them."""
    return {m.group(0).lower().rstrip(".") for m in _LIMIT.finditer(text)}


def marks(text: str) -> set[str]:
    """Footnote signs: each one needs its own printed condition."""
    return set(_MARK.findall(text))


def has_currency(text: str) -> bool:
    return bool(_MONEY.search(text))


def currencies(text: str) -> set[str]:
    return {_currency(m["c1"] or m["c2"]) for m in _MONEY.finditer(text)}
