"""News refresh, local cache, transparent ranking and news drafts."""
from __future__ import annotations

import ipaddress
import json
import math
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from .. import config, db
from . import adapters as A

RELEVANCE_MIN = 0.55
MIN_INTERVAL_SECONDS = 60   # don't hit the same feed more than once a minute
_last_fetch: dict[str, float] = {}

# Tests replace this with an httpx.MockTransport.
TRANSPORT: httpx.BaseTransport | None = None


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)), transport=TRANSPORT)


def enabled_adapters(settings: dict) -> list[A.SourceAdapter]:
    overrides = settings.get("news_sources_enabled") or {}
    out = []
    for a in A.ADAPTERS:
        if a.kind == "unavailable":
            continue
        if overrides.get(a.id, a.default_enabled):
            out.append(a)
    return out


def sources_status(settings: dict) -> list[dict]:
    overrides = settings.get("news_sources_enabled") or {}
    cache = settings.get("_feed_cache") or {}
    last = db.one("SELECT * FROM news_refresh ORDER BY id DESC LIMIT 1")
    last_details = (last or {}).get("details") or {}
    out = []
    for a in A.ADAPTERS:
        out.append({
            "id": a.id, "name": a.name, "publisher": a.publisher, "url": a.url, "note": a.note,
            "available": a.kind != "unavailable", "primary": a.primary,
            "enabled": a.kind != "unavailable" and overrides.get(a.id, a.default_enabled),
            "last_result": (last_details.get("sources") or {}).get(a.id),
            "last_ok": (cache.get(a.id) or {}).get("last_ok"),
        })
    return out


def _store(art: A.Article, rel: float, category: str, now: str) -> bool:
    aid = A.url_id(art.url)
    existing = db.one("SELECT id FROM news_items WHERE id=?", (aid,))
    if existing:
        db.update("news_items", "id", aid, {"retrieved_at": now, "relevance": rel})
        return False
    # cross-source duplicate by headline
    nt = A.norm_title(art.title)
    for row in db.query("SELECT id, title FROM news_items WHERE retrieved_at > ?",
                        ((datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),)):
        if A.norm_title(row["title"]) == nt:
            return False
    db.insert("news_items", {
        "id": aid, "url": A.fix_url(art.url), "title": art.title, "publisher": art.publisher,
        "adapter": art.adapter, "published_at": art.published.isoformat() if art.published else None,
        "date_known": 1 if art.published else 0, "retrieved_at": now, "summary": art.summary,
        "category": category, "relevance": rel, "meta": art.meta or {},
    })
    return True


def refresh(settings: dict | None = None, *, force: bool = False) -> dict:
    """Fetch every enabled source now (with conditional requests) and cache results.
    Never raises: failures are reported per source."""
    settings = settings or db.get_settings()
    if config.PHONE_MODE:
        # The phone cannot read news websites by itself (they do not allow it from a
        # browser), so while the laptop is off we say so and use the news saved at the
        # last sync. Nothing is pretended.
        last_ok = db.one("SELECT finished_at FROM news_refresh WHERE ok=1 ORDER BY id DESC LIMIT 1")
        return {"checked_at": None, "ok": False, "away": True, "any_enabled": bool(enabled_adapters(settings)),
                "sources": {}, "new_items": 0, "last_success": last_ok["finished_at"] if last_ok else None}
    timeout = float(settings.get("news_timeout_seconds", 8))
    started = db.now_iso()
    cache = dict(settings.get("_feed_cache") or {})
    results: dict[str, dict] = {}
    adapters_ = enabled_adapters(settings)

    def run(a: A.SourceAdapter):
        t0 = time.time()
        if not force and time.time() - _last_fetch.get(a.id, 0) < MIN_INTERVAL_SECONDS:
            return a, None, {"skipped": "checked less than a minute ago"}, 0.0
        try:
            with _client(timeout) as c:
                arts, meta = a.fetch(c, cache.get(a.id))
            _last_fetch[a.id] = time.time()
            return a, arts, meta, time.time() - t0
        except httpx.TimeoutException:
            return a, None, {"error": "timed out"}, time.time() - t0
        except httpx.HTTPStatusError as e:
            return a, None, {"error": f"HTTP {e.response.status_code}"}, time.time() - t0
        except httpx.HTTPError as e:
            return a, None, {"error": f"network error ({type(e).__name__})"}, time.time() - t0
        except Exception as e:  # malformed feed etc.
            return a, None, {"error": f"could not read feed ({type(e).__name__})"}, time.time() - t0

    new_count = 0
    now = db.now_iso()
    with ThreadPoolExecutor(max_workers=max(1, len(adapters_))) as ex:
        for a, arts, meta, secs in ex.map(run, adapters_):
            entry = {"publisher": a.publisher, "seconds": round(secs, 2)}
            if arts is None and "skipped" in meta:
                entry.update(ok=True, skipped=True, note=meta["skipped"])
            elif arts is None:
                entry.update(ok=False, error=meta.get("error"))
            else:
                relevant = 0
                for art in arts:
                    rel, cat = A.relevance(art.title, art.summary)
                    if rel >= RELEVANCE_MIN:
                        relevant += 1
                        if _store(art, rel, cat, now):
                            new_count += 1
                entry.update(ok=True, items=len(arts), relevant=relevant, not_modified=bool(meta.get("not_modified")))
                c = cache.setdefault(a.id, {})
                c.update({"etag": meta.get("etag"), "last_modified": meta.get("last_modified"), "last_ok": now})
            results[a.id] = entry
    ok_any = any(r.get("ok") for r in results.values())
    details = {"sources": results, "new_items": new_count}
    db.insert("news_refresh", {"started_at": started, "finished_at": db.now_iso(), "ok": 1 if ok_any else 0,
                               "details": details})
    db.set_settings({"_feed_cache": cache})
    last_ok = db.one("SELECT finished_at FROM news_refresh WHERE ok=1 ORDER BY id DESC LIMIT 1")
    return {
        "checked_at": now, "ok": ok_any, "any_enabled": bool(adapters_), "sources": results, "new_items": new_count,
        "last_success": last_ok["finished_at"] if last_ok else None,
    }


