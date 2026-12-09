"""Voices page: the editable voice presets, as a master–detail editor."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QFrame,
                               QVBoxLayout, QWidget)

from .. import voices
from ..presets import (CATEGORIES, CATEGORY, DEFAULT_PRESETS, TIERS, VIBE_SAMPLES,
                       active_ref, best_for, category_of, close_to, identity_summary)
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
        ll.setSpacing(10)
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
        lst.setSpacing(6)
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
                it.setSizeHint(QSize(w, 28))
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
        if count is not None:
            t = f"{t}  ({count})"
        it = QListWidgetItem(t)
        it.setFlags(Qt.NoItemFlags)
        it.setData(Qt.UserRole, None)
        it.setData(Qt.UserRole + 2, "header")
        it.setForeground(QColor(theme.TEXT_2))
        f = theme.sans(8.5, QFont.DemiBold)
        it.setFont(f)
        it.setSizeHint(QSize(100, 32 if not self.grid else 28))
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
                it.setForeground(QColor(theme.TEXT_2))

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
            it.setSizeHint(QSize(100, 48))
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
        for i in range(self.list.count()):
            it = self.list.item(i)
            key = it.data(Qt.UserRole)
            if key is None:
                it.setHidden(narrowed)
            else:
                text = it.data(Qt.UserRole + 1) or ""
                hide = bool(words) and not (q in text or all(w in text for w in words))
                if not hide and kf is not None:
                    try:
                        hide = not kf(key)
                    except Exception:
                        hide = False
                it.setHidden(hide)
                total += 1
                shown += not hide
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
        top.setSpacing(4)
        self.gender_ic = IconLabel("venus", "FEMALE", 18)
        top.addWidget(self.gender_ic)
        top.addSpacing(4)
        self.ed_name = QLineEdit(p.get("name", ""))
        self.ed_name.setObjectName("titleEdit")
        self.ed_name.setToolTip("Rename this voice in this game (other games keep its name)")
        self.ed_name.setAccessibleName("Voice name")
        self.ed_name.editingFinished.connect(
            lambda: self._emit({"name": self.ed_name.text().strip() or None}))
        top.addWidget(self.ed_name, 1)
        self.b_fav = icon_button("star", "Favourite: ★ voices are one click away "
                                 "(Voices → ★ Favourites, and first in the voice picker)",
                                 checkable=True)
        self.b_fav.toggled.connect(lambda on: self._loading or self.favorite.emit(self.pid, on))
        top.addWidget(self.b_fav)
        top.addWidget(icon_button("sparkles", "Different person, same settings (the dice)",
                                  lambda: self.reroll.emit(self.pid)))
        top.addWidget(icon_button("copy", "Duplicate this voice",
                                  lambda: self.duplicate.emit(self.pid)))
        self.b_delete = icon_button("trash-2", "Remove this voice from this game (other games "
                                    "keep it)", lambda: self.delete.emit(self.pid),
                                    danger=True)
        # quiet until hovered: a red bin always in view pulls the eye to the one action
        # that destroys something
        self.b_delete.setIcon(theme.icon("trash-2", "TEXT_2", 16, active="DANGER"))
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
        self.badge = label("", "pill")
        st.addWidget(self.badge)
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
        self.used_box.setVisible(bool(names))
        self.lbl_unused.setVisible(not names)

    def update_preset(self, p: dict, status="", used: list[str] | None = None):
        """status: 'ready' / 'making' / 'failed' / '' (True / False also accepted)."""
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        self._loading = True
        g = p.get("gender", "female")
        self.gbtn.get(g, self.gbtn["female"]).setChecked(True)
        self.gender_ic.set_icon("mars" if g == "male" else "venus",
                                "MALE" if g == "male" else "FEMALE")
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
        self.b_fav.setChecked(bool(getattr(self, "fav", False)))
        self.b_fav.setIcon(theme.icon("star", "WARN" if self.b_fav.isChecked() else "TEXT_2",
                                      16, active="WARN"))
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


# status -> (badge text, tone, tooltip)
STATUS = {
    "ready": ("Ready", "ok", "Saved in VoiceStudio: lines start at once"),
    "making": ("Generating…", "warn", "VoiceStudio is making this voice now"),
    "failed": ("Failed", "danger", "VoiceStudio couldn't make a clean version of this voice"),
    "": ("Not made", "", "Not made yet: it's made the first time a character uses it (a few "
                         "seconds, once)"),
}


VOICE_TILE = (224, 150)            # Voices gallery tile (w, h)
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
            u = ElidedLabel(f"● {who} uses this", "usedBy")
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
            u = ElidedLabel(f"● {_users_text(users)} uses this", "usedBy")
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

    # The library's filter chips: All, the six groups, ★, your VoiceStudio voices
    # (gender is a separate toggle)
    FILTERS = [("all", "All")] + [(c["key"], c["title"]) for c in CATEGORIES] + \
        [("fav", "★ Favourites"), ("mine", "My VoiceStudio")]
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
        # Design "Casting Gallery": voices as cards in a grid; the editor is a drawer.
        self.md.grid_mode(QSize(*VOICE_TILE), 460)
        lay.addWidget(self.md)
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
        self.b_removed = chip("Removed", tip="Voices removed from this game: put one back",
                              slot=lambda _=False: self._removed_menu())
        self.b_removed.hide()
        opts.insertWidget(opts.count() - 1, self.b_removed)    # beside the sort
        ubox = QWidget()
        ubox.setObjectName("transparent")
        ubox.setLayout(urow)
        self.md.left_layout.insertWidget(3, ubox)
        ubox.hide()                                     # (the drop-down shows it)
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
        self.md.search.setFixedWidth(240)          # the search, in the header row
        self.md.search.setPlaceholderText("Husky, british, tsundere…")
        b_more = icon_button("ellipsis", "Gender, sort, removed voices, reset")
        b_more.clicked.connect(lambda: self._toolbar_menu(b_more))
        header.add(self.b_new, self.md.search, b_more)
        self._header = header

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
        for c, items in groups:
            if not items:
                continue
            if c is not None:
                self.md.add_header(f"{c['title']} · {', '.join(c['best_for'])}", len(items))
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
        if self.md.grid:
            self.md.add(MAKE_KEY, MakeVoiceTile(self._make_menu),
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
            self.md.add(VS_EMPTY_KEY, VsEmptyTile(lambda: self.vs_refresh.emit()),
                        EmptyState("audio-lines", "No VoiceStudio voices yet",
                                   "Make a voice in VoiceStudio, then Refresh: it shows "
                                   "up here. VoiceStudio must be running.", "Refresh",
                                   lambda _=False: self.vs_refresh.emit()),
                        "voicestudio my own")

    def _vs_row(self, p: dict) -> QWidget:
        if self.md.grid:
            return UserVoiceTile(self, p)
        users = self.vs_used.get(p["id"], [])
        return ListRow(p.get("name") or p["id"], "Your VoiceStudio voice",
                       "●" if users else "", IconLabel("audio-lines", "ACCENT", 14))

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
        self.cards[pid] = card
        return card

    def set_used(self, used: dict[str, list[str]]):
        self.used = used
        for pid, card in self.cards.items():
            card.set_used(used.get(pid, []))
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
