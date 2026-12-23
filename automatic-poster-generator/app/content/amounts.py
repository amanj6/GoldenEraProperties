"""Amounts of money in ordinary posts, and whether the words beside them explain what they are.

This works the other way round from a list of suspicious phrases: every price counts as the price of a property unless
its own sentence says that it is a fee, an average, an example or a count. An unusual currency, order or name therefore
makes the app stricter, never more lenient. No AI, no internet."""
from __future__ import annotations

import re
import unicodedata

_SIGNS = "".join(c for c in map(chr, range(0x24, 0x3000)) if unicodedata.category(c) == "Sc") + "\u20c3"      # every currency sign, the new dirham sign too
_CODES = ("AED|Dhs?|USD|EUR|GBP|SAR|QAR|OMR|BHD|KWD|INR|PKR|BDT|LKR|CNY|RMB|HKD|SGD|JPY|KRW|RUB|CHF|CAD|AUD|NZD|ZAR|EGP|JOD|LBP|TRY|IRR|KZT|UAH|PLN|SEK|NOK|DKK|NGN|KES|BTC|ETH|USDT|"
          r"dirhams?|dollars?|euros?|pounds?|sterling|rupees?|riyals?|yuan|renminbi|yen|rou?bles?|francs?|bitcoins?|درهم|دراهم|دولار|يورو|ريال|د\.?\s?إ")
_CUR = rf"(?:[A-Z]{{0,2}}[{re.escape(_SIGNS)}]|(?<![^\W\d_])(?:{_CODES})(?![^\W\d_]))"
_MULT = r"(?:thousand|k|millions?|mn|mln|mil|mio|m|billions?|bn|b|lakhs?|lacs?|crores?|cr|ألف|مليون|مليار)"
_NUM = r"(?<![\d.,])(?:\d{1,3}(?:[,.'’ ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)(?!\d)"
_WORDED = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|lakhs?|crores?)"
_AFTER = r"(?![^\W\d_]|\d)"
_AMOUNT = re.compile(
    rf"(?P<c1>{_CUR})\.?\s*(?P<n1>{_NUM})(?:\s*(?P<m1>{_MULT}){_AFTER})?|"
    rf"(?P<n2>{_NUM})(?:\s*(?P<m2>{_MULT}))?\s*(?P<c2>{_CUR})|"
    rf"(?P<n3>{_NUM})(?:\s*(?P<m3>{_MULT}){_AFTER})?|"
    rf"(?P<w1>{_CUR}\s*\b{_WORDED}\b|\b{_WORDED}\s+{_CUR})|(?P<w2>\b{_WORDED}\s+(?:million|lakh|crore)\b)", re.I)
_SCALE = {"th": 10 ** 3, "k": 10 ** 3, "ألف": 10 ** 3, "la": 10 ** 5, "cr": 10 ** 7, "b": 10 ** 9, "مليار": 10 ** 9}
BIG = 50_000                    # a number this large without a currency is read as a price, unless it counts something
_NOT_WORDS = re.compile(r"https?://\S+|\S+@\S+|(?<![\d.,])(?:\+|0)\d(?:[\s\-()]{0,2}\d){7,13}|\b(?:permit|orn|brn|ref(?:erence)?|licen[cs]e|p\.?\s?o\.?\s?box)\s*(?:number|no\.?|#)?\s*:?\s*\d+", re.I)

_BREAK = re.compile(r"[.!?؟](?=\s|$)|[\n;•·|]")
_TOKEN = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?|[^\s\w]")
# What may stand between a price and the word that explains it. Anything else, such as a name, breaks the link.
_LINK = set("a an the of is are was at about around up to over under from start starts starting usually often can be may cost costs for in as plus or and per your this that : = ( ~ - –".split())
_KIND_OF = set("admin agency registration transfer service trustee booking processing annual yearly monthly security refundable typical small fixed government bank dld ejari chiller valuation survey".split())
_COST = {"fee", "fees", "charge", "charges", "deposit", "deposits", "tax", "taxes", "vat", "commission", "salary", "salaries", "income", "budget", "loan", "loans", "mortgage", "mortgages", "instalment", "instalments",
         "installment", "installments", "threshold", "fine", "fines", "penalty", "penalties", "insurance", "رسوم", "عمولة"}
