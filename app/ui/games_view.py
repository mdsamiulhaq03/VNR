"""Games tab: the library of every game (a "Jump back in" strip of the recent ones,
then all games as a poster grid or a list, with search, sort and filters) and a page
for each game (its art behind see-through panels; tabs for the overview, statistics,
characters, reading, sessions, milestones and your notes)."""
from __future__ import annotations

import threading

import csv
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QEasingCurve, QRectF, QSize, Qt, QTimer, QUrl, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication,
                           QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPixmapCache, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QToolTip,
                               QVBoxLayout, QWidget)

from .. import covers
from .. import game_library as gl
from .. import milestones as ms
from ..config import NARRATOR
from ..game_scripts import renpy_hook
from ..game_scripts.detect import ENGINE_LABEL
from ..playtime import PlayLog, current_streak, fmt_duration, lines_per_hour
from . import theme
from .components import (Banner, ElidedLabel, EmptyState, FlowLayout, GridFlow,
                         SearchField, SegmentedControl, StatCard, button, chip, icon_button,
                         label, section)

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


# ------------------------------------------------------------------ library (L2)
# Art on cards is the game's own picture, so the text and badges on it stay light on a
# dark veil in both themes (like a film poster); everything off the art uses the theme.
ON_ART = "#F4F1FA"
ON_ART_SOFT = "#D6D1E3"
ART_VEIL = QColor(11, 10, 18)
BADGE_TONE = {"now": "#86EFAC", "missing": "#FCA5A5", "updated": "#FCD34D", "new": "#DDD6FE",
              "not_started": "#D6D1E3"}
BADGE_DOT = {"now": "#22C55E", "missing": "#EF4444", "updated": "#F59E0B", "new": "#A78BFA",
             "not_started": "#8F88A6"}


def _art(path: str | None, w: int, h: int) -> QPixmap | None:
    """The picture at path, cropped to fill w x h (cached by file and size)."""
    if not path or w <= 0 or h <= 0:
        return None
    try:
        stamp = int(Path(path).stat().st_mtime)
    except OSError:
        return None
    key = f"gv|{path}|{stamp}|{w}x{h}"
    pm = QPixmap()
    if QPixmapCache.find(key, pm):
        return pm
    src = QPixmap(path)
    if src.isNull():
        return None
    pm = src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    pm = pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
    QPixmapCache.insert(key, pm)
    return pm


def _seed_gradient(name: str, r: QRectF) -> QLinearGradient:
    """A game with no art yet: a gradient from its name (always the same for a name)."""
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    seed = sum(map(ord, name)) % 360
    g.setColorAt(0, QColor.fromHsl(seed, 70, 92))
    g.setColorAt(0.55, QColor.fromHsl((seed + 30) % 360, 60, 44))
    g.setColorAt(1, QColor.fromHsl((seed + 50) % 360, 50, 18))
    return g


def _paint_badge(p: QPainter, x: float, y: float, key: str, text: str) -> QRectF:
    f = QFont(theme.SANS)
    f.setPixelSize(11)
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    w = p.fontMetrics().horizontalAdvance(text) + 26
    r = QRectF(x, y, w, 22)
    bg = QColor(ART_VEIL)
    bg.setAlphaF(0.8)
    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(r, 11, 11)
    p.setBrush(QColor(BADGE_DOT.get(key, "#8F88A6")))
    p.drawEllipse(QRectF(x + 9, y + 8, 6, 6))
    p.setPen(QColor(BADGE_TONE.get(key, ON_ART_SOFT)))
    p.drawText(QRectF(x + 19, y, w - 22, 22), Qt.AlignVCenter | Qt.AlignLeft, text)
    return r


ACTION_ICON = {"play": "play", "resume": "rotate-ccw", "locate": "download"}
ACTION_TIP = {"play": "Play {}: start the game and read it aloud",
              "resume": "Resume {}: start the game and read it aloud",
              "locate": "{}: the game's folder is gone. Locate the new version"}


class PosterCard(QWidget):
    """A game in the library grid: its tall cover (badge top left, the play / resume /
    locate button bottom right, the story read along the bottom edge), then its title
    and "developer · play time". Click: the game's page; double-click: play;
    right-click: its menu."""

    opened = Signal(str)
    action = Signal(str, str)          # name, "play" | "resume" | "locate"
    menu = Signal(str, object)
    TEXT_H = 48

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.poster: str | None = None
        self.badge: tuple[str, str] | None = None
        self.meta, self.warn, self.progress, self.kind = "", False, None, "play"
        self._zoom = 0.0
        self._anim = QVariantAnimation(self, duration=120, startValue=0.0, endValue=1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._zoomed)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, poster, badge, meta, warn, progress, kind):
        self.poster, self.badge, self.meta = poster, badge, meta
        self.warn, self.progress, self.kind = warn, progress, kind
        self.setToolTip(self.name)
        self.setAccessibleName(f"{self.name}. {badge[1] + '. ' if badge else ''}{meta}")
        self.update()

    def set_poster(self, path: str | None):
        self.poster = path
        self.update()

    def _zoomed(self, v):
        self._zoom = float(v)
        self.update()

    def hasHeightForWidth(self):                       # noqa: N802
        return True

    def heightForWidth(self, w):                       # noqa: N802
        return round(w * 1.5) + self.TEXT_H

    def sizeHint(self):                                # noqa: N802
        return QSize(170, self.heightForWidth(170))

    def _cover(self) -> QRectF:
        return QRectF(0.5, 0.5, self.width() - 1, round(self.width() * 1.5) - 1)

    def _button(self) -> QRectF:
        c = self._cover()
        return QRectF(c.right() - 45, c.bottom() - 45, 36, 36)

    def enterEvent(self, e):
        self._anim.setDirection(QVariantAnimation.Forward)
        self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim.setDirection(QVariantAnimation.Backward)
        self._anim.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self._button().contains(e.position()):
                self.action.emit(self.name, self.kind)
            else:
                self.opened.emit(self.name)
        elif e.button() == Qt.RightButton:
            self.menu.emit(self.name, self)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and not self._button().contains(e.position()):
            self.action.emit(self.name, self.kind)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.opened.emit(self.name)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self._cover()
        clip = QPainterPath()
        clip.addRoundedRect(r, 12, 12)
        p.save()
        p.setClipPath(clip)
        pm = _art(self.poster, int(r.width()), int(r.height()))
        if pm is not None:
            k = 1.0 + 0.03 * self._zoom
            w, h = r.width() * k, r.height() * k
            p.drawPixmap(QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h), pm,
                         QRectF(pm.rect()))
        else:
            p.fillPath(clip, _seed_gradient(self.name, r))
            f = QFont(theme.HEAD)
            f.setPixelSize(max(16, int(r.width() / 8)))
            f.setWeight(QFont.Bold)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 225))
            p.drawText(r.adjusted(12, 12, -12, -60), Qt.AlignCenter | Qt.TextWordWrap,
                       self.name.upper())
        veil = QLinearGradient(r.topLeft(), r.bottomLeft())
        veil.setColorAt(0.55, QColor(11, 10, 18, 0))
        veil.setColorAt(1.0, QColor(11, 10, 18, 150))
        p.fillRect(r, veil)
        if self.progress is not None:
            p.fillRect(QRectF(r.x(), r.bottom() - 3, r.width(), 3), QColor(0, 0, 0, 140))
            p.fillRect(QRectF(r.x(), r.bottom() - 3, r.width() * self.progress, 3),
                       QColor(theme.ACCENT))
        if self.badge:
            _paint_badge(p, r.x() + 8, r.y() + 8, *self.badge)
        b = self._button()
        locate = self.kind == "locate"
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3A3550") if locate else QColor(theme.ACCENT))
        p.drawEllipse(b)
        icon = theme.pixmap(ACTION_ICON[self.kind], "#F4F1FA" if locate else "ON_ACCENT", 15)
        p.drawPixmap(QRectF(b.center().x() - 7.5, b.center().y() - 7.5, 15, 15), icon,
                     QRectF(icon.rect()))
        p.restore()
        hover = self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(theme.ACCENT if self.hasFocus() else theme.BORDER_HOVER
                             if hover else theme.BORDER), 2 if self.hasFocus() else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 12, 12)
        f = QFont(theme.HEAD)
        f.setPixelSize(14)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        y = r.bottom() + 6
        p.drawText(QRectF(1, y, self.width() - 2, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.ElideRight, self.width() - 2))
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.WARN_TEXT if self.warn else theme.TEXT_2))
        p.drawText(QRectF(1, y + 20, self.width() - 2, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.meta, Qt.ElideRight, self.width() - 2))


