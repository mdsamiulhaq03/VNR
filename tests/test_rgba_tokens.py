"""Colour tokens written as rgba() strings (ACCENT_SOFT, …) are for the stylesheet only:
QColor can't read them and paints black. Painting code must not use them directly."""
import re
from pathlib import Path


def test_no_painting_with_rgba_tokens():
    from app.ui import theme
    rgba = {k for k, v in theme.PALETTES["dark"].items() if str(v).startswith("rgba")}
    assert "ACCENT_SOFT" in rgba
    ui = Path(theme.__file__).parent
    bad = []
    for f in ui.rglob("*.py"):
        if f.name == "theme.py":
            continue
        text = f.read_text("utf-8")
        for tok in rgba:
            if re.search(rf"QColor\(\s*theme\.{tok}\b|resolve\(\s*['\"]{tok}['\"]", text):
                bad.append(f"{f.name}: {tok}")
    assert not bad, bad