# ------------------------------------------------------------------ ranking

def _age_days(item: dict, now: datetime) -> float | None:
    if not item.get("published_at"):
        return None
    try:
        return max(0.0, (now - datetime.fromisoformat(item["published_at"])).total_seconds() / 86400)
    except ValueError:
        return None


def rank(settings: dict, *, limit: int = 20, include_old: bool = False) -> list[dict]:
    """Starting heuristic (documented in README and editable in Settings):
       score = relevance*w_rel + recency*w_rec + trust*w_trust + novelty*w_nov
    recency halves every 3 days; unknown dates get a low recency and are labelled."""
    w = {"relevance": 1.0, "recency": 1.0, "trust": 0.6, "novelty": 0.8}
    w.update(settings.get("ranking_weights") or {})
    fresh_days = float(settings.get("news_fresh_days", 14))
    now = datetime.now(timezone.utc)
    used = {r["news_id"] for r in db.query("SELECT news_id FROM posts WHERE news_id IS NOT NULL AND deleted=0")}
    rows = db.query("SELECT * FROM news_items WHERE dismissed=0 ORDER BY retrieved_at DESC LIMIT 300")
    out = []
    for it in rows:
        age = _age_days(it, now)
        fresh = age is not None and age <= fresh_days
        if not include_old and age is not None and not fresh:
            continue
        if age is None:
            # undated: only consider if seen in the last day, and label it clearly
            if not include_old and (now - datetime.fromisoformat(it["retrieved_at"])).days >= 1:
                continue
            recency = 0.15
        else:
            recency = math.pow(0.5, age / 3.0)
        adapter = A.ADAPTERS_BY_ID.get(it["adapter"])
        trust = adapter.trust if adapter else (0.8 if it.get("manual") else 0.5)
        if it["id"] in used:
            novelty = 0.0
        elif it.get("last_suggested") and (now - datetime.fromisoformat(it["last_suggested"])).days < 2:
            novelty = 0.3
        else:
            novelty = 1.0
        score = (it["relevance"] * w["relevance"] + recency * w["recency"] + trust * w["trust"] + novelty * w["novelty"])
        why = []
        why.append(f"{(it.get('category') or 'property').capitalize()} story mentioning Dubai/UAE")
        if age is None:
            why.append("date unknown")
        elif age < 1:
            why.append("published in the last 24 hours")
        else:
            why.append(f"published {int(age)} day{'s' if int(age) != 1 else ''} ago")
        why.append(f"from {it['publisher']}" + (" (official source)" if adapter and adapter.primary else ""))
        if novelty == 1.0:
            why.append("not suggested before")
        item = dict(it, score=round(score, 3), fresh=fresh, age_days=None if age is None else round(age, 1),
                    why=" · ".join(why))
        out.append(item)
    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:limit]


def mark_suggested(news_id: str) -> None:
    db.update("news_items", "id", news_id, {"last_suggested": db.now_iso()})


# -------------------------------------------------------------- manual links

class _MetaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self.times: list[str] = []
        self.jsonld: list[str] = []
        self._in_jsonld = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"])
        elif tag == "title":
            self._in_title = True
        elif tag == "time" and a.get("datetime"):
            self.times.append(a["datetime"])
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_jsonld = True
            self.jsonld.append("")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            self._in_jsonld = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif self._in_jsonld and self.jsonld:
            self.jsonld[-1] += data


