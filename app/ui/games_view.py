"""Games tab: every game you've played with VN Reader. A list on the left; the
selected game's page on the right (play time, story progress, characters, sessions,
records, milestones, notes)."""
from __future__ import annotations

import threading

import csv
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QEasingCurve, QFileInfo, QRectF, QSize, Qt, QTimer, QUrl,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QGuiApplication, QLinearGradient,
                           QPainter, QPainterPath, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QFileIconProvider, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QScrollArea, QTableWidget,
                               QTableWidgetItem, QToolTip, QVBoxLayout, QWidget)

from .. import covers
from ..config import NARRATOR
from ..game_scripts import renpy_hook
from ..game_scripts.detect import ENGINE_LABEL
from ..playtime import (PlayLog, current_streak, fmt_duration, lines_per_hour,
                        milestone_states, milestones)
from . import theme
from .components import (Banner, ElidedLabel, EmptyState, FlowLayout, GridFlow, StatCard,
                         button, icon_button, label, section)

SOURCE_LABEL = {"auto": "Automatic", "hook": "Game hook (live)", "files": "Script + OCR",
                "ocr": "OCR"}
WORDS_PER_MIN = 150           # speech rate, for "≈ hours of voice"


def _day(ts: float) -> str:
    return time.strftime("%d %b %Y", time.localtime(ts)) if ts else "–"


# ------------------------------------------------------------------ widgets
class DayBars(QWidget):
    """Play time per day as real bars, one per day (a thin baseline on days not played),
    the day under each bar, today in the accent colour; hover a bar for its exact time."""

    LABEL_H = 18

    def __init__(self, name: str = "Play time per day, last 14 days"):
        super().__init__()
        self.days: list[tuple[str, float]] = []
        self.today: date | None = None
        self.top = 0.0                 # fixed scale (e.g. the month's best day); 0 = auto
        self._grow = 1.0               # 0..1 while the bars grow in after a change
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._grew)
        self.setMinimumHeight(130)
        self.setMouseTracking(True)
        self.setAccessibleName(name)

    def set_days(self, days: list[tuple[str, float]], today: date | None = None,
                 top: float = 0.0, animate: bool = False):
        self.days = days
        self.today = today
        self.top = top
        ms = theme.motion(220) if animate else 0
        self._anim.stop()
        if ms:
            self._grow = 0.0
            self._anim.setDuration(ms)
            self._anim.start()
        else:
            self._grow = 1.0
        self.update()

    def _grew(self, v):
        self._grow = float(v)
        self.update()

    def _bar_rects(self):
        n = max(1, len(self.days))
        w, h = self.width(), self.height() - self.LABEL_H - 4
        gap = 8 if w / n > 30 else 4
        bw = max(4.0, (w - gap * (n - 1)) / n)
        top = self.top or max((s for _, s in self.days), default=0) or 1
        for i, (_d, s) in enumerate(self.days):
            bh = max(3.0, (h - 6) * min(1.0, s / top) * self._grow) if s > 0 else 2.0
            yield i, QRectF(i * (bw + gap), h - bh, bw, bh)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        today = (self.today or date.today()).isoformat()
        f = QFont(theme.SANS)
        f.setPixelSize(theme.FS_XS)
        p.setFont(f)
        rects = list(self._bar_rects())
        narrow = rects and rects[0][1].width() < 22
        for i, r in rects:
            d, s = self.days[i]
            is_today = d == today
            future = d > today
            p.setPen(Qt.NoPen)
            col = QColor(theme.ACCENT if is_today else theme.TEXT_3)
            if s <= 0:
                col = QColor(theme.BORDER if future else theme.BORDER_HOVER)  # not played
            p.setBrush(col)
            p.drawRoundedRect(r, 3, 3)
            if narrow and i % 2 and not is_today:
                continue                               # every other label when tight
            day = datetime.fromisoformat(d)
            text = "Today" if is_today and not narrow else str(day.day)
            p.setPen(QColor(theme.ACCENT if is_today else
                            theme.TEXT_3 if future else theme.TEXT_2))
            p.drawText(QRectF(r.left() - 8, self.height() - self.LABEL_H, r.width() + 16,
                              self.LABEL_H), Qt.AlignHCenter | Qt.AlignBottom, text)

    def mouseMoveEvent(self, e):
        for i, r in self._bar_rects():
            if r.left() <= e.position().x() <= r.right():
                d, s = self.days[i]
                future = d > (self.today or date.today()).isoformat()
                QToolTip.showText(e.globalPosition().toPoint(),
                                  f"{datetime.fromisoformat(d).strftime('%a %d %b')}: "
                                  f"{fmt_duration(s, short=False) if s else 'not yet' if future else 'not played'}",
                                  self)
                return
        QToolTip.hideText()


