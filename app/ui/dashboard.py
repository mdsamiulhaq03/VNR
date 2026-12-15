"""Read-page pieces: level meter, live-area preview, transcript, cast list, menus, toast."""
from __future__ import annotations

import time
from collections import deque

from PIL import Image
from PySide6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QKeySequence, QAction, QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea,
                               QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..config import NARRATOR
from . import theme
from .components import (Avatar, ElidedLabel, EmptyState, IconLabel, SearchField, fade_in,
                         icon_button, label)
from .settings_view import pil_to_pixmap


# ------------------------------------------------------------------ menus
GROUP_TITLES = {"male": "Male", "female": "Female", "unassigned": "Unassigned",
                "main": "Main characters"}


def character_menu(parent: QWidget, name: str, others: list[str], on_edit=None,
                   on_merge=None, on_delete=None, on_rename=None, on_main_cast=None,
                   in_main_cast: bool = False, group: str = "", on_move=None,
                   current_filter: str = "", on_portrait=None,
                   has_portrait: bool = False) -> QMenu:
    """group: the character's gender group (male / female / unassigned); on_move(name,
    group) moves it. on_main_cast(name) adds to / takes out of Main characters.
    current_filter: the Cast chip shown, for "Remove from <group>" (never a delete).
    on_portrait(name, action): action "grab" or "clear"."""
    m = QMenu(parent)
    if on_edit:
        m.addAction(theme.icon("mic", "TEXT_2", active="ON_ACCENT"), "Edit voice…",
                    lambda: on_edit(name))
    if on_move and group:
        sub = m.addMenu(theme.icon("users", "TEXT_2", active="ON_ACCENT"), "Move to")
        for key in ("male", "female", "unassigned"):
            a = QAction(GROUP_TITLES[key], sub)
            a.setCheckable(True)
            a.setChecked(key == group)
            a.setEnabled(key != group)
            a.triggered.connect(lambda _=False, k=key: on_move(name, k))
            sub.addAction(a)
    if on_main_cast:
        a = m.addAction(theme.icon("star", "TEXT_2", active="ON_ACCENT"),
                        "Remove from Main" if in_main_cast else "Add to Main",
                        lambda: on_main_cast(name))
        a.setToolTip("Main characters' voices (and the moods their lines use) are made "
                     "ahead in quiet time, so their lines never wait")
    # "Remove from <the group on screen>": Male/Female go to Unassigned ("Remove from
    # Main" is above). The character itself stays.
    if on_move and current_filter in ("male", "female") and group == current_filter:
        m.addAction(theme.icon("x", "TEXT_2", active="ON_ACCENT"),
                    f"Remove from {GROUP_TITLES[current_filter]}",
                    lambda: on_move(name, "unassigned"))
    if on_portrait:
        m.addSeparator()
        m.addAction(theme.icon("image-plus", "TEXT_2", active="ON_ACCENT"),
                    "Change portrait…" if has_portrait else "Grab portrait from game…",
                    lambda: on_portrait(name, "grab"))
        if has_portrait:
            m.addAction(theme.icon("eraser", "TEXT_2", active="ON_ACCENT"),
                        "Remove portrait", lambda: on_portrait(name, "clear"))
        m.addSeparator()
    if name != NARRATOR and on_rename:
        m.addAction(theme.icon("pencil", "TEXT_2", active="ON_ACCENT"), "Rename…",
                    lambda: on_rename(name))
    if name != NARRATOR and on_merge:
        sub = m.addMenu(theme.icon("merge", "TEXT_2", active="ON_ACCENT"), "Merge into")
        targets = [o for o in others if o not in (name, NARRATOR)]
        if not targets:
            sub.setEnabled(False)
        for o in targets:
            a = QAction(o, sub)
            a.triggered.connect(lambda _=False, o=o: on_merge(name, o))
            sub.addAction(a)
    if name != NARRATOR and on_delete:
        m.addSeparator()
        m.addAction(theme.icon("trash-2", "DANGER", active="ON_ACCENT"), "Delete character…",
                    lambda: on_delete(name))
    return m


# ------------------------------------------------------------- level meter
class LevelMeter(QWidget):
    """A live waveform of the voice (accent bars around a centre line). Nothing at all
    while it's quiet: no placeholder dots."""

    def __init__(self, bars: int = 22, height: int = 24):
        super().__init__()
        self.setFixedSize(bars * 5, height)
        self.hist = deque([0.0] * bars, maxlen=bars)
        self.setAccessibleName("Voice level")

    def push(self, level: float):
        was = self.speaking()
        self.hist.append(min(1.0, level * 6))
        if was or self.speaking():
            self.update()

    def speaking(self) -> bool:
        return max(self.hist) > 0.02

    def paintEvent(self, _e):
        if not self.speaking():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        h = self.height()
        on, off = QColor(theme.ACCENT), QColor(theme.BORDER_HOVER)
        for i, v in enumerate(self.hist):
            bh = max(2.0, v * h)
            p.setBrush(on if v > 0.02 else off)
            p.drawRoundedRect(QRectF(i * 5, (h - bh) / 2, 2.5, bh), 1.25, 1.25)


# --------------------------------------------------------- now-playing bits
class ProgressEdge(QWidget):
    """A thin progress line (along the bottom edge of the now-playing card)."""

    def __init__(self, height: int = 3, track: bool = False):
        super().__init__()
        self.setFixedHeight(height)
        self._v = 0.0
        self.track = track                 # draw the empty part too (a progress bar)

    def set_value(self, v: float):
        v = max(0.0, min(1.0, float(v)))
        if abs(v - self._v) > 0.002:
            self._v = v
            self.update()

    def value(self) -> float:
        return self._v

    def paintEvent(self, _e):
        if self._v <= 0 and not self.track:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        h = self.height()
        if self.track:
            p.setBrush(QColor(theme.BORDER))
            p.drawRoundedRect(QRectF(0, 0, self.width(), h), h / 2, h / 2)
            if self._v <= 0:
                return
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(0, 0, self.width() * self._v, h), h / 2, h / 2)