class JumpCard(QWidget):
    """"Jump back in": a recent game as a wide card on its banner: badge, title,
    "developer · play time · when", the last line read, how far, and Resume."""

    opened = Signal(str)
    action = Signal(str, str)
    H = 196

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.banner: str | None = None
        self.badge = None
        self.meta, self.line, self.who, self.progress, self.kind = "", "", "", None, "resume"
        self.setFixedHeight(self.H)
        self.setMinimumWidth(220)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.b_go = QPushButton("Resume", self)
        self.b_go.setObjectName("primary")
        self.b_go.setProperty("small", True)
        self.b_go.setCursor(Qt.PointingHandCursor)
        self.b_go.clicked.connect(lambda: self.action.emit(self.name, self.kind))

    def set_data(self, banner, badge, meta, who, line, progress, kind):
        self.banner, self.badge, self.meta = banner, badge, meta
        self.who, self.line, self.progress, self.kind = who, line, progress, kind
        self.b_go.setText({"resume": "Resume", "play": "Play", "locate": "Locate"}[kind])
        self.b_go.setIcon(theme.icon(ACTION_ICON[kind], "ON_ACCENT", 14))
        self.b_go.setAccessibleName(f"{self.b_go.text()} {self.name}")
        self.b_go.adjustSize()
        self._place()
        self.update()

    def set_banner(self, path):
        self.banner = path
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()

    def _place(self):
        self.b_go.move(self.width() - self.b_go.width() - 16, self.H - self.b_go.height() - 16)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.opened.emit(self.name)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.width() - 1, self.H - 1)
        clip = QPainterPath()
        clip.addRoundedRect(r, 16, 16)
        p.setClipPath(clip)
        pm = _art(self.banner, int(r.width()), int(r.height()))
        if pm is not None:
            p.drawPixmap(r, pm, QRectF(pm.rect()))
        else:
            p.fillPath(clip, _seed_gradient(self.name, r))
        veil = QLinearGradient(r.topLeft(), r.topRight())
        veil.setColorAt(0, QColor(11, 10, 18, 238))
        veil.setColorAt(0.6, QColor(11, 10, 18, 140))
        veil.setColorAt(1, QColor(11, 10, 18, 30))
        p.fillRect(r, veil)
        p.setClipping(False)
        p.setPen(QPen(QColor(theme.ACCENT if self.underMouse() else theme.BORDER), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 16, 16)
        x, w = 16, self.width() - 32
        if self.badge:
            _paint_badge(p, x, 16, *self.badge)
        f = QFont(theme.HEAD)
        f.setPixelSize(20)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(ON_ART))
        p.drawText(QRectF(x, 74, w, 26), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.ElideRight, w))
        f = QFont(theme.SANS)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(ON_ART_SOFT))
        p.drawText(QRectF(x, 100, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.meta, Qt.ElideRight, w))
        line = (f"{self.who}: " if self.who else "") + (f"“{self.line}”" if self.line else "")
        if line:
            p.setPen(QColor(184, 178, 200))
            p.drawText(QRectF(x, 120, w - 10, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(line, Qt.ElideRight, w - 10))
        bar_w = self.width() - 32 - self.b_go.width() - 64
        if self.progress is not None and bar_w > 40:
            y = self.H - 16 - self.b_go.height() / 2 - 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 36))
            p.drawRoundedRect(QRectF(x, y, bar_w, 4), 2, 2)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(x, y, bar_w * self.progress, 4), 2, 2)
            f = QFont(theme.MONO)
            f.setPixelSize(11)
            p.setFont(f)
            p.setPen(QColor(ON_ART))
            p.drawText(QRectF(x + bar_w + 8, y - 8, 48, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{round(self.progress * 100)}%")


class GameRow(QWidget):
    """A game in the list view: small cover, title and developer, its badge and status,
    version, play time, last played, and the play / resume / locate button."""

    opened = Signal(str)
    action = Signal(str, str)
    menu = Signal(str, object)
    H = 64

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.poster = None
        self.cells: dict = {}
        self.badge, self.kind, self.warn = None, "play", False
        self.setFixedHeight(self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.TabFocus)

    def set_data(self, poster, badge, cells: dict, warn: bool, kind: str):
        self.poster, self.badge, self.cells, self.warn, self.kind = poster, badge, cells, warn, kind
        self.setAccessibleName(f"{self.name}. {cells.get('sub', '')}")
        self.update()

    def set_poster(self, path):
        self.poster = path
        self.update()

    def _cols(self):
        w = self.width() - 16
        x = 60
        spec = [("title", 0.30), ("state", 0.22), ("version", 0.11), ("time", 0.12),
                ("last", 0.15)]
        rest = w - x - 44
        out = {}
        for k, f in spec:
            out[k] = QRectF(x, 0, rest * f - 10, self.H)
            x += rest * f
        out["button"] = QRectF(self.width() - 48, (self.H - 32) / 2, 32, 32)
        return out

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self._cols()["button"].contains(e.position()):
                self.action.emit(self.name, self.kind)
            else:
                self.opened.emit(self.name)
        elif e.button() == Qt.RightButton:
            self.menu.emit(self.name, self)

    def mouseDoubleClickEvent(self, e):
        self.action.emit(self.name, self.kind)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.opened.emit(self.name)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.underMouse() or self.hasFocus():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.HOVER))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 2, 0, -2), 10, 10)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawLine(0, self.H - 1, self.width(), self.H - 1)
        t = QRectF(12, 5, 36, 54)
        clip = QPainterPath()
        clip.addRoundedRect(t, 6, 6)
        p.save()
        p.setClipPath(clip)
        pm = _art(self.poster, 36, 54)
        if pm is not None:
            p.drawPixmap(t, pm, QRectF(pm.rect()))
        else:
            p.fillPath(clip, _seed_gradient(self.name, t))
        p.restore()
        c = self._cols()
        f = QFont(theme.HEAD)
        f.setPixelSize(14)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        tr = c["title"]
        p.drawText(QRectF(tr.x(), 12, tr.width(), 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.ElideRight, int(tr.width())))
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(tr.x(), 33, tr.width(), 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.cells.get("dev", ""), Qt.ElideRight,
                                              int(tr.width())))
        sr = c["state"]
        x = sr.x()
        if self.badge:
            f.setPixelSize(11)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(self.badge[1]) + 22
            br = QRectF(x, (self.H - 20) / 2, tw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.CHIP))
            p.drawRoundedRect(br, 10, 10)
            p.setBrush(QColor(BADGE_DOT.get(self.badge[0], theme.TEXT_3)))
            p.drawEllipse(QRectF(x + 8, self.H / 2 - 3, 6, 6))
            p.setPen(QColor(theme.TEXT))
            p.drawText(br.adjusted(17, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.badge[1])
            x += tw + 8
        f = QFont(theme.SANS)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.WARN_TEXT if self.warn else theme.TEXT_SOFT))
        p.drawText(QRectF(x, 0, max(0.0, sr.right() - x), self.H), Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.cells.get("status", ""), Qt.ElideRight,
                                              int(max(0.0, sr.right() - x))))
        mono = QFont(theme.MONO)
        mono.setPixelSize(11)
        for k in ("version", "time", "last"):
            p.setFont(mono if k != "last" else f)
            p.setPen(QColor(theme.TEXT if k == "time" else theme.TEXT_SOFT))
            p.drawText(c[k], Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(self.cells.get(k, ""), Qt.ElideRight,
                                                  int(c[k].width())))
        b = c["button"]
        locate = self.kind == "locate"
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.CHIP) if locate else QColor(theme.ACCENT))
        p.drawEllipse(b)
        icon = theme.pixmap(ACTION_ICON[self.kind], "TEXT" if locate else "ON_ACCENT", 13)
        p.drawPixmap(QRectF(b.center().x() - 6.5, b.center().y() - 6.5, 13, 13), icon,
                     QRectF(icon.rect()))


# ------------------------------------------------------------------ profile (P5)
class ProfileBackdrop(QWidget):
    """The game's page: its banner (blurred) fills the page under a veil of the theme's
    background, light at the top so the art shows behind the title, nearly solid
    lower down where the panels are."""

    def __init__(self):
        super().__init__()
        self.setObjectName("profilePage")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.path: str | None = None
        self.name = ""

    def set_art(self, name: str, path: str | None):
        self.name, self.path = name, path
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, QColor(theme.BG))
        pm = _art(self.path, self.width(), max(1, int(self.height() * 0.62)))
        top = QRectF(0, 0, self.width(), self.height() * 0.62)
        if pm is not None:
            p.drawPixmap(top, pm, QRectF(pm.rect()))
        elif self.name:
            g = _seed_gradient(self.name, top)
            p.fillRect(top, g)
        veil = QLinearGradient(0, 0, 0, self.height())
        bg = QColor(theme.BG)
        for at, a in ((0.0, 0.55), (0.35, 0.86), (0.62, 1.0), (1.0, 1.0)):
            c = QColor(bg)
            c.setAlphaF(a)
            veil.setColorAt(at, c)
        p.fillRect(r, veil)


class BarStrip(QWidget):
    """A small bar chart: one bar per value (labels under some), the newest highlighted;
    hover a bar for its tip."""

    def __init__(self, values: list[float], tips: list[str], labels: list[str] | None = None,
                 height: int = 120, highlight_last: bool = True, label_every: int = 1):
        super().__init__()
        self.values, self.tips = values, tips
        self.labels = labels or []
        self.every = max(1, label_every)
        self.hl = highlight_last
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.setMinimumWidth(120)
        self.setAccessibleName("Bar chart: " + "; ".join(t for t in tips if t)[:400])

    def _bars(self):
        n = max(1, len(self.values))
        lab = 16 if self.labels else 0
        gap = 3 if n > 20 else 6
        bw = max(2.0, (self.width() - gap * (n - 1)) / n)
        top = max(self.values, default=0) or 1
        h = self.height() - lab - 2
        out = []
        for i, v in enumerate(self.values):
            bh = max(2.0, h * v / top) if v > 0 else 2.0
            out.append(QRectF(i * (bw + gap), h - bh, bw, bh))
        return out, h

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bars, h = self._bars()
        acc = QColor(theme.ACCENT)
        mid = QColor(theme.ACCENT)
        mid.setAlphaF(0.55)
        for i, (r, v) in enumerate(zip(bars, self.values)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.TRACK) if v <= 0 else
                       acc if (self.hl and i == len(bars) - 1) else mid)
            p.drawRoundedRect(r, 2.5, 2.5)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawLine(0, int(h) + 1, self.width(), int(h) + 1)
        if self.labels:
            f = QFont(theme.SANS)
            f.setPixelSize(10)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT_2))
            for i, (r, t) in enumerate(zip(bars, self.labels)):
                if t and i % self.every == 0:
                    x = min(max(0.0, r.center().x() - 24), self.width() - 48.0)
                    p.drawText(QRectF(x, h + 3, 48, 14), Qt.AlignCenter, t)

    def mouseMoveEvent(self, e):
        bars, _h = self._bars()
        for r, t in zip(bars, self.tips):
            if r.left() - 2 <= e.position().x() <= r.right() + 2:
                QToolTip.showText(e.globalPosition().toPoint(), t, self)
                return
        QToolTip.hideText()


