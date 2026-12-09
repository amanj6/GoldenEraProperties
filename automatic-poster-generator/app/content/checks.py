"""'Check before posting' items. These are confirmations by the user. The app
does not, and cannot, verify real-world accuracy or regulatory compliance."""
from __future__ import annotations


def checklist_for(post: dict, settings: dict) -> list[dict]:
    comp = post.get("composition") or {}
    contact = comp.get("contact") or {}
    phone = contact.get("phone", settings.get("phone"))
    email = contact.get("email", settings.get("email"))
    web = contact.get("website", settings.get("website"))
    items = [
        {"id": "contacts", "text": f"Phone, email and website are spelled correctly: {phone} · {email} · {web}"},
        {"id": "spelling", "text": "I have read every word on the poster and the caption; spelling and meaning are right."},
        {"id": "logo", "text": "The Golden Era logo is the correct one and clearly visible."},
        {"id": "images", "text": "We are allowed to use the pictures in this post (our own, licensed, or app-drawn)."},
    ]
    kind = post.get("kind")
    src = post.get("source") or {}
    if src.get("url") or post.get("category") in ("news", "market"):
        items.append({"id": "source", "text": "I opened the source link and the headline, figures, dates and period match it."})
        items.append({"id": "not_current", "text": "Older figures are described as history, not as today's market."})
    if kind == "developer" or post.get("category") == "developer":
        items += [
            {"id": "old_contact", "text": "No old salesperson names, phone numbers or emails remain anywhere on the image."},
            {"id": "project_details", "text": "The developer name, project details, prices and offer text are unchanged and still clear."},
            {"id": "current_offer", "text": "This promotion is still current."},
            {"id": "permission", "text": "We have permission to adapt and share this developer material."},
            {"id": "permit", "text": "The advert permit / QR code (if required) is correct for this revised advert and scans."},
        ]
    elif (comp.get("qr") or {}).get("asset_id"):
        items.append({"id": "permit", "text": "The permit QR code and reference are correct for this advert and the QR scans."})
    else:
        items.append({"id": "permit_needed", "text": "I have checked whether this post needs an advertising permit/QR under current DLD/RERA rules."})
    return items
