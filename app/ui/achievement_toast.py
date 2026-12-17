"""The card that slides in when an achievement unlocks.

Over the game's corner (frameless, top-most, never takes focus, hidden from screen
capture: like the new-character popup), or over VN Reader's own window when that's in
front. One card at a time; when several unlock at once, the first three get their own
card and the rest one "+N more" card. Clicking a card opens it on the Achievements page.
Animations follow theme.motion() (none with reduced motion)."""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, Qt,
                            QTimer, QVariantAnimation)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..achievements import defs
from . import theme
from .ach_widgets import _font, paint_medallion
from .chat_head import _FLAGS, _overlay


class UnlockCard(QWidget):
    SHOW_MS = 5200
    WIDTH, HEIGHT = 392, 104
    MARGIN = 20
    SLIDE = 24
    SINGLE = 3                         # cards of their own before "+N more"

    def __init__(self, anchor: Callable[[], QRect | None] = lambda: None,
                 on_open: Callable[[str], None] = lambda key: None,
                 on_shown: Callable[[list[str]], None] = lambda keys: None):
        super().__init__(None, _FLAGS)
        self.anchor, self.on_open, self.on_shown = anchor, on_open, on_shown
        _overlay(self)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.queue: list = []
        self._shown_count = 0             # in this burst (resets when the queue empties)
        self.items: list = []             # what the card shows now (1, or the "+N" batch)
        self.sweep: float | None = None
        self.glow = 0.0
        self.xp_shown = 0
        self._timer = QTimer(self, singleShot=True, timeout=self._leave)
        self._anims: list = []
        self._closing = False

    # ------------------------------------------------------------ queue
    def push(self, items: list) -> None:
        self.queue.extend(items)
        if not self.isVisible():
            self._next()

    def _next(self):
        if not self.queue:
            self._shown_count = 0
            return
        if self._shown_count >= self.SINGLE and len(self.queue) > 1:
            self.items, self.queue = list(self.queue), []
        else:
            self.items = [self.queue.pop(0)]
        self._shown_count += 1
        self._enter()

    @property
    def batch(self) -> bool:
        return len(self.items) > 1

    def title(self) -> str:
        if self.batch:
            return f"+{len(self.items)} more achievements"
        return self.items[0].ach.title if self.items else ""

    def xp(self) -> int:
        return sum(p.ach.xp for p in self.items)

    # ------------------------------------------------------------ show / hide
    def _target(self) -> QPoint:
        area = None
        try:
            area = self.anchor()
        except Exception:
            area = None
        scr = QGuiApplication.primaryScreen()
        if area is not None and area.width() > 0:
            scr = QGuiApplication.screenAt(area.center()) or scr
        avail = scr.availableGeometry()
        box = area.intersected(avail) if area is not None and area.width() > 0 else avail
        if box.isEmpty():
            box = avail
        x = box.right() - self.width() - self.MARGIN
        y = box.bottom() - self.height() - self.MARGIN
        return QPoint(max(avail.left(), x), max(avail.top(), y))

    def _anim(self, a):
        self._anims.append(a)
        a.finished.connect(lambda a=a: a in self._anims and self._anims.remove(a))
        a.start()
        return a

    def _stop_anims(self):
        for a in list(self._anims):
            a.stop()
        self._anims.clear()

    def _enter(self):
        self._stop_anims()
        self._closing = False
        end = self._target()
        ms = theme.motion(320)
        top = self.items[0] if self.items else None
        rar = max((p.ach.rarity for p in self.items), key=defs.RARITIES.index) if top else ""
        self.rarity = rar
        a = ", ".join(p.ach.title for p in self.items)
        self.setAccessibleName(f"Achievement unlocked: {a}")
        if ms <= 0:
            self.move(end)
            self.setWindowOpacity(1.0)
            self.sweep, self.glow, self.xp_shown = None, 0.6, self.xp()
            self.show()
        else:
            self.move(end + QPoint(0, self.SLIDE))
            self.setWindowOpacity(0.0)
            self.sweep, self.glow, self.xp_shown = 0.0, 0.0, 0
            self.show()
            op = QPropertyAnimation(self, b"windowOpacity", self)
            op.setDuration(ms)
            op.setStartValue(0.0)
            op.setEndValue(1.0)
            self._anim(op)
            mv = QPropertyAnimation(self, b"pos", self)
            mv.setDuration(ms)
            mv.setStartValue(end + QPoint(0, self.SLIDE))
            mv.setEndValue(end)
            mv.setEasingCurve(QEasingCurve.OutBack)
            self._anim(mv)
            sw = QVariantAnimation(self)              # the shine across the medallion
            sw.setStartValue(0.0)
            sw.setEndValue(1.0)
            sw.setDuration(1100)
            sw.valueChanged.connect(self._on_sweep)
            QTimer.singleShot(ms, lambda: self.isVisible() and not self._closing
                              and self._anim(sw))
            gl = QVariantAnimation(self)              # the rarity glow, breathing
            gl.setStartValue(0.0)
            gl.setEndValue(1.0)
            gl.setDuration(1800)
            gl.setLoopCount(-1)
            gl.valueChanged.connect(self._on_glow)
            self._anim(gl)
            xp = QVariantAnimation(self)              # +XP counting up
            xp.setStartValue(0)
            xp.setEndValue(self.xp())
            xp.setDuration(900)
            xp.setEasingCurve(QEasingCurve.OutCubic)
            xp.valueChanged.connect(self._on_xp)
            QTimer.singleShot(ms // 2, lambda: self.isVisible() and self._anim(xp))
        self.raise_()
        self._timer.start(self.SHOW_MS)
        self.on_shown([p.key for p in self.items])
        self.update()

    def _on_sweep(self, v):
        self.sweep = float(v) if float(v) < 1.0 else None
        self.update()

    def _on_glow(self, v):
        self.glow = 0.35 + 0.35 * (0.5 - 0.5 * math.cos(2 * math.pi * float(v)))
        self.update()

    def _on_xp(self, v):
        self.xp_shown = int(v)
        self.update()

    def _leave(self):
        if self._closing:
            return
        self._closing = True
        ms = theme.motion(220)
        if ms <= 0:
            self._done()
            return
        op = QPropertyAnimation(self, b"windowOpacity", self)
        op.setDuration(ms)
        op.setStartValue(self.windowOpacity())
        op.setEndValue(0.0)
        op.finished.connect(self._done)
        self._anim(op)

    def _done(self):
        self._stop_anims()
        self.hide()
        self._closing = False
        if self.queue:
            QTimer.singleShot(theme.motion(260) or 1, self._next)
        else:
            self._shown_count = 0

    def dismiss_all(self):
        self.queue.clear()
        self._timer.stop()
        self._stop_anims()
        self.hide()
        self._shown_count = 0

    # ------------------------------------------------------------ input
    def enterEvent(self, e):
        self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e):
        if self.isVisible() and not self._closing:
            self._timer.start(2500)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.items:
            key = self.items[0].key
            self.dismiss_all()
            self.on_open(key)
        elif e.button() == Qt.RightButton:
            self._timer.stop()
            self._leave()
        super().mouseReleaseEvent(e)

    # ------------------------------------------------------------ paint
    def paintEvent(self, _e):
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        rc = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        col = QColor(theme.rarity(self.rarity))
        bg = QColor(theme.PANEL)
        bg.setAlphaF(0.97)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 150), 1.2))
        p.setBrush(bg)
        p.drawRoundedRect(rc, 16, 16)
        # a wash of the rarity colour from the left
        from PySide6.QtGui import QLinearGradient
        g = QLinearGradient(rc.topLeft(), rc.topRight())
        wash = QColor(col)
        wash.setAlphaF(0.20)
        g.setColorAt(0.0, wash)
        wash.setAlphaF(0.0)
        g.setColorAt(0.65, wash)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(rc, 16, 16)
        first = self.items[0]
        icon = "trophy" if self.batch else first.ach.icon
        paint_medallion(p, QRectF(18, 20, 64, 64), icon, self.rarity, True, False,
                        self.sweep, self.glow)
        x0, right = 98.0, rc.right() - 16
        f = _font(10.5, QFont.Bold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        p.setFont(f)
        p.setPen(col)
        over = ("ACHIEVEMENTS UNLOCKED" if self.batch else
                f"{defs.RARITY_LABEL[first.ach.rarity].upper()} ACHIEVEMENT UNLOCKED")
        p.drawText(QRectF(x0, 18, right - x0, 16), Qt.AlignLeft | Qt.AlignVCenter, over)
        # +XP on the right of the title line
        p.setFont(_font(13, QFont.Bold, head=True))
        xp_txt = f"+{self.xp_shown} XP"
        xw = QFontMetrics(p.font()).horizontalAdvance(f"+{self.xp()} XP") + 2
        p.drawText(QRectF(right - xw, 36, xw, 24), Qt.AlignRight | Qt.AlignVCenter, xp_txt)
        p.setPen(QColor(theme.TEXT))
        p.setFont(_font(16, QFont.Bold, head=True))
        fm = QFontMetrics(p.font())
        tw = int(right - x0 - xw - 8)
        p.drawText(QRectF(x0, 36, tw, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(self.title(), Qt.ElideRight, tw))
        p.setPen(QColor(theme.TEXT_2))
        p.setFont(_font(12.5))
        fm = QFontMetrics(p.font())
        if self.batch:
            sub = ", ".join(x.ach.title for x in self.items[:3])
            sub += "…" if len(self.items) > 3 else ""
        else:
            sub = first.ach.desc + (f"  ·  {first.game}" if first.game else "")
        p.drawText(QRectF(x0, 62, right - x0, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(sub, Qt.ElideRight, int(right - x0)))
        # time left, along the bottom edge
        t = self._timer
        frac = (t.remainingTime() / t.interval()) if t.isActive() and t.interval() else 1.0
        if theme.reduced_motion():
            frac = 1.0
        track = QRectF(x0, rc.bottom() - 12, right - x0, 3)
        p.setBrush(QColor(theme.TRACK))
        p.drawRoundedRect(track, 1.5, 1.5)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(track.left(), track.top(), track.width() * max(0.0, frac), 3),
                          1.5, 1.5)
