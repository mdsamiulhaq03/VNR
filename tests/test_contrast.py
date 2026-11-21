"""Secondary and placeholder text meet WCAG AA (4.5:1) on every surface, both themes."""
import pytest

from app.ui import theme


def _lum(h: str) -> float:
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("text", ["TEXT", "TEXT_2", "TEXT_3"])
def test_text_tokens_are_readable(mode, text):
    pal = theme.PALETTES[mode]
    for surface in ("BG", "BG_2", "PANEL", "CARD", "ELEVATED", "HOVER"):
        assert _ratio(pal[text], pal[surface]) >= 4.5, (mode, text, surface)


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_hierarchy_stays(mode):
    pal = theme.PALETTES[mode]
    on = pal["CARD"]
    assert _ratio(pal["TEXT"], on) > _ratio(pal["TEXT_2"], on) > _ratio(pal["TEXT_3"], on)
