"""Mini-player: a compact card that floats over the game, like a music mini-player.

The speaker's avatar is the "artwork"; next to it, who is speaking (and a phone / radio sound) and
the line with the sentence being spoken highlighted. Below, the controls are always in
reach, with pause / resume as the one big round button. A thin bar shows how far the
line has played. Drag it by the grip (or anywhere); it never takes focus from the game
and is invisible to screen capture (so OCR never reads it).
Same interface as ChatHead (update_state, set_level, place, set_shown), so either can be
the floating control.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QApplication, QHBoxLayout, QLabel, QMenu,
                               QVBoxLayout, QWidget)

from ..config import NARRATOR
from .. import winapi
from . import theme
from .chat_head import _FLAGS, _overlay
from .components import Avatar, button, icon_button, label
from .dashboard import ProgressEdge

W, H = 430, 156
RADIUS = 18
SHADOW = 12          # room around the card for its shadow
ART = 52             # the avatar ("artwork")


class _Grip(QWidget):
    """Six dots at the top: where to grab the card."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(22, 10)
        self.setCursor(Qt.SizeAllCursor)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)   # the card itself drags

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TEXT_3))
        for row in (2, 7):
            for col in (3, 11, 19):
                p.drawEllipse(QRectF(col - 1.5, row - 1.5, 3, 3))


