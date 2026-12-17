"""VN Reader design system: Apple-inspired, with a Light and a Dark theme.

Tokens are module attributes (theme.TEXT, theme.PANEL, ...). set_mode() rewrites them for
the other theme and re-styles the running app: the stylesheet and palette are rebuilt, and
icons made with icon() re-colour themselves because they remember their colour *role*
("TEXT_2"), not the hex value. Widgets that paint themselves read theme.X in paintEvent.
"""
from __future__ import annotations

import re

import hashlib
import os
import sys
import tempfile
from functools import lru_cache

from PySide6.QtCore import (QByteArray, QEvent, QObject, QRect, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QIcon, QIconEngine, QPainter,
                           QPalette, QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QAbstractSlider,
                               QAbstractSpinBox, QApplication, QComboBox, QDialog,
                               QProxyStyle, QScrollBar, QStyleFactory, QWidget)

# ---------------------------------------------------------------- palettes
# AB 1 "Stage + Console" (design canvas): a dusk-violet dark with one pink accent.
# Dark: flat surface layers (bg -> panel -> card -> hover) separated by hairlines.
# Light: the same roles as lavender-tinted greys with white panels and cards; the pink
# is deepened so text on it and it on white both pass 4.5:1.
# BORDER is the solid colour an 8% white hairline gives over the panel (painting code
# needs hex).
PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "BG": "#F6F4FA", "BG_2": "#EFECF5", "PANEL": "#FBFAFD", "ELEVATED": "#F1EEF6",
        "CARD": "#FFFFFF", "HOVER": "#EBE7F2", "BORDER": "#E4E0EC", "BORDER_HOVER": "#CFC9DA",
        "BORDER_STRONG": "#8E86A2",          # controls: 3.4:1 on panel, 3.2:1 on bg
        "TEXT": "#17131F", "TEXT_SOFT": "#3A3448", "TEXT_2": "#5B5470",
        "TEXT_3": "#635C76",                 # 4.5:1+ on every surface
        "CHIP": "#EEEAF5", "TRACK": "#DDD7E8", "STATUS_BG": "#EFECF5",
        "ACCENT": "#6D28D9", "ACCENT_HOVER": "#5B21B6", "ACCENT_PRESSED": "#4C1D95",
        "ACCENT_SOFT": "rgba(109, 40, 217, 0.10)", "ON_ACCENT": "#FFFFFF",
        "ACCENT_TEXT": "#5B21B6",
        "OK": "#15803D", "WARN": "#B45309", "DANGER": "#DC2626", "STOP": "#DC2626",
        "OK_TEXT": "#15803D", "WARN_TEXT": "#92400E", "DANGER_TEXT": "#B91C1C",
        "OK_SOFT": "rgba(21, 128, 61, 0.10)", "WARN_SOFT": "rgba(217, 119, 6, 0.10)",
        "DANGER_SOFT": "rgba(220, 38, 38, 0.08)",
        "FEMALE": "#C2185B", "MALE": "#0369A1", "UNKNOWN": "#77708A",
        "NAME": "#0284C7", "DIALOGUE": "#6D28D9",
        "SIDEBAR": "#F6F4FA", "GLASS": "rgba(255, 255, 255, 0.95)",
        "SHADOW": "rgba(23, 19, 31, 0.14)", "SCRIM": "rgba(23, 19, 31, 0.28)",
        "SELECTION": "#E4D9FB", "SCROLL": "#CFC9DA", "SCROLL_HOVER": "#A9A1B8",
        # achievement rarities (Achievements page, unlock card): 4.5:1+ on CARD
        "RAR_COMMON": "#5B6577", "RAR_UNCOMMON": "#15803D", "RAR_RARE": "#1D4ED8",
        "RAR_EPIC": "#7E22CE", "RAR_LEGENDARY": "#A35A00",
    },
    # The design canvas tokens (Read / Cast / Voices / Games FINAL boards).
    "dark": {
        "BG": "#0B0A12", "BG_2": "#0E0C16", "PANEL": "#100E18", "ELEVATED": "#1A1726",
        "CARD": "#14121D", "HOVER": "#23202F", "BORDER": "#24212F", "BORDER_HOVER": "#3E3650",
        "BORDER_STRONG": "#6E6684",          # controls: 3.3:1 on card, 3.6:1 on bg
        "TEXT": "#F4F1FA", "TEXT_SOFT": "#D6D1E3", "TEXT_2": "#B8B2C8",
        "TEXT_3": "#A39CB5",                 # 4.5:1+ on every surface
        "CHIP": "#23202F", "TRACK": "#2A2537", "STATUS_BG": "#0E0C16",
        "ACCENT": "#A78BFA", "ACCENT_HOVER": "#C4B5FD", "ACCENT_PRESSED": "#8B5CF6",
        "ACCENT_SOFT": "rgba(167, 139, 250, 0.18)", "ON_ACCENT": "#160F2B",
        "ACCENT_TEXT": "#C4B5FD",
        "OK": "#22C55E", "WARN": "#F59E0B", "DANGER": "#EF4444", "STOP": "#DC2626",
        "OK_TEXT": "#86EFAC", "WARN_TEXT": "#FCD34D", "DANGER_TEXT": "#FCA5A5",
        "OK_SOFT": "rgba(34, 197, 94, 0.12)", "WARN_SOFT": "rgba(245, 158, 11, 0.12)",
        "DANGER_SOFT": "rgba(239, 68, 68, 0.12)",
        "FEMALE": "#F472B6", "MALE": "#7DD3FC", "UNKNOWN": "#A39CB5",
        "NAME": "#7DD3FC", "DIALOGUE": "#A78BFA",
        "SIDEBAR": "#0B0A12", "GLASS": "rgba(16, 14, 24, 0.94)",
        "SHADOW": "rgba(0, 0, 0, 0.55)", "SCRIM": "rgba(6, 5, 10, 0.55)",
        "SELECTION": "#3B2F63", "SCROLL": "#2E2939", "SCROLL_HOVER": "#453E55",
        "RAR_COMMON": "#A3ADBF", "RAR_UNCOMMON": "#4ADE80", "RAR_RARE": "#60A5FA",
        "RAR_EPIC": "#C084FC", "RAR_LEGENDARY": "#FBBF24",
    },
}
# Roles an icon colour can stand for (first match wins when a hex value is shared).
_ICON_ROLES = ("TEXT", "TEXT_SOFT", "TEXT_2", "TEXT_3", "ON_ACCENT", "ACCENT", "ACCENT_TEXT",
               "DANGER", "OK", "WARN", "OK_TEXT", "WARN_TEXT", "DANGER_TEXT",
               "FEMALE", "MALE", "UNKNOWN", "NAME", "DIALOGUE", "BORDER_HOVER", "BORDER",
               "BG", "PANEL", "ELEVATED", "CARD")

MODES = ("system", "light", "dark")
PREF = "system"            # what the user picked
MODE = "dark"              # the theme in use ("light" / "dark")

# Tokens (filled by _set_tokens; dark until apply() runs).
BG = BG_2 = PANEL = ELEVATED = CARD = HOVER = BORDER = BORDER_HOVER = SCROLL = SCROLL_HOVER = ""
BORDER_STRONG = ""
TEXT = TEXT_SOFT = TEXT_2 = TEXT_3 = ""
ACCENT = ACCENT_HOVER = ACCENT_PRESSED = ACCENT_SOFT = ON_ACCENT = ACCENT_TEXT = ""
OK = WARN = DANGER = DANGER_SOFT = FEMALE = MALE = UNKNOWN = NAME = DIALOGUE = ""
OK_TEXT = WARN_TEXT = DANGER_TEXT = OK_SOFT = WARN_SOFT = STOP = ""
CHIP = TRACK = STATUS_BG = ""
SIDEBAR = GLASS = SHADOW = SCRIM = SELECTION = ""
RAR_COMMON = RAR_UNCOMMON = RAR_RARE = RAR_EPIC = RAR_LEGENDARY = ""
WHITE = "#FFFFFF"

SANS = "Inter"
HEAD = "Outfit"     # headings (page titles, names, big numbers)
MONO = "JetBrains Mono"
RADIUS = 12         # controls
RADIUS_LG = 18      # cards, the stage, the console
RADIUS_SHEET = 22   # dialogs
RADIUS_POP = 14     # menus, popovers
RADIUS_SM = 10      # small tiles
# Type scale (px) and spacing grid (8 px; 4 px only inside controls).
FS_XS, FS_SM, FS_BASE, FS_MD, FS_LG, FS_XL = 12, 13, 14, 16, 20, 22
FS_OVER = 11        # UPPERCASE overlines (letter-spaced)
FS_READ = 26        # the line being read
HEADER_H = 64       # every page header
RAIL_W = 56         # the page rail
STATUS_H = 28       # the status bar


# Preferences (Settings -> Appearance) layered on the palettes.
_DEFAULT = {m: dict(p) for m, p in PALETTES.items()}
DENSITY = "comfortable"            # or "compact": tighter controls and rows
_motion_pref: bool | None = None   # True: reduce motion; None: follow Windows


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _shade(c: str, k: float) -> str:
    """Lighter (k > 0) or darker (k < 0) version of a hex colour."""
    r, g, b = _rgb(c)
    if k >= 0:
        r, g, b = (int(v + (255 - v) * k) for v in (r, g, b))
    else:
        r, g, b = (int(v * (1 + k)) for v in (r, g, b))
    return f"#{r:02X}{g:02X}{b:02X}"


