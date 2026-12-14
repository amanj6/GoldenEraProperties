"""Placeholder until the PaddleOCR worker is added (see paddle_worker)."""
from __future__ import annotations


def available() -> tuple[bool, str]:
    return False, "PaddleOCR isn't installed on this computer."