class _Primary(QAbstractButton):
    """The big round pause / resume button (inverted colours: stands out on the card)."""

    SIZE = 40

    def __init__(self):
        super().__init__()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._icon = "pause"

    def set_glyph(self, name: str):
        self._icon = name
        self.update()

    def sizeHint(self):
        return QSize(self.SIZE, self.SIZE)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fill = QColor(theme.TEXT)
        if self.isDown():
            fill.setAlphaF(0.75)
        elif self.underMouse():
            fill.setAlphaF(0.88)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawEllipse(QRectF(0.5, 0.5, self.SIZE - 1, self.SIZE - 1))
        px = theme.icon(self._icon, "PANEL", 18).pixmap(18, 18)
        p.drawPixmap((self.SIZE - 18) // 2, (self.SIZE - 18) // 2, px)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class MiniPlayer(QWidget):
    def __init__(self, actions: dict[str, Callable[[], None]],
                 key_for: Callable[[str], str] = lambda _a: "",
                 on_moved: Callable[[list[int]], None] = lambda _p: None):
        super().__init__(None, _FLAGS)
        self.actions, self.key_for, self.on_moved = actions, key_for, on_moved
        _overlay(self)
        self.setFixedSize(W + 2 * SHADOW, H + 2 * SHADOW)
        self.reading = self.paused = self.auto = self.muted = False
        self.speaker = ""
        self._press: QPoint | None = None
        self._start = QPoint()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(SHADOW + 14, SHADOW + 6, SHADOW + 10, SHADOW + 8)
        lay.setSpacing(4)

        head = QHBoxLayout()                     # grip in the middle, close on the right
        head.setContentsMargins(0, 0, 0, 0)
        head.addSpacing(26)
        head.addStretch(1)
        head.addWidget(_Grip(), 0, Qt.AlignVCenter)
        head.addStretch(1)
        self.b_close = icon_button("x", "Hide the mini-player",
                                   lambda _=False: self._fire("hide"), size=13)
        self.b_close.setFocusPolicy(Qt.NoFocus)
        head.addWidget(self.b_close)
        lay.addLayout(head)

        mid = QHBoxLayout()
        mid.setSpacing(12)
        self.av = Avatar(NARRATOR, ART)
        mid.addWidget(self.av, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        self.lbl_name = label("VN Reader", "strong")
        name_row.addWidget(self.lbl_name)
        self.effect = label("", "pill")
        self.effect.setProperty("tone", "accent")
        self.effect.hide()
        name_row.addWidget(self.effect, 0, Qt.AlignVCenter)
        name_row.addStretch(1)
        info.addLayout(name_row)
        self.text = QLabel("Start reading to see the lines here.")
        self.text.setObjectName("secondary")
        self.text.setTextFormat(Qt.RichText)
        self.text.setWordWrap(True)
        self.text.setMaximumHeight(40)          # two lines
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        info.addWidget(self.text)
        nrow = QHBoxLayout()                     # "Paused: the game isn't in front  Resume"
        nrow.setSpacing(8)
        self.note = label("", "statusLine")
        self.note.setProperty("tone", "warn")
        nrow.addWidget(self.note)
        self.b_resume = button("Resume", kind="link", tip="Read on anyway",
                               slot=lambda: self._fire("resume"))
        self.b_resume.setFocusPolicy(Qt.NoFocus)
        nrow.addWidget(self.b_resume)
        nrow.addStretch(1)
        self.note_row = QWidget()
        self.note_row.setObjectName("transparent")
        self.note_row.setLayout(nrow)
        self.note_row.hide()
        info.addWidget(self.note_row)
        mid.addLayout(info, 1)
        lay.addLayout(mid)

        row = QHBoxLayout()                      # the controls, always in reach
        row.setSpacing(2)
        row.addStretch(1)
        self.buttons: dict = {}

        def small(name: str, ic: str, checkable: bool = False):
            b = icon_button(ic, checkable=checkable, size=15)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _c=False, n=name: self._fire(n))
            self.buttons[name] = b
            row.addWidget(b)
            return b
        # the canvas row: replay, stop, (pause), skip | Fix text, camera | auto, sound, open
        small("toggle", "power", checkable=True)       # lit while reading (on hover)
        small("replay", "rotate-ccw")
        small("stop", "square")
        self.primary = _Primary()
        self.primary.clicked.connect(lambda _c=False: self._fire("pause"))
        self.buttons["pause"] = self.primary
        row.addSpacing(2)
        row.addWidget(self.primary)
        row.addSpacing(2)
        small("skip", "skip-forward")
        row.addSpacing(6)
        self.b_fix = button("Fix text", "pencil", "quiet",
                            tip="A word read wrong: add a pronunciation fix-up",
                            slot=lambda: self._fire("fix"))
        self.b_fix.setFocusPolicy(Qt.NoFocus)
        row.addWidget(self.b_fix)
        small("face", "camera")
        row.addSpacing(6)
        small("auto", "chevrons-right", checkable=True)
        small("mute", "volume-2", checkable=True)
        small("open", "external-link")
        row.addStretch(1)
        lay.addLayout(row)
        # Always shown: pause/resume, replay, auto-advance, open. On hover: stop, mute and
        # the reading switch (kept in place, so nothing jumps). Every one is also in the
        # right-click menu, so nothing needs hover.
        self.hover = False
        # (the reading switch takes no room while hidden: the row is full when reading)

        self.progress = ProgressEdge(3)
        lay.addWidget(self.progress)
        self._top_timer = QTimer(self, interval=1500, timeout=self._stay_on_top)
        self.update_state(False, False, False, False)

    # ------------------------------------------------------------ state
    def update_state(self, reading: bool, paused: bool, auto: bool, muted: bool,
                     speaker: str | None = None, ring: str | None = None,
                     busy: bool | None = None):
        self.reading, self.paused, self.auto, self.muted = reading, paused, auto, muted
        if busy is not None:
            self.av.set_busy(busy)
            self.av.setToolTip("Making this voice (first time only)" if busy else "")
            if busy != getattr(self, "_making", False):
                self._making = busy                  # say it, not just the turning ring
                self.text.setText(
                    "<span style='color:%s'>Making this voice (first time only)…</span>"
                    % theme.WARN if busy else getattr(self, "_line_html", ""))
        if speaker is not None:
            self.speaker = speaker
            real = NARRATOR if speaker == "Narrator" else speaker
            self.av.set_name(real, ART, ring or "")
            import html as _h
            col = theme.resolve(ring) if ring else theme.TEXT
            self.lbl_name.setTextFormat(Qt.RichText)          # the name in their colour
            self.lbl_name.setText(f"<span style='color:{col}'>"
                                  f"{_h.escape(speaker or 'VN Reader')}</span>")
        b = self.buttons
        self.primary.set_glyph("play" if paused else "pause")
        self.primary.setEnabled(reading)
        b["mute"].setIcon(theme.icon("volume-x" if muted else "volume-2", "TEXT_2", 16,
                                     active="TEXT"))
        for name, on in (("toggle", reading), ("auto", auto), ("mute", muted)):
            b[name].blockSignals(True)
            b[name].setChecked(on)
            b[name].blockSignals(False)
        if hasattr(self, "hover"):
            self._sync_hover()
        self.set_state_tips()

    def set_state_tips(self):
        def tip(text, action):
            k = self.key_for(action) if action else ""
            return f"{text}   {k}" if k else text
        b = self.buttons
        b["pause"].setToolTip(tip("Resume" if self.paused else "Pause", "pause"))
        b["replay"].setToolTip(tip("Hear the last line again", "replay"))
        b["stop"].setToolTip(tip("Stop speaking", "stop"))
        b["auto"].setToolTip(tip(f"Auto-advance: {'on' if self.auto else 'off'}", "advance"))
        b["mute"].setToolTip("Unmute" if self.muted else "Mute")
        b["toggle"].setToolTip(tip("Stop reading" if self.reading else "Start reading",
                                   "toggle"))
        b["face"].setToolTip(tip("Screenshot: the speaker's face becomes their portrait",
                                 "face"))
        b["skip"].setToolTip("Skip this line: stop its voice and go to the next line")
        b["open"].setToolTip("Open VN Reader")
        self.setToolTip("Drag to move · Right-click for more")

    def set_face(self, image: str | None):
        """The speaker's portrait in the circle (None: their initials)."""
        self.av.set_image(image)

    def set_line(self, html: str, effect: str = ""):
        self._line_html = html
        if getattr(self, "_making", False):
            return                                   # (shown once the voice is made)
        self.text.setText(html)
        self.effect.setText(effect)
        self.effect.setVisible(bool(effect))

    def set_progress(self, v: float):
        self.progress.set_value(v)

    def set_level(self, _level: float):
        """(The bubble pulses with the voice; the card shows progress instead.)"""

    # ------------------------------------------------------------ show / place
    def place(self, pos: list[int] | None):
        if pos and len(pos) == 2 and QGuiApplication.screenAt(
                QPoint(pos[0] + self.width() // 2, pos[1] + self.height() // 2)):
            self.move(int(pos[0]), int(pos[1]))
        else:                               # bottom centre of the main screen
            ag = QGuiApplication.primaryScreen().availableGeometry()
            self.move(ag.center().x() - self.width() // 2, ag.bottom() - self.height() - 24)

    def set_capture_hidden(self, hidden: bool):
        """Seen by screen sharing / screenshots or not."""
        winapi.set_capture_hidden(int(self.winId()), hidden)

    def set_shown(self, on: bool):
        if on:
            self.show()
            self._stay_on_top()
            self._top_timer.start()
        else:
            self._top_timer.stop()
            self.hide()

    def _stay_on_top(self):
        if self.isVisible():
            from .. import winapi
            winapi.keep_topmost(int(self.winId()))

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._start = self.pos()
        elif e.button() == Qt.RightButton:
            self._menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press is not None:
            self.move(self._start + e.globalPosition().toPoint() - self._press)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._press is not None:
            moved = (e.globalPosition().toPoint() - self._press).manhattanLength()
            self._press = None
            if moved >= QApplication.startDragDistance():
                self.on_moved([self.x(), self.y()])

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._fire("open")

    def _fire(self, name: str):
        fn = self.actions.get(name)
        if fn:
            fn()

    HOVER_ONLY = ("toggle",)              # (start reading: shown while stopped)

    def set_note(self, note: str):
        """Why reading is held ("Paused: the game isn't in front", "Skipping…")."""
        self.note.setText(note or "")                       # amber: reading is held
        self.note_row.setVisible(bool(note))
        self.text.setVisible(not note)

    def _sync_hover(self):
        for name in self.HOVER_ONLY:
            # Not reading: the reading switch is the one thing to press, keep it shown.
            keep = name == "toggle" and not self.reading
            self.buttons[name].setVisible(keep)

    def enterEvent(self, e):
        self.hover = True
        self._sync_hover()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        self._sync_hover()
        super().leaveEvent(e)

    def menu_items(self) -> list:
        """Every control, for the right-click menu: (text, action) or (None, None)."""
        return [("Stop reading" if self.reading else "Start reading", "toggle"),
                ("Resume" if self.paused else "Pause", "pause"),
                ("Replay the last line", "replay"),
                ("Stop the voice", "stop"),
                ("Auto-advance off" if self.auto else "Auto-advance on", "auto"),
                ("Unmute" if self.muted else "Mute", "mute"),
                (None, None),
                ("Open VN Reader", "open"), ("Hide mini-player", "hide"), (None, None),
                ("Quit VN Reader", "quit")]

    def _menu(self, at: QPoint):
        m = QMenu(self)
        for text, name in self.menu_items():
            if text is None:
                m.addSeparator()
            else:
                a = m.addAction(text, lambda n=name: self._fire(n))
                if name == "pause":
                    a.setEnabled(self.reading)
                key = self.key_for({"auto": "advance"}.get(name, name))
                if key:                                  # the hotkey, on the right
                    from PySide6.QtGui import QKeySequence
                    a.setShortcut(QKeySequence(key))
                    a.setShortcutVisibleInContextMenu(True)
        m.exec(at)

    # ------------------------------------------------------------ paint
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(SHADOW, SHADOW, W, H)
        light = theme.MODE == "light"
        for grow, a in ((10, 10 if light else 26), (6, 16 if light else 40),
                        (3, 22 if light else 60)):                 # soft shadow
            path = QPainterPath()
            path.addRoundedRect(r.adjusted(-grow / 2, -grow / 3, grow / 2, grow), RADIUS + grow,
                                RADIUS + grow)
            p.fillPath(path, QColor(0, 0, 0, a))
        bg = QColor(theme.PANEL if light else theme.CARD)
        bg.setAlphaF(0.97)
        path = QPainterPath()
        path.addRoundedRect(r, RADIUS, RADIUS)
        p.fillPath(path, bg)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawPath(path)
