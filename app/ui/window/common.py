"""Small helpers shared by MainWindow and its parts."""
from __future__ import annotations

import os


def asset_path(name: str) -> str:
    """A file in assets/ (inside the exe when frozen)."""
    import sys
    here = os.path.abspath(__file__)                  # app/ui/window/common.py
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.dirname(here))))
    return os.path.join(base, "assets", name)


def iso_lang(tag: str) -> str:
    return (tag or "en").split("-")[0].lower()