def set_prefs(accent: str | None = None, read_px: int | None = None,
              density: str | None = None, reduce_motion: bool | None = None,
              follow_windows_motion: bool = False) -> None:
    """Apply Appearance preferences (call restyle() afterwards in a running app).
    accent: '#RRGGBB' or '' for the theme's own accent (pink)."""
    global FS_READ, DENSITY, _reduced, _motion_pref
    if accent is not None:
        for mode, pal in PALETTES.items():
            base = _DEFAULT[mode]
            ok = bool(accent) and len(accent.lstrip("#")) == 6
            if not ok:
                for k in ("ACCENT", "ACCENT_HOVER", "ACCENT_PRESSED", "ACCENT_SOFT",
                          "ACCENT_TEXT", "ON_ACCENT", "DIALOGUE", "SELECTION"):
                    pal[k] = base[k]
                continue
            a = "#" + accent.lstrip("#").upper()
            r, g, b = _rgb(a)
            dark = mode == "dark"
            pal["ACCENT"] = a
            pal["ACCENT_HOVER"] = _shade(a, 0.15 if dark else -0.08)
            pal["ACCENT_PRESSED"] = _shade(a, -0.15)
            pal["ACCENT_SOFT"] = f"rgba({r}, {g}, {b}, {0.18 if dark else 0.12})"
            pal["ACCENT_TEXT"] = _shade(a, 0.35) if dark else _shade(a, -0.2)
            pal["ON_ACCENT"] = ("#160F2B" if _lum(a) > 0.3 else "#FFFFFF")
            pal["DIALOGUE"] = a
            pal["SELECTION"] = _shade(a, -0.55) if dark else _shade(a, 0.80)
    if read_px is not None:
        FS_READ = max(16, min(32, int(read_px)))
    if density is not None:
        DENSITY = density if density in ("compact", "comfortable") else "comfortable"
    if reduce_motion is not None or follow_windows_motion:
        _motion_pref = True if reduce_motion else None
        _reduced = True if reduce_motion else None      # None: ask Windows again
    _set_tokens(MODE)


def restyle() -> None:
    """Re-apply the stylesheet after set_prefs() (everything follows at once)."""
    app = QApplication.instance()
    if app is None:
        return
    _restyle(app)
    for w in app.topLevelWidgets():
        w.update()
    if notifier is not None:
        notifier.changed.emit(MODE)


def _set_tokens(mode: str) -> None:
    global MODE
    MODE = mode if mode in PALETTES else "dark"
    g = globals()
    for k, v in PALETTES[MODE].items():
        g[k] = v


_set_tokens("dark")


def role_of(color: str) -> str:
    """The token name a colour value belongs to in the current theme ('' if none)."""
    c = (color or "").strip().lower()
    if not c:
        return ""
    if c.upper() in PALETTES[MODE]:
        return c.upper()                    # already a role name ("TEXT_2")
    for r in _ICON_ROLES:
        if PALETTES[MODE][r].lower() == c:
            return r
    return ""


def rarity(name: str) -> str:
    """An achievement rarity's colour ("common" ... "legendary") in this theme."""
    return PALETTES[MODE].get("RAR_" + (name or "common").upper(), PALETTES[MODE]["TEXT_2"])


def resolve(color_or_role: str) -> str:
    """A role name ("TEXT_2") or a colour value -> a colour value for the current theme."""
    if color_or_role and color_or_role.upper() in PALETTES[MODE]:
        return PALETTES[MODE][color_or_role.upper()]
    return color_or_role


def avatar_color(name: str) -> str:
    """Quiet avatar fills so faces still differ a little."""
    tones = (["#ECEEF2", "#EEEDF3", "#E9EDF1", "#EFECEF", "#EAEEEC"] if MODE == "light" else
             ["#25252B", "#28272E", "#24262B", "#2A262B", "#25292A"])
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest()[:6], 16)
    return tones[h % len(tones)]


def gender_color(g: str) -> str:
    return {"female": FEMALE, "male": MALE}.get(g, UNKNOWN)


def char_colour(rec: dict | None) -> str:
    """A character's colour: their name colour from the game when known, else their
    gender colour."""
    rec = rec or {}
    own = rec.get("colour")                     # picked on the Cast page
    if isinstance(own, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", own):
        return readable(own.upper())
    rgb = rec.get("name_colour")
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        try:
            r, g, b = (max(0, min(255, int(v))) for v in rgb[:3])
            return readable(f"#{r:02X}{g:02X}{b:02X}")
        except (TypeError, ValueError):
            pass
    return gender_color(rec.get("gender", "unknown"))


def _lum(hex_: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def readable(hex_: str) -> str:
    """A game's name colour as text on this theme: in light mode a pale colour (a yellow,
    a mint) is darkened until it reads on white (3:1, it's bold); dark mode keeps it."""
    if MODE != "light" or not re.fullmatch(r"#[0-9A-Fa-f]{6}", hex_ or ""):
        return hex_
    c = hex_
    for _ in range(12):
        if (1.05) / (_lum(c) + 0.05) >= 3.2:
            break
        c = mix(c, "#000000", 0.12).upper()
    return c


# ---------------------------------------------------------------- motion
_reduced: bool | None = None


def reduced_motion() -> bool:
    """Windows "Show animations in Windows" is off."""
    global _reduced
    if _reduced is None:
        _reduced = False
        try:
            import ctypes
            v = ctypes.c_bool(True)
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(v), 0):
                _reduced = not v.value
        except Exception:
            pass
    return _reduced


def motion(ms: int) -> int:
    """Animation length: 0 when the user turned animations off."""
    return 0 if reduced_motion() else ms


# ---------------------------------------------------------------- assets
def asset_dir(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    return os.path.join(base, "assets", *parts)


_fonts_loaded = False


def load_fonts() -> bool:
    """The bundled fonts (OFL): Inter for text, Outfit for headings, JetBrains Mono for
    numbers. Segoe UI / Consolas when a file is missing."""
    global _fonts_loaded, SANS, MONO, HEAD
    if _fonts_loaded:
        return SANS == "Inter"
    _fonts_loaded = True
    fams = set()
    d = asset_dir("fonts")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        low = f.lower()
        if low.endswith(".ttf") and low.startswith(("inter", "outfit", "jetbrainsmono")):
            i = QFontDatabase.addApplicationFont(os.path.join(d, f))
            if i >= 0:
                fams.update(QFontDatabase.applicationFontFamilies(i))
    installed = set(QFontDatabase.families()) | fams
    SANS = "Inter" if "Inter" in installed else "Segoe UI Variable Text"
    HEAD = "Outfit" if "Outfit" in installed else SANS
    MONO = "JetBrains Mono" if "JetBrains Mono" in installed else "Consolas"
    return SANS == "Inter"


def mono(size: float = 9.5, weight=QFont.Normal) -> QFont:
    """Numbers and key caps."""
    f = QFont(MONO)
    f.setPointSizeF(size)
    f.setWeight(weight)
    f.setStyleHint(QFont.Monospace)
    return f


def sans(size: float = 10, weight=QFont.Normal) -> QFont:
    f = QFont(SANS)
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


@lru_cache(maxsize=512)
def _svg(name: str) -> str:
    path = asset_dir("icons", f"{name}.svg")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def has_icon(name: str) -> bool:
    return bool(_svg(name))


def _dpr() -> float:
    app = QApplication.instance()
    if app is not None and app.primaryScreen() is not None:
        return max(1.0, app.primaryScreen().devicePixelRatio()) * 1.5
    return 2.0


@lru_cache(maxsize=2048)
def _render(name: str, color: str, size: int, stroke: float) -> QPixmap:
    from PySide6.QtSvg import QSvgRenderer
    svg = _svg(name).replace("currentColor", color).replace(
        'stroke-width="2"', f'stroke-width="{stroke}"')
    dpr = _dpr()
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    if svg:
        r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r.render(p, QRectF(0, 0, pm.width(), pm.height()))
        p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name: str, color: str = "TEXT", size: int = 16, stroke: float = 2.0) -> QPixmap:
    """A Lucide icon as a crisp pixmap (a fixed image: use icon() where it should follow
    theme changes)."""
    return _render(name, resolve(color), size, stroke)


def img_src(name: str, color: str = "TEXT", size: int = 14) -> str:
    """A Lucide icon as a small PNG file, for rich text: <img src="…" width=… height=…>
    (Qt's rich text can't draw an SVG with a theme colour itself). Cached per colour."""
    col = resolve(color)
    d = os.path.join(tempfile.gettempdir(), "vnreader_img")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{name}_{col.lstrip('#')}_{size}.png")
    if not os.path.exists(path):
        pm = _render(name, col, size, 2.0)
        pm.save(path, "PNG")
    return path.replace("\\", "/")


def img_tag(name: str, color: str = "TEXT", size: int = 13) -> str:
    return (f"<img src='{img_src(name, color, size)}' width='{size}' height='{size}' "
            "style='vertical-align: middle'>")


class _RoleIcon(QIconEngine):
    """A Lucide icon that picks its colours when painted, so it follows the theme."""

    def __init__(self, name: str, normal: str, active: str, disabled: str, size: int):
        super().__init__()
        self.name, self.size = name, size
        # Remember roles where possible; literal colours stay as they are.
        self.cols = {m: (role_of(c) or c) for m, c in
                     ((QIcon.Normal, normal), (QIcon.Active, active),
                      (QIcon.Selected, active), (QIcon.Disabled, disabled))}

    def _pm(self, mode) -> QPixmap:
        return _render(self.name, resolve(self.cols.get(mode, self.cols[QIcon.Normal])),
                       self.size, 2.0)

    def paint(self, painter: QPainter, rect: QRect, mode, state):
        side = min(rect.width(), rect.height())     # a wide rect: the glyph sits left,
        painter.drawPixmap(QRect(rect.x(), rect.y() + (rect.height() - side) // 2,
                                 side, side), self._pm(mode))   # the rest is a gap

    def pixmap(self, size: QSize, mode, state) -> QPixmap:
        pm = self._pm(mode)
        if size.width() > size.height() > 0:        # icon + gap (button(): icon, then text)
            dpr = pm.devicePixelRatio()
            out = QPixmap(int(size.width() * dpr), int(size.height() * dpr))
            out.fill(Qt.transparent)
            out.setDevicePixelRatio(dpr)
            p = QPainter(out)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(0, 0, size.height(), size.height()), pm,
                         QRectF(pm.rect()))
            p.end()
            return out
        if size.width() and pm.width() != int(size.width() * pm.devicePixelRatio()):
            return pm.scaled(size * pm.devicePixelRatio(), Qt.KeepAspectRatio,
                             Qt.SmoothTransformation)
        return pm

    def actualSize(self, size: QSize, mode, state) -> QSize:
        return size

    def clone(self):
        c = _RoleIcon(self.name, "", "", "", self.size)
        c.cols = dict(self.cols)
        return c


def icon(name: str, color: str = "TEXT", size: int = 16, active: str | None = None,
         disabled: str = "TEXT_3") -> QIcon:
    """A theme-following icon with normal / hover / disabled colours."""
    return QIcon(_RoleIcon(name, color, active or color, disabled, size))


