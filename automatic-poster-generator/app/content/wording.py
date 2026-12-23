"""Narrow word lists for the property safeguards, and when two wordings count as the same.

The lists only notice contradictions with what a person answered. They never decide that an advert is fine: an unusual
phrase can be missed, so the answers and a person's comparison remain the real check. No AI, no internet."""
from __future__ import annotations

import re
import unicodedata

# ------------------------------------------------------------------ the same wording?

_PLAIN_EMOJI = dict.fromkeys(map(ord, "✨🏡🏠🏢🏙💫📍📞📱💬👉👇💛💙❤🙂😊👋\ufe0f\u200b\u200d\ufeff"), " ")      # decoration only; ❌ 🚫 ✅ and the like say something
_MARKS = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‐": "-", "‑": "-", "\u00a0": " ", "\u202f": " "})


def key(text) -> str:
    """The wording without mere formatting: capitals, spaces, decorative emoji and the full stop or exclamation mark that
    ends a line. Every letter, figure, comma, question mark, symbol and sentence break still counts."""
    text = unicodedata.normalize("NFC", str(text or "")).translate(_PLAIN_EMOJI).translate(_MARKS).casefold()
    lines = []
    for line in text.splitlines():
        line = re.sub(r"[.!]+(?=\s*$)", "", line)
        line = " ".join(re.sub(r"[.!]+(?=\s)", " | ", line).split())
        if line:
            lines.append(line)
    return "\n".join(lines)


# ------------------------------------------------------------------ what the words say

_NOT = r"(?:not|no|never|non|isn't|isn’t|aren't|aren’t)"
_YEAR = r"(20\d\d)"
_OFF_PLAN = re.compile(r"\boff[\s-]?plan\b|\bunder[\s-]construction\b|\b(?:being|to be) (?:built|constructed)\b|\bnot yet (?:built|completed?|finished)\b|"
                       r"\b(?:expected|anticipated|estimated|upcoming|future) (?:handover|completion)\b|\b(?:handover|completion)(?: date)?\s*(?:is\s+)?(?:expected|soon|planned|upcoming)\b|"
                       r"قيد الإنشاء|قيد الانشاء|على الخارطة|على المخطط", re.I)
_DUE = re.compile(rf"\b(?:hand[\s-]?over|completion|complet(?:ed|es|ing)|delivery|ready|keys)\b[^.!?\n]{{0,28}}?\b{_YEAR}\b|\b(?:Q[1-4]|H[12])\s*{_YEAR}\s*(?:handover|completion|delivery)\b", re.I)
_READY = re.compile(r"\bready to move[\s-]*in\b|\bmove[\s-]*in (?:today|now|ready|immediately)\b|\b(?:completed|finished|ready) (?:building|project|property|home|apartment|villa|unit)s?\b|"
                    r"\b(?:immediate(?:ly)?|vacant) (?:available|occupancy|possession|on transfer)\b|جاهز(?:ة)? للسكن", re.I)


def _said(rx: re.Pattern, text: str) -> str | None:
    """The first match that is not denied right before it ("not off-plan")."""
    for m in rx.finditer(text):
        if not re.search(rf"\b{_NOT}[\s-]+(?:an?\s+|yet\s+)?$", text[max(0, m.start() - 14):m.start()], re.I):
            return " ".join(m.group(0).split())
    return None


def off_plan(text: str, year: int) -> str | None:
    """Words that say the home is still being built, or None. year: the present one."""
    for m in _DUE.finditer(text):
        if int(m.group(1) or m.group(2)) > year or (int(m.group(1) or m.group(2)) == year and not re.search(r"handed|completed", m.group(0), re.I)):
            return " ".join(m.group(0).split())
    return _said(_OFF_PLAN, text)


def finished(text: str) -> str | None:
    return _said(_READY, text)


