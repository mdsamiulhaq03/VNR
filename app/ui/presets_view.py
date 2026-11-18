"""Voices page: the editable voice presets, as a master–detail editor."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QFrame,
                               QVBoxLayout, QWidget)

from .. import voices
from ..presets import CATEGORIES, best_for, category_of
from ..voice_bank import VIBES
from . import theme
from PySide6.QtGui import QColor, QFont, QIcon

from .components import set_tone
from .components import (Callout, ColorDot, ElidedLabel, EmptyState, GridFlow, IconLabel,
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
        it.setSizeHint(QSize(100, 32))
        it.setToolTip(t)
        self.list.addItem(it)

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
            self.list.setItemWidget(it, row)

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
        key = it.data(Qt.UserRole) if it else None
        w = self.detail(key) if key is not None else None
        self.stack.setCurrentWidget(w if w is not None else self.empty)
        self.selected.emit(key)

    key_filter = None          # optional fn(key) -> bool: filter chips (Cast page)

    def refilter(self):
        self._filter(self.search.text())

    def _filter(self, q: str):
        q = q.strip().lower()
        kf = self.key_filter
        narrowed = bool(q) or kf is not None
        for i in range(self.list.count()):
            it = self.list.item(i)
            key = it.data(Qt.UserRole)
            if key is None:
                it.setHidden(narrowed)
            else:
                hide = bool(q) and q not in (it.data(Qt.UserRole + 1) or "")
                if not hide and kf is not None:
                    try:
                        hide = not kf(key)
                    except Exception:
                        hide = False
                it.setHidden(hide)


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

    def __init__(self, p: dict):
        super().__init__()
        self.setObjectName("page")
        self.pid = p["id"]
        self._loading = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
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
        self.ed_name.setToolTip("Rename this voice")
        self.ed_name.setAccessibleName("Voice name")
        self.ed_name.editingFinished.connect(
            lambda: self._emit({"name": self.ed_name.text().strip() or "Voice"}))
        top.addWidget(self.ed_name, 1)
        top.addWidget(icon_button("sparkles", "Different person, same settings (the dice)",
                                  lambda: self.reroll.emit(self.pid)))
        top.addWidget(icon_button("copy", "Duplicate this voice",
                                  lambda: self.duplicate.emit(self.pid)))
        top.addWidget(icon_button("trash-2", "Delete this voice", lambda: self.delete.emit(self.pid),
                                  danger=True))
        lay.addLayout(top)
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

        lay.addWidget(Callout("Every character using this voice changes with it. The dice "
                              "keeps these settings but picks a different person."))

        lay.addWidget(section("Voice design"))
        g_lay, self.gbtn = gender_toggle(self, on_click=lambda g: self._emit({"gender": g}))
        self.cb_age = combo(voices.ADULT_AGES, p.get("age", ""))
        self.cb_pitch = combo(voices.PITCHES, p.get("pitch", ""))
        self.cb_accent = combo(voices.ACCENTS, p.get("accent", ""), ("Any accent", ""))
        self.cb_style = combo(["whisper"], p.get("style", ""), ("Normal", ""))
        self.cb_vibe = combo(VIBES, p.get("vibe", ""), ("Neutral", ""))
        self.cb_vibe.setToolTip("How the voice talks: its reference clip is recorded in this "
                                "mood")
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
        fields = [("Gender", g_box), ("Category", self.cb_cat), ("Best for", self.ed_best),
                  ("Age", self.cb_age), ("Pitch", self.cb_pitch), ("Accent", self.cb_accent),
                  ("Style", self.cb_style), ("Vibe", self.cb_vibe)]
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
        self._loading = False
        self.update_preset(p, "")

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
        if used is not None:
            self.set_used(used)
        self._loading = False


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

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.md = MasterDetail("Search voices", ("audio-lines", "Pick a voice",
                                                "Choose a preset on the left to edit it."))
        self.md.setSizes([330, 700])           # room for the status badges
        lay.addWidget(self.md)
        self.cards: dict[str, PresetCard] = {}
        self._presets: dict[str, dict] = {}
        self._status: dict[str, str] = {}
        self.used: dict[str, list[str]] = {}          # preset id -> characters (this game)

    def install_toolbar(self, header):
        self.b_new = SplitButton("New voice", "plus", slot=self._new_like_current)
        self.b_new.main.setToolTip("A new voice like the selected one's gender (▾: choose)")
        self.b_new.menu.addAction(theme.icon("venus", "TEXT_2"), "New female voice",
                                  lambda: self.add.emit("female"))
        self.b_new.menu.addAction(theme.icon("mars", "TEXT_2"), "New male voice",
                                  lambda: self.add.emit("male"))
        header.add(self.b_new,
                   button("Reset to built-in", "rotate-ccw", "danger",
                          "Replace every voice with the built-in set (asks first)",
                          slot=self.reset.emit))

    def _new_like_current(self):
        p = self._presets.get(self.md.current() or "")
        self.add.emit((p or {}).get("gender", "female"))

    def _status_of(self, pid: str) -> str:
        return self._status.get(pid, "")

    def _row(self, p: dict, status) -> QWidget:
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        g = p.get("gender")
        ic = IconLabel("mars" if g == "male" else "venus", "MALE" if g == "male" else "FEMALE", 14)
        ic.setToolTip("Male voice" if g == "male" else "Female voice")
        sub = (f"{nice(p.get('age', ''))}, {nice(p.get('pitch', '')).lower()}, "
               f"{nice(p.get('accent', '').replace(' accent', '')) or 'any accent'}")
        row = ListRow(p.get("name", ""), sub, "", ic)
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
        for c in CATEGORIES:
            items = [p for p in presets if category_of(p) == c["key"]]
            if not items:
                continue
            self.md.add_header(f"{c['title']} · {', '.join(c['best_for'])}", len(items))
            for p in items:
                self._presets[p["id"]] = p
                st = self._status_of(p["id"])
                self.md.add(p["id"], self._row(p, st),
                            lambda pid=p["id"]: self._card(pid),
                            f"{p.get('name', '')} {p.get('note', '')} {p.get('accent', '')} "
                            f"{c['title']} {' '.join(best_for(p))}".lower())
        self.md.select(keep if keep in self._presets else (presets[0]["id"] if presets else None))

    def _card(self, pid: str) -> "PresetCard":
        p = self._presets[pid]
        card = PresetCard(p)
        card.changed.connect(self.changed.emit)
        card.reroll.connect(self.reroll.emit)
        card.preview.connect(self.preview.emit)
        card.preview_text.connect(self.preview_text.emit)
        card.duplicate.connect(self.duplicate.emit)
        card.delete.connect(self.delete.emit)
        card.retry.connect(self.retry.emit)
        card.open_character.connect(self.open_character.emit)
        card.update_preset(p, self._status_of(pid), self.used.get(pid, []))
        self.cards[pid] = card
        return card

    def set_used(self, used: dict[str, list[str]]):
        self.used = used
        for pid, card in self.cards.items():
            card.set_used(used.get(pid, []))

    def update(self, p: dict, status):
        if status is True:
            status = "ready"
        elif status is False:
            status = ""
        self._status[p["id"]] = status
        c = self.cards.get(p["id"])
        if c:
            c.update_preset(p, status)
        if p["id"] in self._presets:
            self._presets[p["id"]] = p
            self.md.set_row(p["id"], self._row(p, status))

    def meter(self):
        """The waveform of the voice being previewed (the shown card's)."""
        w = self.md.stack.currentWidget()
        return getattr(w, "meter", None)