# Small images the stylesheet needs (switch knobs, chevrons): one set per theme.
def _qss_images() -> dict[str, str]:
    d = os.path.join(tempfile.gettempdir(), f"vnreader_theme_v11_{MODE}")
    os.makedirs(d, exist_ok=True)
    knob = "#FFFFFF"
    off_track = BORDER_STRONG           # 3:1+ against the card (WCAG 1.4.11)
    files = {
        "sw_off": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22">'
                  f'<rect x="0" y="0" width="38" height="22" rx="11" fill="{off_track}"/>'
                  f'<circle cx="11" cy="11" r="9" fill="{knob}"/></svg>',
        "sw_on": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22">'
                 f'<rect x="0" y="0" width="38" height="22" rx="11" fill="{ACCENT}"/>'
                 f'<circle cx="27" cy="11" r="9" fill="{knob}"/></svg>',
        "sw_off_dis": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22" '
                      f'opacity="0.45"><rect x="0" y="0" width="38" height="22" rx="11" '
                      f'fill="{off_track}"/><circle cx="11" cy="11" r="9" fill="{knob}"/></svg>',
        "sw_on_dis": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22" '
                     f'opacity="0.45"><rect x="0" y="0" width="38" height="22" rx="11" '
                     f'fill="{ACCENT}"/><circle cx="27" cy="11" r="9" fill="{knob}"/></svg>',
        "radio_off": f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
                     f'<circle cx="8" cy="8" r="7.25" fill="{PANEL}" stroke="{BORDER_HOVER}" '
                     f'stroke-width="1.5"/></svg>',
        "radio_on": f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
                    f'<circle cx="8" cy="8" r="8" fill="{ACCENT}"/>'
                    f'<circle cx="8" cy="8" r="3" fill="#FFFFFF"/></svg>',
        "check": f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
                 f'viewBox="0 0 24 24" fill="none" stroke="{ACCENT}" stroke-width="2.5" '
                 f'stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    }
    out = {}
    for k, svg in files.items():
        p = os.path.join(d, k + ".svg")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(svg)
        out[k] = p.replace("\\", "/")
    chev = _svg("chevron-down").replace("currentColor", TEXT_2).replace(
        'stroke-width="2"', 'stroke-width="2.25"')
    p = os.path.join(d, "chevron.svg")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(chev or files["radio_off"])
    out["chevron"] = p.replace("\\", "/")
    return out


def mix(a: str, b: str, t: float) -> str:
    """Colour a moved t (0..1) of the way towards colour b, as #rrggbb (tokens in,
    a token-derived colour out)."""
    ca, cb = QColor(a), QColor(b)
    f = max(0.0, min(1.0, t))
    return QColor(round(ca.red() + (cb.red() - ca.red()) * f),
                  round(ca.green() + (cb.green() - ca.green()) * f),
                  round(ca.blue() + (cb.blue() - ca.blue()) * f)).name()


def build_qss() -> str:
    im = _qss_images()
    light = MODE == "light"
    card_border = BORDER                   # hairlines in both themes (no shadows)
    seg_on = PANEL if light else HOVER
    compact = DENSITY == "compact"
    btn_pad = "4px 12px" if compact else "6px 14px"
    in_pad = "3px 8px" if compact else "5px 10px"
    item_pad = "4px 8px" if compact else "7px 10px"
    nav_pad = "5px 10px" if compact else "7px 10px"
    warn_soft = "rgba(217, 119, 6, 0.10)" if light else "rgba(245, 158, 11, 0.12)"
    hero_tint = mix(CARD, ACCENT, 0.06 if light else 0.11)   # the line card's glow
    # Disabled text: clearly fainter than muted text (TEXT_3 alone looked enabled).
    # (WCAG exempts disabled controls from the contrast minimum.)
    dis = mix(TEXT_3, CARD, 0.45)
    field_bg = CARD if light else BG_2        # fields: a quiet well, ringed (canvas)
    acc_rgb = ", ".join(str(v) for v in _rgb(ACCENT))
    panel_rgb = ", ".join(str(v) for v in _rgb(PANEL))
    bg_rgb = ", ".join(str(v) for v in _rgb(BG))
    return f"""
* {{ font-family: "{SANS}"; font-size: {FS_SM}px; color: {TEXT}; outline: none; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#page, QWidget#workspace, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QWidget#inspector {{ background: {PANEL}; border-left: 1px solid {BORDER}; }}
QWidget#inspector QScrollArea, QWidget#inspector QScrollArea > QWidget > QWidget {{ background: {PANEL}; }}
QWidget#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QWidget#toolbar {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}
QWidget#transport {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QWidget#transparent {{ background: transparent; }}
QFrame#panel, QFrame#card {{ background: {CARD}; border: 1px solid {card_border};
    border-radius: {RADIUS_LG}px; }}
QFrame#group {{ background: {CARD}; border: 1px solid {card_border}; border-radius: {RADIUS_LG}px; }}
QFrame#hline {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#vline {{ background: {BORDER}; max-width: 1px; min-width: 1px; border: none; }}
QFrame#row, QFrame#castRow {{ background: transparent; border-radius: {RADIUS}px; }}
QFrame#row:hover, QFrame#castRow:hover {{ background: {HOVER}; }}
QFrame#row[selected="true"] {{ background: {ACCENT_SOFT}; }}
QFrame#callout {{ background: {ACCENT_SOFT}; border: none; border-radius: {RADIUS}px; }}
QFrame#callout[tone="warn"] {{ background: {warn_soft}; }}
QFrame#callout[tone="danger"] {{ background: {DANGER_SOFT}; }}
QFrame#skeleton {{ background: {HOVER}; border: none; border-radius: 6px; }}
QFrame#chip {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 13px; }}
QFrame#chip[on="true"] {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; }}
QWidget#collapseHead {{ background: transparent; }}
QWidget#settingRow {{ background: transparent; }}
QPushButton#swatchBtn {{ background: transparent; border: 2px solid transparent;
    border-radius: 13px; padding: 0; min-height: 0; }}
QPushButton#swatchBtn:hover {{ border-color: {BORDER_HOVER}; }}
QPushButton#swatchBtn:checked {{ border-color: {TEXT}; background: transparent; }}
QLabel#rowTitle {{ font-size: {FS_SM}px; font-weight: 500; color: {TEXT}; }}
QLabel#rowWarn {{ font-size: {FS_XS}px; color: {WARN}; }}
QLabel#rowWarn[tone="danger"] {{ color: {DANGER}; }}

QToolTip {{ background: {ELEVATED}; color: {TEXT}; border: 1px solid {BORDER_HOVER};
            padding: 6px 9px; border-radius: 8px; font-size: {FS_XS}px; }}

/* ---- text: 11 / 12 / 13 / 14 / 16 / 20 / 22 px ---- */
QLabel#pageTitle {{ font-family: "{HEAD}"; font-size: {FS_XL}px; font-weight: 700; color: {TEXT}; letter-spacing: -0.2px; }}
QLabel#pageSubtitle {{ font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#soft {{ color: {TEXT_SOFT}; }}
QLabel#accentText {{ color: {ACCENT_TEXT}; }}
QLabel#cardTitle {{ font-family: "{HEAD}"; font-size: 17px; font-weight: 600; color: {TEXT}; }}
QLabel#title {{ font-family: "{HEAD}"; font-size: {FS_MD}px; font-weight: 600; color: {TEXT}; letter-spacing: -0.1px; }}
QLabel#section {{ font-family: "{HEAD}"; font-size: {FS_BASE}px; font-weight: 600; color: {TEXT}; }}
QLabel#muted, QLabel#hint {{ color: {TEXT_2}; }}
QLabel#faint {{ color: {TEXT_3}; }}
QLabel#footnote {{ font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#statusLine {{ font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#statusLine[tone="ok"] {{ color: {OK}; }}
QLabel#statusLine[tone="warn"] {{ color: {WARN}; }}
QLabel#statusLine[tone="danger"] {{ color: {DANGER}; }}
QLabel#mono {{ font-family: "{MONO}"; font-size: 11.5px; color: {TEXT_2}; }}
QLabel#soft {{ font-size: 11.5px; color: {TEXT_SOFT}; }}
QLabel#path {{ font-family: "{MONO}"; font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#number {{ font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#brand {{ font-family: "{HEAD}"; font-size: {FS_BASE}px; font-weight: 600; color: {TEXT}; }}
QLabel#speaker {{ font-family: "{HEAD}"; font-size: {FS_MD}px; font-weight: 600; letter-spacing: -0.1px; }}
QLabel#dialogue {{ font-size: {FS_LG}px; color: {TEXT}; }}
QLabel#transcript {{ color: {TEXT_2}; }}
QLabel#kbd {{ font-size: {FS_XS}px; font-weight: 500; color: {TEXT};
              background: {ELEVATED}; border: 1px solid {BORDER}; border-bottom-width: 2px;
              border-radius: 5px; padding: 1px 6px; }}
QLabel#badge, QLabel#pill {{ font-size: 11px; font-weight: 500; color: {TEXT_SOFT};
                background: {CHIP}; border: 1px solid transparent; border-radius: 10px;
                padding: 2px 9px; min-height: 16px; max-height: 22px; }}
QLabel#pill[tone="accent"] {{ color: {ACCENT_TEXT}; background: {ACCENT_SOFT}; border-color: transparent; }}
QLabel#badge[dim="true"] {{ color: {TEXT_3}; background: transparent; border: 1px dashed {BORDER_HOVER}; }}
QListWidget#gameList {{ background: transparent; border: none; padding: 0; }}
QListWidget#gameList::item {{ padding: 0; border: none; background: transparent; }}
QListWidget#gameList::item:hover, QListWidget#gameList::item:selected {{
    background: transparent; border: none; }}
QLabel#pill[tone="ok"] {{ color: {OK_TEXT}; background: {OK_SOFT}; }}
QLabel#pill[tone="warn"] {{ color: {WARN_TEXT}; background: {WARN_SOFT}; }}
QLabel#pill[tone="danger"] {{ color: {DANGER_TEXT}; background: {DANGER_SOFT}; border-color: transparent; }}
QLabel#statusChip {{ font-size: {FS_XS}px; color: {TEXT_SOFT}; background: {CHIP};
    border: 1px solid {BORDER}; border-radius: 13px; padding: 0 12px;
    min-height: 26px; max-height: 26px; }}
QLabel#statusChip[tone="ok"] {{ color: {OK_TEXT}; background: {OK_SOFT}; border-color: rgba(34, 197, 94, 0.35); }}
QLabel#statusChip[tone="warn"] {{ color: {WARN_TEXT}; background: {WARN_SOFT}; border-color: rgba(245, 158, 11, 0.35); }}
QLabel#statusChip[tone="danger"] {{ color: {DANGER_TEXT}; background: {DANGER_SOFT}; border-color: rgba(239, 68, 68, 0.35); }}
QLabel#toast {{ background: {GLASS}; border: 1px solid {BORDER}; border-radius: 18px;
                padding: 8px 16px; color: {TEXT}; }}
QLabel#checklist {{ font-size: {FS_XS}px; color: {TEXT_2}; }}
QLabel#errorText {{ font-size: {FS_XS}px; color: {DANGER}; }}
QFrame#banner {{ background: {ELEVATED}; border: none; border-radius: {RADIUS}px; }}
QFrame#banner[tone="danger"] {{ background: {DANGER_SOFT}; }}
QFrame#banner[tone="warn"] {{ background: {ELEVATED}; }}

/* ---- buttons: primary > secondary > ghost/link > icon; danger is red ---- */
QPushButton, QToolButton {{ background: transparent; color: {TEXT}; border: 1px solid {BORDER_HOVER};
    border-radius: 10px; padding: {btn_pad}; min-height: 20px; font-weight: 500; }}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; border-color: {BORDER_STRONG}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {HOVER}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {dis}; background: transparent;
    border-color: {BORDER}; }}
QPushButton:focus, QToolButton:focus {{ border: 1px solid {TEXT}; }}
QPushButton:checked, QToolButton:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT};
    color: {ACCENT_TEXT}; }}
QPushButton#primary {{ background: {ACCENT}; color: {ON_ACCENT}; border: 1px solid {ACCENT};
    font-weight: 700; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:pressed {{ background: {ACCENT_PRESSED}; border-color: {ACCENT_PRESSED}; }}
QPushButton#primary:disabled {{ background: {ELEVATED}; color: {dis}; border-color: {ELEVATED}; }}
QPushButton#primary:focus {{ border: 1px solid {TEXT}; }}
QPushButton#primary[tone="danger"] {{ background: {DANGER}; border-color: {DANGER}; }}
QPushButton#primary[tone="danger"]:hover {{ background: {DANGER}; border-color: {TEXT_3}; }}
QPushButton#danger {{ background: transparent; color: {DANGER}; border: 1px solid transparent; }}
QPushButton#danger:hover {{ background: {DANGER_SOFT}; }}
QPushButton#danger:focus {{ border: 1px solid {DANGER}; }}
QPushButton#dangerSolid {{ background: {STOP}; color: {WHITE}; border: 1px solid {STOP};
    font-weight: 600; border-radius: 12px; }}
QPushButton#dangerSolid:hover {{ border-color: {DANGER_TEXT}; }}
QPushButton#ghost, QToolButton#ghost {{ background: transparent; border: 1px solid transparent;
    color: {ACCENT_TEXT}; font-weight: 600; }}
QPushButton#quiet {{ background: transparent; border: 1px solid transparent; color: {TEXT_SOFT};
    padding: 0 10px; min-height: 32px; max-height: 32px; border-radius: 9px; font-size: {FS_XS}px; }}
QPushButton#quiet:hover {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#warnSolid {{ background: {WARN}; color: #1A1206; border: 1px solid {WARN};
    border-radius: 8px; font-weight: 600; padding: 2px 10px; }}
QPushButton#softAccent {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; border: 1px solid transparent;
    border-radius: 8px; font-weight: 600; padding: 2px 10px; }}
QPushButton#softAccent:hover {{ border-color: {ACCENT}; }}
QPushButton#ghost:hover, QToolButton#ghost:hover {{ background: {ACCENT_SOFT}; }}
QPushButton#ghost:checked, QToolButton#ghost:checked {{ background: {ACCENT_SOFT}; }}
QPushButton#ghost:focus {{ border: 1px solid {TEXT}; }}
QPushButton#icon, QToolButton#icon {{ background: transparent; border: 1px solid transparent;
    padding: 4px; min-width: 18px; border-radius: 8px; }}
QPushButton#icon:hover, QToolButton#icon:hover {{ background: {HOVER}; }}
QPushButton#icon:pressed, QToolButton#icon:pressed {{ background: {BORDER}; }}
QPushButton#icon:checked, QToolButton#icon:checked {{ background: {ACCENT_SOFT}; }}
QPushButton#icon:focus {{ border: 1px solid {TEXT}; }}
QPushButton#iconDanger {{ background: transparent; border: 1px solid transparent; padding: 4px;
    min-width: 18px; border-radius: 8px; }}
QPushButton#iconDanger:hover {{ background: {DANGER_SOFT}; }}
QPushButton#iconDanger:focus {{ border: 1px solid {DANGER}; }}
QPushButton#seg {{ background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 4px 12px; color: {TEXT_2}; font-weight: 500; }}
QPushButton#seg:hover {{ color: {TEXT}; }}
QPushButton#seg:checked {{ background: {seg_on}; color: {TEXT}; border: 1px solid {BORDER_HOVER};
    font-weight: 600; }}
QWidget#segmented {{ background: {BG_2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#nav {{ background: transparent; border: none; border-left: 3px solid transparent;
    border-radius: 8px; text-align: left; padding: {nav_pad}; color: {TEXT_2}; font-weight: 500; }}
QPushButton#nav:hover {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#nav:checked {{ background: {ACCENT_SOFT}; color: {TEXT}; font-weight: 600;
    border-left: 3px solid {ACCENT}; border-top-left-radius: 2px; border-bottom-left-radius: 2px; }}
QPushButton#nav:focus {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#rail {{ background: transparent; border: none; border-radius: 12px; padding: 0;
    min-height: 40px; max-height: 40px; min-width: 40px; max-width: 40px; }}
QPushButton#rail:hover {{ background: {HOVER}; }}
QPushButton#rail:checked {{ background: {ACCENT_SOFT}; }}
QPushButton#rail:focus {{ border: 1px solid {TEXT}; }}
QPushButton#gameRow {{ background: transparent; border: none; border-radius: 10px;
    padding: 0; text-align: left; min-height: 40px; }}
QPushButton#gameRow:hover, QPushButton#gameRow:focus {{ background: {HOVER}; }}
QPushButton#seg:focus, QPushButton#chipBtn:focus,
QPushButton#pillChip:focus, QPushButton#link:focus {{ border: 1px solid {TEXT}; }}
QPushButton#roundPrimary {{ background: {ACCENT}; border: none; border-radius: 18px; padding: 0;
    min-height: 36px; max-height: 36px; min-width: 36px; max-width: 36px; }}
QPushButton#roundPrimary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#dropzone {{ background: {PANEL}; border: 1.5px dashed {BORDER_HOVER};
    border-radius: {RADIUS_LG}px; color: {TEXT_2}; }}
QPushButton#dropzone:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton#link {{ background: transparent; border: none; color: {ACCENT}; padding: 0;
    font-weight: 500; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#chipBtn {{ background: {CHIP}; border: 1px solid transparent; border-radius: 14px;
    padding: 4px 11px; font-size: {FS_XS}px; color: {TEXT_SOFT}; min-height: 18px; }}
QPushButton#chipBtn:hover {{ color: {TEXT}; border-color: {BORDER_HOVER}; }}
QPushButton#chipBtn:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {ACCENT_TEXT}; }}
QPushButton#chipBtn[dim="true"] {{ color: {TEXT_3}; border-style: dashed; }}
QPushButton#statusPill {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 12px;
    padding: 4px 10px; font-size: {FS_XS}px; color: {TEXT_2}; text-align: left; }}
QPushButton#statusPill:hover {{ border-color: {BORDER_HOVER}; color: {TEXT}; }}

/* ---- inputs ---- */
QLineEdit, QComboBox, QKeySequenceEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {field_bg}; border: 1px solid {BORDER_STRONG}; border-radius: 11px;
    padding: {in_pad}; selection-background-color: {SELECTION}; selection-color: {TEXT};
    min-height: 18px; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QTextEdit:hover,
QPlainTextEdit:hover {{ border-color: {TEXT_2}; }}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus, QKeySequenceEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit[invalid="true"], QComboBox[invalid="true"] {{ border: 1px solid {DANGER}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {dis};
    background: {ELEVATED}; border-color: {ELEVATED}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({im['chevron']}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER_HOVER};
    border-radius: {RADIUS_POP}px; padding: 4px; selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT}; outline: none; }}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 2px 8px; border-radius: 6px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button {{ border: none; width: 16px; background: transparent; }}

QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 38px; height: 22px; image: url({im['sw_off']}); }}
QCheckBox::indicator:checked {{ image: url({im['sw_on']}); }}
QCheckBox::indicator:disabled {{ image: url({im['sw_off_dis']}); }}
QCheckBox::indicator:checked:disabled {{ image: url({im['sw_on_dis']}); }}
QCheckBox:disabled {{ color: {dis}; }}
QCheckBox:focus {{ color: {TEXT}; text-decoration: underline; }}
QRadioButton {{ spacing: 8px; }}
QRadioButton::indicator {{ width: 16px; height: 16px; image: url({im['radio_off']}); }}
QRadioButton::indicator:checked {{ image: url({im['radio_on']}); }}

QSlider::groove:horizontal {{ height: 4px; background: {HOVER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {WHITE}; width: 16px; height: 16px; margin: -6px 0;
    border-radius: 8px; border: 1px solid {BORDER_HOVER}; }}
QSlider::handle:horizontal:hover {{ border-color: {ACCENT}; }}
QSlider::sub-page:horizontal:disabled {{ background: {BORDER_HOVER}; }}
QSlider::handle:horizontal:disabled {{ background: {HOVER}; border-color: {BORDER}; }}

/* ---- lists & tables ---- */
QListWidget, QListView, QTableWidget, QTableView, QTreeWidget {{ background: {CARD};
    border: 1px solid {card_border}; border-radius: {RADIUS_LG}px; padding: 4px;
    gridline-color: {BORDER}; alternate-background-color: {ELEVATED}; }}
QListWidget::item, QListView::item {{ padding: {item_pad}; border-radius: 8px; }}
QListWidget::item:hover, QTableWidget::item:hover, QListView::item:hover {{ background: {HOVER}; }}
QListWidget::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected,
QListView::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QListWidget#chips {{ background: transparent; border: none; padding: 0; }}
QListWidget#chips::item {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 3px 10px; font-size: {FS_XS}px; }}
QListWidget#chips::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}
QHeaderView::section {{ background: {CARD}; color: {TEXT_2}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 8px 10px; font-size: {FS_XS}px; font-weight: 600; }}
QTableCornerButton::section {{ background: {CARD}; border: none; }}

/* thin scrollbars, in a gutter of their own (never over row content) */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
QScrollBar::handle:vertical {{ background: {SCROLL}; border-radius: 3px; min-height: 32px;
    margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {SCROLL_HOVER}; margin: 0 1px; border-radius: 4px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 2px 2px; }}
QScrollBar::handle:horizontal {{ background: {SCROLL}; border-radius: 3px; min-width: 32px;
    margin: 2px 0; }}
QScrollBar::handle:horizontal:hover {{ background: {SCROLL_HOVER}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    height: 0; width: 0; background: none; }}

/* ---- menus ---- */
QMenu {{ background: {CARD}; border: 1px solid {BORDER_HOVER}; border-radius: {RADIUS_POP}px;
    padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 10px; border-radius: 6px; }}
QMenu::item:selected {{ background: {HOVER}; color: {TEXT}; }}
QMenu::item:disabled {{ color: {TEXT_3}; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QMenu::right-arrow {{ width: 10px; height: 10px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}
QMenu::indicator:checked {{ image: url({im['check']}); }}

/* ---- chrome ---- */
QStatusBar {{ background: {STATUS_BG}; color: {TEXT_SOFT}; border-top: 1px solid {BORDER};
    min-height: {STATUS_H - 1}px; max-height: {STATUS_H}px; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ font-size: {FS_XS}px; color: {TEXT_SOFT}; padding: 0 6px; }}
QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {TEXT_2}; padding: 6px 12px; border: none;
    border-bottom: 2px solid transparent; font-weight: 500; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QGroupBox {{ background: transparent; border: none; margin-top: 22px; padding: 8px 0 0 0;
    font-size: {FS_BASE}px; font-weight: 600; color: {TEXT}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 0; padding: 0; color: {TEXT}; }}
QGroupBox#settingsGroup, QFrame#settingsGroup {{ background: {CARD}; border: 1px solid {card_border};
    border-radius: {RADIUS_LG}px; margin-top: 0; padding: 0; font-size: {FS_SM}px;
    font-weight: 400; }}
QGroupBox#settingsGroup QLabel, QFrame#settingsGroup QLabel {{ background: transparent; }}
QMessageBox {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
QProgressBar {{ background: {HOVER}; border: none; border-radius: 3px;
    max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
/* ---- setup guide ---- */
QLabel#stepNum {{ background: {ELEVATED}; color: {TEXT_2}; border-radius: 12px;
    font-size: {FS_XS}px; font-weight: 600; }}
QLabel#stepNum[state="current"] {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QLabel#stepNum[state="done"] {{ background: {ACCENT_SOFT}; color: {ACCENT}; }}

/* ---- now playing ---- */
QFrame#nowCard {{ border: 1px solid {card_border}; border-radius: {RADIUS_LG}px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {hero_tint},
                                stop:0.6 {CARD}, stop:1 {CARD}); }}
QFrame#nowCard QLabel#dialogue {{ font-size: {FS_READ}px; }}
/* ---- the stage (Read page, AB 1): painted pieces sit on the blurred cover ---- */
QWidget#stage, QWidget#stageLayer {{ background: transparent; }}
QFrame#dialogueBox {{ background: transparent; border: none; }}
QFrame#dialogueBox QLabel#dialogue {{ font-size: {FS_READ + 1}px; }}
QWidget#voiceConsole {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: {RADIUS_LG}px; }}
QWidget#voiceConsole QLabel {{ background: transparent; }}
QLabel#consoleKey {{ font-size: 12.5px; color: {TEXT_SOFT}; }}
QLabel#consoleVal {{ font-family: "{MONO}"; font-size: 12.5px; color: {TEXT}; }}
QLabel#consoleVal[tone="ok"] {{ color: {OK_TEXT}; }}
QLabel#consoleVal[tone="warn"] {{ color: {WARN_TEXT}; }}
QLabel#consoleVal[tone="danger"] {{ color: {DANGER_TEXT}; }}
QFrame#lateNote {{ background: {DANGER_SOFT}; border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 8px; }}
QFrame#lateNote QLabel {{ font-size: 11.5px; color: {TEXT_SOFT}; }}
QFrame#warnNote {{ background: {WARN_SOFT}; border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 8px; }}
QFrame#warnNote QLabel {{ font-size: 11px; color: {WARN_TEXT}; }}
QFrame#statTile {{ background: {ELEVATED}; border: none; border-radius: {RADIUS_SM}px; }}
QFrame#statTile QLabel {{ background: transparent; }}
QLabel#tileValue {{ font-family: "{HEAD}"; font-size: 17px; font-weight: 600; color: {TEXT}; }}
QLabel#tileLabel {{ font-size: 10.5px; color: {TEXT_2}; }}
QFrame#controlPill {{ background: {GLASS}; border: 1px solid {BORDER}; border-radius: 30px; }}
QFrame#controlPill QPushButton#icon {{ min-width: 40px; max-width: 40px; min-height: 40px;
    max-height: 40px; border-radius: 20px; padding: 0; }}
QPushButton#bigPlay {{ background: {TEXT}; border: none; border-radius: 24px; padding: 0;
    min-width: 48px; max-width: 48px; min-height: 48px; max-height: 48px; }}
QPushButton#bigPlay:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#pillChip {{ background: transparent; border: none; border-radius: 18px;
    padding: 0 14px; min-height: 36px; max-height: 36px; color: {TEXT}; font-size: 12.5px; }}
QPushButton#pillChip:hover {{ background: {HOVER}; }}
QPushButton#pillChip:checked {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; font-weight: 600; }}
QPushButton#pillChip[mono="true"] {{ font-family: "{MONO}"; background: transparent;
    color: {TEXT_2}; }}

/* ---- named pieces (formerly inline styles) ---- */
QLabel#strong {{ font-weight: 600; }}
QLabel#bannerTitle {{ font-family: "{HEAD}"; font-size: 32px; font-weight: 700; color: {TEXT};
    letter-spacing: -0.4px; }}
QPushButton#segButton {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 0;
    padding: 5px 10px; }}
QPushButton#segButton:checked {{ background: {ACCENT_SOFT}; color: {TEXT}; border-color: {ACCENT}; }}
QFrame#stepSeg {{ background: {BORDER_HOVER}; border: none; border-radius: 2px; }}
QFrame#stepSeg[state="done"] {{ background: {OK}; }}
QFrame#stepSeg[state="current"] {{ background: {ACCENT}; }}
QPushButton#segLeft, QPushButton#segRight {{ background: {ELEVATED}; border: 1px solid {BORDER};
    padding: 5px 10px; }}
QPushButton#segLeft {{ border-top-left-radius: 10px; border-bottom-left-radius: 10px;
    border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton#segRight {{ border-top-right-radius: 10px; border-bottom-right-radius: 10px;
    border-top-left-radius: 0; border-bottom-left-radius: 0; }}
QPushButton#segLeft:checked, QPushButton#segRight:checked {{ background: {ACCENT_SOFT};
    color: {TEXT}; border-color: {ACCENT}; }}
QFrame#fieldBox {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 10px; }}
QLabel#navTitle {{ font-family: "{HEAD}"; font-size: {FS_XL}px; font-weight: 700;
    color: {TEXT}; background: transparent; }}
QLabel#choiceTitle {{ font-size: {FS_XS}px; font-weight: 600; color: {TEXT};
    background: transparent; }}
QLabel#choiceSub {{ font-size: {FS_XS}px; color: {TEXT_2};
    background: transparent; }}
QLabel#vsTile {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 9px; }}
QLabel#vsTile[tone="ok"] {{ border-color: {OK}; }}
QLabel#vsTile[tone="danger"] {{ border-color: {DANGER}; }}
QLabel#vsTile[tone="warn"] {{ border-color: {WARN}; }}
QFrame#testCard {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#testCard QLabel {{ background: transparent; }}
QPushButton#roundLight {{ background: {TEXT}; border: none; border-radius: 20px;
    min-height: 40px; max-height: 40px; padding: 0; }}
QPushButton#roundLight:hover {{ background: {TEXT_2}; }}
QTableWidget#sessionsTable QHeaderView::section {{ font-family: "{MONO}";
    font-size: {FS_XS}px; letter-spacing: 1px; color: {TEXT_3}; }}
QLabel#drawerName {{ font-family: "{HEAD}"; font-size: {FS_LG}px; font-weight: 700;
    color: {TEXT}; background: transparent; }}
QFrame#voiceRow {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#voiceRow QLabel {{ background: transparent; }}
QPushButton#valueLink {{ background: {CARD}; border: 1px solid {BORDER_STRONG};
    border-radius: 8px; padding: 4px 10px; color: {TEXT}; text-align: left; }}
QPushButton#valueLink:hover {{ border-color: {TEXT_2}; }}
QPushButton#disclosure {{ background: transparent; border: none; color: {TEXT}; padding: 2px 0;
    text-align: left; font-weight: 600; }}
QPushButton#disclosure:hover {{ color: {ACCENT}; }}
QPushButton#disclosure:focus {{ text-decoration: underline; }}
QWidget#segmented[pills="true"] {{ background: transparent; border: none; }}
QWidget#segmented[pills="true"] QPushButton#seg {{ border: 1px solid {BORDER}; border-radius: 12px;
    padding: 3px 11px; font-size: {FS_XS}px; color: {TEXT_2}; }}
QWidget#segmented[pills="true"] QPushButton#seg:checked {{ background: {ACCENT_SOFT};
    border-color: {ACCENT}; color: {TEXT}; }}
QWidget#segmented[pills="true"] QPushButton#seg[tone="warn"] {{ border-color: {WARN}; color: {WARN}; }}
QPushButton#chipBtn[round="true"] {{ border-radius: 13px; padding: 4px 12px; }}
QPushButton#chipBtn[tone="warn"] {{ color: {WARN}; }}
QPushButton#lightButton {{ background: {TEXT}; color: {BG}; border: none; border-radius: 10px;
    padding: 7px 14px; font-weight: 600; }}
QPushButton#lightButton:hover {{ background: {TEXT_2}; }}
QFrame#makeTile {{ background: transparent; border: 1.5px dashed {BORDER_HOVER};
    border-radius: 14px; }}
QFrame#makeTile:hover {{ border-color: {ACCENT}; }}
QLabel#emptyIcon {{ background: {ACCENT_SOFT}; border-radius: 22px; }}
QLabel#emptyTitle {{ font-family: "{HEAD}"; font-size: {FS_LG}px; font-weight: 700; color: {TEXT}; }}
QToolButton#faceChoice {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px;
    padding: 0 0 6px 0; }}
QToolButton#faceChoice:hover {{ border: 2px solid {ACCENT}; background: {ACCENT_SOFT}; }}
QPushButton#tagChip {{ background: {CHIP}; color: {TEXT_SOFT}; border: none;
    border-radius: 12px; padding: 0 10px; min-height: 24px; max-height: 24px; font-size: 11px;
    font-weight: 500; }}
QPushButton#tagChip:hover {{ background: {HOVER}; color: {TEXT};
    border: 1px solid {BORDER_HOVER}; }}
QPushButton#lineAction {{ background: transparent; border: none; border-radius: 8px; padding: 0;
    min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }}
QPushButton#lineAction:hover, QPushButton#lineActionText:hover {{ background: {HOVER}; }}
QPushButton#lineActionText {{ background: transparent; border: none; border-radius: 8px;
    padding: 0 10px; min-height: 30px; max-height: 30px; font-size: 11px; color: {TEXT_2}; }}
QLabel#prevLine {{ font-size: {FS_XS}px; color: {TEXT_3}; }}
QFrame#lineMeta {{ background: transparent; border: none; border-top: 1px solid {BORDER}; }}
QLabel#meta {{ font-size: 11.5px; color: {TEXT_2}; background: transparent; }}
QLabel#meta[tone="ok"] {{ color: {OK_TEXT}; }}
QLabel#meta[tone="warn"] {{ color: {WARN_TEXT}; }}
QLabel#meta[tone="danger"] {{ color: {DANGER_TEXT}; }}
QLabel#metaMono, QLabel#pillMono {{ font-family: "{MONO}"; font-size: 11.5px; color: {TEXT_2};
    background: transparent; }}
QLabel#pillMono {{ font-size: {FS_XS}px; color: {TEXT_SOFT}; }}
QWidget#consoleSide {{ background: {BG}; }}
/* ---- Voices (canvas "studio + match %") ---- */
QListWidget#voiceList {{ background: transparent; border: none; padding: 0; }}
QListWidget#voiceList::item {{ padding: 0; border: none; border-radius: 10px; }}
QListWidget#voiceList::item:hover {{ background: transparent; }}
QListWidget#voiceList::item:selected {{ background: transparent; }}
QFrame#voiceItem {{ background: transparent; border: 1px solid transparent; border-radius: 10px; }}
QFrame#voiceItem:hover {{ background: {HOVER}; }}
QFrame#voiceItem[selected="true"] {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; }}
QFrame#voiceItem QLabel {{ background: transparent; }}
QLabel#itemName {{ font-size: {FS_SM}px; font-weight: 600; color: {TEXT}; }}
QLabel#fitTag {{ font-size: 11px; font-weight: 600; color: {ACCENT_TEXT}; }}
QPushButton#roundSoftSm {{ background: {ACCENT_SOFT}; border: 1px solid transparent;
    border-radius: 14px; padding: 0; }}
QPushButton#roundSoftSm:hover {{ border-color: {ACCENT}; }}
QScrollArea#studio, QScrollArea#studio > QWidget > QWidget {{ background: {BG}; }}
QLineEdit#studioName {{ font-family: "{HEAD}"; font-size: {FS_XL}px; font-weight: 700;
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 0 4px; min-height: 30px; }}
QLineEdit#studioName:hover {{ background: {ELEVATED}; }}
QLineEdit#studioName:focus {{ background: {PANEL}; border: 1px solid {ACCENT}; }}
QFrame#studioCard {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#studioCard QLabel {{ background: transparent; }}
QLineEdit#sampleEdit {{ background: transparent; border: none; font-size: 15px;
    color: {TEXT}; padding: 0; }}
QLabel#rowKey {{ font-size: 11.5px; color: {TEXT_2}; min-width: 48px; }}
QFrame#stepper {{ background: transparent; border: 1px solid {BORDER_HOVER}; border-radius: 9px; }}
QFrame#stepper QPushButton#icon {{ min-width: 26px; max-width: 26px; min-height: 26px;
    max-height: 26px; padding: 0; border-radius: 7px; }}
QFrame#fitCard, QFrame#closeCard {{ background: {CARD}; border: 1px solid {BORDER};
    border-radius: 14px; }}
QFrame#fitCard QLabel, QFrame#closeCard QLabel {{ background: transparent; }}
QLabel#fitName {{ font-size: {FS_SM}px; font-weight: 600; color: {TEXT}; }}
QLabel#fitPct {{ font-family: "{HEAD}"; font-size: 18px; font-weight: 700; color: {TEXT}; }}
QLabel#fitPct[tone="ok"] {{ color: {OK_TEXT}; }}
QLabel#fitPct[tone="warn"] {{ color: {WARN_TEXT}; }}
QLabel#closePct {{ font-family: "{MONO}"; font-size: {FS_XS}px; color: {TEXT_SOFT}; }}
QLabel#reasonChip {{ font-size: 10.5px; border-radius: 9px; padding: 1px 7px;
    min-height: 16px; max-height: 18px; }}
QLabel#reasonChip[tone="ok"] {{ color: {OK_TEXT}; background: {OK_SOFT}; }}
QLabel#reasonChip[tone="no"] {{ color: {DANGER_TEXT}; background: {DANGER_SOFT}; }}
QFrame#studioFoot {{ background: transparent; border: none; border-top: 1px solid {BORDER}; }}
QFrame#studioFoot QLabel {{ background: transparent; }}
QFrame#needCard {{ background: {WARN_SOFT}; border: 1px solid rgba(245, 158, 11, 0.3);
    border-radius: 12px; }}
QFrame#needCard QLabel {{ background: transparent; }}
QPushButton#quiet[tone="danger"]:hover {{ color: {DANGER_TEXT}; background: {DANGER_SOFT}; }}
/* ---- Games: library (canvas "L2 Jump back in + grid") ---- */
QLabel#libTitle {{ font-family: "{HEAD}"; font-size: 24px; font-weight: 700; color: {TEXT}; }}
QLabel#libSection {{ font-family: "{HEAD}"; font-size: 16px; font-weight: 600; color: {TEXT};
    background: transparent; }}
QPushButton#chipFilter {{ background: transparent; border: 1px solid {BORDER_HOVER};
    border-radius: 15px; padding: 0 12px; min-height: 30px; max-height: 30px;
    color: {TEXT_SOFT}; font-size: {FS_XS}px; }}
QPushButton#chipFilter:hover {{ border-color: {BORDER_STRONG}; color: {TEXT}; }}
QPushButton#chipFilter:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT};
    font-weight: 600; }}
QFrame#vline {{ background: {BORDER}; border: none; }}
/* ---- Games: a game's page (canvas "P5 Cinematic glass") ---- */
QScrollArea#glassScroll, QScrollArea#glassScroll > QWidget > QWidget {{ background: transparent;
    border: none; }}
QWidget#profileBody {{ background: transparent; }}
QLabel#profileTitle {{ font-family: "{HEAD}"; font-size: 46px; font-weight: 800; color: {TEXT};
    background: transparent; }}
QLabel#profileMeta {{ font-size: 13.5px; color: {TEXT_SOFT}; background: transparent; }}
QLabel#heroBadge {{ background: rgba({bg_rgb}, 0.72); color: {TEXT_SOFT}; border-radius: 11px;
    padding: 2px 9px; font-size: 11px; font-weight: 600; }}
QLabel#heroBadge[tone="now"] {{ color: {OK_TEXT}; }}
QLabel#heroBadge[tone="missing"] {{ color: {DANGER_TEXT}; }}
QLabel#heroBadge[tone="updated"] {{ color: {WARN_TEXT}; }}
QLabel#heroBadge[tone="new"] {{ color: {ACCENT_TEXT}; }}
QFrame#glassCard {{ background: rgba({panel_rgb}, 0.82); border: 1px solid {BORDER};
    border-radius: 14px; }}
QFrame#glassCard QLabel {{ background: transparent; }}
QFrame#glassCard QLabel#statValue {{ font-size: 20px; }}
QFrame#glassCard QLabel#statLabel {{ font-size: 10.5px; }}
QLabel#tileValue {{ font-family: "{HEAD}"; font-size: 20px; font-weight: 700; color: {TEXT}; }}
QPushButton#glassTab {{ background: rgba({bg_rgb}, 0.45); border: 1px solid transparent;
    border-radius: 17px; padding: 0 15px; min-height: 34px; max-height: 34px;
    color: {TEXT_SOFT}; font-size: {FS_SM}px; }}
QPushButton#glassTab:hover {{ background: rgba({bg_rgb}, 0.7); color: {TEXT}; }}
QPushButton#glassTab:checked {{ background: rgba({panel_rgb}, 0.92); border-color: {BORDER_HOVER};
    color: {TEXT}; font-weight: 600; }}
QPushButton#glassBtn {{ background: rgba({bg_rgb}, 0.55); border: 1px solid {BORDER_HOVER};
    border-radius: 11px; min-height: 38px; padding: 0 14px; color: {TEXT}; }}
QPushButton#glassBtn:hover {{ background: rgba({panel_rgb}, 0.9); border-color: {BORDER_STRONG}; }}
QPushButton#glassIcon {{ background: rgba({bg_rgb}, 0.55); border: 1px solid {BORDER_HOVER};
    border-radius: 10px; min-width: 34px; min-height: 34px; padding: 0; }}
QPushButton#glassIcon:hover {{ background: rgba({panel_rgb}, 0.9); }}
QPushButton#primaryBig {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; border-radius: 11px;
    min-height: 40px; padding: 0 20px; font-weight: 700; font-size: 13.5px; }}
QPushButton#primaryBig:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#star {{ background: transparent; border: none; border-radius: 8px; padding: 0; }}
QPushButton#star:hover {{ background: {HOVER}; }}
QFrame#mileEarned {{ background: {ACCENT_SOFT}; border: 1px solid rgba({acc_rgb}, 0.55);
    border-radius: 14px; }}
QFrame#mileLocked {{ background: rgba({panel_rgb}, 0.82); border: 1px dashed {BORDER_HOVER};
    border-radius: 14px; }}
QFrame#mileEarned QLabel, QFrame#mileLocked QLabel {{ background: transparent; }}
QLabel#mileIcon {{ background: {CHIP}; border-radius: 10px; }}
QLabel#mileIcon[earned="true"] {{ background: {ACCENT}; }}
QLabel#mileTitle {{ font-family: "{HEAD}"; font-size: 14px; font-weight: 600; color: {TEXT}; }}
QFrame#quoteCard {{ background: rgba({bg_rgb}, 0.55); border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#quoteCard QLabel {{ background: transparent; }}
QLabel#artPreview {{ background: {BG_2}; border: 1px solid {BORDER}; border-radius: 10px;
    color: {TEXT_2}; font-size: {FS_XS}px; }}
QLabel#heroTitle {{ font-family: "{HEAD}"; font-size: 26px; font-weight: 700; color: {TEXT};
    background: transparent; letter-spacing: -0.3px; }}
QFrame#heroStat {{ background: {ELEVATED}; border: none; border-radius: 12px; }}
QFrame#heroStat QLabel {{ background: transparent; }}
QFrame#heroStat QLabel#statValue {{ font-size: 20px; }}
QFrame#heroStat QLabel#statLabel {{ font-size: 10.5px; }}
QComboBox#dropChip {{ background: transparent; border: 1px solid {BORDER_HOVER}; border-radius: 9px;
    padding: 0 8px 0 12px; min-height: 30px; max-height: 32px; font-size: {FS_XS}px;
    color: {TEXT_SOFT}; }}
QComboBox#dropChip:hover {{ border-color: {BORDER_STRONG}; color: {TEXT}; }}
QLabel#heatKey {{ border-radius: 2px; background: {TRACK}; }}
QLabel#heatKey[level="1"] {{ background: rgba({acc_rgb}, 0.3); }}
QLabel#heatKey[level="2"] {{ background: rgba({acc_rgb}, 0.55); }}
QLabel#heatKey[level="3"] {{ background: rgba({acc_rgb}, 0.8); }}
QLabel#heatKey[level="4"] {{ background: {ACCENT}; }}
QPlainTextEdit#notesEdit {{ background: {BG_2}; border: 1px solid {BORDER}; border-radius: 10px; }}
/* ---- Cast (canvas "Portrait grid + character drawer") ---- */
QFrame#attentionBar {{ background: {WARN_SOFT}; border: 1px solid rgba(245, 158, 11, 0.3);
    border-radius: 12px; }}
QFrame#attentionBar QLabel {{ background: transparent; }}
QLabel#attTitle {{ font-size: 12.5px; font-weight: 600; color: {TEXT}; }}
QFrame#suggestCard {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT}; border-radius: 12px; }}
QFrame#warnCard {{ background: {WARN_SOFT}; border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 12px; }}
QFrame#suggestCard QLabel, QFrame#warnCard QLabel {{ background: transparent; }}
QLabel#noteText {{ font-size: {FS_XS}px; color: {TEXT}; }}
QLabel#voiceName {{ font-size: {FS_BASE}px; font-weight: 600; color: {TEXT}; background: transparent; }}
QLabel#voiceTags {{ font-size: 11.5px; color: {TEXT_2}; background: transparent; }}
QPushButton#small {{ border-radius: 9px; padding: 0 12px; min-height: 30px; max-height: 30px;
    font-size: {FS_XS}px; }}
QPushButton#primary[small="true"] {{ border-radius: 8px; padding: 0 11px; min-height: 26px;
    max-height: 28px; font-size: {FS_XS}px; font-weight: 600; }}
QPushButton#softToggle {{ background: transparent; border: none; border-radius: 9px; padding: 0; }}
QPushButton#softToggle:hover {{ background: {HOVER}; }}
QPushButton#softToggle:checked {{ background: {ACCENT_SOFT}; }}
QPushButton#tilePlay {{ background: {TEXT}; border: none; border-radius: 15px; padding: 0; }}
QPushButton#tilePlay:hover {{ background: {TEXT_SOFT}; }}
QWidget#sectionRows {{ background: transparent; border-top: 1px solid {BORDER}; }}
QWidget#sectionRow {{ background: transparent; border: none; border-bottom: 1px solid {BORDER}; }}
QWidget#sectionRow:hover {{ background: {HOVER}; }}
QLabel#sectionSummary {{ font-size: {FS_XS}px; color: {TEXT_2}; background: transparent; }}
QScrollArea#inspectorScroll, QScrollArea#inspectorScroll > QWidget > QWidget {{ background: {BG}; }}
QSplitter#plainSplit::handle {{ background: transparent; }}
QPushButton#pillChip[quiet="true"] {{ color: {TEXT_2}; padding: 0 10px; }}
QLabel#overline {{ font-size: {FS_OVER}px; font-weight: 600; color: {TEXT_SOFT}; letter-spacing: 1.4px; }}
QLabel#overline[tone="ok"] {{ color: {OK_TEXT}; }}
QLabel#overline[tone="accent"] {{ color: {ACCENT_TEXT}; }}
QLabel#overline[tone="warn"] {{ color: {WARN_TEXT}; }}
QFrame#recordTile {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#setupCard {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#setupCard QLabel {{ background: transparent; }}
QPushButton#choiceCard {{ background: {ELEVATED}; border: 1px solid {BORDER}; border-radius: 12px;
    padding: 8px 14px; min-height: 40px; text-align: left; font-weight: 500; color: {TEXT}; }}
QPushButton#choiceCard:hover {{ border-color: {BORDER_HOVER}; }}
QPushButton#choiceCard:checked {{ background: {ACCENT_SOFT}; border: 1.5px solid {ACCENT};
    color: {TEXT}; }}
QLabel#strong[tone="ok"] {{ color: {OK}; }}
QLabel#headline {{ font-size: {FS_MD}px; font-weight: 600; letter-spacing: -0.1px; }}
QLabel#stat {{ font-size: {FS_XL}px; font-weight: 600; color: {TEXT}; letter-spacing: -0.3px; }}
QLabel#statLabel {{ font-size: {FS_XS}px; font-weight: 600; color: {TEXT_2}; letter-spacing: 1.2px; }}
QLabel#statValue {{ font-family: "{HEAD}"; font-size: {FS_XL + 6}px; font-weight: 700; color: {TEXT}; letter-spacing: -0.6px; }}
QLabel#statUnit {{ font-size: {FS_SM}px; color: {TEXT_2}; }}
QLabel#statFoot {{ font-size: {FS_XS}px; color: {TEXT_3}; }}
QLabel#body {{ color: {TEXT}; }}
QLabel#areaDot[area="name"] {{ color: {NAME}; }}
QLabel#areaDot[area="dialogue"] {{ color: {DIALOGUE}; }}
QLabel#areaPreview {{ background: {ELEVATED}; border: 1px solid {BORDER};
    border-radius: {RADIUS_LG}px; color: {TEXT_2}; }}
QLabel#dropArea {{ border: 1.5px dashed {BORDER_HOVER}; border-radius: {RADIUS_LG}px;
    background: {PANEL}; color: {TEXT_2}; }}
QLabel#dropArea[filled="true"] {{ border: 1px solid {BORDER}; background: {ELEVATED}; }}
QLabel#dropArea[hover="true"] {{ border: 1.5px dashed {ACCENT}; background: {ACCENT_SOFT}; color: {ACCENT}; }}
QLabel#swatch {{ border: 1px solid {BORDER_HOVER}; border-radius: 6px; }}
QLabel#swatch[empty="true"] {{ border: 1px dashed {BORDER_HOVER}; background: transparent; }}
QWidget#navPane {{ background: {PANEL}; border: none; border-right: 1px solid {BORDER}; }}
QWidget#listPane {{ background: {BG}; border: none; }}
QListWidget#tileGrid {{ background: transparent; border: none; padding: 4px; }}
QListWidget#tileGrid::item {{ border-radius: 16px; padding: 0; background: transparent; }}
QListWidget#tileGrid::item:selected {{ background: transparent; }}
QFrame#voiceTile {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#voiceTile:hover {{ border-color: {BORDER_HOVER}; }}
QFrame#voiceTile[selected="true"] {{ border: 2px solid {ACCENT}; }}
QPushButton#roundSoft {{ background: {ACCENT_SOFT}; border: 1px solid transparent;
    border-radius: 18px; padding: 0; min-height: 36px; max-height: 36px; min-width: 36px;
    max-width: 36px; }}
QPushButton#roundSoft:hover {{ border-color: {ACCENT}; }}
QPushButton#roundSoft:focus {{ border-color: {TEXT}; }}
QLabel#usedBy {{ font-size: {FS_XS}px; color: {OK}; }}
QScrollArea#drawer {{ background: {PANEL}; border-left: 1px solid {BORDER}; }}
QScrollArea#drawer > QWidget > QWidget {{ background: {PANEL}; }}
QWidget#drawerCard {{ background: {PANEL}; }}
QWidget#navPane QScrollArea, QWidget#navPane QScrollArea > QWidget > QWidget {{ background: {PANEL}; }}
QLabel#stickyHead {{ background: {BG}; color: {TEXT_2}; font-size: {FS_XS}px; font-weight: 600;
    padding: 0 10px; border-bottom: 1px solid {BORDER}; }}
QScrollArea#clear > QWidget > QLabel#stickyHead {{ background: {PANEL}; color: {TEXT_2};
    font-size: {FS_XS}px; font-weight: 600; padding: 0 2px; border-bottom: 1px solid {BORDER}; }}
QFrame#card[selected="true"] {{ border: 1.5px solid {ACCENT}; background: {ACCENT_SOFT}; }}
QFrame#card[current="true"] {{ border: 1px solid {ACCENT}; }}
QListWidget#paletteList {{ background: transparent; border: none; padding: 0; }}
QListWidget#paletteList::item {{ min-height: 30px; padding: 3px 10px; border-radius: 9px; }}
QListWidget#paletteList::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QListWidget#plainList, QListWidget#transcriptList {{ background: transparent; border: none;
    padding: 0; }}
QListWidget#transcriptList {{ padding: 0 16px; }}
QListWidget#transcriptList::item {{ padding: 7px 10px; border-radius: 8px; color: {TEXT_2}; }}
QListWidget#transcriptList::item:hover {{ background: {HOVER}; color: {TEXT}; }}
QListWidget#transcriptList::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QScrollArea#clear, QScrollArea#clear > QWidget > QWidget {{ background: transparent; border: none; }}
QFrame#toastFrame {{ background: {GLASS}; border: 1px solid {BORDER_HOVER}; border-radius: 12px; }}
QFrame#chatPill {{ background: {GLASS}; border: 1px solid {BORDER_HOVER}; border-radius: 16px; }}
QLineEdit#titleEdit {{ font-size: {FS_MD}px; font-weight: 600; background: transparent;
    border: 1px solid transparent; border-radius: 6px; padding: 2px 4px; }}
QLineEdit#titleEdit:hover {{ background: {ELEVATED}; }}
QLineEdit#titleEdit:focus {{ background: {PANEL}; border: 1px solid {ACCENT}; }}
QDialog#sheet {{ background: transparent; }}
QFrame#popover {{ background: {CARD}; border: 1px solid {BORDER_HOVER};
    border-radius: {RADIUS_POP}px; }}
QLabel#popupName {{ font-family: "{HEAD}"; font-size: {FS_MD}px; font-weight: 700; }}
QLabel#subtitleName {{ font-family: "{HEAD}"; font-size: {FS_LG}px; font-weight: 700; }}
QLabel#subtitleText {{ font-size: {FS_READ}px; color: {TEXT}; }}
QPushButton#castVoice {{ background: transparent; border: none; padding: 0; text-align: left;
    font-size: {FS_XS}px; color: {TEXT_2}; }}
QPushButton#castVoice:hover, QPushButton#castVoice:focus {{ color: {TEXT}; }}
QWidget#hookRow {{ background: {CARD}; border: 1px solid {BORDER};
    border-radius: {RADIUS}px; }}
QScrollArea#imageWell, QLabel#imageWell {{ border: 1px solid {BORDER_STRONG};
    border-radius: 8px; background: {BG_2}; }}
QTextEdit#readOnlyText {{ background: {ELEVATED}; }}
QFrame#sheetCard {{ background: {PANEL}; border: 1px solid {BORDER_HOVER};
    border-radius: {RADIUS_SHEET}px; }}
"""


QSS = ""   # filled by apply()


# ---------------------------------------------------------------- applying
class _Notifier(QObject):
    changed = Signal(str)            # the new theme ("light" / "dark")


notifier: _Notifier | None = None


def _palette() -> QPalette:
    pal = QPalette()
    for role, col in [(QPalette.Window, BG), (QPalette.Base, PANEL),
                      (QPalette.AlternateBase, ELEVATED), (QPalette.Text, TEXT),
                      (QPalette.WindowText, TEXT), (QPalette.Button, PANEL),
                      (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT),
                      (QPalette.HighlightedText, ON_ACCENT), (QPalette.PlaceholderText, TEXT_3),
                      (QPalette.ToolTipBase, PANEL), (QPalette.ToolTipText, TEXT),
                      (QPalette.Link, ACCENT), (QPalette.Mid, BORDER), (QPalette.Dark, BG),
                      (QPalette.Light, PANEL), (QPalette.Midlight, ELEVATED),
                      (QPalette.Shadow, "#000000")]:
        pal.setColor(role, QColor(col))
    return pal


def _hex(c: str) -> int:
    return int(c.lstrip("#")[:6], 16)


def style_title_bar(widget: QWidget) -> None:
    """The native title bar in the theme's colours (Windows 11; dark / light on 10)."""
    try:
        from .. import winapi
        winapi.title_bar(int(widget.winId()), dark=MODE == "dark", caption=_hex(BG),
                         text=_hex(TEXT), border=_hex(BORDER))
    except Exception:
        pass


def system_mode() -> str:
    """What Windows uses for apps right now ("light" / "dark")."""
    app = QApplication.instance()
    try:
        cs = app.styleHints().colorScheme() if app else None
        if cs == Qt.ColorScheme.Light:
            return "light"
        if cs == Qt.ColorScheme.Dark:
            return "dark"
    except Exception:
        pass
    try:                                            # fallback: the registry
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except Exception:
        return "dark"


def resolve_mode(pref: str) -> str:
    return system_mode() if pref not in ("light", "dark") else pref


class NoWheelChanges(QObject):
    """The mouse wheel never changes dropdowns, sliders or number boxes (too easy to do
    by accident while scrolling a page): it scrolls the page they sit on instead.
    Also gives every new top-level window the theme's native title bar."""

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QEvent.Wheel and isinstance(
                obj, (QComboBox, QAbstractSpinBox, QAbstractSlider)) \
                and not isinstance(obj, QScrollBar):
            w = obj.parentWidget()
            while w is not None and not isinstance(w, QAbstractScrollArea):
                w = w.parentWidget()
            if w is not None:
                QApplication.sendEvent(w.verticalScrollBar(), event)
            return True                      # never let the control itself change
        if t == QEvent.Show and isinstance(obj, QDialog):
            QTimer.singleShot(0, lambda d=obj: _first_focus(d))
        if t == QEvent.Show and isinstance(obj, QWidget) and _has_title_bar(obj) \
                and obj.property("_vnr_bar") != MODE:
            obj.setProperty("_vnr_bar", MODE)
            style_title_bar(obj)
        return False


def _first_focus(d) -> None:
    """A dialog that opened with the focus on a button (Cancel, Rename…) would show a
    focus ring there, which reads as "this is the action": move it to the first text
    field, else to the dialog itself (Enter still presses its default button)."""
    try:
        if not d.isVisible():
            return
        f = d.focusWidget()
    except RuntimeError:                       # (closed already)
        return
    if not isinstance(f, QAbstractButton):
        return
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit
    for w in d.findChildren(QWidget):
        if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)) and w.isVisible() \
                and w.isEnabled() and not getattr(w, "isReadOnly", lambda: False)():
            w.setFocus(Qt.OtherFocusReason)
            return
    d.setFocus(Qt.OtherFocusReason)