class ReadingLabel(QLabel):
    """The line being read: large, 1.6 line-height, a comfortable measure (~70
    characters). text() is the plain line (what was set), whatever is painted."""
    MEASURE = 70

    def __init__(self, text: str = ""):
        super().__init__()
        self.setObjectName("dialogue")
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)
        self._plain = ""
        self.setText(text)

    def setText(self, text: str):                     # noqa: N802
        import html as _h
        rich = text.lstrip().startswith("<span") or "<span " in text
        self._plain = _plain_of(text) if rich else text
        body = text if rich else _h.escape(text)
        QLabel.setText(self, f"<div style='line-height:160%'>{body}</div>")

    def text(self) -> str:                            # noqa: D401
        return self._plain

    def measure(self) -> int:
        """Max width for ~70 characters of the reading font."""
        return int(self.fontMetrics().averageCharWidth() * self.MEASURE * 1.05)


def _plain_of(html_text: str) -> str:
    import html as _h
    import re
    return _h.unescape(re.sub(r"<[^>]+>", "", html_text))


def sentence_html(parts: list[str], current: int) -> str:
    """The line with the sentence being spoken in full colour, the others dimmed."""
    import html
    out = []
    for j, s in enumerate(parts):
        col = theme.TEXT if j == current else theme.TEXT_3
        out.append(f"<span style='color:{col}'>{html.escape(s)}</span>")
    return " ".join(out)


def match_sentence(spoken: str, parts: list[str]) -> int:
    """Which shown sentence a spoken sentence is (the spoken text has stage directions
    removed and may start with the name), by shared words. -1 = none."""
    import re
    words = lambda s: set(re.findall(r"\w+", s.lower()))       # noqa: E731
    w = words(spoken)
    if not w:
        return -1
    best, score = -1, 0.0
    for j, s in enumerate(parts):
        ws = words(s)
        if not ws:
            continue
        sc = len(w & ws) / max(1, len(w))
        if sc > score:
            best, score = j, sc
    return best if score >= 0.5 else -1


# ------------------------------------------------------------ live preview
class AreaPreview(QLabel):
    """Thumbnail of the reading area: name line / name area outlined in the name colour,
    dialogue lines in the dialogue colour."""

    def __init__(self):
        super().__init__("Start reading to see the live area")
        self.setObjectName("areaPreview")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(200, 100)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._img: Image.Image | None = None
        self._boxes: list = []
        self._name_on_top = False
        self.idle = False                  # reading is off: the last frame, dimmed

    def set_idle(self, idle: bool):
        """Reading stopped: keep the last frame, dimmed, instead of a blank box."""
        if idle == self.idle:
            return
        self.idle = idle
        self.setToolTip("The last captured frame. Start reading to see it live."
                        if idle else "")
        self._render()

    def set_frame(self, img: Image.Image, boxes: list | None = None,
                  name_img: Image.Image | None = None):
        """name_img: the separate name area (shown above the dialogue)."""
        self._name_box = None
        self._name_area = name_img is not None
        if name_img is not None:
            gap = 6
            combo = Image.new("RGB", (max(img.width, name_img.width),
                                      name_img.height + gap + img.height), (0, 0, 0))
            combo.paste(name_img.convert("RGB"), (0, 0))
            combo.paste(img.convert("RGB"), (0, name_img.height + gap))
            self._name_box = (name_img.width, name_img.height)
            self._offset = name_img.height + gap
            img = combo
        else:
            self._offset = 0
        self._img = img
        if boxes:
            self._boxes = boxes
        self._render()

    def set_name_on_top(self, on: bool):
        self._name_on_top = on
        self._render()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._render()

    def _render(self):
        if self._img is None:
            return
        pm: QPixmap = pil_to_pixmap(self._img)
        w, h = max(50, self.width() - 10), max(30, self.height() - 10)
        scaled = pm.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        k = scaled.width() / max(1, pm.width())
        p = QPainter(scaled)
        p.setRenderHint(QPainter.Antialiasing)
        off = getattr(self, "_offset", 0)
        if getattr(self, "_name_box", None):
            nw, nh = self._name_box
            p.setPen(QPen(QColor(theme.NAME), 1.5))
            p.drawRoundedRect(QRectF(1, 1, nw * k - 2, nh * k - 2), 3, 3)
        for i, b in enumerate(self._boxes):
            bh, top, left, bw = b
            if not bw:
                continue
            top += off
            name_line = i == 0 and self._name_on_top and not getattr(self, "_name_area", False)
            p.setPen(QPen(QColor(theme.NAME if name_line else theme.DIALOGUE), 1.5))
            p.drawRoundedRect(QRectF((left - 3) * k, (top - 3) * k, (bw + 6) * k, (bh + 6) * k),
                              3, 3)
        if self.idle:
            veil = QColor(theme.BG)
            veil.setAlphaF(0.55)
            p.fillRect(scaled.rect(), veil)
        p.end()
        self.setPixmap(scaled)


