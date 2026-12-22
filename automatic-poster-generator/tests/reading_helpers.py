"""Made-up answers for flyer-reading tests. Nothing here reads a picture, and none of it is in the app."""
from __future__ import annotations

import json

NAMES = [("project", "Demo Tower"), ("developer", "Sample Developers")]


def fact(field, text, line=None, clear=True):
    return {"field": field, "text": text, "line": line or text, "clear": clear}


def reply(*facts, names=True, **kw):
    """A complete answer in the agreed format; facts are (field, text[, line[, clear]])."""
    rows = [fact(*f) for f in (NAMES if names else [])] + [fact(*f) for f in facts]
    return {"status": "complete", "text": json.dumps({"kind": "one_offer", "facts": rows, "conditions": [], "small_print_readable": True,
                                                      "agent_wording": [], "contacts": [], "permit": "none_seen"} | kw, ensure_ascii=False)}
