"""Floating control bubble: a round "chat head" that stays on top of the game.

Drag it anywhere (it snaps to the nearest screen edge), click it for the essential controls,
double-click to open VN Reader, right-click for more. Clicking it never takes focus away from
the game, and the OCR screen capture never sees it.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QWidget

from .. import winapi
from . import theme
from .components import button, icon_button, vline

_FLAGS = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
          | Qt.WindowDoesNotAcceptFocus)


def _overlay(w: QWidget):
    """Frameless, top-most, translucent, never activated, hidden from screen capture."""
    w.setAttribute(Qt.WA_TranslucentBackground)
    w.setAttribute(Qt.WA_ShowWithoutActivating)
    w.setAttribute(Qt.WA_AlwaysShowToolTips)     # tooltips even though we're never "active"
    winapi.make_overlay(int(w.winId()))


class ControlPill(QWidget):
    """The row of controls that opens beside the bubble."""

    HIDE_MS = 6000

    def __init__(self, actions: dict[str, Callable[[], None]], key_for: Callable[[str], str]):
        super().__init__(None, _FLAGS)
        self.actions, self.key_for = actions, key_for
        _overlay(self)
        frame = QFrame(self)
        frame.setObjectName("chatPill")
        frame.setAttribute(Qt.WA_StyledBackground, True)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(12, 4, 6, 4)
        lay.setSpacing(2)
        # who is speaking (the canvas pill: "Lora? · on the phone")
        self.who = QLabel("")
        self.who.setObjectName("pillWho")
        self.who.hide()
        lay.addWidget(self.who)
        self.who_sep = vline()
        self.who_sep.hide()
        lay.addWidget(self.who_sep)

        self.note = QLabel("")
        self.note.setObjectName("footnote")
        self.note.hide()
        lay.addWidget(self.note)
        self.b_resume = button("Resume", kind="link", tip="Read on anyway",
                               slot=lambda: self._fire("resume"))
        self.b_resume.setFocusPolicy(Qt.NoFocus)
        self.b_resume.hide()
        lay.addWidget(self.b_resume)
        self.buttons: dict = {}
        spec = [("toggle", "power", False), ("pause", "pause", False),
                ("stop", "square", False), ("replay", "rotate-ccw", False),
                ("skip", "skip-forward", False), None,
                ("auto", "chevrons-right", True), ("mute", "volume-2", True), None,
                ("face", "camera", False), ("open", "external-link", False)]
        for item in spec:
            if item is None:
                lay.addWidget(vline())
                continue
            name, ic, checkable = item
            b = icon_button(ic, checkable=checkable)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _c=False, n=name: self._fire(n))
            lay.addWidget(b)
            self.buttons[name] = b

        self._timer = QTimer(self, singleShot=True, interval=self.HIDE_MS, timeout=self.hide)
        self.set_state(False, False, False, False)
        self.adjustSize()

    def _fire(self, name: str):
        fn = self.actions.get(name)
        if fn:
            fn()
        if name == "open":
            self.hide()
        else:
            self._timer.start()

    def _tip(self, text: str, action: str) -> str:
        k = self.key_for(action)
        return f"{text}   {k}" if k else text

    @staticmethod
    def _icon(b, name: str):
        b.setIcon(theme.icon(name, "TEXT_2", 16, active="TEXT"))

    def set_state(self, reading: bool, paused: bool, auto: bool, muted: bool):
        b = self.buttons
        b["toggle"].setIcon(theme.icon("power", "OK" if reading else "TEXT_2", 16,
                                       active="TEXT"))
        b["toggle"].setToolTip(self._tip("Stop reading" if reading else "Start reading",
                                         "toggle"))
        self._icon(b["pause"], "play" if paused else "pause")
        b["pause"].setToolTip(self._tip("Resume" if paused else "Pause", "pause"))
        b["replay"].setToolTip(self._tip("Replay last line", "replay"))
        b["stop"].setToolTip(self._tip("Stop speaking", "stop"))
        b["skip"].setToolTip("Skip this line: stop its voice and go to the next line")
        for name, on, tip in (("auto", auto, "Auto-advance"), ("mute", muted, "Mute")):
            b[name].blockSignals(True)
            b[name].setChecked(on)
            b[name].blockSignals(False)
            b[name].setToolTip(self._tip(f"{tip}: {'on' if on else 'off'}",
                                         "advance" if name == "auto" else ""))
        self._icon(b["mute"], "volume-x" if muted else "volume-2")
        b["face"].setToolTip(self._tip("Screenshot: the speaker's face becomes their "
                                       "portrait", "face"))
        b["open"].setToolTip("Open VN Reader")

    def set_who(self, text: str):
        self.who.setText(text)
        self.who.setVisible(bool(text))
        self.who_sep.setVisible(bool(text))
        self.adjustSize()

    def set_note(self, note: str):
        self.note.setText(f"  {note}" if note else "")
        self.note.setVisible(bool(note))
        self.b_resume.setVisible(bool(note))
        self.adjustSize()

    def popup_beside(self, g: QRect):
        """Open next to the bubble's window geometry, on the side facing the screen."""
        self.adjustSize()
        scr = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
        ag = scr.availableGeometry()
        gap = 2
        if g.center().x() > ag.center().x():
            x = g.left() + ChatHead.PAD - self.width() - gap
        else:
            x = g.right() - ChatHead.PAD + gap
        y = g.center().y() - self.height() // 2
        x = max(ag.left(), min(x, ag.right() - self.width() + 1))
        y = max(ag.top(), min(y, ag.bottom() - self.height() + 1))
        self.move(x, y)
        self.show()
        winapi.keep_topmost(int(self.winId()))
        self._timer.start()

    def enterEvent(self, e):
        self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._timer.start()
        super().leaveEvent(e)