# ------------------------------------------------------------ line editor
class LineEditor(QFrame):
    """Correct a line where it is: Enter saves it (and it's read again), "Add to
    Fix-ups" also makes a rule from what changed, Esc cancels."""
    done = Signal(str, bool)                  # new text, add a fix-up

    def __init__(self, parent: QWidget, speaker: str, text: str):
        super().__init__(parent)
        self.setObjectName("popover")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        from PySide6.QtWidgets import QLineEdit
        self.field = QLineEdit(text)
        who = "the line" if speaker == NARRATOR else f"{speaker}'s line"
        self.field.setAccessibleName(f"Correct {who}")
        self.field.returnPressed.connect(lambda: self._finish(False))
        lay.addWidget(self.field)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label("Enter: save and hear it  ·  Esc: cancel", "footnote"), 1)
        b_fix = QPushButton("Add to Fix-ups")
        b_fix.setObjectName("ghost")
        b_fix.setToolTip("Save, and fix this word the same way in every later line")
        b_fix.clicked.connect(lambda: self._finish(True))
        row.addWidget(b_fix)
        b_save = QPushButton("Save")
        b_save.setObjectName("primary")
        b_save.clicked.connect(lambda: self._finish(False))
        row.addWidget(b_save)
        lay.addLayout(row)
        self._closed = False

    def _finish(self, fix: bool):
        if not self._closed:
            self._closed = True
            self.done.emit(self.field.text(), fix)
        self.close()
        self.deleteLater()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._closed = True
            self.close()
            self.deleteLater()
            return
        super().keyPressEvent(e)


def fixup_from_edit(old: str, new: str) -> dict | None:
    """The first changed word(s) of a corrected line as a fix-up rule, or None."""
    import difflib
    import re
    a, b = re.findall(r"\S+", old), re.findall(r"\S+", new)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == "equal":
            continue
        find, repl = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        punct = ".,!?…;:\"'()"
        while find and repl and find[-1] in punct and find[-1] == repl[-1]:
            find, repl = find[:-1], repl[:-1]
        while find and repl and find[0] in punct and find[0] == repl[0]:
            find, repl = find[1:], repl[1:]
        if find and find != repl:
            return {"find": find, "replace": repl, "whole_word": True,
                    "case_sensitive": False}
        return None
    return None


# -------------------------------------------------------------- edge bar
class EdgeBar(QWidget):
    """A thin rounded bar in a theme colour (role) or a character's colour: the line
    card's left edge, in the speaker's colour (painted: follows theme switches)."""

    W = 3

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.colour = ""
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def set_colour(self, colour: str):
        self.colour = colour
        self.setVisible(bool(colour))
        self.update()

    def place(self, h: int):
        self.setGeometry(0, 18, self.W, max(0, h - 36))

    def paintEvent(self, _e):
        if not self.colour:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.resolve(self.colour)))
        p.drawRoundedRect(QRectF(0, 0, self.W, self.height()), 1.5, 1.5)


# ------------------------------------------------------------ start steps
class StartSteps(QWidget):
    """Before the first line: the three steps to get reading, each ticked off from the
    app's own state, with a button that does that step."""

    def __init__(self):
        super().__init__()
        self.setObjectName("transparent")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.title = label("Get reading in three steps", "headline")
        lay.addWidget(self.title)
        self.rows: list[tuple] = []
        for _ in range(3):
            row = QHBoxLayout()
            row.setSpacing(10)
            mark = QLabel()
            mark.setFixedSize(24, 24)
            mark.setAlignment(Qt.AlignCenter)
            mark.setObjectName("stepNum")
            text = label("", "")
            btn = QPushButton()
            btn.setObjectName("ghost")
            btn.setCursor(Qt.PointingHandCursor)
            row.addWidget(mark)
            row.addWidget(text)                     # the step's button sits right after
            row.addWidget(btn)                      # its words, not across the card
            row.addStretch(1)
            lay.addLayout(row)
            self.rows.append((mark, text, btn))
        self._slots = [None, None, None]
        for i, (_m, _t, btn) in enumerate(self.rows):
            btn.clicked.connect(lambda _=False, i=i: self._slots[i] and self._slots[i]())

    def set_steps(self, steps: list[tuple[bool, str, str, object]]):
        """steps: (done, text, button text, slot) x 3. The first open step is current."""
        current = next((i for i, s in enumerate(steps) if not s[0]), len(steps))
        for i, ((mark, text, btn), (done, t, action, slot)) in enumerate(zip(self.rows,
                                                                                steps)):
            if done:
                mark.setText("")
                mark.setPixmap(theme.pixmap("check", "ACCENT_TEXT", 12, 2.5))
            else:
                mark.setPixmap(QPixmap())
                mark.setText(str(i + 1))
            mark.setProperty("state", "done" if done else ("current" if i == current else ""))
            text.setText(t)
            text.setObjectName("" if i == current else "muted")
            for w in (mark, text):
                w.style().unpolish(w)
                w.style().polish(w)
            btn.setText(action)
            btn.setAccessibleName(action)
            btn.setVisible(bool(action) and not done)
            self._slots[i] = slot
        self.title.setText("Ready: lines appear here" if current == len(steps)
                           else "Get reading in three steps")


# --------------------------------------------------------------- transcript
_SPEAKER, _COLOUR, _TIME = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
_MOOD, _HEADER = Qt.UserRole + 3, Qt.UserRole + 4