class PlayTimeHistory(QWidget):
    """Play time per day for any month, 10 days at a time: a month picker, ‹ › to step
    through the month (and on into the next/previous month), the month's total. Opens
    on the 10 days around today. Keys: Left/Right step, PageUp/PageDown change month."""

    STEP = 10

    def __init__(self, log: PlayLog, game: str | None, today: date | None = None):
        super().__init__()
        self.log, self.game = log, game
        self.today = today or date.today()
        self.months = log.history_months(game, self.today)        # newest first
        self.year, self.month = self.today.year, self.today.month
        self.start = self._window_of(self.today.day)              # first day of the window
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Play time history")

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(section("Play time"))
        head.addStretch(1)
        self.lbl_total = label("", "muted")
        head.addWidget(self.lbl_total)
        head.addSpacing(6)
        self.cb_month = QComboBox()
        self.cb_month.setAccessibleName("Month")
        self.cb_month.setToolTip("Pick a month (PageUp / PageDown)")
        for y, m in self.months:
            self.cb_month.addItem(date(y, m, 1).strftime("%B %Y"), f"{y:04d}-{m:02d}")
        self.cb_month.currentIndexChanged.connect(self._month_picked)
        head.addWidget(self.cb_month)
        self.b_prev = icon_button("chevron-left", "Earlier 10 days (Left arrow)",
                                  slot=lambda: self.step(-1))
        self.lbl_range = label("", "muted")
        self.lbl_range.setMinimumWidth(84)
        self.lbl_range.setAlignment(Qt.AlignCenter)
        self.b_next = icon_button("chevron-right", "Later 10 days (Right arrow)",
                                  slot=lambda: self.step(1))
        head.addWidget(self.b_prev)
        head.addWidget(self.lbl_range)
        head.addWidget(self.b_next)
        v.addLayout(head)
        self.bars = DayBars("Play time per day")
        v.addWidget(self.bars)
        self._show(animate=False)

    # ---- windows: 1-10, 11-20, 21-end (the last one holds 8-11 days) ----
    def _window_of(self, day: int) -> int:
        return min(1 + (day - 1) // self.STEP * self.STEP, 1 + 2 * self.STEP)

    def _windows(self) -> list[int]:
        return [1, 1 + self.STEP, 1 + 2 * self.STEP]

    def _at_oldest(self) -> bool:
        return (self.year, self.month) == self.months[-1] and self.start == 1

    def _at_newest(self) -> bool:
        return ((self.year, self.month) == (self.today.year, self.today.month)
                and self.start == self._window_of(self.today.day))

    def step(self, d: int):
        """Move one 10-day window back (-1) or forward (+1), across months."""
        if (d < 0 and self._at_oldest()) or (d > 0 and self._at_newest()):
            return
        ws = self._windows()
        i = ws.index(self.start) + d
        if 0 <= i < len(ws):
            self.start = ws[i]
        else:
            k = self.months.index((self.year, self.month)) - d   # list is newest first
            if not 0 <= k < len(self.months):
                return
            self.year, self.month = self.months[k]
            self.start = ws[-1] if d < 0 else 1
        self._show()

    def set_month(self, year: int, month: int):
        if (year, month) not in self.months:
            return
        self.year, self.month = year, month
        now = (year, month) == (self.today.year, self.today.month)
        self.start = self._window_of(self.today.day) if now else 1
        self._show()

    def _month_picked(self, i: int):
        key = self.cb_month.itemData(i)
        if key:
            y, m = (int(x) for x in key.split("-"))
            if (y, m) != (self.year, self.month):
                self.set_month(y, m)

    def window(self) -> list[tuple[str, float]]:
        days = self.log.month_days(self.game, self.year, self.month)
        end = len(days) if self.start == 1 + 2 * self.STEP else self.start + self.STEP - 1
        return days[self.start - 1:end]

    def _show(self, animate: bool = True):
        days = self.log.month_days(self.game, self.year, self.month)
        shown = self.window()
        self.bars.set_days(shown, today=self.today,
                           top=max((s for _d, s in days), default=0.0), animate=animate)
        i = self.cb_month.findData(f"{self.year:04d}-{self.month:02d}")
        if i >= 0 and i != self.cb_month.currentIndex():
            self.cb_month.blockSignals(True)
            self.cb_month.setCurrentIndex(i)
            self.cb_month.blockSignals(False)
        first, last = date.fromisoformat(shown[0][0]), date.fromisoformat(shown[-1][0])
        self.lbl_range.setText(f"{first.day}–{last.day} {first.strftime('%b')}")
        total = sum(s for _d, s in days)
        mname = date(self.year, self.month, 1).strftime("%B")
        self.lbl_total.setText(f"{fmt_duration(total, short=True)} in {mname}" if total
                               else f"Not played in {mname}")
        self.b_prev.setEnabled(not self._at_oldest())
        self.b_next.setEnabled(not self._at_newest())
        played = sum(s for _d, s in shown)
        self.bars.setAccessibleDescription(
            f"{first.strftime('%d %b')} to {last.strftime('%d %b %Y')}: "
            f"{fmt_duration(played, short=True) if played else 'not played'}")

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Left:
            self.step(-1)
        elif k == Qt.Key_Right:
            self.step(1)
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown):
            i = self.months.index((self.year, self.month)) + (1 if k == Qt.Key_PageUp else -1)
            if 0 <= i < len(self.months):
                self.set_month(*self.months[i])
        else:
            super().keyPressEvent(e)


class Heatmap(QWidget):
    """A year of play, GitHub style: one square per day (weeks as columns, Monday on
    top), darker = more play time. Hover a square for the day and time."""

    CELL, GAP = 11, 3

    def __init__(self):
        super().__init__()
        self.per: dict[str, float] = {}
        self.weeks = 53
        self.setMouseTracking(True)
        self.setAccessibleName("Play time per day, last year")
        self.setMinimumHeight(7 * (self.CELL + self.GAP) + 2)

    def set_days(self, per_day: dict[str, float], today: date | None = None):
        self.per = per_day
        self.today = today or date.today()
        self.update()

    def _cells(self):
        step = self.CELL + self.GAP
        weeks = max(8, min(self.weeks, (self.width() + self.GAP) // step))
        start = getattr(self, "today", date.today())
        start = start - timedelta(days=start.weekday()) - timedelta(weeks=weeks - 1)
        today = getattr(self, "today", date.today())
        for w in range(weeks):
            for d in range(7):
                day = start + timedelta(weeks=w, days=d)
                if day > today:
                    return
                yield day, QRectF(w * step, d * step, self.CELL, self.CELL)

    @staticmethod
    def level(seconds: float) -> int:
        """0 (not played) .. 4 (2 h or more)."""
        if seconds <= 0:
            return 0
        return 1 if seconds < 900 else 2 if seconds < 3600 else 3 if seconds < 7200 else 4

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        accent = QColor(theme.ACCENT)
        for day, r in self._cells():
            lv = self.level(self.per.get(day.isoformat(), 0.0))
            if lv == 0:
                c = QColor(theme.BORDER)
            else:
                c = QColor(accent)
                c.setAlphaF((0.3, 0.55, 0.8, 1.0)[lv - 1])
            p.setBrush(c)
            p.drawRoundedRect(r, 2, 2)

    def mouseMoveEvent(self, e):
        pos = e.position()
        for day, r in self._cells():
            if r.contains(pos):
                s = self.per.get(day.isoformat(), 0.0)
                QToolTip.showText(e.globalPosition().toPoint(),
                                  f"{day.strftime('%a %d %b %Y')}: "
                                  f"{fmt_duration(s) if s else 'not played'}", self)
                return
        QToolTip.hideText()


class TopBars(QWidget):
    """Horizontal bars: the top characters by lines (name, bar, count)."""

    ROW = 22

    def __init__(self, rows: list[tuple[str, int, str]]):
        super().__init__()
        self.rows = rows                      # (name, lines, colour)
        self.setMinimumHeight(max(1, len(rows)) * self.ROW)
        self.setAccessibleName("Lines per character, top 10")

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(theme.SANS)
        f.setPixelSize(theme.FS_XS + 1)
        p.setFont(f)
        top = max((n for _, n, _c in self.rows), default=0) or 1
        name_w, num_w = 130, 60
        bar_w = max(20, self.width() - name_w - num_w - 12)
        for i, (name, n, col) in enumerate(self.rows):
            y = i * self.ROW
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(0, y, name_w - 8, self.ROW), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, name_w - 8))
            w = max(2.0, bar_w * n / top)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col or theme.ACCENT))
            p.drawRoundedRect(QRectF(name_w, y + 5, w, self.ROW - 10), 3, 3)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(name_w + w + 6, y, num_w, self.ROW),
                       Qt.AlignVCenter | Qt.AlignLeft, f"{n:,}")


