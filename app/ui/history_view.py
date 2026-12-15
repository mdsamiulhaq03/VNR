"""History page: every line read this session, like the Read page's transcript, grouped
under a heading per reading session (the heading of the lines at the top stays pinned).

Click selects a line (Shift / Ctrl-click: several), double-click hears it again. Play
all plays the selected (or shown) lines one after another. Search and a character
filter narrow the list; Copy and Export take the selected (or shown) lines.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QStackedWidget, QStyle, QVBoxLayout, QWidget)

from ..config import NARRATOR
from . import theme
from .components import (EmptyState, SearchField, button, chip, confirm_destructive,
                         dot_icon, icon_button, label)
from .dashboard import _COLOUR, _HEADER, _MOOD, _SPEAKER, _TIME, _LineDelegate, line_menu

MAX_ENTRIES = 2000
SESSION_GAP = 10 * 60          # a new session heading after this long without a line


class _ChatDelegate(_LineDelegate):
    """History as a chat log (design "Chat Log"): each line a bubble beside a dot in the
    speaker's colour, the name (and mood) on top in their colour, the time on the right;
    narration centred in italic; each session a centred heading between two rules; on
    hover a toolbar: hear it again, bookmark, copy, more."""

    DOT, BUBBLE_PAD = 26, 12
    TOOLS = (("replay", "play", "Hear it again"), ("bookmark", "star", "Bookmark (Quotes)"),
             ("copy", "copy", "Copy   Ctrl+C"), ("more", "ellipsis", "More: fix pronunciation, "
                                                "wrong speaker, wrong mood…"))

    def _bubble_w(self) -> int:
        vw = self.view.viewport().width()
        return max(160, min(int(vw * 0.72), vw - self.DOT - 3 * self.PAD_X - 60))

    def _text_width(self) -> int:
        return self._bubble_w() - 2 * self.BUBBLE_PAD

    def sizeHint(self, option, index):                 # noqa: N802
        if index.data(_HEADER):
            return QSize(10, 44)
        data = index.data(_SPEAKER)
        if not data:
            return QSize(10, 40)
        speaker, text = data
        body, name, narr = self._fonts(option)
        if speaker == NARRATOR:
            w = max(120, self.view.viewport().width() - 160)
            r = QFontMetrics(narr).boundingRect(QRect(0, 0, w, 10000), Qt.TextWordWrap, text)
            return QSize(w, r.height() + 20)
        r = QFontMetrics(body).boundingRect(QRect(0, 0, self._text_width(), 10000),
                                            Qt.TextWordWrap, text)
        return QSize(self._bubble_w(), r.height() + QFontMetrics(name).height() + 2 +
                     2 * 10 + 10)

    def _fit_w(self, index, option) -> int:
        """The bubble's width: its text's (and name's), up to the widest bubble."""
        speaker, text = index.data(_SPEAKER)
        body, name, _narr = self._fonts(option)
        mood = index.data(_MOOD) or ""
        tw = QFontMetrics(body).boundingRect(QRect(0, 0, self._text_width(), 10000),
                                             Qt.TextWordWrap, text).width()
        nw = QFontMetrics(name).horizontalAdvance(speaker + (f"  ·  {mood}" if mood else ""))
        return min(self._bubble_w(), max(tw, nw + 56) + 2 * self.BUBBLE_PAD + 2)

    def _bubble(self, r: QRect, index, option) -> QRect:
        h = self.sizeHint(option, index).height() - 10
        return QRect(r.left() + self.PAD_X + self.DOT + 10, r.top() + 5,
                     self._fit_w(index, option), h)

    def tool_rects(self, rect: QRect, bubble_w: int | None = None) -> dict:
        n = len(self.TOOLS)
        w = n * self.TOOL + 6
        x = min(rect.right() - w - 6, rect.left() + self.PAD_X + self.DOT + 10 +
                (bubble_w or self._bubble_w()) + 8)
        box = QRect(x, rect.top() + 6, w, self.TOOL + 2)
        out = {"_box": box}
        for i, (key, _ic, _tip) in enumerate(self.TOOLS):
            out[key] = QRect(box.left() + 3 + i * self.TOOL, box.top() + 1, self.TOOL,
                             self.TOOL)
        return out

    def paint(self, p, option, index):
        if index.data(_HEADER):                        # a session: ─── Today · 19:02 ───
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            f = QFont(option.font)
            f.setPixelSize(theme.FS_XS)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            r = option.rect
            text = index.data(_HEADER)
            tw = QFontMetrics(f).horizontalAdvance(text) + 24
            pill = QRectF(r.center().x() - tw / 2, r.center().y() - 11, tw, 22)
            p.setPen(QColor(theme.BORDER))
            y = int(pill.center().y())
            p.drawLine(r.left() + 24, y, int(pill.left()) - 10, y)
            p.drawLine(int(pill.right()) + 10, y, r.right() - 24, y)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ELEVATED))
            p.drawRoundedRect(pill, 11, 11)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(pill, Qt.AlignCenter, text)
            p.restore()
            return
        data = index.data(_SPEAKER)
        if not data:
            return super().paint(p, option, index)
        speaker, text = data
        body, name, narr = self._fonts(option)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        hover = bool(option.state & QStyle.State_MouseOver)
        sel = bool(option.state & QStyle.State_Selected)
        playing = self.playing == (speaker, text)
        if speaker == NARRATOR:
            p.setFont(narr)
            p.setPen(QColor(theme.TEXT_2))
            box = r.adjusted(80, 6, -80, -6)
            if hover or sel or playing:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.HOVER))
                p.drawRoundedRect(QRectF(box).adjusted(-10, -2, 10, 2), 8, 8)
                p.setPen(QColor(theme.TEXT_2))
            p.drawText(box, Qt.TextWordWrap | Qt.AlignHCenter | Qt.AlignVCenter, text)
        else:
            col = QColor(theme.resolve(index.data(_COLOUR) or "") or theme.ACCENT)
            dot = QRectF(r.left() + self.PAD_X, r.top() + 8, self.DOT, self.DOT)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(dot)
            b = QRectF(self._bubble(r, index, option))
            bg = QColor(theme.mix(theme.CARD, col.name(), 0.22 if (sel or playing) else 0.14))
            p.setBrush(bg)
            edge = QColor(col)
            edge.setAlphaF(0.6 if (hover or sel or playing) else 0.0)
            p.setPen(QPen(edge, 1.5 if playing else 1))
            p.drawRoundedRect(b.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
            x = int(b.left()) + self.BUBBLE_PAD
            y = int(b.top()) + 8
            nh = QFontMetrics(name).height()
            mood = index.data(_MOOD) or ""
            p.setFont(name)
            p.setPen(col)
            label_ = speaker + (f"  ·  {mood}" if mood else "")
            iw = int(b.width()) - 2 * self.BUBBLE_PAD
            p.drawText(QRect(x, y, iw, nh), Qt.AlignLeft | Qt.AlignVCenter, label_)
            if index.data(_TIME) and not hover:     # the time, beside the bubble
                small = QFont(theme.MONO)
                small.setPixelSize(10)
                p.setFont(small)
                p.setPen(QColor(theme.TEXT_3))
                p.drawText(QRect(int(b.right()) + 8, int(b.bottom()) - 16, 48, 14),
                           Qt.AlignLeft | Qt.AlignVCenter,
                           time.strftime("%H:%M", time.localtime(index.data(_TIME))))
            p.setFont(body)
            p.setPen(QColor(theme.TEXT))
            # (wrapped at the width it was measured at, so it breaks the same way)
            p.drawText(QRect(x, y + nh + 2, self._text_width(), int(b.bottom()) - y - nh),
                       Qt.TextWordWrap | Qt.AlignLeft, text)
        if hover:
            tools = self.tool_rects(r, None if speaker == NARRATOR
                                    else self._fit_w(index, option))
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
                p.drawPixmap(t.left() + (t.width() - 15) // 2,
                             t.top() + (t.height() - 15) // 2, pm)
        p.restore()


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
        self.delegate = _ChatDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.itemDoubleClicked.connect(self._replay_item)
        self.list.viewport().installEventFilter(self)       # the hover toolbar's clicks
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
                                       "choose Bookmark (the star) to keep it here.")
        self.stack.addWidget(self.quotes)
        self.stack.addWidget(self.quotes_empty)
        self._bookmarks: list[dict] = []
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._line_menu)
        chips = QWidget()
        chips.setObjectName("transparent")
        self.chip_row = QHBoxLayout(chips)
        self.chip_row.setContentsMargins(4, 4, 4, 6)
        self.chip_row.setSpacing(6)
        self.b_marked = chip("Bookmarked", checkable=True, tip="Your bookmarked lines (Quotes)",
                             slot=lambda _=False: self.bt_quotes.setChecked(
                                 self.b_marked.isChecked()) if hasattr(self, "bt_quotes")
                             else None)
        self.b_marked.setProperty("round", True)
        self.b_marked.setProperty("tone", "warn")
        self.chip_row.addWidget(self.b_marked)
        self.b_marked.hide()             # (the header's "All lines | Quotes" switches now)
        self.chip_row.addStretch(1)
        self.b_from_here = button("Play from here", "play", tip="Hear the selected line and "
                                  "every line after it", slot=self.play_from_here)
        self.b_from_here.setEnabled(False)          # (until there's a line to play)
        self._chips: dict[str, QPushButton] = {}
        self._said: dict[str, int] = {}
        lay.addWidget(chips)
        lay.addWidget(self.stack)
        foot = QHBoxLayout()                        # ▶ Play from here · what hover does
        foot.setContentsMargins(4, 8, 4, 0)
        foot.setSpacing(12)
        foot.addWidget(self.b_from_here)
        foot.addWidget(label("Hover a line for replay, bookmark and copy; right-click for "
                             "more.", "footnote"), 1)
        lay.addLayout(foot)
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
        self.search.setFixedWidth(240)
        self.search.setPlaceholderText("Search what was said")
        self.who.setParent(self)                    # (its value; the chips choose it)
        self.who.hide()
        self.bt_quotes = button("Quotes", "sparkles", tip="Bookmarked lines, with notes",
                                checkable=True)
        self.bt_quotes.toggled.connect(self.show_quotes)
        self.bt_quotes.setParent(self)              # (★ Bookmarked toggles it)
        self.bt_quotes.hide()
        b_more = icon_button("ellipsis", "Play all, copy, clear")
        b_more.clicked.connect(lambda: self._toolbar_menu(b_more))
        # All lines | Quotes: a view switch where it can be seen (was a lone chip)
        from .components import SegmentedControl
        self.view_seg = SegmentedControl([("all", "All lines"), ("quotes", "Quotes")], "all")
        self.view_seg.setAccessibleName("Show")
        self.view_seg.changed.connect(lambda k: self.bt_quotes.setChecked(k == "quotes"))
        self.b_export = button("Export", "", tip="Export the lines shown to a text file…",
                               slot=self._export)
        header.add(self.view_seg, self.search, self.b_export, b_more)
        self._header = header
        self._update_subtitle()

    game_name = ""                                  # (the window sets it: the subtitle)

    def _update_subtitle(self):
        h = getattr(self, "_header", None)
        if h is None or not hasattr(h, "set_subtitle"):
            return
        n = self.list.count() - self._headers
        parts = [self.game_name] if self.game_name else []
        if getattr(self, "bt_quotes", None) is not None and self.bt_quotes.isChecked():
            q = self.quotes.count()
            parts.append(f"{q:,} quote{'s' if q != 1 else ''}")
        else:
            parts.append(f"{n:,} line{'s' if n != 1 else ''}")
        h.set_subtitle(" · ".join(parts))
        # nothing to play or export yet: say so by being off
        self.b_from_here.setEnabled(n > 0)
        if hasattr(self, "b_export"):
            self.b_export.setEnabled(n > 0)

    def _toolbar_menu(self, anchor):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.addAction(theme.icon("play", "TEXT_2"), "Play all", self.play_all)
        m.addAction(theme.icon("copy", "TEXT_2"), "Copy the lines shown", self._copy)
        m.addSeparator()
        m.addAction(theme.icon("eraser", "DANGER"), "Clear the history…", self._clear)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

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
        if hasattr(self, "b_marked") and self.b_marked.isChecked() != on:
            self.b_marked.blockSignals(True)
            self.b_marked.setChecked(on)
            self.b_marked.blockSignals(False)
        seg = getattr(self, "view_seg", None)
        if seg is not None and seg.value() != ("quotes" if on else "all"):
            seg.blockSignals(True)
            seg.set_value("quotes" if on else "all")
            seg.blockSignals(False)
        self._update_subtitle()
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
        head = getattr(self, "_head", None)
        if head is not None:
            head[2], head[3] = now, head[3] + 1
            self._head_text()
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
        self._count_speaker(speaker, colour)
        self._apply_filter(it)
        self._update_subtitle()
        if at_bottom and not self._scroll_due:
            # Once per event-loop pass, not per row: a scroll lays out every row.
            self._scroll_due = True
            QTimer.singleShot(0, self, self._scroll_end)

    _scroll_due = False

    CHIPS = 6                      # the most heard speakers, one click away

    def _count_speaker(self, speaker: str, colour: str):
        """Keep the chips row: Everyone, the speakers heard most (in their colour)."""
        if speaker == NARRATOR:
            return
        self._said[speaker] = self._said.get(speaker, 0) + 1
        top = sorted(self._said, key=lambda n: -self._said[n])[:self.CHIPS]
        if "" not in self._chips:
            b = chip("Everyone", checkable=True, slot=lambda _=False: self._chip(""))
            b.setProperty("round", True)
            b.setChecked(True)
            self._chips[""] = b
            self.chip_row.insertWidget(0, b)
        if speaker in top and speaker not in self._chips:
            b = chip(speaker, checkable=True, tip=f"Only {speaker}'s lines",
                     slot=lambda _=False, n=speaker: self._chip(n))
            b.setProperty("round", True)
            if colour:
                b.setIcon(dot_icon(colour, 14))
            self._chips[speaker] = b
            self.chip_row.insertWidget(len(self._chips) - 1, b)
        for n in [n for n in self._chips if n and n not in top]:
            self._chips.pop(n).deleteLater()

    def _chip(self, name: str):
        if hasattr(self, "who"):
            i = self.who.findData(name)
            self.who.setCurrentIndex(max(0, i))
        self._sync_chips()

    def _sync_chips(self):
        cur = self.who.currentData() if hasattr(self, "who") else ""
        for n, b in self._chips.items():
            b.blockSignals(True)
            b.setChecked(n == (cur or ""))
            b.blockSignals(False)

    # ---- the hover toolbar
    def _hit(self, pos):
        it = self.list.itemAt(pos)
        if it is None or not it.data(_SPEAKER):
            return None, ""
        rect = self.list.visualItemRect(it)
        from PySide6.QtWidgets import QStyleOptionViewItem
        o = QStyleOptionViewItem()
        o.initFrom(self.list)
        o.font = self.list.font()
        bw = None if it.data(_SPEAKER)[0] == NARRATOR else             self.delegate._fit_w(self.list.indexFromItem(it), o)
        for key, r in self.delegate.tool_rects(rect, bw).items():
            if key != "_box" and r.contains(pos):
                return it, key
        return it, ""

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.list.viewport():
            t = e.type()
            if t == QEvent.MouseMove:
                _it, key = self._hit(e.position().toPoint())
                if key != getattr(self.list, "_tool_hover", ""):
                    self.list._tool_hover = key
                    self.list.viewport().update()
            elif t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                it, key = self._hit(e.position().toPoint())
                if key:
                    sp, text = it.data(_SPEAKER)
                    if key == "replay":
                        self.replay_requested.emit(sp, text)
                    elif key == "more":
                        line_menu(self, e.globalPosition().toPoint(), sp, text,
                                  self.line_action.emit)
                    else:
                        self.line_action.emit(key, sp, text)
                    return True
        return False

    def _scroll_end(self):
        self._scroll_due = False
        self.list.scrollToBottom()

    def _add_header(self, t: float):
        it = QListWidgetItem()
        it.setFlags(Qt.NoItemFlags)
        self._head = [it, t, t, 0]                  # item, start, end, lines
        self._head_text()
        self.list.addItem(it)
        self._headers += 1

    @staticmethod
    def _day_word(t: float) -> str:
        from datetime import date
        d = date.fromtimestamp(t)
        diff = (date.today() - d).days
        if diff == 0:
            return "Today"
        if diff == 1:
            return "Yesterday"
        return time.strftime("%a %d %b", time.localtime(t)).replace(" 0", " ")

    def _head_text(self):
        """The session line: when it was, and how many lines (kept up to date)."""
        it, t0, t1, n = self._head
        hm = lambda t: time.strftime("%H:%M", time.localtime(t))   # noqa: E731
        span = hm(t0) if hm(t0) == hm(t1) else f"{hm(t0)} to {hm(t1)}"
        text = f"{self._day_word(t0)} · {span}"
        if n:
            text += f" · {n:,} line{'s' if n != 1 else ''}"
        try:
            it.setData(_HEADER, text)
        except RuntimeError:                        # (trimmed away)
            pass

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

    def play_from_here(self):
        """The selected line (or the first shown) and every shown line after it."""
        lines = [it for it in self._lines() if not it.isHidden()]
        sel = [it for it in self.list.selectedItems() if it.data(_SPEAKER)]
        start = min((lines.index(it) for it in sel if it in lines), default=0)
        self._play_queue = [it.data(_SPEAKER) for it in lines[start:]]
        self.on_line_done()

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
        self._update_subtitle()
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
        self._update_subtitle()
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
        if only is None:
            self._sync_chips()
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
