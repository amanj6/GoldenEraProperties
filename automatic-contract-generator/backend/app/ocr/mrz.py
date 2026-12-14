"""Machine-readable zone (MRZ) of passports and ID cards from any country (ICAO 9303).

* TD3: passports, two lines of 44 characters.
* TD1: ID cards (including the back of the Emirates ID), three lines of 30 characters.

The printed check digits are used to catch misreads, and to correct the usual OCR confusions
(O/0, I/1, S/5, B/8 ...) when exactly one correction makes a check digit match. Nothing is
invented: a value whose check digit can't be made to match is reported as unchecked.
"""
from __future__ import annotations

import itertools
import re

_W = (7, 3, 1)
_TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "U": "0", "I": "1", "L": "1", "T": "1", "Z": "2", "S": "5",
             "G": "6", "B": "8", "A": "4"}
_TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B", "4": "A"}
_SWAPS = {**_TO_DIGIT, **_TO_LETTER}


def _val(c: str) -> int:
    if c.isdigit():
        return int(c)
    if "A" <= c <= "Z":
        return ord(c) - 55
    return 0


def check_digit(s: str) -> str:
    return str(sum(_val(c) * _W[i % 3] for i, c in enumerate(s)) % 10)


def _clean(line: str) -> str:
    t = line.upper().replace(" ", "").replace("«", "<").replace("‹", "<")
    return re.sub(r"[^A-Z0-9<]", "<", t)


def _looks_mrz(raw: str) -> bool:
    t = raw.replace(" ", "")
    if len(t) < 26:
        return False
    ok = sum(1 for c in t if c.isupper() or c.isdigit() or c in "<«‹")
    # A full line (e.g. line 1 of an ID card) can have no "<" filler at all.
    return ok / len(t) > 0.9


def _fit(line: str, n: int) -> str:
    return (line + "<" * n)[:n]


def _digits(s: str) -> str:
    return "".join(_TO_DIGIT.get(c, c) for c in s)


def _letters(s: str) -> str:
    return "".join(_TO_LETTER.get(c, c) for c in s)


def _checked(value: str, digit: str, numeric: bool = False) -> tuple[str, bool]:
    """Return (value, ok). Tries single and double swaps of look-alike characters."""
    digit = _digits(digit)
    if numeric:
        value = _digits(value)
    if check_digit(value) == digit:
        return value, True
    spots = [i for i, c in enumerate(value) if c in _SWAPS]
    for n in (1, 2):
        fixes = []
        for idx in itertools.combinations(spots, n):
            cand = list(value)
            for i in idx:
                cand[i] = _SWAPS[cand[i]]
            cand = "".join(cand)
            if check_digit(cand) == digit:
                fixes.append(cand)
        if len(fixes) == 1:
            return fixes[0], True
        if fixes:
            break  # more than one fix matches: don't guess
    return value, False


def _name(field: str) -> tuple[str, str]:
    f = _letters(field)
    f = re.sub(r"(?:<[<KCLE]{2,})+$", "", f)  # filler at the end, often misread as K/C/L/E
    surname, _, given = f.partition("<<")
    clean = lambda s: " ".join(x for x in re.split(r"<+", s) if x)
    return clean(surname), clean(given)


def _date(yymmdd: str) -> str | None:
    if not re.fullmatch(r"\d{6}", yymmdd):
        return None
    return yymmdd


