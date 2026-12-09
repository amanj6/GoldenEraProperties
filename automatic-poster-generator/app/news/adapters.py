"""News source adapters.

Status of each source was checked from the build machine on 9 Dec 2026:

* The National – Business/Property RSS: public RSS, returned current property items. ENABLED.
* Khaleej Times – stories.rss: public RSS, current UAE news (filtered for property). ENABLED.
* Arabian Business – /feed: public WordPress RSS with many real-estate items. ENABLED.
* Google News RSS search: works, but it is an aggregator whose terms are not clearly
  meant for this use. DISABLED by default (opt-in in Settings).
* WAM (Emirates News Agency): its RSS feeds require a signed-in WAM account key. DISABLED.
* Dubai Land Department: no public news feed could be verified; individual DLD article
  pages *can* be added with "Paste a news link". DISABLED as a feed.
* Dubai Media Office: no public feed could be verified. DISABLED.

These are news publishers, not primary sources, except where a pasted link points to
an official site. The app only reads headline, date, link and the short summary the
publisher puts in its own RSS feed; it never copies article bodies or photos.
"""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from defusedxml import ElementTree as ET

USER_AGENT = "Mozilla/5.0 (compatible; GoldenEraPosterApp/1.0; RSS reader)"


@dataclass
class Article:
    url: str
    title: str
    publisher: str
    adapter: str
    published: datetime | None
    summary: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class SourceAdapter:
    id: str
    name: str
    publisher: str
    url: str
    trust: float              # 0..1, starting rule: official 1.0, established publisher ~0.7
    primary: bool = False
    default_enabled: bool = True
    note: str = ""
    kind: str = "rss"

    def fetch(self, client: httpx.Client, cache: dict | None = None) -> tuple[list[Article], dict]:
        """Returns (articles, http_meta). Uses conditional GET when we have an
        ETag/Last-Modified, so repeat checks are light on the publisher."""
        headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"}
        cache = cache or {}
        if cache.get("etag"):
            headers["If-None-Match"] = cache["etag"]
        if cache.get("last_modified"):
            headers["If-Modified-Since"] = cache["last_modified"]
        r = client.get(self.url, headers=headers, follow_redirects=True)
        meta = {"status": r.status_code, "etag": r.headers.get("etag"), "last_modified": r.headers.get("last-modified")}
        if r.status_code == 304:
            meta["not_modified"] = True
            return [], meta
        r.raise_for_status()
        return parse_feed(r.content, self), meta


ADAPTERS: list[SourceAdapter] = [
    SourceAdapter("thenational_property", "The National – Property", "The National",
                  "https://www.thenationalnews.com/arc/outboundfeeds/rss/category/business/property/?outputType=xml",
                  trust=0.75, note="Public RSS feed of the newspaper's property section. Verified working 9 Dec 2026."),
    SourceAdapter("khaleejtimes", "Khaleej Times – Latest", "Khaleej Times",
                  "https://www.khaleejtimes.com/stories.rss",
                  trust=0.7, note="Public RSS of latest stories; filtered for property topics. Verified working 9 Dec 2026."),
    SourceAdapter("arabianbusiness", "Arabian Business – Latest", "Arabian Business",
                  "https://www.arabianbusiness.com/feed",
                  trust=0.65, note="Public RSS feed; filtered for Dubai property topics. Verified working 9 Dec 2026."),
    SourceAdapter("googlenews", "Google News search (opt-in)", "Google News (various publishers)",
                  "https://news.google.com/rss/search?q=Dubai+real+estate+OR+%22Dubai+Land+Department%22&hl=en-AE&gl=AE&ceid=AE:en",
                  trust=0.5, default_enabled=False,
                  note="Aggregator feed. Off by default because its terms are not clearly meant for this kind of use. "
                       "Turn on only if you are comfortable with that."),
    SourceAdapter("wam", "WAM – Emirates News Agency", "WAM", "https://www.wam.ae/en/rss",
                  trust=1.0, primary=True, default_enabled=False, kind="unavailable",
                  note="WAM's RSS feeds need a signed-in WAM account key, so the app cannot read them. Not used."),
    SourceAdapter("dld", "Dubai Land Department", "Dubai Land Department", "https://dubailand.gov.ae/en/news-media/",
                  trust=1.0, primary=True, default_enabled=False, kind="unavailable",
                  note="No public DLD news feed could be verified. Add DLD news with 'Paste a news link' instead; DLD article pages are supported."),
    SourceAdapter("dubaimediaoffice", "Dubai Media Office", "Dubai Media Office", "https://www.mediaoffice.ae/en",
                  trust=1.0, primary=True, default_enabled=False, kind="unavailable",
                  note="No public feed could be verified at build time. Use 'Paste a news link' for its articles."),
]
ADAPTERS_BY_ID = {a.id: a for a in ADAPTERS}


# ------------------------------------------------------------------ parsing

_TAG = re.compile(r"<[^>]+>")


