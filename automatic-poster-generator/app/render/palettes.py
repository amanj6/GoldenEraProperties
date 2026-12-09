"""Colour palettes. Every palette keeps a restrained gold accent."""
from __future__ import annotations

PALETTES: dict[str, dict] = {
    "navy_gold": {
        "name": "Navy & gold", "dark": True,
        "bg": "#0E1B33", "bg2": "#1C3159", "ink": "#FFFFFF", "muted": "#C8D2E4",
        "gold": "#C9A24B", "gold_light": "#E9CD84", "footer": "#0A1426", "footer_ink": "#F3EBDA",
        "sky": ["#0B1630", "#2C3E6B", "#C98E5A"], "panel": "#132545",
    },
    "ivory_ink": {
        "name": "Ivory, ink & gold", "dark": False,
        "bg": "#F6F1E7", "bg2": "#EAE0CC", "ink": "#1B1B1F", "muted": "#5C5447",
        "gold": "#A98235", "gold_light": "#C9A24B", "gold_text": "#7A5B1F", "footer": "#1B1B1F", "footer_ink": "#F3EBDA",
        "sky": ["#E9E2D3", "#F4E6CF", "#E8C79A"], "panel": "#FFFDF8",
    },
    "emerald_gold": {
        "name": "Deep green & gold", "dark": True,
        "bg": "#0E3A2D", "bg2": "#17543F", "ink": "#F7F3E8", "muted": "#C6D8CC",
        "gold": "#D2AC57", "gold_light": "#EBCF8B", "footer": "#0A2A20", "footer_ink": "#F3EBDA",
        "sky": ["#0C2E24", "#2F5E4A", "#D9A86A"], "panel": "#123F31",
    },
    "slate_cream": {
        "name": "Slate, cream & gold", "dark": True,
        "bg": "#323C46", "bg2": "#47525E", "ink": "#F4EDDE", "muted": "#D3CCBD",
        "gold": "#CFA44C", "gold_light": "#E7C987", "footer": "#252D35", "footer_ink": "#F4EDDE",
        "sky": ["#2B343D", "#5C6773", "#D7B07A"], "panel": "#3A4550",
    },
    "sand_charcoal": {
        "name": "Sand, charcoal & gold", "dark": False,
        "bg": "#E9DDC9", "bg2": "#D9C7A8", "ink": "#272727", "muted": "#55504A",
        "gold": "#9E7A2F", "gold_light": "#B8913F", "gold_text": "#6B501C", "footer": "#2B2A28", "footer_ink": "#F1E7D5",
        "sky": ["#E3D3B8", "#EED9B6", "#E2A86B"], "panel": "#F3EAD9",
    },
    "burgundy_cream": {
        "name": "Burgundy, cream & gold", "dark": True,
        "bg": "#561923", "bg2": "#71242F", "ink": "#F7ECDD", "muted": "#E4CFC0",
        "gold": "#D5AD5C", "gold_light": "#EED08E", "footer": "#3D1118", "footer_ink": "#F7ECDD",
        "sky": ["#3F1018", "#7B3340", "#E0A066"], "panel": "#5F1C27",
    },
    "charcoal_gold": {
        "name": "Charcoal & gold", "dark": True,
        "bg": "#17171A", "bg2": "#26262B", "ink": "#FFFFFF", "muted": "#CFCFD4",
        "gold": "#CDA54E", "gold_light": "#E9CB82", "footer": "#0F0F11", "footer_ink": "#F3EBDA",
        "sky": ["#101014", "#34303A", "#C78A55"], "panel": "#202024",
    },
}


SIGNATURE = ["navy_gold", "charcoal_gold", "emerald_gold", "ivory_ink"]


def signature(settings: dict | None) -> list[str]:
    ids = [p for p in ((settings or {}).get("signature_palettes") or SIGNATURE) if p in PALETTES]
    return ids or list(SIGNATURE)


def get_palette(pid: str | None) -> dict:
    return PALETTES.get(pid or "", PALETTES["navy_gold"])


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def luminance(rgb: tuple[int, int, int]) -> float:
    def ch(c: float) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)
