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

from PySide6.QtCore import (QEasingCurve, QFileInfo, QPointF, QRectF, QSize, Qt, QTimer, QUrl,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QFileIconProvider, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QPushButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QToolTip, QVBoxLayout, QWidget)

from .. import covers
from ..config import NARRATOR
from ..game_scripts import renpy_hook
from ..game_scripts.detect import ENGINE_LABEL
from ..playtime import (PlayLog, current_streak, fmt_duration, lines_per_hour,
                        milestone_states)
from . import theme
from .components import (Banner, ElidedLabel, EmptyState, FlowLayout, GridFlow,
                         SegmentedControl, StatCard, button, chip, icon_button, label,
                         section)

SOURCE_LABEL = {"auto": "Automatic", "hook": "Game hook (live)", "files": "Script + OCR",
                "ocr": "OCR", "clipboard": "Clipboard"}
WORDS_PER_MIN = 150           # speech rate, for "≈ hours of voice"


def _day(ts: float) -> str:
    return time.strftime("%d %b %Y", time.localtime(ts)) if ts else "–"


def _when(ts: float) -> str:
    """'today', 'yesterday', '3 days ago', '2 weeks ago' or the date."""
    if not ts:
        return "not played yet"
    d = (date.today() - date.fromtimestamp(ts)).days
    if d <= 0:
        return "today"
    if d == 1:
        return "yesterday"
    if d < 7:
        return f"{d} days ago"
    if d < 28:
        return f"{d // 7} week{'s' if d >= 14 else ''} ago"
    return _day(ts)


# ------------------------------------------------------------------ widgets

def read_percent(seen: int, script: int) -> int | None:
    """How much of the story was read, 0-100, or None when it can't be told: no script,
    or more lines seen than the script has (the count is from another version of the
    game, or only part of it was read), which used to show as "1362% read"."""
    if script <= 0 or seen > script * 1.02:
        return None
    return min(100, round(100 * seen / script))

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
        # The scale: what a full-height bar means (a 4-minute day otherwise looks huge).
        top = self.top or max((s for _, s in self.days), default=0)
        if top > 0:
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(QRectF(0, 0, 120, 14), Qt.AlignLeft | Qt.AlignTop,
                       f"max {fmt_duration(top, short=True)}")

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
        # On the board the month calendar beside the chart picks the month (a click on a
        # day moves the chart there): one date control too many. Kept for its state.
        self.cb_month.hide()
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
                c = QColor(theme.TRACK)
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