def find(lines: list[str]) -> dict | None:
    """Find and parse an MRZ among OCR text lines. Returns None if there is none."""
    cand = [(i, _clean(t)) for i, t in enumerate(lines) if _looks_mrz(t)]
    # TD3 (passport): two lines of about 44, the first starting with P.
    for (i, a), (j, b) in zip(cand, cand[1:]):
        if j == i + 1 or j == i + 2:
            # OCR often squeezes the long <<<< filler runs, so line 1 may come out short; line 2's
            # fields sit in its first 28 characters, before any filler.
            if a.startswith("P") and "<<" in a and 28 <= len(a) <= 48 and 30 <= len(b) <= 48 \
                    and re.match(r"[A-Z0-9<]{9}[0-9OQDISBZG][A-Z<]{3}", b):
                return _td3(_fit(a, 44), _fit(b, 44))
    # Passport line 2 on its own (line 1 lost): number, nationality and dates are still usable.
    for _, b in cand:
        if 30 <= len(b) <= 48 and re.match(r"[A-Z0-9<]{9}[0-9OQDISBZG][A-Z<]{3}[0-9OQDISBZG]{6}", b):
            r = _td3("P<" + "<" * 42, _fit(b, 44))
            if r["number_ok"]:
                r.update({"surname": "", "given": "", "issuer": r["nationality"], "raw": _fit(b, 44)})
                return r
    # TD1 (ID card): three lines of about 30, the first starting with I, A or C.
    for (i, a), (j, b), (k, c) in zip(cand, cand[1:], cand[2:]):
        if a[:1] in "IAC" and all(27 <= len(x) <= 33 for x in (a, b, c)) and k - i <= 4 \
                and (a + b + c).count("<") >= 4:
            return _td1(_fit(a, 30), _fit(b, 30), _fit(c, 30))
    return None


def _td3(l1: str, l2: str) -> dict:
    number, ok_no = _checked(l2[0:9], l2[9])
    birth, ok_birth = _checked(l2[13:19], l2[19], numeric=True)
    expiry, ok_exp = _checked(l2[21:27], l2[27], numeric=True)
    surname, given = _name(l1[5:44])
    return {
        "format": "TD3", "doc": "passport", "issuer": _letters(l1[2:5]).replace("<", ""),
        "nationality": _letters(l2[10:13]).replace("<", ""),
        "number": number.replace("<", ""), "number_ok": ok_no,
        "surname": surname, "given": given,
        "birth": _date(birth) if ok_birth else None, "expiry": _date(expiry) if ok_exp else None,
        "checks_ok": ok_no and ok_birth and ok_exp,
        "raw": f"{l1}\n{l2}",
    }


def _td1(l1: str, l2: str, l3: str) -> dict:
    number, ok_no = _checked(l1[5:14], l1[14])
    optional = l1[15:30].replace("<", "")
    birth, ok_birth = _checked(l2[0:6], l2[6], numeric=True)
    expiry, ok_exp = _checked(l2[8:14], l2[14], numeric=True)
    surname, given = _name(l3)
    issuer = _letters(l1[2:5]).replace("<", "")
    out = {
        "format": "TD1", "doc": "national_id", "issuer": issuer,
        "nationality": _letters(l2[15:18]).replace("<", ""),
        "number": number.replace("<", ""), "number_ok": ok_no,
        "surname": surname, "given": given,
        "birth": _date(birth) if ok_birth else None, "expiry": _date(expiry) if ok_exp else None,
        "checks_ok": ok_no and ok_birth and ok_exp,
        "raw": f"{l1}\n{l2}\n{l3}",
    }
    # The Emirates ID keeps its 15-digit ID number (784-...) in the optional data of line 1.
    if issuer == "ARE":
        digits = _digits(optional)
        m = re.search(r"784\d{12}", digits)
        if m:
            e = m.group(0)
            out["emirates_id"] = f"{e[:3]}-{e[3:7]}-{e[7:14]}-{e[14]}"
    return out


def full_name(m: dict) -> str:
    return " ".join(x for x in (m.get("given"), m.get("surname")) if x).strip()


