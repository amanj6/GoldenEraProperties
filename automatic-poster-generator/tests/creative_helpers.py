"""Synthetic material for the 2C tests. The "artwork" here is drawn by the tests; nothing is made by AI."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw

from app import ai_budget, config, creative, db, storage
from app.providers import openai_api, openai_mock


def png(im: Image.Image) -> bytes:
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def art_png(seed: int = 1, size=(1024, 1280)) -> bytes:
    im = Image.new("RGB", size, (14, 27, 51))
    d = ImageDraw.Draw(im)
    for i in range(-size[1], size[0], 60 + seed):
        d.line([(i, 0), (i + size[1], size[1])], fill=(140, 115, 60), width=3)
    return png(im)


def add_art(role=creative.ART, theme="geometric", palette="navy_gold", stand_in=False, variant=1, seed=1, picture=None) -> dict:
    """Artwork as if a person had accepted a genuine one (stand_in=False exists in tests only)."""
    key = creative.art_key(role, theme, palette, "tall", "creative-1", variant)
    about = {"role": role, "theme": theme, "palette": palette, "shape": "tall", "version": "creative-1", "key": key, "request_ref": "aii_test",
             "requested_at": "2026-12-23T10:00:00", "stand_in": stand_in}
    return creative.accept(picture or art_png(seed), about, list(creative.CONFIRM[role]))


def villa(w=1200, h=900) -> Image.Image:
    """A drawn "photo" with different content in every part, so that a wrong or moved crop is noticed."""
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=(100 + 100 * y // h, 160 + 50 * y // h, 230 - 90 * y // h))
    d.rectangle([w * .18, h * .3, w * .8, h * .78], fill=(238, 230, 215))
    for i in range(4):
        d.rectangle([w * (.23 + .14 * i), h * .36, w * (.32 + .14 * i), h * .5], fill=(70, 100 + 20 * i, 130))
    d.rectangle([w * .3, h * .84, w * .7, h * .95], fill=(70, 170, 200))
    return im


def photo() -> str:
    return storage.save_asset(villa(), "background")["id"]


def fake_ai(monkeypatch) -> openai_mock.FakeOpenAI:
    fake = openai_mock.FakeOpenAI()
    fake.draw = openai_mock.stand_in_picture
    monkeypatch.setattr(openai_api, "TRANSPORT", fake.transport())
    db.set_settings({"openai_enabled": True})
    return fake


def ledger(sql, *a) -> list[dict]:
    c = ai_budget.read()
    try:
        return [dict(r) for r in c.execute(sql, a)]
    finally:
        c.close()


def patterned_flyer(size=1200) -> Image.Image:
    """A few-colour flyer: a patterned band at the bottom with an agent's (made-up) details on it, a "photo" on top."""
    im = Image.new("RGB", (size, size), (20, 34, 60))
    im.paste(villa(size, size // 2), (0, 0))
    d = ImageDraw.Draw(im)
    for y in range(int(size * .5), size, 16):
        d.rectangle([0, y, size, y + 7], fill=(150, 120, 60))
    d.rectangle([size * .1, size * .55, size * .6, size * .66], fill=(20, 34, 60))
    d.text((size * .12, size * .58), "Starting from AED 1.2 million", fill=(255, 255, 255))
    d.rectangle([size * .4, size * .84, size * .7, size * .88], fill=(255, 0, 255))              # the "agent's number"
    return im


__all__ = ["config"]