STATUSES = [("playing", "Playing"), ("finished", "Finished"), ("on_hold", "On hold"),
            ("dropped", "Dropped")]
STATUS_LABEL = dict(STATUSES)


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setShowGrid(False)
    t.setAlternatingRowColors(False)
    t.setWordWrap(False)
    t.setTextElideMode(Qt.ElideRight)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)      # fits the pane's width
    h = t.horizontalHeader()
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    h.setHighlightSections(False)
    h.setMinimumSectionSize(60)
    t.verticalHeader().setDefaultSectionSize(34)
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.Interactive)
    h.setSectionResizeMode(0, QHeaderView.Stretch)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return t


def _fit_columns(t: QTableWidget, widths: dict[int, int]):
    """Fixed, modest widths for the secondary columns; the first column stretches."""
    for c, w in widths.items():
        t.horizontalHeader().setSectionResizeMode(c, QHeaderView.Fixed)
        t.setColumnWidth(c, w)


def _fit(t: QTableWidget, max_rows: int = 12):
    """As tall as its rows up to max_rows; then it scrolls inside (its header stays)."""
    rows = min(t.rowCount(), max_rows)
    t.setFixedHeight(t.horizontalHeader().height() + 6 +
                     sum(t.rowHeight(i) for i in range(rows)))
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if t.rowCount() > max_rows
                                 else Qt.ScrollBarAlwaysOff)


class _SortItem(QTableWidgetItem):
    """Sorts by a hidden value (numbers, dates) instead of the shown text."""

    def __lt__(self, other):
        a, b = self.data(Qt.UserRole + 1), other.data(Qt.UserRole + 1)
        if a is not None and b is not None:
            return a < b
        return super().__lt__(other)


def _item(text, sort_value=None) -> QTableWidgetItem:
    it = _SortItem(str(text))
    if sort_value is not None:
        it.setData(Qt.UserRole + 1, sort_value)
    it.setToolTip(str(text))
    return it