class _LineDelegate(QStyledItemDelegate):
    """Chat-style transcript rows: the speaker's name in bold, in their colour, the line
    under it; narration in muted italic; the line being spoken highlighted with an accent
    bar; a ▶ on hover (click to hear it again)."""
    PAD_X, PAD_Y, GAP = 12, 8, 2

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.playing: tuple | None = None

    def _fonts(self, option):
        body = QFont(option.font)
        body.setPixelSize(getattr(self.view, "font_px", theme.FS_BASE))
        name = QFont(option.font)
        name.setPixelSize(theme.FS_SM)
        name.setWeight(QFont.DemiBold)
        narr = QFont(body)
        narr.setItalic(True)
        return body, name, narr

    def _text_width(self) -> int:
        return max(80, self.view.viewport().width() - 2 * self.PAD_X - 34)

    # Hover toolbar (top right of the row): hear it again, correct it, copy it.
    TOOLS = (("replay", "play", "Hear it again"), ("edit", "pencil", "Correct this line   F2"),
             ("copy", "copy", "Copy   Ctrl+C"))
    TOOL = 26

    def tool_rects(self, rect: QRect) -> dict:
        n = len(self.TOOLS)
        w = n * self.TOOL + 6
        box = QRect(rect.right() - w - 6, rect.top() + 4, w, self.TOOL + 2)
        out = {"_box": box}
        for i, (key, _ic, _tip) in enumerate(self.TOOLS):
            out[key] = QRect(box.left() + 3 + i * self.TOOL, box.top() + 1, self.TOOL,
                             self.TOOL)
        return out

    def name_rect(self, option_rect: QRect, speaker: str, font: QFont) -> QRect:
        r = option_rect.adjusted(0, 1, 0, -1)
        x, y = r.left() + self.PAD_X, r.top() + self.PAD_Y
        fm = QFontMetrics(font)
        return QRect(x, y, fm.horizontalAdvance(speaker), fm.height())

    def sizeHint(self, option, index):                 # noqa: N802
        if index.data(_HEADER):
            return QSize(10, 36)
        data = index.data(_SPEAKER)
        if not data:
            return QSize(10, 40)
        speaker, text = data
        body, name, narr = self._fonts(option)
        fm = QFontMetrics(narr if speaker == NARRATOR else body)
        r = fm.boundingRect(QRect(0, 0, self._text_width(), 10000), Qt.TextWordWrap, text)
        h = r.height() + 2 * self.PAD_Y
        if speaker != NARRATOR:
            h += QFontMetrics(name).height() + self.GAP
        return QSize(self._text_width(), h + 2)

    def paint(self, p, option, index):
        if index.data(_HEADER):                    # a session heading
            p.save()
            f = QFont(option.font)
            f.setPixelSize(theme.FS_XS)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT_2))
            r = option.rect.adjusted(self.PAD_X, 0, -self.PAD_X, 0)
            p.drawText(r, Qt.AlignLeft | Qt.AlignBottom, index.data(_HEADER))
            p.setPen(QColor(theme.BORDER))
            p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
            p.restore()
            return
        data = index.data(_SPEAKER)
        if not data:
            p.save()
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(option.rect.adjusted(self.PAD_X, 0, 0, 0), Qt.AlignVCenter,
                       index.data(Qt.DisplayRole) or "")
            p.restore()
            return
        speaker, text = data
        body, name, narr = self._fonts(option)
        r = option.rect.adjusted(0, 1, 0, -1)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        playing = self.playing == (speaker, text)
        hover = bool(option.state & QStyle.State_MouseOver)
        if playing or hover or option.state & QStyle.State_Selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.HOVER))
            p.drawRoundedRect(QRectF(r), 8, 8)
        if playing:
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 6, 3, r.height() - 12), 1.5, 1.5)
        x, y = r.left() + self.PAD_X, r.top() + self.PAD_Y
        w = self._text_width()
        if speaker != NARRATOR:
            p.setFont(name)
            p.setPen(QColor(theme.resolve(index.data(_COLOUR) or "") or theme.TEXT))
            nh = QFontMetrics(name).height()
            p.drawText(QRect(x, y, w, nh), Qt.AlignLeft | Qt.AlignVCenter, speaker)
            mood = index.data(_MOOD)
            if mood:                                  # the mood: a small pill after the name
                small = QFont(name)
                small.setPixelSize(theme.FS_XS)
                small.setWeight(QFont.Medium)
                fm = QFontMetrics(small)
                nx = x + QFontMetrics(name).horizontalAdvance(speaker) + 8
                pill = QRectF(nx, y + (nh - fm.height() - 2) / 2, fm.horizontalAdvance(mood)
                              + 12, fm.height() + 2)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ELEVATED))
                p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
                p.setFont(small)
                p.setPen(QColor(theme.TEXT_2))
                p.drawText(pill, Qt.AlignCenter, mood)
                p.setFont(name)
            if hover and index.data(_TIME):           # the time, on hover
                p.setPen(QColor(theme.TEXT_3))
                p.drawText(QRect(x, y, w, nh), Qt.AlignRight | Qt.AlignVCenter,
                           time.strftime("%H:%M:%S", time.localtime(index.data(_TIME))))
            y += nh + self.GAP
            p.setFont(body)
            p.setPen(QColor(theme.TEXT))
        else:
            p.setFont(narr)
            p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRect(x, y, w, r.bottom() - y), Qt.TextWordWrap | Qt.AlignLeft, text)
        if playing and not hover:
            ic = theme.pixmap("volume-2", "ACCENT", 16)
            p.drawPixmap(r.right() - 26, r.top() + (r.height() - 16) // 2, ic)
        if hover:                                  # the floating toolbar
            tools = self.tool_rects(r)
            box = QRectF(tools["_box"])
            p.setPen(QPen(QColor(theme.BORDER_HOVER), 1))
            p.setBrush(QColor(theme.CARD))
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            for key, ic, _tip in self.TOOLS:
                t = tools[key]
                active = getattr(self.view, "_tool_hover", "") == key
                if active:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(theme.HOVER))
                    p.drawRoundedRect(QRectF(t).adjusted(2, 2, -2, -2), 6, 6)
                pm = theme.pixmap(ic, "TEXT" if active else "TEXT_2", 15)
                p.drawPixmap(t.left() + (t.width() - 15) // 2, t.top() + (t.height() - 15) // 2,
                             pm)
        p.restore()


LINE_ACTIONS = [("replay", "rotate-ccw", "Hear it again"), ("copy", "copy", "Copy"),
                ("bookmark", "sparkles", "Bookmark ⭐ (History → Quotes)"),
                ("fix", "replace", "Fix pronunciation…"),
                ("speaker", "users", "Wrong speaker…"),
                ("mood", "smile", "Wrong mood…")]


