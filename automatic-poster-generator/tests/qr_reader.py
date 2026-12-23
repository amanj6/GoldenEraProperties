"""A small QR reader for tests only. It finds real QR codes from the pixels and compares every square with the codes a
test made, so a covered, blurred, cut or wrong code is not "read". It is no replacement for the app's reader package."""
from __future__ import annotations

import io
import re
from functools import lru_cache

import qrcode
from PIL import Image

from app.permit_qr import Code

KNOWN: dict[str, list[list[bool]]] = {}


def code(text: str, px: int = 8, border: int = 4, dark=(0, 0, 0)) -> Image.Image:
    """A QR code picture as someone would receive it, remembered so that the reader can name it."""
    q = qrcode.QRCode(border=border, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=px)
    q.add_data(text)
    q.make(fit=True)
    bare = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1)
    bare.add_data(text)
    bare.make(fit=True)
    KNOWN[text] = [list(r) for r in bare.get_matrix()]
    return q.make_image(fill_color=dark, back_color=(255, 255, 255)).convert("RGB")


def png(im: Image.Image) -> bytes:
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _runs(row: bytes):
    return [(m.start(), m.end()) for m in re.finditer(rb"\x00+|\xff+", row)]


def _unit(parts: list[int]) -> float | None:
    u = sum(parts) / 7
    return u if u >= 1.2 and all(abs(p - w * u) <= max(1.0, 0.55 * u) for p, w in zip(parts, (1, 1, 3, 1, 1))) else None


def _finders(lines: list[bytes]) -> list[tuple[float, int, float]]:
    out = []
    for y, row in enumerate(lines):
        runs = _runs(row)
        for i in range(len(runs) - 4):
            if row[runs[i][0]] == 0:
                u = _unit([b - a for a, b in runs[i:i + 5]])
                if u:
                    out.append(((runs[i + 2][0] + runs[i + 2][1]) / 2, y, u))
    return out


def reader(im: Image.Image) -> list[Code]:
    g = im.convert("L")
    data = g.tobytes()
    return list(_read(data, g.size))


@lru_cache(maxsize=64)
def _read(data: bytes, size) -> tuple[Code, ...]:
    W, H = size
    bw = Image.frombytes("L", size, data).point(lambda v: 0 if v < 128 else 255)
    raw, turned = bw.tobytes(), bw.transpose(Image.TRANSPOSE).tobytes()
    across = _finders([raw[y * W:(y + 1) * W] for y in range(H)])
    down = _finders([turned[x * H:(x + 1) * H] for x in range(W)])
    spots: list[list[float]] = []
    for x, y, u in across:
        if any(abs(x - s[0]) < 2 * u and abs(y - s[1]) < 2 * u for s in spots):
            continue
        near = [(yy, uu) for yy, xx, uu in down if abs(xx - x) <= 0.6 * u and abs(yy - y) <= 2 * u]
        if near:
            spots.append([x, sum(n[0] for n in near) / len(near), u])
    px, found = bw.load(), []
    for a in spots:
        for b in spots:
            for c in spots:
                u, dx, dy = a[2], b[0] - a[0], c[1] - a[1]
                if not (dx > 10 * u and abs(b[1] - a[1]) < u and abs(c[0] - a[0]) < u and abs(dx - dy) < 1.5 * u):
                    continue
                n = 17 + 4 * round((dx / u + 7 - 17) / 4)
                m = dx / (n - 7)
                x0, y0 = a[0] - 3.5 * m, a[1] - 3.5 * m
                box = (max(0, round(x0)), max(0, round(y0)), min(W, round(x0 + n * m)), min(H, round(y0 + n * m)))
                dark = lambda q, r: px[min(W - 1, max(0, int(x0 + (q + .5) * m))), min(H - 1, max(0, int(y0 + (r + .5) * m)))] == 0      # noqa: E731,B023
                margin = [dark(q, r) for q in range(-1, n + 1) for r in (-1, n)] + [dark(q, r) for r in range(n) for q in (-1, n)]
                if sum(margin) > 0.03 * len(margin):
                    continue                      # no clear edge around it
                grid = [[dark(q, r) for q in range(n)] for r in range(n)]
                wrong = {t: sum(x != y for r1, r2 in zip(k, grid) for x, y in zip(r1, r2)) / n ** 2 for t, k in KNOWN.items() if len(k) == n}
                best = min(wrong, key=wrong.get, default=None)
                if best is not None and wrong[best] <= 0.06:
                    found.append(Code(best, box))
                elif best is None or wrong[best] > 0.3:
                    found.append(Code("a code no test made", box))
    return tuple(dict.fromkeys(found))