def _has_title_bar(w: QWidget) -> bool:
    """A window with a native title bar to colour: not a menu, tooltip or frameless
    overlay (each colouring is five DWM calls, and one can block for a moment)."""
    if not w.isWindow():
        return False
    f = w.windowFlags()
    kind = f & Qt.WindowType_Mask
    return not (f & Qt.FramelessWindowHint) and kind not in (
        Qt.Popup, Qt.ToolTip, Qt.SplashScreen, Qt.Drawer, Qt.Sheet)


def _guarded(w: QWidget) -> bool:
    """Widgets NoWheelChanges watches: the controls a stray wheel would change, and
    windows with a title bar."""
    return _has_title_bar(w) or (isinstance(w, (QComboBox, QAbstractSpinBox,
                                                QAbstractSlider))
                                 and not isinstance(w, QScrollBar))


class _Style(QProxyStyle):
    """Fusion. Each widget is polished once when it's first shown, and that is where
    NoWheelChanges is put on the few widgets it's for: as an app-wide event filter it
    ran Python for every event of every widget (about a second per big page)."""

    def __init__(self, guard: QObject):
        super().__init__(QStyleFactory.create("Fusion"))
        self._guard = guard

    def polish(self, arg):
        r = super().polish(arg)
        if isinstance(arg, QWidget) and _guarded(arg):
            arg.installEventFilter(self._guard)      # installed once (Qt never doubles it)
        # Buttons take focus from Tab only: a mouse click doesn't leave a focus ring on
        # them (Qt has no :focus-visible), the keyboard still reaches every one.
        if isinstance(arg, QAbstractButton) and arg.focusPolicy() == Qt.StrongFocus:
            arg.setFocusPolicy(Qt.TabFocus)
        # Number boxes: the stylesheet's padding doesn't reach their inner line edit, so
        # "24 MB" sat on the border. Give the text the same 8 px as other fields.
        if isinstance(arg, QAbstractSpinBox):
            from PySide6.QtWidgets import QLineEdit
            ed = arg.findChild(QLineEdit)
            if ed is not None and ed.textMargins().left() < 6:
                ed.setTextMargins(6, 0, 0, 0)
        return r