def line_menu(parent: QWidget, global_pos, speaker: str, text: str, emit,
              gender: str | None = None) -> None:
    """The quick actions of one line (transcript and History): emit(action, sp, text).
    gender (the speaker's, when known): also "Male" / "Female" items, which emit
    "gender:male" / "gender:female"."""
    m = QMenu(parent)
    for key, ic, title in LINE_ACTIONS:
        m.addAction(theme.icon(ic, "TEXT_2", active="ON_ACCENT"), title,
                    lambda k=key: emit(k, speaker, text))
    if gender is not None and speaker != NARRATOR:
        m.addSeparator()
        m.addSection(f"{speaker} is")
        for g, title in (("male", "Male"), ("female", "Female")):
            a = m.addAction(title, lambda g=g: emit(f"gender:{g}", speaker, text))
            a.setCheckable(True)
            a.setChecked(gender == g)
    from ..text_clean import is_group_speaker
    if is_group_speaker(speaker):        # "Everybody", "Mia & Leo": the narrator reads it
        m.addSeparator()
        m.addAction(theme.icon("users", "TEXT_2", active="ON_ACCENT"),
                    f"Group or one character? (“{speaker}”)…",
                    lambda: emit("group", speaker, text))
    m.exec(global_pos)


class Transcript(QListWidget):
    """The lines read this session, oldest first, like a chat. Follows new lines unless
    the user has scrolled up (then a "Jump to latest" pill appears). Click a line to
    hear it again; filter by text or character."""
    replay = Signal(str, str)
    line_action = Signal(str, str, str)      # action (LINE_ACTIONS), speaker, text
    speaker_clicked = Signal(str)            # the name on a line: show only their lines
    edited = Signal(str, str, str, bool)     # speaker, old text, new text, add a fix-up
    MAX = 500

    def __init__(self):
        super().__init__()
        self.setObjectName("transcriptList")
        self.setFrameShape(QFrame.NoFrame)
        self.setWordWrap(True)
        self.setUniformItemSizes(False)
        self.setResizeMode(QListWidget.Adjust)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setLayoutMode(QListWidget.Batched)          # lay out rows in batches
        self.setBatchSize(100)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.font_px = theme.FS_BASE
        self.delegate = _LineDelegate(self)
        self.setItemDelegate(self.delegate)
        self.itemClicked.connect(self._clicked)
        self._q, self._who = "", ""
        self._empty = QListWidgetItem("Lines you hear appear here.")
        self._empty.setFlags(Qt.NoItemFlags)
        self.addItem(self._empty)
        self.jump = QPushButton("Jump to latest", self.viewport())
        self.jump.setObjectName("statusPill")
        self.jump.setIcon(theme.icon("chevron-down", "TEXT_2", 14))
        self.jump.setCursor(Qt.PointingHandCursor)
        self.jump.clicked.connect(self.to_latest)
        self.jump.hide()
        # "Now speaking": back to the line being read, when it's scrolled out of view
        self.now = QPushButton("Now speaking", self.viewport())
        self.now.setObjectName("statusPill")
        self.now.setIcon(theme.icon("volume-2", "ACCENT", 14))
        self.now.setCursor(Qt.PointingHandCursor)
        self.now.setToolTip("Go to the line being read now")
        self.now.clicked.connect(self.to_playing)
        self.now.hide()
        self.gender_of = None                # name -> "male"/"female"/"unknown" (menu)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def _clicked(self, it):
        d = it.data(_SPEAKER)
        if d:
            self.replay.emit(*d)

    def _hit(self, pos):
        """(item, what) under the mouse: what is a toolbar key, "name" or ""."""
        it = self.itemAt(pos)
        d = it.data(_SPEAKER) if it is not None else None
        if not d:
            return None, ""
        rect = self.visualItemRect(it)
        for key, r in self.delegate.tool_rects(rect).items():
            if key != "_box" and r.contains(pos):
                return it, key
        speaker = tuple(d)[0]
        if speaker != NARRATOR:
            _body, name, _narr = self.delegate._fonts(self._option())
            if self.delegate.name_rect(rect, speaker, name).contains(pos):
                return it, "name"
        return it, ""

    def _option(self):
        from PySide6.QtWidgets import QStyleOptionViewItem
        o = QStyleOptionViewItem()
        o.initFrom(self)
        o.font = self.font()
        return o

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            it, what = self._hit(e.position().toPoint())
            if what:
                d = tuple(it.data(_SPEAKER))
                self.setCurrentItem(it)
                if what == "replay":
                    self.replay.emit(*d)
                elif what == "copy":
                    self.line_action.emit("copy", *d)
                elif what == "edit":
                    self.edit_line(it)
                elif what == "name":
                    self.speaker_clicked.emit(d[0])
                e.accept()
                return                             # (not also "hear it again")
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        it, what = self._hit(e.position().toPoint())
        tips = {k: t for k, _i, t in self.delegate.TOOLS}
        tips["name"] = "Show only this character's lines (click again for everyone)"
        if what != getattr(self, "_tool_hover", ""):
            self._tool_hover = what if what != "name" else ""
            self.viewport().update()
        self.viewport().setToolTip(tips.get(what, ""))
        super().mouseMoveEvent(e)

    # ---- correcting a line in place
    def edit_line(self, it=None):
        it = it or self.currentItem()
        d = it.data(_SPEAKER) if it is not None else None
        if not d:
            return
        speaker, text = tuple(d)
        ed = getattr(self, "_editor", None)
        if ed is not None:
            ed.close()
        self._editor = ed = LineEditor(self.viewport(), speaker, text)
        r = self.visualItemRect(it)
        ed.setGeometry(r.left() + 6, r.top() + 2, r.width() - 12, max(r.height() - 4, 64))
        ed.done.connect(lambda new, fix, it=it, sp=speaker, old=text:
                        self._edit_done(it, sp, old, new, fix))
        ed.show()
        ed.field.setFocus()

    def _edit_done(self, it, speaker: str, old: str, new: str, fix: bool):
        self._editor = None
        new = new.strip()
        if not new or (new == old and not fix):
            return
        if new != old:
            for i in range(self.count()):
                x = self.item(i)
                if tuple(x.data(_SPEAKER) or ()) == (speaker, old):
                    x.setData(_SPEAKER, (speaker, new))
            self.doItemsLayout()
        self.edited.emit(speaker, old, new, fix)

    def contextMenuEvent(self, e):
        """Right-click or the Menu key: replay, copy, bookmark, fix, wrong speaker."""
        it = self.itemAt(e.pos()) if e.reason() == e.Reason.Mouse else self.currentItem()
        d = it.data(_SPEAKER) if it is not None else None
        if not d:
            return
        pos = e.globalPos() if e.reason() == e.Reason.Mouse else             self.viewport().mapToGlobal(self.visualItemRect(it).center())
        gender = self.gender_of(d[0]) if self.gender_of else None
        line_menu(self, pos, d[0], d[1], self.line_action.emit, gender)

    def keyPressEvent(self, e):
        it = self.currentItem()
        d = it.data(_SPEAKER) if it is not None else None
        if d and e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.replay.emit(*d)
            return
        if d and e.matches(QKeySequence.Copy):
            self.line_action.emit("copy", *d)
            return
        if d and e.key() == Qt.Key_F2:
            self.edit_line(it)
            return
        super().keyPressEvent(e)

    def rename_speaker(self, text: str, old: str, new: str) -> None:
        """Wrong speaker: the line is now `new`'s."""
        for i in range(self.count() - 1, -1, -1):
            it = self.item(i)
            if it.data(_SPEAKER) == (old, text):
                it.setData(_SPEAKER, (new, text))
                break

    def _at_end(self) -> bool:
        sb = self.verticalScrollBar()
        return sb.value() >= sb.maximum() - 8

    def add(self, speaker: str, text: str, colour: str = ""):
        if self._empty is not None:
            self.takeItem(self.row(self._empty))
            self._empty = None
        follow = self._follow_due or self._at_end()
        it = QListWidgetItem()
        it.setData(_SPEAKER, (speaker, text))
        it.setData(_COLOUR, colour)
        it.setData(_TIME, time.time())
        it.setToolTip(time.strftime("%H:%M", time.localtime()) + "  ·  click to hear it again")
        self.addItem(it)
        while self.count() > self.MAX:
            self.takeItem(0)
        self._apply_filter(it)
        if follow:
            if not self._follow_due:          # one scroll per event-loop pass
                self._follow_due = True
                QTimer.singleShot(0, self, self._follow)
        else:
            self.jump.show()
            self._place_jump()

    def set_mood(self, speaker: str, text: str, mood: str):
        """The player corrected a line's mood: show it on that line's rows."""
        for i in range(self.count()):
            it = self.item(i)
            if tuple(it.data(_SPEAKER) or ()) == (speaker, text):
                it.setData(_MOOD, mood)
        self.viewport().update()

    def set_playing(self, speaker: str, text: str):
        key = (speaker, text)
        if self.delegate.playing != key:
            self.delegate.playing = key
            self.viewport().update()
        self._update_now()

    def playing_item(self):
        """The row of the line being read now (the newest match), or None."""
        key = self.delegate.playing
        if not key or not key[1]:
            return None
        for i in range(self.count() - 1, -1, -1):
            it = self.item(i)
            if tuple(it.data(_SPEAKER) or ()) == tuple(key) and not it.isHidden():
                return it
        return None

    def to_playing(self):
        """Scroll to the line being read now and select it."""
        it = self.playing_item()
        if it is None:
            self.now.hide()
            return
        self.scrollToItem(it, QListWidget.PositionAtCenter)
        self.setCurrentItem(it)
        self.now.hide()

    def _scrolled(self, _v=None):
        if self._at_end():
            self.jump.hide()
        self._update_now()

    def _update_now(self):
        it = self.playing_item()
        show = False
        if it is not None:
            r = self.visualItemRect(it)
            show = not self.viewport().rect().intersects(r)
        if show != self.now.isVisible():
            self.now.setVisible(show)
        self._place_jump()

    _follow_due = False

    def _follow(self):
        self._follow_due = False
        self.to_latest()

    def to_latest(self):
        self.scrollToBottom()
        self.jump.hide()

    def speakers(self) -> list[str]:
        out = []
        for i in range(self.count()):
            d = self.item(i).data(_SPEAKER)
            if d and d[0] not in out:
                out.append(d[0])
        return out

    def set_filter(self, query: str = "", who: str = ""):
        self._q, self._who = query.strip().lower(), who
        for i in range(self.count()):
            self._apply_filter(self.item(i))

    def _apply_filter(self, it):
        d = it.data(_SPEAKER)
        if not d:
            return
        hide = bool(self._who and d[0] != self._who) or bool(
            self._q and self._q not in d[1].lower() and self._q not in d[0].lower())
        it.setHidden(hide)

    def _place_jump(self):
        """The pills sit bottom-centre; with both shown, side by side."""
        vp = self.viewport()
        pills = [b for b in (self.now, self.jump) if b.isVisible()] or [self.jump]
        for b in pills:
            b.adjustSize()
        gap = 8
        x = (vp.width() - sum(b.width() for b in pills) - gap * (len(pills) - 1)) // 2
        for b in pills:
            b.move(x, vp.height() - b.height() - 12)
            x += b.width() + gap

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_jump()
        self.doItemsLayout()


