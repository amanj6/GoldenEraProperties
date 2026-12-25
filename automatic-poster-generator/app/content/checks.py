"""'Check before posting' items. These are confirmations by the user. The app
does not, and cannot, verify real-world accuracy or regulatory compliance."""
from __future__ import annotations

from ..render import engine
from . import claims


# What a person compares with the developer's original. A deal is cleared only when all of them were done.
DEVELOPER_CHECKS = {"old_contact", "project_details", "current_offer", "broker_lines", "permission", "permit"}


def code_by_app(deal: dict | None) -> bool:
    """Our own permit's QR code is on this deal and nobody doubts it. The app then checks the code on every finished picture
    itself (permits.check_picture), so nobody is asked to scan it again, and no scan is recorded that did not happen."""
    d = deal or {}
    return (d.get("permit") or {}).get("choice") == "qr" and not (d.get("unsure") or {}).get("permit")


def developer_checks(deal: dict | None) -> set[str]:
    return DEVELOPER_CHECKS - ({"permit"} if code_by_app(deal) else set())


def to_compare(post: dict) -> str:
    """The post's own specific claims, for the tick that compares them with the source or original."""
    found = claims.find(post)["compare"]
    if not found:
        return ""
    return (" Compare these words with it, including limits such as “from” or “up to”, gross or net, and the period: "
            + "; ".join(f"{c['where']}: “{c['text']}”" for c in found) + ".")


def findings(deal: dict) -> str:
    """The question about what a reading noticed on this flyer. True after correcting it, and for a wrong warning."""
    a = deal["attention"]
    told = " ".join(a.get("look_for") or []) or ("" if a.get("kind") == "unsuitable" else "Another agent’s details or wording meant for agents.")
    parts = [f"This advert shows one clear property offer only. ({a.get('why') or 'The picture may not be one clear property offer.'})"] if a.get("kind") == "unsuitable" else []
    return "I looked at our finished advert for what was noticed on the picture. " + " ".join(parts + ([f"None of this can be seen: {told}"] if told else []))


def checklist_for(post: dict, settings: dict) -> list[dict]:
    comp = post.get("composition") or {}
    # the footer always shows the company details from Settings (never per-post values)
    phone, email, web = (settings.get(k) or "" for k in ("phone", "email", "website"))
    items = [
        {"id": "contacts", "text": f"The phone, email and website in the footer of every picture are correct: {phone} · {email} · {web}"},
        {"id": "spelling", "text": "I have read every word on the poster and the caption; spelling and meaning are right."},
        {"id": "logo", "text": "The Golden Era logo is the correct one and clearly visible."},
        {"id": "images", "text": "We are allowed to use the pictures in this post (our own, licensed, or app-drawn)."},
    ]
    layouts = {comp.get("layout")} | {sl.get("layout") for sl in comp.get("slides") or []}
    if comp.get("slides"):
        items.append({"id": "all_slides", "text": f"I have looked at all {len(comp['slides'])} slides, in order."})
    if layouts & {"testimonial", "review"}:
        items += [
            {"id": "client_consent", "text": "The client agreed to their words and name being shared publicly."},
            {"id": "client_words", "text": "The quote is the client's own words (shortened only with their OK), and any star rating is their real Google rating."},
            {"id": "client_private", "text": "Nothing private is shown: no unit number, price, phone number or surname unless the client agreed."},
        ]
    if "team" in layouts:
        items += [
            {"id": "team_consent", "text": "This person agreed to their photo and details being posted."},
            {"id": "team_brn", "text": "The name, role, languages and BRN are correct and current."},
        ]
    if "deal" in layouts:
        items += [
            {"id": "deal_consent", "text": "The client agreed to this deal being mentioned."},
            {"id": "deal_private", "text": "No price, unit number or client name is shown unless the client agreed."},
            {"id": "deal_true", "text": "This deal really happened as described (area, type and month)."},
        ]
    if layouts & {"listing", "listing_photo"}:
        items += [
            {"id": "listing_permit", "text": "The advert permit number and QR code belong to this property and this advert, and the QR scans."},
            {"id": "listing_photos", "text": "The photos are ours, or the owner allowed us to use them, and they show this property as it is today."},
            {"id": "listing_current", "text": "The property is still available, and the price, size and bedrooms are correct."},
            {"id": "listing_private", "text": "Nothing private shows: no unit number, faces, documents, car plates or personal belongings that identify the owner."},
        ]
    if "ask_expert" in layouts:
        items += [
            {"id": "expert_consent", "text": "The person answering agreed to their name and photo being used."},
            {"id": "expert_words", "text": "The answer is their own words and is general information, not advice for one person's situation."},
        ]
    if "market_notes" in layouts:
        items.append({"id": "market_period", "text": "Every figure shows its period and source, and matches the source exactly."})
    deal = claims.deal_of(post)
    # a one-picture flyer never carries our WhatsApp QR code, so nobody can be asked to scan it there
    no_code = bool(deal) and comp.get("layout") == "developer" and not comp.get("slides")
    if not no_code and (settings.get("show_whatsapp_qr") or comp.get("whatsapp_qr") or "end" in layouts) and engine.whatsapp_url(settings):
        items.append({"id": "whatsapp", "text": "The WhatsApp QR code opens a chat with our number (scan it with a phone)."})
    src = post.get("source") or {}
    compare = to_compare(post)
    if src.get("url") or post.get("category") in ("news", "market") or (compare and not claims.is_offer(post)):
        items.append({"id": "source", "text": "I opened the source link and the headline, figures, dates and period match it." + compare})
        items.append({"id": "not_current", "text": "Older figures are described as history, not as today's market."})
    if (deal or {}).get("attention"):          # what a reading noticed is asked by name, never covered by a general tick
        items.append({"id": "findings", "text": findings(deal)})
    if claims.is_offer(post):
        items += [
            {"id": "old_contact", "text": "No old salesperson names, phone numbers or emails remain anywhere on the image."},
            {"id": "project_details", "text": "The developer name, project details, prices and offer text are unchanged and still clear."
             + (f" The project is “{deal.get('project') or '?'}” by “{deal.get('developer') or '?'}”." if deal else "")
             + compare.replace("with it,", "with the developer’s original,")},
            {"id": "current_offer", "text": "This promotion is still current."},
            {"id": "broker_lines", "text": "No broker-only lines remain (for example “Push your clients now” or agent commission), and any “last day” or deadline wording has a real date that has not passed."},
            {"id": "permission", "text": "We have permission to adapt and share this developer material."},
        ]
        if not code_by_app(deal):
            items.append({"id": "permit", "text": "The advert permit / QR code (if required) is correct for this revised advert and scans."})
    elif layouts & {"listing"}:
        pass   # covered by listing_permit above
    elif (comp.get("qr") or {}).get("asset_id"):
        items.append({"id": "permit", "text": "The permit QR code and reference are correct for this advert and the QR scans."})
    else:
        items.append({"id": "permit_needed", "text": "I have checked whether this post needs an advertising permit/QR under current DLD/RERA rules."})
    return items
