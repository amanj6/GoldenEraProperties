# R1: contact footer

- Every poster and slide carries one shared footer: phone, email, website and the optional ORN, drawn at a uniform **40 px** (`FOOTER_TYPE_PX` in `app/render/engine.py`). The same value is used by the laptop, the phone bundle and the developer-flyer renderer.
- WhatsApp wording, links and QR codes come only from **Settings → WhatsApp**, and only once the family has confirmed that exact number. Otherwise the invitation says "on Instagram" only. The public phone number is never used as a WhatsApp fallback.
- Caption lines the app adds are recognised exactly, so copies and regeneration never duplicate them or remove the user's own lines.
- A comparison-only layout (`phone_email_row`) exists for review; it is not the default.
- Tests: `tests/test_footer.py`, `tests/test_phone_node.py`. Samples: `scripts/footer_samples.py`.