# ---------------------------------------------------------------- cast list
class CastRow(QFrame):
    preview = Signal(str)
    menu = Signal(str, object)       # name, global position
    voice_menu = Signal(str, object)  # name, global position: pick a voice right here

    def __init__(self, name: str, rec: dict, voice_label: str, max_lines: int = 0):
        super().__init__()
        self.name = name
        self.setObjectName("castRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 5, 2, 5)
        lay.setSpacing(10)
        av = Avatar(name, 30)
        ring = "" if name == NARRATOR else theme.char_colour(rec)
        av.set_name(name, 30, ring=ring)
        from .characters_view import portrait_file
        av.set_image(portrait_file(rec))
        lay.addWidget(av)
        self.av = av
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        nm = ElidedLabel("Narrator" if name == NARRATOR else name, "strong")
        top.addWidget(nm, 1)
        cnt = int(rec.get("lines", 0))
        n = QLabel(f"{cnt:,}")
        n.setObjectName("number")
        n.setToolTip(f"{cnt:,} line{'s' if cnt != 1 else ''}")
        top.addWidget(n)
        col.addLayout(top)
        # The voice: a small dropdown (pick another voice in place) + "No voice yet"
        vrow = QHBoxLayout()
        vrow.setSpacing(6)
        self.b_voice = QPushButton(voice_label or "Pick a voice")
        self.b_voice.setIcon(theme.icon("chevron-down", "TEXT_2", 12))
        self.b_voice.setLayoutDirection(Qt.RightToLeft)
        self.b_voice.setObjectName("castVoice")
        self.b_voice.setCursor(Qt.PointingHandCursor)
        self.b_voice.setToolTip(f"Change {nm.text()}'s voice")
        self.b_voice.setAccessibleName(f"{nm.text()}'s voice: {voice_label or 'none'}")
        self.b_voice.clicked.connect(lambda: self.voice_menu.emit(
            self.name, self.b_voice.mapToGlobal(self.b_voice.rect().bottomLeft())))
        vrow.addWidget(self.b_voice, 0)
        self.badge = label("No voice yet", "pill")
        self.badge.setProperty("tone", "warn")
        self.badge.setToolTip("Made the first time they speak (10–20 s, once). Voices → "
                              "Prepare makes it now.")
        self.badge.hide()
        vrow.addWidget(self.badge, 0)
        vrow.addStretch(1)
        col.addLayout(vrow)
        # How much this character speaks, next to the others (a quiet bar).
        self.bar = _ShareBar(cnt / max_lines if max_lines else 0.0, ring or theme.TEXT_3)
        col.addWidget(self.bar)
        lay.addLayout(col, 1)
        self.b_play = icon_button("play", f"Preview {nm.text()}'s voice",
                                  lambda: self.preview.emit(self.name), size=14)
        self.b_more = icon_button("ellipsis", f"{nm.text()}: edit voice, rename, merge or "
                                  "delete", size=14)
        self.b_more.clicked.connect(lambda: self.menu.emit(
            self.name, self.b_more.mapToGlobal(self.b_more.rect().bottomLeft())))
        # ▶ is always shown; the ⋯ menu on hover or keyboard focus. Hidden = no icon (the
        # space stays, so nothing jumps; no graphics effects inside scroll areas).
        self._icons = {self.b_more: self.b_more.icon()}
        for b in (self.b_play, self.b_more):
            b.installEventFilter(self)
            lay.addWidget(b)
        self._show_actions(False)

    def set_status(self, status: str | None):
        """'' / 'failed': no made voice yet; None: not a made voice (own / Windows)."""
        self.badge.setVisible(status in ("", "failed"))
        self.badge.setText("Voice failed" if status == "failed" else "No voice yet")

    def _show_actions(self, on: bool):
        for b, ic in self._icons.items():
            b.setIcon(ic if on else QIcon())

    def enterEvent(self, e):
        self._show_actions(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if not any(b.hasFocus() for b in (self.b_play, self.b_more)):
            self._show_actions(False)
        super().leaveEvent(e)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.FocusIn:
            self._show_actions(True)
        elif e.type() == QEvent.FocusOut and not self.underMouse():
            self._show_actions(False)
        return False


class _ShareBar(QWidget):
    """A 3 px bar: this character's share of the most-speaking character's lines."""

    def __init__(self, frac: float, colour: str):
        super().__init__()
        self.setFixedHeight(3)
        self._f, self._c = max(0.0, min(1.0, frac)), colour

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.HOVER))
        p.drawRoundedRect(QRectF(0, 0, self.width(), 3), 1.5, 1.5)
        if self._f > 0:
            c = QColor(theme.resolve(self._c))
            c.setAlpha(170)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(0, 0, max(3.0, self.width() * self._f), 3), 1.5, 1.5)