class ChatHead(QWidget):
    """The bubble. `actions`: toggle, pause, replay, stop, auto, mute, open, hide, quit.
    `on_moved(pos)` is called with the new top-left [x, y] after a drag."""

    SIZE = 56          # circle diameter
    PAD = 8            # room around the circle for the speaking ring
    EDGE = 4           # gap between the window and the screen edge when snapped

    def __init__(self, actions: dict[str, Callable[[], None]], icon_path: str,
                 key_for: Callable[[str], str] = lambda _a: "",
                 on_moved: Callable[[list[int]], None] = lambda _p: None):
        super().__init__(None, _FLAGS)
        self.actions, self.on_moved = actions, on_moved
        _overlay(self)
        side = self.SIZE + 2 * self.PAD
        self.setFixedSize(side, side)
        self.setCursor(Qt.PointingHandCursor)
        self._logo = QPixmap(icon_path)
        self.reading = self.paused = self.auto = self.muted = False
        self.speaker = ""
        self.ring = theme.TEXT_2
        self._level = 0.0
        self._press: QPoint | None = None
        self._start = QPoint()
        self._dragging = False
        self._anim: QPropertyAnimation | None = None
        self.pill = ControlPill(actions, key_for)
        self._progress = 0.0
        self._effect = ""
        self._top_timer = QTimer(self, interval=1500, timeout=self._stay_on_top)
        self._update_tip()

    # ------------------------------------------------------------ state
    def update_state(self, reading: bool, paused: bool, auto: bool, muted: bool,
                     speaker: str | None = None, ring: str | None = None,
                     busy: bool | None = None):
        self.reading, self.paused, self.auto, self.muted = reading, paused, auto, muted
        if speaker is not None:
            self.speaker = speaker
            self._sync_who()
        if ring is not None:
            self.ring = ring or theme.TEXT_2
        if busy is not None:
            self.set_busy(busy)
        self.pill.set_state(reading, paused, auto, muted)
        self._update_tip()
        self.update()

    def _sync_who(self):
        self.pill.set_who(" · ".join(x for x in (self.speaker, self._effect) if x))

    def set_line(self, _html: str, effect: str = ""):
        """The line being read (the pill shows who, and a phone / radio sound)."""
        if effect != self._effect:
            self._effect = effect
            self._sync_who()

    def set_progress(self, frac: float):
        """How far into the line the voice is: a thin ring around the bubble."""
        frac = max(0.0, min(1.0, float(frac or 0.0)))
        if abs(frac - self._progress) > 0.005:
            self._progress = frac
            self.update()

    def set_face(self, image: str | None):
        """The speaker's portrait for the bubble (None: the app logo)."""
        pm = QPixmap(image) if image else QPixmap()
        self._face = None if pm.isNull() else pm
        self.update()

    def set_busy(self, on: bool):
        """The speaker's voice is being made (first time only): an arc turns around."""
        if on == getattr(self, "busy", False):
            return
        self.busy = on
        if not hasattr(self, "_spin"):
            self._phase = 0
            self._spin = QTimer(self, interval=40, timeout=self._turn)
        if on and not theme.reduced_motion():
            self._spin.start()
        else:
            self._spin.stop()
        self._update_tip()
        self.update()

    def _turn(self):
        self._phase = (self._phase + 14) % 360
        self.update()

    def set_note(self, note: str):
        """Why reading is held: shown in the pill when the user opens it. The pill never
        opens by itself (it would pop over the game on every skip / alt-tab); meanwhile
        the bubble's tooltip and amber status dot carry the note."""
        if note == getattr(self, "_note", ""):
            return
        self._note = note
        self.pill.set_note(note)
        self._update_tip()
        self.update()

    def set_level(self, level: float):
        """Voice loudness (0..1, like Player.level). Drives the pulsing ring."""
        v = min(1.0, level * 6)
        v = max(v, self._level * 0.6)          # fall off smoothly between lines
        if abs(v - self._level) > 0.01 or (v == 0) != (self._level == 0):
            self._level = v if v > 0.02 else 0.0
            self.update()

    def _update_tip(self):
        state = "Paused" if self.paused else ("Reading" if self.reading else "Stopped")
        who = f" · {self.speaker}" if self.speaker else ""
        if getattr(self, "busy", False):
            who += " (making the voice, first time only)"
        if getattr(self, "_note", ""):
            who += f"\n{self._note}"
        self.setToolTip(f"VN Reader · {state}{who}\nClick: controls · Drag: move · "
                        "Double-click: open · Right-click: more")

    # ------------------------------------------------------------ show / place
    def place(self, pos: list[int] | None):
        """Put the bubble at a saved top-left, or at the right edge a third of the way down
        the main screen. Always ends up fully on a screen, snapped to an edge."""
        if pos and len(pos) == 2 and QGuiApplication.screenAt(
                QPoint(pos[0] + self.width() // 2, pos[1] + self.height() // 2)):
            self.move(int(pos[0]), int(pos[1]))
        else:
            ag = QGuiApplication.primaryScreen().availableGeometry()
            self.move(ag.right() - self.width(), ag.top() + ag.height() // 3)
        self.snap(animate=False, notify=False)

    def set_capture_hidden(self, hidden: bool):
        """Seen by screen sharing / screenshots or not (the bubble and its controls)."""
        for w in (self, self.pill):
            winapi.set_capture_hidden(int(w.winId()), hidden)

    def set_shown(self, on: bool):
        if on:
            self.show()
            self._stay_on_top()
            self._top_timer.start()
        else:
            self._top_timer.stop()
            self.pill.hide()
            self.hide()

    def _stay_on_top(self):
        if self.isVisible():
            winapi.keep_topmost(int(self.winId()))
            if self.pill.isVisible():
                winapi.keep_topmost(int(self.pill.winId()))

    def snap_target(self) -> QPoint:
        """Where a release at the current position ends up: the nearest left/right edge of
        that screen, kept inside it vertically."""
        c = self.frameGeometry().center()
        scr = QGuiApplication.screenAt(c) or QGuiApplication.primaryScreen()
        ag = scr.availableGeometry()
        if c.x() < ag.center().x():
            x = ag.left() + self.EDGE
        else:
            x = ag.right() - self.width() - self.EDGE + 1
        y = max(ag.top() + self.EDGE, min(self.y(), ag.bottom() - self.height() - self.EDGE + 1))
        return QPoint(x, y)

    def snap(self, animate: bool = True, notify: bool = True):
        target = self.snap_target()
        if self._anim:
            self._anim.stop()
        if animate and target != self.pos():
            self._anim = QPropertyAnimation(self, b"pos", self)
            self._anim.setDuration(180)
            self._anim.setEasingCurve(QEasingCurve.OutCubic)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self.move(target)
        if notify:
            self.on_moved([target.x(), target.y()])

    def toggle_pill(self):
        if self.pill.isVisible():
            self.pill.hide()
        else:
            self.pill.popup_beside(self.frameGeometry())

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._start = self.pos()
            self._dragging = False
        elif e.button() == Qt.RightButton:
            self._menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press is None:
            return
        d = e.globalPosition().toPoint() - self._press
        if not self._dragging and d.manhattanLength() >= QApplication.startDragDistance():
            self._dragging = True
            self.pill.hide()
            if self._anim:
                self._anim.stop()
        if self._dragging:
            self.move(self._start + d)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return
        self._press = None
        if self._dragging:
            self._dragging = False
            self.snap()
        else:
            self.toggle_pill()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.pill.hide()
            self._fire("open")

    def _fire(self, name: str):
        fn = self.actions.get(name)
        if fn:
            fn()

    def _menu(self, at: QPoint):
        m = QMenu(self)
        for text, name in (("Open VN Reader", "open"), ("Hide bubble", "hide"), (None, None),
                           ("Quit VN Reader", "quit")):
            if text is None:
                m.addSeparator()
            else:
                m.addAction(QAction(text, m, triggered=lambda _c=False, n=name: self._fire(n)))
        self.pill.hide()
        m.exec(at)

    # ------------------------------------------------------------ paint
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s, pad = self.SIZE, self.PAD
        circle = QRectF(pad, pad, s, s)

        # Speaking ring: grows and brightens with the voice.
        if self._level > 0:
            col = QColor(self.ring)
            col.setAlphaF(0.35 + 0.55 * self._level)
            w = 2.0 + 4.0 * self._level
            p.setPen(QPen(col, w))
            p.setBrush(Qt.NoBrush)
            grow = 1.5 + w / 2
            p.drawEllipse(circle.adjusted(-grow, -grow, grow, grow))

        # The line's progress: a thin accent arc around the bubble (the canvas ring).
        if self._progress > 0 and self.reading:
            track = QColor(theme.BORDER_HOVER)
            p.setPen(QPen(track, 2.5))
            p.setBrush(Qt.NoBrush)
            ring = circle.adjusted(-4, -4, 4, 4)
            p.drawEllipse(ring)
            pen = QPen(QColor(theme.ACCENT), 2.5)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(ring, 90 * 16, -int(self._progress * 360 * 16))

        # Making the speaker's voice: a turning accent arc just outside the body.
        if getattr(self, "busy", False):
            pen = QPen(QColor(theme.ACCENT), 3)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            spin = self._spin.isActive()
            p.drawArc(circle.adjusted(-4, -4, 4, 4), -self._phase * 16,
                      (110 if spin else 300) * 16)

        # Soft shadow + body.
        light = theme.MODE == "light"
        p.setPen(Qt.NoPen)
        for grow, a in ((3.0, 10 if light else 30), (1.5, 22 if light else 60)):
            p.setBrush(QColor(0, 0, 0, a))
            p.drawEllipse(circle.adjusted(-grow, -grow + 2, grow, grow + 2))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor(theme.PANEL if light else theme.ELEVATED))
        p.drawEllipse(circle)

        # The speaker's portrait while reading (else the app logo), clipped to the circle.
        face = getattr(self, "_face", None)
        if face is not None and not face.isNull() and self.reading:
            path = QPainterPath()
            path.addEllipse(circle.adjusted(1, 1, -1, -1))
            p.save()
            p.setClipPath(path)
            k = max(circle.width() / face.width(), circle.height() / face.height())
            fw, fh = face.width() * k, face.height() * k
            p.drawPixmap(QRectF(circle.center().x() - fw / 2, circle.top(), fw, fh), face,
                         QRectF(face.rect()))
            p.restore()
        elif not self._logo.isNull():
            inner = circle.adjusted(9, 9, -9, -9)
            path = QPainterPath()
            path.addEllipse(circle.adjusted(1, 1, -1, -1))
            p.save()
            p.setClipPath(path)
            pm = self._logo.scaled(int(inner.width() * self.devicePixelRatioF()),
                                   int(inner.height() * self.devicePixelRatioF()),
                                   Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            p.drawPixmap(inner.topLeft(), pm)
            p.restore()

        # Status dot: green reading, amber paused, grey stopped.
        held = self.reading and (self.paused or getattr(self, "_note", ""))
        dot = theme.WARN if held else (
            theme.OK if self.reading else theme.TEXT_3)
        d = 16
        r = QRectF(pad + s - d + 1, pad + s - d + 1, d, d)
        p.setPen(QPen(QColor(theme.BG), 2.5))
        p.setBrush(QColor(dot))
        p.drawEllipse(r)
        # ...and a shape in it, so the state never rests on colour alone:
        # ▶ reading, ❚❚ paused, ■ stopped.
        c = r.center()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BG))
        if held:
            p.drawRect(QRectF(c.x() - 3, c.y() - 3, 2, 6))
            p.drawRect(QRectF(c.x() + 1, c.y() - 3, 2, 6))
        elif self.reading:
            tri = QPainterPath()
            tri.moveTo(c.x() - 2, c.y() - 3.5)
            tri.lineTo(c.x() + 3.5, c.y())
            tri.lineTo(c.x() - 2, c.y() + 3.5)
            tri.closeSubpath()
            p.drawPath(tri)
        else:
            p.drawRect(QRectF(c.x() - 2.5, c.y() - 2.5, 5, 5))
