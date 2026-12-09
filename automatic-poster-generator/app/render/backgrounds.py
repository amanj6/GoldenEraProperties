"""Procedural, illustrative backgrounds drawn with Pillow.

They are deliberately stylised flat art (skylines, arches, dunes, patterns), so
nobody can mistake them for a photograph of a real listing. They are generated
locally, owned by the business and free to use commercially.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .palettes import get_palette, hex_rgb

GENERATORS = {
    "skyline_dusk": "Skyline at dusk",
    "skyline_night": "Skyline at night",
    "skyline_day": "Skyline by day",
    "waterfront": "Waterfront & palms",
    "dunes": "Desert dunes",
    "arches": "Arches pattern",
    "geometric": "Geometric pattern",
    "marble": "Marble paper",
    "gold_waves": "Gold lines",
}


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def vgradient(size, stops):
    """Vertical gradient through a list of RGB stops."""
    w, h = size
    col = Image.new("RGB", (1, 256))
    px = col.load()
    n = len(stops) - 1
    for y in range(256):
        t = y / 255 * n
        i = min(int(t), n - 1)
        px[0, y] = _mix(stops[i], stops[i + 1], t - i)
    return col.resize((w, h), Image.BILINEAR)


def radial_glow(size, center, radius, color, strength=1.0):
    """Soft circular glow: returns (solid colour layer, feathered mask)."""
    small = Image.new("L", (128, 128), 0)
    ImageDraw.Draw(small).ellipse([34, 34, 94, 94], fill=255)
    small = small.filter(ImageFilter.GaussianBlur(17))
    if strength != 1.0:
        small = small.point(lambda v: int(min(255, v * strength)))
    d = int(radius * 2)
    g = small.resize((d, d), Image.BICUBIC)
    mask = Image.new("L", size, 0)
    mask.paste(g, (int(center[0] - radius), int(center[1] - radius)))
    return Image.new("RGB", size, color), mask


def _skyline_layer(size, rng, base_y, min_h, max_h, color, *, windows=None, spire=False, density=1.0):
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x = -20
    tops = []
    while x < w + 20:
        bw = int(rng.uniform(40, 120) / density)
        bh = int(rng.uniform(min_h, max_h))
        top = base_y - bh
        style = rng.random()
        if style < 0.18:  # tapered tower
            d.polygon([(x, base_y), (x, top + bh * 0.15), (x + bw / 2, top), (x + bw, top + bh * 0.15), (x + bw, base_y)], fill=color)
        elif style < 0.3 and bh > 70:  # stepped
            d.rectangle([x, top + 30, x + bw, base_y], fill=color)
            d.rectangle([x + bw * 0.2, top, x + bw * 0.8, top + 31], fill=color)
        else:
            d.rectangle([x, top, x + bw, base_y], fill=color)
            if rng.random() < 0.3:
                d.line([(x + bw / 2, top), (x + bw / 2, top - rng.uniform(15, 50))], fill=color, width=3)
        tops.append((x, top, bw))
        if windows and bh > 80:
            for wy in range(int(top) + 14, int(base_y) - 10, 16):
                for wx in range(int(x) + 8, int(x + bw) - 8, 13):
                    if rng.random() < windows[1]:
                        d.rectangle([wx, wy, wx + 4, wy + 6], fill=windows[0])
        x += bw + rng.randint(-6, 10)
    if spire:
        sx = int(w * rng.uniform(0.62, 0.8))
        sh = max_h * 2.1
        pts = [(sx - 46, base_y), (sx - 40, base_y - sh * 0.35), (sx - 26, base_y - sh * 0.6),
               (sx - 12, base_y - sh * 0.82), (sx - 3, base_y - sh * 0.98), (sx, base_y - sh * 1.18),
               (sx + 3, base_y - sh * 0.98), (sx + 12, base_y - sh * 0.82), (sx + 26, base_y - sh * 0.6),
               (sx + 40, base_y - sh * 0.35), (sx + 46, base_y)]
        d.polygon(pts, fill=color)
        if windows:
            for wy in range(int(base_y - sh * 0.8), int(base_y) - 8, 12):
                for wx in (sx - 8, sx + 4):
                    if rng.random() < windows[1] * 1.2:
                        d.rectangle([wx, wy, wx + 3, wy + 5], fill=windows[0])
    return layer


def skyline(size, palette, seed, mode="dusk"):
    p = get_palette(palette)
    rng = random.Random(seed)
    w, h = size
    sky = [hex_rgb(c) for c in p["sky"]]
    if mode == "night":
        sky = [_mix(sky[0], (0, 0, 0), 0.4), sky[0], _mix(sky[1], (0, 0, 0), 0.2)]
    elif mode == "day":
        sky = [(120, 170, 220), (178, 210, 236), (236, 226, 206)]
    horizon = int(h * rng.uniform(0.66, 0.72))
    img = vgradient((w, horizon), sky).resize((w, horizon))
    canvas = Image.new("RGB", size, sky[-1])
    canvas.paste(img, (0, 0))
    # sun / moon glow
    sun_c = (w * rng.uniform(0.15, 0.45), horizon - h * rng.uniform(0.08, 0.2))
    glow_col = (255, 214, 150) if mode != "night" else (210, 200, 255)
    layer, mask = radial_glow(size, sun_c, w * 0.45, glow_col, 0.55 if mode != "day" else 0.35)
    canvas.paste(layer, (0, 0), mask)
    if mode != "night":
        d = ImageDraw.Draw(canvas)
        r = w * 0.035
        d.ellipse([sun_c[0] - r, sun_c[1] - r, sun_c[0] + r, sun_c[1] + r], fill=(255, 236, 200))
    else:
        d = ImageDraw.Draw(canvas)
        for _ in range(120):
            sx, sy = rng.uniform(0, w), rng.uniform(0, horizon * 0.6)
            d.point((sx, sy), fill=(230, 230, 255))
    # soft cloud streaks
    clouds = Image.new("L", size, 0)
    cd = ImageDraw.Draw(clouds)
    for _ in range(9):
        cx, cy = rng.uniform(-100, w), rng.uniform(h * 0.05, horizon * 0.65)
        cw, ch = rng.uniform(200, 520), rng.uniform(14, 38)
        cd.ellipse([cx, cy, cx + cw, cy + ch], fill=rng.randint(30, 70))
    clouds = clouds.filter(ImageFilter.GaussianBlur(18))
    canvas.paste((255, 240, 225) if mode != "night" else (90, 90, 130), (0, 0), clouds)
    # three depth layers of buildings
    far_c = _mix(sky[1], sky[0], 0.35)
    mid_c = _mix(sky[0], (10, 12, 22), 0.35)
    near_c = _mix(sky[0], (5, 6, 12), 0.7)
    if mode == "day":
        far_c, mid_c, near_c = (150, 170, 196), (96, 116, 146), (56, 70, 96)
    lights = (255, 214, 140) if mode != "day" else (210, 225, 240)
    far = _skyline_layer(size, rng, horizon, h * 0.06, h * 0.16, far_c + (255,), density=1.4)
    mid = _skyline_layer(size, rng, horizon, h * 0.08, h * 0.24, mid_c + (255,), spire=True,
                         windows=(lights + (255,), 0.18 if mode != "day" else 0.05))
    near = _skyline_layer(size, rng, horizon + 4, h * 0.03, h * 0.12, near_c + (255,),
                          windows=(lights + (255,), 0.32 if mode != "day" else 0.0), density=0.8)
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(far.filter(ImageFilter.GaussianBlur(1.5)))
    canvas.alpha_composite(mid)
    canvas.alpha_composite(near)
    canvas = canvas.convert("RGB")
    # water with reflection
    water_h = h - horizon
    refl = canvas.crop((0, horizon - water_h, w, horizon)).transpose(Image.FLIP_TOP_BOTTOM)
    refl = refl.filter(ImageFilter.GaussianBlur(4))
    water_col = _mix(sky[0], (4, 10, 24), 0.5) if mode != "day" else (40, 90, 140)
    water = Image.blend(refl, Image.new("RGB", refl.size, water_col), 0.55)
    wd = ImageDraw.Draw(water)
    for _ in range(140):
        y = rng.uniform(0, water_h)
        x = rng.uniform(0, w)
        ln = rng.uniform(20, 90)
        wd.line([(x, y), (x + ln, y)], fill=_mix(water_col, lights, rng.uniform(0.2, 0.6)), width=1)
    canvas.paste(water, (0, horizon))
    d = ImageDraw.Draw(canvas)
    d.line([(0, horizon), (w, horizon)], fill=_mix(lights, near_c, 0.5), width=2)
    return canvas


def waterfront(size, palette, seed):
    p = get_palette(palette)
    rng = random.Random(seed)
    w, h = size
    sky = [hex_rgb(c) for c in p["sky"]]
    horizon = int(h * 0.62)
    canvas = vgradient(size, [sky[0], sky[1], sky[2], _mix(sky[2], (255, 255, 255), 0.2)])
    layer, mask = radial_glow(size, (w * 0.5, horizon), w * 0.55, (255, 210, 150), 0.6)
    canvas.paste(layer, (0, 0), mask)
    sea = vgradient((w, h - horizon), [_mix(sky[1], (20, 60, 90), 0.5), _mix(sky[0], (0, 0, 0), 0.3)])
    canvas.paste(sea, (0, horizon))
    d = ImageDraw.Draw(canvas)
    for _ in range(160):
        y = horizon + rng.uniform(4, h - horizon) ** 1.0
        x = rng.uniform(0, w)
        d.line([(x, y), (x + rng.uniform(10, 60), y)], fill=(255, 220, 170), width=1)
    # distant low skyline
    far = _skyline_layer(size, rng, horizon, h * 0.02, h * 0.07, _mix(sky[1], sky[0], 0.5) + (255,), density=1.6)
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(far)
    # palms in silhouette
    sil = (12, 14, 18, 255)
    pl = Image.new("RGBA", size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(pl)
    for base_x, height, lean in [(w * 0.06, h * 0.55, 0.12), (w * 0.17, h * 0.42, -0.06), (w * 0.93, h * 0.5, -0.12)]:
        bx, by = base_x, h + 10
        tx, ty = bx + lean * height, by - height
        steps = 24
        for i in range(steps):
            t0, t1 = i / steps, (i + 1) / steps
            x0 = bx + (tx - bx) * t0 + math.sin(t0 * math.pi) * 18 * (1 if lean > 0 else -1)
            y0 = by + (ty - by) * t0
            x1 = bx + (tx - bx) * t1 + math.sin(t1 * math.pi) * 18 * (1 if lean > 0 else -1)
            y1 = by + (ty - by) * t1
            pd.line([(x0, y0), (x1, y1)], fill=sil, width=int(16 - 8 * t0))
        for k in range(11):
            ang = math.pi + math.pi * (k / 10) + rng.uniform(-0.08, 0.08)
            length = rng.uniform(130, 200)
            spine = []
            for s_ in range(14):
                t = s_ / 13
                droop = (t ** 1.8) * 90 * (0.4 + abs(math.cos(ang)))
                spine.append((tx + math.cos(ang) * length * t, ty + math.sin(ang) * length * t * 0.6 + droop))
            left, right = [], []
            for i, (sx_, sy_) in enumerate(spine):
                t = i / (len(spine) - 1)
                wdt = 14 * math.sin(math.pi * min(1, t * 1.15)) + 1
                left.append((sx_, sy_ - wdt))
                right.append((sx_, sy_ + wdt * 0.6))
            pd.polygon(left + right[::-1], fill=sil)
    canvas.alpha_composite(pl)
    return canvas.convert("RGB")


def dunes(size, palette, seed):
    p = get_palette(palette)
    rng = random.Random(seed)
    w, h = size
    sky = [hex_rgb(c) for c in p["sky"]]
    canvas = vgradient(size, [sky[1], sky[2], (245, 210, 160)])
    sun = (w * rng.uniform(0.6, 0.8), h * 0.38)
    layer, mask = radial_glow(size, sun, w * 0.35, (255, 225, 170), 0.7)
    canvas.paste(layer, (0, 0), mask)
    d = ImageDraw.Draw(canvas)
    d.ellipse([sun[0] - 50, sun[1] - 50, sun[0] + 50, sun[1] + 50], fill=(255, 238, 205))
    cols = [(214, 160, 104), (190, 132, 82), (160, 104, 64), (118, 74, 46)]
    for i, col in enumerate(cols):
        base = h * (0.52 + i * 0.12)
        amp = h * rng.uniform(0.03, 0.06)
        freq = rng.uniform(1.0, 2.2)
        phase = rng.uniform(0, 6.28)
        pts = [(x, base + math.sin(x / w * math.pi * freq + phase) * amp) for x in range(0, w + 10, 10)]
        d.polygon(pts + [(w, h), (0, h)], fill=col)
    return canvas


def _pattern_base(size, palette):
    p = get_palette(palette)
    base = vgradient(size, [hex_rgb(p["bg2"]), hex_rgb(p["bg"]), hex_rgb(p["bg"])])
    return p, base


def arches(size, palette, seed):
    p, canvas = _pattern_base(size, palette)
    w, h = size
    over = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    gold = hex_rgb(p["gold"]) + (55,)
    aw = 180
    for row, y in enumerate(range(-60, h, 300)):
        off = (aw // 2) if row % 2 else 0
        for x in range(-aw + off, w + aw, aw):
            d.rounded_rectangle([x + 20, y + 60, x + aw - 20, y + 300], radius=4, outline=gold, width=2)
            d.pieslice([x + 20, y, x + aw - 20, y + 120], 180, 360, outline=gold, width=2)
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(over)
    return canvas.convert("RGB")


def geometric(size, palette, seed):
    p, canvas = _pattern_base(size, palette)
    w, h = size
    over = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    gold = hex_rgb(p["gold"]) + (48,)
    s = 120
    for y in range(0, h + s, s):
        for x in range(0, w + s, s):
            cx, cy = x, y
            r = s * 0.42
            sq1 = [(cx - r, cy), (cx, cy - r), (cx + r, cy), (cx, cy + r)]
            r2 = r * 0.72
            sq2 = [(cx - r2, cy - r2), (cx + r2, cy - r2), (cx + r2, cy + r2), (cx - r2, cy + r2)]
            d.polygon(sq1, outline=gold, width=2)
            d.polygon(sq2, outline=gold, width=2)
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(over)
    return canvas.convert("RGB")


def marble(size, palette, seed):
    p = get_palette(palette)
    rng = random.Random(seed)
    w, h = size
    base_col = hex_rgb(p["bg"]) if not p["dark"] else hex_rgb("#F4EEE2")
    canvas = vgradient(size, [_mix(base_col, (255, 255, 255), 0.4), base_col, _mix(base_col, (0, 0, 0), 0.06)])
    noise = Image.effect_noise((w // 4, h // 4), 40).resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(6))
    canvas = Image.blend(canvas, Image.merge("RGB", [noise] * 3), 0.06)
    veins = Image.new("L", size, 0)
    vd = ImageDraw.Draw(veins)
    for _ in range(7):
        x, y = rng.uniform(-200, w), rng.uniform(0, h)
        pts = []
        for _s in range(40):
            pts.append((x, y))
            x += rng.uniform(10, 40)
            y += rng.uniform(-30, 30)
        vd.line(pts, fill=rng.randint(60, 130), width=rng.randint(1, 3))
    veins = veins.filter(ImageFilter.GaussianBlur(1.2))
    canvas.paste(_mix(hex_rgb(p["gold"]), base_col, 0.3), (0, 0), veins.point(lambda v: v // 2))
    return canvas


def gold_waves(size, palette, seed):
    p, canvas = _pattern_base(size, palette)
    rng = random.Random(seed)
    w, h = size
    over = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    gold = hex_rgb(p["gold_light"])
    base_y = h * rng.uniform(0.55, 0.75)
    for i in range(26):
        amp = 60 + i * 3
        ph = i * 0.12 + rng.uniform(0, 0.4)
        pts = [(x, base_y + i * 7 + math.sin(x / w * 3.2 + ph) * amp) for x in range(-20, w + 30, 12)]
        d.line(pts, fill=gold + (40 + i * 5,), width=2)
    over = over.filter(ImageFilter.GaussianBlur(0.6))
    canvas = canvas.convert("RGBA")
    canvas.alpha_composite(over)
    layer, mask = radial_glow(size, (w * 0.8, h * 0.2), w * 0.6, hex_rgb(p["bg2"]), 0.6)
    out = canvas.convert("RGB")
    out.paste(layer, (0, 0), mask.point(lambda v: v // 2))
    return out


@lru_cache(maxsize=48)
def _generate_cached(gen: str, palette: str, seed: int, w: int, h: int) -> Image.Image:
    size = (w, h)
    if gen == "skyline_dusk":
        return skyline(size, palette, seed, "dusk")
    if gen == "skyline_night":
        return skyline(size, palette, seed, "night")
    if gen == "skyline_day":
        return skyline(size, palette, seed, "day")
    if gen == "waterfront":
        return waterfront(size, palette, seed)
    if gen == "dunes":
        return dunes(size, palette, seed)
    if gen == "arches":
        return arches(size, palette, seed)
    if gen == "geometric":
        return geometric(size, palette, seed)
    if gen == "marble":
        return marble(size, palette, seed)
    if gen == "gold_waves":
        return gold_waves(size, palette, seed)
    return vgradient(size, [hex_rgb(get_palette(palette)["bg2"]), hex_rgb(get_palette(palette)["bg"])])


def generate(gen: str, palette: str, seed: int, size: tuple[int, int]) -> Image.Image:
    return _generate_cached(gen, palette, int(seed), int(size[0]), int(size[1])).copy()