class SourceBar(QWidget):
    """Where the text came from, over all sessions: one bar split by source (game hook,
    script, OCR, clipboard) with a legend under it."""

    ROLES = {"hook": "OK", "script": "MALE", "ocr": "WARN", "clipboard": "ACCENT"}
    NAMES = {"hook": "Game hook", "script": "Script", "ocr": "OCR", "clipboard": "Clipboard"}

    def __init__(self, totals: dict[str, int]):
        super().__init__()
        self.totals = {k: v for k, v in totals.items() if v}
        self.setFixedHeight(30)
        whole = sum(self.totals.values()) or 1
        self.setToolTip(" · ".join(f"{self.NAMES.get(k, k)} {100 * v / whole:.0f}%"
                                   for k, v in self._order()))

    def _order(self):
        return sorted(self.totals.items(), key=lambda kv: -kv[1])

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        whole = sum(self.totals.values()) or 1
        x = 0.0
        w = self.width()
        p.setPen(Qt.NoPen)
        for k, v in self._order():
            seg = w * v / whole
            p.setBrush(QColor(theme.resolve(self.ROLES.get(k, "TEXT_3"))))
            p.drawRoundedRect(QRectF(x, 0, max(2.0, seg - 2), 6), 3, 3)
            x += seg
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        x = 0.0
        for k, v in self._order():
            p.setBrush(QColor(theme.resolve(self.ROLES.get(k, "TEXT_3"))))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x, 16, 8, 8), 2, 2)
            t = f"{self.NAMES.get(k, k)} {100 * v / whole:.0f}%"
            p.setPen(QColor(theme.TEXT_SOFT))
            tw = p.fontMetrics().horizontalAdvance(t)
            p.drawText(QRectF(x + 12, 12, tw + 4, 16), Qt.AlignLeft | Qt.AlignVCenter, t)
            x += tw + 28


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

    H = 56
    MISSING = "Find folder…"            # the badge when the folder is gone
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
        """A compact row: a small cover, the name, and "23% · today" under it."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        if self.selected or self.hover:
            bg = QPainterPath()
            bg.addRoundedRect(r, 10, 10)
            tint = QColor(theme.ACCENT if self.selected else theme.HOVER)
            if self.selected:
                tint.setAlphaF(0.16)                # (ACCENT_SOFT is an rgba() string)
            p.fillPath(bg, tint)
        if self.hidden:
            p.setOpacity(0.55)
        th = QRectF(r.left() + 8, r.center().y() - 20, 40, 40)      # the cover
        clip = QPainterPath()
        clip.addRoundedRect(th, 8, 8)
        p.save()
        p.setClipPath(clip)
        if self.art is not None:
            scaled = self.art.scaled(int(th.width()), int(th.height()),
                                     Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = (scaled.width() - th.width()) / 2
            y = (scaled.height() - th.height()) / 3
            p.drawPixmap(th.topLeft(), scaled, QRectF(x, y, th.width(), th.height()))
        else:
            self._fallback(p, th)
        p.restore()
        if not self.show_text:
            return
        # the right side: "Find folder…" (a button) or, on hover, "▶ Continue"
        right = r.right() - 8
        self._missing_rect = None
        self._continue_rect = None
        p.setFont(theme.sans(7.5, QFont.DemiBold))
        missing = self.MISSING in self.badges
        pill_text = self.MISSING if missing else ("▶" if self.hover else "")
        if pill_text:
            # The missing folder is a round icon button (the tooltip says what it does):
            # as a "Find folder…" pill it left no room for the game's name.
            w = 24 if missing else p.fontMetrics().horizontalAdvance(pill_text) + 16
            box = QRectF(right - w, r.center().y() - (12 if missing else 10), w,
                         24 if missing else 20)
            pill = QPainterPath()
            pill.addRoundedRect(box, box.height() / 2, box.height() / 2)
            p.fillPath(pill, QColor(theme.ACCENT))
            if missing:
                pm = theme.icon("folder-open", "ON_ACCENT", 14).pixmap(14, 14)
                p.drawPixmap(QPointF(box.center().x() - 7, box.center().y() - 7), pm)
            else:
                p.setPen(QColor(theme.ON_ACCENT))
                p.drawText(box, Qt.AlignCenter, pill_text)
            if pill_text == self.MISSING:
                self._missing_rect = box
            else:
                self._continue_rect = box
            right = box.left() - 6
        x0 = th.right() + 10
        tw = max(10, int(right - x0))
        p.setFont(theme.sans(9.5, QFont.DemiBold))
        p.setPen(QColor(theme.TEXT))
        title = self.name + ("  (hidden)" if self.hidden else "")
        p.drawText(QRectF(x0, r.center().y() - 18, tw, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(title, Qt.ElideRight, tw))
        p.setFont(theme.sans(8))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(x0, r.center().y() + 1, tw, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.sub, Qt.ElideRight, tw))
        if self.selected:                          # an accent edge on the left
            p.setOpacity(1.0)
            edge = QPainterPath()
            edge.addRoundedRect(QRectF(r.left(), r.top() + 10, 3, r.height() - 20), 1.5, 1.5)
            p.fillPath(edge, QColor(theme.ACCENT))


# ---------------------------------------------------------- characters (photos)
CAST_SORTS = [("lines", "Most lines"), ("name", "Name"), ("first", "First seen"),
              ("last", "Last heard")]
TILE_MIN = {"s": 96, "m": 132, "l": 180}       # photo-grid tile widths


def _portrait(rec: dict) -> str | None:
    from .characters_view import portrait_file
    p = portrait_file(rec)
    return str(p) if p else None


def _pixmap(path: str | None) -> QPixmap | None:
    """A portrait pixmap (shared with Avatar's cache), or None."""
    if not path:
        return None
    from .components import Avatar
    pix = Avatar._pix_cache.get(path)
    if pix is None:
        pix = QPixmap(path)
        if pix.isNull():
            return None
        Avatar._pix_cache[path] = pix
    return pix


def _name_colour(rec: dict) -> QColor | None:
    rgb = rec.get("name_colour")
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        try:
            return QColor(*(max(0, min(255, int(c))) for c in rgb[:3]))
        except (TypeError, ValueError):
            return None
    return None


def _cast_order(chars: dict, key: str) -> list[str]:
    def lines(n):
        return int(chars[n].get("lines", 0))
    if key == "name":
        return sorted(chars, key=str.lower)
    if key == "first":
        return sorted(chars, key=lambda n: (chars[n].get("first_seen") or float("inf"),
                                            n.lower()))
    if key == "last":
        return sorted(chars, key=lambda n: (-(chars[n].get("last_seen") or 0), -lines(n)))
    return sorted(chars, key=lambda n: (-lines(n), n.lower()))


class _PlayDot(QPushButton):
    """A round ▶ over a photo: plays a sample line in the character's voice."""

    def __init__(self, tip: str):
        super().__init__()
        self.setFixedSize(30, 30)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover, True)

    def paintEvent(self, _e):                         # an accent disc with a white ▶
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT_HOVER if self.underMouse() else theme.ACCENT))
        p.drawEllipse(QRectF(self.rect()))
        pm = theme.pixmap("play", "ON_ACCENT", 14)
        p.drawPixmap((self.width() - 14) // 2 + 1, (self.height() - 14) // 2, pm)
        if self.hasFocus():
            from PySide6.QtGui import QPen
            p.setPen(QPen(QColor(theme.TEXT), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


class _CastTile(QWidget):
    """A photo-grid tile: square portrait (or the initial on the character's colour),
    then the name and "N lines · Voice". A click opens the character in Cast; hovering
    shows ▶ (hear the voice)."""
    clicked = Signal(str)
    play = Signal(str)
    TEXT_H = 50

    def __init__(self, name: str, rec: dict, voice: str, main: bool):
        super().__init__()
        self.name, self.rec, self.voice, self.main = name, rec, voice, main
        self.photo = _portrait(rec)
        self._pix = _pixmap(self.photo)
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(f"{name}, {int(rec.get('lines', 0))} lines, voice {voice}")
        self.setToolTip(f"{name}: open in Cast")
        self.btn = _PlayDot(f"Hear {name}'s voice")
        self.btn.setParent(self)
        self.btn.hide()
        self.btn.clicked.connect(lambda: self.play.emit(self.name))

    def has_image(self) -> bool:
        return self._pix is not None

    def hasHeightForWidth(self):                      # noqa: N802
        return True

    def heightForWidth(self, w):                      # noqa: N802
        return w + self.TEXT_H

    def sizeHint(self):                               # noqa: N802
        return QSize(132, 132 + self.TEXT_H)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = self.width()
        self.btn.move(w - self.btn.width() - 8, w - self.btn.height() - 8)

    def enterEvent(self, e):
        self._hover = True
        self.btn.show()
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        if not self.btn.hasFocus():
            self.btn.hide()
        self.update()
        super().leaveEvent(e)

    def focusInEvent(self, e):
        self.btn.show()
        super().focusInEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.name)
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.name)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        rad = 10
        card = QPainterPath()
        card.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), rad, rad)
        p.fillPath(card, QColor(theme.ELEVATED))
        # photo (top square), clipped to the card's rounded top
        p.save()
        p.setClipPath(card)
        sq = QRectF(0, 0, w, w)
        if self._pix is not None:
            src = self._pix
            s = min(src.width(), src.height())
            p.drawPixmap(sq.toRect(), src, QRectF((src.width() - s) / 2,
                                                   (src.height() - s) / 2, s, s).toRect())
        else:
            base = QColor(theme.char_colour(self.rec))
            top, bottom = QColor(base), QColor(base)
            top.setAlpha(150)
            bottom.setAlpha(70)
            grad = QLinearGradient(0, 0, 0, w)
            grad.setColorAt(0, top)
            grad.setColorAt(1, bottom)
            p.fillRect(sq, grad)
            f = QFont(theme.SANS)
            f.setPixelSize(max(18, int(w * 0.36)))
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(QColor(theme.WHITE))
            p.drawText(sq, Qt.AlignCenter, self.name.strip()[:1].upper() or "?")
        p.restore()
        # name + "N lines · voice"
        pad = 10
        f = QFont(theme.SANS)
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(_name_colour(self.rec) or QColor(theme.TEXT))
        fm = p.fontMetrics()
        name = self.name
        x0 = pad
        if self.main:                          # main cast: a star before the name
            pm_ = theme.pixmap("star", "ACCENT_TEXT", 12)
            p.drawPixmap(QRectF(pad, w + 10, 12, 12), pm_, QRectF(pm_.rect()))
            x0 = pad + 16
        p.drawText(QRectF(x0, w + 7, w - pad - x0, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(name, Qt.ElideRight, int(w - pad - x0)))
        f.setPixelSize(12)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2))
        n = int(self.rec.get("lines", 0))
        sub = f"{n:,} line{'s' if n != 1 else ''} · {self.voice}"
        p.drawText(QRectF(pad, w + 26, w - 2 * pad, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, int(w - 2 * pad)))
        # border (accent while hovered / focused)
        on = self._hover or self.hasFocus()
        p.setPen(QPen(QColor(theme.ACCENT if on else theme.BORDER), 1.5 if on else 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(card)


class _PortraitPop(QFrame):
    """List view: a big portrait that appears beside a hovered row, with ▶."""
    play = Signal(str)

    def __init__(self, parent: QWidget):
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setObjectName("popover")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.name = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.pic = _BigPortrait()
        lay.addWidget(self.pic)
        row = QHBoxLayout()
        row.setSpacing(8)
        txt = QVBoxLayout()
        txt.setSpacing(0)
        self.t_name = label("", "body")
        self.t_voice = label("", "muted")
        txt.addWidget(self.t_name)
        txt.addWidget(self.t_voice)
        row.addLayout(txt, 1)
        self.btn = _PlayDot("Hear this voice")
        self.btn.clicked.connect(lambda: self.play.emit(self.name))
        row.addWidget(self.btn, 0, Qt.AlignVCenter)
        lay.addLayout(row)

    def show_for(self, name: str, rec: dict, voice: str, at):
        self.name = name
        self.pic.show_for(name, rec)
        col = _name_colour(rec)
        safe = name.replace("&", "&amp;").replace("<", "&lt;")
        self.t_name.setTextFormat(Qt.RichText)
        self.t_name.setText(f'<b><span style="color:{col.name()}">{safe}</span></b>' if col
                            else f"<b>{safe}</b>")
        self.t_voice.setText(voice)
        self.btn.setToolTip(f"Hear {name}'s voice")
        self.btn.setAccessibleName(f"Hear {name}'s voice")
        self.adjustSize()
        self.move(at)
        self.show()


class _BigPortrait(QWidget):
    """160 px rounded square: the portrait, else the initial on the character's colour."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(160, 160)
        self._pix, self._name, self._rec = None, "", {}

    def show_for(self, name: str, rec: dict):
        self._name, self._rec = name, rec
        self._pix = _pixmap(_portrait(rec))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, 8, 8)
        p.setClipPath(clip)
        if self._pix is not None:
            src = self._pix
            s = min(src.width(), src.height())
            p.drawPixmap(self.rect(), src, QRectF((src.width() - s) / 2,
                                                   (src.height() - s) / 2, s, s).toRect())
            return
        p.fillRect(r, QColor(theme.char_colour(self._rec)))
        f = QFont(theme.SANS)
        f.setPixelSize(56)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.WHITE))
        p.drawText(r, Qt.AlignCenter, self._name.strip()[:1].upper() or "?")


class _NameCell(QWidget):
    """List view: avatar (portrait or initial) + the name, in the table's first column.
    Mouse events pass through to the table (row click, hover)."""

    def __init__(self, name: str, rec: dict, main: bool):
        super().__init__()
        from .components import Avatar
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setObjectName("transparent")
        self.text = name
        self.main = main
        self.colour = _name_colour(rec)
        self.avatar = Avatar(name, 28)
        self.avatar.set_image(_portrait(rec))
        self.avatar.setParent(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.avatar.move(8, (self.height() - 28) // 2)

    def paintEvent(self, _e):                         # the name, in its game colour
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.colour or QColor(theme.TEXT))
        x = 8 + 28 + 10
        if self.main:                                 # main cast: a star before the name
            pm_ = theme.pixmap("star", "ACCENT_TEXT", 12)
            p.drawPixmap(QRectF(x, (self.height() - 12) / 2, 12, 12), pm_, QRectF(pm_.rect()))
            x += 16
        w = max(0, self.width() - x - 4)
        p.drawText(QRectF(x, 0, w, self.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.text, Qt.ElideRight, w))


class CastSection(QWidget):
    """The game page's characters: a photo grid (default) or a list with small
    avatars, with sort chips, "Spoken only" and an S / M / L tile size. The view and
    size are remembered (settings); sort and filter last while the app runs."""
    open_character = Signal(str)          # name: open it in Cast
    play = Signal(str)                    # name: hear the voice

    ROWS = 2                              # photo rows shown until "Show all"

    def __init__(self, cfg, chars: dict, voice_label: Callable[[str], str], state: dict,
                 portrait=None):
        super().__init__()
        self.setObjectName("transparent")
        self.unmet = [n for n, r in chars.items() if r.get("unmet")]
        self._unmet_recs = {n: chars[n] for n in self.unmet}
        chars = {n: r for n, r in chars.items() if not r.get("unmet")}
        self.cfg, self.chars, self.voice_of, self.state = cfg, chars, voice_label, state
        self._portrait = portrait
        state.setdefault("all", False)
        state.setdefault("sort", "lines")
        state.setdefault("spoken", False)
        by_lines = _cast_order(chars, "lines")
        self.main = {n for n in by_lines[:3] if int(chars[n].get("lines", 0))}
        self.pop: _PortraitPop | None = None
        self._hover_row = -1
        self._hover_timer = QTimer(self, singleShot=True, interval=400,
                                   timeout=self._show_pop)
        self._hide_timer = QTimer(self, singleShot=True, interval=150,
                                  timeout=self._maybe_hide_pop)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # header: title · List / Grid · S M L
        head = QHBoxLayout()
        head.setSpacing(8)
        left = QWidget()
        left.setObjectName("transparent")
        chips = FlowLayout(left, spacing=6)        # wraps when the window is narrow
        chips.setContentsMargins(0, 0, 0, 0)
        self.title = section("")
        chips.addWidget(self.title)
        self.lbl_met = label(f"{len(chars)} met · {len(self.unmet)} to meet", "footnote")
        self.lbl_met.setVisible(bool(self.unmet))
        chips.addWidget(self.lbl_met)
        head.addWidget(left, 1)
        self.size_seg = SegmentedControl([("s", "S"), ("m", "M"), ("l", "L")],
                                         self.cfg.settings.games_cast_size
                                         if self.cfg.settings.games_cast_size in TILE_MIN
                                         else "m")
        self.size_seg.setToolTip("Photo size")
        self.size_seg.changed.connect(self._set_size)
        head.addWidget(self.size_seg, 0, Qt.AlignVCenter)
        self.view_seg = SegmentedControl([("grid", "Grid"), ("list", "List")],
                                         "list" if self.cfg.settings.games_cast_view == "list"
                                         else "grid")
        self.view_seg.setToolTip("Show the characters as a photo grid or a list")
        self.view_seg.changed.connect(self._set_view)
        head.addWidget(self.view_seg, 0, Qt.AlignVCenter)
        v.addLayout(head)

        # chips (in the header): sort (one of) · Spoken only
        self.sort_chips: dict[str, QPushButton] = {}
        for key, text in CAST_SORTS:
            b = chip(text, checkable=True, tip=f"Sort by {text.lower()}")
            b.setAutoExclusive(False)
            b.clicked.connect(lambda _=False, k=key: self._set_sort(k))
            chips.addWidget(b)
            self.sort_chips[key] = b
        silent = sum(1 for r in chars.values() if not int(r.get("lines", 0)))
        self.spoken = chip("Spoken only", checkable=True,
                           tip=f"Hide the {silent} character{'s' if silent != 1 else ''}"
                               " who haven't spoken yet")
        self.spoken.setChecked(bool(state["spoken"]))
        self.spoken.clicked.connect(self._set_spoken)
        sep = QFrame()                       # sort (one of) | a filter: not the same kind
        sep.setObjectName("vline")
        sep.setFixedHeight(18)
        chips.addWidget(sep)
        chips.addWidget(self.spoken)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.body)
        # foot: who isn't met yet (faces) · Show all N
        foot = QHBoxLayout()
        foot.setSpacing(4)
        if self.unmet:
            from .components import Avatar
            for n in self.unmet[:6]:
                av = Avatar(n, 24)
                av.set_name(n, 24, theme.char_colour(self.chars_all(n)))
                if self._portrait:
                    av.set_image(self._portrait(self.chars_all(n)))
                av.setToolTip(f"{n}: not met yet")
                foot.addWidget(av)
            foot.addSpacing(6)
            more = (" (voices ready)" if getattr(cfg.settings, "prepare_ahead", False)
                    else "")
            k = len(self.unmet)
            foot.addWidget(label(f"{k} character{'s' if k != 1 else ''} not met yet{more}",
                                 "footnote"))
        foot.addStretch(1)
        self.b_all = button("", kind="link", slot=self._toggle_all)
        foot.addWidget(self.b_all)
        v.addLayout(foot)
        self.grid: GridFlow | None = None
        self.table: QTableWidget | None = None
        self._rebuild()

    # ---- state
    def view(self) -> str:
        return self.view_seg.value()

    def _set_view(self, key: str):
        self.cfg.settings.games_cast_view = key
        self.cfg.save()
        self._rebuild()

    def _set_size(self, key: str):
        self.cfg.settings.games_cast_size = key
        self.cfg.save()
        self._rebuild()

    def _set_sort(self, key: str):
        self.state["sort"] = key
        self._rebuild()

    def _set_spoken(self, on: bool):
        self.state["spoken"] = bool(on)
        self._rebuild()

    def chars_all(self, n: str) -> dict:
        return self._unmet_recs.get(n, {}) if hasattr(self, "_unmet_recs") else {}

    def _toggle_all(self):
        self.state["all"] = not self.state["all"]
        self._rebuild()

    def _sync_all(self):
        """Two rows of photos until "Show all N" (the list always shows everyone)."""
        n = len(self.shown())
        clip = self.grid is not None and not self.state["all"]
        if self.grid is not None:
            self.grid.max_rows = None if self.state["all"] else self.ROWS
            self.grid._relayout()
        cols = self.grid.columns() if self.grid is not None and self.grid.width() > 0 else 0
        hidden = clip and (cols == 0 or n > cols * self.ROWS)
        self.b_all.setText(f"Show all {n}" if hidden else "Show fewer")
        self.b_all.setVisible(hidden or (self.grid is not None and self.state["all"]
                                         and n > self.ROWS * max(1, cols)))

    def shown(self) -> list[str]:
        """The characters shown, in order."""
        order = _cast_order(self.chars, self.state["sort"])
        if self.state["spoken"]:
            order = [n for n in order if int(self.chars[n].get("lines", 0))]
        return order

    # ---- build
    def _rebuild(self):
        self._hide_pop()
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.grid = self.table = None
        for k, b in self.sort_chips.items():
            b.setChecked(k == self.state["sort"])
        names = self.shown()
        total = len(self.chars)
        self.title.setText(f"Characters ({len(names)} of {total})" if len(names) != total
                           else f"Characters ({total})")
        grid = self.view() == "grid"
        self.size_seg.setVisible(grid)
        if not self.chars:
            self.body.addWidget(label("No characters yet: they appear here as they speak.",
                                      "muted"))
        elif not names:
            self.body.addWidget(label("No character has spoken yet. Turn off “Spoken only”"
                                      " to see everyone.", "muted"))
        elif grid:
            self._build_grid(names)
        else:
            self._build_list(names)
        self._sync_all()

    def _build_grid(self, names: list[str]):
        size = self.size_seg.value()
        self.grid = GridFlow(TILE_MIN.get(size, 132), 10)
        self.grid.max_rows = None if self.state["all"] else self.ROWS
        self.grid.resized.connect(self._sync_all)
        for n in names:
            t = _CastTile(n, self.chars[n], self.voice_of(n), n in self.main)
            t.clicked.connect(self.open_character)
            t.play.connect(self.play)
            self.grid.add(t)
        self.body.addWidget(self.grid)

    def _build_list(self, names: list[str]):
        ct = _table(["Name", "Lines", "Voice", "First seen", "Last seen"])
        ct.verticalHeader().setDefaultSectionSize(40)
        for i, n in enumerate(names):
            r = self.chars[n]
            ct.insertRow(i)
            name = _item("", n.lower())
            name.setToolTip("")
            name.setData(Qt.UserRole, n)
            name.setData(Qt.AccessibleTextRole, n)
            ct.setItem(i, 0, name)
            n_lines = int(r.get("lines", 0))
            ct.setItem(i, 1, _item(f"{n_lines:,}", n_lines))
            voice = self.voice_of(n)
            ct.setItem(i, 2, _item(voice, voice.lower()))
            ct.setItem(i, 3, _item(_day(r.get("first_seen", 0)), r.get("first_seen", 0)))
            ct.setItem(i, 4, _item(_day(r.get("last_seen", 0)), r.get("last_seen", 0)))
            ct.setCellWidget(i, 0, _NameCell(n, r, n in self.main))
        _fit_columns(ct, {1: 80, 2: 150, 3: 116, 4: 116})
        ct.setSortingEnabled(True)
        ct.horizontalHeader().setSortIndicatorShown(True)
        col, order = {"lines": (1, Qt.DescendingOrder), "name": (0, Qt.AscendingOrder),
                      "first": (3, Qt.AscendingOrder),
                      "last": (4, Qt.DescendingOrder)}[self.state["sort"]]
        ct.sortItems(col, order)
        ct.cellClicked.connect(
            lambda row, _c: self.open_character.emit(ct.item(row, 0).data(Qt.UserRole)))
        ct.setCursor(Qt.PointingHandCursor)
        ct.setMouseTracking(True)
        ct.cellEntered.connect(self._row_entered)
        ct.viewport().installEventFilter(self)
        _fit(ct)
        self.table = ct
        self.body.addWidget(ct)

    # ---- list hover: big portrait beside the row
    def _row_entered(self, row: int, _col: int):
        if row == self._hover_row and self.pop is not None and self.pop.isVisible():
            return
        self._hover_row = row
        if self.pop is not None and self.pop.isVisible():
            self._show_pop()                   # already showing: follow the mouse at once
        else:
            self._hover_timer.start()

    def _show_pop(self):
        t, row = self.table, self._hover_row
        if t is None or row < 0 or row >= t.rowCount() or not t.isVisible():
            return
        n = t.item(row, 0).data(Qt.UserRole)
        if self.pop is None:
            self.pop = _PortraitPop(self)
            self.pop.play.connect(self.play)
            self.pop.installEventFilter(self)
        rect = t.visualRect(t.model().index(row, 0))
        at = t.viewport().mapToGlobal(rect.topLeft())
        at.setX(t.viewport().mapToGlobal(rect.topRight()).x() - 120)
        at.setY(at.y() - 20)
        self.pop.show_for(n, self.chars[n], self.voice_of(n), at)

    def _maybe_hide_pop(self):
        from PySide6.QtGui import QCursor
        pos = QCursor.pos()
        if self.pop is not None and self.pop.isVisible() and \
                self.pop.geometry().contains(pos):
            return
        if self.table is not None and self.table.viewport().rect().contains(
                self.table.viewport().mapFromGlobal(pos)):
            return
        self._hide_pop()

    def _hide_pop(self):
        self._hover_timer.stop()
        self._hover_row = -1
        if self.pop is not None:
            self.pop.hide()

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.Leave:
            self._hover_timer.stop()
            self._hide_timer.start()
        return False

    def hideEvent(self, e):
        self._hide_pop()
        super().hideEvent(e)


# --------------------------------------------------------------------- view
class GameBanner(QWidget):
    """The top of a game's page: its cover art across the width, fading into the page,
    with the chips, the title and the actions on top of it (no art: dusk glows)."""

    H = 156

    LOGO_H = 96            # px: the game's logo, top right

    def __init__(self, art: str | None, logo: str | None = None):
        super().__init__()
        self.setObjectName("gameBanner")
        self.setFixedHeight(self.H)
        pm = QPixmap(art) if art else QPixmap()
        self._art = None if pm.isNull() else pm
        lp = QPixmap(logo) if logo else QPixmap()
        self._logo = None if lp.isNull() else lp
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(28, 0, 28, 18)
        self.lay.setSpacing(10)
        self.lay.setAlignment(Qt.AlignBottom)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        p.fillRect(r, QColor(theme.BG))
        if self._art is not None:
            im = self._art
            k = max(r.width() / im.width(), r.height() / im.height())
            w, h = im.width() * k, im.height() * k
            p.setOpacity(0.38)
            p.drawPixmap(QRectF((r.width() - w) / 2, (r.height() - h) * 0.3, w, h), im,
                         QRectF(im.rect()))
            p.setOpacity(1.0)
        else:
            for cx, cy, col in ((0.75, 0.3, theme.MALE), (0.3, 0.8, theme.ACCENT)):
                g = QRadialGradient(r.width() * cx, r.height() * cy, r.width() * 0.45)
                c = QColor(col)
                c.setAlphaF(0.22)
                g.setColorAt(0, c)
                c.setAlphaF(0.0)
                g.setColorAt(1, c)
                p.fillRect(r, g)
        g = QLinearGradient(0, 0, 0, r.height())
        top, bot = QColor(theme.BG), QColor(theme.BG)
        top.setAlphaF(0.10)
        g.setColorAt(0, top)
        g.setColorAt(1, bot)
        p.fillRect(r, g)
        if self._logo is not None:            # the game's own logo, top right
            lg = self._logo
            h = min(self.LOGO_H, r.height() - 36)
            w = lg.width() * h / max(1, lg.height())
            if w > r.width() * 0.42:
                w = r.width() * 0.42
                h = lg.height() * w / max(1, lg.width())
            p.drawPixmap(QRectF(r.width() - 28 - w, 16, w, h), lg, QRectF(lg.rect()))


class MonthCalendar(QWidget):
    """One month of play as a calendar (Monday first): darker = more time, a ring on
    today. The arrows change month; a click on a day shows its 10 days in the chart."""

    month_changed = Signal(int, int)
    day_clicked = Signal(object)              # datetime.date

    GAP = 4

    def __init__(self, log: PlayLog, game: str, today: date | None = None):
        super().__init__()
        self.log, self.game = log, game
        self.today = today or date.today()
        self.months = log.history_months(game, self.today)       # newest first
        self.year, self.month = self.today.year, self.today.month
        self.per = log.per_day(game)
        self.setAccessibleName("Play time calendar")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.lbl = label("", "title")
        head.addWidget(self.lbl, 1)
        self.b_prev = icon_button("chevron-left", "Earlier month", lambda: self._step(1),
                                  size=14)
        self.b_next = icon_button("chevron-right", "Later month", lambda: self._step(-1),
                                  size=14)
        head.addWidget(self.b_prev)
        head.addWidget(self.b_next)
        v.addLayout(head)
        self.grid = _CalendarGrid(self)
        v.addWidget(self.grid, 1)
        v.addWidget(label("Darker = more time. Click a day to see it in the chart.",
                          "footnote", wrap=True))
        self._show()

    def set_month(self, year: int, month: int):
        if (year, month) in self.months and (year, month) != (self.year, self.month):
            self.year, self.month = year, month
            self._show()

    def _step(self, d: int):
        k = self.months.index((self.year, self.month)) + d
        if 0 <= k < len(self.months):
            self.year, self.month = self.months[k]
            self._show()
            self.month_changed.emit(self.year, self.month)

    def _show(self):
        first = date(self.year, self.month, 1)          # the year only when it isn't this one
        self.lbl.setText(first.strftime("%B" if self.year == date.today().year else "%B %Y"))
        ym = (self.year, self.month)
        k = self.months.index(ym) if ym in self.months else 0
        self.b_prev.setEnabled(k < len(self.months) - 1)
        self.b_next.setEnabled(k > 0)
        self.grid.update()


class _CalendarGrid(QWidget):
    GAP = 4

    def __init__(self, cal: MonthCalendar):
        super().__init__()
        self.cal = cal
        self.setMinimumHeight(150)
        self.setMouseTracking(True)

    def _size(self) -> float:
        cell = (self.width() - 6 * self.GAP) / 7
        return min(cell, (self.height() - 16 - 5 * self.GAP) / 6)

    def _cells(self):
        c = self.cal
        first = date(c.year, c.month, 1)
        nxt = date(c.year + (c.month == 12), c.month % 12 + 1, 1)
        cell = self._size()
        x0 = (self.width() - 7 * cell - 6 * self.GAP) / 2
        day, i = first, first.weekday()
        while day < nxt:
            row, col = divmod(i, 7)
            yield day, QRectF(x0 + col * (cell + self.GAP), 16 + row * (cell + self.GAP),
                              cell, cell)
            day += timedelta(days=1)
            i += 1

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cell = self._size()
        x0 = (self.width() - 7 * cell - 6 * self.GAP) / 2
        f = QFont(theme.SANS)
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_3))
        for i, d in enumerate("MTWTFSS"):
            p.drawText(QRectF(x0 + i * (cell + self.GAP), 0, cell, 12), Qt.AlignCenter, d)
        accent = QColor(theme.ACCENT)
        today = self.cal.today
        for day, r in self._cells():
            lv = Heatmap.level(self.cal.per.get(day.isoformat(), 0.0))
            if day > today:
                c = QColor(theme.BG_2)
            elif lv == 0:
                c = QColor(theme.HOVER)
            else:
                c = QColor(accent)
                c.setAlphaF((0.3, 0.55, 0.8, 1.0)[lv - 1])
            # empty and future days get an outline: in the light theme their fill is
            # barely different from the card
            p.setPen(QColor(theme.BORDER_HOVER) if lv == 0 or day > today else Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if cell >= 14:                               # the day number
                p.setPen(QColor(theme.ON_ACCENT if lv >= 3 and day <= today
                                else theme.TEXT_2 if day <= today else theme.TEXT_3))
                p.drawText(r, Qt.AlignCenter, str(day.day))
            if day == today:
                p.setPen(QColor(theme.TEXT))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)

    def _at(self, pos):
        for day, r in self._cells():
            if r.contains(pos):
                return day
        return None

    def mousePressEvent(self, e):
        day = self._at(e.position())
        if day is not None and day <= self.cal.today:
            self.cal.day_clicked.emit(day)

    def mouseMoveEvent(self, e):
        day = self._at(e.position())
        if day is None:
            QToolTip.hideText()
            return
        s = self.cal.per.get(day.isoformat(), 0.0)
        QToolTip.showText(e.globalPosition().toPoint(), f"{day.strftime('%a %d %b %Y')}: "
                          f"{fmt_duration(s) if s else 'not played'}", self)


def _card(title: str = "", *widgets, extra: QWidget | None = None,
          margins=(16, 14, 16, 14)) -> QFrame:
    """A bento card: an optional title row (with something on its right) and widgets."""
    c = QFrame()
    c.setObjectName("card")
    v = QVBoxLayout(c)
    v.setContentsMargins(*margins)
    v.setSpacing(10)
    if title or extra is not None:
        h = QHBoxLayout()
        h.setSpacing(8)
        if title:
            h.addWidget(label(title, "title"))
        h.addStretch(1)
        if extra is not None:
            h.addWidget(extra)
        v.addLayout(h)
    for w in widgets:
        v.addWidget(w)
    return c


class ShelfTile(QWidget):
    """A game on the cover shelf (the canvas "Cover shelf"): its cover with the status
    top left, a live dot when its game hook sends, ▶ (continue reading) and the story
    progress along the bottom; the title and when it was last played under it (a
    warning when its folder is gone). A click shows it; right-click: its menu."""

    W, H, COVER_H = 160, 158, 108
    clicked = Signal(str)
    play = Signal(str)
    menu = Signal(str, object)

    def __init__(self, name: str, cover: str | None, status: str, meta: str,
                 progress: float | None, live: bool, warn: bool):
        super().__init__()
        self.name, self.status, self.meta = name, status, meta
        self.progress, self.live, self.warn = progress, live, warn
        self.selected = False
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setToolTip(name)
        self.setAccessibleName(f"{name}: {status}. {meta}")
        self.setFocusPolicy(Qt.TabFocus)
        self.set_cover(cover)
        self.b_play = icon_button("play", f"Continue reading {name}",
                                  lambda: self.play.emit(self.name), size=12)
        self.b_play.setParent(self)
        self.b_play.setObjectName("tilePlay")
        self.b_play.setIcon(theme.icon("play", "BG", 12))
        self.b_play.setFixedSize(30, 30)
        self.b_play.move(self.W - 38, self.COVER_H - 40)
        self.b_play.hide()

    def set_cover(self, path: str | None):
        pm = QPixmap(path) if path else QPixmap()
        self.pm = None if pm.isNull() else pm
        self.update()

    def set_selected(self, on: bool):
        if on != self.selected:
            self.selected = on
            self.b_play.setVisible(on or self.underMouse())
            self.update()

    def enterEvent(self, e):
        self.b_play.show()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.b_play.setVisible(self.selected)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.name)
        elif e.button() == Qt.RightButton:
            self.menu.emit(self.name, self)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.play.emit(self.name)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.name)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.W - 1, self.COVER_H - 1)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.save()
        p.setClipPath(path)
        if self.pm is not None:
            im = self.pm
            k = max(r.width() / im.width(), r.height() / im.height())
            w, h = im.width() * k, im.height() * k
            p.drawPixmap(QRectF(r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2,
                                w, h), im, QRectF(im.rect()))
        else:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            seed = sum(map(ord, self.name)) % 360
            c1 = QColor.fromHsl(seed, 60, 70)
            c2 = QColor.fromHsl((seed + 40) % 360, 50, 30)
            g.setColorAt(0, QColor(theme.mix(theme.CARD, c1.name(), 0.7)))
            g.setColorAt(1, QColor(theme.mix(theme.BG, c2.name(), 0.6)))
            p.fillPath(path, g)
            f = QFont(theme.HEAD)
            f.setPixelSize(26)
            f.setWeight(QFont.Bold)
            p.setFont(f)
            ink = QColor(theme.WHITE)
            ink.setAlphaF(0.8)
            p.setPen(ink)
            p.drawText(r, Qt.AlignCenter,
                       "".join(w[0] for w in self.name.split()[:2]).upper() or "?")
        if self.progress is not None:          # the story read, along the bottom
            p.fillRect(QRectF(r.x(), r.bottom() - 4, r.width(), 4), QColor(0, 0, 0, 110))
            p.fillRect(QRectF(r.x(), r.bottom() - 4, r.width() * self.progress, 4),
                       QColor(theme.ACCENT))
        p.restore()
        sel = self.selected
        p.setPen(QPen(QColor(theme.ACCENT if sel else theme.BORDER_HOVER
                             if self.underMouse() else theme.BORDER), 2 if sel else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 12, 12)
        # status, top left
        f = QFont(theme.SANS)
        f.setPixelSize(10)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(self.status) + 14
        chip = QRectF(8, 8, tw, 18)
        bg = QColor(theme.BG)
        bg.setAlphaF(0.78)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(chip, 9, 9)
        p.setPen(QColor(theme.TEXT_SOFT))
        p.drawText(chip, Qt.AlignCenter, self.status)
        if self.live:                           # the game hook sends: a live dot
            p.setPen(QPen(QColor(theme.BG), 2))
            p.setBrush(QColor(theme.OK))
            p.drawEllipse(QRectF(self.W - 18, 9, 10, 10))
        # title, meta
        f = QFont(theme.HEAD)
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(2, self.COVER_H + 6, self.W - 4, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.ElideRight, self.W - 4))
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        x = 2
        if self.warn:
            pm_ = theme.pixmap("triangle-alert", "WARN_TEXT", 12)
            p.drawPixmap(QRectF(2, self.COVER_H + 29, 12, 12), pm_, QRectF(pm_.rect()))
            x = 18
        p.setPen(QColor(theme.WARN_TEXT if self.warn else theme.TEXT_2))
        p.drawText(QRectF(x, self.COVER_H + 26, self.W - x - 2, 18),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.meta, Qt.ElideRight, self.W - x - 2))


class AddGameTile(QPushButton):
    """The shelf's last tile: add a game (pick its folder)."""

    def __init__(self, slot):
        super().__init__("Add game")
        self.setObjectName("addTile")
        self.setIcon(theme.icon("plus", "TEXT_2", 18))
        self.setFixedSize(120, ShelfTile.COVER_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Add a game: pick its folder")
        self.clicked.connect(lambda: slot())


class GamesView(QWidget):
    continue_requested = Signal(str)          # switch to this game and start reading
    folder_requested = Signal(str)            # open the game-folder dialog
    hook_requested = Signal(str)              # install / remove the hook
    hook_names_requested = Signal(str, bool)  # game, on: speaker names from the name area
    character_requested = Signal(str, str)    # game, character: show in Cast
    delete_requested = Signal(str)            # delete this game (asks first)
    play_requested = Signal(str)              # start the game's .exe
    rename_requested = Signal(str)
    merge_requested = Signal(str)             # fold this game into another one
    cover_ready = Signal(str)                 # (from a worker) this game's cover was made
    vndb_found = Signal(str, object)          # (from a worker) game, VNDB results or error
    preview_requested = Signal(str, str)      # game, character: hear a sample line
    add_requested = Signal()                  # add a game (pick its folder)

    def __init__(self, cfg, log: PlayLog, voice_label: Callable[[str, str], str]):
        super().__init__()
        self.setObjectName("page")
        self.cfg, self.log, self.voice_label = cfg, log, voice_label
        self._cast_state: dict = {}           # characters section: sort + "Spoken only"
        self.cast: CastSection | None = None
        self.current: str | None = None
        self._notes_timer = QTimer(self, singleShot=True, interval=600,
                                   timeout=self._save_notes)

        # The canvas "Cover shelf + bento": a header (title, totals, the filters), the
        # games as a shelf of covers, the chosen game's bento under it.
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        head.setObjectName("toolbar")
        head.setAttribute(Qt.WA_StyledBackground, True)
        head.setFixedHeight(theme.HEADER_H)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(24, 0, 18, 0)
        hl.setSpacing(8)
        tcol = QVBoxLayout()
        tcol.setSpacing(1)
        tcol.addStretch(1)
        tcol.addWidget(label("Games", "pageTitle"))
        self.lbl_totals = ElidedLabel("", "pageSubtitle")
        tcol.addWidget(self.lbl_totals)
        tcol.addStretch(1)
        hl.addLayout(tcol, 1)
        self.b_list_more = icon_button("ellipsis", "Sort, filter and show hidden games",
                                       size=16)
        self.b_list_more.clicked.connect(lambda: self._list_menu(self.b_list_more))
        lay.addWidget(head)
        left = QWidget()                           # (the list: kept for its selection)
        left.hide()
        ll = QVBoxLayout(left)
        tucked = QWidget()
        tl = QVBoxLayout(tucked)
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
        tl.addLayout(row)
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
        tl.addLayout(frow)
        # the filters, in the header (the canvas dropdowns + Show hidden)
        for cb in (self.cb_sort, self.cb_status, self.cb_tag):
            cb.setObjectName("dropChip")
            cb.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            hl.addWidget(cb)
        self.cb_hidden.setParent(None)
        hl.addSpacing(6)
        hl.addWidget(self.cb_hidden)
        hl.addWidget(self.b_list_more)
        ll.addWidget(tucked)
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
        # the shelf
        self.shelf = QScrollArea()
        self.shelf.setObjectName("shelf")
        self.shelf.setWidgetResizable(True)
        self.shelf.setFrameShape(QFrame.NoFrame)
        self.shelf.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shelf.setFixedHeight(ShelfTile.H + 28)
        self._shelf_box = QWidget()
        self._shelf_box.setObjectName("transparent")
        self._shelf_lay = QHBoxLayout(self._shelf_box)
        self._shelf_lay.setContentsMargins(22, 14, 22, 12)
        self._shelf_lay.setSpacing(14)
        self.shelf.setWidget(self._shelf_box)
        lay.addWidget(self.shelf)
        self._tiles: dict[str, ShelfTile] = {}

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
        self.vndb_found.connect(self._on_vndb_found)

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
        every = self.game_names(True)
        n_hidden = sum(1 for n in every if self.log.game(n).get("hidden"))
        total = sum(self.log.total_seconds(n) for n in every)
        wk = sum(v for d, v in per.items() if d in week)
        self.lbl_totals.setText(" · ".join(x for x in (
            f"{len(names)} game{'s' if len(names) != 1 else ''}",
            f"{fmt_duration(total, short=True)} read" if total else "",
            f"this week {fmt_duration(wk, short=True)}" if wk else "",
            f"{n_hidden} hidden" if n_hidden and not self.cb_hidden.isChecked() else "")
            if x))
        self.list.blockSignals(True)
        self.list.clear()
        self._rows = {}
        for n in names:
            last = self._last_played(n)
            hidden = self.log.game(n).get("hidden")
            script = int(self.log.game(n).get("script_lines") or 0)
            secs = self.log.total_seconds(n)
            if not last and not secs:
                sub = "Not played yet"          # (not "0%" for some, "0 m" for others)
            else:
                pct = read_percent(self.log.seen_count(n), script)
                first = (f"{pct}% read" if pct is not None
                         else fmt_duration(secs, short=True) + " played")
                sub = f"{first}  ·  {_when(last)}"
            if self.missing(n):
                sub = "Folder missing  ·  " + sub   # first: the rest may be cut short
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
        self._fill_shelf(names)
        if not names:
            self.current = None
            self.scroll.setWidget(EmptyState("gamepad-2", "No games yet",
                                             "Games appear here once you start reading one."))
            return
        target = keep if keep in names else names[0]
        self.list.blockSignals(True)               # (the page is built once, below)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == target:
                self.list.setCurrentRow(i)
                break
        self.list.blockSignals(False)
        for name, row in self._rows.items():
            row.set_selected(name == target)
        self.show_game(target)

    def _picked(self, item, _prev=None):
        if item is not None:
            for name, row in self._rows.items():
                row.set_selected(name == item.data(Qt.UserRole))
            for name, t in self._tiles.items():
                t.set_selected(name == item.data(Qt.UserRole))
            self.show_game(item.data(Qt.UserRole))

    def _fill_shelf(self, names: list[str]):
        """The cover shelf: one tile per listed game, then Add game."""
        while self._shelf_lay.count():
            w = self._shelf_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self._tiles = {}
        for n in names:
            info = self._info(n)
            last = self._last_played(n)
            script = int(self.log.game(n).get("script_lines") or 0)
            pct = read_percent(self.log.seen_count(n), script) if script else None
            meta = " · ".join(x for x in (
                "Folder missing" if self.missing(n) else "",
                _when(last) if last else "Not played yet",
                f"{pct}%" if pct is not None else "") if x)
            got = covers.cached(self._base, n)
            t = ShelfTile(n, str(got) if got else None,
                          STATUS_LABEL.get(info.get("status", "playing"), "Playing"), meta,
                          (pct / 100) if pct is not None else None,
                          bool(info.get("hook")) and n == getattr(self, "live_game", ""),
                          self.missing(n))
            t.clicked.connect(self.select_game)
            t.play.connect(self.continue_requested.emit)
            t.menu.connect(self._more_menu)
            self._tiles[n] = t
            self._shelf_lay.addWidget(t)
        self._shelf_lay.addWidget(AddGameTile(lambda: self.add_requested.emit()),
                                  0, Qt.AlignTop)
        self._shelf_lay.addStretch(1)

    def select_game(self, g: str):
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == g:
                self.list.setCurrentRow(i)
                return

    def _make_cover(self, g: str):
        """Make the game's cover and logo from its folder in the background (once per
        run); a game with no art of its own is looked up on VNDB (Settings -> Data)."""
        info = dict(self._info(g))
        folder = info.get("path") or ""
        if g in self._cover_tried:
            return
        self._cover_tried.add(g)
        online = bool(getattr(self.cfg.settings, "vndb_covers", True))
        if not folder and not online:
            return

        def work():
            had = covers.cached(self._base, g), covers.cached_logo(self._base, g)
            got = covers.make(self._base, g, folder) if folder else None
            if got is None and online and covers.cached(self._base, g) is None:
                got = covers.vndb_auto(self._base, g, info)
            now = covers.cached(self._base, g), covers.cached_logo(self._base, g)
            if now != had or got is not None:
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
        tile = getattr(self, "_tiles", {}).get(g)
        if tile is not None and got:
            tile.set_cover(str(got))
        if g == self.current and self.isVisible():
            self.show_game(g)                     # the banner: new art / logo

    # ---------------------------------------------------------- cover from VNDB
    def _find_cover_online(self, g: str):
        """More menu -> Find cover online: search VNDB, then the user picks the entry."""
        info = dict(self._info(g))
        self._say(f"Looking up {g} on VNDB…")

        def work():
            try:
                got, _sure = covers.vndb_search(covers.search_names(g, info))
                payload = {"results": got}
            except Exception as e:
                payload = {"error": str(e)}
            try:
                self.vndb_found.emit(g, payload)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="vndb", daemon=True).start()

    def _say(self, msg: str):
        w = self.window()
        for name in ("_status_msg", "_set_status"):
            f = getattr(w, name, None)
            if callable(f):
                f(msg)
                return

    def _on_vndb_found(self, g: str, payload: dict):
        from PySide6.QtWidgets import QDialog, QListWidget
        from .components import Dialog
        from .components import info as info_dialog
        if payload.get("error"):
            info_dialog(self, "VNDB didn't answer",
                        f"Couldn't reach vndb.org: {payload['error']}")
            return
        got = payload.get("results") or []
        if not got:
            info_dialog(self, "Not on VNDB",
                        f"VNDB has no game called “{g}”. Rename the game to its full "
                        "title and try again.")
            return
        d = Dialog(self, "Which one is it?", f"VNDB entries for “{g}”. The chosen one's "
                   "cover is used (and remembered for this game).", "image")
        lst = QListWidget()
        lst.setAccessibleName("VNDB entries")
        for e in got[:8]:
            it = QListWidgetItem(covers.describe(e))
            it.setData(Qt.UserRole, e)
            lst.addItem(it)
        lst.setCurrentRow(0)
        lst.setMinimumHeight(150)
        d.content.addWidget(lst)
        d.add_button("Cancel", accept=False)
        b = d.add_button("Use this cover", "primary")
        b.setDefault(True)
        lst.itemDoubleClicked.connect(lambda _i: d.accept())
        if d.exec() != QDialog.Accepted or lst.currentItem() is None:
            return
        entry = lst.currentItem().data(Qt.UserRole)
        self.cfg.game_info(g)["vndb_id"] = entry.get("id", "")
        self.cfg.save()
        self._say(f"Getting {g}'s cover from VNDB…")

        def work():
            try:
                ok = covers.vndb_save(self._base, g, entry) is not None
            except Exception as e:
                from .. import applog
                applog.log("games", f"{g}: couldn't download the VNDB cover ({e})")
                ok = False
            if ok:
                try:
                    self.cover_ready.emit(g)
                except RuntimeError:
                    pass
        threading.Thread(target=work, name="vndb", daemon=True).start()

    # ---------------------------------------------------------- page
    def show_game(self, g: str):
        """The game's bento (the canvas "Cover shelf + bento"): the hero card (title, hook,
        status, where you left off, tags, folder, the four numbers, the actions) beside a
        year of play time (a month view one click away); then the characters, the
        sessions, and your notes with the milestones."""
        self._save_notes()
        self.current = g
        info = self._info(g)
        rec = self.log.records(g)
        chars = {n: r for n, r in self.cfg.settings.voices.get(g, {}).items() if n != NARRATOR}
        lines = max(int(info.get("lines", 0)), rec["lines"])
        for n, t in getattr(self, "_tiles", {}).items():
            t.set_selected(n == g)

        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(22, 4, 22, 24)
        v.setSpacing(14)
        art = covers.cached(self._base, g)
        if art is None or not covers.logo_checked(self._base, g):
            self._make_cover(g)

        if self.missing(g):
            folder_ = info.get("path") or ""
            self.missing_banner = Banner(
                f"Can't find the game at {folder_}. Updated to a new version? Point VN "
                "Reader to the new folder: play time, notes, cast and voices are kept.",
                "warn", "triangle-alert", "Locate new version…",
                lambda: self.folder_requested.emit(g))
            v.addWidget(self.missing_banner)
        else:
            self.missing_banner = None

        # ================================================= row A: hero | heatmap
        row_a = QHBoxLayout()
        row_a.setSpacing(14)
        hero = QFrame()
        hero.setObjectName("card")
        hv = QVBoxLayout(hero)
        hv.setContentsMargins(18, 16, 18, 16)
        hv.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(10)
        title = ElidedLabel(g, "heroTitle")
        top.addWidget(title, 1)
        engine = ENGINE_LABEL.get(info.get("engine", ""), "Engine not checked yet")
        src = SOURCE_LABEL.get(info.get("text_source", "auto"), "Automatic")
        hook_on = info.get("engine") == "renpy" and info.get("path") and \
            renpy_hook.installed(info["path"])
        from .components import StatusChip
        eb = StatusChip(f"{engine} · hook on" if hook_on else engine, "ok" if hook_on else "")
        eb.setToolTip(f"Game engine · text: {src}")
        top.addWidget(eb)
        self.cb_game_status = QComboBox()
        self.cb_game_status.setObjectName("dropChip")
        for k, t in STATUSES:
            self.cb_game_status.addItem(t, k)
        self.cb_game_status.setAccessibleName("Status")
        self.cb_game_status.setCurrentIndex(
            max(0, self.cb_game_status.findData(info.get("status", "playing"))))
        self.cb_game_status.currentIndexChanged.connect(
            lambda _i: self.set_status(g, self.cb_game_status.currentData()))
        top.addWidget(self.cb_game_status)
        hv.addLayout(top)
        # where you left off: when, how far, the time left at your pace
        total_script = int(self.log.game(g).get("script_lines") or 0)
        seen = self.log.seen_count(g)
        if read_percent(seen, total_script) is None:
            total_script = 0                 # more lines seen than the script has: unknown
        speed = lines_per_hour(rec["lines"], rec["total"])
        last = self._last_played(g)
        left = []
        if last:
            left.append(f"Left off {_when(last)}")
        if seen:
            left.append(f"line {seen:,}")
        if total_script and speed:
            hours = max(0.0, (total_script - seen) / speed)
            left.append(f"≈ {hours:.0f} h left" if hours >= 1 else
                        f"≈ {max(1, int(hours * 60))} m left")
        if rec.get("first"):
            left.append(f"first played {_day(rec['first'])}")
        hv.addWidget(ElidedLabel(" · ".join(left) or "Not played yet", "soft"))
        # tags, the folder
        trow = QHBoxLayout()
        trow.setSpacing(6)
        for t in info.get("tags") or []:
            trow.addWidget(label(f"#{t}", "pill"))
        trow.addWidget(button("Add tags" if not info.get("tags") else "Edit tags", "", "link",
                              slot=lambda: self._ask_tags(g)))
        trow.addStretch(1)
        from PySide6.QtWidgets import QLineEdit
        self.ed_tags = QLineEdit(", ".join(info.get("tags") or []))   # (the value)
        self.ed_tags.hide()
        self.ed_tags.editingFinished.connect(lambda: self.set_tags(g, self.ed_tags.text()))
        folder = info.get("path") or ""
        path = ElidedLabel(folder or "Game folder not set", "path", Qt.ElideMiddle)
        path.setMaximumWidth(300)
        trow.addWidget(path)
        if folder:
            trow.addWidget(icon_button("copy", "Copy the folder path",
                                       lambda: QGuiApplication.clipboard().setText(folder),
                                       size=13))
        hv.addLayout(trow)
        # the four numbers
        days14 = self.log.last_days(g, 14)
        today_played = bool(days14 and days14[-1][1] > 0)
        streak = current_streak(self.log.per_day(g))
        cards = [
            StatCard("history", "Play time", fmt_duration(rec["total"], short=True),
                     foot=f"{rec['sessions']} session{'s' if rec['sessions'] != 1 else ''}",
                     spark=[sec for _d, sec in days14],
                     tip="Time counted while reading with the game in front"),
            StatCard("book-open", "Lines read", f"{lines:,}",
                     foot=f"{speed:,.0f} lines per hour" if speed
                     else "Reading speed: needs more reading"),
            StatCard("zap", "Streak", str(streak), f"day{'s' if streak != 1 else ''}",
                     chip="Read today" if today_played else "", chip_tone="ok",
                     foot=f"Best: {rec['streak']} day{'s' if rec['streak'] != 1 else ''}"),
            StatCard("layers", "Story",
                     f"{100 * seen / total_script:.0f}" if total_script else "–",
                     "%" if total_script else "",
                     progress=(seen / total_script) if total_script else 0.0,
                     ring=bool(total_script),
                     foot=f"{seen:,} of {total_script:,} script lines seen" if total_script
                     else ("Script size unknown (game updated?)" if seen
                           else "Needs the game's script (Ren'Py)")),
        ]
        srow = QHBoxLayout()
        srow.setSpacing(10)
        for c in cards:
            c.setObjectName("heroStat")
            c.layout().setContentsMargins(12, 10, 12, 10)
            srow.addWidget(c, 1)
        hv.addLayout(srow)
        # actions
        arow = QHBoxLayout()
        arow.setSpacing(8)
        arow.addWidget(button("Continue reading", "book-open", "primary",
                              tip="Switch to this game and start reading",
                              slot=lambda: self.continue_requested.emit(g)))
        arow.addWidget(button("Play", "play", tip="Start the game",
                              slot=lambda: self.play_requested.emit(g)))
        arow.addStretch(1)
        arow.addWidget(button("Locate new version…" if self.missing(g) else
                              "Change game folder…", "", "link",
                              tip="A new version in another folder: play time, notes, cast "
                                  "and voices are kept",
                              slot=lambda: self.folder_requested.emit(g)))
        more = icon_button("ellipsis", "More: cover, folder, rename, merge, export, hide, "
                           "delete")
        more.clicked.connect(lambda: self._more_menu(g, more))
        arow.addWidget(more)
        hv.addLayout(arow)
        row_a.addWidget(hero, 3)

        # heatmap card: a year of play (month view: the calendar + 10 days of bars)
        heat = QFrame()
        heat.setObjectName("card")
        hm = QVBoxLayout(heat)
        hm.setContentsMargins(16, 14, 16, 14)
        hm.setSpacing(10)
        hh = QHBoxLayout()
        hh.setSpacing(8)
        self.lbl_heat = label("PLAY TIME PER DAY · LAST YEAR", "overline")
        hh.addWidget(self.lbl_heat, 1)
        from PySide6.QtWidgets import QStackedWidget
        views = QStackedWidget()
        b_view = button("Month view", "", "link")
        hh.addWidget(b_view)
        hm.addLayout(hh)
        year = QWidget()
        year.setObjectName("transparent")
        yv = QVBoxLayout(year)
        yv.setContentsMargins(0, 0, 0, 0)
        yv.setSpacing(10)
        self.heatmap = Heatmap()
        self.heatmap.set_days(self.log.per_day(g))
        self.heatmap.setToolTip("Hover a day for its play time")
        yv.addWidget(self.heatmap)
        best = rec["best_day"]
        recs = QHBoxLayout()
        recs.setSpacing(16)
        for k, val in (("Longest", fmt_duration(rec["longest"], short=True)),
                       ("Best day", fmt_duration(best[1], short=True) if best else "–"),
                       ("Days", str(rec["days_played"])),
                       ("Best streak", f"{rec['streak']} d")):
            recs.addWidget(label(f"{k} <span style='color:{theme.TEXT}'>{val}</span>",
                                 "footnote"))
        recs.addStretch(1)
        recs.addWidget(label("Less", "footnote"))
        for a in (0.0, 0.3, 0.55, 0.8, 1.0):
            sw = QLabel()
            sw.setFixedSize(10, 10)
            sw.setObjectName("heatKey")
            sw.setProperty("level", int(a * 4 + 0.01) if a else 0)
            recs.addWidget(sw)
        recs.addWidget(label("More", "footnote"))
        yv.addLayout(recs)
        yv.addStretch(1)
        views.addWidget(year)
        hm.addWidget(views, 1)

        def month_view():
            """The month view (10 days of bars + the calendar), built the first time
            it's opened (the page is rebuilt on every game switch)."""
            month = QWidget()
            month.setObjectName("transparent")
            mv = QHBoxLayout(month)
            mv.setContentsMargins(0, 0, 0, 0)
            mv.setSpacing(14)
            self.playtime = PlayTimeHistory(self.log, g)
            self.calendar = MonthCalendar(self.log, g)
            self.calendar.month_changed.connect(self.playtime.set_month)
            self.calendar.day_clicked.connect(self._show_day)
            self.playtime.cb_month.currentIndexChanged.connect(
                lambda _i: self.calendar.set_month(self.playtime.year, self.playtime.month))
            mv.addWidget(self.playtime, 3)
            mv.addWidget(self.calendar, 2)
            views.addWidget(month)

        def flip():
            if views.count() < 2:
                month_view()
            on = views.currentIndex() == 0
            views.setCurrentIndex(1 if on else 0)
            b_view.setText("Year view" if on else "Month view")
            self.lbl_heat.setText("PLAY TIME · MONTH" if on else
                                  "PLAY TIME PER DAY · LAST YEAR")
        b_view.clicked.connect(flip)
        row_a.addWidget(heat, 2)
        v.addLayout(row_a)

        # ================================================= row B
        row_b = QHBoxLayout()
        row_b.setSpacing(14)
        # characters: photo grid or list (a click opens the character in Cast)
        self.cast = CastSection(self.cfg, chars, lambda n: self.voice_label(g, n),
                                self._cast_state, portrait=_portrait)
        self.cast.open_character.connect(lambda n: self.character_requested.emit(g, n))
        self.cast.play.connect(lambda n: self.preview_requested.emit(g, n))
        row_b.addWidget(_card("", self.cast), 5, Qt.AlignTop)
        mid = QVBoxLayout()
        mid.setSpacing(14)
        # sessions + where the text came from
        ss = sorted(self.log.sessions(g), key=lambda s: -s.start)
        st = _table(["STARTED", "LENGTH", "LINES", "WORDS", "DELAY", "TEXT FROM"])
        st.setObjectName("sessionsTable")
        mono = QFont(theme.MONO)
        mono.setPixelSize(12)
        bold = QFont(theme.MONO)
        bold.setPixelSize(12)
        bold.setWeight(QFont.DemiBold)
        for i, s in enumerate(ss):
            st.insertRow(i)
            cells = [
                (_item(time.strftime("%d %b  %H:%M", time.localtime(s.start)), s.start),
                 bold, theme.ACCENT_TEXT),
                (_item(fmt_duration(s.seconds, short=True), s.seconds), mono, ""),
                (_item(s.lines), mono, ""),
                (_item(f"{s.words:,}", s.words), mono, ""),
                (_item(f"{s.avg_delay:.2f} s" if s.avg_delay is not None else "–",
                       s.avg_delay if s.avg_delay is not None else 99),
                 mono, "" if s.avg_delay is None else theme.OK_TEXT if s.avg_delay < 0.8
                 else theme.WARN_TEXT if s.avg_delay < 2.0 else theme.DANGER_TEXT),
                (_item(_mix(s.sources)), mono, ""),
            ]
            for c, (it, font, colour) in enumerate(cells):
                it.setFont(font)
                if colour:
                    it.setForeground(QColor(colour))
                st.setItem(i, c, it)
        _fit_columns(st, {1: 70, 2: 56, 3: 70, 4: 64, 5: 130})
        _fit(st, 6)
        self.sessions_table = st
        exp = button("Export to CSV…", "", "link", slot=lambda: self._export(g))
        sess = _card(f"Sessions · {len(ss)}", st, extra=exp)
        totals: dict[str, int] = {}
        for s in ss:
            for k_, n_ in s.sources.items():
                totals[k_] = totals.get(k_, 0) + n_
        if sum(totals.values()):
            sess.layout().addWidget(SourceBar(totals))
            slow = sum(1 for s in ss if s.avg_delay is not None and s.avg_delay >= 2.0)
            if slow:
                sess.layout().addWidget(label(f"{slow} slow session{'s' if slow != 1 else ''}",
                                              "footnote"))
        mid.addWidget(sess)
        # lines per character (top 10)
        top10 = sorted(chars, key=lambda n: -int(chars[n].get("lines", 0)))[:10]
        top10 = [n for n in top10 if int(chars[n].get("lines", 0))]
        if top10:
            mid.addWidget(_card("Lines per character (top 10)",
                                TopBars([(n, int(chars[n].get("lines", 0)),
                                          theme.char_colour(chars[n])) for n in top10])))
        mid.addStretch(1)
        row_b.addLayout(mid, 4)
        side = QVBoxLayout()
        side.setSpacing(14)
        self.notes = QPlainTextEdit(self.log.game(g).get("notes", ""))
        self.notes.setObjectName("notesEdit")
        self.notes.setPlaceholderText("Your notes for this game, e.g. which route you're on…")
        self.notes.setFixedHeight(96)
        self.notes.textChanged.connect(self._notes_timer.start)
        side.addWidget(_card("Notes", self.notes))
        side.addWidget(self._goal_card())
        # milestones: earned (filled, ✓) and the next ones (outlined, dimmed)
        top = max((int(r.get("lines", 0)) for r in chars.values()), default=0)
        states = milestone_states(lines, rec["total"] / 3600, top, rec["streak"])
        if states:
            box = QWidget()
            box.setObjectName("transparent")
            fl = FlowLayout(box, spacing=6)
            for text, done in states:
                pill = label(text, "pill" if done else "badge")
                if done:
                    pill.setProperty("tone", "accent")
                    pill.setToolTip("Reached")
                else:
                    pill.setProperty("dim", True)
                    pill.setToolTip("Not reached yet")
                fl.addWidget(pill)
            side.addWidget(_card("Milestones", box))
        # records (all of them)
        voice_h = rec["words"] / WORDS_PER_MIN / 60
        rows = [
            ("Average session", fmt_duration(rec["average"], short=True)),
            ("Most played day", f"{datetime.fromisoformat(best[0]).strftime('%d %b %Y')}"
                                if best else "–"),
            ("Words heard", f"{rec['words']:,} (≈ {voice_h:.1f} h)"),
            ("Fastest voice", f"{rec['fastest_delay']:.2f} s"
             if rec["fastest_delay"] is not None else "–"),
            ("Average voice delay", f"{rec['avg_delay']:.2f} s"
             if rec["avg_delay"] is not None else "–"),
        ]
        recs_w = QWidget()
        recs_w.setObjectName("transparent")
        rg = QGridLayout(recs_w)
        rg.setContentsMargins(0, 0, 0, 0)
        rg.setHorizontalSpacing(10)
        rg.setVerticalSpacing(6)
        for i, (k, val) in enumerate(rows):
            rg.addWidget(label(k, "footnote"), i, 0)
            vl = ElidedLabel(val, "strong")
            vl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rg.addWidget(vl, i, 1)
        side.addWidget(_card("Records", recs_w))
        side.addStretch(1)
        row_b.addLayout(side, 3)
        v.addLayout(row_b)
        v.addStretch(1)
        self.scroll.setWidget(body)

    GOALS = (0, 15, 30, 45, 60, 90, 120, 180)

    def _goal_card(self) -> QWidget:
        """Daily goal: today's reading (every game) against minutes a day you chose,
        and the days in a row you reached it."""
        goal = int(getattr(self.cfg.settings, "daily_goal_min", 60) or 0)
        name = (lambda m: "Off" if not m else f"{m} m" if m < 60 else
                f"{m / 60:g} h")
        pick = button(name(goal), "chevron-down", "link", tip="Minutes a day to read")
        pick.setLayoutDirection(Qt.RightToLeft)          # the chevron after the text

        def menu():
            from PySide6.QtWidgets import QMenu
            m = QMenu(self)
            for g in self.GOALS:
                a = m.addAction(name(g), lambda g=g: self._set_goal(g))
                a.setCheckable(True)
                a.setChecked(g == goal)
            m.exec(pick.mapToGlobal(pick.rect().bottomLeft()))
        pick.clicked.connect(menu)
        box = QWidget()
        box.setObjectName("transparent")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        per = self.log.per_day()
        today = date.today()
        done = per.get(today.isoformat(), 0.0)
        if goal:
            from .components import ValueBar
            frac = min(1.0, done / (goal * 60))
            v.addWidget(ValueBar(frac, 6, "OK" if frac >= 1 else "ACCENT"))
            streak, k = 0, 0 if done >= goal * 60 else 1     # today not done yet: from
            while per.get((today - timedelta(days=k)).isoformat(), 0.0) >= goal * 60:
                streak += 1                                  #  yesterday back
                k += 1
            left = goal * 60 - done
            have = fmt_duration(done, short=True) if done >= 60 else "0 m"
            text = (f"<b>{have}</b> of {name(goal)} today · " +
                    (f"{fmt_duration(left, short=True) if left >= 60 else '1 m'} to go"
                     if left > 0 else "reached"))
            if streak > 1 or (streak == 1 and left <= 0):
                text += f" · {streak} day{'s' if streak != 1 else ''} in a row"
            lbl = label(text, "soft", wrap=True)
            lbl.setTextFormat(Qt.RichText)
            v.addWidget(lbl)
        else:
            v.addWidget(label("No goal set: pick minutes a day to track", "footnote",
                              wrap=True))
        return _card("Daily goal", box, extra=pick)

    def _set_goal(self, minutes: int):
        self.cfg.settings.daily_goal_min = int(minutes)
        self.cfg.save()
        self.refresh()

    def _show_day(self, day):
        """A day clicked on the calendar: its month and its 10 days in the chart."""
        pt = self.playtime
        pt.set_month(day.year, day.month)
        pt.start = pt._window_of(day.day)
        pt._show()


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

    def _list_menu(self, anchor):
        """The list's ⋯: today / this week, sort, show hidden, status and tag filters."""
        m = QMenu(self)
        t = m.addAction(self.lbl_totals.text())
        t.setEnabled(False)
        m.addSeparator()

        def radio(menu, combo):
            grp = QActionGroup(menu)
            for i in range(combo.count()):
                a = menu.addAction(combo.itemText(i))
                a.setCheckable(True)
                a.setChecked(i == combo.currentIndex())
                a.triggered.connect(lambda _=False, i=i: combo.setCurrentIndex(i))
                grp.addAction(a)
        m.addSection("Sort")
        radio(m, self.cb_sort)
        m.addSeparator()
        h = m.addAction("Show hidden games")
        h.setCheckable(True)
        h.setChecked(self.cb_hidden.isChecked())
        h.toggled.connect(self.cb_hidden.setChecked)
        radio(m.addMenu("Status: " + self.cb_status.currentText()), self.cb_status)
        if self.cb_tag.count() > 1:
            radio(m.addMenu("Tag: " + self.cb_tag.currentText()), self.cb_tag)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _ask_tags(self, g: str):
        from .components import prompt
        text, ok = prompt(self, "Tags", "Tags for this game, separated by commas:",
                          ", ".join(self._info(g).get("tags") or []))
        if ok:
            self.set_tags(g, text)
            self.ed_tags.setText(text)

    def _more_menu(self, g: str, anchor):
        info = self._info(g)
        m = QMenu(self)
        m.setToolTipsVisible(True)
        sm = m.addMenu(theme.icon("circle-check", "TEXT_2"),
                       "Status: " + STATUS_LABEL.get(info.get("status", "playing"), "Playing"))
        grp = QActionGroup(sm)
        for k, t in STATUSES:
            a = sm.addAction(t)
            a.setCheckable(True)
            a.setChecked(k == info.get("status", "playing"))
            a.triggered.connect(lambda _=False, k=k: (
                self.cb_game_status.setCurrentIndex(self.cb_game_status.findData(k))))
            grp.addAction(a)
        tags = ", ".join(info.get("tags") or [])
        m.addAction(theme.icon("square-pen", "TEXT_2"), f"Tags: {tags}…" if tags else "Add tags…",
                    lambda: self._ask_tags(g))
        if info.get("path"):
            m.addAction(theme.icon("copy", "TEXT_2"), "Copy the folder path",
                        lambda: QGuiApplication.clipboard().setText(info["path"]))
        fa = m.addAction(theme.icon("image", "TEXT_2"), "Find cover online (VNDB)…",
                         lambda: self._find_cover_online(g))
        fa.setToolTip("Look the game up on vndb.org and use its cover (only the game's "
                      "name is sent)")
        m.addSeparator()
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
        nm = m.addAction(theme.icon("scan-text", "TEXT_2"),
                         "Speaker names from the name area (OCR)")
        nm.setCheckable(True)
        nm.setChecked(bool(info.get("hook_name_ocr")))
        nm.setToolTip("For a game whose hook shows everyone as the narrator: read each "
                      "speaker's name from the name area on screen (blank = narrator)")
        nm.toggled.connect(lambda on: self.hook_names_requested.emit(g, on))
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