def clean_text(s: str | None, limit: int = 240) -> str:
    s = html.unescape(_TAG.sub(" ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + "…"
    return s


def fix_url(u: str) -> str:
    u = (u or "").strip()
    # Some feeds concatenate the site root twice, e.g. https://site.comhttps://site.com/x
    if u.count("http://") + u.count("https://") > 1:
        idx = max(u.rfind("https://"), u.rfind("http://"))
        u = u[idx:]
    return u


def normalize_url(u: str) -> str:
    parts = urlsplit(fix_url(u))
    q = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref"))]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower().removeprefix("www."), path, urlencode(q), ""))


def url_id(u: str) -> str:
    return hashlib.sha1(normalize_url(u).encode()).hexdigest()[:16]


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        d = None
    if d is None:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    # reject obviously wrong dates (in the future by > 2 days)
    if (d - datetime.now(timezone.utc)).days > 2:
        return None
    return d.astimezone(timezone.utc)


def _find(el, *names):
    for n in names:
        found = el.find(n)
        if found is not None:
            return found
    return None


def parse_feed(content: bytes, adapter: SourceAdapter) -> list[Article]:
    root = ET.fromstring(content)
    out: list[Article] = []
    atom = "{http://www.w3.org/2005/Atom}"
    items = root.findall(".//item")
    if items:
        for it in items:
            title = clean_text(it.findtext("title"), 300)
            link = fix_url(it.findtext("link") or "")
            if not title or not link.startswith("http"):
                continue
            pub = parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
            src = it.find("source")
            publisher = adapter.publisher
            if adapter.id == "googlenews" and src is not None and src.text:
                publisher = src.text.strip()
                title = re.sub(r"\s+-\s+" + re.escape(publisher) + r"$", "", title)
            out.append(Article(url=link, title=title, publisher=publisher, adapter=adapter.id, published=pub,
                               summary=clean_text(it.findtext("description"))))
        return out
    for en in root.findall(f".//{atom}entry"):
        title = clean_text(en.findtext(f"{atom}title"), 300)
        link_el = _find(en, f"{atom}link[@rel='alternate']", f"{atom}link")
        link = fix_url(link_el.get("href") if link_el is not None else "")
        if not title or not link.startswith("http"):
            continue
        pub = parse_date(en.findtext(f"{atom}published") or en.findtext(f"{atom}updated"))
        out.append(Article(url=link, title=title, publisher=adapter.publisher, adapter=adapter.id, published=pub,
                           summary=clean_text(en.findtext(f"{atom}summary"))))
    return out


# --------------------------------------------------------------- relevance

DUBAI_TERMS = ["dubai", "dld", "rera", "emaar", "nakheel", "damac", "sobha", "azizi", "meraas", "deira", "jumeirah",
               "dubai marina", "business bay", "jvc", "palm jumeirah", "dubai south", "expo city", "dubai hills",
               "al maktoum", "mohammed bin rashid", "dubai creek", "ejari", "binghatti", "ellington", "omniyat"]
UAE_TERMS = ["uae", "emirates", "emirati", "gcc"]
PROPERTY_TERMS = ["property", "properties", "real estate", "off-plan", "off plan", "apartment", "apartments", "villa",
                  "villas", "townhouse", "townhouses", "rent", "rents", "rental", "rentals", "tenant", "tenants",
                  "landlord", "landlords", "housing", "mortgage", "mortgages", "developer", "developers",
                  "land department", "tenancy", "service charge", "service charges", "handover", "residential",
                  "freehold", "realty", "brokerage", "home prices", "homebuyers", "home buyers", "property market",
                  "transactions", "ejari"]
INFRA_TERMS = ["metro", "rta", "road", "airport", "transport", "tram", "bridge", "infrastructure", "masterplan",
               "master plan", "community", "school", "hospital", "blue line", "route 2020", "etihad rail"]
ECON_TERMS = ["economy", "gdp", "population", "foreign direct investment", "fdi", "investors"]


def _hits(text: str, terms: list[str]) -> int:
    return sum(1 for t in terms if re.search(r"\b" + re.escape(t) + r"\b", text))


def relevance(title: str, summary: str = "") -> tuple[float, str]:
    """Starting rule (editable later): returns (score 0..1, category). It does NOT
    look at whether news is positive or negative; adverse stories are kept."""
    text = f"{title} {summary}".lower()
    dubai = _hits(text, DUBAI_TERMS)
    uae = _hits(text, UAE_TERMS)
    prop = _hits(text, PROPERTY_TERMS)
    infra = _hits(text, INFRA_TERMS)
    econ = _hits(text, ECON_TERMS)
    title_l = title.lower()
    score = 0.0
    if dubai:
        score += 0.35 + 0.05 * min(dubai, 3)
    elif uae:
        score += 0.15
    if prop:
        score += 0.35 + 0.05 * min(prop, 3)
    if infra:
        score += 0.2
    if econ:
        score += 0.08
    if any(t in title_l for t in ("dubai", "property", "real estate", "rent", "off-plan", "housing")):
        score += 0.1
    if "abu dhabi" in text and not dubai:
        score -= 0.15
    category = "property" if prop else ("infrastructure" if infra else ("economy" if econ else "other"))
    if not (dubai or uae):
        score = min(score, 0.25)
    if not (prop or infra or econ):
        score = min(score, 0.4)   # must be about property, infrastructure or the economy
    return max(0.0, min(1.0, score)), category
