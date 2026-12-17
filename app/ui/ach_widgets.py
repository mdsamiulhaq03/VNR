"""Achievement pieces shared by the Achievements page, the Games › Achievements tab and
the unlock card: the medallion (the icon in a rarity-coloured ring), the card and the
detail panel. Cards are painted, not built from labels: the page can hold a few hundred
and must stay quick to build and theme."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..achievements import defs
from . import theme
from .components import Popover, ValueBar, label


def _day(ts: float | None) -> str:
    return time.strftime("%d %b %Y", time.localtime(ts)).lstrip("0") if ts else ""


def rarity_colour(r: str, alpha: float = 1.0) -> QColor:
    c = QColor(theme.rarity(r))
    c.setAlphaF(alpha)
    return c


def _font(size: float, weight=QFont.Normal, head: bool = False) -> QFont:
    f = QFont(theme.HEAD if head else theme.SANS)
    f.setPixelSize(int(size))
    f.setWeight(weight)
    return f


def paint_medallion(p: QPainter, box: QRectF, icon: str, rarity: str, earned: bool,
                    masked: bool = False, sweep: float | None = None,
                    glow: float = 0.0) -> None:
    """The round badge. earned: filled with the rarity colour; locked: a quiet ring.
    sweep (0-1): a band of light crossing it (the unlock card). glow (0-1): a halo."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(theme.rarity(rarity))
    r = box.width() / 2
    centre = box.center()
    if earned and glow > 0:
        g = QRadialGradient(centre, r * 1.45)
        halo = QColor(c)
        halo.setAlphaF(0.45 * glow)
        g.setColorAt(0.55, halo)
        halo.setAlphaF(0.0)
        g.setColorAt(1.0, halo)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(centre, r * 1.45, r * 1.45)
    disc = box.adjusted(2, 2, -2, -2)
    if earned:
        grad = QLinearGradient(disc.topLeft(), disc.bottomRight())
        grad.setColorAt(0.0, c.lighter(125))
        grad.setColorAt(1.0, c.darker(135))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(disc)
        ring = QColor(c.lighter(150))
        ring.setAlphaF(0.9)
        p.setPen(QPen(ring, max(1.5, r * 0.07)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(disc.adjusted(r * 0.12, r * 0.12, -r * 0.12, -r * 0.12))
        icon_col = "#FFFFFF" if theme.MODE == "light" or rarity != "legendary" else "#2A1800"
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.CHIP))
        p.drawEllipse(disc)
        pen = QPen(QColor(theme.BORDER_HOVER), 1.5, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(disc)
        icon_col = theme.TEXT_3
    size = int(r * (0.9 if not masked else 0.8))
    pm = theme.pixmap("lock" if masked else icon, icon_col, size, 2.0)
    p.drawPixmap(QPointF(centre.x() - size / 2, centre.y() - size / 2), pm)
    if earned and sweep is not None and 0.0 < sweep < 1.0:
        clip = QPainterPath()
        clip.addEllipse(disc)
        p.setClipPath(clip)
        x = disc.left() - disc.width() + sweep * disc.width() * 3
        band = QLinearGradient(QPointF(x, disc.top()), QPointF(x + disc.width() * 0.6,
                                                               disc.bottom()))
        w = QColor(255, 255, 255, 0)
        band.setColorAt(0.0, w)
        w.setAlpha(150)
        band.setColorAt(0.5, w)
        w.setAlpha(0)
        band.setColorAt(1.0, w)
        p.setPen(Qt.NoPen)
        p.setBrush(band)
        p.drawRect(disc)
    p.restore()


class Medallion(QWidget):
    def __init__(self, item, size: int = 72):
        super().__init__()
        self.item = item
        self.sweep: float | None = None
        self.glow = 0.0
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        a = self.item.ach
        m = self.width() * 0.14
        paint_medallion(QPainter(self), QRectF(self.rect()).adjusted(m, m, -m, -m), a.icon,
                        a.rarity, self.item.earned, self.item.masked, self.sweep, self.glow)


def _pill(p: QPainter, right: float, top: float, text: str, colour: QColor) -> float:
    """A small rarity pill ending at `right`; returns its left edge."""
    f = _font(10, QFont.Bold)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
    p.setFont(f)
    w = QFontMetrics(f).horizontalAdvance(text) + 14
    r = QRectF(right - w, top, w, 18)
    bg = QColor(colour)
    bg.setAlphaF(0.14)
    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(r, 9, 9)
    p.setPen(colour)
    p.drawText(r, Qt.AlignCenter, text)
    return r.left()


class AchCard(QWidget):
    """One achievement (a Progress from app/achievements/engine.py), painted."""
    clicked = Signal(object)

    H = 132

    def __init__(self, item, show_game: bool = True):
        super().__init__()
        self.item, self.show_game = item, show_game
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setMinimumHeight(self.H)
        self.setAttribute(Qt.WA_Hover, True)
        a = item.ach
        if item.masked:
            name = "Hidden achievement, locked"
        else:
            state = (f"unlocked {_day(item.when)}" if item.earned
                     else f"locked, {item.text()}")
            name = f"{a.title}: {a.desc}. {defs.RARITY_LABEL[a.rarity]}, {state}"
        self.setAccessibleName(name)
        self.setToolTip("" if item.masked else a.desc)

    def sizeHint(self):                                # noqa: N802
        return QSize(260, self.H)

    def hasHeightForWidth(self):                       # noqa: N802
        return True

    def heightForWidth(self, _w):                      # noqa: N802
        return self.H

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.item)
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.item)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        it, a = self.item, self.item.ach
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        rc = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        col = rarity_colour(a.rarity)
        # card
        p.setPen(QPen(QColor(theme.BORDER_HOVER if self._hover or self.hasFocus()
                             else theme.BORDER), 1))
        p.setBrush(QColor(theme.HOVER if self._hover else theme.CARD))
        if it.earned:
            g = QLinearGradient(rc.topLeft(), rc.bottomLeft())
            g.setColorAt(0.0, rarity_colour(a.rarity, 0.16 if self._hover else 0.11))
            g.setColorAt(0.7, QColor(theme.HOVER if self._hover else theme.CARD))
            p.setBrush(g)
            p.setPen(QPen(rarity_colour(a.rarity, 0.55), 1))
        p.drawRoundedRect(rc, 14, 14)
        if it.earned:                                   # a rarity line along the top
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(rc.left() + 16, rc.top(), rc.width() - 32, 2.5), 1, 1)
        # medallion
        paint_medallion(p, QRectF(16, 16, 52, 52), a.icon, a.rarity, it.earned, it.masked)
        x0, right = 82.0, rc.right() - 14
        # rarity pill
        pl = _pill(p, right, 15, "???" if it.masked else defs.RARITY_LABEL[a.rarity].upper(),
                   col if (it.earned or not it.masked) else QColor(theme.TEXT_3))
        # title + description
        p.setFont(_font(14.5, QFont.DemiBold, head=True))
        p.setPen(QColor(theme.TEXT if (it.earned or not it.masked) else theme.TEXT_2))
        title = "Hidden achievement" if it.masked else a.title
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(x0, 14, pl - x0 - 8, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(title, Qt.ElideRight, int(pl - x0 - 8)))
        p.setFont(_font(12.5))
        p.setPen(QColor(theme.TEXT_2))
        desc = "Keep reading to discover it." if it.masked else a.desc
        fm = QFontMetrics(p.font())
        dw = int(right - x0)
        lines = self._wrap(desc, fm, dw, 2)
        for i, ln in enumerate(lines):
            p.drawText(QRectF(x0, 38 + i * 17, dw, 17), Qt.AlignLeft | Qt.AlignVCenter, ln)
        # meta line: the game (or the category) on the left, XP or progress on the right
        p.setFont(_font(11.5))
        p.setPen(QColor(theme.TEXT_3))
        meta = it.game if (self.show_game and it.game) else defs.CATEGORY_LABEL[a.category]
        fm = QFontMetrics(p.font())
        ry = rc.bottom() - 40
        right_txt = f"+{a.xp} XP" if it.earned else ("" if it.masked else it.text())
        rw = fm.horizontalAdvance(right_txt) + 4
        p.drawText(QRectF(16, ry, rc.width() - 32 - rw - 8, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(meta, Qt.ElideRight, int(rc.width() - 32 - rw - 8)))
        if right_txt:
            p.setPen(col if it.earned else QColor(theme.TEXT_2))
            if it.earned:
                p.setFont(_font(11.5, QFont.Bold))
            p.drawText(QRectF(right - rw, ry, rw, 16), Qt.AlignRight | Qt.AlignVCenter,
                       right_txt)
        # bottom: the date it was unlocked, or how far along it is
        by = rc.bottom() - 18
        if it.earned:
            pm = theme.pixmap("circle-check", theme.rarity(a.rarity), 13)
            p.drawPixmap(QPointF(16, by - 4), pm)
            p.setFont(_font(11.5))
            p.setPen(QColor(theme.TEXT_2))
            when = _day(it.when)
            p.drawText(QRectF(34, by - 6, rc.width() - 50, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       f"Unlocked {when}" if when else "Unlocked")
        elif not it.masked:
            track = QRectF(16, by, rc.width() - 32, 6)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.TRACK))
            p.drawRoundedRect(track, 3, 3)
            if it.fraction > 0:
                p.setBrush(col)
                p.drawRoundedRect(QRectF(track.left(), track.top(),
                                         max(6.0, track.width() * it.fraction), 6), 3, 3)

    @staticmethod
    def _wrap(text: str, fm: QFontMetrics, width: int, max_lines: int) -> list[str]:
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if fm.horizontalAdvance(t) <= width or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) > max_lines:
            rest = " ".join(lines[max_lines - 1:])
            lines = lines[:max_lines - 1] + [fm.elidedText(rest, Qt.ElideRight, width)]
        return lines


