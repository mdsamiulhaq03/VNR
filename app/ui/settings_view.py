"""Settings tab: OCR cleanup, text colour, hotkeys, voices server."""
from __future__ import annotations

import os
import time
from typing import Callable

from PIL import Image
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGroupBox,
                               QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPushButton,
                               QLayout, QScrollArea, QSlider, QStackedWidget, QTextEdit,
                               QVBoxLayout, QFileDialog, QSizePolicy,
                               QWidget)

from .. import voices
from ..config import DEFAULT_HOTKEYS
from . import theme
from .components import Dialog, button, icon_button, label

MODES = [("learn", "Auto + learned text colour (recommended)"), ("auto", "Auto"),
         ("color", "Text colour only (pick it below)"), ("off", "Off")]
# Delivery time = making a line's first sentence (measured on an RTX 3060 Ti: 6 steps
# 1.0 s, 12 steps 1.5 s, 32 steps 3.3 s). Fewer steps are faster but rougher: 4-8 steps
# can crackle a little.
QUALITY = [("fast", "Instant  ·  ~1 s per sentence  ·  rougher, may crackle a little"),
           ("balanced", "Balanced  ·  ~1.5 s per sentence  ·  good voice"),
           ("best", "Best  ·  ~3 s per sentence  ·  cleanest, most natural")]
# Diffusion steps per quality (None = VoiceStudio's default, 32).
QUALITY_STEPS = {"fast": 6, "balanced": 12, "best": None}
QUICK_STEPS = 16       # quick start on Best: first sentence about 1.7 s instead of 3 s (no crackle)
NAME_MODES = [("auto", "Auto-detect (recommended)"), ("always", "Always: top line is the name"),
              ("never", "Never: no names in this game")]
# Keys visual novels themselves use (advance, skip, menu, rollback, hide, quick save…):
# a global hotkey on one of them would take it away from the game.
GAME_KEYS = {"Space", "Return", "Enter", "Tab", "Esc", "Escape", "Ctrl", "Shift", "Alt",
             "PgUp", "PgDown", "Up", "Down", "Left", "Right", "Del", "Delete", "Backspace",
             "H", "S", "F", "A", "Q", "L", "M", "R", "C"}

HOTKEY_LABELS = {"toggle": "Start / stop reading", "replay": "Replay last line",
                 "pause": "Pause / resume", "stop": "Stop speaking",
                 "advance": "Auto-advance on / off",
                 "areas": "Pick name + dialogue areas",
                 "subtitles": "Subtitles on / off",
                 "face": "Portrait from the speaker's face"}
ADVANCE_KEYS = [("enter", "Press Enter"), ("space", "Press Space"),
                ("click", "Click the dialogue box"), ("ctrl", "Press Ctrl")]


# Accent colours offered in Settings -> Appearance ("" = the default blue).
# "" is the theme's own accent (AB 1: pink), drawn in that colour. (It used to show a
# blue swatch while the app was pink, so the selection ring sat on the wrong colour.)
ACCENTS = [("", "Pink (default)"), ("#8B5CF6", "Violet"), ("#3B82F6", "Blue"),
           ("#14B8A6", "Teal"), ("#22C55E", "Green"), ("#F59E0B", "Amber"),
           ("#EF4444", "Red")]


def _swatch_icon(hexv: str) -> QIcon:
    pm = QPixmap(36, 36)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(hexv))
    p.drawEllipse(1, 1, 16, 16)
    p.end()
    return QIcon(pm)


def _first_sentence(tip: str, limit: int = 140) -> str:
    t = " ".join((tip or "").split())
    if not t:
        return ""
    for end in (". ", "; "):
        if end in t:
            t = t[:t.index(end) + 1]
            break
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"


def _setting_row(title: str, desc: str, control) -> QWidget:
    """A setting: its name (and a one-line description) on the left, the control on the
    right."""
    row = QWidget()
    row.setObjectName("settingRow")
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 10, 0, 10)
    h.setSpacing(24)
    left = QVBoxLayout()
    left.setSpacing(2)
    if title:
        t = QLabel(title)
        t.setObjectName("rowTitle")
        t.setWordWrap(True)
        left.addWidget(t)
    if desc:
        d = QLabel(desc)
        d.setObjectName("footnote")
        d.setWordWrap(True)
        left.addWidget(d)
    h.addLayout(left, 1)
    if isinstance(control, QWidget):
        if isinstance(control, (QComboBox, QLineEdit)):
            control.setMinimumWidth(220)
            control.setMaximumWidth(400)
        if isinstance(control, QComboBox):                 # long options: tooltip too
            control.setToolTip(control.toolTip() or control.currentText())
        h.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
    elif control is not None:
        box = QWidget()
        box.setObjectName("transparent")
        box.setLayout(control)
        box.setMaximumWidth(380)
        h.addWidget(box, 0, Qt.AlignRight | Qt.AlignVCenter)
    return row


def _tip_of(control) -> str:
    if isinstance(control, QWidget):
        if control.toolTip():
            return control.toolTip()
        kids = control.findChildren(QWidget)
    else:
        kids = [control.itemAt(i).widget() for i in range(control.count())]
    for k in kids:
        if k is not None and k.toolTip() and not isinstance(k, QPushButton):
            return k.toolTip()
    return ""


def _rows_from(grp: QGroupBox) -> None:
    """Rebuild a settings card as rows (name + description left, control right) from its
    form or list of checkboxes. The widgets themselves (and their signals) are kept."""
    lay = grp.layout()
    entries: list[tuple[str, object]] = []          # (title, control)
    if isinstance(lay, QFormLayout):
        while lay.rowCount():
            res = lay.takeRow(0)
            lab = res.labelItem.widget() if res.labelItem is not None else None
            fi = res.fieldItem
            ctl = (fi.widget() or fi.layout()) if fi is not None else None
            title = lab.text().strip().rstrip(":") if isinstance(lab, QLabel) else ""
            if lab is not None:
                lab.hide()
                lab.deleteLater()
            entries.append((title, ctl))
    else:
        while lay.count():
            it = lay.takeAt(0)
            ctl = it.widget() or it.layout()
            if ctl is None:
                continue
            entries.append(("", ctl))
    breaks = getattr(grp, "breaks", {})          # row title -> a heading above it
    more_keys = getattr(grp, "more", [])          # rare settings: folded under "More"
    done_heads: set[str] = set()
    cards: list[list] = [["", []]]               # [heading, rows] (one card each)
    more: list[QWidget] = []
    for title, ctl in entries:
        if ctl is None:
            continue
        split = getattr(grp, "split", False)
        if not title and isinstance(ctl, QLayout) and ctl.count():
            w0 = ctl.itemAt(0).widget()
            text0 = w0.text().strip() if isinstance(w0, QLabel) else ""
            if text0.endswith(":"):
                title = text0.rstrip(":")          # "Style:" + control
                ctl.takeAt(0)
                w0.hide()
                w0.deleteLater()
            elif split and isinstance(w0, QCheckBox) and w0.text():
                title = w0.text()                  # a switch + its extras: the switch names it
                w0.setAccessibleName(title)
                w0.setText("")
        if not title and isinstance(ctl, QCheckBox):
            title = ctl.text()
            ctl.setAccessibleName(title)
            ctl.setText("")
        key = title
        head = next((h for t, h in breaks.items() if key and key.startswith(t)), "")
        if head and head in done_heads:
            head = ""
        folded = bool(key) and any(key.startswith(k) for k in more_keys)
        if head and not folded:
            done_heads.add(head)
            if cards[-1][1]:
                cards.append([head, []])
            else:
                cards[-1][0] = head
        if not title and isinstance(ctl, QLabel):          # a note: under the last row
            ctl.setObjectName("footnote")
            ctl.setContentsMargins(0, 0, 0, 10)
            (more if folded else cards[-1][1]).append(ctl)
            continue
        short, desc = _short_title(title, _first_sentence(_tip_of(ctl)))
        (more if folded else cards[-1][1]).append(_setting_row(short, desc, ctl))
    QWidget().setLayout(lay)                               # drop the emptied old layout

    def fill(v, rows):
        prev = None
        for w in rows:
            if prev is not None and w.objectName() == "settingRow":
                line = QFrame()
                line.setObjectName("hline")
                v.addWidget(line)
            v.addWidget(w)
            prev = w

    if not getattr(grp, "split", False):                  # one card, headings inside
        new = QVBoxLayout()
        new.setContentsMargins(20, 6, 20, 6)
        new.setSpacing(0)
        for i, (head, rows) in enumerate(cards):
            if head:
                hl = QLabel(head.upper())
                hl.setObjectName("statLabel")
                hl.setContentsMargins(0, 0 if i == 0 else 14, 0, 2)
                new.addWidget(hl)
            fill(new, rows)
        fill(new, more)
        grp.setLayout(new)
        return
    # Grouped cards (design "Grouped Cards"): one card per heading, the rare ones folded.
    outer = QVBoxLayout()
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(12)
    for head, rows in cards:
        if not rows:
            continue
        card = QFrame()
        card.setObjectName("settingsGroup")
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 8 if head else 6, 20, 6)
        v.setSpacing(0)
        if head:
            hl = QLabel(head.upper())
            hl.setObjectName("statLabel")
            hl.setContentsMargins(0, 6, 0, 2)
            v.addWidget(hl)
        fill(v, rows)
        outer.addWidget(card)
    grp.more_fold = None
    if more:
        from .components import CollapsibleSection
        card = QFrame()
        card.setObjectName("settingsGroup")
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 6, 20, 6)
        v.setSpacing(0)
        fill(v, more)
        grp.more_fold = CollapsibleSection("More", card, open_=False)
        outer.addWidget(grp.more_fold)
    grp.setLayout(outer)


def _short_title(title: str, desc: str) -> tuple[str, str]:
    """A long setting name becomes a short title and a grey line: "Show VN Reader in the
    system tray (next to the clock)" -> "Show VN Reader in the system tray" + "Next to the
    clock". Short names stay as they are."""
    if len(title) <= 40:
        return title, desc
    for sep in (" (", ": "):
        i = title.find(sep)
        if i >= 8:
            rest = title[i + len(sep):].strip()
            if sep == " (":
                if not rest.endswith(")") or ")" in rest[:-1]:
                    continue                 # "X (English): …" is not "X" + "(…)"
                rest = rest[:-1]
            if not rest:
                break
            rest = rest[0].upper() + rest[1:]
            if desc and desc.lower() not in rest.lower():
                rest = f"{rest}. {desc}" if not rest.endswith(".") else f"{rest} {desc}"
            return title[:i], rest
    return title, desc

def pil_to_pixmap(img: Image.Image) -> QPixmap:
    img = img.convert("RGBA")
    q = QImage(img.tobytes("raw", "RGBA"), img.width, img.height, QImage.Format_RGBA8888)
    return QPixmap.fromImage(q.copy())


