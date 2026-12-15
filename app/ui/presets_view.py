"""Voices page: the editable voice presets, as a master–detail editor."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QFrame,
                               QVBoxLayout, QWidget)

from .. import voices
from ..presets import (CATEGORIES, CATEGORY, DEFAULT_PRESETS, MEASURED_ALIKE, TIERS,
                       VIBE_SAMPLES, active_ref, best_for, category_for_role, category_of,
                       close_to, identity_summary)
from .reference_panel import ReferencePanel
from . import theme
from PySide6.QtGui import QColor, QFont, QIcon

from .components import fit_bold, set_tone
from .components import (Callout, ElidedLabel, EmptyState, GridFlow, IconLabel,
                         SearchField, SplitButton, button, chip, FlowLayout, icon_button, label,
                         section)


# ----------------------------------------------------------------- helpers
def shrinkable(c: QComboBox) -> QComboBox:
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(6)
    c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return c


def nice(tag: str) -> str:
    if not tag:
        return "Normal"
    return tag.replace(" accent", "").replace(" pitch", "").capitalize()


def combo(items: list[str], current: str, first: tuple[str, str] | None = None) -> QComboBox:
    c = shrinkable(QComboBox())
    if first:
        c.addItem(first[0], first[1])
    for it in items:
        c.addItem(nice(it), it)
    i = c.findData(current)
    if i < 0 and current:                  # an old value not offered any more: still shown
        c.addItem(nice(current), current)
        i = c.count() - 1
    c.setCurrentIndex(max(0, i))
    return c


def gender_toggle(parent: QWidget, genders=("female", "male"), on_click=None):
    """Segmented ♀ / ♂ (/ ?) control. Returns (layout, {gender: button})."""
    box = QWidget()
    box.setObjectName("segmented")
    box.setAttribute(Qt.WA_StyledBackground, True)
    box.setFixedHeight(34)
    inner = QHBoxLayout(box)
    inner.setContentsMargins(3, 3, 3, 3)
    inner.setSpacing(2)
    grp = QButtonGroup(parent)
    btns = {}
    names = {"female": "Female", "male": "Male", "unknown": "Unsure"}
    icons = {"female": "venus", "male": "mars", "unknown": "circle-help"}
    for g in genders:
        b = QPushButton(names.get(g, g))
        b.setObjectName("seg")
        b.setCheckable(True)
        b.setCursor(Qt.PointingHandCursor)
        b.setIcon(theme.icon(icons.get(g, "circle"), theme.TEXT_2, 14, active=theme.TEXT))
        if on_click:
            b.clicked.connect(lambda _=False, gg=g: on_click(gg))
        grp.addButton(b)
        inner.addWidget(b)
        fit_bold(b)
        btns[g] = b
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(box)
    lay.addStretch(1)
    return lay, btns


def form_label(text: str) -> QLabel:
    lb = label(text, "muted")
    lb.setMinimumWidth(84)
    return lb


class ListRow(QWidget):
    """A list row: optional leading widget, title, a subtitle (elided on a word),
    trailing text (right-aligned) and trailing buttons that show on hover / focus."""

    def __init__(self, title: str, subtitle: str = "", trailing: str = "", lead=None):
        super().__init__()
        self.setObjectName("transparent")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 10, 4)       # clear of the scrollbar's gutter
        lay.setSpacing(10)
        if lead is not None:
            lay.addWidget(lead)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.t = ElidedLabel(title, "strong")
        self.s = ElidedLabel(subtitle, "footnote")
        col.addWidget(self.t)
        if subtitle:
            col.addWidget(self.s)
        lay.addLayout(col, 1)
        self.r = label(trailing, "number")
        self.r.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.r)
        self.trail = QHBoxLayout()           # extra trailing widgets (e.g. a play button)
        self.trail.setSpacing(2)
        lay.addLayout(self.trail)
        self._hover_icons: dict = {}

    def hover_only(self, b):
        """b shows its icon only while the row is hovered or b has keyboard focus (its
        space is kept, so the row doesn't jump)."""
        self._hover_icons[b] = b.icon()
        b.setIcon(QIcon())
        b.installEventFilter(self)

    def _reveal(self, on: bool):
        for b, ic in self._hover_icons.items():
            b.setIcon(ic if on else QIcon())

    def enterEvent(self, e):
        self._reveal(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if not any(b.hasFocus() for b in self._hover_icons):
            self._reveal(False)
        super().leaveEvent(e)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.FocusIn:
            self._reveal(True)
        elif e.type() == QEvent.FocusOut and not self.underMouse():
            self._reveal(False)
        return False


class MasterDetail(QSplitter):
    """Searchable list on the left, the selected item's editor on the right."""
    selected = Signal(object)
    filtered = Signal(int, int)          # rows shown, rows in all (after search / filters)

    def __init__(self, search_placeholder: str = "Search", empty=("list", "Nothing here", "")):
        super().__init__(Qt.Horizontal)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(1)
        left = QWidget()
        left.setObjectName("listPane")           # the splitter draws the dividing line
        left.setAttribute(Qt.WA_StyledBackground, True)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(12)
        self.search = SearchField(search_placeholder)
        self.search.textChanged.connect(self._filter)
        ll.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("plainList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.currentItemChanged.connect(self._changed)
        ll.addWidget(self.list, 1)
        self.left_layout = ll
        # The group heading of the rows at the top stays pinned while scrolling.
        self.sticky = QLabel(self.list.viewport())
        self.sticky.setObjectName("stickyHead")
        self.sticky.hide()
        self.list.verticalScrollBar().valueChanged.connect(lambda _v: self._update_sticky())
        left.setMinimumWidth(230)
        self.addWidget(left)
        self.stack = QStackedWidget()
        self.empty = EmptyState(*empty)
        self.stack.addWidget(self.empty)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(self.stack)
        self.addWidget(sc)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.setSizes([280, 700])
        self._details: dict = {}
        self._factories: dict = {}       # key -> callable building the detail on first use
        self._items: dict = {}
        if theme.notifier is not None:
            # A bound method of this widget (not a lambda): Qt disconnects it when the
            # widget is destroyed, so closed windows don't linger on the theme signal.
            theme.notifier.changed.connect(self._on_theme)

    def _on_theme(self, _mode: str):
        self.retheme()

    grid = False                     # tiles in a wrapping grid (Cast) instead of rows
    _tile = QSize(100, 48)

    def grid_mode(self, tile: QSize, detail_width: int):
        """The items as a grid of tiles (tile: each one's size) filling the page, and the
        selected item's editor as a drawer on the right (detail_width wide). Group
        headings span a whole row."""
        self.grid = True
        self._tile = QSize(tile)
        lst = self.list
        lst.setViewMode(QListWidget.IconMode)
        lst.setFlow(QListWidget.LeftToRight)
        lst.setWrapping(True)
        lst.setResizeMode(QListWidget.Adjust)
        lst.setMovement(QListWidget.Static)
        lst.setSpacing(7)                   # 14 px between tiles (the canvas grid gap)
        lst.setUniformItemSizes(False)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lst.setObjectName("tileGrid")
        lst.viewport().installEventFilter(self)
        self.widget(0).setMinimumWidth(tile.width() * 2 + 60)
        drawer = self.widget(1)
        drawer.setMinimumWidth(detail_width)
        drawer.setMaximumWidth(detail_width + 120)
        drawer.setObjectName("drawer")
        drawer.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStretchFactor(0, 1)
        self.setStretchFactor(1, 0)
        self.setSizes([900, detail_width])

    _row_h = 48

    def list_mode(self, left_width: int, row_h: int = 56):
        """The canvas Voices layout: a fixed list column (left_width) of rows row_h tall,
        the editor filling the rest."""
        self._row_h = row_h
        left = self.widget(0)
        left.setFixedWidth(left_width)
        self.list.setObjectName("voiceList")
        self.list.setSpacing(0)
        right = self.widget(1)
        right.setObjectName("studio")
        right.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.setSizes([left_width, 900])

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if self.grid and obj is self.list.viewport() and e.type() == QEvent.Resize:
            self._size_headers()
        return False

    def _tile_width(self) -> int:
        """Tiles share the row: as many columns as fit at the base width, each widened
        (up to 1.35×) so the row is filled instead of leaving a gap at the right."""
        base = self._tile.width()
        s = self.list.spacing()
        # The width as if the scroll bar were shown, whether it is or not: otherwise
        # tiles that just fit widen when it hides, need it again, narrow... (the grid
        # shook, e.g. 5 tiles in 3 rows about as tall as the page).
        sb = self.list.verticalScrollBar()
        vw = (self.list.viewport().width() + (sb.width() if sb.isVisible() else 0)
              - sb.sizeHint().width() - 2)
        cols = max(1, (vw - s) // (base + s))
        return max(base, min(int(base * 1.35), (vw - s) // cols - s))

    def _size_headers(self):
        w = max(100, self.list.viewport().width() - 2 * self.list.spacing() - 2)
        tw = self._tile_width()
        tile = QSize(tw, self._tile.height())
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole + 2) == "header":
                it.setSizeHint(QSize(w, 30))
            elif it.sizeHint() != tile:
                it.setSizeHint(tile)
                cw = self.list.itemWidget(it)
                if cw is not None:
                    cw.setFixedWidth(tw)

    def add_footer(self, w: QWidget):
        """Something under the list (a legend, a count)."""
        self.left_layout.addWidget(w)

    def clear_all(self):
        self.list.clear()
        for w in self._details.values():
            self.stack.removeWidget(w)
            w.deleteLater()
        self._details.clear()
        self._factories.clear()
        self._items.clear()
        self.stack.setCurrentWidget(self.empty)

    def add_header(self, text: str, count: int | None = None):
        """A group heading in the list (sentence case, secondary colour, with a count). It
        sticks to the top while its rows scroll under it."""
        t = text.strip()
        t = t[:1].upper() + t[1:]
        if True:                            # the canvas: "SOFT WOMEN · 3" (an overline)
            t = t.upper() + (f" · {count}" if count is not None else "")
        elif count is not None:
            t = f"{t}  ({count})"
        it = QListWidgetItem(t)
        it.setFlags(Qt.NoItemFlags)
        it.setData(Qt.UserRole, None)
        it.setData(Qt.UserRole + 2, "header")
        it.setForeground(QColor(theme.TEXT_SOFT))
        f = theme.sans(8.25, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.3)
        it.setFont(f)
        it.setSizeHint(QSize(100, 32 if not self.grid else 30))
        # left-aligned with the tiles under it (IconMode centres item text otherwise)
        it.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        it.setToolTip(t)
        self.list.addItem(it)
        if self.grid:
            self._size_headers()

    def _update_sticky(self):
        top = self.list.indexAt(QPoint(4, 2))
        if not top.isValid():
            self.sticky.hide()
            return
        row = top.row()
        if self.list.item(row).data(Qt.UserRole + 2) == "header" and \
                self.list.visualItemRect(self.list.item(row)).top() >= 0:
            self.sticky.hide()                  # the real heading is in view
            return
        for r in range(row, -1, -1):
            it = self.list.item(r)
            if it.data(Qt.UserRole + 2) == "header" and not it.isHidden():
                fm = self.sticky.fontMetrics()
                w = self.list.viewport().width()
                self.sticky.setText(fm.elidedText(it.text(), Qt.ElideRight, w - 24))
                self.sticky.setToolTip(it.text())
                self.sticky.setGeometry(0, 0, w, 32)
                self.sticky.show()
                self.sticky.raise_()
                return
        self.sticky.hide()

    def retheme(self):
        """Group headings are items, not widgets: give them the new theme's colour."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole + 2) == "header":
                it.setForeground(QColor(theme.TEXT_SOFT))

    def add(self, key, row: QWidget, detail, search_text: str = ""):
        """detail: the editor widget, or a callable that builds it when first shown (long
        lists stay quick to load)."""
        it = QListWidgetItem()
        it.setData(Qt.UserRole, key)
        it.setData(Qt.UserRole + 1, (search_text or str(key)).lower())
        if self.grid:
            tw = self._tile_width()
            it.setSizeHint(QSize(tw, self._tile.height()))
            row.setFixedWidth(tw)
        else:
            it.setSizeHint(QSize(100, self._row_h))
        self.list.addItem(it)
        self.list.setItemWidget(it, row)
        if callable(detail) and not isinstance(detail, QWidget):
            self._factories[key] = detail
        else:
            self.stack.addWidget(detail)
            self._details[key] = detail
        self._items[key] = it

    def set_row(self, key, row: QWidget):
        it = self._items.get(key)
        if it is not None:
            old = self.list.itemWidget(it)
            if old is not None:
                old.hide()        # (Qt only deleteLater()s it: until then it stayed drawn
                #                    at the top-left, over the first tile)
            if self.grid:         # the same width and selection mark as the tile it replaces
                row.setFixedWidth(self._tile_width())
                if self.list.currentItem() is it:
                    row.setProperty("selected", True)
            self.list.setItemWidget(it, row)

    def set_search_text(self, key, text: str):
        """What a row is found by (it changed: a new voice, a profile edit)."""
        it = self._items.get(key)
        if it is not None:
            it.setData(Qt.UserRole + 1, (text or str(key)).lower())

    def detail(self, key):
        w = self._details.get(key)
        if w is None and key in self._factories:
            w = self._factories.pop(key)()
            self.stack.addWidget(w)
            self._details[key] = w
        return w

    def select(self, key):
        it = self._items.get(key)
        if it is not None:
            self.list.setCurrentItem(it)

    def current(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _changed(self, it, _prev):
        # The selection mark is on the tile itself (a border in the same geometry), so
        # the marked card is always the one whose detail is open.
        for item, on in ((_prev, False), (it, True)):
            w = self.list.itemWidget(item) if item is not None else None
            if w is not None and w.property("selected") != on:
                w.setProperty("selected", on)
                w.style().unpolish(w)
                w.style().polish(w)
                w.update()
        key = it.data(Qt.UserRole) if it else None
        w = self.detail(key) if key is not None else None
        self.stack.setCurrentWidget(w if w is not None else self.empty)
        self.selected.emit(key)

    key_filter = None          # optional fn(key) -> bool: filter chips (Cast page)

    def refilter(self):
        self._filter(self.search.text())

    def _filter(self, q: str):
        q = q.strip().lower()
        words = q.split()                   # every word must match, in any order
        kf = self.key_filter
        narrowed = bool(q) or kf is not None
        shown = total = 0
        head = None
        head_shown = False
        for i in range(self.list.count()):
            it = self.list.item(i)
            key = it.data(Qt.UserRole)
            if key is None:
                if head is not None:
                    head.setHidden(not head_shown or (bool(q) and not self.grid))
                head, head_shown = it, False
                it.setHidden(True)
            else:
                text = it.data(Qt.UserRole + 1) or ""
                hide = bool(words) and not (q in text or all(w in text for w in words))
                if not hide and kf is not None:
                    try:
                        hide = not kf(key)
                    except Exception:
                        hide = False
                it.setHidden(hide)
                head_shown = head_shown or not hide
                total += 1
                shown += not hide
        if head is not None:
            head.setHidden(not head_shown or (bool(q) and not self.grid))
        self.filtered.emit(shown, total)


# ------------------------------------------------------------------ preset editor
class PresetCard(QWidget):
    changed = Signal(str, dict)
    reroll = Signal(str)
    preview = Signal(str)
    preview_text = Signal(str, str)      # preset id, sample text to say
    duplicate = Signal(str)
    delete = Signal(str)
    open_character = Signal(str)         # a "Used by" chip: open that character in Cast
    retry = Signal(str)
    favorite = Signal(str, bool)
    use_for = Signal(str, object)        # preset id, global position: pick a character
    prepare = Signal(str)                # make this voice now (quiet time)
    preview_kind = Signal(str, str, str)  # preset id, "standard"/"sample", mood ("" = neutral)
    ref_script = Signal(str, object)     # preset id, 3 takes or None (= default script)
    ref_action = Signal(str, str, int)   # preset id, record/upload/play/use/remove, take
    assign = Signal(str, str)            # preset id, character: give them this voice
    hear_for = Signal(str, str)          # preset id, character: their own line in this voice
    preview_other = Signal(str)          # another voice (Sounds close): hear it

    MOODS = [("Neutral", ""), ("Happy", "happy"), ("Sad", "sad"), ("Angry", "angry"),
             ("Whisper", "whisper"), ("Seductive", "seductive"), ("Aroused", "aroused")]
    SPEEDS = [0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15]

    def __init__(self, p: dict):
        super().__init__()
        self.setObjectName("page")
        self.pid = p["id"]
        self._loading = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 20)        # (a drawer beside the gallery)
        outer.setSpacing(0)
        body = QWidget()
        body.setObjectName("transparent")
        body.setMaximumWidth(760)                    # dropdowns don't stretch on wide screens
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        outer.addWidget(body)
        outer.addStretch(1)

        top = QHBoxLayout()
        top.setSpacing(8)
        from .components import GenderMark
        self.gender_ic = GenderMark(p.get("gender", "female"), 11)
        top.addWidget(self.gender_ic)
        self.ed_name = QLineEdit(p.get("name", ""))
        self.ed_name.setObjectName("studioName")
        self.ed_name.setToolTip("Rename this voice in this game (other games keep its name)")
        self.ed_name.setAccessibleName("Voice name")
        self.ed_name.editingFinished.connect(
            lambda: self._emit({"name": self.ed_name.text().strip() or None}))
        top.addWidget(self.ed_name)
        self.ed_name.textChanged.connect(self._fit_name)
        self.badge = label("", "pill")
        top.addWidget(self.badge)
        self.lbl_usage = label("", "soft")
        top.addWidget(self.lbl_usage)
        self.lbl_engine = ElidedLabel("", "footnote")
        top.addWidget(self.lbl_engine, 1)
        self.b_fav = icon_button("star", "Favourite: starred voices are one click away "
                                 "(Voices › first, and first in the voice picker)",
                                 checkable=True)
        self.b_fav.toggled.connect(lambda on: self._loading or self.favorite.emit(self.pid, on))
        top.addWidget(self.b_fav)
        b_dice = button("New person", "dices", "quiet",
                        tip="Different person, same settings (the dice)",
                        slot=lambda: self.reroll.emit(self.pid))
        top.addWidget(b_dice)
        top.addWidget(button("Duplicate", "copy", "quiet", tip="Duplicate this voice",
                             slot=lambda: self.duplicate.emit(self.pid)))
        self.b_delete = button("Remove", "trash-2", "quiet",
                               tip="Remove this voice from this game (other games keep it)",
                               slot=lambda: self.delete.emit(self.pid))
        self.b_delete.setProperty("tone", "danger")
        top.addWidget(self.b_delete)
        lay.addLayout(top)
        # Renamed in this game: its own name, one click away.
        nrow = QHBoxLayout()
        nrow.setSpacing(6)
        self.b_own_name = button("", "rotate-ccw", "ghost",
                                 tip="Use the voice's own name again in this game",
                                 slot=lambda: self.changed.emit(self.pid, {"name": None}))
        self.b_own_name.hide()
        nrow.addWidget(self.b_own_name)
        self.lbl_made_for = label("", "pill")
        set_tone(self.lbl_made_for, "accent")
        self.lbl_made_for.hide()
        nrow.addWidget(self.lbl_made_for)
        nrow.addStretch(1)
        lay.addLayout(nrow)
        st = QHBoxLayout()
        st.setSpacing(8)
        self.b_retry = button("Retry", "refresh-cw", "ghost", tip="Try making this voice again",
                              slot=lambda: self.retry.emit(self.pid))
        st.addWidget(self.b_retry)
        self.lbl_note = ElidedLabel("", "footnote")
        st.addWidget(self.lbl_note, 1)
        lay.addLayout(st)

        # Hear it: a sample line of your own, and a waveform while it plays.
        pv = QHBoxLayout()
        pv.setSpacing(8)
        self.ed_sample = QLineEdit()
        self.ed_sample.setPlaceholderText("Type a line to hear it in this voice (or leave empty "
                                          "for a sample)")
        self.ed_sample.setAccessibleName("Sample text")
        self.ed_sample.returnPressed.connect(self._preview)
        pv.addWidget(self.ed_sample, 1)
        pv.addWidget(button("Preview", "play", "primary", tip="Hear this voice", slot=self._preview))
        from .dashboard import LevelMeter
        self.meter = LevelMeter(14)
        pv.addWidget(self.meter)
        lay.addLayout(pv)
        cmp = QHBoxLayout()
        cmp.setSpacing(8)
        cmp.addWidget(button("Standard line", "audio-lines", tip="The same sentence in every "
                             "voice: compare voices side by side",
                             slot=lambda: self._preview_kind("standard")))
        cmp.addWidget(button("Character sample", "smile", tip="A line in this "
                             "character's own manner", slot=lambda: self._preview_kind("sample")))
        self.cb_mood = shrinkable(QComboBox())
        for text, m in self.MOODS:
            self.cb_mood.addItem(text, m)
        self.cb_mood.setToolTip("Hear the sample in a mood. Moods are real emotional versions of "
                                "this voice; the first time, one is made in the background (the "
                                "neutral voice plays until it's ready)")
        self.cb_mood.setAccessibleName("Emotion")
        self.cb_mood.setMaximumWidth(150)
        cmp.addStretch(1)
        lay.addLayout(cmp)
        act = QHBoxLayout()
        act.setSpacing(8)
        self.b_use = button("Use for…", "users", tip="Give this voice to a character of the "
                            "current game (their other settings stay)")
        self.b_use.clicked.connect(lambda: self.use_for.emit(
            self.pid, self.b_use.mapToGlobal(self.b_use.rect().bottomLeft())))
        act.addWidget(self.b_use)
        self.b_prepare = button("Prepare voice", "wand-sparkles", "ghost",
                                tip="Make this voice in VoiceStudio now (in quiet time), so "
                                    "its first line starts at once",
                                slot=lambda: self.prepare.emit(self.pid))
        act.addWidget(self.b_prepare)
        act.addStretch(1)
        act.addWidget(self.cb_mood)                   # the mood the samples are heard in
        lay.addLayout(act)

        # Personality: what she's like, how she sounds, what the engine can really do
        lay.addWidget(section("Personality"))
        self.lbl_personality = label("", "", wrap=True)
        lay.addWidget(self.lbl_personality)
        self.lbl_sound = label("", "muted", wrap=True)
        lay.addWidget(self.lbl_sound)
        self.lbl_sample = label("", "footnote", wrap=True)
        lay.addWidget(self.lbl_sample)
        self.lbl_backend = label("", "footnote", wrap=True)
        lay.addWidget(self.lbl_backend)
        self.lbl_close = label("", "footnote", wrap=True)
        lay.addWidget(self.lbl_close)

        self.ref = ReferencePanel()
        self.ref.save_script.connect(lambda t: self.ref_script.emit(self.pid, t))
        self.ref.preview.connect(lambda: self.preview_kind.emit(self.pid, "sample", ""))
        for sig, name in ((self.ref.record, "record"), (self.ref.upload, "upload"),
                          (self.ref.play, "play"), (self.ref.use, "use"),
                          (self.ref.remove, "remove")):
            sig.connect(lambda n, a=name: self.ref_action.emit(self.pid, a, n))
        from .components import CollapsibleSection
        lay.addWidget(CollapsibleSection("Reference recording", self.ref, open_=False))

        lay.addWidget(Callout("Every character using this voice changes with it. The dice "
                              "keeps these settings but picks a different person."))

        lay.addWidget(section("Voice design"))
        g_lay, self.gbtn = gender_toggle(self, on_click=lambda g: self._emit({"gender": g}))
        self.cb_age = combo(voices.ADULT_AGES, p.get("age", ""))
        self.cb_pitch = combo(voices.PITCHES, p.get("pitch", ""))
        self.cb_accent = combo(voices.ACCENTS, p.get("accent", ""), ("Any accent", ""))
        self.cb_style = combo(["whisper"], p.get("style", ""), ("Normal", ""))
        self.cb_vibe = shrinkable(QComboBox())
        self.cb_vibe.addItem("Neutral", "")
        for q in DEFAULT_PRESETS:
            self.cb_vibe.addItem(f"Like {q['name']}", q["vibe"])
        if self.cb_vibe.findData(p.get("vibe", "")) < 0 and p.get("vibe"):
            self.cb_vibe.addItem(nice(p["vibe"]), p["vibe"])
        self.cb_vibe.setCurrentIndex(max(0, self.cb_vibe.findData(p.get("vibe", ""))))
        self.cb_vibe.setToolTip("Delivery: whose reference script the designed voice reads "
                                "(when it has no script or recording of its own)")
        self.cb_cat = shrinkable(QComboBox())
        for c in CATEGORIES:
            self.cb_cat.addItem(c["title"], c["key"])
        self.cb_cat.setCurrentIndex(max(0, self.cb_cat.findData(category_of(p))))
        self.cb_cat.setToolTip("The group this voice is listed under (Voices and Cast pages)")
        self.cb_cat.currentIndexChanged.connect(
            lambda _=0: self._emit({"category": self.cb_cat.currentData()}))
        self.ed_best = QLineEdit(", ".join(best_for(p)))
        self.ed_best.setPlaceholderText("e.g. heroine, childhood friend")
        self.ed_best.setToolTip("Roles this voice suits, separated by commas: the Cast page "
                                "suggests it for characters with these roles")
        self.ed_best.editingFinished.connect(lambda: self._emit(
            {"best_for": [r.strip() for r in self.ed_best.text().split(",") if r.strip()]}))
        # Two columns on wide panes, one on narrow ones (each field: label over control).
        grid = GridFlow(300, 16)
        g_box = QWidget()
        g_box.setObjectName("transparent")
        g_box.setLayout(g_lay)
        self.cb_speed = shrinkable(QComboBox())
        for v in self.SPEEDS:
            self.cb_speed.addItem("Normal" if v == 1.0 else f"{v:g}×", v)
        self.cb_speed.setToolTip("How fast this voice talks (every character using it; a "
                                 "character's own speed on the Cast page adds to it)")
        self.cb_speed.currentIndexChanged.connect(
            lambda _=0: self._emit({"speed": self.cb_speed.currentData()}))
        fields = [("Gender", g_box), ("Category", self.cb_cat), ("Best for", self.ed_best),
                  ("Age", self.cb_age), ("Pitch", self.cb_pitch), ("Accent", self.cb_accent),
                  ("Style", self.cb_style), ("Vibe", self.cb_vibe), ("Speed", self.cb_speed)]
        for text, w in fields:
            grid.add(_field(text, w))
        for cb, key in ((self.cb_age, "age"), (self.cb_pitch, "pitch"),
                        (self.cb_accent, "accent"), (self.cb_style, "style"),
                        (self.cb_vibe, "vibe")):
            cb.currentIndexChanged.connect(lambda _=0, c=cb, k=key: self._emit({k: c.currentData()}))
        lay.addWidget(grid)

        lay.addWidget(section("Used by"))
        self.used_box = QWidget()
        self.used_box.setObjectName("transparent")
        self.used_flow = FlowLayout(self.used_box, spacing=6)
        lay.addWidget(self.used_box)
        self.lbl_unused = label("No character in this game uses this voice yet.", "muted")
        lay.addWidget(self.lbl_unused)
        self._casting_layout(lay, act)
        self._studio_layout(lay)
        self._loading = False
        self.update_preset(p, "")

    DRAWER_MOODS = [("normal", ""), ("whisper", "whisper"), ("happy", "happy"),
                    ("sad", "sad"), ("angry", "angry"), ("seductive", "seductive")]

    def _casting_layout(self, lay, act):
        """Design "Casting Gallery": who the voice is, its tags, a mood grid, the voices it
        sounds close to and who uses it; Use for… at the bottom, and everything to edit
        folded under "Edit voice design"."""
        from PySide6.QtWidgets import QGridLayout, QPushButton
        from .components import CollapsibleSection
        moved = []
        while lay.count() > 3:                      # keep: name row, renamed row, badge row
            moved.append(lay.takeAt(3))
        act.removeWidget(self.b_use)
        keep = {self.lbl_personality, self.used_box, self.lbl_unused}
        fold = QWidget()
        fold.setObjectName("transparent")
        fl = QVBoxLayout(fold)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(16)
        used_head = None
        for it in moved:
            w = it.widget()
            if w is not None and w in keep:
                continue
            if isinstance(w, QLabel) and w.text() in ("Used by", "Personality"):
                if w.text() == "Used by":
                    used_head = w
                else:
                    w.hide()
                continue
            if w is not None:
                fl.addWidget(w)                     # (reparented into the fold)
            elif it.layout() is not None:
                sub = it.layout()
                sub.setParent(None)
                holder = QWidget()
                holder.setObjectName("transparent")
                holder.setLayout(sub)
                fl.addWidget(holder)
        self.lbl_personality.setObjectName("muted")
        lay.addWidget(self.lbl_personality)
        self.tag_box = QWidget()
        self.tag_box.setObjectName("transparent")
        self.tag_flow = FlowLayout(self.tag_box, spacing=6)
        lay.addWidget(self.tag_box)
        lay.addWidget(label("HEAR IT IN A MOOD", "statLabel"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.mood_btns = {}
        for i, (text, mood) in enumerate(self.DRAWER_MOODS):
            b = QPushButton(text)
            b.setObjectName("moodBox")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"Hear this voice {text}" if mood else "Hear this voice")
            b.clicked.connect(lambda _=False, m=mood: self._hear_mood(m))
            self.mood_btns[mood] = b
            grid.addWidget(b, i // 3, i % 3)
        self.mood_btns[""].setChecked(True)
        lay.addLayout(grid)
        self.close_head = label("SOUNDS CLOSE TO", "statLabel")
        lay.addWidget(self.close_head)
        self.close_box = QWidget()
        self.close_box.setObjectName("transparent")
        self.close_flow = FlowLayout(self.close_box, spacing=6)
        lay.addWidget(self.close_box)
        if used_head is not None:
            used_head.setText("USED BY")
            used_head.setObjectName("statLabel")
            lay.addWidget(used_head)
        lay.addWidget(self.used_box)
        lay.addWidget(self.lbl_unused)
        self.b_use.setText("Use for a character…")
        self.b_use.setObjectName("primary")
        lay.addWidget(self.b_use)
        self.design_fold = CollapsibleSection("Edit voice design", fold, open_=False)
        lay.addWidget(self.design_fold)

    def _studio_layout(self, lay):
        """The canvas "Voices · studio + match %": the audition card (a line of your own,
        the waveform, the mood voices, speed), the characters it fits best (match % and
        why), the voices it sounds close to, the design tags, and the footer actions."""
        from PySide6.QtWidgets import QGridLayout
        items = []
        while lay.count() > 3:                     # name row, renamed row, state row
            items.append(lay.takeAt(3))
        holder = {it.widget() for it in items if it.widget() is not None}
        lay.setSpacing(14)
        # ---- the audition card
        studio = QFrame()
        studio.setObjectName("studioCard")
        sv = QVBoxLayout(studio)
        sv.setContentsMargins(16, 14, 16, 14)
        sv.setSpacing(12)
        r1 = QHBoxLayout()
        r1.setSpacing(10)
        self.ed_sample.setObjectName("sampleEdit")
        r1.addWidget(self.ed_sample, 1)
        r1.addWidget(self.meter)
        b_prev = button("Preview", "play", "primary", tip="Hear this voice", slot=self._preview)
        b_prev.setProperty("small", True)
        r1.addWidget(b_prev)
        sv.addLayout(r1)
        self.wave = _MiniWave(self.pid, "ACCENT")
        self.wave.setFixedHeight(40)
        sv.addWidget(self.wave)
        r2 = QHBoxLayout()
        r2.setSpacing(6)
        r2.addWidget(label("Mood", "rowKey"))
        for b in self.mood_btns.values():
            b.setObjectName("moodPill")
            b.setFixedHeight(26)
            r2.addWidget(b)
        r2.addStretch(1)
        self.lbl_moods = label("", "footnote")
        r2.addWidget(self.lbl_moods)
        sv.addLayout(r2)
        r3 = QHBoxLayout()
        r3.setSpacing(8)
        r3.addWidget(label("Speed", "rowKey"))
        step = QFrame()
        step.setObjectName("stepper")
        stl = QHBoxLayout(step)
        stl.setContentsMargins(2, 2, 2, 2)
        stl.setSpacing(0)
        b_minus = icon_button("minus", "Slower", lambda: self._step_speed(-1), size=13)
        b_plus = icon_button("plus", "Faster", lambda: self._step_speed(1), size=13)
        self.lbl_speed = label("1.00×", "pillMono")
        self.lbl_speed.setAlignment(Qt.AlignCenter)
        self.lbl_speed.setFixedWidth(50)
        stl.addWidget(b_minus)
        stl.addWidget(self.lbl_speed)
        stl.addWidget(b_plus)
        r3.addWidget(step)
        r3.addSpacing(10)
        # the voice's own volume: every character using it (Cast has each one's own too)
        from PySide6.QtWidgets import QSlider
        from .components import IconLabel
        r3.addWidget(IconLabel("volume-1", "TEXT_SOFT", 15))
        self.sl_vvol = QSlider(Qt.Horizontal, minimum=0, maximum=len(VOICE_VOLUMES) - 1)
        self.sl_vvol.setPageStep(1)
        self.sl_vvol.setFixedWidth(110)
        self.sl_vvol.setAccessibleName("This voice's volume")
        self.sl_vvol.setToolTip("Louder or quieter: every character with this voice (each "
                                "character's own volume on the Cast page adds to it)")
        self.sl_vvol.valueChanged.connect(self._voice_volume)
        r3.addWidget(self.sl_vvol)
        self.lbl_vvol = label("100%", "pillMono")
        self.lbl_vvol.setFixedWidth(40)
        r3.addWidget(self.lbl_vvol)
        r3.addStretch(1)
        b_std = button("Standard line", "", "link", tip="The same sentence in every voice: "
                       "compare voices side by side", slot=lambda: self._preview_kind("standard"))
        b_char = button("Character line", "", "link", tip="A line in this voice's own manner",
                        slot=lambda: self._preview_kind("sample"))
        r3.addWidget(b_std)
        r3.addWidget(label("·", "footnote"))
        r3.addWidget(b_char)
        sv.addLayout(r3)
        lay.addWidget(studio)
        # ---- fits best (2 × 2)
        fh = QHBoxLayout()
        fh.addWidget(label("FITS BEST · MATCH FOR EACH CHARACTER", "overline"))
        fh.addStretch(1)
        self.lbl_fit_hint = label("Each play button reads that character's own line",
                                  "footnote")
        fh.addWidget(self.lbl_fit_hint)
        self.fit_head = QWidget()
        self.fit_head.setObjectName("transparent")
        self.fit_head.setLayout(fh)
        lay.addWidget(self.fit_head)
        self.fit_box = QWidget()
        self.fit_box.setObjectName("transparent")
        self.fit_grid = QGridLayout(self.fit_box)
        self.fit_grid.setContentsMargins(0, 0, 0, 0)
        self.fit_grid.setSpacing(10)
        lay.addWidget(self.fit_box)
        # ---- sounds close
        ch = QHBoxLayout()
        ch.setSpacing(8)
        ch.addWidget(label("SOUNDS CLOSE", "overline"))
        self.b_ab = button("A/B", "play", "small", tip="Hear this voice, then the closest one")
        self.b_ab.clicked.connect(self._ab)
        ch.addWidget(self.b_ab)
        ch.addStretch(1)
        self.close_head2 = QWidget()
        self.close_head2.setObjectName("transparent")
        self.close_head2.setLayout(ch)
        lay.addWidget(self.close_head2)
        self.close_row = QHBoxLayout()
        self.close_row.setSpacing(10)
        self.close_wrap = QWidget()
        self.close_wrap.setObjectName("transparent")
        self.close_wrap.setLayout(self.close_row)
        lay.addWidget(self.close_wrap)
        # ---- design tags + the two folds (as links)
        dr = QHBoxLayout()
        dr.setSpacing(6)
        dr.addWidget(label("DESIGN", "overline"))
        dr.addSpacing(4)
        dr.addWidget(self.tag_box, 1)
        self.b_edit_design = button("Edit voice design", "", "link",
                                    slot=lambda: self.design_fold.set_open(
                                        not self.design_fold.is_open()))
        self.b_ref = button("Reference recording", "", "link",
                            slot=lambda: self.ref_fold.set_open(not self.ref_fold.is_open()))
        dr.addWidget(self.b_edit_design)
        dr.addWidget(label("·", "footnote"))
        dr.addWidget(self.b_ref)
        lay.addLayout(dr)
        # the folds: the design fields (and the rest of the editor), the recording
        self.design_fold.head.hide()
        lay.addWidget(self.design_fold)
        self.ref_fold = None
        for w in list(holder):
            if w is self.design_fold or w in (self.tag_box, self.close_box, self.used_box,
                                              self.lbl_unused, self.b_use):
                continue
            if w is self.lbl_personality:              # who she is: atop the design fold
                self.design_fold.body.layout().insertWidget(0, w)
                continue
            w.hide()                                   # (headings the card replaces)
        for w in self.design_fold.body.findChildren(QPushButton):
            if w.text() == "Preview":
                w.hide()
        from .components import CollapsibleSection
        for sec in self.design_fold.body.findChildren(CollapsibleSection):
            if sec._title == "Reference recording":
                self.ref_fold = sec
        if self.ref_fold is not None:
            self.ref_fold.setParent(None)
            self.ref_fold.head.hide()
            lay.addWidget(self.ref_fold)
        for w in (self.tag_box, self.close_box, self.close_head, self.used_box,
                  self.lbl_unused):
            w.setParent(self)                        # (kept for their data)
            w.hide()
        self.tag_box.setParent(None)
        dr.insertWidget(2, self.tag_box, 1)
        self.tag_box.show()
        # mood + compare rows in the fold are replaced by the card's own
        for w in self.design_fold.body.findChildren(QPushButton):
            if w.text() in ("Standard line", "Character sample"):
                w.hide()
        self.cb_mood.hide()
        # ---- footer
        foot = QFrame()
        foot.setObjectName("studioFoot")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(0, 12, 0, 0)
        fl.setSpacing(8)
        self.lbl_foot = ElidedLabel("", "soft")
        fl.addWidget(self.lbl_foot, 1)
        self.b_prepare.setObjectName("")
        self.b_prepare.setParent(None)
        fl.addWidget(self.b_prepare)
        self.b_use.setParent(None)
        fl.addWidget(self.b_use)
        lay.addWidget(foot)

    def _fit_name(self, _t=None):
        """The name field is as wide as the name (the row's chips follow it)."""
        self.ed_name.ensurePolished()
        w = self.ed_name.fontMetrics().horizontalAdvance(self.ed_name.text() or "Name")
        self.ed_name.setFixedWidth(max(80, min(320, w + 28)))

    def _voice_volume(self, i: int):
        v = VOICE_VOLUMES[max(0, min(len(VOICE_VOLUMES) - 1, i))]
        self.lbl_vvol.setText(f"{round(v * 100)}%")
        self._emit({"volume": None if v == 1.0 else v})

    def _step_speed(self, d: int):
        i = max(0, min(self.cb_speed.count() - 1, self.cb_speed.currentIndex() + d))
        self.cb_speed.setCurrentIndex(i)

    def _ab(self):
        self.preview.emit(self.pid)
        near = getattr(self, "_near", [])
        if near:
            self.preview_other.emit(near[0][0]["id"])

    def set_mood_states(self, states: dict):
        """{mood: True made / "making" / False}: a dot on each mood pill."""
        made = 0
        for mood, b in self.mood_btns.items():
            st = states.get(mood) if mood else True
            role = "OK" if st is True else "WARN" if st == "making" else "BORDER_HOVER"
            from .components import dot_icon
            b.setIcon(dot_icon(role, 8))
            made += bool(mood) and st is True
        n = sum(1 for m in self.mood_btns if m)
        if states:
            self.lbl_moods.setText(f"{made} of {n} made")
            self.lbl_moods.setToolTip("Mood voices are made the first time they're needed "
                                      "(or now, in quiet time: Prepare voice)")

    def _fit_card(self, name: str, rec: dict, pct: int, why: list, now: str) -> QFrame:
        card = QFrame()
        card.setObjectName("fitCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        shown = "Narrator" if name == "__narrator__" else name
        play = icon_button("play", f"Hear this voice read {shown}'s line",
                           lambda _=False: self.hear_for.emit(self.pid, name), size=11)
        play.setObjectName("roundSoftSm")
        play.setIcon(theme.icon("play", "ACCENT_TEXT", 11))
        play.setFixedSize(28, 28)
        top.addWidget(play)
        col = QVBoxLayout()
        col.setSpacing(0)
        nr = QHBoxLayout()
        nr.setSpacing(6)
        from .components import GenderMark
        nr.addWidget(GenderMark(rec.get("gender", "unknown"), 9))
        nr.addWidget(ElidedLabel(shown, "fitName"), 1)
        col.addLayout(nr)
        col.addWidget(ElidedLabel(now, "footnote"))
        top.addLayout(col, 1)
        pv = QVBoxLayout()
        pv.setSpacing(0)
        num = label(f"{pct}%", "fitPct")
        num.setProperty("tone", "ok" if pct >= 80 else "warn" if pct >= 60 else "")
        num.setAlignment(Qt.AlignRight)
        pv.addWidget(num)
        m = label("match", "footnote")
        m.setAlignment(Qt.AlignRight)
        pv.addWidget(m)
        top.addLayout(pv)
        v.addLayout(top)
        from .components import ValueBar
        bar = ValueBar(pct / 100, 4, "OK" if pct >= 80 else "WARN" if pct >= 60 else "TEXT_3")
        v.addWidget(bar)
        wr = QHBoxLayout()
        wr.setSpacing(4)
        for text, ok in why:
            c = QLabel(text)
            c.setObjectName("reasonChip")
            c.setProperty("tone", "ok" if ok else "no")
            wr.addWidget(c)
        wr.addStretch(1)
        is_now = rec.get("preset") == self.pid and not rec.get("voice_override")
        b = button("In use" if is_now else f"Use for {shown}", "", "small",
                   slot=lambda: self.assign.emit(self.pid, name))
        b.setEnabled(not is_now)
        wr.addWidget(b)
        v.addLayout(wr)
        return card

    def _close_card(self, q: dict, pct: int) -> QFrame:
        card = QFrame()
        card.setObjectName("closeCard")
        h = QHBoxLayout(card)
        h.setContentsMargins(10, 8, 12, 8)
        h.setSpacing(10)
        play = icon_button("play", f"Hear {q.get('name', '')}",
                           lambda _=False: self.preview_other.emit(q["id"]), size=11)
        play.setObjectName("roundSoftSm")
        play.setIcon(theme.icon("play", "ACCENT_TEXT", 11))
        play.setFixedSize(28, 28)
        h.addWidget(play)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(ElidedLabel(q.get("name", ""), "fitName"))
        d = " · ".join(x for x in (nice(q.get("age", "")).lower(),
                                   (q.get("pitch") or "").replace(" pitch", "")) if x)
        col.addWidget(ElidedLabel(d, "footnote"))
        h.addLayout(col, 1)
        h.addWidget(label(f"{pct}%", "closePct"))
        return card

    def update_fits(self, p: dict):
        """The fit cards and the close voices for p (cast_info / all_presets set by the
        view)."""
        if not hasattr(self, "fit_grid"):
            return
        while self.fit_grid.count():
            w = self.fit_grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        view = getattr(self, "view", None)
        cast = (view.cast_info if view is not None else getattr(self, "cast_info", {})) or {}
        used = (view.used if view is not None else getattr(self, "used_by_pid", {})) or {}
        scored = []
        for name, rec in cast.items():
            pct, why = fit_score(p, name, rec, used.get(p["id"], []))
            now = rec.get("_voice_name", "")
            scored.append((pct, name, rec, why, now))
        scored.sort(key=lambda t: (-t[0], -int(t[2].get("lines", 0) or 0)))
        top = scored[:4]
        for i, (pct, name, rec, why, now) in enumerate(top):
            self.fit_grid.addWidget(self._fit_card(name, rec, pct, why,
                                                   f"Now: {now}" if now else "No voice yet"),
                                    i // 2, i % 2)
        self.fit_head.setVisible(bool(top))
        self.fit_box.setVisible(bool(top))
        self._best = top[0] if top else None
        while self.close_row.count():
            it = self.close_row.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        self._near = close_scores(p, getattr(self, "all_presets", []) or [])[:3]
        for q, pct in self._near:
            self.close_row.addWidget(self._close_card(q, pct), 1)
        if self._near and len(self._near) < 3:
            self.close_row.addStretch(3 - len(self._near))
        self.close_head2.setVisible(bool(self._near))
        self.close_wrap.setVisible(bool(self._near))

    def _hear_mood(self, mood: str):
        for m, b in self.mood_btns.items():
            b.setChecked(m == mood)
        i = self.cb_mood.findData(mood)
        if i >= 0:
            self.cb_mood.setCurrentIndex(i)
        self._preview_kind("sample")

    def _preview_kind(self, which: str):
        self.preview_kind.emit(self.pid, which, self.cb_mood.currentData() or "")

    def set_recording(self, n, seconds: float = 0.0):
        self.ref.set_recording(n, seconds)

    def _preview(self):
        text = self.ed_sample.text().strip()
        if text:
            self.preview_text.emit(self.pid, text)
        else:
            self.preview.emit(self.pid)

    def _emit(self, changes: dict):
        if not self._loading:
            self.changed.emit(self.pid, changes)

    def set_used(self, names: list[str]):
        self.used_flow.clear()
        for n in names:
            c = chip(n, tip=f"Open {n} on the Cast page",
                     slot=lambda _=False, n=n: self.open_character.emit(n))
            self.used_flow.addWidget(c)
        studio = hasattr(self, "lbl_foot")
        self.used_box.setVisible(bool(names) and not studio)
        self.lbl_unused.setVisible(not names and not studio)

    def update_preset(self, p: dict, status="", used: list[str] | None = None):
        """status: 'ready' / 'making' / 'failed' / '' (True / False also accepted)."""
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        self._loading = True
        g = p.get("gender", "female")
        self.gbtn.get(g, self.gbtn["female"]).setChecked(True)
        self.gender_ic.setToolTip("Male voice" if g == "male" else "Female voice")
        if self.ed_name.text() != p.get("name"):
            self.ed_name.setText(p.get("name", ""))
        own = p.get("_own_name") or ""
        self.b_own_name.setText(f"Original name: {own}" if own else "")
        self.b_own_name.setVisible(bool(own))
        game_open = bool(getattr(self, "game_open", True))
        self.ed_name.setReadOnly(not game_open)
        self.ed_name.setToolTip("Rename this voice in this game (other games keep its name)"
                                if game_open else "Open a game to rename its voices")
        self.b_delete.setEnabled(game_open)
        self.b_delete.setToolTip("Remove this voice from this game (other games keep it)"
                                 if game_open else "Open a game to remove voices from it")
        self.lbl_made_for.setText("Made for this game" if p.get("_made_here") else
                                  "Made by AI")
        self.lbl_made_for.setToolTip("AI casting created this voice for a character")
        self.lbl_made_for.setVisible(bool(p.get("ai_made")))
        for cb, key in ((self.cb_age, "age"), (self.cb_pitch, "pitch"),
                        (self.cb_accent, "accent"), (self.cb_style, "style"),
                        (self.cb_vibe, "vibe")):
            i = cb.findData(p.get(key, ""))
            if i >= 0:
                cb.setCurrentIndex(i)
        i = self.cb_cat.findData(category_of(p))
        if i >= 0:
            self.cb_cat.setCurrentIndex(i)
        if not self.ed_best.hasFocus():
            self.ed_best.setText(", ".join(best_for(p)))
        text, tone, tip = STATUS.get(status, STATUS[""])
        self.badge.setText(text)
        set_tone(self.badge, tone)
        self.badge.setToolTip(tip)
        self.b_retry.setVisible(status == "failed")
        note = p.get("note") or ""
        self.lbl_note.setText(voices.instruct(p) + (f"  ·  {note}" if note else ""))
        i = self.cb_speed.findData(float(p.get("speed") or 1.0))
        self.cb_speed.setCurrentIndex(i if i >= 0 else self.cb_speed.findData(1.0))
        if hasattr(self, "lbl_speed"):
            self.lbl_speed.setText(f"{float(self.cb_speed.currentData() or 1.0):.2f}×")
        if hasattr(self, "sl_vvol"):
            vol = float(p.get("volume") or 1.0)
            k = min(range(len(VOICE_VOLUMES)), key=lambda j: abs(VOICE_VOLUMES[j] - vol))
            self.sl_vvol.setValue(k)
            self.lbl_vvol.setText(f"{round(VOICE_VOLUMES[k] * 100)}%")
        self.b_fav.setChecked(bool(getattr(self, "fav", False)))
        self.b_fav.setIcon(theme.icon("star", "ACCENT_TEXT" if self.b_fav.isChecked() else
                                      "TEXT_2", 16, active="ACCENT_TEXT"))
        summary = identity_summary(p)
        self.lbl_personality.setText((note or "Your own voice.")
                                     + (f"\n{summary}" if summary else ""))
        speed = float(p.get("speed") or 1.0)
        pace = ("normal pace" if abs(speed - 1) < 0.01 else
                f"{'slower' if speed < 1 else 'faster'} pace ({speed:g}×)")
        self.lbl_sound.setText(", ".join(x for x in (p.get("texture"), nice_pitch(p), pace)
                                         if x).capitalize())
        sample = VIBE_SAMPLES.get(p.get("id") or "") or VIBE_SAMPLES.get(p.get("vibe") or "")
        self.lbl_sample.setText(f"Sample: “{sample}”" if sample else "")
        self.lbl_sample.setVisible(bool(sample))
        self.lbl_backend.setText(identity(p, status, getattr(self, "backend", "")))
        self.ref.set_preset(p)
        near = close_to(p, getattr(self, "all_presets", []) or [])
        self.lbl_close.setText(f"Sounds close to {', '.join(near)}: same delivery and "
                               "accent, one setting apart. Listen to both before choosing."
                               if near else "")
        self.lbl_close.setVisible(bool(near))
        self.b_prepare.setVisible(status in ("", "failed"))
        if hasattr(self, "tag_flow"):               # the drawer's chips
            # (the chips say gender, age, pitch, accent: the line saying the same in
            # words, cut off with "…", isn't needed)
            self.lbl_note.setVisible(False)
            self.tag_flow.clear()
            tier = TIERS.get(p.get("tier", ""))
            if tier:
                tb = label(CATEGORY[category_of(p)]["title"] if category_of(p) in CATEGORY
                           else tier, "badge")
                tb.setToolTip(f"{tier}: {CATEGORY.get(category_of(p), {}).get('kind', '')}")
                self.tag_flow.addWidget(tb)
            for t in (p.get("gender", ""), nice(p.get("age", "")).lower(),
                      nice(p.get("pitch", "")).lower(),
                      nice(p.get("accent", "").replace(" accent", "")).lower()):
                if t:
                    self.tag_flow.addWidget(label(t, "badge"))
            self.close_flow.clear()
            for n in near:
                self.close_flow.addWidget(label(n, "badge"))
            self.close_box.setVisible(bool(near))
            self.close_head.setVisible(bool(near))
        if used is not None:
            self.set_used(used)
        self.gender_ic.set_gender(g)
        if hasattr(self, "lbl_speed"):
            self.lbl_speed.setText(f"{float(self.cb_speed.currentData() or 1.0):.2f}×")
            view = getattr(self, "view", None)
            users = ((view.used if view is not None else getattr(self, "used_by_pid", {}))
                     or {}).get(p["id"], [])
            self.lbl_usage.setText(("Used by " + ", ".join(users[:2]) +
                                    (f" +{len(users) - 2}" if len(users) > 2 else ""))
                                   if users else "Not used in this game")
            self.lbl_engine.setText(getattr(self, "backend", "") or "VoiceStudio")
            self.lbl_engine.setToolTip(self.lbl_backend.text())
            self.update_fits(p)
            best = getattr(self, "_best", None)
            self.lbl_foot.setText(
                ("Used by " + ", ".join(users) if users else "Not used by anyone yet")
                + (f" · best fit is {'Narrator' if best[1] == '__narrator__' else best[1]} "
                   f"({best[0]}%)" if best else ""))
        self._loading = False


def identity(p: dict, status: str = "", backend: str = "") -> str:
    """What this voice really is in the TTS backend, in one line."""
    engine = backend or "VoiceStudio"
    ref = active_ref(p)
    if ref:
        how = (f"{engine} clone of its bundled reference take: {ref['source']}"
               if str(ref.get("file", "")).startswith("asset:")
               else f"{engine} clone of a real recording: {ref['source']}")
    else:
        how = (f"{engine} clone of a designed voice: {voices.instruct(p) or 'any voice'}, "
               f"seed {p.get('seed')}")
    made = {"ready": "saved in VoiceStudio", "making": "being made now",
            "failed": "couldn't be made"}.get(status, "not made yet")
    return (f"{how} ({made}). Without VoiceStudio a Windows voice of the same "
            "gender reads instead.")


def nice_pitch(p: dict) -> str:
    return (p.get("pitch") or "").replace(" pitch", " voice")


def _field(text: str, w: QWidget) -> QWidget:
    """A form field: its label over its control."""
    box = QWidget()
    box.setObjectName("transparent")
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)
    v.addWidget(label(text, "muted"))
    v.addWidget(w)
    return box


# the studio's volume steps for a voice (as the Cast drawer's, a little wider)
VOICE_VOLUMES = (0.5, 0.7, 0.85, 1.0, 1.15, 1.3, 1.5, 1.75)

# status -> (badge text, tone, tooltip)
STATUS = {
    "ready": ("Ready", "ok", "Saved in VoiceStudio: lines start at once"),
    "making": ("Generating…", "warn", "VoiceStudio is making this voice now"),
    "failed": ("Failed", "danger", "VoiceStudio couldn't make a clean version of this voice"),
    "": ("Not made", "", "Not made yet: it's made the first time a character uses it (a few "
                         "seconds, once)"),
}


VOICE_TILE = (224, 150)            # Voices gallery tile (w, h)
VOICE_ROW_H = 58                   # Voices list row (the canvas list)


def fit_score(p: dict, name: str, rec: dict, users: list[str]) -> tuple[int, list]:
    """How well voice p suits a character, 5–99, and why: [(reason, ok)]. From what the
    app knows: the character's gender and role, the voice's group and "best for", and
    whether someone else already speaks with it."""
    score, why = 60, []
    g = rec.get("gender", "unknown")
    if g in ("male", "female"):
        ok = p.get("gender") == g
        score += 22 if ok else -45
        why.append((g.capitalize() if ok else f"Not {g}", ok))
    role = (rec.get("role") or "").strip()
    if role:
        want = category_for_role(role, g)
        ok = role.lower() in [r.lower() for r in best_for(p)] or (want and category_of(p) == want)
        score += 14 if ok else -6
        why.append((f"{role} role" if ok else f"Not a {role} voice", bool(ok)))
    others = [u for u in users if u != ("Narrator" if name == "__narrator__" else name)]
    if others:
        score -= 14
        why.append((f"Used by {others[0]}", False))
    else:
        score += 4
        why.append(("Free in this game", True))
    if p.get("style") == "whisper":
        score -= 4
    return max(5, min(99, score)), why[:3]


def close_scores(p: dict, presets: list[dict]) -> list[tuple[dict, int]]:
    """The voices close to p (presets.close_to), each with how alike: measured alike
    95%, one setting apart 85%, none apart 92%."""
    names = set(close_to(p, presets))
    out = []
    for q in presets:
        if q.get("id") == p.get("id") or q.get("name") not in names:
            continue
        if frozenset((p.get("id"), q.get("id"))) in MEASURED_ALIKE:
            pct = 95
        else:
            diff = sum(q.get(k) != p.get(k) for k in ("age", "pitch", "style"))
            pct = 92 if diff == 0 else 85 - 7 * (diff - 1)
        out.append((q, pct))
    out.sort(key=lambda t: -t[1])
    return out
MAKE_KEY = "__make_from_character__"


class MakeVoiceTile(QFrame):
    """The last card of the gallery: make a new voice from a character's AI profile."""

    def __init__(self, menu):
        super().__init__()
        self.setObjectName("makeTile")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedSize(*VOICE_TILE)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(6)
        v.addWidget(IconLabel("wand-sparkles", "ACCENT", 20))
        v.addWidget(label("Make a voice from a character", "strong"))
        v.addWidget(label("Uses their AI profile to design a new voice", "footnote", wrap=True))
        v.addStretch(1)
        b = button("Pick a character…", "users")
        b.clicked.connect(lambda: menu(b))
        v.addWidget(b, 0, Qt.AlignLeft)


class _MiniWave(QWidget):
    """A small, still waveform: each voice's own shape (from its id)."""

    def __init__(self, key: str, tone: str):
        super().__init__()
        import hashlib
        self.setFixedHeight(26)
        h = hashlib.md5(key.encode("utf-8")).digest()
        self.amp = [0.2 + (h[i % len(h)] / 255) * 0.8 for i in range(40)]
        self.tone = tone

    def paintEvent(self, _e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter
        p = QPainter(self)
        col = QColor(theme.resolve(self.tone))
        col.setAlphaF(0.45)
        n = max(8, (self.width() + 2) // 5)
        for i in range(n):
            a = self.amp[i % len(self.amp)]
            bh = max(3.0, a * self.height())
            p.fillRect(QRectF(i * 5, (self.height() - bh) / 2, 3, bh), col)


class VoiceTile(QFrame):
    """A voice in the gallery: ▶, its name and what it's like, a ★, its own little
    waveform, who uses it in this game, and its state (AI, Current, Ready / Failed…)."""

    def __init__(self, view: "PresetsView", p: dict, status: str):
        super().__init__()
        self.setObjectName("voiceTile")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedSize(*VOICE_TILE)
        pid = p["id"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        play = icon_button("play", f"Hear {p.get('name', 'this voice')}",
                           lambda _=False: view.preview.emit(pid), size=14)
        play.setObjectName("roundSoft")              # (fifty solid pink circles: too loud)
        from . import theme as _t
        play.setIcon(_t.icon("play", "ACCENT", 14))
        play.setFixedSize(36, 36)
        top.addWidget(play, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        g = p.get("gender")
        pitch = nice(p.get('pitch', '')).lower().replace(" pitch", "")
        accent = nice(p.get('accent', '').replace(' accent', '')).lower()   # ("any": nothing)
        sub = " · ".join(x for x in (pitch, accent) if x)      # "low · american"
        self.t = ElidedLabel(p.get("name", ""), "strong")
        self.s = ElidedLabel(sub, "footnote")
        self.s.setToolTip(p.get("note") or sub)
        col.addWidget(self.t)
        col.addWidget(self.s)
        top.addLayout(col, 1)
        self.star = icon_button("star", "Add to favourites", checkable=True, size=14)
        on = pid in view.favorites
        self.star.setChecked(on)
        view._paint_star(self.star, on)
        self.star.toggled.connect(lambda v: view.favorite.emit(pid, v))
        view._stars[pid] = self.star
        top.addWidget(self.star, 0, Qt.AlignTop)
        lay.addLayout(top)
        lay.addWidget(_MiniWave(pid, "TEXT_3"))       # decoration: quiet, not the accent
        foot = QHBoxLayout()
        foot.setSpacing(6)
        users = view.used.get(pid, [])
        if users:
            who = users[0] if len(users) == 1 else f"{users[0]} +{len(users) - 1}"
            u = ElidedLabel(f"{who} uses this", "usedBy")
            u.setToolTip("Used by " + ", ".join(users))
        else:
            u = label("Not used in this game", "footnote")
        foot.addWidget(u, 1)
        if p.get("ai_made"):
            ai = label("AI", "pill")
            set_tone(ai, "accent")
            ai.setToolTip("Made by AI casting" + (" for this game" if p.get("_made_here")
                                                  else ""))
            foot.addWidget(ai)
        cur_pid, who = view.current_for
        if who and cur_pid == pid:
            pill = label("Current", "pill")
            set_tone(pill, "accent")
            pill.setToolTip(f"{who}'s voice (the character selected on the Cast page)")
            foot.addWidget(pill)
        text, tone, tip = STATUS.get(status, STATUS[""])
        badge = label("Generating…" if status == "making" else text, "pill")
        set_tone(badge, tone)
        badge.setToolTip(tip)
        badge.setVisible(status != "ready")        # (only a state worth seeing)
        foot.addWidget(badge)
        if status == "failed":
            foot.addWidget(icon_button("refresh-cw", f"Try making {p.get('name', 'this voice')} "
                                       "again", lambda _=False: view.retry.emit(pid), size=14))
        lay.addLayout(foot)
        if p.get("_own_name"):
            self.t.setToolTip(f"Renamed in this game (its own name: {p['_own_name']})")
        self.trail = foot          # (ListRow's API)


class VoiceItem(QFrame):
    """A voice in the canvas list: ▶, the gender as a shape, its name (★ when a
    favourite), who uses it, the character it fits best (match %), and its state."""

    def __init__(self, view: "PresetsView", p: dict, status: str):
        super().__init__()
        self.setObjectName("voiceItem")
        self.setAttribute(Qt.WA_StyledBackground, True)
        pid = p["id"]
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 7, 10, 7)
        h.setSpacing(10)
        play = icon_button("play", f"Hear {p.get('name', 'this voice')}",
                           lambda _=False: view.preview.emit(pid), size=11)
        play.setObjectName("roundSoftSm")
        play.setIcon(theme.icon("play", "ACCENT_TEXT", 11))
        play.setFixedSize(30, 30)
        h.addWidget(play)
        col = QVBoxLayout()
        col.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(6)
        from .components import GenderMark
        top.addWidget(GenderMark(p.get("gender", "female"), 8), 0, Qt.AlignVCenter)
        self.t = ElidedLabel(p.get("name", ""), "itemName")
        top.addWidget(self.t, 1)
        col.addLayout(top)
        users = view.used.get(pid, [])
        self.s = ElidedLabel(("Used by " + _users_text(users)) if users else "Not used",
                             "usedBy" if users else "footnote")
        if users:
            self.s.setToolTip("Used by " + ", ".join(users))
        col.addWidget(self.s)
        h.addLayout(col, 1)
        fit = view.best_fit(p)
        if fit:
            pct, who = fit
            f = label(f"{who} {pct}%", "fitTag")
            f.setToolTip(f"Fits {who} best ({pct}% match)")
            h.addWidget(f)
        self.trail = QHBoxLayout()
        self.trail.setSpacing(4)
        if p.get("ai_made"):
            ai = label("AI", "pill")
            set_tone(ai, "accent")
            ai.setToolTip("Made by AI casting" + (" for this game" if p.get("_made_here")
                                                  else ""))
            self.trail.addWidget(ai)
        cur_pid, who_ = view.current_for
        if who_ and cur_pid == pid:
            pill = label("Current", "pill")
            set_tone(pill, "accent")
            pill.setToolTip(f"{who_}'s voice (the character selected on the Cast page)")
            self.trail.addWidget(pill)
        if status not in ("ready", ""):
            text, tone, tip = STATUS.get(status, STATUS[""])
            badge = label("Making" if status == "making" else text, "pill")
            set_tone(badge, tone)
            badge.setToolTip(tip)
            self.trail.addWidget(badge)
        if status == "failed":
            self.trail.addWidget(icon_button("refresh-cw", f"Try making {p.get('name', '')} "
                                             "again", lambda _=False: view.retry.emit(pid),
                                             size=13))
        self.star = icon_button("star", "Add to favourites", checkable=True, size=13)
        on = pid in view.favorites
        self.star.setChecked(on)
        view._paint_star(self.star, on)
        self.star.toggled.connect(lambda v: view.favorite.emit(pid, v))
        view._stars[pid] = self.star
        self.trail.addWidget(self.star)
        h.addLayout(self.trail)
        if p.get("_own_name"):
            self.t.setToolTip(f"Renamed in this game (its own name: {p['_own_name']})")


class MakeVoiceRow(QFrame):
    """The list's last row: a new voice from a character's AI profile."""

    def __init__(self, menu):
        super().__init__()
        self.setObjectName("voiceItem")
        self.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 7, 10, 7)
        h.setSpacing(10)
        h.addWidget(IconLabel("wand-sparkles", "ACCENT_TEXT", 16))
        h.addWidget(ElidedLabel("Make a voice from a character", "itemName"), 1)
        b = button("Pick…", "", "small")
        b.clicked.connect(lambda: menu(b))
        h.addWidget(b)


class SimpleRow(QFrame):
    """A plain list row (an icon, a title, a line of text, an optional button)."""

    def __init__(self, icon: str, title: str, sub: str, btn: QPushButton | None = None):
        super().__init__()
        self.setObjectName("voiceItem")
        self.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 7, 10, 7)
        h.setSpacing(10)
        h.addWidget(IconLabel(icon, "ACCENT_TEXT", 16))
        col = QVBoxLayout()
        col.setSpacing(1)
        self.t = ElidedLabel(title, "itemName")
        self.s = ElidedLabel(sub, "footnote")
        col.addWidget(self.t)
        col.addWidget(self.s)
        h.addLayout(col, 1)
        if btn is not None:
            h.addWidget(btn)
        self.trail = h


# ---------------------------------------------------- your own VoiceStudio voices
VS_KEY = "vs:"                          # gallery keys of your VoiceStudio voices: "vs:<id>"
VS_EMPTY_KEY = "__no_vs_voices__"


def _users_text(users: list[str]) -> str:
    if not users:
        return ""
    return users[0] if len(users) == 1 else f"{users[0]} +{len(users) - 1}"


class VsEmptyTile(QFrame):
    """The "My VoiceStudio" tab with nothing in it: how to get a voice here."""

    def __init__(self, refresh):
        super().__init__()
        self.setObjectName("makeTile")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedSize(*VOICE_TILE)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(6)
        v.addWidget(IconLabel("audio-lines", "ACCENT", 20))
        v.addWidget(label("No VoiceStudio voices yet", "strong"))
        v.addWidget(label("Make one in VoiceStudio (it must be running), then Refresh",
                          "footnote", wrap=True))
        v.addStretch(1)
        b = button("Refresh", "refresh-cw", tip="Load your VoiceStudio voices again",
                   slot=lambda _=False: refresh())
        v.addWidget(b, 0, Qt.AlignLeft)


class UserVoiceTile(QFrame):
    """One of your own VoiceStudio voices in the gallery: ▶, its name, who uses it in
    this game, and Use for…"""

    def __init__(self, view: "PresetsView", p: dict):
        super().__init__()
        self.setObjectName("voiceTile")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedSize(*VOICE_TILE)
        pid, name = p["id"], p.get("name") or p["id"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        play = icon_button("play", f"Hear {name}",
                           lambda _=False: view.vs_preview.emit(pid), size=14)
        play.setObjectName("roundSoft")
        play.setIcon(theme.icon("play", "ACCENT", 14))
        play.setFixedSize(36, 36)
        top.addWidget(play, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.t = ElidedLabel(name, "strong")
        self.s = ElidedLabel("Your VoiceStudio voice", "footnote")
        col.addWidget(self.t)
        col.addWidget(self.s)
        top.addLayout(col, 1)
        lay.addLayout(top)
        lay.addWidget(_MiniWave(pid, "TEXT_3"))
        foot = QHBoxLayout()
        foot.setSpacing(6)
        users = view.vs_used.get(pid, [])
        if users:
            u = ElidedLabel(f"{_users_text(users)} uses this", "usedBy")
            u.setToolTip("Used by " + ", ".join(users))
        else:
            u = ElidedLabel("Not used yet", "footnote")
            u.setToolTip("No character of this game uses it")
        foot.addWidget(u, 1)
        self.b_use = button("Use for…", "users", "ghost",
                            tip=f"Give {name} to one of this game's characters")
        self.b_use.clicked.connect(lambda: view.vs_use_for.emit(
            pid, self.b_use.mapToGlobal(self.b_use.rect().bottomLeft())))
        self.b_use.setEnabled(view.game_open)
        foot.addWidget(self.b_use)
        lay.addLayout(foot)
        self.trail = foot


class UserVoiceCard(QWidget):
    """The drawer for one of your VoiceStudio voices. VN Reader never edits or deletes
    them: that's done in VoiceStudio."""

    def __init__(self, view: "PresetsView", p: dict):
        super().__init__()
        pid, name = p["id"], p.get("name") or p["id"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(label(name, "title"))
        lay.addWidget(label("Your own voice, made in VoiceStudio", "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        b_hear = button("Hear it", "play", "primary",
                        slot=lambda _=False: view.vs_preview.emit(pid))
        self.b_use = button("Use for a character…", "users")
        self.b_use.clicked.connect(lambda: view.vs_use_for.emit(
            pid, self.b_use.mapToGlobal(self.b_use.rect().bottomLeft())))
        self.b_use.setEnabled(view.game_open)
        row.addWidget(b_hear)
        row.addWidget(self.b_use)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(section("Used in this game"))
        users = view.vs_used.get(pid, [])
        self.lbl_users = label(", ".join(users) if users else
                               "No character of this game uses it yet", "", wrap=True)
        lay.addWidget(self.lbl_users)
        lay.addStretch(1)
        lay.addWidget(label("Rename or delete it in VoiceStudio: VN Reader only uses it.",
                            "footnote", wrap=True))


class PresetsView(QWidget):
    changed = Signal(str, dict)
    reroll = Signal(str)
    preview = Signal(str)
    preview_text = Signal(str, str)
    duplicate = Signal(str)
    delete = Signal(str)
    add = Signal(str)              # gender
    reset = Signal()
    retry = Signal(str)
    open_character = Signal(str)
    favorite = Signal(str, bool)
    use_for = Signal(str, object)
    prepare = Signal(str)

    preview_kind = Signal(str, str, str)
    ref_script = Signal(str, object)
    ref_action = Signal(str, str, int)
    sort_changed = Signal(str)
    used_filter_changed = Signal(str)      # "all" | "used" | "unused"
    restore = Signal(str)                  # put a removed voice back in this game
    remove_many = Signal(list)             # remove these voices from this game
    make_from_character = Signal(str)      # a new voice from this character's profile
    vs_preview = Signal(str)               # hear your VoiceStudio voice (its profile id)
    vs_use_for = Signal(str, object)       # give it to a character (id, menu position)
    vs_refresh = Signal()                  # load your VoiceStudio voices again
    assign = Signal(str, str)              # preset id, character: give them this voice
    hear_for = Signal(str, str)            # preset id, character: their own line
    cast_needed = Signal()                 # "N characters need a voice › Cast them"
    undo = Signal()                        # the header's Undo (the last change to a voice)

    # The library's filter chips: All, the six groups, ★, your VoiceStudio voices
    # (gender is a separate toggle)
    FILTERS = [("all", "All")] + [(c["key"], c["title"]) for c in CATEGORIES] + \
        [("fav", "Favourites"), ("mine", "My VoiceStudio")]
    GENDERS = [("any", "Any gender"), ("female", "Female"), ("male", "Male")]
    USED = [("all", "All voices"), ("used", "Used here"), ("unused", "Not used")]

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.md = MasterDetail("Search: name, personality, 'tsundere', 'breathy'…",
                               ("audio-lines", "Pick a voice",
                                "Choose a voice to hear it and edit it."))
        # The canvas "Voices · studio + match %": a grouped list, the studio beside it.
        self.md.list_mode(340, VOICE_ROW_H)
        self.cast_info: dict[str, dict] = {}       # this game's characters (the window)
        self.mood_states_of = None                 # fn(pid) -> {mood: state} (the window)
        self.needs: list[str] = []                 # characters with no voice yet
        # Library (the list + studio) or Cast a character (ranked voices for one of them)
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(self.md)
        self.cast_panel = CastPanel(self)
        self.mode_stack.addWidget(self.cast_panel)
        lay.addWidget(self.mode_stack)
        self.favorites: set[str] = set()
        self.backend = ""                      # "VoiceStudio · OmniVoice"
        self.filter = "all"
        chips = QWidget()
        chips.setObjectName("transparent")
        flow = FlowLayout(chips, spacing=4)
        self.filter_chips = {}
        for key, title in self.FILTERS:
            tip = {"all": "Show every voice",
                   "mine": "Only the voices you made yourself in VoiceStudio"}.get(
                key, f"Show {title.lower()} voices")
            c = chip(title.replace("&", "&&"), checkable=True,       # (& is a mnemonic)
                     tip=tip, slot=lambda _=False, k=key: self.set_filter(k))
            c.setAccessibleName(title)
            self.filter_chips[key] = c
            flow.addWidget(c)
        self.filter_chips["all"].setChecked(True)
        for key, c in self.filter_chips.items():   # short names, as on the board
            short = {"Character Personalities": "Personalities",
                     "Male Voices": "Male voices",
                     "NPC & Professional": "NPC"}.get(c.accessibleName())
            short = short or c.accessibleName().split(" & ")[0]
            c.setText(short.replace("&", "&&"))
            c.setProperty("round", True)
        self.chip_used = chip("Used here", checkable=True,
                              tip="Only the voices this game's characters use",
                              slot=lambda on: self.set_used_mode("used" if on else "all",
                                                                 emit=True))
        self.chip_used.setProperty("round", True)
        # groups | your picks: a divider between the two kinds of filter
        sep = QFrame()
        sep.setObjectName("vline")
        sep.setFixedHeight(18)
        flow.removeWidget(self.filter_chips["fav"])
        flow.removeWidget(self.filter_chips["mine"])
        flow.addWidget(sep)
        flow.addWidget(self.filter_chips["fav"])
        flow.addWidget(self.chip_used)
        flow.addWidget(self.filter_chips["mine"])
        self.md.left_layout.insertWidget(1, chips)
        chips.hide()                       # (the groups: the header's ⋯ › Show)
        self._group_chips = chips
        # Gender (combines with a group) and sort order.
        self.gender = "any"
        self.sort = "category"
        opts = QHBoxLayout()
        opts.setContentsMargins(0, 0, 0, 0)
        opts.setSpacing(4)
        self.gender_chips = {}
        for key, title in self.GENDERS:
            c = chip(title, checkable=True, tip=f"Show {title.lower()} voices" if key != "any"
                     else "Female and male voices",
                     slot=lambda _=False, k=key: self.set_gender(k))
            c.setAccessibleName(title)
            self.gender_chips[key] = c
            opts.addWidget(c)
        self.gender_chips["any"].setChecked(True)
        for c in self.gender_chips.values():
            c.hide()                                     # (the drop-down below shows it)
        self.cb_gender = QComboBox()
        for key, title in self.GENDERS:
            self.cb_gender.addItem(title, key)
        self.cb_gender.setAccessibleName("Gender")
        self.cb_gender.currentIndexChanged.connect(
            lambda _i: self.set_gender(self.cb_gender.currentData()))
        opts.addWidget(self.cb_gender)
        self.cb_used = QComboBox()
        for key, title in self.USED:
            self.cb_used.addItem(title, key)
        self.cb_used.setAccessibleName("Used in this game")
        self.cb_used.currentIndexChanged.connect(
            lambda _i: self.set_used_mode(self.cb_used.currentData(), emit=True))
        opts.addWidget(self.cb_used)
        opts.addStretch(1)
        self.cb_sort = QComboBox()
        self.cb_sort.addItem("By group", "category")
        self.cb_sort.addItem("By name", "name")
        self.cb_sort.setToolTip("Sort the voices")
        self.cb_sort.setAccessibleName("Sort")
        self.cb_sort.currentIndexChanged.connect(
            lambda _=0: self.set_sort(self.cb_sort.currentData(), emit=True))
        opts.addWidget(self.cb_sort)
        box = QWidget()
        box.setObjectName("transparent")
        box.setLayout(opts)
        self.md.left_layout.insertWidget(2, box)
        box.hide()                                  # (gender, sort: the header's ⋯)
        # Used by this game's characters, or not (and the voices removed from this game).
        self.used_mode = "all"
        urow = QHBoxLayout()
        urow.setContentsMargins(0, 0, 0, 0)
        urow.setSpacing(4)
        self.used_chips = {}
        tips = {"all": "Every voice this game can use",
                "used": "Voices a character of this game uses",
                "unused": "Voices no character of this game uses"}
        for key, title in self.USED:
            c = chip(title, checkable=True, tip=tips[key],
                     slot=lambda _=False, k=key: self.set_used_mode(k, emit=True))
            c.setAccessibleName(title)
            self.used_chips[key] = c
            urow.addWidget(c)
        self.used_chips["all"].setChecked(True)
        urow.addStretch(1)
        # ★ first: favourites at the top of each group
        self.fav_first = False
        self.chip_favfirst = chip("first", checkable=True,
                                  tip="Your favourite voices first in each group",
                                  slot=lambda on: self.set_fav_first(on))
        self.chip_favfirst.setIcon(theme.icon("star", "TEXT_2", 13, active="ACCENT_TEXT"))
        self.chip_favfirst.setProperty("round", True)
        urow.addWidget(self.chip_favfirst)
        self.b_removed = chip("Removed", tip="Voices removed from this game: put one back",
                              slot=lambda _=False: self._removed_menu())
        self.b_removed.hide()
        opts.insertWidget(opts.count() - 1, self.b_removed)    # beside the sort
        ubox = QWidget()
        ubox.setObjectName("transparent")
        ubox.setLayout(urow)
        self.md.left_layout.insertWidget(3, ubox)
        for c in self.used_chips.values():
            c.setProperty("round", True)
        self.used_chips["used"].setText("Used")
        # The characters who still need a voice (the canvas card over the list).
        self.need = QFrame()
        self.need.setObjectName("needCard")
        nl = QHBoxLayout(self.need)
        nl.setContentsMargins(10, 8, 12, 8)
        nl.setSpacing(10)
        nl.addWidget(IconLabel("triangle-alert", "WARN_TEXT", 15))
        ncol = QVBoxLayout()
        ncol.setSpacing(0)
        self.lbl_need = ElidedLabel("", "attTitle")
        self.lbl_need_who = ElidedLabel("", "footnote")
        ncol.addWidget(self.lbl_need)
        ncol.addWidget(self.lbl_need_who)
        nl.addLayout(ncol, 1)
        b_cast = button("Cast them", "", "link",
                        tip="Open them on the Cast page to pick their voices",
                        slot=lambda: self.cast_needed.emit())
        nl.addWidget(b_cast)
        self.need.hide()
        self.md.left_layout.insertWidget(1, self.need)
        self.b_remove_unused = button("Remove these voices from this game", "trash-2", "ghost",
                                      tip="Every voice shown here (none of this game's "
                                          "characters uses them). Other games keep them.",
                                      slot=self._remove_shown)
        self.b_remove_unused.hide()
        self.md.left_layout.insertWidget(4, self.b_remove_unused)
        self.lbl_count = label("", "footnote")
        self.md.add_footer(self.lbl_count)
        self.md.filtered.connect(self._show_count)
        self.names: dict[str, str] = {}               # this game's own names for voices
        self.removed: list[dict] = []                 # voices removed from this game
        self.game_open = True
        self.game = ""
        self.md.key_filter = self._keep
        self.cards: dict[str, PresetCard] = {}
        self._presets: dict[str, dict] = {}
        self._status: dict[str, str] = {}
        self.used: dict[str, list[str]] = {}          # preset id -> characters (this game)
        self.current_for: tuple[str, str] = ("", "")  # (preset id, character being cast)
        self.vs_voices: list[dict] = []               # your own VoiceStudio voices
        self.vs_used: dict[str, list[str]] = {}       # their profile id -> characters

    def install_toolbar(self, header):
        self.b_new = SplitButton("New voice", "plus", slot=self._new_like_current)
        self.b_new.main.setToolTip("A new voice like the selected one's gender (▾: choose)")
        self.b_new.menu.addAction(theme.icon("venus", "TEXT_2"), "New female voice",
                                  lambda: self.add.emit("female"))
        self.b_new.menu.addAction(theme.icon("mars", "TEXT_2"), "New male voice",
                                  lambda: self.add.emit("male"))
        self.b_new.main.setObjectName("primary")
        self.md.search.setPlaceholderText("Husky, british, tsundere…")   # (atop the list)
        b_more = icon_button("ellipsis", "Show a group, gender, sort, removed voices, reset")
        b_more.clicked.connect(lambda: self._toolbar_menu(b_more))
        from .components import SegmentedControl
        self.mode_seg = SegmentedControl([("library", "Library"),
                                          ("cast", "Cast a character")])
        self.mode_seg.setToolTip("Library: every voice, to hear and edit. Cast a character: "
                                 "pick a character, see the voices that suit them best")
        self.mode_seg.changed.connect(self.set_mode)
        # the last change to a voice, and Undo (the window fills it)
        self.lbl_last = ElidedLabel("", "footnote")
        self.lbl_last.setMaximumWidth(260)
        self.lbl_last.hide()
        self.b_undo = button("Undo", "rotate-ccw", "ghost", tip="Put the last change back",
                             slot=lambda: self.undo.emit())
        self.b_undo.hide()
        i = header.actions.indexOf(header.head) + 1
        header.actions.insertWidget(i, self.mode_seg)
        header.actions.insertSpacing(i + 1, 12)
        header.add(self.lbl_last, self.b_undo, self.b_new, b_more)
        self._header = header

    def set_mode(self, key: str):
        """"library" (the list + studio) or "cast" (Cast a character)."""
        key = "cast" if key == "cast" else "library"
        if hasattr(self, "mode_seg") and self.mode_seg.value() != key:
            self.mode_seg.set_value(key)
        self.mode_stack.setCurrentIndex(1 if key == "cast" else 0)
        if key == "cast":
            self.cast_panel.refresh()

    def set_last_change(self, text: str):
        """"Mira · speed 1.1×" (or "" = nothing to undo)."""
        if not hasattr(self, "lbl_last"):
            return
        self.lbl_last.setText(f"Last change: {text}" if text else "")
        self.lbl_last.setToolTip(text)
        self.lbl_last.setVisible(bool(text))
        self.b_undo.setVisible(bool(text))

    def _toolbar_menu(self, anchor):
        """The header's ⋯: gender, sort, the voices removed from this game, reset."""
        from PySide6.QtGui import QActionGroup
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.setToolTipsVisible(True)

        def radio(title, combo):
            m.addSection(title)
            grp = QActionGroup(m)
            for i in range(combo.count()):
                a = m.addAction(combo.itemText(i))
                a.setCheckable(True)
                a.setChecked(i == combo.currentIndex())
                a.triggered.connect(lambda _=False, i=i: combo.setCurrentIndex(i))
                grp.addAction(a)
        m.addSection("Show")
        grp_f = QActionGroup(m)
        for key, title in self.FILTERS:
            a = m.addAction(title.replace("★ ", ""))
            a.setCheckable(True)
            a.setChecked(key == self.filter)
            a.triggered.connect(lambda _=False, k=key: self.set_filter(k))
            grp_f.addAction(a)
        radio("Gender", self.cb_gender)
        radio("Sort", self.cb_sort)
        m.addSeparator()
        if self.removed:
            m.addAction(theme.icon("rotate-ccw", "TEXT_2"),
                        f"Removed from this game ({len(self.removed)})…",
                        self._removed_menu)
        m.addAction(theme.icon("rotate-ccw", "DANGER"), "Reset to built-in…",
                    self.reset.emit).setToolTip(
            "Replace every voice with the built-in set (asks first)")
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def set_filter(self, key: str):
        switched = (key == "mine") != (self.filter == "mine")
        self.filter = key
        for k, c in self.filter_chips.items():
            c.setChecked(k == key)
        self.md.refilter()
        if switched:
            self._select_shown()

    def _select_shown(self):
        """Into or out of your VoiceStudio voices: if the open voice isn't on this tab,
        open the first one shown, so the drawer never shows a voice from the other tab."""
        cur = self.md.current()
        if cur is not None and self._visible(cur):
            return
        first = next((it.data(Qt.UserRole) for it in
                      (self.md.list.item(i) for i in range(self.md.list.count()))
                      if it.data(Qt.UserRole) not in (None, MAKE_KEY)
                      and not it.isHidden()), None)
        if first is not None:
            self.md.select(first)

    def set_used_mode(self, key: str, emit: bool = False):
        key = key if key in ("all", "used", "unused") else "all"
        changed = key != self.used_mode
        self.used_mode = key
        for k, c in self.used_chips.items():
            c.setChecked(k == key)
        if hasattr(self, "chip_used"):
            self.chip_used.setChecked(key == "used")
        if hasattr(self, "cb_used") and self.cb_used.currentData() != key:
            self.cb_used.blockSignals(True)
            self.cb_used.setCurrentIndex(max(0, self.cb_used.findData(key)))
            self.cb_used.blockSignals(False)
        self.md.refilter()
        if changed and emit:
            self.used_filter_changed.emit(key)

    def set_game(self, game: str, names: dict[str, str], removed: list[dict]):
        """The open game ("" = none), its own voice names and the voices removed from it
        (call before load())."""
        self.game = game or ""
        self.names = dict(names or {})
        self.removed = list(removed or [])
        self.game_open = bool(game)
        n = len(self.removed)
        self.b_removed.setText(f"Removed ({n})")
        self.b_removed.setVisible(n > 0)

    def shown(self, p: dict) -> dict:
        """The voice as this game shows it: its name here (with its own name, when
        renamed) and whether it was made for this game."""
        own = self.names.get(p["id"])
        extra = {}
        if own and own != p.get("name"):
            extra = {"name": own, "_own_name": p.get("name", "")}
        if p.get("ai_made") and self.game and p.get("made_for") == self.game:
            extra["_made_here"] = True
        return {**p, **extra} if extra else p

    def _removed_menu(self):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.addSection("Removed from this game")
        for p in sorted(self.removed, key=lambda q: (q.get("name") or "").lower()):
            m.addAction(f"Restore {p.get('name', p['id'])}",
                        lambda pid=p["id"]: self.restore.emit(pid))
        m.exec(self.b_removed.mapToGlobal(self.b_removed.rect().bottomLeft()))

    def _remove_shown(self):
        ids = [k for k in self._presets if self._visible(k)]
        if ids:
            self.remove_many.emit(ids)

    def _visible(self, pid) -> bool:
        it = self.md._items.get(pid)
        return it is not None and not it.isHidden()

    def _show_count(self, shown: int, total: int):
        # Count only this tab's voices: the presets, or your VoiceStudio voices.
        mine = self.filter == "mine"
        keys = [VS_KEY + p["id"] for p in self.vs_voices] if mine else list(self._presets)
        total = len(keys)
        shown = sum(1 for k in keys if self._visible(k))
        self.lbl_count.setText(f"{shown} of {total} voices" if shown != total else
                               f"{total} voices")
        if not mine and hasattr(self, "used_chips"):     # "All 18 · Used 9 · Not used 9"
            n_used = sum(1 for k in self._presets if self.used.get(k))
            for k, n in (("all", total), ("used", n_used), ("unused", total - n_used)):
                base = {"all": "All", "used": "Used", "unused": "Not used"}[k]
                self.used_chips[k].setText(f"{base}  {n}")
        h = getattr(self, "_header", None)          # "54 voices · 9 used in this game"
        if h is not None and hasattr(h, "set_subtitle"):
            n_used = (sum(1 for p in self.vs_voices if self.vs_used.get(p["id"])) if mine
                      else sum(1 for v in self.used.values() if v))
            h.set_subtitle(f"{total} voices" + (f" · {n_used} used in this game"
                                                if self.game_open and n_used else ""))
        on = self.used_mode == "unused" and shown > 0 and self.game_open and not mine
        self.b_remove_unused.setVisible(on)
        if on:
            self.b_remove_unused.setText(f"Remove these {shown} voices from this game"
                                         if shown != 1 else
                                         "Remove this voice from this game")

    def set_fav_first(self, on: bool):
        self.fav_first = bool(on)
        self.chip_favfirst.setChecked(self.fav_first)
        if getattr(self, "_all", None) is not None:
            self.load(self._all, self._status)

    def best_fit(self, p: dict) -> tuple[int, str] | None:
        """(match %, character) of the character this voice suits best, or None."""
        best = None
        for name, rec in (self.cast_info or {}).items():
            pct, _why = fit_score(p, name, rec, self.used.get(p["id"], []))
            if best is None or pct > best[0]:
                best = (pct, "Narrator" if name == "__narrator__" else name)
        return best if best and best[0] >= 60 else None

    def set_cast(self, info: dict[str, dict]):
        """This game's characters (rec + "_voice_name"): the fit % in the list and the
        studio's Fits best."""
        info = dict(info or {})
        if info == self.cast_info:
            return
        self.cast_info = info
        # (a new character arrives while lines are read: the rows and the studio's fit
        # cards are rebuilt when the page is next shown, not on the reading thread)
        self._cast_dirty = True
        if self.isVisible():
            self._apply_cast()

    def _apply_cast(self):
        if not getattr(self, "_cast_dirty", False):
            return
        self._cast_dirty = False
        for pid, card in self.cards.items():
            if pid in self._presets:
                card.update_preset(self.shown(self._presets[pid]), self._status_of(pid))
        for pid, p in self._presets.items():
            self.md.set_row(pid, self._row(p, self._status_of(pid)))
        if self.mode_stack.currentIndex() == 1:
            self.cast_panel.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self._apply_cast()

    def set_needs(self, names: list[str]):
        """The characters with no voice of their own yet (the card over the list)."""
        n = len(names)
        self.needs = list(names)
        if hasattr(self, "mode_seg"):
            self.mode_seg.set_text("cast", f"Cast a character ({n})" if n else
                                   "Cast a character")
        if self.mode_stack.currentIndex() == 1:
            self.cast_panel.refresh()
        self.need.setVisible(bool(n) and self.game_open)
        if n:
            self.lbl_need.setText(f"{n} character{'s' if n != 1 else ''} need"
                                  f"{'s' if n == 1 else ''} a voice")
            shown = ", ".join(names[:3]) + (f" and {n - 3} more" if n > 3 else "")
            self.lbl_need_who.setText(shown)
            self.lbl_need_who.setToolTip(", ".join(names))

    def set_gender(self, key: str):
        self.gender = key
        for k, c in self.gender_chips.items():
            c.setChecked(k == key)
        if hasattr(self, "cb_gender") and self.cb_gender.currentData() != key:
            self.cb_gender.blockSignals(True)
            self.cb_gender.setCurrentIndex(max(0, self.cb_gender.findData(key)))
            self.cb_gender.blockSignals(False)
        self.md.refilter()

    def set_sort(self, key: str, emit: bool = False):
        key = key if key in ("category", "name") else "category"
        changed = key != self.sort
        self.sort = key
        self.cb_sort.blockSignals(True)
        self.cb_sort.setCurrentIndex(max(0, self.cb_sort.findData(key)))
        self.cb_sort.blockSignals(False)
        if changed and getattr(self, "_all", None) is not None:
            self.load(self._all, self._status)
        if changed and emit:
            self.sort_changed.emit(key)

    def _make_menu(self, anchor):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        names = sorted(self.characters or [])
        for n in names:
            m.addAction(n, lambda n=n: self.make_from_character.emit(n))
        if not names:
            m.addAction("No characters in this game yet").setEnabled(False)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    characters: list[str] = []          # this game's characters (the window sets it)

    def _keep(self, pid) -> bool:
        if pid == MAKE_KEY:
            return not self.md.search.text().strip() and self.filter == "all"
        mine = self.filter == "mine"
        if pid == VS_EMPTY_KEY:
            return mine and not self.vs_voices
        if isinstance(pid, str) and pid.startswith(VS_KEY):
            return mine                  # (no gender or Used filter: they're your own)
        if mine:
            return False
        p = self._presets.get(pid)
        if p is None:
            return True
        if self.gender != "any" and p.get("gender") != self.gender:
            return False
        if self.used_mode == "used" and not self.used.get(pid):
            return False
        if self.used_mode == "unused" and self.used.get(pid):
            return False
        if self.filter == "all":
            return True
        if self.filter == "fav":
            return pid in self.favorites
        return category_of(p) == self.filter

    def set_favorites(self, favs):
        self.favorites = set(favs or [])
        for pid, star in getattr(self, "_stars", {}).items():
            star.blockSignals(True)
            star.setChecked(pid in self.favorites)
            star.blockSignals(False)
            self._paint_star(star, pid in self.favorites)
        for pid, card in self.cards.items():
            card.fav = pid in self.favorites
            card.update_preset(self.shown(self._presets[pid]), self._status_of(pid))
        if self.filter == "fav":
            self.md.refilter()

    @staticmethod
    def _paint_star(b, on: bool):
        b.setIcon(theme.icon("star", "WARN" if on else "TEXT_3", 14, active="WARN"))
        b.setToolTip("Remove from favourites" if on else "Add to favourites")

    def _new_like_current(self):
        p = self._presets.get(self.md.current() or "")
        self.add.emit((p or {}).get("gender", "female"))

    def _status_of(self, pid: str) -> str:
        return self._status.get(pid, "")

    def _row(self, p: dict, status) -> QWidget:
        p = self.shown(p)
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        if not hasattr(self, "_stars"):
            self._stars = {}
        if self.md.grid:
            return VoiceTile(self, p, status)
        return VoiceItem(self, p, status)
        g = p.get("gender")
        ic = IconLabel("mars" if g == "male" else "venus", "MALE" if g == "male" else "FEMALE", 14)
        ic.setToolTip("Male voice" if g == "male" else "Female voice")
        sub = (f"{nice(p.get('age', ''))}, {nice(p.get('pitch', '')).lower()}, "
               f"{nice(p.get('accent', '').replace(' accent', '')) or 'any accent'}")
        users = self.used.get(p["id"], [])
        row = ListRow(p.get("name", ""), p.get("note") or sub, "●" if users else "", ic)
        if p.get("_own_name"):
            row.t.setToolTip(f"Renamed in this game (its own name: {p['_own_name']})")
        if p.get("ai_made"):
            ai = label("AI", "pill")
            set_tone(ai, "accent")
            ai.setToolTip("Made by AI casting" + (" for this game" if p.get("_made_here")
                                                  else ""))
            row.trail.insertWidget(0, ai)
        cur_pid, who = self.current_for
        if who and cur_pid == p["id"]:
            pill = label("Current", "pill")
            set_tone(pill, "accent")
            pill.setToolTip(f"{who}'s voice (the character selected on the Cast page)")
            row.trail.insertWidget(0, pill)
        if users:
            row.r.setToolTip("Used by " + ", ".join(users))
            set_tone(row.r, "accent")
        if p.get("note"):
            row.s.setToolTip(sub)
        star = icon_button("star", "Add to favourites", checkable=True, size=14)
        on = p["id"] in self.favorites
        star.setChecked(on)
        self._paint_star(star, on)
        star.toggled.connect(lambda v, pid=p["id"]: self.favorite.emit(pid, v))
        if not hasattr(self, "_stars"):
            self._stars = {}
        self._stars[p["id"]] = star
        row.trail.addWidget(star)
        text, tone, tip = STATUS.get(status, STATUS[""])
        badge = label(text, "pill")
        set_tone(badge, tone)
        badge.setToolTip(tip)
        row.trail.addWidget(badge)
        if status == "making":
            badge.setText("Generating…")
        if status == "failed":
            b = icon_button("refresh-cw", f"Try making {p.get('name', 'this voice')} again",
                            lambda _=False, pid=p["id"]: self.retry.emit(pid), size=14)
            row.trail.addWidget(b)
        return row

    def load(self, presets: list[dict], status):
        """status: {preset id: 'ready' / 'making' / 'failed' / ''} (or a set of ready ids)."""
        if isinstance(status, (set, frozenset, list)):
            status = {pid: "ready" for pid in status}
        self._status = dict(status)
        keep = self.md.current()
        self.md.clear_all()
        self.cards.clear()
        self._presets.clear()
        self._stars = {}
        self._all = list(presets)
        titles = {x["key"]: x["title"] for x in CATEGORIES}
        if self.sort == "name":
            groups = [(None, sorted(presets, key=lambda p: (p.get("name") or "").lower()))]
        else:
            groups = [(c, [p for p in presets if category_of(p) == c["key"]])
                      for c in CATEGORIES]
        if getattr(self, "fav_first", False):          # ★ first: favourites on top
            groups = [(c, sorted(items, key=lambda p: p["id"] not in self.favorites))
                      for c, items in groups]
        for c, items in groups:
            if not items:
                continue
            if c is not None:
                self.md.add_header(c["title"], len(items))
            for p in items:
                cat_title = titles.get(category_of(p), "")
                self._presets[p["id"]] = p
                st = self._status_of(p["id"])
                self.md.add(p["id"], self._row(p, st),
                            lambda pid=p["id"]: self._card(pid),
                            f"{self.shown(p).get('name', '')} {p.get('name', '')} "
                            f"{p.get('note', '')} {p.get('accent', '')} "
                            f"{p.get('texture', '')} {p.get('gender', '')} {cat_title} "
                            f"{' '.join(best_for(p))}".lower())
        if True:
            self.md.add(MAKE_KEY, MakeVoiceTile(self._make_menu) if self.md.grid else
                        MakeVoiceRow(self._make_menu),
                        EmptyState("wand-sparkles", "Make a voice from a character",
                                   "Pick a character: their AI profile designs a new voice. "
                                   "You hear it before it's used."),
                        "make a voice from a character new profile")
        self._add_vs_voices()
        self.md.refilter()
        self.md.select(keep if keep in self._presets or (keep and keep in self.md._items)
                       else (presets[0]["id"] if presets else None))
        if self.filter == "mine":
            self._select_shown()

    def _add_vs_voices(self):
        """Your VoiceStudio voices, shown on the "My VoiceStudio" tab only."""
        for p in sorted(self.vs_voices, key=lambda q: (q.get("name") or "").lower()):
            self.md.add(VS_KEY + p["id"], self._vs_row(p),
                        lambda p=p: UserVoiceCard(self, p),
                        f"{p.get('name', '')} voicestudio my own".lower())
        if not self.vs_voices:
            self.md.add(VS_EMPTY_KEY, VsEmptyTile(lambda: self.vs_refresh.emit())
                        if self.md.grid else SimpleRow(
                            "audio-lines", "No VoiceStudio voices yet",
                            "Make one in VoiceStudio, then Refresh",
                            button("Refresh", "", "small",
                                   slot=lambda _=False: self.vs_refresh.emit())),
                        EmptyState("audio-lines", "No VoiceStudio voices yet",
                                   "Make a voice in VoiceStudio, then Refresh: it shows "
                                   "up here. VoiceStudio must be running.", "Refresh",
                                   lambda _=False: self.vs_refresh.emit()),
                        "voicestudio my own")

    def _vs_row(self, p: dict) -> QWidget:
        if self.md.grid:
            return UserVoiceTile(self, p)
        users = self.vs_used.get(p["id"], [])
        row = SimpleRow("audio-lines", p.get("name") or p["id"],
                        ("Used by " + _users_text(users)) if users else
                        "Your VoiceStudio voice")
        if users:
            row.s.setToolTip("Used by " + ", ".join(users))
        return row

    def set_vs_voices(self, profiles: list[dict], used: dict[str, list[str]] | None = None):
        """Your own VoiceStudio voices (the app's own "VNR - " clones are left out) and
        which of this game's characters use them."""
        from ..voice_bank import is_own_vs
        mine = [{"id": p["id"], "name": p.get("name") or p["id"]}
                for p in profiles or [] if is_own_vs(p)]
        self.vs_used = dict(used or {})
        if mine == self.vs_voices:
            self.set_vs_used(self.vs_used)
            return
        self.vs_voices = mine
        if getattr(self, "_all", None) is None:
            return                            # (load() adds them)
        # Swap only these tiles: rebuilding the whole gallery would stall the UI for a
        # moment, and this arrives while lines are being read.
        md = self.md
        cur = md.current()
        md.list.blockSignals(True)
        for key in [k for k in md._items if k == VS_EMPTY_KEY or
                    (isinstance(k, str) and k.startswith(VS_KEY))]:
            it = md._items.pop(key)
            md.list.takeItem(md.list.row(it))
            md._factories.pop(key, None)
            w = md._details.pop(key, None)
            if w is not None:
                md.stack.removeWidget(w)
                w.deleteLater()
        md.list.blockSignals(False)
        self._add_vs_voices()
        md.refilter()
        if cur in md._items:
            md.select(cur)
        elif self.filter == "mine":
            md.list.setCurrentItem(None)
            self._select_shown()
        else:
            md.select(next(iter(self._presets), None))

    def set_vs_used(self, used: dict[str, list[str]]):
        """Who uses your VoiceStudio voices now (a character was given one)."""
        self.vs_used = dict(used or {})
        for p in self.vs_voices:
            key = VS_KEY + p["id"]
            self.md.set_row(key, self._vs_row(p))
            card = self.md._details.get(key)
            if card is not None:
                users = self.vs_used.get(p["id"], [])
                card.lbl_users.setText(", ".join(users) if users else
                                       "No character of this game uses it yet")

    def _card(self, pid: str) -> "PresetCard":
        p = self.shown(self._presets[pid])
        card = PresetCard(p)
        card.game_open = self.game_open
        card.fav = pid in self.favorites
        card.backend = self.backend
        card.all_presets = getattr(self, "_all", [])
        card.view = self
        card.assign.connect(self.assign.emit)
        card.hear_for.connect(self.hear_for.emit)
        card.preview_other.connect(self.preview.emit)
        card.favorite.connect(self.favorite.emit)
        card.use_for.connect(self.use_for.emit)
        card.prepare.connect(self.prepare.emit)
        card.changed.connect(self.changed.emit)
        card.reroll.connect(self.reroll.emit)
        card.preview.connect(self.preview.emit)
        card.preview_text.connect(self.preview_text.emit)
        card.duplicate.connect(self.duplicate.emit)
        card.delete.connect(self.delete.emit)
        card.retry.connect(self.retry.emit)
        card.open_character.connect(self.open_character.emit)
        card.preview_kind.connect(self.preview_kind.emit)
        card.ref_script.connect(self.ref_script.emit)
        card.ref_action.connect(self.ref_action.emit)
        card.update_preset(p, self._status_of(pid), self.used.get(pid, []))
        if self.mood_states_of is not None:
            try:
                card.set_mood_states(self.mood_states_of(pid))
            except Exception:
                pass
        self.cards[pid] = card
        return card

    def set_used(self, used: dict[str, list[str]]):
        self.used = used
        for pid, card in self.cards.items():
            card.set_used(used.get(pid, []))
            if pid in self._presets:
                card.update_preset(self.shown(self._presets[pid]), self._status_of(pid))
        for pid, p in self._presets.items():
            self.md.set_row(pid, self._row(p, self._status_of(pid)))

    def set_current(self, pid: str, who: str):
        """Mark the voice of the character being cast (selected on the Cast page)."""
        old = self.current_for[0]
        self.current_for = (pid or "", who or "")
        for k in {old, pid}:
            if k and k in self._presets:
                self.md.set_row(k, self._row(self._presets[k], self._status_of(k)))

    def set_recording(self, pid: str | None, take: int | None, seconds: float = 0.0):
        for k, card in self.cards.items():
            card.set_recording(take if k == pid else None, seconds)

    def update(self, p: dict, status):
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        self._status[p["id"]] = status
        c = self.cards.get(p["id"])
        if c:
            c.game_open = self.game_open
            c.update_preset(self.shown(p), status)
        if p["id"] in self._presets:
            self._presets[p["id"]] = p
            self.md.set_row(p["id"], self._row(p, status))

    def meter(self):
        """The waveform of the voice being previewed (the shown card's)."""
        w = self.md.stack.currentWidget()
        return getattr(w, "meter", None)


class CastPanel(QWidget):
    """The Voices header's "Cast a character": this game's characters (those with no
    voice first) beside the voices ranked for the one picked (match %, why), each one
    to hear in that character's own line and to give them."""

    TOP = 8

    def __init__(self, view: "PresetsView"):
        super().__init__()
        self.setObjectName("transparent")
        self.view = view
        self.current = ""
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        left = QFrame()
        left.setObjectName("masterPane")
        left.setAttribute(Qt.WA_StyledBackground, True)
        left.setFixedWidth(340)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(16, 16, 16, 16)
        lv.setSpacing(10)
        self.lbl_head = label("CHARACTERS", "overline")
        lv.addWidget(self.lbl_head)
        self.list = QListWidget()
        self.list.setObjectName("paletteList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.currentItemChanged.connect(
            lambda it, _p=None: it is not None and self.pick(it.data(Qt.UserRole)))
        lv.addWidget(self.list, 1)
        h.addWidget(left)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("transparent")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(28, 22, 28, 22)
        self.body.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(10)
        from .components import GenderMark
        self.mark = GenderMark("unknown", 12)
        top.addWidget(self.mark)
        self.lbl_name = ElidedLabel("", "pageTitle")
        top.addWidget(self.lbl_name, 1)
        self.lbl_now = label("", "pill")
        top.addWidget(self.lbl_now)
        self.body.addLayout(top)
        self.lbl_info = ElidedLabel("", "soft")
        self.body.addWidget(self.lbl_info)
        self.body.addWidget(label("BEST MATCHES · FOR THIS CHARACTER", "overline"))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        self.body.addLayout(self.rows)
        self.empty = EmptyState("users", "No characters yet",
                                "Characters show here once they speak in this game.")
        self.body.addWidget(self.empty)
        self.body.addStretch(1)
        scroll.setWidget(body)
        h.addWidget(scroll, 1)

    @staticmethod
    def shown_name(name: str) -> str:
        return "Narrator" if name == "__narrator__" else name

    def refresh(self):
        """The character list from the view's cast_info (needs first, then most lines)."""
        cast = self.view.cast_info or {}
        needs = set(getattr(self.view, "needs", []) or [])
        names = sorted(cast, key=lambda n: (self.shown_name(n) not in needs,
                                            -int(cast[n].get("lines", 0) or 0)))
        self.lbl_head.setText(f"CHARACTERS · {len(names)}")
        self.list.blockSignals(True)
        self.list.clear()
        pick = None
        for n in names:
            rec = cast[n]
            now = rec.get("_voice_name", "")
            need = self.shown_name(n) in needs
            it = QListWidgetItem(self.shown_name(n) + "\n" +
                                 ("Needs a voice" if need else f"Now: {now or 'a voice'}"))
            it.setData(Qt.UserRole, n)
            it.setIcon(theme.icon("triangle-alert" if need else "user", "WARN_TEXT" if need
                                  else "TEXT_3", 16))
            self.list.addItem(it)
            if n == self.current:
                pick = it
        self.list.blockSignals(False)
        if pick is None and self.list.count():
            pick = self.list.item(0)
        if pick is not None:
            self.list.blockSignals(True)
            self.list.setCurrentItem(pick)
            self.list.blockSignals(False)
            self.pick(pick.data(Qt.UserRole))
        else:
            self.pick("")

    def pick(self, name: str):
        self.current = name or ""
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        rec = (self.view.cast_info or {}).get(name) if name else None
        self.empty.setVisible(rec is None)
        for w in (self.mark, self.lbl_name, self.lbl_now, self.lbl_info):
            w.setVisible(rec is not None)
        if rec is None:
            return
        shown = self.shown_name(name)
        self.mark.set_gender(rec.get("gender", "unknown"))
        self.lbl_name.setText(shown)
        now = rec.get("_voice_name", "")
        self.lbl_now.setText(f"Now: {now}" if now else "No voice yet")
        n = int(rec.get("lines", 0) or 0)
        self.lbl_info.setText(" · ".join(x for x in (
            {"male": "Male", "female": "Female"}.get(rec.get("gender", ""), "Gender not set"),
            rec.get("role") or "", f"{n:,} line{'s' if n != 1 else ''}" if n else "") if x))
        scored = []
        for pid, p in self.view._presets.items():
            pct, why = fit_score(p, name, rec, self.view.used.get(pid, []))
            scored.append((pct, p, why))
        now = "" if rec.get("voice_override") else rec.get("preset", "")
        scored.sort(key=lambda t: (-t[0], t[1].get("id") != now,
                                   (t[1].get("name") or "").lower()))
        for pct, p, why in scored[:self.TOP]:
            self.rows.addWidget(self._row(name, rec, p, pct, why))

    def _row(self, name: str, rec: dict, p: dict, pct: int, why: list) -> QFrame:
        from .components import GenderMark, ValueBar
        shown = self.shown_name(name)
        sp = self.view.shown(p)
        card = QFrame()
        card.setObjectName("fitCard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(10)
        play = icon_button("play", f"Hear {sp.get('name', '')} read {shown}'s line",
                           lambda _=False: self.view.hear_for.emit(p["id"], name), size=11)
        play.setObjectName("roundSoftSm")
        play.setIcon(theme.icon("play", "ACCENT_TEXT", 11))
        play.setFixedSize(28, 28)
        top.addWidget(play)
        top.addWidget(GenderMark(p.get("gender", "unknown"), 9))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(ElidedLabel(sp.get("name", ""), "fitName"))
        users = [u for u in self.view.used.get(p["id"], []) if u != shown]
        col.addWidget(ElidedLabel(("Used by " + ", ".join(users[:2])) if users else
                                  "Not used in this game", "footnote"))
        top.addLayout(col, 1)
        num = label(f"{pct}%", "fitPct")
        num.setProperty("tone", "ok" if pct >= 80 else "warn" if pct >= 60 else "")
        top.addWidget(num)
        v.addLayout(top)
        v.addWidget(ValueBar(pct / 100, 4, "OK" if pct >= 80 else "WARN" if pct >= 60
                             else "TEXT_3"))
        wr = QHBoxLayout()
        wr.setSpacing(4)
        for text, ok in why:
            c = QLabel(text)
            c.setObjectName("reasonChip")
            c.setProperty("tone", "ok" if ok else "no")
            wr.addWidget(c)
        wr.addStretch(1)
        is_now = rec.get("preset") == p["id"] and not rec.get("voice_override")
        b = button("In use" if is_now else f"Use for {shown}", "", "small",
                   slot=lambda: self.view.assign.emit(p["id"], name))
        b.setEnabled(not is_now)
        wr.addWidget(b)
        v.addLayout(wr)
        return card