class CastList(QWidget):
    preview = Signal(str)
    menu = Signal(str, object)

    voice_menu = Signal(str, object)
    SORTS = [("lines", "Most lines"), ("az", "A–Z"), ("recent", "Recent"),
             ("unassigned", "No voice yet")]      # (a filter: only those, most lines first)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.search = SearchField("Search")
        self.search.textChanged.connect(lambda _t: self._render())
        self.sort = QComboBox()
        for k, text in self.SORTS:
            self.sort.addItem(text, k)
        self.sort.currentIndexChanged.connect(lambda _i: self._render())
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        lay.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(100)
        inner = QWidget()
        inner.setObjectName("transparent")
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(1)
        self.rows.addStretch(1)
        self.scroll.setWidget(inner)
        self.scroll.setObjectName("clear")
        lay.addWidget(self.scroll, 1)
        self._chars: dict = {}
        self._labels: dict = {}

    def set_status(self, status: dict):
        """{name: voice state} ('ready' / 'making' / 'failed' / '' / None)."""
        self._status = dict(status)
        for i in range(self.rows.count()):
            w = self.rows.itemAt(i).widget()
            if isinstance(w, CastRow):
                w.set_status(self._status.get(w.name))
        if self.sort.currentData() == "unassigned":
            self._render()

    def unassigned(self, name: str) -> bool:
        return getattr(self, "_status", {}).get(name, "ready") in ("", "failed")

    def set_busy(self, names: set):
        """Characters whose voice is being made get the turning arc."""
        self._busy = set(names)
        for i in range(self.rows.count()):
            w = self.rows.itemAt(i).widget()
            if isinstance(w, CastRow):
                w.av.set_busy(w.name in self._busy)

    def set_characters(self, chars: dict[str, dict], voice_labels: dict[str, str]):
        self._chars, self._labels = chars, voice_labels
        self._render()

    def _render(self):
        while self.rows.count() > 1:
            w = self.rows.takeAt(0).widget()
            if w:
                w.hide()                 # gone now, not when Qt gets round to deleting it
                w.deleteLater()
        q = self.search.text().strip().lower()
        names = [n for n in self._chars if not q or q in n.lower()]
        key = self.sort.currentData()
        if key == "unassigned":
            names = [n for n in names if self.unassigned(n)]
        if key == "az":
            names.sort(key=lambda n: (n != NARRATOR, n.lower()))
        elif key == "recent":
            names.sort(key=lambda n: -float(self._chars[n].get("last_seen", 0)))
        else:
            names.sort(key=lambda n: -int(self._chars[n].get("lines", 0)))
        if not names:
            self.rows.insertWidget(0, EmptyState(
                "users", "No characters yet" if not q else "No match",
                "They appear when they first speak." if not q else ""))
            return
        top = max((int(self._chars[n].get("lines", 0)) for n in names), default=0)
        for i, n in enumerate(names):
            row = CastRow(n, self._chars[n], self._labels.get(n, ""), top)
            row.preview.connect(self.preview.emit)
            row.menu.connect(self.menu.emit)
            row.voice_menu.connect(self.voice_menu.emit)
            row.av.set_busy(n in getattr(self, "_busy", ()))
            row.set_status(getattr(self, "_status", {}).get(n))
            self.rows.insertWidget(i, row)