_BORROWED, _GOES_ON = {"mortgage", "mortgages", "loan", "loans"}, {"is", "of", "at", "over", "with", "means", "and", ",", ")"}
_FREE = {"no", "zero", "without", "free", "low", "lowest", "reduced", "waived", "half", "not", "never"}
_STUDY = re.compile(r"\b(?:averages?|averaged|median|index|transactions?|e\.g|for example|example|population|market (?:value|volume|size))\b|متوسط", re.I)
_MOVED = re.compile(r"\b(?:rose|risen|fell|fallen|grew|grown|increased|declined|climbed|slipped)\b", re.I)
_THAN = re.compile(r"\b(?:than|below|above|under|beats?)\s+(?:the\s+)?(?:market\s+)?(?:averages?|median|market)\b", re.I)
_IS_STUDY = re.compile(r"\s*(?:(?:is|was|were|of|in|worth of)\s+)?(?:the\s+|an?\s+)?(?:\w+\s+)?(?:averages?|median|transactions?)\b", re.I)
_RULE = re.compile(r"\bvisas?\b.*\b(?:needs?|must|requires?|required|minimum|at least)\b|\b(?:loans?|mortgages?|lenders?|banks?)\b.*\b(?:under|over|above|below|up to|worth)\s*$", re.I | re.S)
_ON_OFFER = re.compile(r"\b(?:available|approved|ready|included|welcome)\b", re.I)
_RENT = re.compile(r"\s*(?:/-)?\s*,?\s*(?:(?:per|a|an|each|/)\s*(?:year|month|annum|night|week)\b|yearly\b|monthly\b|annually\b|p\.?\s?[am]\b)", re.I)
# What a large number without a currency may count. Any other word leaves it a price.
_COUNTED = re.compile(r"\s*\+?\s*(?:[a-z]+\s+){0,2}?(?:residents?|people|inhabitants|visitors?|tourists?|guests|passengers?|jobs|workers|students|families|households|buyers|investors|owners|transactions?|sales|deals|homes|units|properties|"
                      r"sq\.?|sqft|sqm|square|trees|parking|trips|journeys|followers|times)\b", re.I)
_OFFERED = re.compile(r"\b(?:from|starting(?: at| from)?|starts?(?: at| from)?|only|just|now|asking)[\s:]*$", re.I)


def plain(text) -> str:
    """The same words with ordinary digits and spaces, without invisible characters, links, phone or licence numbers."""
    text = unicodedata.normalize("NFKC", str(text or "")).replace("٬", ",").replace("٫", ".")
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else "" if unicodedata.category(c) == "Cf" else c for c in text)
    return _NOT_WORDS.sub(" . ", text)


def _value(number: str, mult: str | None) -> float:
    n = re.sub(r"[,.'’ ](?=\d{3}(?:\D|$))", "", number) if re.fullmatch(r"\d{1,3}(?:[,.'’ ]\d{3})+(?:[.,]\d{1,2})?", number) and not mult else number
    try:
        v = float(n.replace("’", "").replace("'", "").replace(" ", "").replace(",", "." if mult else ""))
    except ValueError:
        return 0.0
    m = (mult or "").casefold()
    return v * next((s for k, s in _SCALE.items() if m.startswith(k)), 10 ** 6 if m else 1)


def _explains(tokens: list[str], reverse: bool) -> bool:
    """Does the nearest meaningful word say that this is a cost, and not one that is left out ("no fee")?"""
    toks = [t.casefold() for t in tokens]
    for i, t in enumerate(reversed(toks) if reverse else toks):
        if t in _COST:
            if not reverse and t in _BORROWED and toks[i + 1:] and toks[i + 1] not in _GOES_ON:
                return False                                     # "mortgage available", "for mortgage buyers"
            before = toks[:len(toks) - 1 - i][-2:] if reverse else toks[:i]
            return not set(before) & _FREE
        if i > 6 or t not in _LINK | _KIND_OF or (not reverse and t in ("plus", "and", "or")):
            return False
    return False


def _explained(text: str, m: re.Match) -> bool:
    currency = bool(m["c1"] or m["c2"] or m["w1"] or m["w2"])
    value = 0.0 if m["w1"] or m["w2"] else _value(m["n1"] or m["n2"] or m["n3"], m["m1"] or m["m2"] or m["m3"])
    if value >= 10 ** 9:                                         # no home costs a billion: a market total
        return True
    stops = [b.end() for b in _BREAK.finditer(text, 0, m.start())]
    head = text[stops[-1] if stops else 0:m.start()]
    back = len(stops) - 1
    while back >= 0 and not re.search(r"[^\W\d_]", re.sub(r"\b(?:price|from|now|only)\b", "", head, flags=re.I)):
        head = text[stops[back - 1] if back else 0:m.start()]    # a price on its own line belongs to the words before it
        back -= 1
    end = _BREAK.search(text, m.end())
    tail = text[m.end():end.start() if end else len(text)]
    if m["w2"] or not currency:
        if _COUNTED.match(tail):
            return True                                          # "250,000 new residents"
        if not m["w2"] and value < BIG and not (value >= 1000 and _RENT.match(tail)):
            return True
    if _explains(_TOKEN.findall(head), True) or _explains(_TOKEN.findall(tail), False):
        return True
    if _MOVED.search(head):
        return True
    if _OFFERED.search(head):
        return False
    if _RULE.search(head):                                       # a limit in a rule, not a home on offer
        return not _ON_OFFER.search(head + tail)
    return bool(_STUDY.search(_THAN.sub(" ", head)) or _IS_STUDY.match(tail))


def unexplained(text) -> str | None:
    """The first price that nothing beside it explains, as it is written, or None."""
    text = plain(text)
    return next((" ".join(m.group(0).split()) for m in _AMOUNT.finditer(text) if not _explained(text, m)), None)