class SplitRing(QWidget):
    """A ring split into parts (dialogue / narration), with the total in the middle."""

    def __init__(self, parts: list[tuple[float, str]], centre: str, caption: str):
        super().__init__()
        self.parts, self.centre, self.caption = parts, centre, caption
        self.setFixedSize(116, 116)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(8, 8, 100, 100)
        total = sum(v for v, _c in self.parts) or 1
        p.setPen(QPen(QColor(theme.TRACK), 14, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(r, 0, 360 * 16)
        start = 90 * 16
        for v, c in self.parts:
            span = -int(360 * 16 * v / total)
            p.setPen(QPen(QColor(c), 14, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(r, start, span)
            start += span
        f = QFont(theme.HEAD)
        f.setPixelSize(17)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(0, 38, 116, 24), Qt.AlignCenter, self.centre)
        f = QFont(theme.SANS)
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(0, 60, 116, 16), Qt.AlignCenter, self.caption)


class StarRating(QWidget):
    """Five stars; click one to rate, click the same again to clear."""
    changed = Signal(int)

    def __init__(self, value: int = 0):
        super().__init__()
        self.value = value
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.btns = []
        for n in range(1, 6):
            b = QPushButton()
            b.setObjectName("star")
            b.setFixedSize(32, 32)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{n} of 5")
            b.setAccessibleName(f"Rate {n} of 5")
            b.clicked.connect(lambda _=False, n=n: self.set_value(0 if n == self.value else n,
                                                                  emit=True))
            lay.addWidget(b)
            self.btns.append(b)
        lay.addStretch(1)
        self.set_value(value)

    def set_value(self, v: int, emit: bool = False):
        self.value = v
        for i, b in enumerate(self.btns):
            b.setIcon(theme.icon("star", "WARN" if i < v else "BORDER_STRONG", 20))
            b.setIconSize(QSize(20, 20))
        if emit:
            self.changed.emit(v)


def _glass(title: str = "", *widgets, extra: QWidget | None = None,
           margins=(16, 14, 16, 14)) -> QFrame:
    """A panel on the game's page (see-through over its art)."""
    c = _card(title, *widgets, extra=extra, margins=margins)
    c.setObjectName("glassCard")
    return c


def _tile(caption: str, value: str, foot: str = "") -> QFrame:
    """A number with its caption and a footnote."""
    f = QFrame()
    f.setObjectName("glassCard")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 10, 14, 10)
    v.setSpacing(1)
    v.addWidget(label(caption, "footnote"))
    val = label(value, "tileValue")
    v.addWidget(val)
    if foot:
        v.addWidget(ElidedLabel(foot, "footnote"))
    return f


def _row(*items, spacing: int = 14) -> QHBoxLayout:
    h = QHBoxLayout()
    h.setSpacing(spacing)
    for it in items:
        if isinstance(it, tuple):
            w, stretch = it
        else:
            w, stretch = it, 0
        if isinstance(w, QHBoxLayout) or isinstance(w, QVBoxLayout):
            h.addLayout(w, stretch)
        else:
            h.addWidget(w, stretch)
    return h


PROFILE_TABS = [("overview", "Overview"), ("stats", "Statistics"), ("cast", "Characters"),
                ("reading", "Reading"), ("sessions", "Sessions"), ("milestones", "Milestones"),
                ("notes", "Notes")]


def _esc(text: str) -> str:
    import html
    return html.escape(text or "", quote=False)


def _avatar(rec: dict, name: str, size: int) -> QLabel:
    """A character's round portrait (or a circle in their colour with an initial)."""
    lb = QLabel()
    lb.setFixedSize(size, size)
    lb.setAccessibleName(name)
    pm = _pixmap(_portrait(rec))
    canvas = QPixmap(size, size)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, size, size))
    p.setClipPath(path)
    if pm is not None:
        sc = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap(0, 0, sc, (sc.width() - size) // 2, 0, size, size)
    else:
        col = _name_colour(rec) or QColor(theme.ACCENT)
        p.fillPath(path, QColor(theme.mix(theme.CARD, col.name(), 0.55)))
        f = QFont(theme.HEAD)
        f.setPixelSize(int(size * 0.42))
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    lb.setPixmap(canvas)
    return lb



class GamesView(QWidget):
    """The Games page: the library (canvas "L2 Jump back in + grid") and a game's page
    (canvas "P5 Cinematic glass", seven tabs). Click a game to open its page; Back
    (Esc, Alt+Left, the mouse's back button) returns to the library as it was."""

    continue_requested = Signal(str)          # switch to this game and start reading
    folder_requested = Signal(str)            # open the game-folder dialog
    hook_requested = Signal(str)              # install / remove the hook
    hook_names_requested = Signal(str, bool)  # game, on: speaker names from the name area
    character_requested = Signal(str, str)    # game, character: show in Cast
    delete_requested = Signal(str)            # delete this game (asks first)
    play_requested = Signal(str)              # start the game's .exe and read it
    launch_requested = Signal(str)            # only start the game's .exe
    rename_requested = Signal(str)
    rename_to_requested = Signal(str, str)    # old name, new name (the edit dialog)
    merge_requested = Signal(str)             # fold this game into another one
    cover_ready = Signal(str)                 # (from a worker) this game's cover was made
    vndb_found = Signal(str, object)          # (from a worker) game, VNDB results or error
    preview_requested = Signal(str, str)      # game, character: hear a sample line
    add_requested = Signal()                  # add a game (pick its folder)
    quotes_requested = Signal()               # open History's quotes

    def __init__(self, cfg, log: PlayLog, voice_label: Callable[[str, str], str]):
        super().__init__()
        self.setObjectName("page")
        self.cfg, self.log, self.voice_label = cfg, log, voice_label
        self._cast_state: dict = {}           # characters section: sort + "Spoken only"
        self.cast: CastSection | None = None
        self.current: str | None = None
        self.live_provider: Callable[[], str] = lambda: ""
        self.notes = None
        self._notes_timer = QTimer(self, singleShot=True, interval=600,
                                   timeout=self._save_notes)
        self._review_timer = QTimer(self, singleShot=True, interval=600,
                                    timeout=self._save_review)
        self._search_timer = QTimer(self, singleShot=True, interval=150,
                                    timeout=self._apply)
        self._base = Path(cfg.path).parent          # covers live next to settings.json
        self._cover_tried: set[str] = set()
        self._cards: dict[str, PosterCard] = {}
        self._rows: dict[str, GameRow] = {}
        self._jump: list[JumpCard] = []
        self._order: list[str] = []
        self._tab = "overview"
        prefs = dict(getattr(cfg.settings, "games_view_prefs", {}) or {})
        self.filters = gl.Filters(developer=prefs.get("developer", ""),
                                  tag=prefs.get("tag", ""),
                                  badges=set(prefs.get("badges") or []))
        self.view_mode = prefs.get("view", "grid")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self._build_models(prefs)
        self._build_library()
        self._build_profile()
        self.cover_ready.connect(self._on_cover)
        self.vndb_found.connect(self._on_vndb_found)
        for keys in ("Esc", "Alt+Left"):
            sc = QShortcut(QKeySequence(keys), self.profile, activated=self.back)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
        sc = QShortcut(QKeySequence("Ctrl+F"), self.library, activated=self._focus_search)
        sc.setContext(Qt.WidgetWithChildrenShortcut)

    # ---------------------------------------------------------- the filter state
    def _build_models(self, prefs: dict):
        """The sort / status / tag / hidden choices. (Combo boxes and a check box: the
        header's chips and menus set them; kept as the one place the state lives.)"""
        self._models = QWidget(self)
        self._models.hide()
        self.cb_sort = QComboBox(self._models)
        for key, text in gl.SORTS:
            self.cb_sort.addItem(text, key)
        self.cb_sort.setAccessibleName("Sort games")
        self.cb_sort.setCurrentIndex(max(0, self.cb_sort.findData(prefs.get("sort", "recent"))))
        self.cb_status = QComboBox(self._models)
        self.cb_status.addItem("Any status", "")
        for k, t in gl.CHIPS[1:]:
            self.cb_status.addItem(t, k)
        self.cb_status.setAccessibleName("Filter by status")
        self.cb_tag = QComboBox(self._models)
        self.cb_tag.setAccessibleName("Filter by tag or genre")
        self.cb_hidden = QCheckBox("Show hidden", self._models)
        self.cb_sort.currentIndexChanged.connect(lambda _i: self._apply(save=True))
        self.cb_status.currentIndexChanged.connect(lambda _i: self._apply())
        self.cb_tag.currentIndexChanged.connect(lambda _i: self._apply(save=True))
        self.cb_hidden.toggled.connect(lambda _on: self._apply())
        self.list = QListWidget(self._models)      # the shown games, in order (and the
        self.list.currentItemChanged.connect(self._picked)   # selection)

    def _save_prefs(self):
        self.cfg.settings.games_view_prefs = {
            "sort": self.cb_sort.currentData(), "view": self.view_mode,
            "developer": self.filters.developer, "tag": self.cb_tag.currentData() or "",
            "badges": sorted(self.filters.badges)}
        self.cfg.save()

    # ---------------------------------------------------------- library page
    def _build_library(self):
        self.library = QWidget()
        self.library.setObjectName("page")
        outer = QVBoxLayout(self.library)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        head.setObjectName("toolbar")
        head.setAttribute(Qt.WA_StyledBackground, True)
        head.setFixedHeight(theme.HEADER_H)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(24, 0, 24, 0)
        hl.setSpacing(14)
        hl.addWidget(label("Games", "libTitle"))
        self.search = SearchField("Search by title, developer or tag")
        self.search.setFixedWidth(360)
        self.search.setFixedHeight(36)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        hl.addWidget(self.search)
        hl.addStretch(1)
        self.lbl_totals = ElidedLabel("", "pageSubtitle")
        self.lbl_totals.setMinimumWidth(120)
        hl.addWidget(self.lbl_totals, 1)
        hl.addWidget(button("Add game", "plus", "primary", tip="Add a game: pick its folder",
                            slot=lambda: self.add_requested.emit()))
        outer.addWidget(head)

        self.lib_scroll = QScrollArea()
        self.lib_scroll.setObjectName("libScroll")
        self.lib_scroll.setWidgetResizable(True)
        self.lib_scroll.setFrameShape(QFrame.NoFrame)
        self.lib_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 14, 24, 24)
        v.setSpacing(14)
        self.jump_head = QWidget()
        self.jump_head.setObjectName("transparent")
        jh = QHBoxLayout(self.jump_head)
        jh.setContentsMargins(0, 0, 0, 0)
        jh.setSpacing(10)
        jh.addWidget(label("Jump back in", "libSection"))
        jh.addWidget(label("your three most recent", "footnote"))
        jh.addStretch(1)
        v.addWidget(self.jump_head)
        self.jump_row = QHBoxLayout()
        self.jump_row.setSpacing(16)
        v.addLayout(self.jump_row)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label("All games", "libSection"))
        self.lbl_count = label("", "footnote")
        bar.addWidget(self.lbl_count)
        bar.addStretch(1)
        self.chips: dict[str, QPushButton] = {}
        for key, text in gl.CHIPS:
            b = QPushButton(text)
            b.setObjectName("chipFilter")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_chip(k))
            self.chips[key] = b
            bar.addWidget(b)
        sep = QFrame()
        sep.setObjectName("vline")
        sep.setFixedSize(1, 20)
        bar.addSpacing(4)
        bar.addWidget(sep)
        bar.addSpacing(4)
        self.b_sort = button("", "arrow-up-down", "", tip="Sort the games")
        self.b_sort.setObjectName("chipFilter")
        self.b_sort.clicked.connect(self._sort_menu)
        bar.addWidget(self.b_sort)
        self.b_filters = button("More filters", "funnel", "", tip="Developer, tag or genre, "
                                "updated, new, missing, hidden games")
        self.b_filters.setObjectName("chipFilter")
        self.b_filters.clicked.connect(self._filters_menu)
        bar.addWidget(self.b_filters)
        self.seg_view = SegmentedControl([("grid", ""), ("list", "")], self.view_mode,
                                         icons={"grid": "layout-grid", "list": "list"})
        self.seg_view.setToolTip("Grid or list")
        for k, t in (("grid", "Grid view"), ("list", "List view")):
            self.seg_view._btns[k].setToolTip(t)
            self.seg_view._btns[k].setAccessibleName(t)
        self.seg_view.changed.connect(self._set_view)
        bar.addWidget(self.seg_view)
        v.addLayout(bar)

        self.grid = GridFlow(min_w=156, spacing=16)
        v.addWidget(self.grid)
        self.rows_box = QWidget()
        self.rows_box.setObjectName("transparent")
        self.rows_lay = QVBoxLayout(self.rows_box)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(0)
        v.addWidget(self.rows_box)
        self.empty = EmptyState("gamepad-2", "No games yet",
                                "Add a game: pick its folder. Games you read also appear "
                                "here by themselves.")
        v.addWidget(self.empty)
        self.no_match = QWidget()
        self.no_match.setObjectName("transparent")
        nm = QVBoxLayout(self.no_match)
        nm.setContentsMargins(0, 30, 0, 0)
        nm.addWidget(EmptyState("search", "No games match", "Nothing matches the search and "
                                "filters."))
        clear = button("Clear search and filters", "", "link", slot=self._clear_filters)
        nm.addWidget(clear, 0, Qt.AlignHCenter)
        v.addWidget(self.no_match)
        v.addStretch(1)
        self.lib_scroll.setWidget(body)
        outer.addWidget(self.lib_scroll, 1)
        self.pages.addWidget(self.library)

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _set_chip(self, key: str):
        self.cb_status.setCurrentIndex(max(0, self.cb_status.findData("" if key == "all"
                                                                        else key)))
        self._sync_chips()

    def _sync_chips(self):
        cur = self.cb_status.currentData() or "all"
        for k, b in self.chips.items():
            b.setChecked(k == cur)

    def _set_view(self, mode: str):
        self.view_mode = mode
        self._save_prefs()
        self._apply()

    def _sort_menu(self):
        m = QMenu(self)
        grp = QActionGroup(m)
        for i in range(self.cb_sort.count()):
            a = m.addAction(self.cb_sort.itemText(i))
            a.setCheckable(True)
            a.setChecked(i == self.cb_sort.currentIndex())
            a.triggered.connect(lambda _=False, i=i: self.cb_sort.setCurrentIndex(i))
            grp.addAction(a)
        m.exec(self.b_sort.mapToGlobal(self.b_sort.rect().bottomLeft()))

    def _filters_menu(self):
        m = QMenu(self)
        devs = sorted({(self._info(n).get("developer") or "").strip()
                       for n in self.game_names(True)} - {""}, key=str.lower)
        dm = m.addMenu("Developer: " + (self.filters.developer or "any"))
        grp = QActionGroup(dm)
        for d in [""] + devs:
            a = dm.addAction(d or "Any developer")
            a.setCheckable(True)
            a.setChecked(d == self.filters.developer)
            a.triggered.connect(lambda _=False, d=d: self._set_filter(developer=d))
            grp.addAction(a)
        dm.setEnabled(bool(devs))
        tm = m.addMenu("Tag or genre: " + (self.cb_tag.currentData() or "any"))
        grp2 = QActionGroup(tm)
        for i in range(self.cb_tag.count()):
            a = tm.addAction(self.cb_tag.itemText(i))
            a.setCheckable(True)
            a.setChecked(i == self.cb_tag.currentIndex())
            a.triggered.connect(lambda _=False, i=i: self.cb_tag.setCurrentIndex(i))
            grp2.addAction(a)
        tm.setEnabled(self.cb_tag.count() > 1)
        m.addSection("Show only")
        for key, text in gl.BADGE_FILTERS:
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(key in self.filters.badges)
            a.toggled.connect(lambda on, k=key: self._set_filter(badge=(k, on)))
        m.addSeparator()
        h = m.addAction("Show hidden games")
        h.setCheckable(True)
        h.setChecked(self.cb_hidden.isChecked())
        h.toggled.connect(self.cb_hidden.setChecked)
        m.addSeparator()
        m.addAction("Clear all filters", self._clear_filters)
        m.exec(self.b_filters.mapToGlobal(self.b_filters.rect().bottomLeft()))

    def _set_filter(self, developer: str | None = None, badge=None):
        if developer is not None:
            self.filters.developer = developer
        if badge is not None:
            k, on = badge
            (self.filters.badges.add if on else self.filters.badges.discard)(k)
        self._apply(save=True)

    def _clear_filters(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filters.developer, self.filters.badges = "", set()
        for cb in (self.cb_status, self.cb_tag):
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self.cb_hidden.blockSignals(True)
        self.cb_hidden.setChecked(False)
        self.cb_hidden.blockSignals(False)
        self._apply(save=True)

    # ---------------------------------------------------------- data
    def game_names(self, include_hidden: bool = False) -> list[str]:
        names = set(self.cfg.settings.games) | set(self.log.games)
        if not include_hidden:
            names = {n for n in names if not self.log.game(n).get("hidden")}
        return list(names)

    def _info(self, g: str) -> dict:
        return self.cfg.settings.games.get(g) or {}

    def _last_played(self, g: str) -> float:
        return gl.last_played(self._info(g), self.log.sessions(g))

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

    def all_tags(self) -> list[str]:
        tags = {t for g in self.cfg.settings.games.values()
                for t in (g.get("tags") or []) + (g.get("genres") or [])}
        return sorted(tags, key=str.lower)

    def _refresh_tag_box(self):
        cur = self.cb_tag.currentData() or (self.cfg.settings.games_view_prefs or {}).get("tag", "")
        self.cb_tag.blockSignals(True)
        self.cb_tag.clear()
        self.cb_tag.addItem("Any tag or genre", "")
        for t in self.all_tags():
            self.cb_tag.addItem(f"#{t}", t)
        self.cb_tag.setCurrentIndex(max(0, self.cb_tag.findData(cur)))
        self.cb_tag.blockSignals(False)

    def _facts(self, g: str) -> dict:
        """What a card and the filters need about a game (one look at its records)."""
        info = self._info(g)
        ss = self.log.sessions(g)
        missing = self.missing(g)
        badges = gl.badges(info, ss, missing=missing, live=g == (self.live_provider() or ""))
        script = int(self.log.game(g).get("script_lines") or 0)
        pct = read_percent(self.log.seen_count(g), script) if script else None
        secs = sum(s.seconds for s in ss)
        dev = info.get("developer") or ""
        played = gl.played(ss)
        if missing:
            meta = (dev + " · " if dev else "") + "Folder missing"
        elif not played:
            meta = (dev + " · " if dev else "") + "Not started"
        else:
            meta = (dev + " · " if dev else "") + fmt_duration(secs, short=True)
        return {"info": info, "sessions": ss, "missing": missing, "badges": badges,
                "badge": badges[0] if badges else None, "progress": (pct / 100) if pct else None,
                "pct": pct, "secs": secs, "dev": dev, "meta": meta, "played": played,
                "kind": gl.primary_action(ss, missing), "last": gl.last_played(info, ss),
                "added": gl.added_at(info, ss), "hidden": bool(self.log.game(g).get("hidden"))}

    # ---------------------------------------------------------- build + filter
    def refresh(self):
        """Rebuild the library (and the open game's page) from the records."""
        self._refresh_tag_box()
        self._sync_chips()
        every = self.game_names(True)
        self._fx = {n: self._facts(n) for n in every}
        for n in list(self._cards):
            if n not in self._fx:
                self._cards.pop(n).deleteLater()
                row = self._rows.pop(n, None)
                if row is not None:
                    row.deleteLater()
        for n, fx in self._fx.items():
            card = self._cards.get(n)
            if card is None:
                card = self._cards[n] = PosterCard(n)
                card.opened.connect(self.select_game)
                card.action.connect(self._card_action)
                card.menu.connect(self._more_menu)
                row = self._rows[n] = GameRow(n)
                row.opened.connect(self.select_game)
                row.action.connect(self._card_action)
                row.menu.connect(self._more_menu)
            poster = covers.cached_poster(self._base, n)
            path = str(poster) if poster else None
            card.set_data(path, fx["badge"], fx["meta"], fx["missing"], fx["progress"],
                          fx["kind"])
            ver = gl.version(fx["info"])
            st = STATUS_LABEL.get(fx["info"].get("status", "playing"), "Playing")
            self._rows[n].set_data(path, fx["badge"], {
                "dev": fx["dev"], "status": st,
                "version": ver or "–",
                "time": fmt_duration(fx["secs"], short=True) if fx["played"] else "–",
                "last": _when(fx["last"]) if fx["last"] else "Never",
                "sub": fx["meta"]}, fx["missing"], fx["kind"])
            if poster is None or covers.cached_backdrop(self._base, n) is None:
                self._make_cover(n)
        total = sum(fx["secs"] for fx in self._fx.values())
        today = date.today()
        per = self.log.per_day()
        wk_start = (today - timedelta(days=today.weekday())).isoformat()
        wk = sum(v for d, v in per.items() if d >= wk_start)
        n_hidden = sum(1 for fx in self._fx.values() if fx["hidden"])
        shown = len(every) - n_hidden
        self.lbl_totals.setText(" · ".join(x for x in (
            f"{shown} game{'s' if shown != 1 else ''}",
            f"{fmt_duration(total, short=True)} played" if total else "",
            f"{fmt_duration(wk, short=True)} this week" if wk else "",
            f"{n_hidden} hidden" if n_hidden else "") if x))
        self.lbl_totals.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._apply()
        if not self._order:
            if not every:
                self.current = None
                self.pages.setCurrentWidget(self.library)
            elif self.current not in every:
                self.current = None
            if self.current:
                self.show_game(self.current)
            return
        target = self.current if self.current in self._fx else self._order[0]
        self.show_game(target)

    def _apply(self, save: bool = False):
        """Search, filter and sort the cards already built (no rebuild)."""
        if save:
            self._save_prefs()
        fx = getattr(self, "_fx", None)
        if fx is None:
            return
        self._sync_chips()
        q = self.search.text()
        want_s = self.cb_status.currentData() or ""
        self.filters.chip = want_s or "all"
        self.filters.tag = self.cb_tag.currentData() or ""
        self.filters.hidden = self.cb_hidden.isChecked()
        names = [n for n, f in fx.items()
                 if self.filters.keep(f["info"], f["sessions"], {b[0] for b in f["badges"]},
                                      f["hidden"]) and gl.matches(q, n, f["info"])]
        key = self.cb_sort.currentData()
        if key == "az":
            names.sort(key=str.lower)
        elif key == "added":
            names.sort(key=lambda n: (-fx[n]["added"], n.lower()))
        elif key == "playtime":
            names.sort(key=lambda n: (-fx[n]["secs"], n.lower()))
        else:
            names.sort(key=lambda n: (-fx[n]["last"], n.lower()))
        self._order = names
        # chip counts (of the games the other filters leave)
        base = [f for n, f in fx.items() if not f["hidden"] or self.filters.hidden]
        counts = {"all": len(base)}
        for f in base:
            k = gl.chip_of(f["info"], f["sessions"])
            counts[k] = counts.get(k, 0) + 1
        for k, b in self.chips.items():
            n = counts.get(k, 0)
            b.setText(f"{dict(gl.CHIPS)[k]}  {n}")
            b.setVisible(k in ("all", "playing") or n > 0 or self.filters.chip == k)
        self.b_sort.setText(self.cb_sort.currentText())
        extra = self.filters.active()
        self.b_filters.setText(f"More filters · {extra}" if extra else "More filters")
        self.lbl_count.setText(str(len(names)) if len(names) == len(base)
                               else f"{len(names)} of {len(base)}")
        # the cards / rows, in this order
        grid = self.view_mode == "grid"
        self.grid.cards = [self._cards[n] for n in names]
        for n, c in self._cards.items():
            if c.parent() is not self.grid:
                c.setParent(self.grid)
            c.setVisible(grid and n in set(names))
        self.grid.setVisible(grid and bool(names))
        self.grid._relayout()
        while self.rows_lay.count():
            self.rows_lay.takeAt(0)
        for n, r in self._rows.items():
            r.setVisible(False)
        if not grid:
            for n in names:
                self.rows_lay.addWidget(self._rows[n])
                self._rows[n].setVisible(True)
        self.rows_box.setVisible(not grid and bool(names))
        self.empty.setVisible(not fx)
        self.no_match.setVisible(bool(fx) and not names)
        # "Jump back in": the three most recent played games (none filtered away)
        recent = sorted((n for n, f in fx.items() if f["played"] and not f["hidden"]),
                        key=lambda n: -fx[n]["last"])[:3]
        recent = [n for n in recent if not q] if q else recent
        self._fill_jump(recent if not q and self.filters.chip == "all" else [])
        # the selection list (its order = the grid's)
        self.list.blockSignals(True)
        self.list.clear()
        for n in names:
            it = QListWidgetItem(n)
            it.setData(Qt.UserRole, n)
            self.list.addItem(it)
            if n == self.current:
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)

    def _fill_jump(self, names: list[str]):
        while self.jump_row.count():
            it = self.jump_row.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        self._jump = []
        for n in names:
            f = self._fx[n]
            res = f["info"].get("resume") or {}
            who = res.get("who") or ""
            who = "" if who == NARRATOR else who
            c = JumpCard(n)
            banner = covers.cached(self._base, n)
            meta = " · ".join(x for x in (f["dev"], fmt_duration(f["secs"], short=True),
                                          _when(f["last"])) if x)
            c.set_data(str(banner) if banner else None, f["badge"], meta, who,
                       (res.get("text") or "").replace("\n", " "), f["progress"], f["kind"])
            c.opened.connect(self.select_game)
            c.action.connect(self._card_action)
            self._jump.append(c)
            self.jump_row.addWidget(c, 1)
        for _ in range(len(names), 3):
            if names:
                self.jump_row.addStretch(1)
        self.jump_head.setVisible(bool(names))

    def _card_action(self, g: str, kind: str):
        if kind == "locate":
            self.folder_requested.emit(g)
        else:
            self.play_requested.emit(g)

    def set_view(self, mode: str):
        self.seg_view.set_value(mode)
        self._set_view(mode)

    # ---------------------------------------------------------- navigation
    def _picked(self, item, _prev=None):
        if item is not None:
            self.show_game(item.data(Qt.UserRole))

    def select_game(self, g: str):
        """Open the game's page."""
        self.show_game(g)
        self.pages.setCurrentWidget(self.profile)
        self.profile_scroll.verticalScrollBar().setValue(0)

    def back(self):
        was = self.showing_profile()
        self._save_notes()
        self._save_review()
        self.pages.setCurrentWidget(self.library)
        card = self._cards.get(self.current or "")
        if was and card is not None and card.isVisible():
            card.setFocus()                       # back where you were in the grid

    def showing_profile(self) -> bool:
        return self.pages.currentWidget() is self.profile

    def _step(self, d: int):
        if self.current in self._order:
            i = (self._order.index(self.current) + d) % len(self._order)
            self.select_game(self._order[i])

    def mousePressEvent(self, e):
        if e.button() == Qt.BackButton and self.showing_profile():
            self.back()
            return
        super().mousePressEvent(e)

    # ---------------------------------------------------------- covers
    def _make_cover(self, g: str):
        """Make the game's cover, logo, poster and backdrop in the background (once per
        run); a game with no art of its own is looked up on VNDB (Settings -> Data)."""
        info = dict(self._info(g))
        folder = info.get("path") or ""
        if g in self._cover_tried:
            return
        self._cover_tried.add(g)
        online = bool(getattr(self.cfg.settings, "vndb_covers", True))

        exe = info.get("exe") or ""
        live = self.cfg.settings.games.get(g)

        def work():
            if live is not None and folder and not live.get("version_auto") and                     Path(folder).is_dir():
                from ..game_scripts.detect import game_version
                ver = game_version(folder, exe)        # (older games: read it once)
                if ver:
                    live["version_auto"] = ver
                    live.setdefault("versions", [{"v": ver, "exe": exe, "at": time.time()}])
            had = (covers.cached(self._base, g), covers.cached_logo(self._base, g),
                   covers.cached_poster(self._base, g))
            got = covers.make(self._base, g, folder) if folder and Path(folder).is_dir() \
                else None
            if got is None and online and covers.cached(self._base, g) is None:
                got = covers.vndb_auto(self._base, g, info)
            covers.compose_poster(self._base, g)
            covers.make_backdrop(self._base, g)
            now = (covers.cached(self._base, g), covers.cached_logo(self._base, g),
                   covers.cached_poster(self._base, g))
            if now != had or got is not None:
                try:
                    self.cover_ready.emit(g)
                except RuntimeError:              # the page closed meanwhile
                    pass
        threading.Thread(target=work, name="cover", daemon=True).start()

    def _on_cover(self, g: str):
        self.cfg.save_soon()                      # (a version read by the worker)
        if getattr(self, "_fx", None) is not None and g in self._fx:
            self._fx[g] = self._facts(g)
            ver = gl.version(self._fx[g]["info"])
            if g in self._rows and ver:
                self._rows[g].cells["version"] = ver
        poster = covers.cached_poster(self._base, g)
        if g in self._cards:
            self._cards[g].set_poster(str(poster) if poster else None)
            self._rows[g].set_poster(str(poster) if poster else None)
        banner = covers.cached(self._base, g)
        for c in self._jump:
            if c.name == g:
                c.set_banner(str(banner) if banner else None)
        if g == self.current:
            back = covers.cached_backdrop(self._base, g) or banner
            self.profile.set_art(g, str(back) if back else None)
            lbl = getattr(self, "lbl_poster", None)
            if lbl is not None:
                try:
                    self._set_poster_label(lbl, g)
                except RuntimeError:
                    pass

    def _set_poster_label(self, lbl: QLabel, g: str):
        poster = covers.cached_poster(self._base, g)
        w, h = lbl.width(), lbl.height()
        pm = _art(str(poster) if poster else None, w, h)
        canvas = QPixmap(w, h)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 12, 12)
        p.setClipPath(path)
        if pm is not None:
            p.drawPixmap(0, 0, pm)
        else:
            p.fillPath(path, _seed_gradient(g, QRectF(0, 0, w, h)))
            f = QFont(theme.HEAD)
            f.setPixelSize(20)
            f.setWeight(QFont.Bold)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 225))
            p.drawText(QRectF(10, 10, w - 20, h - 20), Qt.AlignCenter | Qt.TextWordWrap,
                       g.upper())
        p.end()
        lbl.setPixmap(canvas)

    # ---------------------------------------------------------- profile page
    def _build_profile(self):
        self.profile = ProfileBackdrop()
        v = QVBoxLayout(self.profile)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(28, 12, 28, 4)
        top.setSpacing(8)
        b_back = button("Games", "chevron-left", "", tip="Back to the library (Esc)",
                        slot=self.back)
        b_back.setObjectName("glassBtn")
        top.addWidget(b_back)
        top.addStretch(1)
        self.lbl_pos = label("", "footnote")
        top.addWidget(self.lbl_pos)
        for icon, tip, d in (("chevron-left", "Previous game", -1),
                             ("chevron-right", "Next game", 1)):
            b = icon_button(icon, tip, lambda d=d: self._step(d), size=15)
            b.setObjectName("glassIcon")
            top.addWidget(b)
        v.addLayout(top)
        self.profile_scroll = QScrollArea()
        self.profile_scroll.setObjectName("glassScroll")
        self.profile_scroll.setWidgetResizable(True)
        self.profile_scroll.setFrameShape(QFrame.NoFrame)
        self.profile_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.profile_scroll.viewport().setAutoFillBackground(False)
        v.addWidget(self.profile_scroll, 1)
        self.scroll = self.profile_scroll            # (the page's body: tests, menus)
        self.pages.addWidget(self.profile)

    def show_game(self, g: str):
        """Build the game's page: the hero (badges, title, facts, actions) and the seven
        tabs. Every number comes from the records; one that isn't known says so."""
        self._save_notes()
        self._save_review()
        self.current = g
        info = self._info(g)
        rec = self.log.records(g)
        chars = {n: r for n, r in self.cfg.settings.voices.get(g, {}).items() if n != NARRATOR}
        if covers.cached(self._base, g) is None or not covers.logo_checked(self._base, g) \
                or covers.cached_poster(self._base, g) is None:
            self._make_cover(g)
        back = covers.cached_backdrop(self._base, g) or covers.cached(self._base, g)
        self.profile.set_art(g, str(back) if back else None)
        fx = self._facts(g)
        if g in self._order:
            self.lbl_pos.setText(f"{self._order.index(g) + 1} of {len(self._order)}")
        else:
            self.lbl_pos.setText("")

        body = QWidget()
        body.setObjectName("profileBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(28, 6, 28, 28)
        v.setSpacing(14)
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
        v.addWidget(self._hero(g, info, fx, rec))

        self.tab_buttons: dict[str, QPushButton] = {}
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        ms_list = self._milestones(g, rec, chars)
        counts = {"cast": str(len([c for c in chars.values() if not c.get("unmet")])),
                  "sessions": str(rec["sessions"]),
                  "milestones": f"{sum(m.earned for m in ms_list)}/{len(ms_list)}"}
        self.tab_stack = QStackedWidget()
        self.tab_stack.setObjectName("transparent")
        builders = {"overview": lambda: self._tab_overview(g, info, fx, rec, chars),
                    "stats": lambda: self._tab_stats(g, rec),
                    "cast": lambda: self._tab_cast(g, chars),
                    "reading": lambda: self._tab_reading(g, rec),
                    "sessions": lambda: self._tab_sessions(g),
                    "milestones": lambda: self._tab_milestones(ms_list),
                    "notes": lambda: self._tab_notes(g, chars)}
        for key, text in PROFILE_TABS:
            b = QPushButton(text + (f"  {counts[key]}" if key in counts else ""))
            b.setObjectName("glassTab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setAccessibleName(text)
            b.clicked.connect(lambda _=False, k=key: self.show_tab(k))
            self.tab_buttons[key] = b
            tabs.addWidget(b)
            page = builders[key]()
            if isinstance(page.layout(), QVBoxLayout):
                page.layout().addStretch(1)           # content at the top of the tab
            page.setObjectName("transparent")
            page.setProperty("tab", key)
            self.tab_stack.addWidget(page)
        tabs.addStretch(1)
        v.addLayout(tabs)
        v.addWidget(self.tab_stack)
        v.addStretch(1)
        self.profile_scroll.setWidget(body)
        self.show_tab(self._tab)

    def show_tab(self, key: str):
        self._tab = key
        keys = [k for k, _t in PROFILE_TABS]
        self.tab_stack.setCurrentIndex(keys.index(key))
        for k, b in self.tab_buttons.items():
            b.setChecked(k == key)
        # the stack is as tall as the shown tab (not the tallest)
        for i in range(self.tab_stack.count()):
            w = self.tab_stack.widget(i)
            w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if i == keys.index(key)
                            else QSizePolicy.Ignored)
        self.tab_stack.adjustSize()

    # ---- hero
    def _hero(self, g: str, info: dict, fx: dict, rec: dict) -> QWidget:
        hero = QWidget()
        hero.setObjectName("transparent")
        h = QHBoxLayout(hero)
        h.setContentsMargins(0, 70, 0, 6)
        h.setSpacing(22)
        col = QVBoxLayout()
        col.setSpacing(8)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        for key, text in fx["badges"]:
            b = label(text, "heroBadge")
            b.setProperty("tone", key)
            brow.addWidget(b)
        engine = ENGINE_LABEL.get(info.get("engine", ""), "")
        hook_on = info.get("engine") == "renpy" and info.get("path") and \
            Path(info["path"]).is_dir() and renpy_hook.installed(info["path"])
        if engine:
            b = label(f"{engine} · hook on" if hook_on else engine, "heroBadge")
            brow.addWidget(b)
        brow.addStretch(1)
        col.addLayout(brow)
        title = ElidedLabel(g, "profileTitle")
        title.setMinimumWidth(200)
        col.addWidget(title)
        genres = ", ".join((info.get("genres") or [])[:3])
        meta = " · ".join(x for x in (info.get("developer") or "", genres,
                                      info.get("released") or "",
                                      f"{fmt_duration(rec['total'], short=True)} played"
                                      if rec["total"] else "",
                                      f"version {gl.version(info)}" if gl.version(info) else "")
                          if x)
        col.addWidget(ElidedLabel(meta or "Add the developer, genres and more with Edit",
                                  "profileMeta"))
        h.addLayout(col, 1)
        act = QHBoxLayout()
        act.setSpacing(8)
        kind = fx["kind"]
        if kind == "locate":
            main = button("Locate", "download", "primary", tip="The game's folder is gone: "
                          "point to the new version", slot=lambda: self.folder_requested.emit(g))
        else:
            main = button("Resume" if kind == "resume" else "Play",
                          ACTION_ICON[kind], "primary",
                          tip="Start the game and read it aloud",
                          slot=lambda: self.play_requested.emit(g))
        main.setObjectName("primaryBig")
        act.addWidget(main)
        ro = button("Read only", "book-open", "", tip="Read it aloud without starting the "
                    "game (it's already open)", slot=lambda: self.continue_requested.emit(g))
        ro.setObjectName("glassBtn")
        act.addWidget(ro)
        ed = button("Edit", "pencil", "", tip="Title, developer, version, description, "
                    "cover and banner", slot=lambda: self.edit_game(g))
        ed.setObjectName("glassBtn")
        act.addWidget(ed)
        more = icon_button("ellipsis", "More: cover, folder, hook, rename, merge, export, "
                           "hide, remove")
        more.setObjectName("glassIcon")
        more.setFixedSize(40, 40)
        more.clicked.connect(lambda: self._more_menu(g, more))
        act.addWidget(more)
        h.addLayout(act)
        h.setAlignment(act, Qt.AlignBottom)
        return hero

    # ---- overview
    def _tab_overview(self, g, info, fx, rec, chars) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 4, 0, 0)
        h.setSpacing(14)
        pc = QVBoxLayout()
        pc.setSpacing(8)
        self.lbl_poster = QLabel()
        self.lbl_poster.setFixedSize(170, 255)
        self.lbl_poster.setAccessibleName(f"{g} cover")
        self._set_poster_label(self.lbl_poster, g)
        pc.addWidget(self.lbl_poster)
        bc = button("Change cover", "image", "", slot=lambda: self.edit_game(g))
        bc.setObjectName("glassBtn")
        pc.addWidget(bc)
        pc.addStretch(1)
        h.addLayout(pc)

        mid = QVBoxLayout()
        mid.setSpacing(14)
        desc = (info.get("description") or "").strip()
        about = QWidget()
        about.setObjectName("transparent")
        av = QVBoxLayout(about)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(10)
        if desc:
            d = label(desc, "soft", wrap=True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            av.addWidget(d)
        else:
            av.addWidget(label("No description yet. VNDB can fill in the description, "
                               "developer and release year (only the game's name is sent), "
                               "or write them yourself.", "footnote", wrap=True))
            er = QHBoxLayout()
            er.setSpacing(8)
            er.addWidget(button("Fill from VNDB", "globe", "", slot=lambda: self.edit_game(
                g, vndb=True)))
            er.addWidget(button("Edit details", "pencil", "link",
                                slot=lambda: self.edit_game(g)))
            er.addStretch(1)
            av.addLayout(er)
        facts = QGridLayout()
        facts.setHorizontalSpacing(16)
        facts.setVerticalSpacing(2)
        self.cb_game_status = QComboBox()
        self.cb_game_status.setObjectName("dropChip")
        for k, t in STATUSES:
            self.cb_game_status.addItem(t, k)
        self.cb_game_status.setAccessibleName("Status")
        self.cb_game_status.setCurrentIndex(
            max(0, self.cb_game_status.findData(info.get("status", "playing"))))
        self.cb_game_status.currentIndexChanged.connect(
            lambda _i: self.set_status(g, self.cb_game_status.currentData()))
        for i, (k, val) in enumerate((("Developer", info.get("developer") or "Not set"),
                                      ("Released", info.get("released") or "Not set"),
                                      ("Status", None),
                                      ("Version", gl.version(info) or "Not known"))):
            facts.addWidget(label(k, "footnote"), 0, i)
            if val is None:
                facts.addWidget(self.cb_game_status, 1, i, Qt.AlignLeft)
            else:
                facts.addWidget(ElidedLabel(val, "strong"), 1, i)
        av.addLayout(facts)
        trow = QHBoxLayout()
        trow.setSpacing(6)
        for t in (info.get("genres") or []) + (info.get("tags") or []):
            trow.addWidget(label(f"#{t}" if t in (info.get("tags") or []) else t, "pill"))
        trow.addWidget(button("Add tags" if not info.get("tags") else "Edit tags", "", "link",
                              slot=lambda: self._ask_tags(g)))
        trow.addStretch(1)
        from PySide6.QtWidgets import QLineEdit
        self.ed_tags = QLineEdit(", ".join(info.get("tags") or []))   # (the value)
        self.ed_tags.hide()
        self.ed_tags.editingFinished.connect(lambda: self.set_tags(g, self.ed_tags.text()))
        av.addLayout(trow)
        src = "from VNDB · " if info.get("vndb_id") else ""
        edit = button(f"{src}Edit", "", "link", slot=lambda: self.edit_game(g))
        mid.addWidget(_glass("About", about, extra=edit))
        # where you left off
        total_script = int(self.log.game(g).get("script_lines") or 0)
        seen = self.log.seen_count(g)
        if read_percent(seen, total_script) is None:
            total_script = 0
        speed = lines_per_hour(rec["lines"], rec["total"])
        res = info.get("resume") or {}
        left = QWidget()
        left.setObjectName("transparent")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        if res.get("text"):
            who = res.get("who") or ""
            line = label(("" if who in ("", NARRATOR) else f"<b>{_esc(who)}</b> ") +
                         f"“{_esc(res['text'])}”", "soft", wrap=True)
            line.setTextFormat(Qt.RichText)
            lv.addWidget(line)
        bits = []
        if fx["last"]:
            bits.append(f"Left off {_when(fx['last'])}")
        if total_script and speed:
            hours = max(0.0, (total_script - seen) / speed)
            bits.append(f"≈ {hours:.0f} h left at your pace" if hours >= 1 else
                        f"≈ {max(1, int(hours * 60))} m left at your pace")
        if rec.get("first"):
            bits.append(f"first played {_day(rec['first'])}")
        lv.addWidget(ElidedLabel(" · ".join(bits) or "Not played yet", "footnote"))
        if total_script:
            from .components import ValueBar
            lv.addWidget(ValueBar(seen / total_script, 6, "ACCENT"))
        mid.addWidget(_glass("Left off", left))
        # game info
        rows = [("Added", _day(fx["added"]) if fx["added"] else "Not known"),
                ("Last played", _day(fx["last"]) if fx["last"] else "Never"),
                ("Engine", ENGINE_LABEL.get(info.get("engine", ""), "Not checked yet")),
                ("Text from", SOURCE_LABEL.get(info.get("text_source", "auto"), "Automatic"))]
        gi = QWidget()
        gi.setObjectName("transparent")
        gg = QGridLayout(gi)
        gg.setContentsMargins(0, 0, 0, 0)
        gg.setHorizontalSpacing(12)
        gg.setVerticalSpacing(6)
        for i, (k, val) in enumerate(rows):
            gg.addWidget(label(k, "footnote"), i, 0)
            gg.addWidget(ElidedLabel(val, "strong"), i, 1)
        folder = info.get("path") or ""
        exe = info.get("exe") or ""
        for i, (k, val) in enumerate((("Folder", folder or "Not set"),
                                      ("Executable", exe or "Not set")), start=len(rows)):
            gg.addWidget(label(k, "footnote"), i, 0)
            pl = ElidedLabel(val, "path", Qt.ElideMiddle)
            pl.setToolTip(val)
            gg.addWidget(pl, i, 1)
        if folder:
            fr = QHBoxLayout()
            fr.setSpacing(4)
            fr.addWidget(icon_button("copy", "Copy the folder path",
                                     lambda: QGuiApplication.clipboard().setText(folder),
                                     size=13))
            if Path(folder).is_dir():
                fr.addWidget(icon_button("folder-open", "Open the game folder",
                                         lambda: QDesktopServices.openUrl(
                                             QUrl.fromLocalFile(folder)), size=13))
            gg.addLayout(fr, len(rows), 2)
        gg.setColumnStretch(1, 1)
        rm = QHBoxLayout()
        rm.addWidget(button("Change folder…", "folder-open", "link",
                            slot=lambda: self.folder_requested.emit(g)))
        rm.addStretch(1)
        rb = button("Remove from library", "trash-2", "danger",
                    tip="Removes its play time, notes and cast from VN Reader (the game "
                        "itself isn't touched); asks first",
                    slot=lambda: self.delete_requested.emit(g))
        rm.addWidget(rb)
        mid.addWidget(_glass("Game info", gi))
        mid.itemAt(mid.count() - 1).widget().layout().addLayout(rm)
        mid.addStretch(1)
        h.addLayout(mid, 1)

        side = QVBoxLayout()
        side.setSpacing(14)
        days14 = self.log.last_days(g, 14)
        today_played = bool(days14 and days14[-1][1] > 0)
        streak = current_streak(self.log.per_day(g))
        lines = max(int(info.get("lines", 0)), rec["lines"])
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
        sg = QGridLayout()
        sg.setSpacing(10)
        for i, c in enumerate(cards):
            c.setObjectName("glassCard")
            c.layout().setContentsMargins(12, 10, 12, 10)
            sg.addWidget(c, i // 2, i % 2)
        side.addLayout(sg)
        top = gl.characters(self.cfg.settings.voices.get(g, {}))[:4]
        tw = QWidget()
        tw.setObjectName("transparent")
        tv = QVBoxLayout(tw)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(8)
        for c in top:
            r = QHBoxLayout()
            r.setSpacing(10)
            r.addWidget(_avatar(c["rec"], c["name"], 32))
            nv = QVBoxLayout()
            nv.setSpacing(0)
            nv.addWidget(ElidedLabel(c["name"], "strong"))
            nv.addWidget(ElidedLabel(self.voice_label(g, c["name"]), "footnote"))
            r.addLayout(nv, 1)
            r.addWidget(label(f"{c['lines']:,}", "mono"))
            tv.addLayout(r)
        if not top:
            tv.addWidget(label("Characters appear here as they speak.", "footnote", wrap=True))
        open_cast = button("All characters", "", "link", slot=lambda: self.show_tab("cast"))
        side.addWidget(_glass("Most frequent characters", tw, extra=open_cast))
        side.addStretch(1)
        sw = QWidget()
        sw.setObjectName("transparent")
        sw.setFixedWidth(330)
        sw.setLayout(side)
        h.addWidget(sw)
        return page

    # ---- statistics
    def _tab_stats(self, g, rec) -> QWidget:
        st = gl.stats(self.log, g)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(14)
        dur = lambda s: fmt_duration(s, short=True) if s else "–"      # noqa: E731
        tiles = [
            _tile("Total play time", dur(st["total"]),
                  f"over {st['sessions']} session{'s' if st['sessions'] != 1 else ''}"),
            _tile("Days played", str(st["days_played"]),
                  f"since {_day(st['first'])}" if st["first"] else "not played yet"),
            _tile("Average session", dur(st["average"] or 0),
                  f"longest {dur(st['longest'] or 0)}" if st["longest"] else ""),
            _tile("Current streak", f"{st['streak']} day{'s' if st['streak'] != 1 else ''}",
                  f"best {st['best_streak']} day{'s' if st['best_streak'] != 1 else ''}"),
            _tile("This week", dur(st["week"]),
                  f"{st['week_days']} day{'s' if st['week_days'] != 1 else ''} played"),
        ]
        row = QHBoxLayout()
        row.setSpacing(10)
        for t in tiles:
            row.addWidget(t, 1)
        v.addLayout(row)
        last30 = st["last30"]
        bars = BarStrip([s for _d, s in last30],
                        [f"{datetime.fromisoformat(d).strftime('%a %d %b')}: "
                         f"{fmt_duration(s, short=True) if s else 'not played'}"
                         for d, s in last30],
                        [datetime.fromisoformat(d).strftime("%d %b") for d, _s in last30],
                        height=150, label_every=7)
        r2 = QHBoxLayout()
        r2.setSpacing(14)
        r2.addWidget(_glass("Play time per day · last 30 days", bars,
                            extra=label("from your play log", "footnote")), 3)
        r2.addWidget(self._heat_card(g, rec), 2)
        v.addLayout(r2)
        hours = st["hours"]
        hb = BarStrip([float(x) for x in hours],
                      [f"{h:02d}:00: {n} session{'s' if n != 1 else ''}"
                       for h, n in enumerate(hours)],
                      [f"{h:02d}" if h % 6 == 0 else "" for h in range(24)], height=96,
                      highlight_last=False)
        wd = st["weekdays"]
        names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        wb = BarStrip([float(x) for x in wd],
                      [f"{names[i]}: {n} session{'s' if n != 1 else ''}"
                       for i, n in enumerate(wd)], names, height=96, highlight_last=False)
        r3 = QHBoxLayout()
        r3.setSpacing(14)
        r3.addWidget(_glass("When you start reading · by hour", hb), 3)
        r3.addWidget(_glass("By weekday", wb), 2)
        r3.addWidget(self._records_card(rec), 2)
        v.addLayout(r3)
        return page

    def _heat_card(self, g, rec) -> QWidget:
        """A year of play per day (a month view, the calendar + 10 days of bars, one
        click away)."""
        heat = QFrame()
        heat.setObjectName("glassCard")
        hm = QVBoxLayout(heat)
        hm.setContentsMargins(16, 14, 16, 14)
        hm.setSpacing(10)
        hh = QHBoxLayout()
        hh.setSpacing(8)
        self.lbl_heat = label("PLAY TIME PER DAY · LAST YEAR", "overline")
        hh.addWidget(self.lbl_heat, 1)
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
        recs = QHBoxLayout()
        recs.setSpacing(4)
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
        return heat

    def _records_card(self, rec) -> QWidget:
        best = rec["best_day"]
        voice_h = rec["words"] / WORDS_PER_MIN / 60
        rows = [
            ("Longest session", fmt_duration(rec["longest"], short=True) if rec["sessions"]
             else "–"),
            ("Most played day", f"{datetime.fromisoformat(best[0]).strftime('%d %b %Y')}"
                                if best else "–"),
            ("Words heard", f"{rec['words']:,} (≈ {voice_h:.1f} h)" if rec["words"] else "–"),
            ("Average voice delay", f"{rec['avg_delay']:.2f} s"
             if rec["avg_delay"] is not None else "–"),
        ]
        w = QWidget()
        w.setObjectName("transparent")
        rg = QGridLayout(w)
        rg.setContentsMargins(0, 0, 0, 0)
        rg.setHorizontalSpacing(10)
        rg.setVerticalSpacing(6)
        for i, (k, val) in enumerate(rows):
            rg.addWidget(label(k, "footnote"), i, 0)
            vl = ElidedLabel(val, "strong")
            vl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rg.addWidget(vl, i, 1)
        return _glass("Records", w)

    # ---- characters
    def _tab_cast(self, g, chars) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(14)
        cast = gl.characters(self.cfg.settings.voices.get(g, {}))
        spoken = sum(c["lines"] for c in cast) or 1
        if cast:
            podium = QHBoxLayout()
            podium.setSpacing(14)
            for i, c in enumerate(cast[:3]):
                card = QFrame()
                card.setObjectName("glassCard")
                cv = QHBoxLayout(card)
                cv.setContentsMargins(12, 12, 14, 12)
                cv.setSpacing(12)
                cv.addWidget(_avatar(c["rec"], c["name"], 64))
                info = QVBoxLayout()
                info.setSpacing(2)
                info.addWidget(label(f"#{i + 1}", "footnote"))
                info.addWidget(ElidedLabel(c["name"], "tileValue"))
                info.addWidget(label(f"{c['lines']:,} lines · {100 * c['lines'] / spoken:.0f}% "
                                     "of the spoken lines", "footnote"))
                vb = button(self.voice_label(g, c["name"]), "mic", "link",
                            tip="Hear a sample line",
                            slot=lambda n=c["name"]: self.preview_requested.emit(g, n))
                info.addWidget(vb, 0, Qt.AlignLeft)
                cv.addLayout(info, 1)
                podium.addWidget(card, 1)
            for _ in range(len(cast[:3]), 3):
                podium.addStretch(1)
            v.addLayout(podium)
        self.cast = CastSection(self.cfg, chars, lambda n: self.voice_label(g, n),
                                self._cast_state, portrait=_portrait)
        self.cast.open_character.connect(lambda n: self.character_requested.emit(g, n))
        self.cast.play.connect(lambda n: self.preview_requested.emit(g, n))
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(_glass("", self.cast), 3, Qt.AlignTop)
        top10 = [c for c in cast if c["lines"]][:10]
        if top10:
            row.addWidget(_glass("Lines per character (top 10)",
                                 TopBars([(c["name"], c["lines"], theme.char_colour(c["rec"]))
                                          for c in top10])), 2, Qt.AlignTop)
        v.addLayout(row)
        return page

    # ---- reading
    def _tab_reading(self, g, rec) -> QWidget:
        rd = gl.reading(self.cfg.settings.voices.get(g, {}), self.log, g)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(14)
        voice_h = rd["words"] / WORDS_PER_MIN / 60
        tiles = [
            _tile("Lines read", f"{rd['lines']:,}", "in your sessions"),
            _tile("Words heard", f"{rd['words']:,}",
                  f"≈ {voice_h:.1f} h of voices" if rd["words"] else "none yet"),
            _tile("Story lines seen", f"{rd['seen']:,}" if rd["script"] else
                  (f"{rd['seen']:,}" if rd["seen"] else "–"),
                  f"of {rd['script']:,} in the script" if rd["script"]
                  else "script size unknown"),
            _tile("Reading pace", f"{rd['pace']:,.0f} lines/h" if rd["pace"] else "–",
                  (f"≈ {rd['left_hours']:.0f} h left at this pace" if rd["left_hours"]
                   else "") if rd["pace"] else "needs 5 minutes of reading"),
        ]
        row = QHBoxLayout()
        row.setSpacing(10)
        for t in tiles:
            row.addWidget(t, 1)
        v.addLayout(row)
        r2 = QHBoxLayout()
        r2.setSpacing(14)
        mix = QWidget()
        mix.setObjectName("transparent")
        mv = QVBoxLayout(mix)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(12)
        total = rd["dialogue"] + rd["narration"]
        if total:
            nar = QColor(theme.ACCENT_TEXT) if theme.MODE == "light" else QColor("#F9A8D4")
            ring = SplitRing([(rd["dialogue"], theme.ACCENT), (rd["narration"], nar.name())],
                             f"{total:,}", "lines counted")
            ring.setAccessibleName(f"Dialogue {rd['dialogue']:,} lines, narration "
                                   f"{rd['narration']:,} lines")
            rr = QHBoxLayout()
            rr.setSpacing(16)
            rr.addWidget(ring)
            leg = QVBoxLayout()
            leg.setSpacing(8)
            for text, n, c in (("Dialogue", rd["dialogue"], theme.ACCENT),
                               ("Narration", rd["narration"], nar.name())):
                lb = label(f"<span style='color:{c}'>■</span>  {text}  "
                           f"<b>{n:,}</b> · {100 * n / total:.0f}%", "soft")
                lb.setTextFormat(Qt.RichText)
                leg.addWidget(lb)
            leg.addStretch(1)
            rr.addLayout(leg, 1)
            mv.addLayout(rr)
        else:
            mv.addWidget(label("No lines counted yet.", "footnote"))
        if sum(rd["sources"].values()):
            mv.addWidget(label("Where the text came from", "footnote"))
            mv.addWidget(SourceBar(rd["sources"]))
        r2.addWidget(_glass("Dialogue and narration", mix), 2, Qt.AlignTop)
        cast = [c for c in rd["cast"] if c["lines"]][:8]
        spoken = rd["dialogue"] or 1
        if cast:
            share = TopBars([(f"{c['name']} · {100 * c['lines'] / spoken:.0f}%", c["lines"],
                              theme.char_colour(c["rec"])) for c in cast])
            r2.addWidget(_glass("Character activity · share of spoken lines", share), 3,
                         Qt.AlignTop)
        v.addLayout(r2)
        story = QWidget()
        story.setObjectName("transparent")
        sv = QHBoxLayout(story)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(14)
        if rd["script"]:
            from .components import ValueBar
            sv.addWidget(ValueBar(rd["progress"], 8, "ACCENT"), 1)
            sv.addWidget(label(f"{rd['seen']:,} of {rd['script']:,} lines · "
                               f"{100 * rd['progress']:.0f}%", "mono"))
        else:
            sv.addWidget(label("How much of the story is read needs the game's script "
                               "(Ren'Py games with a folder set).", "footnote", wrap=True), 1)
        v.addWidget(_glass("Story progress", story))
        return page

    # ---- sessions
    def _tab_sessions(self, g) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(14)
        ss = sorted((s for s in self.log.sessions(g) if s.seconds > 0 or s.lines),
                    key=lambda s: -s.start)                # (as counted everywhere else)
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
                (_item(time.strftime("%a %d %b %Y  %H:%M", time.localtime(s.start)), s.start),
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
        st.setSortingEnabled(True)
        _fit_columns(st, {1: 84, 2: 74, 3: 84, 4: 76, 5: 150})
        _fit(st, 14)
        self.sessions_table = st
        total = sum(s.seconds for s in ss)
        avg = total / len(ss) if ss else 0
        extra = QWidget()
        extra.setObjectName("transparent")
        eh = QHBoxLayout(extra)
        eh.setContentsMargins(0, 0, 0, 0)
        eh.setSpacing(12)
        if ss:
            eh.addWidget(label(f"{fmt_duration(total, short=True)} in total · "
                               f"{fmt_duration(avg, short=True)} on average", "footnote"))
        eh.addWidget(button("Export to CSV…", "", "link", slot=lambda: self._export(g)))
        card = _glass(f"Session history · {len(ss)}", st, extra=extra)
        if not ss:
            card.layout().addWidget(label("No sessions yet: play time counts while VN "
                                          "Reader reads with the game in front.", "footnote",
                                          wrap=True))
        totals: dict[str, int] = {}
        for s in ss:
            for k_, n_ in s.sources.items():
                totals[k_] = totals.get(k_, 0) + n_
        if sum(totals.values()):
            card.layout().addWidget(SourceBar(totals))
            slow = sum(1 for s in ss if s.avg_delay is not None and s.avg_delay >= 2.0)
            if slow:
                card.layout().addWidget(label(f"{slow} slow session{'s' if slow != 1 else ''}"
                                              " (voices took 2 s or more)", "footnote"))
        v.addWidget(card)
        return page

    # ---- milestones
    def _milestones(self, g, rec, chars) -> list:
        seen = self.log.seen_count(g)
        script = int(self.log.game(g).get("script_lines") or 0)
        first = [float(r.get("first_seen") or 0) for r in chars.values()
                 if not r.get("unmet")]
        top = max((int(r.get("lines", 0)) for r in chars.values()), default=0)
        return ms.compute(self.log.sessions(g), self.log.per_day(g), first, seen, script, top)

    def _tab_milestones(self, items) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(12)
        earned = sum(m.earned for m in items)
        hr = QHBoxLayout()
        hr.setSpacing(12)
        hr.addWidget(label(f"{earned} of {len(items)} earned", "libSection"))
        hr.addWidget(label("Worked out from your play log: lines read, hours, days in a "
                           "row, characters met and story read", "footnote"))
        hr.addStretch(1)
        v.addLayout(hr)
        grid = GridFlow(min_w=190, spacing=12)
        for m in items:
            t = QFrame()
            t.setObjectName("mileEarned" if m.earned else "mileLocked")
            tv = QVBoxLayout(t)
            tv.setContentsMargins(14, 14, 14, 14)
            tv.setSpacing(4)
            ic = QLabel()
            ic.setObjectName("mileIcon")
            ic.setProperty("earned", m.earned)
            ic.setFixedSize(34, 34)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(theme.pixmap("trophy" if m.earned else "lock",
                                      "ON_ACCENT" if m.earned else "TEXT_2", 17))
            tv.addWidget(ic)
            tv.addSpacing(6)
            tv.addWidget(label(m.title, "mileTitle"))
            if m.earned:
                tv.addWidget(label(f"Reached {_day(m.when)}" if m.when else "Reached",
                                   "footnote"))
            else:
                tv.addWidget(label(m.detail, "footnote"))
                from .components import ValueBar
                tv.addWidget(ValueBar(m.progress, 5, "ACCENT"))
            t.setAccessibleName(f"{m.title}: {'reached' if m.earned else m.detail}")
            grid.add(t)
        v.addWidget(grid)
        if not items:
            v.addWidget(label("Milestones appear once you've read some of this game.",
                              "footnote"))
        return page

    # ---- notes
    def _tab_notes(self, g, chars) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 4, 0, 0)
        h.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(14)
        mine = self.log.personal(g)
        rv = QWidget()
        rv.setObjectName("transparent")
        rl = QVBoxLayout(rv)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.stars = StarRating(mine["rating"])
        self.stars.changed.connect(lambda n: self._set_personal(g, rating=n))
        rl.addWidget(self.stars)
        self.review = QPlainTextEdit(mine["review"])
        self.review.setObjectName("notesEdit")
        self.review.setPlaceholderText("Your review: what you liked, what you didn't…")
        self.review.setFixedHeight(72)
        self.review.setAccessibleName("Review")
        self.review.textChanged.connect(self._review_timer.start)
        rl.addWidget(self.review)
        left.addWidget(_glass("Your rating and review", rv,
                              extra=label("kept on this computer", "footnote")))
        fav = QWidget()
        fav.setObjectName("transparent")
        fl = FlowLayout(fav, spacing=8)
        for n in mine["favourites"]:
            b = button(n, "heart", "", tip=f"Remove {n} from your favourites",
                       slot=lambda _=False, n=n: self._toggle_fav(g, n))
            b.setObjectName("chipFilter")
            fl.addWidget(b)
        names = [c["name"] for c in gl.characters(self.cfg.settings.voices.get(g, {}))]
        add = button("Add", "plus", "link", tip="Add a favourite character")

        def pick():
            m = QMenu(self)
            for n in names:
                if n not in mine["favourites"]:
                    m.addAction(n, lambda n=n: self._toggle_fav(g, n))
            if m.isEmpty():
                m.addAction("No other characters met yet").setEnabled(False)
            m.exec(add.mapToGlobal(add.rect().bottomLeft()))
        add.clicked.connect(pick)
        fl.addWidget(add)
        left.addWidget(_glass("Favourite characters", fav))
        self.notes = QPlainTextEdit(self.log.game(g).get("notes", ""))
        self.notes.setObjectName("notesEdit")
        self.notes.setPlaceholderText("Your notes for this game, e.g. which route you're on…")
        self.notes.setFixedHeight(110)
        self.notes.textChanged.connect(self._notes_timer.start)
        left.addWidget(_glass("Notes", self.notes))
        left.addWidget(self._goal_card())
        left.addStretch(1)
        h.addLayout(left, 3)
        qv = QWidget()
        qv.setObjectName("transparent")
        ql = QVBoxLayout(qv)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.setSpacing(10)
        marks = [m for m in self.cfg.settings.bookmarks if m.get("game") == g]
        marks.sort(key=lambda m: -float(m.get("t") or 0))
        for m in marks[:8]:
            q = QFrame()
            q.setObjectName("quoteCard")
            qh = QHBoxLayout(q)
            qh.setContentsMargins(12, 10, 12, 10)
            qh.setSpacing(10)
            ic = QLabel()
            ic.setPixmap(theme.pixmap("quote", "TEXT_2", 15))
            ic.setAlignment(Qt.AlignTop)
            qh.addWidget(ic)
            tv = QVBoxLayout()
            tv.setSpacing(4)
            tv.addWidget(label(f"“{m.get('text', '')}”", "soft", wrap=True))
            who = m.get("speaker") or ""
            tv.addWidget(label(" · ".join(x for x in (
                "" if who == NARRATOR else who, _day(float(m.get("t") or 0)),
                m.get("note") or "") if x), "footnote", wrap=True))
            qh.addLayout(tv, 1)
            ql.addWidget(q)
        if not marks:
            ql.addWidget(label("No saved quotes yet. On the Read page, right-click a line "
                               "and choose Bookmark to keep it here.", "footnote", wrap=True))
        ql.addStretch(1)
        more = button("All quotes in History", "", "link",
                      slot=lambda: self.quotes_requested.emit()) if marks else None
        h.addWidget(_glass(f"Saved quotes · {len(marks)}", qv, extra=more), 2, Qt.AlignTop)
        return page

    def _set_personal(self, g: str, **kw):
        self.log.set_personal(g, **kw)
        self.log.save()

    def _toggle_fav(self, g: str, name: str):
        favs = self.log.personal(g)["favourites"]
        favs = [n for n in favs if n != name] if name in favs else favs + [name]
        self._set_personal(g, favourites=favs)
        self.show_game(g)

    def _save_review(self):
        rv = getattr(self, "review", None)
        if self.current and rv is not None:
            try:
                text = rv.toPlainText()
            except RuntimeError:
                return
            if text != self.log.personal(self.current)["review"]:
                self._set_personal(self.current, review=text)

    # ---------------------------------------------------------- edit
    def edit_game(self, g: str, vndb: bool = False):
        from .game_edit import GameEditDialog
        d = GameEditDialog(self, self.cfg, self._base, g, self.voice_label)
        if vndb:
            QTimer.singleShot(0, d.fill_from_vndb)
        from PySide6.QtWidgets import QDialog
        if d.exec() != QDialog.Accepted:
            return
        new = d.new_name()
        name = g
        if new and new != g:
            self.rename_to_requested.emit(g, new)
            if new in self.cfg.settings.games:
                name = new
        if d.folder_wanted:
            self.folder_requested.emit(name)
        self.current = name
        self._cover_tried.discard(name)
        self.refresh()
        if self.showing_profile():
            self.show_game(name)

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

    def _refacts(self, g: str):
        """One game's record changed: its card, the chips and the order follow."""
        if getattr(self, "_fx", None) is not None and g in self._fx:
            self._fx[g] = self._facts(g)
            self._apply()

    def _menu_status(self, g: str, status: str):
        self.set_status(g, status)
        cb = getattr(self, "cb_game_status", None)
        if g == self.current and cb is not None:
            try:
                cb.blockSignals(True)
                cb.setCurrentIndex(max(0, cb.findData(status)))
                cb.blockSignals(False)
            except RuntimeError:
                pass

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
        return _glass("Daily goal", box, extra=pick)

    GOALS = (0, 15, 30, 45, 60, 90, 120, 180)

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
        self._refacts(g)

    def set_tags(self, g: str, text: str):
        tags = list(dict.fromkeys(t.strip().lstrip("#") for t in text.split(",")
                                  if t.strip().lstrip("#")))
        self.cfg.settings.games.setdefault(g, {})["tags"] = tags
        self.cfg.save()
        self._refresh_tag_box()
        self._refacts(g)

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
            a.triggered.connect(lambda _=False, k=k: self._menu_status(g, k))
            grp.addAction(a)
        m.addAction(theme.icon("pencil", "TEXT_2"), "Edit details, cover and banner…",
                    lambda: self.edit_game(g))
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
        if self.exe_path(g):
            m.addAction(theme.icon("play", "TEXT_2"), "Start the game only",
                        lambda: self.launch_requested.emit(g))
        m.addAction(theme.icon("book-open", "TEXT_2"), "Read only (the game is open)",
                    lambda: self.continue_requested.emit(g))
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
        m.addAction(theme.icon("trash-2", "DANGER"), "Remove from library…",
                    lambda: self.delete_requested.emit(g))
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    # ---------------------------------------------------------- actions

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
