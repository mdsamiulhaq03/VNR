"""History page: every line read this session, like the Read page's transcript, grouped
under a heading per reading session (the heading of the lines at the top stays pinned).

Click selects a line (Shift / Ctrl-click: several), double-click hears it again. Play
all plays the selected (or shown) lines one after another. Search and a character
filter narrow the list; Copy and Export take the selected (or shown) lines.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QLabel,
                               QListWidget, QListWidgetItem, QStackedWidget, QVBoxLayout,
                               QWidget)

from ..config import NARRATOR
from . import theme
from .components import EmptyState, SearchField, button, confirm_destructive, icon_button
from .dashboard import _COLOUR, _HEADER, _MOOD, _SPEAKER, _TIME, _LineDelegate, line_menu

MAX_ENTRIES = 2000
SESSION_GAP = 10 * 60          # a new session heading after this long without a line


class HistoryView(QWidget):
    _headers = 0                    # session headings in the list
    replay_requested = Signal(str, str)      # speaker, text
    line_action = Signal(str, str, str)      # quick action (see dashboard.LINE_ACTIONS)
    quote_note = Signal(int, str)            # Quotes: bookmark index, its new note
    quote_delete = Signal(int)               # Quotes: remove that bookmark

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 12)
        self.stack = QStackedWidget()
        self.list = QListWidget()
        self.list.setObjectName("transcriptList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(False)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setLayoutMode(QListWidget.Batched)     # thousands of rows stay smooth
        self.list.setBatchSize(200)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)   # Shift / Ctrl
        self.list.setMouseTracking(True)
        self.list.font_px = theme.FS_BASE
        self.list.setItemDelegate(_LineDelegate(self.list))
        self.list.itemDoubleClicked.connect(self._replay_item)
        self.table = self.list                     # (older callers)
        self.empty = EmptyState("history", "Nothing read yet",
                                "Every line you hear this session is listed here. "
                                "Double-click one to hear it again.")
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.list)
        # Quotes: the bookmarked lines (⭐ on a line), with notes.
        self.quotes = QListWidget()
        self.quotes.setObjectName("transcriptList")
        self.quotes.setFrameShape(QFrame.NoFrame)
        self.quotes.setWordWrap(True)
        self.quotes.setAccessibleName("Quotes")
        self.quotes.itemDoubleClicked.connect(self._quote_replay)
        self.quotes.setContextMenuPolicy(Qt.CustomContextMenu)
        self.quotes.customContextMenuRequested.connect(self._quote_menu)
        self.quotes_empty = EmptyState("sparkles", "No quotes yet",
                                       "Right-click a line (or press the Menu key) and "
                                       "choose Bookmark ⭐ to keep it here.")
        self.stack.addWidget(self.quotes)
        self.stack.addWidget(self.quotes_empty)
        self._bookmarks: list[dict] = []
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._line_menu)
        lay.addWidget(self.stack)
        self.sticky = QLabel(self.list.viewport())
        self.sticky.setObjectName("stickyHead")
        self.sticky.hide()
        self.list.verticalScrollBar().valueChanged.connect(lambda _v: self._update_sticky())
        self._last_t = 0.0
        self._new_session = True
        self._play_queue: list[tuple[str, str]] = []

    def install_toolbar(self, header):
        self.search = SearchField("Search lines")
        self.search.setFixedWidth(200)
        self.search.textChanged.connect(lambda _t: self._apply_filter())
        self.who = QComboBox()
        self.who.addItem("Everyone", "")
        self.who.setAccessibleName("Show lines of")
        self.who.setToolTip("Show only one character's lines")
        self.who.currentIndexChanged.connect(lambda _i: self._apply_filter())
        header.add(button("Play all", "play", "primary",
                          "Hear the selected lines (or every line shown) one after another",
                          slot=self.play_all),
                   self.search, self.who,
                   icon_button("copy", "Copy the selected lines (or every line shown)",
                               self._copy),
                   icon_button("file-down", "Export the lines shown to a text file…",
                               self._export),
                   icon_button("eraser", "Clear the history", self._clear, danger=True))
        self.bt_quotes = button("Quotes", "sparkles", tip="Bookmarked lines, with notes",
                                checkable=True)
        self.bt_quotes.toggled.connect(self.show_quotes)
        header.add(self.bt_quotes)

    # ---- quotes
    def set_bookmarks(self, marks: list[dict]):
        self._bookmarks = marks
        self.quotes.clear()
        for i, b in enumerate(marks):
            sp = b.get("speaker", "")
            who = "" if sp == NARRATOR else f"{sp}: "
            stamp = time.strftime("%d %b %H:%M", time.localtime(b.get("t") or 0))
            note = b.get("note", "")
            text = f"⭐ {who}{b.get('text', '')}\n    {b.get('game', '')} · {stamp}"
            if note:
                text += f"\n    Note: {note}"
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, i)
            it.setToolTip("Double-click to hear it · right-click to add a note or remove it")
            self.quotes.addItem(it)
        if self.bt_quotes.isChecked() if hasattr(self, "bt_quotes") else False:
            self.show_quotes(True)

    def show_quotes(self, on: bool):
        if on:
            self.stack.setCurrentWidget(self.quotes if self.quotes.count()
                                        else self.quotes_empty)
        else:
            self.stack.setCurrentWidget(self.list if self.list.count() else self.empty)

    def _quote_replay(self, it):
        b = self._bookmarks[it.data(Qt.UserRole)]
        self.replay_requested.emit(b.get("speaker", NARRATOR), b.get("text", ""))

    def _quote_menu(self, pos):
        it = self.quotes.itemAt(pos)
        if it is None:
            return
        from PySide6.QtWidgets import QInputDialog, QMenu
        i = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("Hear it again", lambda: self._quote_replay(it))

        def note():
            text, ok = QInputDialog.getText(self, "Note", "A note for this quote:",
                                            text=self._bookmarks[i].get("note", ""))
            if ok:
                self.quote_note.emit(i, text.strip())
        m.addAction("Edit note…", note)
        m.addAction("Remove", lambda: self.quote_delete.emit(i))
        m.exec(self.quotes.viewport().mapToGlobal(pos))

    def _line_menu(self, pos):
        it = self.list.itemAt(pos)
        d = it.data(_SPEAKER) if it is not None else None
        if d:
            line_menu(self, self.list.viewport().mapToGlobal(pos), d[0], d[1],
                      self.line_action.emit)

    def rename_speaker(self, text: str, old: str, new: str) -> None:
        for i in range(self.list.count() - 1, -1, -1):
            it = self.list.item(i)
            if it.data(_SPEAKER) == (old, text):
                it.setData(_SPEAKER, (new, text))
                break

    # ---- adding
    def new_session(self):
        """Reading started: the next line opens a new session heading."""
        self._new_session = True

    def add(self, speaker: str, text: str, mood: str = "", colour: str = "") -> None:
        now = time.time()
        if self._new_session or now - self._last_t > SESSION_GAP:
            self._add_header(now)
            self._new_session = False
        self._last_t = now
        sb = self.list.verticalScrollBar()
        at_bottom = self._scroll_due or sb.value() >= sb.maximum() - 4
        it = QListWidgetItem()
        it.setData(_SPEAKER, (speaker, text))
        it.setData(_COLOUR, colour)
        it.setData(_TIME, now)
        it.setData(_MOOD, mood)
        it.setToolTip(time.strftime("%H:%M:%S", time.localtime(now)) +
                      "  ·  double-click to hear it again")
        self.list.addItem(it)
        # Lines = rows minus headings (counted as they come: no walk over every row).
        while self.list.count() - self._headers > MAX_ENTRIES:
            if self.list.takeItem(0).data(_HEADER):
                self._headers -= 1
            if self.list.count() > 1 and self.list.item(0).data(_HEADER) and \
                    self.list.item(1).data(_HEADER):
                self.list.takeItem(0)              # a heading left with no lines
                self._headers -= 1
        if not (hasattr(self, "bt_quotes") and self.bt_quotes.isChecked()):
            self.stack.setCurrentWidget(self.list)
        if hasattr(self, "who") and self.who.findData(speaker) < 0:
            self.who.addItem("Narrator" if speaker == NARRATOR else speaker, speaker)
        self._apply_filter(it)
        if at_bottom and not self._scroll_due:
            # Once per event-loop pass, not per row: a scroll lays out every row.
            self._scroll_due = True
            QTimer.singleShot(0, self, self._scroll_end)

    _scroll_due = False

    def _scroll_end(self):
        self._scroll_due = False
        self.list.scrollToBottom()

    def _add_header(self, t: float):
        it = QListWidgetItem()
        day = time.strftime("%a %d %b", time.localtime(t)).replace(" 0", " ")
        it.setData(_HEADER, f"{day}, {time.strftime('%H:%M', time.localtime(t))}")
        it.setFlags(Qt.NoItemFlags)
        self.list.addItem(it)
        self._headers += 1

    # ---- reading the list
    def _lines(self) -> list[QListWidgetItem]:
        return [self.list.item(i) for i in range(self.list.count())
                if self.list.item(i).data(_SPEAKER)]

    def count(self) -> int:
        return sum(1 for _ in self._lines())

    def line_items(self) -> list[QListWidgetItem]:
        return self._lines()

    def _text_of(self, it) -> str:
        sp, text = it.data(_SPEAKER)
        stamp = time.strftime("%H:%M:%S", time.localtime(it.data(_TIME) or 0))
        mood = it.data(_MOOD) or ""
        return f"[{stamp}]  " + (text if sp == NARRATOR else f"{sp}: {text}") + \
            (f"  ({mood})" if mood else "")

    def _text(self, i: int) -> str:
        """The i-th line (not counting headings) as text."""
        return self._text_of(self._lines()[i])

    def _chosen(self) -> list[QListWidgetItem]:
        sel = [it for it in self.list.selectedItems() if it.data(_SPEAKER)]
        if sel:
            return sorted(sel, key=self.list.row)
        return [it for it in self._lines() if not it.isHidden()]

    # ---- actions
    def _replay_item(self, it):
        d = it.data(_SPEAKER) if it else None
        if d:
            self.replay_requested.emit(*d)

    def _replay_row(self, r: int):
        lines = self._lines()
        if 0 <= r < len(lines):
            self._replay_item(lines[r])

    def play_all(self):
        self._play_queue = [it.data(_SPEAKER) for it in self._chosen()]
        self.on_line_done()

    def on_line_done(self):
        """A line finished playing: the next one of Play all."""
        if self._play_queue:
            self.replay_requested.emit(*self._play_queue.pop(0))

    def stop_playing(self):
        self._play_queue = []

    def _copy(self):
        QGuiApplication.clipboard().setText("\n".join(self._text_of(it) for it in self._chosen()))

    def rows(self, items=None) -> list[tuple]:
        """[(time, speaker, text, mood)] of the chosen (or given) lines."""
        out = []
        for it in (items if items is not None else self._chosen()):
            sp, text = it.data(_SPEAKER)
            out.append((it.data(_TIME) or 0, sp, text, it.data(_MOOD) or ""))
        return out

    def _export(self):
        from ..export import FORMATS, export
        path, chosen = QFileDialog.getSaveFileName(self, "Export history", "vn_history.txt",
                                                   ";;".join(FORMATS.values()))
        if not path:
            return
        fmt = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if fmt not in FORMATS:
            fmt = next((k for k, v in FORMATS.items() if v == chosen), "txt")
            path += "." + fmt
        with open(path, "w", encoding="utf-8") as f:
            f.write(export(self.rows(), fmt))

    # Set by the window: notify(message, undo) shows a toast with Undo, so Clear
    # doesn't ask first.
    notify = None

    def _clear(self, confirmed: bool = False):
        n = self.count()
        if not n:
            return
        undoable = self.notify is not None
        if not confirmed and not undoable and not confirm_destructive(
                self, "Clear the history?", f"All {n} lines of this session are removed from "
                "the list (nothing else is deleted).", ok="Clear history"):
            return
        saved = [(it.data(_HEADER), it.data(_SPEAKER), it.data(_COLOUR), it.data(_TIME),
                  it.data(_MOOD)) for it in (self.list.item(i)
                                             for i in range(self.list.count()))]
        self.list.clear()
        self._headers = 0
        self._new_session = True
        self.stack.setCurrentWidget(self.empty)
        if undoable and not confirmed:
            self.notify(f"History cleared ({n} lines)", lambda: self._restore(saved))

    def _restore(self, saved: list):
        """Undo Clear."""
        self.list.clear()
        self._headers = 0
        for header, sp, colour, t, mood in saved:
            it = QListWidgetItem()
            if header:
                it.setData(_HEADER, header)
                it.setFlags(Qt.NoItemFlags)
                self._headers += 1
            else:
                it.setData(_SPEAKER, sp)
                it.setData(_COLOUR, colour)
                it.setData(_TIME, t)
                it.setData(_MOOD, mood)
            self.list.addItem(it)
        self._new_session = False
        self.stack.setCurrentWidget(self.list if self.list.count() else self.empty)
        self._apply_filter()
        self.list.scrollToBottom()

    # ---- filtering
    def _filter(self, q: str):
        """(Older callers.)"""
        if hasattr(self, "search"):
            self.search.setText(q)
        else:
            self._q = q
            self._apply_filter()

    def _apply_filter(self, only=None):
        q = (self.search.text() if hasattr(self, "search") else getattr(self, "_q", ""))
        q = q.strip().lower()
        who = self.who.currentData() if hasattr(self, "who") else ""
        items = [only] if only is not None else [self.list.item(i)
                                                 for i in range(self.list.count())]
        for it in items:
            d = it.data(_SPEAKER)
            if not d:
                it.setHidden(bool(q or who))          # headings only when not filtering
                continue
            hay = f"{d[0]} {d[1]} {it.data(_MOOD) or ''}".lower()
            it.setHidden(bool(who and d[0] != who) or bool(q and q not in hay))

    def isRowHidden(self, r: int) -> bool:          # noqa: N802 (older callers)
        return self._lines()[r].isHidden()

    def _update_sticky(self):
        top = self.list.indexAt(QPoint(4, 2))
        if not top.isValid():
            self.sticky.hide()
            return
        for r in range(top.row(), -1, -1):
            it = self.list.item(r)
            h = it.data(_HEADER)
            if h:
                if r == top.row() and self.list.visualItemRect(it).top() >= 0:
                    break
                w = self.list.viewport().width()
                self.sticky.setText(h)
                self.sticky.setGeometry(0, 0, w, 30)
                self.sticky.show()
                self.sticky.raise_()
                return
        self.sticky.hide()