def detail(item, parent: QWidget, anchor: QWidget | None = None, tracked_since: float = 0):
    """The detail panel for one achievement, as a popover under its card."""
    a = item.ach
    pop = Popover(parent)
    pop.setObjectName("popover")
    pop.setFixedWidth(360)
    pop.lay.setContentsMargins(18, 16, 18, 16)
    pop.lay.setSpacing(10)
    top = QHBoxLayout()
    top.setSpacing(14)
    med = Medallion(item, 84)
    med.glow = 0.6 if item.earned else 0.0
    top.addWidget(med, 0, Qt.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(4)
    t = label("Hidden achievement" if item.masked else a.title, "popupName", wrap=True)
    col.addWidget(t)
    tag = label(f"{defs.RARITY_LABEL[a.rarity]}  ·  {a.xp} XP  ·  "
                f"{defs.CATEGORY_LABEL[a.category]}", "footnote")
    tag.setStyleSheet(f"color: {theme.rarity(a.rarity)}; font-weight: 600;")
    col.addWidget(tag)
    if item.game:
        col.addWidget(label(item.game, "footnote"))
    col.addStretch(1)
    top.addLayout(col, 1)
    pop.lay.addLayout(top)
    pop.lay.addWidget(label("Keep reading to discover this one." if item.masked else a.desc,
                            "", wrap=True))
    if item.earned:
        u = item.unlock or {}
        reached, at = u.get("reached"), u.get("at")
        if reached:
            pop.lay.addWidget(label(f"Reached {_day(reached)}", "footnote"))
        if at and (not reached or _day(at) != _day(reached)):
            pop.lay.addWidget(label(f"Unlocked {_day(at)}"
                                    + ("" if reached else " (earned before tracking)"),
                                    "footnote"))
    elif not item.masked:
        pop.lay.addWidget(label(item.text(), "footnote"))
        bar = ValueBar(item.fraction, 6, "ACCENT")
        pop.lay.addWidget(bar)
    if a.metric in defs.TRACKED and tracked_since and not item.masked:
        pop.lay.addWidget(label(f"Counted since {_day(tracked_since)}, when achievements "
                                "were added.", "footnote", wrap=True))
    fam = defs.family_of(a)
    if len(fam) > 1 and not item.masked:
        pop.lay.addWidget(label("TIERS", "overline"))
        for x in fam:
            row = QHBoxLayout()
            row.setSpacing(8)
            done = x.goal <= item.value or (x is a and item.earned)
            from .components import IconLabel
            row.addWidget(IconLabel("circle-check" if done else "circle",
                                    theme.rarity(x.rarity) if done else "TEXT_3", 13))
            name = label(x.title, "" if x is a else "footnote")
            if x is a:
                name.setStyleSheet("font-weight: 700;")
            row.addWidget(name, 1)
            row.addWidget(label(defs.fmt(x.metric, x.goal), "footnote"))
            pop.lay.addLayout(row)
    if anchor is not None:
        pop.open_below(anchor)
    return pop


def sweep_ease(t: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))
