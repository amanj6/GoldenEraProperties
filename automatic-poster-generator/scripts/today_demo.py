"""Fill an EMPTY, separate data folder with a synthetic demo for the Today screens.

Usage (never with the real data folder):

    GEP_DATA_DIR=/some/empty/folder/data GEP_MY_PHOTOS_DIR=... GEP_SECRETS_DIR=... \
        .venv/bin/python scripts/today_demo.py

It makes: today's list of six posts (news, buyer education, project spotlight, area comparison,
a trust swipe post and a developer deal added with "Use today"), one Ready post and one Posted
post in Saved posts, and an example WhatsApp number confirmed in Settings. All of it is made up.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    data = os.environ.get("GEP_DATA_DIR")
    if not data:
        sys.exit("Set GEP_DATA_DIR to an empty, separate folder first (never the real data folder).")
    data = Path(data).resolve()
    if data == (ROOT / "data").resolve() or (data.exists() and any(data.glob("*.db"))):
        sys.exit(f"Refusing: {data} is the app's own data folder or already has a database.")
    os.environ.setdefault("GEP_NO_BROWSER", "1")
    from app import config, db, posts, today
    from app.content.checks import checklist_for
    from tests.helpers import flyer, six_ideas
    config.ensure_dirs()
    db.set_settings({"onboarding_done": True, "whatsapp": "+971 50 000 0000", "whatsapp_confirmed": "971500000000"})

    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    # two older posts for Saved posts: one Ready, one Posted (both synthetic)
    old = six_ideas()["ideas"]
    for idea, posted in ((old[1], False), (old[3], True)):
        p = posts.create({**{k: idea[k] for k in ("title", "category", "composition", "caption", "hashtags")},
                          "kind": "create", "review": {}})
        posts.approve(p["id"], [i["id"] for i in checklist_for(p, db.get_settings())])
        if posted:
            posts.mark_posted(p["id"], None)
    # today's six
    today.prepare(make_ideas=six_ideas)
    a = c.post("/api/developer/upload", files={"file": ("azizi-style-demo.jpg", flyer(1080), "image/jpeg")}).json()["asset"]
    dev = c.post("/api/developer/create", json={"source_asset": a["id"], "project_name": "Demo Tower"}).json()
    today.add_post(dev["id"])
    st = today.state()
    print(f"Demo ready in {data}: {len(st['batch']['items'])} posts in Today, {len(posts.list_posts())} saved posts.")


if __name__ == "__main__":
    main()