_FEE = r"(?:dld|rera|registration|transfer|agency|service|admin\w*|booking|chiller|commission|maintenance|management|oqood)"
_OFFER = re.compile(
    r"\d\s?(?:%|per\s?cent)\s*(?:off\b|discount)|\b(?:discount\w*|waive\w*|cash\s?back|promotion\w*|promo|voucher|bonus|gift|rebate|giveaway)\b|\bfree\b(?! to\b)|"
    r"\bsave\s+(?:up to\s+)?(?:AED|Dhs?\.?|\d)|\bsavings? of (?:AED|Dhs?|\d)|"
    rf"\b{_FEE}\s*(?:fees?|charges?|costs?)?\s*(?:is |are |will be |fully )?(?:paid|covered|absorbed|borne|included|on us)\b|"
    rf"\b\d{{1,3}}\s?%\s*(?:of\s+)?(?:the\s+)?(?:dld|registration|transfer)\b|"
    rf"\b(?:no|zero|0\s?%)\s+(?:{_FEE}\b|interest|fees?\b|charges?\b|down[\s-]?payment|deposit)|"
    r"\b(?:limited|exclusive|special|launch|introductory|opening|one[\s-]time|seasonal|festive|ramadan|eid|summer|winter)[\s-]+(?:time[\s-]+)?(?:launch\s+)?(?:offers?|deals?|prices?|pricing|rates?)\b|"
    r"\b(?:early[\s-]?bird|launch price|reduced price|price (?:reduced|drop|cut|slashed)|prices? (?:reduced|slashed|dropped)|below market|hot deal|guaranteed (?:rent|return|rental)\w*)\b|"
    r"\b(?:golden visa|residen(?:ce|cy) visa|furniture|furnishings?|appliances|kitchen)\s*(?:package|pack)?\s*(?:is |are )?(?:included|with every|on us)\b|"
    r"\b(?:furniture|visa) package\b|خصم|تخفيض|مجان|هدية|عرض خاص|لفترة محدودة|إعفاء", re.I)


def extra(text: str) -> str | None:
    """Words that offer something beyond the price and an ordinary payment plan, or None."""
    m = _OFFER.search(text)
    return " ".join(m.group(0).split()) if m else None


_UNIT = re.compile(r"\b(?:units?|apartments?|apts?|flats?|villas?|town\s?houses?|penthouses?|studios?|offices?|shops?|plots?)\s*(?:no\.?|numbers?|nr\.?|#|:)?\s*"
                   r"(?P<n>(?:[A-Z]{1,2}-?)?\d{1,5}[A-Z]?\b(?![.,/]\d|\s?%|\s*-?\s*(?:bed|bath|br\b|bhk|room|sq|m2|m²|ft|storey|years?|minutes?|of\b))"
                   r"(?:\s*(?:,|&|and|/|to|-)\s*(?:[A-Z]{1,2}-?)?\d{2,5}[A-Z]?\b(?![.,/]\d|\s?%))*)", re.I)
_ONE = re.compile(r"(?:[A-Z]{1,2}-?)?\d{1,5}[A-Z]?\b", re.I)


def unit_key(v) -> str:
    return re.sub(r"[\s\-]", "", str(v or "")).upper()


def units(text: str) -> list[str]:
    """The unit numbers that the words name ("Unit 1204", "Apartments 101 and 102")."""
    return list(dict.fromkeys(unit_key(n) for m in _UNIT.finditer(text) for n in _ONE.findall(m["n"])))


# ------------------------------------------------------------------ typed only to fill a box

_NOTHING = {"tbc", "tba", "tbd", "na", "nil", "none", "null", "test", "unknown", "pending", "notapplicable", "notavailable", "tobeconfirmed", "tobeannounced", "tobeadvised", "sample", "example",
            "xxx", "location", "asabove", "same", "various", "seepermit", "dubai", "uae", "dubaiuae", "unitedarabemirates", "dubaiunitedarabemirates", "emirates", "theuae"}


def placeholder(v, number: bool = False) -> bool:
    """Is this something typed only to fill a required box (TBC, N/A, 00, 11, 123456)?"""
    text = str(v or "").casefold()
    letters = "".join(ch for ch in text if ch.isalpha())
    if not number:
        return len(letters) < 3 or letters in _NOTHING or len(set(letters)) == 1
    digits = "".join(ch for ch in text if ch.isdigit())
    return letters in _NOTHING or len(set(digits)) < 2 or (len(digits) > 2 and ("0123456789012345".startswith(digits) or "1234567890123456".startswith(digits)))