# ICAO / ISO 3166 three-letter codes used on passports and ID cards.
COUNTRIES = {
    "AFG": "Afghanistan", "ALB": "Albania", "DZA": "Algeria", "AGO": "Angola", "ARG": "Argentina",
    "ARM": "Armenia", "AUS": "Australia", "AUT": "Austria", "AZE": "Azerbaijan", "BHR": "Bahrain",
    "BGD": "Bangladesh", "BLR": "Belarus", "BEL": "Belgium", "BOL": "Bolivia", "BIH": "Bosnia and Herzegovina",
    "BRA": "Brazil", "BGR": "Bulgaria", "KHM": "Cambodia", "CMR": "Cameroon", "CAN": "Canada", "CHL": "Chile",
    "CHN": "China", "COL": "Colombia", "HRV": "Croatia", "CUB": "Cuba", "CYP": "Cyprus", "CZE": "Czechia",
    "DNK": "Denmark", "DJI": "Djibouti", "ECU": "Ecuador", "EGY": "Egypt", "ERI": "Eritrea", "EST": "Estonia",
    "ETH": "Ethiopia", "FIN": "Finland", "FRA": "France", "GEO": "Georgia", "D": "Germany", "DEU": "Germany",
    "GHA": "Ghana", "GRC": "Greece", "HKG": "Hong Kong", "HUN": "Hungary", "ISL": "Iceland", "IND": "India",
    "IDN": "Indonesia", "IRN": "Iran", "IRQ": "Iraq", "IRL": "Ireland", "ISR": "Israel", "ITA": "Italy",
    "CIV": "Côte d'Ivoire", "JAM": "Jamaica", "JPN": "Japan", "JOR": "Jordan", "KAZ": "Kazakhstan",
    "KEN": "Kenya", "KOR": "South Korea", "PRK": "North Korea", "KWT": "Kuwait", "KGZ": "Kyrgyzstan",
    "LVA": "Latvia", "LBN": "Lebanon", "LBY": "Libya", "LTU": "Lithuania", "LUX": "Luxembourg",
    "MKD": "North Macedonia", "MDG": "Madagascar", "MYS": "Malaysia", "MDV": "Maldives", "MLT": "Malta",
    "MRT": "Mauritania", "MUS": "Mauritius", "MEX": "Mexico", "MDA": "Moldova", "MNG": "Mongolia",
    "MNE": "Montenegro", "MAR": "Morocco", "MMR": "Myanmar", "NPL": "Nepal", "NLD": "Netherlands",
    "NZL": "New Zealand", "NGA": "Nigeria", "NOR": "Norway", "OMN": "Oman", "PAK": "Pakistan",
    "PSE": "Palestine", "PAN": "Panama", "PER": "Peru", "PHL": "Philippines", "POL": "Poland",
    "PRT": "Portugal", "QAT": "Qatar", "ROU": "Romania", "RUS": "Russia", "RWA": "Rwanda",
    "SAU": "Saudi Arabia", "SEN": "Senegal", "SRB": "Serbia", "SYC": "Seychelles", "SGP": "Singapore",
    "SVK": "Slovakia", "SVN": "Slovenia", "SOM": "Somalia", "ZAF": "South Africa", "SSD": "South Sudan",
    "ESP": "Spain", "LKA": "Sri Lanka", "SDN": "Sudan", "SWE": "Sweden", "CHE": "Switzerland",
    "SYR": "Syria", "TWN": "Taiwan", "TJK": "Tajikistan", "TZA": "Tanzania", "THA": "Thailand",
    "TUN": "Tunisia", "TUR": "Türkiye", "TKM": "Turkmenistan", "UGA": "Uganda", "UKR": "Ukraine",
    "ARE": "United Arab Emirates", "GBR": "United Kingdom", "USA": "United States", "URY": "Uruguay",
    "UZB": "Uzbekistan", "VEN": "Venezuela", "VNM": "Vietnam", "YEM": "Yemen", "ZMB": "Zambia",
    "ZWE": "Zimbabwe", "UNO": "United Nations", "XXA": "Stateless", "XXB": "Refugee", "XXC": "Refugee",
}


def country(code: str) -> str:
    return COUNTRIES.get(code, code)
