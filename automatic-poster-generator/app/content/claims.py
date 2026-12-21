"""What a post claims, and whether it is developer material (pure checks on the stored post)."""
from __future__ import annotations


def is_developer(p: dict) -> bool:
    """Developer material, whatever the post calls itself."""
    comp = p.get("composition") or {}
    return p.get("kind") == "developer" or comp.get("layout") == "developer" or \
        any(isinstance(s, dict) and s.get("layout") == "developer" for s in comp.get("slides") or [])


def is_offer(p: dict) -> bool:
    return is_developer(p) or p.get("category") == "developer"