# -------------------------------------------------------------------- stats
def stats_chips(n_chars: int, n_lines: int, reading: bool, last: float = 0
                ) -> list[tuple[str, bool]]:
    chips = [(f"{n_chars} character{'s' if n_chars != 1 else ''}", False),
             (f"{n_lines} line{'s' if n_lines != 1 else ''} read", False)]
    if reading:
        chips.append(("Reading", True))
    elif last:
        chips.append(("last " + time.strftime("%d %b", time.localtime(last)), False))
    return chips


class StatsLabel(ElidedLabel):
    """The line under the page title, kept short: '39 chars · 196 lines' (the long form,
    '39 characters, 196 lines read, last 18 Nov', is the tooltip)."""

    def __init__(self):
        super().__init__("", "pageSubtitle")

    def set_chips(self, chips: list[tuple[str, bool]]):
        full = [t for t, live in chips if not live]
        short = [t.replace(" characters", " chars").replace(" character", " char")
                  .replace(" read", "") for t in full if not t.startswith("last ")]
        self.setText("  ·  ".join(short))
        self.set_tip(", ".join(full))


# -------------------------------------------------------------------- toast
class Toast(QFrame):
    """A short message: a pill that rises in at the bottom centre of the window and
    fades (above the player controls, so it never covers the line being read)."""

    def target(self) -> QPoint:
        p = self.parentWidget()
        return QPoint(max(8, (p.width() - self.width()) // 2),
                      p.height() - self.height() - 120)      # above the control pill

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toastFrame")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 9, 16, 9)
        lay.setSpacing(9)
        self.ic = IconLabel("circle-check", "OK", 16)
        lay.addWidget(self.ic, 0, Qt.AlignVCenter)
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        self.lbl.setMaximumWidth(420)
        lay.addWidget(self.lbl)
        # "Undo" (destructive actions undo from the toast instead of asking first).
        self.act = QPushButton("Undo")
        self.act.setObjectName("link")
        self.act.setCursor(Qt.PointingHandCursor)
        self.act.clicked.connect(self._acted)
        self.act.hide()
        lay.addWidget(self.act, 0, Qt.AlignVCenter)
        self._on_act = None
        self.hide()
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(theme.motion(200))
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(theme.motion(200))
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._timer = QTimer(self, singleShot=True, timeout=self._fade_out)

    def text(self) -> str:
        return self.lbl.text()

    def _acted(self):
        fn, self._on_act = self._on_act, None
        self.act.hide()
        self._fade_out()
        if fn is not None:
            fn()

    def show_message(self, text: str, ms: int = 3200, color: str = "",
                     action: tuple[str, object] | None = None):
        """action: (label, callback), e.g. ("Undo", restore): a button in the toast,
        which then stays a little longer (6 s)."""
        self._on_act = action[1] if action else None
        self.act.setText(action[0] if action else "")
        self.act.setVisible(action is not None)
        if action:
            ms = max(ms, 6000)
        role = theme.role_of(color) if color else ""
        warn = role in ("WARN", "DANGER")
        self.ic.set_icon("triangle-alert" if warn else "circle-check",
                         role or ("WARN" if warn else "OK"))
        self.lbl.setText(text)
        fm = self.lbl.fontMetrics()                 # one line when it fits (no early wrap)
        self.lbl.setMinimumWidth(min(fm.horizontalAdvance(text) + 4, 420))
        self.adjustSize()
        end = self.target()
        self.raise_()
        self.show()
        self._slide.stop()
        self._slide.setStartValue(end + QPoint(0, 8))
        self._slide.setEndValue(end)
        self._slide.start()
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(ms)

    def _fade_out(self):
        self._anim.stop()
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self._hide_once)
        self._anim.start()

    def _hide_once(self):
        try:
            self._anim.finished.disconnect(self._hide_once)
        except (RuntimeError, TypeError):
            pass
        if self._fx.opacity() < 0.05:
            self.hide()