class ColorPickDialog(Dialog):
    """Shows the captured text area; click on a letter to choose the text colour (the
    app's dialog frame: title, hint, Cancel)."""

    def __init__(self, img: Image.Image, parent=None):
        super().__init__(parent, "Pick the text colour",
                         "Click directly on a letter of the dialogue text.", "crosshair",
                         width=760)
        self.img = img.convert("RGB")
        self.color: list[int] | None = None
        scale = max(1, min(3, 700 // max(1, self.img.width)))
        self.scale = scale
        self.lbl = QLabel()
        self.lbl.setPixmap(pil_to_pixmap(self.img.resize((self.img.width * scale,
                                                          self.img.height * scale),
                                                         Image.NEAREST)))
        self.lbl.setCursor(Qt.CrossCursor)
        self.lbl.mousePressEvent = self._click
        sc = QScrollArea()
        sc.setObjectName("imageWell")
        sc.setWidget(self.lbl)
        sc.setWidgetResizable(False)
        sc.setMinimumHeight(min(360, self.img.height * scale + 4))
        self.content.addWidget(sc)
        self.add_button("Cancel", accept=False)

    def _click(self, e):
        p = e.position().toPoint()
        x = min(self.img.width - 1, max(0, p.x() // self.scale))
        y = min(self.img.height - 1, max(0, p.y() // self.scale))
        # Average a 3x3 patch so anti-aliased edges don't skew the colour.
        px = [self.img.getpixel((min(self.img.width - 1, max(0, x + dx)),
                                 min(self.img.height - 1, max(0, y + dy))))
              for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        center = self.img.getpixel((x, y))
        close = [c for c in px if sum(abs(a - b) for a, b in zip(c, center)) < 90] or [center]
        self.color = [int(sum(c[i] for c in close) / len(close)) for i in range(3)]
        self.accept()


class OcrTestDialog(Dialog):
    """What one OCR pass saw: the capture, the cleaned-up image, the text, and a verdict
    with the next step when nothing was found."""

    def __init__(self, raw: Image.Image, processed: Image.Image, text: str, parent=None):
        text = (text or "").strip()
        n = len([ln for ln in text.splitlines() if ln.strip()])
        verdict = (f"Found {n} line{'s' if n != 1 else ''} of text." if n else
                   "No text found. Check the dialogue area (F6) or the image cleanup "
                   "setting.")
        super().__init__(parent, "OCR test", verdict, "scan-text", width=860)
        W = 780                                  # both images at the same width
        for title, img in (("Captured area", raw), ("After cleanup (what OCR sees)",
                                                    processed)):
            self.content.addWidget(label(title, "rowTitle"))
            a = QLabel()
            a.setObjectName("imageWell")
            a.setPixmap(pil_to_pixmap(img).scaledToWidth(min(W, max(img.width, 1) * 2),
                                                         Qt.SmoothTransformation))
            self.content.addWidget(a)
        self.content.addWidget(label("Recognized text", "rowTitle"))
        t = QTextEdit(text or "(nothing recognized)")
        t.setObjectName("readOnlyText")
        t.setReadOnly(True)
        t.setFocusPolicy(Qt.NoFocus)             # (read-only: no focus border)
        t.setMinimumHeight(140)
        self.content.addWidget(t)
        b = self.add_button("Close", "primary")
        b.setDefault(True)


class _Sections:
    """Collects the settings groups; SettingsView lays them out as sections."""

    def __init__(self):
        self.groups = []

    def addWidget(self, w):
        self.groups.append(w)

    def addStretch(self, *_a):
        pass


SECTIONS = [  # (nav title, icon, description), in the order the groups are built
    ("Appearance", "sun", "Light, dark, or the same as Windows."),
    ("General", "app-window", "Window and system tray behaviour."),
    ("Text recognition", "scan-text", "How the game text is read from the screen."),
    ("Voice", "mic", "VoiceStudio connection, voice quality and what gets spoken."),
    ("AI casting", "sparkles", "Let a language model choose each character's voice from "
                               "their lines and profile, or create one that fits. Off until "
                               "you turn it on."),
    ("Auto-advance", "play", "Hands-free reading: move the game on after each line. Turn "
                             "it on with the Auto-advance switch on the Read page or F7; it "
                             "stops by itself at choice menus."),
    ("Hotkeys", "keyboard", "Global shortcuts: they work while the game has focus. Click a "
                            "key, then press the new one."),
    ("Text clean-up", "eraser", "Menu words to ignore and automatic OCR fixes."),
    ("Data and performance", "gauge", "Back up or restore everything, the audio cache, and "
                                    "a quick health check."),
    ("Logs", "list", "What VN Reader is doing, live: VoiceStudio requests and their times, "
                     "OCR reads, game hook lines, timings and errors."),
]


# Settings sections as grouped cards: {section: ({row title start: card heading},
# [rare settings, folded under "More"])}. Voice has its own cards; Logs is a viewer.
CARD_LAYOUT = {
    "Appearance": ({"Theme": "Look", "Density": "Layout"}, []),
    "General": ({"Show VN Reader in the system tray": "System tray",
                 "Show floating controls": "Floating controls",
                 "Show subtitles over the game": "Subtitles"},
                ["Show the floating controls in screen shares"]),
    "Text recognition": ({"OCR engine": "Engine", "Image cleanup": "Reading the text"},
                         ["Use the graphics card", "Colour tolerance"]),
    "AI casting": ({"Choose voices with AI": "Casting", "Provider": "Service"},
                   ["If the online service fails"]),
    "Text clean-up": ({"Ignore menu words": "Clean-up"}, []),
    "Data and performance": ({"Backup and restore": "Your data", "Audio cache": "Performance"},
                             []),
    "Auto-advance": ({"Next line by": "Moving on", "Don't speak while skipping": "Skipping",
                      "Pop up when a new character": "New characters",
                      "Skip lines shorter than": "Short lines"},
                     ["Skip detection"]),
}


class QualityCards(QWidget):
    """Speed / quality as three cards (Fast · Balanced · Best, with the time a sentence
    takes). The combo box stays the value (and keeps its signal); it's just not shown."""

    CARDS = [("fast", "Instant", "~1.0 s a sentence"),
             ("balanced", "Balanced", "~1.5 s a sentence"),
             ("best", "Best", "~3.0 s a sentence")]

    def __init__(self, combo: QComboBox):
        super().__init__()
        self.setObjectName("transparent")
        self.combo = combo
        combo.setParent(self)
        combo.hide()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.cards: dict[str, QPushButton] = {}
        for key, title, sub in self.CARDS:
            b = QPushButton()
            b.setObjectName("choiceCard")
            bl = QVBoxLayout(b)
            bl.setContentsMargins(12, 9, 12, 9)
            bl.setSpacing(2)
            for text, name in ((title, "choiceTitle"), (sub, "choiceSub")):
                lab = QLabel(text)
                lab.setObjectName(name)
                lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                bl.addWidget(lab)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setAccessibleName(f"{title}: {sub}")
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            self.cards[key] = b
            h.addWidget(b)
        self.setToolTip(combo.toolTip())
        combo.currentIndexChanged.connect(lambda _i: self._sync())
        self._sync()

    def _pick(self, key: str):
        i = self.combo.findData(key)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        self._sync()

    def _sync(self):
        cur = self.combo.currentData()
        for k, b in self.cards.items():
            b.setChecked(k == cur)


class VsStatusCard(QFrame):
    """Voice page, top: is VoiceStudio connected (and on what), with Start when it's
    off."""

    def __init__(self, start):
        super().__init__()
        self.setObjectName("settingsGroup")
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 14, 20, 14)
        h.setSpacing(12)
        from .components import ColorDot
        self.dot = ColorDot("TEXT_3", 10)          # (kept: the state's colour)
        self.dot.hide()
        self.tile = QLabel()
        self.tile.setObjectName("vsTile")
        self.tile.setFixedSize(34, 34)
        self.tile.setAlignment(Qt.AlignCenter)
        h.addWidget(self.tile)
        self._role = "TEXT_3"
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label("VoiceStudio", "rowTitle")
        self.detail = label("", "footnote", wrap=True)   # (sans: only code needs mono)
        col.addWidget(self.title)
        col.addWidget(self.detail)
        h.addLayout(col, 1)
        self.b_start = button("Start VoiceStudio", "play", "primary", slot=start)
        self.b_start.hide()
        h.addWidget(self.b_start)
        from .components import toggle_switch
        self.sw_auto = toggle_switch("",
                                     tip="Start VoiceStudio when VN Reader opens and when "
                                         "you start reading")
        self.sw_auto.setAccessibleName("Start with VN Reader")
        h.addWidget(label("Start with VN Reader", "muted"))
        h.addWidget(self.sw_auto)
        self.b_change = button("Change…", tip="The VoiceStudio address and program")
        h.addWidget(self.b_change)

    def set(self, text: str, role: str, detail: str, offline: bool):
        self.title.setText({"VoiceStudio": "VoiceStudio connected"}.get(text, text))
        self.detail.setText(detail)
        self.dot.set_color(role)
        self._role = role
        self.tile.setProperty("tone", {"OK": "ok", "DANGER": "danger", "WARN": "warn"}
                              .get(role, ""))
        self.tile.style().unpolish(self.tile)
        self.tile.style().polish(self.tile)
        from . import theme
        self.tile.setPixmap(theme.icon("audio-lines", role if role in ("OK", "WARN",
                                       "DANGER") else "TEXT_2", 18).pixmap(18, 18))
        self.b_start.setVisible(offline)


class SettingsView(QWidget):
    ocr_options_changed = Signal()
    hotkeys_changed = Signal()
    voicestudio_changed = Signal()
    accent_changed = Signal()
    names_changed = Signal(bool)
    tray_changed = Signal()
    chat_head_changed = Signal()
    theme_changed = Signal(str)          # "system" / "light" / "dark"
    float_style_changed = Signal(str)    # "bubble" / "mini"
    subtitles_changed = Signal()         # shown / opacity changed
    prepare_ahead_changed = Signal(bool)
    appearance_changed = Signal()        # accent, reading size, density, motion
    emotion_changed = Signal(bool)       # Voice > Emotion master switch
    ai_changed = Signal()                # AI casting settings
    start_vs_requested = Signal()        # Voice: Start VoiceStudio (status card)
    test_line_requested = Signal()       # Voice: hear a test line
    ai_recast = Signal()                 # "Re-cast this game with AI"
    _ai_result = Signal(str, bool)       # (test message, ok) from the test thread
    _ai_models = Signal(str, list)       # (provider, model names) from a thread

    def __init__(self, cfg, grab_text: Callable[[], Image.Image | None],
                 run_ocr: Callable[[Image.Image], tuple[Image.Image, str]],
                 on_status: Callable[[str], None]):
        super().__init__()
        self.cfg = cfg
        self.grab_text = grab_text
        self.run_ocr = run_ocr
        self.on_status = on_status
        s = cfg.settings
        outer = _Sections()

        # Appearance
        from .components import SegmentedControl
        ag0 = QGroupBox("Appearance")
        af0 = QFormLayout(ag0)
        self.seg_theme = SegmentedControl(
            [("light", "Light"), ("dark", "Dark"), ("system", "Automatic")], s.theme,
            icons={"light": "sun", "dark": "moon", "system": "monitor"})
        self.seg_theme.setToolTip("Automatic follows Windows (Settings → Personalisation → "
                                  "Colours) and changes with it.")
        self.seg_theme.changed.connect(self.theme_changed.emit)
        af0.addRow("Theme", self.seg_theme)
        # Accent colour: a few swatches (the theme's own pink first).
        acc = QHBoxLayout()
        acc.setSpacing(6)
        self.accent_btns = {}
        for hexv, name in ACCENTS:
            b = QPushButton()
            b.setObjectName("swatchBtn")
            b.setCheckable(True)
            b.setFixedSize(26, 26)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(name)
            b.setAccessibleName(f"Accent colour: {name}")
            b.setIcon(_swatch_icon(hexv or theme._DEFAULT["dark"]["ACCENT"]))
            b.setIconSize(QSize(18, 18))
            b.clicked.connect(lambda _=False, v=hexv: self._accent(v))
            self.accent_btns[hexv] = b
            acc.addWidget(b)
        acc.addStretch(1)
        self._mark_accent(s.accent_color)
        af0.addRow("Accent colour", acc)
        self.cb_read_px = QComboBox()
        for px, text in ((18, "Small"), (21, "Medium (default)"), (24, "Large"),
                         (28, "Extra large")):
            self.cb_read_px.addItem(f"{text}, {px} px", px)
        self.cb_read_px.setCurrentIndex(max(0, self.cb_read_px.findData(s.read_font_px)))
        self.cb_read_px.setToolTip("The size of the line being read on the Read page (and of "
                                   "the transcript)")
        self.cb_read_px.currentIndexChanged.connect(
            lambda _=0: self._appearance("read_font_px", self.cb_read_px.currentData()))
        af0.addRow("Reading text size", self.cb_read_px)
        self.seg_density = SegmentedControl([("comfortable", "Comfortable"),
                                             ("compact", "Compact")], s.density)
        self.seg_density.setToolTip("Compact: tighter buttons, fields and rows, more on screen")
        self.seg_density.changed.connect(lambda v: self._appearance("density", v))
        af0.addRow("Density", self.seg_density)
        self.cb_scale = QComboBox()
        for v in (0.9, 1.0, 1.1, 1.25, 1.5):
            self.cb_scale.addItem(f"{int(v * 100)}%", v)
        self.cb_scale.setCurrentIndex(max(0, self.cb_scale.findData(float(s.ui_scale))))
        self.cb_scale.setToolTip("The size of everything in VN Reader. Applies the next time "
                                 "VN Reader starts.")
        self.cb_scale.currentIndexChanged.connect(
            lambda _=0: self._value("ui_scale", self.cb_scale.currentData()))
        af0.addRow("Interface size (after a restart)", self.cb_scale)
        self.cb_motion = QCheckBox("Reduce motion")
        self.cb_motion.setToolTip("No fades or animations. Off: follows Windows' own "
                                  "\u201cShow animations\u201d setting.")
        self.cb_motion.setChecked(s.reduce_motion)
        self.cb_motion.toggled.connect(lambda on: self._appearance("reduce_motion", on))
        af0.addRow("", self.cb_motion)
        outer.addWidget(ag0)

        # Window & tray
        wg = QGroupBox("Window && tray")
        wf = QVBoxLayout(wg)
        self.cb_show_tray = QCheckBox("Show VN Reader in the system tray (next to the clock)")
        self.cb_show_tray.setToolTip("A tray icon with Start/Stop, Pause, Auto-advance, Pick "
                                     "areas and Quit.")
        self.cb_show_tray.setChecked(s.show_tray)
        self.cb_show_tray.toggled.connect(self._show_tray_toggled)
        wf.addWidget(self.cb_show_tray)
        self.cb_tray = QCheckBox("Keep running in the tray when the window is closed or "
                                 "minimized")
        # (its first sentence is the row's description: why it can be greyed out)
        self.cb_tray.setToolTip("Needs the tray icon (the switch above). Reading and hotkeys "
                                "keep working; quit from the tray icon's menu. Off: closing "
                                "the window quits VN Reader.")
        self.cb_tray.setChecked(s.close_to_tray)
        self.cb_tray.setEnabled(s.show_tray)
        self.cb_tray.toggled.connect(self._tray_toggled)
        wf.addWidget(self.cb_tray)
        self.cb_chat_head = QCheckBox("Show floating controls over the game (always on top, "
                                      "drag to move)")
        self.cb_chat_head.setToolTip("Controls over the game. Clicking them never takes focus "
                                     "from the game, and the reader never sees them.")
        self.cb_chat_head.setChecked(s.show_chat_head)
        self.cb_chat_head.toggled.connect(self._chat_head_toggled)
        wf.addWidget(self.cb_chat_head)
        from .components import SegmentedControl as _Seg
        style_row = QHBoxLayout()
        style_row.setSpacing(10)
        style_row.addWidget(QLabel("Style:"))
        self.seg_float = _Seg([("bubble", "Bubble"), ("mini", "Mini-player")], s.float_style,
                              icons={"bubble": "app-window", "mini": "picture-in-picture-2"})
        self.seg_float.setToolTip("Bubble: a small round button, click it for the controls.\n"
                                  "Mini-player: a strip with the speaker, the line being "
                                  "read and its progress.")
        self.seg_float.changed.connect(self.float_style_changed.emit)
        style_row.addWidget(self.seg_float)
        style_row.addStretch(1)
        wf.addLayout(style_row)
        self.cb_float_capture = QCheckBox("Show the floating controls in screen shares and "
                                          "screenshots")
        self.cb_float_capture.setToolTip(
            "Off (default): Windows hides them from every capture, so the reader never "
            "reads them and portraits never include them.\nOn: Discord, OBS and "
            "screenshots see them. Keep them off the dialogue box, or the reader may "
            "read them as text.")
        self.cb_float_capture.setChecked(bool(getattr(s, "float_in_capture", False)))
        self.cb_float_capture.toggled.connect(self._float_capture)
        wf.addWidget(self.cb_float_capture)
        self.cb_subtitles = QCheckBox("Show subtitles over the game")
        self.cb_subtitles.setToolTip("The line being read, as film subtitles: always on top, "
                                     "drag to move, never takes focus (Ctrl+Shift+T)")
        self.cb_subtitles.setChecked(s.show_subtitles)
        self.cb_subtitles.toggled.connect(self._subtitles_toggled)
        wf.addWidget(self.cb_subtitles)
        # The background on its own row (the switch stays in the right-hand column like
        # every other one), with its value, and off while subtitles are off.
        sub_row = QHBoxLayout()
        sub_row.setSpacing(10)
        sub_row.addWidget(QLabel("Subtitle background:"))
        self.sl_sub_opacity = QSlider(Qt.Horizontal, minimum=20, maximum=100,
                                      value=int(s.subtitle_opacity * 100))
        self.sl_sub_opacity.setAccessibleName("Subtitle background opacity")
        self.sl_sub_opacity.setToolTip("How solid the subtitles' background is (the text "
                                       "stays solid)")
        self.sl_sub_opacity.setFixedWidth(160)
        self.sl_sub_opacity.valueChanged.connect(self._subtitle_opacity)
        self.lbl_sub_opacity = QLabel(f"{int(s.subtitle_opacity * 100)}%")
        self.lbl_sub_opacity.setObjectName("number")
        self.lbl_sub_opacity.setFixedWidth(40)
        self.sl_sub_opacity.valueChanged.connect(
            lambda v: self.lbl_sub_opacity.setText(f"{v}%"))
        self.sl_sub_opacity.setEnabled(s.show_subtitles)
        self.cb_subtitles.toggled.connect(self.sl_sub_opacity.setEnabled)
        sub_row.addWidget(self.sl_sub_opacity)
        sub_row.addWidget(self.lbl_sub_opacity)
        wf.addLayout(sub_row)
        outer.addWidget(wg)

        # OCR cleanup
        g = QGroupBox("Text recognition")
        f = QFormLayout(g)
        self.cb_engine = QComboBox()
        self.cb_engine.addItem("PaddleOCR (best for game fonts, English)", "paddle")
        self.cb_engine.addItem("Windows OCR (built in, every language)", "windows")
        self.cb_engine.setToolTip(
            "PaddleOCR reads outlined, rounded and coloured game text much better. "
            "For other languages than English, Windows OCR is used automatically.")
        self.cb_engine.setCurrentIndex(max(0, self.cb_engine.findData(s.ocr_engine)))
        self.cb_engine.currentIndexChanged.connect(self._engine_changed)
        f.addRow("OCR engine:", self.cb_engine)
        self.cb_gpu = QCheckBox("Use the graphics card for OCR (DirectML)")
        self.cb_gpu.setToolTip(
            "Measured on an RTX 3060 Ti: about 1.7x faster for whole screenshots, but a bit "
            "slower for small dialogue boxes. The Screenshot tab always uses the graphics "
            "card when it can. PaddleOCR only.")
        self.cb_gpu.setChecked(s.ocr_gpu)
        self.cb_gpu.toggled.connect(self._gpu_changed)
        f.addRow("", self.cb_gpu)
        self.cb_mode = QComboBox()
        for key, label in MODES:
            self.cb_mode.addItem(label, key)
        self.cb_mode.setCurrentIndex(max(0, [m[0] for m in MODES].index(s.ocr_mode)
                                         if s.ocr_mode in [m[0] for m in MODES] else 0))
        self.cb_mode.currentIndexChanged.connect(self._mode_changed)
        f.addRow("Image cleanup:", self.cb_mode)

        crow = QHBoxLayout()
        self.swatch = QLabel()
        self.swatch.setFixedSize(28, 20)
        b_pick = QPushButton("Pick text colour…")
        b_pick.clicked.connect(self._pick_color)
        crow.addWidget(self.swatch)
        self.lbl_learned = QLabel("")
        self.lbl_learned.setObjectName("muted")
        crow.addWidget(self.lbl_learned)
        crow.addWidget(b_pick)
        crow.addStretch(1)
        f.addRow("Text colour:", crow)

        trow = QHBoxLayout()
        self.sl_tol = QSlider(Qt.Horizontal, minimum=10, maximum=160, value=s.color_tolerance)
        self.lbl_tol = QLabel(str(s.color_tolerance))
        self.sl_tol.valueChanged.connect(self._tol_changed)
        trow.addWidget(self.sl_tol)
        trow.addWidget(self.lbl_tol)
        f.addRow("Colour tolerance:", trow)

        self.cb_name = QComboBox()
        for key, label in NAME_MODES:
            self.cb_name.addItem(label, key)
        self.cb_name.setCurrentIndex(max(0, self.cb_name.findData(s.name_mode)))
        self.cb_name.currentIndexChanged.connect(self._name_mode)
        f.addRow("Name on top line:", self.cb_name)

        b_test = QPushButton("Test OCR on the reading area")
        b_test.setToolTip("Read the dialogue area once and show what was captured, cleaned "
                          "up and recognized.")
        b_test.clicked.connect(self._test_ocr)
        f.addRow("Check:", b_test)
        outer.addWidget(g)

        # Hotkeys
        hk = QGroupBox("Hotkeys (work while you're in the game)")
        hf = QFormLayout(hk)
        self.hk_edits: dict[str, QKeySequenceEdit] = {}
        self.hk_warn: dict[str, QLabel] = {}
        self._hk_taken: dict[str, str] = {}        # action -> "used by another app"
        hk_note = QLabel("F6–F11 are free in most games. If a key also does something in "
                         "your game, or another app has it, pick another one here: it works "
                         "at once.")
        hk_note.setObjectName("footnote")
        hk_note.setWordWrap(True)
        hf.addRow("", hk_note)
        for action, label in HOTKEY_LABELS.items():
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)    # (Qt's default 9 px made rows ~70 px)
            ed = QKeySequenceEdit(s.hotkeys.get(action, DEFAULT_HOTKEYS[action]))
            ed.setMaximumSequenceLength(1)
            ed.editingFinished.connect(self._save_hotkeys)
            ed.setAccessibleName(f"{label}: hotkey")
            ed.setFixedWidth(150)
            # (its inner line edit gets the field padding a second time: ~50 px tall rows)
            ed.setFixedHeight(32)
            clr = icon_button("x", f"Clear: no hotkey for {label.lower()}", size=14)
            clr.clicked.connect(lambda _=False, e=ed: (e.clear(), self._save_hotkeys()))
            warn = QLabel("")
            warn.setObjectName("rowWarn")
            warn.hide()
            row.addWidget(warn)
            row.addWidget(ed)
            row.addWidget(clr)
            self.hk_edits[action] = ed
            self.hk_warn[action] = warn
            hf.addRow(label + ":", row)
        b_reset = QPushButton("Reset to defaults")
        b_reset.clicked.connect(self._reset_hotkeys)
        hf.addRow("", b_reset)
        outer.addWidget(hk)

        # Voices server / misc
        vg = QGroupBox("Voices")
        vg.breaks = {"VoiceStudio address": "Connection",
                     "Pause when I switch": "Reading",
                     "Act out emotions": "Emotion",
                     "Quick start": "Speed and quality"}
        vf = QFormLayout(vg)
        self.ed_url = QLineEdit(s.voicestudio_url)
        self.ed_url.editingFinished.connect(self._vs_changed)
        vf.addRow("VoiceStudio address:", self.ed_url)
        self.ed_key = QLineEdit(s.voicestudio_api_key)
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_key.setPlaceholderText("only needed for a remote VoiceStudio")
        self.ed_key.editingFinished.connect(self._vs_changed)
        vf.addRow("API key:", self.ed_key)
        self.cb_autostart = QCheckBox("Start VoiceStudio when it isn't running (when VN Reader "
                                      "opens, and when you start reading)")
        self.cb_autostart.setChecked(s.vs_autostart)
        self.cb_autostart.toggled.connect(lambda on: self._flag("vs_autostart", on))
        self.cb_autostart.hide()                # shown as the status card's switch
        self.cb_autostart.setParent(vg)
        exe_row = QHBoxLayout()
        exe_row.setSpacing(6)
        from ..vs_launcher import default_exe
        self.ed_vs_exe = QLineEdit(s.vs_exe)
        self.ed_vs_exe.setPlaceholderText(default_exe() or "VoiceStudio.exe")
        self.ed_vs_exe.setToolTip("Only needed when VoiceStudio is installed somewhere else")
        self.ed_vs_exe.editingFinished.connect(
            lambda: self._value("vs_exe", self.ed_vs_exe.text().strip()))
        exe_row.addWidget(self.ed_vs_exe, 1)
        b_browse = QPushButton("Browse…")
        b_browse.clicked.connect(self._browse_vs_exe)
        exe_row.addWidget(b_browse)
        vf.addRow("VoiceStudio program:", exe_row)
        self.ed_model = QLineEdit(s.vs_model)
        self.ed_model.setPlaceholderText("tts-1")
        self.ed_model.setToolTip("Advanced. The model name sent with every request. "
                                 "“tts-1” uses whatever engine VoiceStudio has active.")
        self.ed_model.editingFinished.connect(self._vs_changed)
        vf.addRow("Voice model:", self.ed_model)
        self.cb_narr = QCheckBox("Read lines with no speaker name (narration)")
        self.cb_narr.setChecked(s.read_narrator)
        self.cb_narr.toggled.connect(self._narr)
        self.cb_away = QCheckBox("Pause when I switch to another program (continues when the "
                                 "game is back in front)")
        self.cb_away.setChecked(s.pause_when_away)
        self.cb_away.toggled.connect(self._away)
        vf.addRow("", self.cb_away)
        self.cb_names = QCheckBox("Speak character names (off: only the dialogue is spoken)")
        self.cb_names.setChecked(s.read_names)
        self.cb_names.toggled.connect(self._names)
        self.cb_emotion = QComboBox()
        self.cb_emotion.addItem("On: moods change the voice", True)
        self.cb_emotion.addItem("Off: always the neutral voice", False)
        self.cb_emotion.setCurrentIndex(0 if s.emotion else 1)
        self.cb_emotion.setAccessibleName("Emotion")
        self.cb_emotion.setToolTip("Off: every line uses the neutral voice. No mood is "
                                   "detected and no mood voice is made, so no CPU/GPU time "
                                   "goes to emotion. Takes effect on the next line.")
        self.cb_emotion.currentIndexChanged.connect(
            lambda _=0: self.set_emotion(bool(self.cb_emotion.currentData())))
        self.cb_emotion.hide()                  # the value; shown as the Emotion switch
        self.cb_emotion.setParent(vg)
        self.cb_expr = QCheckBox("Act out emotions: *stage directions*, hearts, laughs, sighs")
        self.cb_expr.setToolTip("'*Seductively* Hello' is spoken as a seductive 'Hello'. "
                                "Stage directions are never read aloud, even with this off.")
        self.cb_expr.setChecked(s.expressive)
        self.cb_expr.toggled.connect(self._expr)
        vf.addRow("", self.cb_expr)
        self.cb_moodv = QCheckBox("Emotional voice variants (seductive, aroused, whisper, "
                                  "happy, sad, angry)")
        self.cb_moodv.setToolTip("Each voice gets a version in that mood. The first time a "
                                 "mood is needed it's made in the background (a few seconds)")
        self.cb_moodv.setChecked(s.emotion_voices)
        self.cb_moodv.toggled.connect(lambda on: self._flag("emotion_voices", on))
        vf.addRow("", self.cb_moodv)
        self.cb_vocal = QCheckBox("Voice action sounds (*moans*, *kisses*, *pants*, …)")
        self.cb_vocal.setToolTip("An action that is a sound is performed ('Mmmh…', 'Mwah.') "
                                 "instead of skipped")
        self.cb_vocal.setChecked(s.vocalize)
        self.cb_vocal.toggled.connect(lambda on: self._flag("vocalize", on))
        vf.addRow("", self.cb_vocal)
        self.cb_prosody = QCheckBox("Smooth stutters, dashes and ellipses for the voice")
        self.cb_prosody.setChecked(bool(s.shape_prosody))
        self.cb_prosody.setToolTip("\u201cw-what\u201d is spoken as \u201cw\u2026 what\u201d, a "
                                   "dash in a sentence becomes a short pause. Only the "
                                   "spoken wording changes; the screen and History keep "
                                   "the game's text.")
        self.cb_prosody.toggled.connect(lambda on: self._flag("shape_prosody", on))
        vf.addRow("", self.cb_prosody)
        self.cb_strength = QComboBox()
        for key, text in (("subtle", "Subtle: sounds and pacing only"),
                          ("normal", "Normal"),
                          ("strong", "Strong: bigger changes in pace")):
            self.cb_strength.addItem(text, key)
        self.cb_strength.setCurrentIndex(max(0, self.cb_strength.findData(s.emotion_strength)))
        self.cb_strength.currentIndexChanged.connect(
            lambda _=0: self._value("emotion_strength", self.cb_strength.currentData()))
        vf.addRow("Emotion strength:", self.cb_strength)
        for cb in (self.cb_moodv, self.cb_vocal, self.cb_strength):
            cb.setEnabled(s.expressive and s.emotion)
        self.cb_expr.setEnabled(s.emotion)
        self.cb_quality = QComboBox()
        for key, label in QUALITY:
            self.cb_quality.addItem(label, key)
        self.cb_quality.setCurrentIndex(max(0, self.cb_quality.findData(s.vs_quality)))
        self.cb_quality.currentIndexChanged.connect(self._quality)
        self.cb_quality.setToolTip("Time until the voice starts: the first sentence of a line "
                                   "(the rest is made while it plays). Long sentences take a "
                                   "little longer; a slower graphics card takes longer too.")
        self.quality_cards = QualityCards(self.cb_quality)     # (its own card)
        self.cb_quick = QCheckBox("Quick start (Best): first sentence faster (about 1.7 s "
                                  "instead of 3 s)")
        self.cb_quick.setToolTip("The rest of the line uses Best quality, made while the "
                                 "first sentence plays. Same voice; the first sentence is "
                                 "made with 16 steps instead of 32. Fast and Balanced are "
                                 "already faster than this.")
        self.cb_quick.setChecked(s.quick_start)
        self.cb_quick.toggled.connect(self._quick)
        vf.addRow("", self.cb_quick)
        self.cb_fallback = QComboBox()
        for key, text in (("sapi", "Use a Windows voice for that line, then switch back"),
                          ("wait", "Keep waiting for VoiceStudio"),
                          ("skip", "Say nothing for that line")):
            self.cb_fallback.addItem(text, key)
        self.cb_fallback.setCurrentIndex(max(0, self.cb_fallback.findData(s.vs_fallback)))
        self.cb_fallback.currentIndexChanged.connect(
            lambda _=0: self._value("vs_fallback", self.cb_fallback.currentData()))
        self.cb_fallback.setToolTip("When VoiceStudio takes too long or stops answering "
                                    "(two failures in a row), lines don't wait for it. It is "
                                    "checked again every few seconds and used again as soon "
                                    "as it answers; a late take is kept for next time.")
        vf.addRow("If VoiceStudio is slow:", self.cb_fallback)
        self.cb_ahead = QCheckBox("Use quiet time to prepare voices and the next lines")
        self.cb_ahead.setToolTip("While you read, VoiceStudio makes the next few lines of the "
                                 "game's script and the main characters' voices (and the "
                                 "moods they use) ahead of time. The line you're hearing "
                                 "always goes first.")
        self.cb_ahead.setChecked(s.prepare_ahead)
        self.cb_ahead.toggled.connect(self._ahead)
        self.cb_save = QCheckBox("Save each character's voice in my VoiceStudio library "
                                 "(keeps voices identical every line)")
        self.cb_save.setChecked(s.save_vs_profiles)
        self.cb_save.setToolTip("Recommended. Without it, VoiceStudio re-invents the voice for "
                                "every sentence, so it can change after a full stop.")
        self.cb_save.toggled.connect(self._save_profiles)
        vf.addRow("", self.cb_save)
        self.cb_accent_all = QComboBox()
        self.cb_accent_all.addItem("Keep each voice's own accent", "")
        for a in voices.ACCENTS:
            self.cb_accent_all.addItem(a.replace(" accent", "").capitalize(), a)
        self.cb_accent_all.setCurrentIndex(max(0, self.cb_accent_all.findData(s.accent_override)))
        self.cb_accent_all.currentIndexChanged.connect(self._accent_all)
        vf.addRow("Accent for all voices:", self.cb_accent_all)
        outer.addWidget(vg)
        outer.addWidget(self._ai_group(s))

        # Auto-advance
        ag = QGroupBox("Auto-advance (hands-free reading)")
        af = QFormLayout(ag)
        self.cb_adv_key = QComboBox()
        for k, label in ADVANCE_KEYS:
            self.cb_adv_key.addItem(label, k)
        self.cb_adv_key.setCurrentIndex(max(0, self.cb_adv_key.findData(s.advance_key)))
        self.cb_adv_key.setToolTip("How to go to the next line. Enter works in most games "
                                   "(Ren'Py too); use Click if your game ignores keys.")
        self.cb_adv_key.currentIndexChanged.connect(self._adv_key)
        af.addRow("Next line by:", self.cb_adv_key)
        self.cb_adv_hook = QCheckBox("Let the game hook move it on (no key press)")
        self.cb_adv_hook.setChecked(bool(s.advance_via_hook))
        self.cb_adv_hook.setToolTip("A Ren'Py game with the hook installed is moved on from "
                                    "inside the game: it works while another window is in "
                                    "front, and never presses a key in the wrong place. If "
                                    "the game doesn't move within a second, the key above "
                                    "is used.")
        self.cb_adv_hook.toggled.connect(lambda on: self._flag("advance_via_hook", on))
        af.addRow("", self.cb_adv_hook)
        drow = QHBoxLayout()
        self.sl_delay = QSlider(Qt.Horizontal, minimum=0, maximum=40,
                                value=int(round(s.advance_delay * 10)))
        self.lbl_delay = QLabel(f"{s.advance_delay:.1f} s")
        self.lbl_delay.setFixedWidth(44)
        self.sl_delay.valueChanged.connect(self._adv_delay)
        drow.addWidget(self.sl_delay)
        drow.addWidget(self.lbl_delay)
        af.addRow("Pause after each line:", drow)
        # Skip detection: lines changing faster than this are being skipped.
        from PySide6.QtWidgets import QSpinBox
        self.sp_skip = QSpinBox(minimum=200, maximum=3000, singleStep=50,
                                value=int(s.skip_threshold_ms or 700), suffix=" ms")
        self.sp_skip.setAccessibleName("Skip detection threshold")
        self.sp_skip.setToolTip("Lines that change faster than this mean you're skipping: "
                                "they're logged but not read aloud. Reading resumes on the "
                                "first line that stays on screen this long.")
        self.sp_skip.valueChanged.connect(self._skip_ms)
        af.addRow("Skip detection:", self.sp_skip)
        self.cb_quiet_skip = QCheckBox("Don't speak while skipping")
        self.cb_quiet_skip.setChecked(bool(s.quiet_skip))
        self.cb_quiet_skip.setToolTip("On: while you skip, lines only go to the transcript "
                                      "and History (no voice is made). Off: each line "
                                      "still interrupts the last one.")
        self.cb_quiet_skip.toggled.connect(self._quiet_skip)
        af.addRow(self.cb_quiet_skip)
        self.cb_new_char = QCheckBox("Pop up when a new character speaks")
        self.cb_new_char.setChecked(bool(getattr(s, "new_character_popup", True)))
        self.cb_new_char.setToolTip("A small card over the game for a character heard the "
                                    "first time: fix their gender or voice, or add them to "
                                    "Main, without leaving the game")
        self.cb_new_char.toggled.connect(self._new_char_popup)
        af.addRow(self.cb_new_char)
        self.cb_auto_face = QCheckBox("Fill in missing portraits from the speaker's face")
        self.cb_auto_face.setChecked(bool(getattr(s, "auto_portrait", False)))
        self.cb_auto_face.setToolTip("When a character with no portrait speaks, a clean "
                                     "picture of them is looked for: their sprite from the "
                                     "game (Ren'Py hook), the game's own images, or the "
                                     "screen - never with the dialogue box or text, and "
                                     "never when it isn't clear who is speaking. Portraits "
                                     "you set yourself are never replaced. The portrait "
                                     "hotkey / button works either way.")
        self.cb_auto_face.toggled.connect(self._auto_portrait)
        af.addRow(self.cb_auto_face)
        self.sp_short = QSpinBox(minimum=0, maximum=40, value=int(s.skip_short or 0),
                                 suffix=" characters")
        self.sp_short.setSpecialValueText("Off: read every line")
        self.sp_short.setAccessibleName("Skip lines shorter than")
        self.sp_short.setToolTip("Lines shorter than this (\"…\", \"Hm.\") are shown but "
                                 "not read aloud. Mute the narrator or a character on the "
                                 "Cast page.")
        self.sp_short.valueChanged.connect(lambda v: self._value("skip_short", int(v)))
        af.addRow("Skip lines shorter than:", self.sp_short)
        # (how to turn it on is in the page's description, not under "Short lines")
        outer.addWidget(ag)

        # Text clean-up
        cg = QGroupBox("Text clean-up")
        cf = QFormLayout(cg)
        self.ed_ignore = QTextEdit(", ".join(s.ignore_words))
        self.ed_ignore.setMinimumHeight(96)        # four lines, none cut in half
        self.ed_ignore.setMaximumHeight(140)
        self.ed_ignore.setToolTip("Lines made of these words are treated as menu buttons and "
                                  "skipped. Separate with commas.")
        self.ed_ignore.textChanged.connect(self._ignore_changed)
        cf.addRow("Ignore menu words:", self.ed_ignore)
        self.cb_autocorrect = QCheckBox("Fix common OCR mistakes: English only, fixes rn→m, "
                                        "|→I and common typos")
        self.cb_autocorrect.setChecked(s.ocr_autocorrect)
        self.cb_autocorrect.toggled.connect(self._autocorrect)
        cf.addRow("", self.cb_autocorrect)
        outer.addWidget(cg)

        # Data & performance
        dg = QGroupBox("Data && performance")
        df = QFormLayout(dg)
        brow = QHBoxLayout()
        b1 = QPushButton("Back up…")
        b1.setToolTip("Save games, cast, voices, fix-up rules, quotes and play history to "
                      "one file")
        b1.clicked.connect(self._backup)
        b2 = QPushButton("Restore…")
        b2.setToolTip("Put a backup back (your current data is kept as a copy). VN Reader "
                      "restarts to use it.")
        b2.clicked.connect(self._restore)
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addStretch(1)
        df.addRow("Backup and restore:", brow)
        xrow = QHBoxLayout()
        self.lbl_extra_backup = QLabel("")
        self.lbl_extra_backup.setObjectName("muted")
        xrow.addWidget(self.lbl_extra_backup, 1)
        bx = QPushButton("Choose folder…")
        bx.setToolTip("Every day, one backup zip also goes to this folder (the last 14 are "
                      "kept). Pick one on another drive: then even a dead disk can't take "
                      "your history with it.")
        bx.clicked.connect(self._choose_extra_backup)
        xrow.addWidget(bx)
        self.bt_extra_off = QPushButton("Turn off")
        self.bt_extra_off.clicked.connect(lambda: self._set_extra_backup(""))
        xrow.addWidget(self.bt_extra_off)
        df.addRow("Extra daily backup:", xrow)
        self._show_extra_backup()
        self.cb_vndb = QCheckBox("Find missing game covers online (VNDB)")
        self.cb_vndb.setToolTip("When a game's own files have no usable cover art, look it "
                                "up on vndb.org. Only the game's name is sent.")
        self.cb_vndb.setChecked(bool(getattr(s, "vndb_covers", True)))
        self.cb_vndb.toggled.connect(self._vndb_toggled)
        df.addRow("", self.cb_vndb)
        self.sp_cache = QSpinBox(minimum=8, maximum=512, singleStep=8,
                                 value=int(getattr(s, "audio_cache_mb", 24) or 24),
                                 suffix=" MB")
        self.sp_cache.setToolTip("Voice audio kept in memory, so replays and lines made "
                                 "ahead play instantly (about 20 s of speech per MB)")
        self.sp_cache.valueChanged.connect(self._cache_mb)
        crow = QHBoxLayout()
        crow.addWidget(self.sp_cache)
        self.lbl_cache = QLabel("")
        self.lbl_cache.setObjectName("muted")
        crow.addWidget(self.lbl_cache)
        bc = QPushButton("Clear")
        bc.setToolTip("Forget the voice audio in memory (it's made again when needed)")
        bc.clicked.connect(self._cache_clear)
        crow.addWidget(bc)
        crow.addStretch(1)
        df.addRow("Audio cache:", crow)
        self.sp_disk = QSpinBox(minimum=0, maximum=20480, singleStep=256,
                                value=int(getattr(s, "disk_cache_mb", 1024)), suffix=" MB")
        self.sp_disk.setSpecialValueText("Off")
        self.sp_disk.setToolTip("Voice takes saved on disk, so a line you have heard before "
                                "plays instantly next time, even after a restart. The "
                                "least recently used go first; the main cast's last. "
                                "0 = off.")
        self.sp_disk.valueChanged.connect(self._disk_mb)
        drow2 = QHBoxLayout()
        drow2.addWidget(self.sp_disk)
        self.lbl_disk = QLabel("")
        self.lbl_disk.setObjectName("muted")
        drow2.addWidget(self.lbl_disk)
        bdc = QPushButton("Clear")
        bdc.setToolTip("Delete the saved takes (they're made again when needed)")
        bdc.clicked.connect(self._disk_clear)
        drow2.addWidget(bdc)
        drow2.addStretch(1)
        df.addRow("Saved takes:", drow2)
        drow = QHBoxLayout()
        bd = QPushButton("Run check")
        bd.setToolTip("VoiceStudio, OCR, the speech queue and how responsive the window "
                      "has been")
        bd.clicked.connect(self._diagnose)
        drow.addWidget(bd)
        br = QPushButton("Save a report…")
        br.setToolTip("A text file to share when asking for help: versions, settings, "
                      "voice delays, memory, stalls and recent errors. No dialogue, names, "
                      "folders or keys.")
        br.clicked.connect(self._save_report)
        drow.addWidget(br)
        drow.addStretch(1)
        df.addRow("Diagnostics:", drow)
        self.lbl_diag = QLabel("")
        self.lbl_diag.setWordWrap(True)
        self.lbl_diag.setTextInteractionFlags(Qt.TextSelectableByMouse)
        df.addRow(self.lbl_diag)
        outer.addWidget(dg)

        # Logs
        from .logs_view import LogsView
        self.logs = LogsView()
        outer.addWidget(self.logs)
        self._build_sections(outer.groups)
        self.logs.setMaximumWidth(16777215)       # log lines are long: use the full width
        self._update_swatch()

    # ---- AI casting ----
    def _ai_group(self, s) -> QGroupBox:
        from .. import llm
        from .components import SegmentedControl
        g = QGroupBox("AI casting")
        f = QFormLayout(g)
        self.cb_ai = QCheckBox("Choose voices with AI")
        self.cb_ai.setToolTip("The model reads each character's lines and profile and "
                              "picks the voice that fits, or creates a new one. It works "
                              "when a Ren'Py game's script is known; characters you've "
                              "already heard keep their voice (you get a suggestion "
                              "instead).")
        self.cb_ai.setChecked(s.ai_cast)
        self.cb_ai.toggled.connect(lambda on: self._ai_set("ai_cast", on))
        self.cb_ai.toggled.connect(lambda _on: self._ai_enable())
        f.addRow("", self.cb_ai)
        self.seg_ai = SegmentedControl([("online", "Online (Gemini)"),
                                        ("ollama", "Local (Ollama)")], s.ai_provider,
                                       icons={"online": "globe", "ollama": "monitor"})
        self.seg_ai.setToolTip("Online: Google Gemini (free key) or any OpenAI-compatible "
                               "service. Local: Ollama on this PC, nothing leaves it.")
        self.seg_ai.changed.connect(self._ai_provider)
        f.addRow("Provider:", self.seg_ai)

        self.ai_stack = QStackedWidget()
        self.ai_stack.setMinimumWidth(380)
        on = QWidget()
        on.setObjectName("transparent")
        of = QFormLayout(on)
        of.setContentsMargins(0, 0, 0, 0)
        self.ed_ai_url = QLineEdit(s.ai_online_url)
        self.ed_ai_url.setPlaceholderText(llm.GEMINI_URL)
        self.ed_ai_url.setToolTip("Gemini's OpenAI-compatible address (OpenRouter or Groq "
                                  "work too)")
        self.ed_ai_url.editingFinished.connect(
            lambda: self._ai_set("ai_online_url", self.ed_ai_url.text().strip()
                                 or llm.GEMINI_URL))
        # a long address shows its start ("https://generativel…"), the whole in a tooltip
        self.ed_ai_url.setCursorPosition(0)
        self.ed_ai_url.editingFinished.connect(lambda: self.ed_ai_url.setCursorPosition(0))
        self.ed_ai_url.textChanged.connect(
            lambda t: self.ed_ai_url.setToolTip(t or llm.GEMINI_URL))
        self.ed_ai_url.setToolTip(s.ai_online_url or llm.GEMINI_URL)
        of.addRow("Address", self.ed_ai_url)
        self.cb_ai_model = QComboBox()
        self.cb_ai_model.setEditable(True)
        self.cb_ai_model.addItems([s.ai_online_model] + [m for m in (
            "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite",
            "gemini-flash-latest") if m != s.ai_online_model])
        self.cb_ai_model.setCurrentText(s.ai_online_model)
        self.cb_ai_model.setToolTip("The model name. If one is busy or retired, pick another")
        self.cb_ai_model.lineEdit().editingFinished.connect(
            lambda: self._ai_set("ai_online_model", self.cb_ai_model.currentText().strip()
                                 or llm.GEMINI_MODEL))
        self.cb_ai_model.activated.connect(
            lambda _=0: self._ai_set("ai_online_model", self.cb_ai_model.currentText()))
        of.addRow("Model", self.cb_ai_model)
        self.ed_ai_key = QLineEdit(s.ai_online_key)
        self.ed_ai_key.setEchoMode(QLineEdit.Password)
        self.ed_ai_key.setPlaceholderText("Using the key in .env (type to replace it)"
                                          if llm.env_key() else
                                          "paste your free Gemini API key")
        self.ed_ai_key.setToolTip("Stored on this PC in plain text (settings.json). Empty: "
                                  "GEMINI_API_KEY from the environment or the .env file "
                                  "next to VN Reader is used.")
        self.ed_ai_key.editingFinished.connect(
            lambda: self._ai_set("ai_online_key", self.ed_ai_key.text().strip()))
        of.addRow("API key", self.ed_ai_key)
        self.ai_stack.addWidget(on)
        ol = QWidget()
        ol.setObjectName("transparent")
        olf = QFormLayout(ol)
        olf.setContentsMargins(0, 0, 0, 0)
        self.ed_ollama_url = QLineEdit(s.ai_ollama_url)
        self.ed_ollama_url.setPlaceholderText(llm.OLLAMA_URL)
        self.ed_ollama_url.editingFinished.connect(
            lambda: self._ai_set("ai_ollama_url", self.ed_ollama_url.text().strip()
                                 or llm.OLLAMA_URL))
        olf.addRow("Address", self.ed_ollama_url)
        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        self.cb_ollama_model = QComboBox()
        self.cb_ollama_model.setEditable(True)
        self.cb_ollama_model.addItem(s.ai_ollama_model)
        self.cb_ollama_model.setToolTip("Any model you've pulled. qwen3:4b fits next to the "
                                        "voices on an 8 GB graphics card")
        self.cb_ollama_model.lineEdit().editingFinished.connect(
            lambda: self._ai_set("ai_ollama_model", self.cb_ollama_model.currentText().strip()
                                 or llm.OLLAMA_MODEL))
        self.cb_ollama_model.activated.connect(
            lambda _=0: self._ai_set("ai_ollama_model", self.cb_ollama_model.currentText()))
        mrow.addWidget(self.cb_ollama_model, 1)
        b_ref = QPushButton("Refresh")
        b_ref.setToolTip("List the models installed in Ollama")
        b_ref.clicked.connect(lambda: self._ai_refresh_models())
        mrow.addWidget(b_ref)
        olf.addRow("Model", mrow)
        self.ai_stack.addWidget(ol)
        self.ai_stack.setCurrentIndex(1 if s.ai_provider == "ollama" else 0)
        # (its own description: else the row borrows the Ollama model's tooltip, "Any
        # model you've pulled", even while Online is chosen)
        self.ai_stack.setToolTip("Where the model is and which one answers.")
        f.addRow("Connection:", self.ai_stack)

        self.cb_ai_fallback = QCheckBox("If the online service fails, use Ollama")
        self.cb_ai_fallback.setToolTip("A refused key, a busy service, a blocked reply or no "
                                       "internet: the same request goes to Ollama on this PC")
        self.cb_ai_fallback.setChecked(s.ai_fallback_ollama)
        self.cb_ai_fallback.toggled.connect(lambda on: self._ai_set("ai_fallback_ollama", on))
        f.addRow("", self.cb_ai_fallback)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.b_ai_test = QPushButton("Test connection")
        self.b_ai_test.setToolTip("Send one tiny request to the chosen provider")
        self.b_ai_test.clicked.connect(self._ai_test)
        brow.addWidget(self.b_ai_test)
        b_recast = QPushButton("Re-cast this game with AI")
        self.b_ai_recast = b_recast
        b_recast.setToolTip("Ask again for every character of the open game (ignores the "
                            "saved answers). Characters already heard get suggestions only.")
        b_recast.clicked.connect(self.ai_recast.emit)
        brow.addWidget(b_recast)
        brow.addStretch(1)
        f.addRow("Check:", brow)
        self.lbl_ai = QLabel("")
        self.lbl_ai.setWordWrap(True)
        self.lbl_ai.hide()                    # (no empty gap until a test has a result)
        f.addRow(self.lbl_ai)
        note = QLabel("Privacy. Online: sample lines and profiles of the game's characters are sent "
                      "to the service you choose (explicit lines are left out). Ollama runs "
                      "on this PC: nothing leaves it, and the model unloads 30 s after "
                      "casting so the voices keep the graphics card.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        self._ai_result.connect(self._ai_show)
        self._ai_models.connect(self._ai_fill_models)
        self._ai_enable()
        return g

    def _ai_set(self, name: str, value):
        if getattr(self.cfg.settings, name) == value:
            return
        setattr(self.cfg.settings, name, value)
        self.cfg.save()
        self._ai_enable()
        self.ai_changed.emit()

    def _ai_enable(self):
        """While AI casting is off its settings are greyed (they do nothing); Test
        connection still works, to try a key before turning it on."""
        on = bool(self.cfg.settings.ai_cast)
        for w in (self.seg_ai, self.ai_stack, getattr(self, "b_ai_recast", None)):
            if w is not None:
                w.setEnabled(on)
        if hasattr(self, "b_ai_recast"):
            base = self.b_ai_recast.toolTip().split("\n")[0]
            self.b_ai_recast.setToolTip(
                base + ("" if on else "\nTurn on “Choose voices with AI” first."))
        self.cb_ai_fallback.setEnabled(on and self.cfg.settings.ai_provider != "ollama")

    def _ai_provider(self, key: str):
        self.ai_stack.setCurrentIndex(1 if key == "ollama" else 0)
        self._ai_set("ai_provider", key)
        self.lbl_ai.setText("")
        if key == "ollama":
            self._ai_refresh_models(quiet=True)

    def _ai_refresh_models(self, quiet: bool = False):
        import threading
        from .. import llm
        url = self.cfg.settings.ai_ollama_url or llm.OLLAMA_URL

        def work():
            try:
                models = llm.ollama_models(url)
            except llm.LlmError as e:
                if not quiet:
                    self._safe_emit(self._ai_result, f"{e}. Start Ollama, then try again.",
                                    False)
                return
            self._safe_emit(self._ai_models, "ollama", models)
        threading.Thread(target=work, name="ai-models", daemon=True).start()

    def _ai_fill_models(self, provider: str, models: list):
        cb = self.cb_ollama_model
        cur = cb.currentText()
        cb.blockSignals(True)
        cb.clear()
        cb.addItems(list(dict.fromkeys(([cur] if cur else []) + list(models))))
        cb.setCurrentText(cur)
        cb.blockSignals(False)
        if not models:
            self.lbl_ai.setText("Ollama has no models yet. Run: ollama pull qwen3:4b")
            self.lbl_ai.show()

    def _ai_test(self):
        import threading
        from .. import llm
        s = self.cfg.settings
        online, ollama = llm.providers(s)
        p = ollama if s.ai_provider == "ollama" else online
        self.b_ai_test.setEnabled(False)
        self.lbl_ai.setText(f"Asking {p.label}…")
        self.lbl_ai.show()

        def work():
            try:
                msg, ok = llm.test(p), True
            except llm.LlmError as e:
                hint = {"not_running": "Start Ollama (it runs in the tray), then try again.",
                        "no_key": "Paste a Gemini API key above, or put GEMINI_API_KEY in "
                                  "the .env file.",
                        "auth": "Check the API key.",
                        "server": "The service is busy: try again in a minute, or pick "
                                  "another model.",
                        "rate_limit": "Free-tier limit reached: wait a minute."}.get(e.kind,
                                                                                     "")
                msg, ok = f"{p.label}: {e}" + (f". {hint}" if hint else ""), False
            self._safe_emit(self._ai_result, msg, ok)
        threading.Thread(target=work, name="ai-test", daemon=True).start()

    @staticmethod
    def _safe_emit(sig, *args):
        try:
            sig.emit(*args)
        except RuntimeError:                 # the window closed meanwhile
            pass

    def _ai_show(self, msg: str, ok: bool):
        self.b_ai_test.setEnabled(True)
        self.lbl_ai.setTextFormat(Qt.RichText)
        import html as _h
        self.lbl_ai.setText(theme.img_tag("check" if ok else "x", "OK" if ok else "DANGER")
                            + "&nbsp; " + _h.escape(msg))
        self.lbl_ai.setVisible(bool(msg))

    # ---- OCR ----
    def _update_swatch(self):
        c = self.cfg.settings.text_color
        learned = getattr(self, "_learned", None)
        if self.cfg.settings.ocr_mode == "learn" and learned:
            c = learned
        self.swatch.setObjectName("swatch")
        self.swatch.setProperty("empty", not c)
        if c:
            # The game's text colour itself (data, not a theme colour).
            self.swatch.setStyleSheet(f"QLabel#swatch {{ background: {QColor(*c).name()}; }}")
            src = "learned from this game's lines" if c is learned else "picked by you"
            self.swatch.setToolTip(f"RGB {list(c)} ({src})")
        else:
            self.swatch.setStyleSheet("")
            self.swatch.setToolTip("not set yet: with 'Auto + learned text colour' it's "
                                   "learned after a few lines")
        if hasattr(self, "lbl_learned"):              # never an unexplained empty box
            self.lbl_learned.setText("(learned)" if c is not None and c is learned else
                                     "" if c else "Auto: learned after a few lines")

    def show_learned_colour(self, rgb):
        self._learned = rgb
        self._update_swatch()

    def _gpu_changed(self, on: bool):
        self.cfg.settings.ocr_gpu = on
        self.cfg.save()
        self.ocr_options_changed.emit()

    def _mode_changed(self):
        mode = self.cb_mode.currentData()
        self.cfg.settings.ocr_mode = mode
        self.cfg.save()
        if mode == "color" and not self.cfg.settings.text_color:
            self.on_status("Pick the text colour so this mode can work")
        self.ocr_options_changed.emit()
        self._update_swatch()

    def _tol_changed(self, v: int):
        self.lbl_tol.setText(str(v))
        self.cfg.settings.color_tolerance = v
        self.cfg.save()
        self.ocr_options_changed.emit()

    def _pick_color(self):
        img = self.grab_text()
        if img is None:
            self.on_status("Draw the text area first (and make sure the game is visible)")
            return
        d = ColorPickDialog(img, self)
        if d.exec() and d.color:
            self.cfg.settings.text_color = d.color
            self.cfg.settings.ocr_mode = "color"
            self.cb_mode.setCurrentIndex(self.cb_mode.findData("color"))
            self.cfg.save()
            self._update_swatch()
            self.ocr_options_changed.emit()

    def _test_ocr(self):
        img = self.grab_text()
        if img is None:
            self.on_status("Draw the text area first (and make sure the game is visible)")
            return
        try:
            processed, text = self.run_ocr(img)
        except Exception as e:
            self.on_status(f"OCR failed: {e}")
            return
        OcrTestDialog(img, processed, text, self).exec()

    # ---- hotkeys ----
    def _save_hotkeys(self):
        self.cfg.settings.hotkeys = {a: e.keySequence().toString() for a, e in
                                     self.hk_edits.items()}
        self.cfg.save()
        self._check_hotkeys()
        self.hotkeys_changed.emit()

    def set_hotkey_problems(self, errors: list[str]):
        """Hotkeys Windows refused ('toggle: 'F9' is already used by another app'): the
        row says so, so it can be changed right there."""
        self._hk_taken = {}
        for e in errors or []:
            action, _, msg = e.partition(": ")
            if action in self.hk_edits:            # (shown only while that key is set)
                self._hk_taken[action] = (self.hk_edits[action].keySequence().toString(),
                                          "Used by another app" if "another app" in msg
                                          else "Can't be a hotkey")
        self._check_hotkeys()

    def _check_hotkeys(self) -> dict[str, str]:
        """Each row's warning: the same key twice (both rows say so), a key another app
        already has, or a key games use themselves (a softer note). {action: warning}."""
        keys = {a: e.keySequence().toString() for a, e in self.hk_edits.items()}
        out = {}
        for a, k in keys.items():
            same = [HOTKEY_LABELS[b].lower() for b, kb in keys.items() if b != a and k and kb == k]
            got = self._hk_taken.get(a)
            taken = got[1] if got and k and got[0] == k else ""
            game = bool(k) and k in GAME_KEYS
            out[a] = (f"Also {same[0]}" if same else taken or
                      ("Games use this key" if game else ""))
            bad = bool(same or taken)
            w = self.hk_warn.get(a)
            if w is not None:
                w.setText(out[a])
                w.setVisible(bool(out[a]))
                w.setToolTip(f"{k} is used for {' and '.join(same)} too: one of them won't "
                             "work" if same else
                             f"Windows won't give {k} to VN Reader: another program has it. "
                             "Pick another key." if taken else
                             f"Most games use {k} themselves (advance, skip, menu…): as a "
                             "hotkey it stops working in the game." if game else "")
                w.setProperty("tone", "danger" if bad else "")     # red: it won't work
                w.style().unpolish(w)
                w.style().polish(w)
            ed = self.hk_edits[a]
            ed.setProperty("invalid", bad)
            ed.style().unpolish(ed)
            ed.style().polish(ed)
        return out

    def _reset_hotkeys(self):
        for a, e in self.hk_edits.items():
            e.setKeySequence(DEFAULT_HOTKEYS[a])
        self._save_hotkeys()

    # ---- appearance ----
    def _mark_accent(self, value: str):
        for v, b in self.accent_btns.items():
            b.setChecked(v == (value or ""))

    def _accent(self, value: str):
        self._mark_accent(value)
        self._appearance("accent_color", value)

    def _appearance(self, name: str, value):
        setattr(self.cfg.settings, name, value)
        self.cfg.save()
        self.appearance_changed.emit()

    # ---- misc ----
    def _vs_changed(self):
        self.cfg.settings.voicestudio_url = self.ed_url.text().strip() or "http://127.0.0.1:3900"
        self.cfg.settings.voicestudio_api_key = self.ed_key.text().strip()
        if hasattr(self, "ed_model"):
            self.cfg.settings.vs_model = self.ed_model.text().strip() or "tts-1"
        self.cfg.save()
        self.voicestudio_changed.emit()

    def _browse_vs_exe(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Find VoiceStudio", self.ed_vs_exe.text()
                                              or self.ed_vs_exe.placeholderText(),
                                              "Programs (*.exe)")
        if path:
            self.ed_vs_exe.setText(path)
            self._value("vs_exe", path)

    def _narr(self, on: bool):
        self.cfg.settings.read_narrator = on
        self.cfg.save()

    def _away(self, on: bool):
        self.cfg.settings.pause_when_away = on
        self.cfg.save()

    def _adv_key(self):
        self.cfg.settings.advance_key = self.cb_adv_key.currentData()
        self.cfg.save()

    def _adv_delay(self, v: int):
        self.cfg.settings.advance_delay = v / 10
        self.lbl_delay.setText(f"{v / 10:.1f} s")
        self.cfg.save()

    # ---- data & performance (the window sets these hooks)
    flush_data = staticmethod(lambda: None)            # write play history now
    cache_info = staticmethod(lambda: (0, 0))          # (bytes, entries) in the cache
    cache_clear = staticmethod(lambda: None)
    cache_budget = staticmethod(lambda mb: None)
    disk_cache_limit = staticmethod(lambda mb: None)
    disk_cache_info = staticmethod(lambda: (0, 0))     # (bytes, takes) saved on disk
    disk_cache_clear = staticmethod(lambda: None)
    diagnostics = staticmethod(lambda: "")
    save_report = staticmethod(lambda path: None)      # writes the report in the background
    restart = staticmethod(lambda: None)

    def refresh_cache_label(self):
        used, n = self.cache_info()
        self.lbl_cache.setText(f"{used / 1e6:.1f} MB used, {n} clip{'s' if n != 1 else ''}")

    def _cache_mb(self, v: int):
        self.cfg.settings.audio_cache_mb = int(v)
        self.cfg.save_soon()
        self.cache_budget(int(v))
        self.refresh_cache_label()

    def _cache_clear(self):
        self.cache_clear()
        self.refresh_cache_label()

    def refresh_disk_label(self):
        used, n = self.disk_cache_info()
        self.lbl_disk.setText(f"{used / 1e6:.0f} MB used, {n} take{'s' if n != 1 else ''}")

    def _disk_mb(self, v: int):
        self.cfg.settings.disk_cache_mb = int(v)
        self.cfg.save_soon()
        self.disk_cache_limit(int(v))
        self.refresh_disk_label()

    def _disk_clear(self):
        self.disk_cache_clear()
        self.refresh_disk_label()

    def _diagnose(self):
        self.lbl_diag.setText(self.diagnostics() or "Nothing to report")

    def _save_report(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save a troubleshooting report",
            time.strftime("vn-reader-report-%Y%m%d-%H%M.txt"), "Text file (*.txt)")
        if path:
            self.save_report(path)

    def _backup(self):
        from pathlib import Path

        from .. import backup
        path, _ = QFileDialog.getSaveFileName(
            self, "Back up VN Reader", time.strftime("vn-reader-backup-%Y%m%d.zip"),
            "VN Reader backup (*.zip)")
        if not path:
            return
        self.flush_data()
        self.cfg.save()
        saved = backup.backup(Path(self.cfg.path).parent, Path(path))
        self.on_status(f"Backed up {', '.join(saved)} to {path}")

    def _show_extra_backup(self):
        d = (self.cfg.settings.extra_backup_dir or "").strip()
        self.lbl_extra_backup.setText(d or "Off (backups stay on this drive only)")
        self.lbl_extra_backup.setToolTip(d)
        self.bt_extra_off.setVisible(bool(d))

    def _choose_extra_backup(self):
        d = QFileDialog.getExistingDirectory(
            self, "Folder for the daily backup (best on another drive)",
            self.cfg.settings.extra_backup_dir or "")
        if d:
            self._set_extra_backup(os.path.normpath(d))

    def _set_extra_backup(self, d: str):
        self.cfg.settings.extra_backup_dir = d
        self.cfg.save()
        self._show_extra_backup()
        if d:
            self.on_status(f"A backup will be saved to {d} every day")

    def _vndb_toggled(self, on: bool):
        self.cfg.settings.vndb_covers = bool(on)
        self.cfg.save()

    def _restore(self):
        from pathlib import Path

        from .. import backup
        from .components import confirm_destructive
        path, _ = QFileDialog.getOpenFileName(self, "Restore a VN Reader backup", "",
                                              "VN Reader backup (*.zip)")
        if not path or not confirm_destructive(
                self, "Restore this backup?", "Your games, cast, voices and rules are "
                "replaced by the backup's (the current ones are kept as a copy next to "
                "them). VN Reader restarts.", ok="Restore and restart"):
            return
        try:
            backup.restore(Path(path), Path(self.cfg.path).parent)
        except (OSError, ValueError) as e:
            self.on_status(f"Couldn't restore: {e}")
            return
        self.cfg.save = lambda *a, **k: None          # don't overwrite what came back
        self.cfg.save_soon = lambda *a, **k: None
        self.restart()

    # ---- search
    @staticmethod
    def _row_words(r: QWidget) -> str:
        """Everything a setting row can be found by: labels, names, tooltips and the
        options of its drop-downs ("quality" finds the Speed / quality row, "balanced"
        too)."""
        from PySide6.QtWidgets import QComboBox
        parts = [lab.text() for lab in r.findChildren(QLabel)]
        for c in r.findChildren(QWidget):
            parts += [c.accessibleName(), c.toolTip()]
            if isinstance(c, QComboBox):
                parts += [c.itemText(k) for k in range(c.count())]
            elif hasattr(c, "text") and callable(c.text) and not isinstance(c, QLabel):
                try:
                    parts.append(c.text())
                except TypeError:
                    pass
        return " ".join(p for p in parts if p)

    def search(self, query: str) -> int:
        """Show only the settings that match, in every section at once: the nav shows
        how many rows match in each section, sections without one are hidden, and the
        best-matching section opens. Matching is the command palette's (every word must
        appear; a word start in the row's own label ranks first). Returns the rows
        shown; an empty query shows everything."""
        from .command_palette import Command, score
        q = query.strip()
        best = (None, -1)
        total = 0
        for i in range(self.stack.count()):
            page = self.stack.widget(i)
            rows = page.findChildren(QWidget, "settingRow")
            title = SECTIONS[i][0] if i < len(SECTIONS) else "About"
            hits, top = 0, -1
            for r in rows:
                head = " ".join(lab.text() for lab in r.findChildren(QLabel)[:1])
                sc = score(Command(head, title, lambda: None, words=self._row_words(r)), q)
                r.setVisible(sc is not None)
                if sc is not None:
                    hits += 1
                    top = max(top, sc)
            named = bool(q) and score(Command(title, "", lambda: None), q) is not None
            if named and not hits:                  # "voice": the whole Voice section
                for r in rows:
                    r.setVisible(True)
            match = not q or hits or named
            self._nav[i].setVisible(bool(match))
            self._nav[i].setText(f"{title}   {hits}" if q and hits else title)
            if q and match and (top if hits else 0) > best[1]:
                best = (i, top if hits else 0)
            total += hits
        for more in [getattr(self, "voice_more", None)] + getattr(self, "_folds", []):
            if more is not None and q and any(
                    r.isVisibleTo(more.body)
                    for r in more.body.findChildren(QWidget, "settingRow")):
                more.set_open(True)
        if hasattr(self, "lbl_no_match"):
            self.lbl_no_match.setVisible(bool(q) and best[0] is None)
        if best[0] is not None:
            self.show_section(best[0])
        return total

    def _subtitles_toggled(self, on: bool):
        self.cfg.settings.show_subtitles = on
        self.cfg.save()
        self.subtitles_changed.emit()

    def set_subtitles_checked(self, on: bool):
        self.cb_subtitles.blockSignals(True)
        self.cb_subtitles.setChecked(on)
        self.cb_subtitles.blockSignals(False)

    def _subtitle_opacity(self, v: int):
        self.cfg.settings.subtitle_opacity = v / 100
        self.cfg.save_soon()
        self.subtitles_changed.emit()

    def _skip_ms(self, v: int):
        self.cfg.settings.skip_threshold_ms = int(v)
        self.cfg.save_soon()

    def _quiet_skip(self, on: bool):
        self.cfg.settings.quiet_skip = on
        self.cfg.save()

    def _new_char_popup(self, on: bool):
        self.cfg.settings.new_character_popup = on
        self.cfg.save()

    def _float_capture(self, on: bool):
        self.cfg.settings.float_in_capture = on
        self.cfg.save()
        self.chat_head_changed.emit()

    def _auto_portrait(self, on: bool):
        self.cfg.settings.auto_portrait = on
        self.cfg.save()

    def _names(self, on: bool):
        self.cfg.settings.read_names = on
        self.cfg.save()
        self.names_changed.emit(on)

    def _expr(self, on: bool):
        self.cfg.settings.expressive = on
        self.cfg.save()
        for cb in (self.cb_moodv, self.cb_vocal, self.cb_strength):
            cb.setEnabled(on and self.cfg.settings.emotion)

    def set_emotion(self, on: bool):
        """Voice > Emotion (also the command palette's "Toggle emotion")."""
        if self.cfg.settings.emotion != on:
            self.cfg.settings.emotion = on
            self.cfg.save()
        self.cb_emotion.blockSignals(True)
        self.cb_emotion.setCurrentIndex(0 if on else 1)
        self.cb_emotion.blockSignals(False)
        if hasattr(self, "sw_emotion"):
            self.sw_emotion.blockSignals(True)
            self.sw_emotion.setChecked(on)
            self.sw_emotion.blockSignals(False)
        self.cb_expr.setEnabled(on)
        for cb in (self.cb_moodv, self.cb_vocal, self.cb_strength):
            cb.setEnabled(on and self.cfg.settings.expressive)
        self.emotion_changed.emit(on)

    def _value(self, name: str, value):
        setattr(self.cfg.settings, name, value)
        self.cfg.save()

    def _flag(self, name: str, on: bool):
        setattr(self.cfg.settings, name, on)
        self.cfg.save()

    def _accent_all(self):
        self.cfg.settings.accent_override = self.cb_accent_all.currentData() or ""
        self.cfg.save()
        self.accent_changed.emit()

    def _ignore_changed(self):
        words = [w.strip() for w in self.ed_ignore.toPlainText().replace("\n", ",").split(",")]
        self.cfg.settings.ignore_words = [w for w in words if w]
        self.cfg.save()
        self.ocr_options_changed.emit()

    def _autocorrect(self, on: bool):
        self.cfg.settings.ocr_autocorrect = on
        self.cfg.save()

    def _quality(self):
        self.cfg.settings.vs_quality = self.cb_quality.currentData()
        self.cfg.save()
        self.voicestudio_changed.emit()

    def _build_sections(self, groups):
        from .components import label
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        nav_box = QWidget()
        nav_box.setObjectName("navPane")
        nav_box.setAttribute(Qt.WA_StyledBackground, True)
        nav_box.setFixedWidth(220)
        nl = QVBoxLayout(nav_box)
        nl.setContentsMargins(10, 14, 10, 10)
        nl.setSpacing(2)
        head = label("Settings", "navTitle")
        head.setContentsMargins(10, 2, 0, 8)
        nl.addWidget(head)
        self.stack = QStackedWidget()
        self._nav: list[QPushButton] = []
        from .components import SearchField, label
        self.ed_search = SearchField("Search settings")
        self.ed_search.setAccessibleName("Search settings")
        self.ed_search.textChanged.connect(self.search)
        self.ed_search.setToolTip("Find a setting in every section: words from its name, "
                                  "its options or its description")
        nl.addWidget(self.ed_search)
        self.lbl_no_match = label("No setting matches. Try fewer or other words.",
                                  "footnote", wrap=True)
        self.lbl_no_match.hide()
        nl.addWidget(self.lbl_no_match)
        nl.addSpacing(6)
        groups = list(groups)                       # built with Hotkeys 4th; shown after
        groups.insert(6, groups.pop(3))             # Auto-advance, as on the design board
        self._folds = []                            # "More" folds (search opens them)
        items = list(zip(SECTIONS, groups)) + [(("About", "info", ""), None)]
        for i, ((title, icon, desc), grp) in enumerate(items):
            b = QPushButton(title.replace("&", "&&"))
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_section(i))
            nl.addWidget(b)
            self._nav.append(b)
            page = QWidget()
            page.setObjectName("page")
            pl = QVBoxLayout(page)
            pl.setContentsMargins(32, 26, 32, 26)
            pl.setSpacing(6)
            pl.addWidget(label(title, "pageTitle"))
            if desc:                                  # (every page has its line, Voice too)
                pl.addWidget(label(desc, "muted", wrap=True))
            pl.addSpacing(12)
            if grp is not None:
                if title == "Voice":
                    self.vs_card = VsStatusCard(self.start_vs_requested.emit)
                    sw, cb = self.vs_card.sw_auto, self.cb_autostart      # one setting
                    sw.setChecked(cb.isChecked())
                    sw.toggled.connect(cb.setChecked)
                    cb.toggled.connect(lambda on, sw=sw: sw.isChecked() != on and
                                       sw.setChecked(on))
                    self.vs_card.b_change.clicked.connect(
                        lambda: (self.ed_url.setFocus(), self.ed_url.selectAll()))
                    self.vs_card.setMaximumWidth(720)
                    pl.addWidget(self.vs_card)
                    pl.addSpacing(8)
                    pl.addWidget(self._quality_card())
                    pl.addSpacing(8)
                    pl.addWidget(self._switch_card())
                    pl.addSpacing(8)
                    pl.addWidget(self._test_card())
                    pl.addSpacing(14)
                grp.setTitle("")
                grp.setMaximumWidth(720)
                grp.setObjectName("settingsGroup")    # a card of rows
                if title in CARD_LAYOUT:              # grouped cards + a "More" fold
                    grp.breaks, grp.more = CARD_LAYOUT[title]
                if title not in ("Voice", "Logs"):
                    grp.split = True
                    grp.setObjectName("transparent")
                    grp.setFlat(True)
                if grp is not getattr(self, "logs", None):
                    _rows_from(grp)
                    if getattr(grp, "more_fold", None) is not None:
                        self._folds.append(grp.more_fold)
                if title == "Voice":                 # the rest, folded under the cards
                    from .components import CollapsibleSection
                    self.voice_more = CollapsibleSection("More voice settings", grp,
                                                         open_=False)
                    self.voice_more.setMaximumWidth(720)
                    pl.addWidget(self.voice_more)
                else:
                    pl.addWidget(grp)
            else:
                self._about(pl)
            pl.addStretch(1)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            sc.setWidget(page)
            self.stack.addWidget(sc)
        nl.addStretch(1)
        root.addWidget(nav_box)
        root.addWidget(self.stack, 1)
        self.show_section(0)

    def _quality_card(self) -> QFrame:
        """Voice: Quality, three cards with the time a sentence takes."""
        c = QFrame()
        c.setObjectName("settingsGroup")
        c.setMaximumWidth(720)
        outer = QVBoxLayout(c)
        outer.setContentsMargins(0, 0, 0, 0)
        row = QWidget()
        row.setObjectName("settingRow")            # (found by search: "quality", "balanced")
        v = QVBoxLayout(row)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("QUALITY", "statLabel"))      # like every card's heading
        top.addStretch(1)
        top.addWidget(label("Lines prepared ahead play instantly at any quality", "footnote"))
        v.addLayout(top)
        for b in self.quality_cards.cards.values():
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        v.addWidget(self.quality_cards)
        outer.addWidget(row)
        return c

    def _switch_card(self) -> QFrame:
        """Voice: the four everyday switches, a short name and a line under it."""
        from .components import toggle_switch
        self.sw_emotion = toggle_switch("", self.cfg.settings.emotion,
                                        slot=lambda on: self.set_emotion(on))
        rows = [("Prepare ahead", "Make the next lines and the main cast's voices while "
                 "you read", self.cb_ahead),
                ("Emotion", "Whisper, happy, sad and the rest, from the line's wording",
                 self.sw_emotion),
                ("Read the narrator", "Lines without a speaker", self.cb_narr),
                ("Speak names", "Say \u201cMila.\u201d before her line", self.cb_names)]
        c = QFrame()
        c.setObjectName("settingsGroup")
        c.setMaximumWidth(720)
        lay = QVBoxLayout(c)
        lay.setContentsMargins(16, 4, 16, 4)
        lay.setSpacing(0)
        for i, (title, sub, sw) in enumerate(rows):
            if i:
                line = QFrame()
                line.setObjectName("hline")
                lay.addWidget(line)
            sw.setText("")
            sw.setAccessibleName(title)
            lay.addWidget(_setting_row(title, sub, sw))
        return c

    def _test_card(self) -> QFrame:
        """Voice: hear a test line with these settings."""
        c = QFrame()
        c.setObjectName("testCard")
        c.setMaximumWidth(720)
        h = QHBoxLayout(c)
        h.setContentsMargins(16, 12, 20, 12)
        h.setSpacing(12)
        b = icon_button("play", "Hear a test line", lambda: self.test_line_requested.emit(),
                        size=16)
        b.setObjectName("roundLight")
        b.setIcon(theme.icon("play", "BG", 16))
        b.setFixedSize(40, 40)
        h.addWidget(b)
        self.lbl_test = QLabel()
        self.lbl_test.setObjectName("rowTitle")
        self.set_test_example("", "", "")
        h.addWidget(self.lbl_test, 1)
        # (no green "saved" here: every setting is saved at once, and it read as a
        # status of the test line)
        return c

    def set_test_example(self, name: str, colour: str, mood: str):
        """Who the test line is spoken as (the last speaker, in their colour)."""
        text = "Hear a test line with these settings"
        if name:
            text += f": <span style='color:{colour or theme.ACCENT}'>{name}</span>"
            if mood:
                text += f", {mood}"
        self.lbl_test.setText(text)

    def set_vs_status(self, text: str, role: str, detail: str, offline: bool):
        """The Voice page's status card (the window's VoiceStudio light, in words)."""
        if hasattr(self, "vs_card"):
            self.vs_card.set(text, role, detail, offline)

    def show_section(self, i: int):
        self.stack.setCurrentIndex(i)
        for k, b in enumerate(self._nav):
            b.setChecked(k == i)

    def _about(self, lay):
        from .components import label, section
        try:
            from importlib.metadata import version
            qt = version("PySide6")
        except Exception:
            qt = ""
        lay.addWidget(label("VN Reader reads visual novel dialogue off your screen and speaks "
                            "every character with their own voice.", "muted", wrap=True))
        lay.addSpacing(12)
        lay.addWidget(section("Open source"))
        for name, lic in (("Inter, Rasmus Andersson", "SIL Open Font License 1.1"),
                          ("Lucide icons", "ISC License"),
                          ("PaddleOCR models via RapidOCR", "Apache License 2.0"),
                          ("ONNX Runtime (DirectML)", "MIT License"),
                          (f"Qt for Python {qt}".strip(), "LGPL v3"),
                          ("VoiceStudio (separate app)", "its own license")):
            row = QHBoxLayout()
            row.addWidget(label(name))
            row.addStretch(1)
            row.addWidget(label(lic, "footnote"))
            lay.addLayout(row)

    def _tray_toggled(self, on: bool):
        self.cfg.settings.close_to_tray = on
        self.cfg.save()
        self.tray_changed.emit()

    def _show_tray_toggled(self, on: bool):
        self.cfg.settings.show_tray = on
        self.cfg.save()
        self.cb_tray.setEnabled(on)
        self.tray_changed.emit()

    def _chat_head_toggled(self, on: bool):
        self.cfg.settings.show_chat_head = on
        self.cfg.save()
        self.chat_head_changed.emit()

    def set_chat_head_checked(self, on: bool):
        """Keep the checkbox in step when the bubble is hidden from its own menu / the tray."""
        self.cb_chat_head.blockSignals(True)
        self.cb_chat_head.setChecked(on)
        self.cb_chat_head.blockSignals(False)

    def _engine_changed(self):
        self.cfg.settings.ocr_engine = self.cb_engine.currentData()
        self.cfg.save()
        self.ocr_options_changed.emit()

    def _quick(self, on: bool):
        self.cfg.settings.quick_start = on
        self.cfg.save()

    def _ahead(self, on: bool):
        self.cfg.settings.prepare_ahead = on
        self.cfg.save()
        self.prepare_ahead_changed.emit(on)

    def _save_profiles(self, on: bool):
        self.cfg.settings.save_vs_profiles = on
        self.cfg.save()

    def _name_mode(self):
        self.cfg.settings.name_mode = self.cb_name.currentData()
        self.cfg.save()