class _CoverRow(QWidget):
    """A game in the library as a cover card: the game's own menu art (or a gradient
    made from the accent colour), a dark scrim at the bottom, the title and a status
    line over it, and small badges. Like a game launcher's library."""

    H = 92
    MISSING = "Point to new version…"            # the badge when the folder is gone
    folder_clicked = Signal(str)
    continue_clicked = Signal(str)                # double-click / the hover "Continue"
    LIGHT = 0.6                                   # art brighter than this: darker scrim

    def __init__(self, name: str, sub: str, hidden: bool, badges: list[str],
                 cover: str | None = None):
        super().__init__()
        self.setObjectName("transparent")
        self.setFixedHeight(self.H)
        self.name, self.sub, self.hidden, self.badges = name, sub, hidden, badges
        self.selected = False
        self._missing_rect: QRectF | None = None   # where the clickable badge is drawn
        self._continue_rect: QRectF | None = None  # the hover "Continue" button
        self.hover = False
        self.light_art = False
        self.setMouseTracking(True)
        self.show_text = True                      # False: just the art (detail banner)
        self.art: QPixmap | None = None
        self.set_cover(cover)
        self.setAccessibleName(f"{name}. {sub}")

    def set_cover(self, path: str | None) -> None:
        pm = QPixmap(path) if path else QPixmap()
        self.art = None if pm.isNull() else pm
        self.light_art = self.art is not None and self.luminance(self.art) > self.LIGHT
        self.update()

    @staticmethod
    def luminance(pm: QPixmap) -> float:
        """Average relative luminance (0..1) of the art's bottom third, where the title
        and status sit. Measured once per cover on a 32 px wide copy."""
        img = pm.toImage().scaled(32, 18, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        total, n = 0.0, 0
        for y in range(12, 18):
            for x in range(32):
                c = img.pixelColor(x, y)
                total += 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
                n += 1
        return total / max(1, n)

    def set_selected(self, on: bool) -> None:
        self.selected = on
        self.update()

    def _on_missing(self, pos) -> bool:
        return self._missing_rect is not None and self._missing_rect.contains(pos)

    def _on_continue(self, pos) -> bool:
        return self._continue_rect is not None and self._continue_rect.contains(pos)

    def enterEvent(self, e):
        if self.show_text:
            self.hover = True
            self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        self.update()
        super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        pos = e.position()
        missing, cont = self._on_missing(pos), self._on_continue(pos)
        self.setCursor(Qt.PointingHandCursor if missing or cont else Qt.ArrowCursor)
        self.setToolTip("The game's folder is gone (a new version?): pick the new folder. "
                        "Its history stays." if missing else
                        "Switch to this game and start reading" if cont else
                        "Double-click: continue reading this game")
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._on_missing(e.position()):
            self.folder_clicked.emit(self.name)
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._on_continue(e.position()):
            self.continue_clicked.emit(self.name)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.show_text:
            self.continue_clicked.emit(self.name)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def _fallback(self, p: QPainter, r: QRectF) -> None:
        """No art: a soft two-tone gradient from the accent, turned by the name."""
        base = QColor(theme.ACCENT)
        h, sat, val, _a = base.getHsvF()
        turn = (sum(map(ord, self.name)) % 360) / 360.0
        c1 = QColor.fromHsvF((h + turn) % 1.0, min(1.0, sat * 0.8), min(1.0, val * 0.75))
        c2 = QColor.fromHsvF((h + turn + 0.12) % 1.0, min(1.0, sat * 0.9), min(1.0, val * 0.45))
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillRect(r, g)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(4, 3, self.width() - 8, self.height() - 6)
        clip = QPainterPath()
        clip.addRoundedRect(r, 12, 12)
        p.setClipPath(clip)
        if self.art is not None:                   # fill the card, crop the rest
            scaled = self.art.scaled(int(r.width()), int(r.height()),
                                     Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = (scaled.width() - r.width()) / 2
            y = (scaled.height() - r.height()) / 3
            p.drawPixmap(r.topLeft(), scaled,
                         QRectF(x, y, r.width(), r.height()))
        else:
            self._fallback(p, r)
        # Bright art (a white menu screen) gets a darker scrim, so the light title and
        # status text stay readable (AA) over it.
        scrim = QLinearGradient(r.topLeft(), r.bottomLeft())
        scrim.setColorAt(0.0, QColor(0, 0, 0, 0))
        if self.light_art:                         # ≥ 4.5:1 for the title and status
            scrim.setColorAt(0.4, QColor(0, 0, 0, 150))
            scrim.setColorAt(0.65, QColor(0, 0, 0, 215))
            scrim.setColorAt(1.0, QColor(0, 0, 0, 240))
        else:
            scrim.setColorAt(0.45, QColor(0, 0, 0, 40))
            scrim.setColorAt(1.0, QColor(0, 0, 0, 190))
        p.fillRect(r, scrim)
        if self.hidden:
            p.fillRect(r, QColor(0, 0, 0, 90))
        if not self.show_text:
            return
        on_art = QColor(theme.ON_ACCENT)          # text over imagery: always light
        x0 = r.left() + 14
        f = theme.sans(10.5, QFont.DemiBold)
        p.setFont(f)
        p.setPen(on_art)
        fm = p.fontMetrics()
        title = self.name + ("  (hidden)" if self.hidden else "")
        p.drawText(QRectF(x0, r.bottom() - 44, r.width() - 28, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(title, Qt.ElideRight, int(r.width() - 28)))
        f2 = theme.sans(8.5)
        p.setFont(f2)
        dim = QColor(on_art)
        dim.setAlphaF(0.78)
        p.setPen(dim)
        p.drawText(QRectF(x0, r.bottom() - 24, r.width() - 28, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.sub, Qt.ElideRight, int(r.width() - 28)))
        bx = r.left() + 10                         # badges, top left
        p.setFont(theme.sans(7.5, QFont.DemiBold))
        self._missing_rect = None
        for text in self.badges:
            w = p.fontMetrics().horizontalAdvance(text) + 14
            box = QRectF(bx, r.top() + 9, w, 18)
            pill = QPainterPath()
            pill.addRoundedRect(box, 9, 9)
            if text == self.MISSING:               # a button: the old folder is gone
                p.fillPath(pill, QColor(theme.ACCENT))
                self._missing_rect = box
            else:
                p.fillPath(pill, QColor(0, 0, 0, 120))
            p.setPen(on_art)
            p.drawText(box, Qt.AlignCenter, text)
            bx += w + 6
        self._continue_rect = None
        if self.hover:                             # "Continue": switch and start reading
            p.setFont(theme.sans(8, QFont.DemiBold))
            text = "▶  Continue"
            w = p.fontMetrics().horizontalAdvance(text) + 20
            box = QRectF(r.right() - w - 10, r.top() + 8, w, 22)
            pill = QPainterPath()
            pill.addRoundedRect(box, 11, 11)
            p.fillPath(pill, QColor(theme.ACCENT))
            p.setPen(QColor(theme.ON_ACCENT))
            p.drawText(box, Qt.AlignCenter, text)
            self._continue_rect = box
        p.setClipping(False)
        if self.selected:                          # the chosen game: an accent ring
            pen = QColor(theme.ACCENT)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            from PySide6.QtGui import QPen
            p.setPen(QPen(pen, 2))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 11, 11)


# --------------------------------------------------------------------- view
class GamesView(QWidget):
    continue_requested = Signal(str)          # switch to this game and start reading
    folder_requested = Signal(str)            # open the game-folder dialog
    hook_requested = Signal(str)              # install / remove the hook
    character_requested = Signal(str, str)    # game, character: show in Cast
    delete_requested = Signal(str)            # delete this game (asks first)
    play_requested = Signal(str)              # start the game's .exe
    rename_requested = Signal(str)
    merge_requested = Signal(str)             # fold this game into another one
    cover_ready = Signal(str)                 # (from a worker) this game's cover was made

    def __init__(self, cfg, log: PlayLog, voice_label: Callable[[str, str], str]):
        super().__init__()
        self.setObjectName("page")
        self.cfg, self.log, self.voice_label = cfg, log, voice_label
        self.current: str | None = None
        self._notes_timer = QTimer(self, singleShot=True, interval=600,
                                   timeout=self._save_notes)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        left = QWidget()
        left.setObjectName("listPane")
        left.setAttribute(Qt.WA_StyledBackground, True)
        left.setFixedWidth(290)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 14, 12, 14)
        ll.setSpacing(10)
        self.lbl_totals = label("", "footnote")
        self.lbl_totals.setWordWrap(True)
        ll.addWidget(self.lbl_totals)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.cb_sort = QComboBox()
        for key, text in (("recent", "Last played"), ("most", "Most played"), ("az", "Name")):
            self.cb_sort.addItem(text, key)
        self.cb_sort.setAccessibleName("Sort games")
        self.cb_sort.currentIndexChanged.connect(lambda _i: self.refresh())
        row.addWidget(self.cb_sort, 1)
        self.cb_hidden = QCheckBox("Show hidden")
        self.cb_hidden.setToolTip("Also list the games you hid")
        self.cb_hidden.toggled.connect(lambda _on: self.refresh())
        row.addWidget(self.cb_hidden)
        ll.addLayout(row)
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.cb_status = QComboBox()
        self.cb_status.addItem("Any status", "")
        for k, t in STATUSES:
            self.cb_status.addItem(t, k)
        self.cb_status.setAccessibleName("Filter by status")
        self.cb_status.currentIndexChanged.connect(lambda _i: self.refresh())
        frow.addWidget(self.cb_status, 1)
        self.cb_tag = QComboBox()
        self.cb_tag.setAccessibleName("Filter by tag")
        self.cb_tag.currentIndexChanged.connect(lambda _i: self.refresh())
        frow.addWidget(self.cb_tag, 1)
        ll.addLayout(frow)
        self.list = QListWidget()
        self.list.setObjectName("gameList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._picked)
        # Enter on a game (and double-click): switch to it and start reading
        self.list.itemActivated.connect(
            lambda it: it and it.data(Qt.UserRole) and self.continue_requested.emit(
                it.data(Qt.UserRole)))
        ll.addWidget(self.list, 1)
        lay.addWidget(left)
        sep = QFrame()
        sep.setObjectName("vline")
        lay.addWidget(sep)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # everything fits
        lay.addWidget(self.scroll, 1)
        self._icons = QFileIconProvider()
        self._rows: dict[str, _CoverRow] = {}
        self._base = Path(cfg.path).parent          # covers live next to settings.json
        self._cover_tried: set[str] = set()
        self.cover_ready.connect(self._on_cover)

    # ---------------------------------------------------------- data
    def game_names(self, include_hidden: bool = False) -> list[str]:
        names = set(self.cfg.settings.games) | set(self.log.games)
        if not include_hidden:
            names = {n for n in names if not self.log.game(n).get("hidden")}
        return list(names)

    def _info(self, g: str) -> dict:
        return self.cfg.settings.games.get(g) or {}

    def _last_played(self, g: str) -> float:
        ss = self.log.sessions(g)
        return max([self._info(g).get("last_played", 0)] + [s.end for s in ss])

    def missing(self, g: str) -> bool:
        """The game's folder or .exe is gone (usually: a new version replaced it)."""
        info = self._info(g)
        path, exe = info.get("path", ""), info.get("exe", "")
        if not path:
            return False
        return not Path(path).is_dir() or bool(exe) and not (Path(path) / exe).is_file()

    def exe_path(self, g: str) -> str:
        info = self._info(g)
        path, exe = info.get("path", ""), info.get("exe", "")
        if path and exe:
            p = Path(path) / exe
            if p.is_file():
                return str(p)
        return ""

    def _icon(self, g: str):
        exe = self.exe_path(g)
        if exe:
            ic = self._icons.icon(QFileInfo(exe))
            if not ic.isNull():
                return ic
        return theme.icon("gamepad-2", theme.TEXT_2, 48)

    # ---------------------------------------------------------- list
    def all_tags(self) -> list[str]:
        tags = {t for g in self.cfg.settings.games.values() for t in (g.get("tags") or [])}
        return sorted(tags, key=str.lower)

    def _refresh_tag_box(self):
        cur = self.cb_tag.currentData() or ""
        self.cb_tag.blockSignals(True)
        self.cb_tag.clear()
        self.cb_tag.addItem("Any tag", "")
        for t in self.all_tags():
            self.cb_tag.addItem(f"#{t}", t)
        self.cb_tag.setCurrentIndex(max(0, self.cb_tag.findData(cur)))
        self.cb_tag.blockSignals(False)

    def refresh(self):
        keep = self.current
        self._refresh_tag_box()
        names = self.game_names(self.cb_hidden.isChecked())
        want_s, want_t = self.cb_status.currentData() or "", self.cb_tag.currentData() or ""
        if want_s:
            names = [n for n in names if self._info(n).get("status", "playing") == want_s]
        if want_t:
            names = [n for n in names if want_t in (self._info(n).get("tags") or [])]
        key = self.cb_sort.currentData()
        if key == "az":
            names.sort(key=str.lower)
        elif key == "most":
            names.sort(key=lambda n: -self.log.total_seconds(n))
        else:
            names.sort(key=lambda n: -self._last_played(n))
        today = date.today()
        week = {(today - timedelta(days=k)).isoformat() for k in range(7)}
        per = self.log.per_day()
        self.lbl_totals.setText(
            f"Today {fmt_duration(per.get(today.isoformat(), 0), short=True)},  "
            f"this week {fmt_duration(sum(v for d, v in per.items() if d in week), short=True)}")
        self.list.blockSignals(True)
        self.list.clear()
        self._rows = {}
        for n in names:
            last = self._last_played(n)
            hidden = self.log.game(n).get("hidden")
            status = STATUS_LABEL.get(self._info(n).get("status", "playing"), "Playing")
            if self.missing(n):
                status += "  ·  folder missing"
            sub = (f"{status}  ·  {fmt_duration(self.log.total_seconds(n), short=True)}  ·  "
                   f"{_day(last) if last else 'not played yet'}")
            it = QListWidgetItem()
            it.setData(Qt.UserRole, n)
            it.setSizeHint(QSize(0, _CoverRow.H))
            it.setToolTip(n)
            self.list.addItem(it)
            badges = (["Game hook"] if self._info(n).get("hook") else []) +                 ([_CoverRow.MISSING] if self.missing(n) else [])
            got = covers.cached(self._base, n)
            row = _CoverRow(n, sub, bool(hidden), badges, str(got) if got else None)
            row.folder_clicked.connect(self.folder_requested.emit)
            row.continue_clicked.connect(self.continue_requested.emit)
            self._rows[n] = row
            self.list.setItemWidget(it, row)
            if got is None:
                self._make_cover(n)
        self.list.blockSignals(False)
        if not names:
            self.current = None
            self.scroll.setWidget(EmptyState("gamepad-2", "No games yet",
                                             "Games appear here once you start reading one."))
            return
        target = keep if keep in names else names[0]
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == target:
                self.list.setCurrentRow(i)
                break
        self.show_game(target)

    def _picked(self, item, _prev=None):
        if item is not None:
            for name, row in self._rows.items():
                row.set_selected(name == item.data(Qt.UserRole))
            self.show_game(item.data(Qt.UserRole))

    def _make_cover(self, g: str):
        """Make the game's cover from its folder in the background (once per run)."""
        folder = self._info(g).get("path") or ""
        if g in self._cover_tried or not folder:
            return
        self._cover_tried.add(g)

        def work():
            if covers.make(self._base, g, folder) is not None:
                try:
                    self.cover_ready.emit(g)
                except RuntimeError:              # the page closed meanwhile
                    pass
        threading.Thread(target=work, name="cover", daemon=True).start()

    def _on_cover(self, g: str):
        row = self._rows.get(g)
        got = covers.cached(self._base, g)
        if row is not None and got:
            row.set_cover(str(got))

    # ---------------------------------------------------------- page
    def show_game(self, g: str):
        self._save_notes()
        self.current = g
        info = self._info(g)
        rec = self.log.records(g)
        chars = {n: r for n, r in self.cfg.settings.voices.get(g, {}).items() if n != NARRATOR}
        lines = max(int(info.get("lines", 0)), rec["lines"])

        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 18, 24, 24)
        v.setSpacing(14)

        # the game's art as a banner, when it has some
        art = covers.cached(self._base, g)
        if art is not None:
            hero = _CoverRow(g, "", False, [], str(art))
            hero.show_text = False
            hero.setFixedHeight(170)
            v.addWidget(hero)

        # header: cover, title, engine + text-source badges, the folder (copyable)
        head = QHBoxLayout()
        head.setSpacing(14)
        cover = QLabel()
        cover.setPixmap(self._icon(g).pixmap(QSize(56, 56)))
        cover.setFixedSize(56, 56)
        head.addWidget(cover, 0, Qt.AlignTop)
        hv = QVBoxLayout()
        hv.setSpacing(6)
        hv.addWidget(ElidedLabel(g, "pageTitle"))
        badges = QHBoxLayout()
        badges.setSpacing(6)
        engine = ENGINE_LABEL.get(info.get("engine", ""), "Engine not checked yet")
        src = SOURCE_LABEL.get(info.get("text_source", "auto"), "Automatic")
        eb = label(engine, "badge")
        eb.setToolTip("Game engine")
        sb = label(f"Text: {src}", "badge")
        sb.setToolTip("Where the lines come from (game hook, script, screen)")
        badges.addWidget(eb)
        badges.addWidget(sb)
        badges.addStretch(1)
        hv.addLayout(badges)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.cb_game_status = QComboBox()
        for k, t in STATUSES:
            self.cb_game_status.addItem(t, k)
        self.cb_game_status.setAccessibleName("Status")
        self.cb_game_status.setCurrentIndex(
            max(0, self.cb_game_status.findData(info.get("status", "playing"))))
        self.cb_game_status.currentIndexChanged.connect(
            lambda _i: self.set_status(g, self.cb_game_status.currentData()))
        srow.addWidget(self.cb_game_status)
        from PySide6.QtWidgets import QLineEdit
        self.ed_tags = QLineEdit(", ".join(info.get("tags") or []))
        self.ed_tags.setPlaceholderText("Tags, e.g. romance, favourite")
        self.ed_tags.setAccessibleName("Tags")
        self.ed_tags.editingFinished.connect(lambda: self.set_tags(g, self.ed_tags.text()))
        srow.addWidget(self.ed_tags, 1)
        hv.addLayout(srow)
        pr = QHBoxLayout()
        pr.setSpacing(4)
        folder = info.get("path") or ""
        path = ElidedLabel(folder or "Game folder not set", "path", Qt.ElideMiddle)
        pr.addWidget(path, 1)
        if folder:
            pr.addWidget(icon_button("copy", "Copy the folder path",
                                     lambda: QGuiApplication.clipboard().setText(folder), size=14))
        hv.addLayout(pr)
        head.addLayout(hv, 1)
        v.addLayout(head)
        if self.missing(g):
            self.missing_banner = Banner(
                f"Can't find the game at {folder}. Updated to a new version? Point VN "
                "Reader to the new folder: play time, notes, cast and voices are kept.",
                "warn", "triangle-alert", "Locate new version…",
                lambda: self.folder_requested.emit(g))
            v.addWidget(self.missing_banner)
        else:
            self.missing_banner = None

        # actions: Play, Continue reading, everything else in ⋯
        b = QHBoxLayout()
        b.setSpacing(8)
        b.addWidget(button("Play", "play", "primary", tip="Start the game",
                           slot=lambda: self.play_requested.emit(g)))
        b.addWidget(button("Continue reading", "book-open",
                           tip="Switch to this game and start reading",
                           slot=lambda: self.continue_requested.emit(g)))
        more = icon_button("ellipsis", "More: game folder, game hook, open, export, hide, "
                           "rename, delete")
        more.clicked.connect(lambda: self._more_menu(g, more))
        b.addWidget(more)
        b.addStretch(1)
        v.addLayout(b)

        # numbers: as many cards per row as fit
        total_script = int(self.log.game(g).get("script_lines") or 0)
        seen = self.log.seen_count(g)
        tiles = GridFlow(160, 12, fit=True)
        days14 = self.log.last_days(g, 14)
        today_played = bool(days14 and days14[-1][1] > 0)
        tiles.add(StatCard(
            "history", "Play time", fmt_duration(rec["total"], short=True),
            foot=f"{rec['sessions']} session{'s' if rec['sessions'] != 1 else ''} · "
                 "full history below",
            spark=[sec for _d, sec in days14],
            tip="Time counted while reading with the game in front"))
        speed = lines_per_hour(rec["lines"], rec["total"])
        tiles.add(StatCard(
            "book-open", "Lines read", f"{lines:,}",
            foot=f"{speed:,.0f} lines per hour" if speed else "Reading speed: not yet"))
        streak = current_streak(self.log.per_day(g))
        tiles.add(StatCard(
            "zap", "Streak", str(streak), f"day{'s' if streak != 1 else ''}",
            chip="Today" if today_played else "", chip_tone="accent",
            foot=f"Best: {rec['streak']} day{'s' if rec['streak'] != 1 else ''} in a row"))
        tiles.add(StatCard(
            "layers", "Story", f"{100 * seen / total_script:.0f}" if total_script else "–",
            "%" if total_script else "",
            progress=(seen / total_script) if total_script else 0.0,
            foot=f"{seen:,} of {total_script:,} script lines seen" if total_script
            else "Needs the game's script (Ren'Py)"))
        v.addWidget(tiles)

        # chart: any month, 10 days at a time
        self.playtime = PlayTimeHistory(self.log, g)
        v.addWidget(self.playtime)
        v.addWidget(section("Activity, last year"))
        self.heat = Heatmap()
        self.heat.set_days(self.log.per_day(g))
        v.addWidget(self.heat)

        # top 10 characters by lines
        top10 = sorted(chars, key=lambda n: -int(chars[n].get("lines", 0)))[:10]
        top10 = [n for n in top10 if int(chars[n].get("lines", 0))]
        if top10:
            v.addWidget(section("Lines per character (top 10)"))
            v.addWidget(TopBars([(n, int(chars[n].get("lines", 0)),
                                  theme.char_colour(chars[n])) for n in top10]))

        # milestones: earned (filled, ✓) and the next ones (outlined, dimmed)
        top = max((int(r.get("lines", 0)) for r in chars.values()), default=0)
        states = milestone_states(lines, rec["total"] / 3600, top, rec["streak"])
        if states:
            v.addWidget(section("Milestones"))
            box = QWidget()
            box.setObjectName("transparent")
            fl = FlowLayout(box, spacing=6)
            for text, done in states:
                pill = label(("✓ " if done else "") + text, "pill" if done else "badge")
                if done:
                    pill.setProperty("tone", "accent")
                    pill.setToolTip("Reached")
                else:
                    pill.setProperty("dim", True)
                    pill.setToolTip("Not reached yet")
                fl.addWidget(pill)
            v.addWidget(box)

        # characters: sortable, a click opens the character in Cast
        v.addWidget(section(f"Characters ({len(chars)})"))
        ct = _table(["Name", "Lines", "Voice", "First seen", "Last seen"])
        order = sorted(chars, key=lambda n: -int(chars[n].get("lines", 0)))
        for i, n in enumerate(order):
            r = chars[n]
            ct.insertRow(i)
            main = i < 3 and int(r.get("lines", 0))
            name = _item(("★ " if main else "") + n, n.lower())
            if main:
                name.setToolTip(f"{n}: a main character (one of the three who speak most)")
            if r.get("name_colour"):
                name.setForeground(QColor(*r["name_colour"][:3]))
            name.setData(Qt.UserRole, n)
            ct.setItem(i, 0, name)
            n_lines = int(r.get("lines", 0))
            ct.setItem(i, 1, _item(f"{n_lines:,}", n_lines))
            ct.setItem(i, 2, _item(self.voice_label(g, n), self.voice_label(g, n).lower()))
            ct.setItem(i, 3, _item(_day(r.get("first_seen", 0)), r.get("first_seen", 0)))
            ct.setItem(i, 4, _item(_day(r.get("last_seen", 0)), r.get("last_seen", 0)))
        _fit_columns(ct, {1: 80, 2: 150, 3: 116, 4: 116})
        ct.setSortingEnabled(True)
        ct.horizontalHeader().setSortIndicatorShown(True)
        ct.sortItems(1, Qt.DescendingOrder)          # most lines first
        ct.cellClicked.connect(
            lambda row, _c: self.character_requested.emit(g, ct.item(row, 0).data(Qt.UserRole)))
        ct.setCursor(Qt.PointingHandCursor)
        ct.setToolTip("Click a character to open it in Cast; click a column to sort")
        _fit(ct)
        v.addWidget(ct)

        # sessions
        ss = sorted(self.log.sessions(g), key=lambda s: -s.start)
        v.addWidget(section(f"Sessions ({len(ss)})"))
        st = _table(["Started", "Length", "Lines", "Words", "Voice delay", "Text from"])
        for i, s in enumerate(ss):
            st.insertRow(i)
            st.setItem(i, 0, _item(time.strftime("%d %b %Y  %H:%M", time.localtime(s.start))))
            st.setItem(i, 1, _item(fmt_duration(s.seconds, short=True)))
            st.setItem(i, 2, _item(s.lines))
            st.setItem(i, 3, _item(f"{s.words:,}"))
            st.setItem(i, 4, _item(f"{s.avg_delay:.2f} s" if s.avg_delay is not None else "–"))
            st.setItem(i, 5, _item(_mix(s.sources)))
        _fit_columns(st, {1: 80, 2: 64, 3: 72, 4: 96, 5: 160})
        _fit(st, 10)
        v.addWidget(st)

        # records: two columns on wide panes, one on narrow ones
        v.addWidget(section("Records"))
        best = rec["best_day"]
        voice_h = rec["words"] / WORDS_PER_MIN / 60
        rows = [
            ("Longest session", fmt_duration(rec["longest"], short=True)),
            ("Average session", fmt_duration(rec["average"], short=True)),
            ("Most played day", f"{datetime.fromisoformat(best[0]).strftime('%d %b %Y')} "
                                f"({fmt_duration(best[1], short=True)})" if best else "–"),
            ("First played", _day(rec["first"])),
            ("Days played", f"{rec['days_played']}  (best streak {rec['streak']})"),
            ("Words heard", f"{rec['words']:,}  (≈ {voice_h:.1f} h of voice)"),
            ("Fastest voice", f"{rec['fastest_delay']:.2f} s"
             if rec["fastest_delay"] is not None else "–"),
            ("Average voice delay", f"{rec['avg_delay']:.2f} s"
             if rec["avg_delay"] is not None else "–"),
        ]
        recs = GridFlow(280, 8)
        for k, val in rows:
            cell = QWidget()
            cell.setObjectName("transparent")
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(12)
            k_l = label(k, "muted")
            k_l.setFixedWidth(150)
            cl.addWidget(k_l)
            cl.addWidget(ElidedLabel(val), 1)
            recs.add(cell)
        v.addWidget(recs)

        # notes
        v.addWidget(section("Notes"))
        self.notes = QPlainTextEdit(self.log.game(g).get("notes", ""))
        self.notes.setPlaceholderText("Your notes for this game, e.g. which route you're on…")
        self.notes.setFixedHeight(90)
        self.notes.textChanged.connect(self._notes_timer.start)
        v.addWidget(self.notes)
        v.addStretch(1)
        self.scroll.setWidget(body)

    def set_status(self, g: str, status: str):
        self.cfg.settings.games.setdefault(g, {})["status"] = status
        self.cfg.save()
        self._update_row(g)

    def set_tags(self, g: str, text: str):
        tags = list(dict.fromkeys(t.strip().lstrip("#") for t in text.split(",")
                                  if t.strip().lstrip("#")))
        self.cfg.settings.games.setdefault(g, {})["tags"] = tags
        self.cfg.save()
        self._refresh_tag_box()

    def _update_row(self, g: str):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == g:
                last = self._last_played(g)
                status = STATUS_LABEL.get(self._info(g).get("status", "playing"), "Playing")
                if self.missing(g):
                    status += "  ·  folder missing"
                sub = (f"{status}  ·  {fmt_duration(self.log.total_seconds(g), short=True)}"
                       f"  ·  {_day(last) if last else 'not played yet'}")
                row = self._rows.get(g)
                if row is not None:
                    row.sub, row.hidden = sub, bool(self.log.game(g).get("hidden"))
                    row.update()

    def _more_menu(self, g: str, anchor):
        info = self._info(g)
        m = QMenu(self)
        m.setToolTipsVisible(True)
        a = m.addAction(theme.icon("folder-open", "TEXT_2"),
                        "Change game folder (new version)…" if info.get("path")
                        else "Game folder…", lambda: self.folder_requested.emit(g))
        a.setToolTip("A new version in another folder: play time, notes, cast and voices "
                     "are kept")
        if info.get("engine") == "renpy" and info.get("path") and Path(info["path"]).is_dir():
            on = renpy_hook.installed(info["path"])
            m.addAction(theme.icon("x" if on else "zap", "TEXT_2"),
                        "Remove game hook" if on else "Install game hook (exact text, no OCR)",
                        lambda: self.hook_requested.emit(g))
        if info.get("path") and Path(info["path"]).is_dir():
            m.addAction(theme.icon("external-link", "TEXT_2"), "Open the game folder",
                        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(info["path"])))
        m.addAction(theme.icon("file-down", "TEXT_2"), "Export history to CSV…",
                    lambda: self._export(g))
        hidden = self.log.game(g).get("hidden")
        m.addAction(theme.icon("eye", "TEXT_2"),
                    "Show in the list again" if hidden else "Hide from the list",
                    lambda: self._toggle_hidden(g))
        m.addAction(theme.icon("square-pen", "TEXT_2"), "Rename…",
                    lambda: self.rename_requested.emit(g))
        m.addAction(theme.icon("merge", "TEXT_2"), "Merge into another game…",
                    lambda: self.merge_requested.emit(g))
        m.addSeparator()
        m.addAction(theme.icon("trash-2", "DANGER"), "Delete game…",
                    lambda: self.delete_requested.emit(g))
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    # ---------------------------------------------------------- actions
    def _save_notes(self):
        if self.current and getattr(self, "notes", None) is not None:
            try:
                text = self.notes.toPlainText()
            except RuntimeError:                 # page already replaced
                return
            if text != self.log.game(self.current).get("notes", ""):
                self.log.set_notes(self.current, text)
                self.log.save()

    def _toggle_hidden(self, g: str):
        self.log.set_hidden(g, not self.log.game(g).get("hidden"))
        self.log.save()
        self.refresh()

    def _export(self, g: str, path: str | None = None) -> str | None:
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Export history",
                                                  f"{g} history.csv", "CSV (*.csv)")
        if not path:
            return None
        chars = self.cfg.settings.voices.get(g, {})
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Sessions"])
            w.writerow(["started", "ended", "minutes", "lines", "words", "new characters",
                        "avg voice delay (s)", "text from"])
            for s in sorted(self.log.sessions(g), key=lambda s: s.start):
                w.writerow([datetime.fromtimestamp(s.start).isoformat(" ", "minutes"),
                            datetime.fromtimestamp(s.end).isoformat(" ", "minutes") if s.end
                            else "", round(s.seconds / 60, 1), s.lines, s.words, s.new_chars,
                            round(s.avg_delay, 3) if s.avg_delay is not None else "",
                            _mix(s.sources)])
            w.writerow([])
            w.writerow(["Characters"])
            w.writerow(["name", "lines", "voice", "first seen", "last seen"])
            for n, r in sorted(chars.items(), key=lambda kv: -int(kv[1].get("lines", 0))):
                if n == NARRATOR:
                    continue
                w.writerow([n, int(r.get("lines", 0)), self.voice_label(g, n),
                            _day(r.get("first_seen", 0)), _day(r.get("last_seen", 0))])
        return path


def _mix(sources: dict) -> str:
    total = sum(sources.values())
    if not total:
        return "–"
    names = {"hook": "game", "script": "script", "ocr": "OCR"}
    parts = sorted(sources.items(), key=lambda kv: -kv[1])
    return " · ".join(f"{100 * v / total:.0f}% {names.get(k, k)}" for k, v in parts if v)