_DMY = re.compile(r"\b(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|November|December) (20\d\d)\b")


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


class LinkError(ValueError):
    pass


def fetch_link_metadata(url: str, timeout: float = 8.0) -> dict:
    """Read only the headline, publisher and publication date of a pasted article."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise LinkError("Please paste a full web address starting with https://")
    with _client(timeout) as c:
        # Follow redirects by hand so every hop is checked: a public page must not
        # be able to send the app to a device on the home network.
        current = url
        for _hop in range(6):
            hp = urlsplit(current)
            if hp.scheme not in ("http", "https") or not _is_public_host(hp.hostname or ""):
                raise LinkError("That address is not a public website.")
            r = c.get(current, headers={"User-Agent": A.USER_AGENT, "Accept": "text/html"}, follow_redirects=False)
            if r.is_redirect and r.headers.get("location"):
                current = str(r.url.join(r.headers["location"]))
                continue
            break
        else:
            raise LinkError("That address redirects too many times.")
        r.raise_for_status()
        body = r.content[:2_000_000].decode(r.encoding or "utf-8", errors="replace")
    p = _MetaParser()
    p.feed(body)
    title = p.meta.get("og:title") or p.title
    title = A.clean_text(re.sub(r"^Dubai Land Department\s*[-–]\s*", "", title or ""), 300)
    publisher = p.meta.get("og:site_name") or (parts.hostname or "").removeprefix("www.")
    if "dubailand.gov.ae" in (parts.hostname or ""):
        publisher = "Dubai Land Department"
    date = None
    how = ""
    for key in ("article:published_time", "datepublished", "date", "dc.date", "pubdate"):
        if p.meta.get(key):
            date = A.parse_date(p.meta[key])
            if date:
                how = f"page metadata ({key})"
                break
    if not date:
        for block in p.jsonld:
            m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', block)
            if m and (date := A.parse_date(m.group(1))):
                how = "structured data (datePublished)"
                break
    if not date and p.times:
        date = A.parse_date(p.times[0])
        how = "first <time> on the page" if date else ""
    if not date:
        # DLD article pages print the date as "09 April 2026"; take the first one found
        # in the page body *before* the footer's "last updated" stamp.
        main = body.split("txt-last-modify")[0]
        m = _DMY.search(_TAG_STRIP.sub(" ", main))
        if m:
            date = A.parse_date(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)} 00:00:00 +0400")
            how = "date printed on the page (please double-check)"
    return {"url": A.fix_url(str(r.url)), "title": title, "publisher": publisher,
            "published": date.isoformat() if date else None, "date_how": how,
            "summary": A.clean_text(p.meta.get("og:description") or p.meta.get("description"))}


_TAG_STRIP = re.compile(r"<[^>]+>")


def add_manual(url: str, title: str, publisher: str, published: str | None, summary: str = "",
               date_how: str = "entered by you") -> dict:
    if not title.strip():
        raise LinkError("Please enter the article headline.")
    pub_dt = A.parse_date(published) if published else None
    if published and not pub_dt:
        try:
            pub_dt = datetime.fromisoformat(published).replace(tzinfo=timezone.utc)
        except ValueError:
            raise LinkError("The date was not understood. Please use the date picker.")
    rel, cat = A.relevance(title, summary)
    aid = A.url_id(url) if url else db.new_id()
    row = {
        "id": aid, "url": A.fix_url(url), "title": A.clean_text(title, 300), "publisher": publisher or "Unknown publisher",
        "adapter": "manual", "published_at": pub_dt.isoformat() if pub_dt else None, "date_known": 1 if pub_dt else 0,
        "retrieved_at": db.now_iso(), "summary": summary, "category": cat, "relevance": max(rel, 0.6), "manual": 1,
        "meta": {"date_how": date_how},
    }
    if db.one("SELECT id FROM news_items WHERE id=?", (aid,)):
        db.update("news_items", "id", aid, {k: v for k, v in row.items() if k != "id"} | {"dismissed": 0})
    else:
        db.insert("news_items", row)
    return db.one("SELECT * FROM news_items WHERE id=?", (aid,))


def get_item(news_id: str) -> dict | None:
    return db.one("SELECT * FROM news_items WHERE id=?", (news_id,))


def recent_refreshes(n: int = 5) -> list[dict]:
    return db.query("SELECT * FROM news_refresh ORDER BY id DESC LIMIT ?", (n,))


def to_json(item: dict) -> dict:
    return json.loads(json.dumps(item, default=str))