def _restyle(app: QApplication) -> None:
    global QSS
    app.setPalette(_palette())
    QSS = build_qss()
    app.setStyleSheet(QSS)


def apply(app: QApplication, pref: str = "system") -> None:
    """Set up fonts, the theme and the stylesheet (before any window is shown, so the
    first frame is already in the right theme)."""
    global PREF, notifier
    load_fonts()
    if getattr(app, "_no_wheel", None) is None:
        app._no_wheel = NoWheelChanges(app)
    if not getattr(app, "_vnr_style", False):        # (app.style() is a stylesheet wrapper)
        app._vnr_style = True
        app.setStyle(_Style(app._no_wheel))
    PREF = pref if pref in MODES else "system"
    _set_tokens(resolve_mode(PREF))
    f = QFont(SANS, 10)
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    _restyle(app)
    if notifier is None:
        notifier = _Notifier()
    if not getattr(app, "_vnr_scheme_hooked", False):
        app._vnr_scheme_hooked = True
        try:
            app.styleHints().colorSchemeChanged.connect(
                lambda _cs: PREF == "system" and set_mode("system"))
        except Exception:
            pass


def set_mode(pref: str, animate: bool = True) -> str:
    """Switch theme while the app runs (System / Light / Dark). Returns the theme now in
    use. The change cross-fades from a snapshot so nothing flashes."""
    global PREF
    app = QApplication.instance()
    PREF = pref if pref in MODES else "system"
    new = resolve_mode(PREF)
    if app is None:
        _set_tokens(new)
        return MODE
    if new == MODE and QSS:
        return MODE
    covers = []
    if animate and motion(220):
        for w in app.topLevelWidgets():
            if w.isVisible() and w.isWindow() and w.width() > 200 and not w.isMinimized():
                covers.append(_Cover(w))
    _set_tokens(new)
    _restyle(app)
    for w in app.topLevelWidgets():
        if w.isWindow():
            w.setProperty("_vnr_bar", MODE)
            if w.isVisible():
                style_title_bar(w)
            w.update()
    if notifier is not None:
        notifier.changed.emit(MODE)
    for c in covers:
        c.fade()
    return MODE


class _Cover(QWidget):
    """A snapshot of a window laid over it, faded out after the theme changed."""

    def __init__(self, win: QWidget):
        super().__init__(win)
        self._pm = win.grab()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(win.rect())
        self._op = 1.0
        self.show()
        self.raise_()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setOpacity(self._op)
        p.drawPixmap(0, 0, self._pm)

    def fade(self):
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        a = QVariantAnimation(self)
        a.setDuration(motion(220))
        a.setStartValue(1.0)
        a.setEndValue(0.0)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.valueChanged.connect(self._set)
        a.finished.connect(self.deleteLater)
        a.start()

    def _set(self, v):
        self._op = float(v)
        self.update()
