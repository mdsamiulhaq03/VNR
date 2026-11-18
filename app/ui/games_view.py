"""Games tab: every game you've played with VN Reader. A list on the left; the
selected game's page on the right (play time, story progress, characters, sessions,
records, milestones, notes)."""
from __future__ import annotations

import csv
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QFileInfo, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
                               QFileIconProvider, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPlainTextEdit, QProgressBar, QScrollArea, QTableWidget,
                               QTableWidgetItem, QToolTip, QVBoxLayout, QWidget)

from ..config import NARRATOR
from ..game_scripts import renpy_hook
from ..game_scripts.detect import ENGINE_LABEL
from ..playtime import PlayLog, fmt_duration, milestone_states, milestones
from . import theme
from .components import (ElidedLabel, EmptyState, FlowLayout, GridFlow, button, icon_button,
                         label, section)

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

    def __init__(self):
        super().__init__()
        self.days: list[tuple[str, float]] = []
        self.setMinimumHeight(130)
        self.setMouseTracking(True)
        self.setAccessibleName("Play time per day, last 14 days")

    def set_days(self, days: list[tuple[str, float]]):
        self.days = days
        self.update()

    def _bar_rects(self):
        n = max(1, len(self.days))
        w, h = self.width(), self.height() - self.LABEL_H - 4
        gap = 8 if w / n > 30 else 4
        bw = max(4.0, (w - gap * (n - 1)) / n)
        top = max((s for _, s in self.days), default=0) or 1
        for i, (_d, s) in enumerate(self.days):
            bh = max(3.0, (h - 6) * s / top) if s > 0 else 2.0
            yield i, QRectF(i * (bw + gap), h - bh, bw, bh)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        today = date.today().isoformat()
        f = QFont(theme.SANS)
        f.setPixelSize(theme.FS_XS)
        p.setFont(f)
        rects = list(self._bar_rects())
        narrow = rects and rects[0][1].width() < 22
        for i, r in rects:
            d, s = self.days[i]
            is_today = d == today
            p.setPen(Qt.NoPen)
            col = QColor(theme.ACCENT if is_today else theme.TEXT_3)
            if s <= 0:
                col = QColor(theme.BORDER_HOVER)       # a thin baseline: not played
            p.setBrush(col)
            p.drawRoundedRect(r, 3, 3)
            if narrow and i % 2 and not is_today:
                continue                               # every other label when tight
            day = datetime.fromisoformat(d)
            text = "Today" if is_today and not narrow else str(day.day)
            p.setPen(QColor(theme.ACCENT if is_today else theme.TEXT_2))
            p.drawText(QRectF(r.left() - 8, self.height() - self.LABEL_H, r.width() + 16,
                              self.LABEL_H), Qt.AlignHCenter | Qt.AlignBottom, text)

    def mouseMoveEvent(self, e):
        for i, r in self._bar_rects():
            if r.left() <= e.position().x() <= r.right():
                d, s = self.days[i]
                QToolTip.showText(e.globalPosition().toPoint(),
                                  f"{datetime.fromisoformat(d).strftime('%a %d %b')}: "
                                  f"{fmt_duration(s, short=False) if s else 'not played'}", self)
                return
        QToolTip.hideText()


def _tile(value: str, caption: str, progress: float | None = None) -> QWidget:
    w = QFrame()
    w.setObjectName("card")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(4)
    cap = label(caption[:1].upper() + caption[1:], "footnote", wrap=True)
    lay.addWidget(cap)
    lay.addWidget(label(value, "stat"))
    if progress is not None:
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(max(0.0, min(1.0, progress)) * 1000))
        bar.setTextVisible(False)
        bar.setAccessibleName(f"Story progress {value}")
        lay.addWidget(bar)
    return w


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


class _GameRow(QWidget):
    """A game in the list: its cover, name, play time and when it was last played."""

    def __init__(self, icon, name: str, sub: str, hidden: bool):
        super().__init__()
        self.setObjectName("transparent")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(12)
        cover = QLabel()
        cover.setPixmap(icon.pixmap(QSize(48, 48)))
        cover.setFixedSize(48, 48)
        lay.addWidget(cover)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(ElidedLabel(name + ("  (hidden)" if hidden else ""), "strong"))
        col.addWidget(ElidedLabel(sub, "footnote"))
        lay.addLayout(col, 1)


# --------------------------------------------------------------------- view
class GamesView(QWidget):
    continue_requested = Signal(str)          # switch to this game and start reading
    folder_requested = Signal(str)            # open the game-folder dialog
    hook_requested = Signal(str)              # install / remove the hook
    character_requested = Signal(str, str)    # game, character: show in Cast
    delete_requested = Signal(str)            # delete this game (asks first)
    play_requested = Signal(str)              # start the game's .exe
    rename_requested = Signal(str)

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
        self.list = QListWidget()
        self.list.setObjectName("gameList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._picked)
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
    def refresh(self):
        keep = self.current
        names = self.game_names(self.cb_hidden.isChecked())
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
        for n in names:
            last = self._last_played(n)
            hidden = self.log.game(n).get("hidden")
            sub = (f"{fmt_duration(self.log.total_seconds(n), short=True)}  ·  "
                   f"{_day(last) if last else 'not played yet'}")
            it = QListWidgetItem()
            it.setData(Qt.UserRole, n)
            it.setSizeHint(QSize(0, 64))
            it.setToolTip(n)
            self.list.addItem(it)
            self.list.setItemWidget(it, _GameRow(self._icon(n), n, sub, bool(hidden)))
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
            self.show_game(item.data(Qt.UserRole))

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
        tiles = GridFlow(160, 10, fit=True)
        tiles.add(_tile(fmt_duration(rec["total"], short=True), "play time"))
        tiles.add(_tile(str(rec["sessions"]), "sessions"))
        tiles.add(_tile(f"{lines:,}", "lines read"))
        tiles.add(_tile(f"{100 * seen / total_script:.0f}%" if total_script else "–",
                        f"story ({seen:,} / {total_script:,} lines)" if total_script
                        else "story progress (needs the script)",
                        seen / total_script if total_script else None))
        v.addWidget(tiles)

        # chart
        v.addWidget(section("Play time, last 14 days"))
        bars = DayBars()
        bars.set_days(self.log.last_days(g, 14))
        v.addWidget(bars)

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

    def _more_menu(self, g: str, anchor):
        info = self._info(g)
        m = QMenu(self)
        m.addAction(theme.icon("folder-open", "TEXT_2"), "Game folder…",
                    lambda: self.folder_requested.emit(g))
        if info.get("engine") == "renpy" and info.get("path"):
            on = renpy_hook.installed(info["path"])
            m.addAction(theme.icon("x" if on else "zap", "TEXT_2"),
                        "Remove game hook" if on else "Install game hook (exact text, no OCR)",
                        lambda: self.hook_requested.emit(g))
        if info.get("path"):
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
