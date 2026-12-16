"""Choose a character's voice: every voice grouped by what kind of voice it is and who
it suits best, with suggestions for the character's role, search and a gender filter.

Cards sit in a responsive grid (as many columns as fit, never a horizontal scroll); the
category headings stay pinned while their cards scroll. Click a card to select it (▶
plays it), then "Use voice". Keys: arrows move between cards, Space previews, Enter
uses the selected voice, Esc closes.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea,
                               QVBoxLayout, QWidget)

from ..presets import CATEGORIES, CATEGORY, best_for, category_for_role, category_of
from . import theme
from .components import (ElidedLabel, Dialog, FlowLayout, GridFlow, IconLabel, SearchField,
                         SegmentedControl, button, icon_button, label, section)

CUSTOM = "custom"


def _tags(p: dict) -> str:
    acc = (p.get("accent") or "").replace(" accent", "")
    bits = [p.get("age", ""), (p.get("pitch") or "").replace(" pitch", " pitch"),
            acc or "any accent"]
    if p.get("style") == "whisper":
        bits.append("whisper")
    return " · ".join(b for b in bits if b)


def _tag_list(p: dict) -> list[str]:
    acc = (p.get("accent") or "").replace(" accent", "")
    out = [p.get("age", ""), (p.get("pitch") or "").replace(" pitch", ""), acc or "any accent"]
    if p.get("style") == "whisper":
        out.append("whisper")
    return [t for t in out if t]


def suggestions(presets: list[dict], gender: str, role: str, used: dict[str, list[str]],
                current: str = "", n: int = 5) -> list[dict]:
    """Voices to suggest for a character: the role's category first, then the gender's
    other voices; unused before used, never the one it already has."""
    from ..voices import is_narrator_voice
    want = category_for_role(role, gender) if role else None
    pool = [p for p in presets if p["id"] != current and not is_narrator_voice(p)
            and (gender not in ("female", "male") or p.get("gender") == gender)]
    if role == "narration" or role == "inner thoughts":
        pool = [p for p in presets if is_narrator_voice(p) and p["id"] != current]
    pool.sort(key=lambda p: (0 if want and category_of(p) == want else 1,
                             bool(used.get(p["id"])), p.get("style") == "whisper"))
    return pool[:n]


def _sentence(t: str) -> str:
    """"Male Voices (10)" -> "Male voices (10)" (acronyms like NPC stay)."""
    w = t.split(" ")
    return " ".join([w[0]] + [x if x.isupper() or not x[:1].isalpha() else x.lower()
                              for x in w[1:]])


class VoiceTile(QFrame):
    """One voice card: name, what it's like, tag chips, who uses it and ▶. The whole
    card selects it; double-click uses it."""
    clicked = Signal(object)
    activated = Signal(object)

    def __init__(self, p: dict, used_by: list[str], is_current: bool,
                 on_play: Callable[[str], None],
                 is_playing: Callable[[], bool] | None = None, match: int | None = None):
        super().__init__()
        self.setObjectName("card")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)          # the dialog moves the selection
        self.pid = p["id"]
        self.name = p.get("name", p["id"])
        self.value = "preset:" + p["id"]
        self.is_current = is_current
        self._on_play = on_play
        self._is_playing = is_playing
        self._heard = False                       # playback of this preview has started
        self._waited = 0
        self.setProperty("current", is_current)
        self.setAccessibleName(f"{p.get('name', '')}, {_tags(p)}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 12)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        g = p.get("gender")
        from .components import GenderMark
        ic = GenderMark("male" if g == "male" else "female", 10)
        ic.setToolTip("Male voice" if g == "male" else "Female voice")
        top.addWidget(ic)
        # "Tavern Keeper (M)": the ♂ beside it says that already
        import re as _re
        name = ElidedLabel(_re.sub(r"\s*\((?:M|F)\)$", "", p.get("name", "")), "strong")
        name.setToolTip(p.get("name", ""))
        top.addWidget(name, 1)
        if is_current:
            cur = label("Current", "pill")
            cur.setProperty("tone", "accent")
            top.addWidget(cur)
        if match is not None:                     # how well it fits this character
            m = label(f"{match}%", "fitPct")
            m.setProperty("tone", "ok" if match >= 80 else "warn" if match >= 60 else "")
            m.setToolTip(f"{match}% match for this character (gender, role, free or used)")
            top.addWidget(m)
        self.b_play = icon_button("play", f"Hear {p.get('name', 'this voice')}",
                                  self.play, size=14)
        top.addWidget(self.b_play)
        lay.addLayout(top)
        if p.get("note"):
            lay.addWidget(label(p["note"], "muted", wrap=True))
        chips = QWidget()
        chips.setObjectName("transparent")
        fl = FlowLayout(chips, spacing=4)
        for t in _tag_list(p):
            c = label(t, "badge")
            fl.addWidget(c)
        if used_by:
            u = label(f"Used by {len(used_by)}", "pill")
            u.setProperty("tone", "accent")
            u.setToolTip("Used by " + ", ".join(used_by))
            fl.addWidget(u)
        lay.addWidget(chips)
        self._playing = QTimer(self)
        if is_playing is None:                    # no player to ask: a fixed 4 s
            self._playing.setSingleShot(True)
            self._playing.timeout.connect(lambda: self.set_playing(False))
        else:                                     # follow the real playback
            self._playing.setInterval(150)
            self._playing.timeout.connect(self._poll)

    # The voice may first be made (a few seconds, once) before it plays.
    WAIT_TICKS = int(30_000 / 150)

    def play(self):
        self._on_play(self.pid)
        self.set_playing(True)
        if self._is_playing is None:
            self._playing.start(4000)
        else:
            self._heard, self._waited = False, 0
            self._playing.start()

    def stop_playing(self):
        self._playing.stop()
        self.set_playing(False)

    def _poll(self):
        if self._is_playing():
            self._heard = True
            return
        self._waited += 1
        if self._heard or self._waited > self.WAIT_TICKS:
            self.stop_playing()

    def set_playing(self, on: bool):
        self.b_play.setIcon(theme.icon("volume-2" if on else "play",
                                       "ACCENT" if on else "TEXT_2", 14, active="TEXT"))
        self.b_play.setToolTip(("Playing: " if on else "Hear ") +
                               self.accessibleName().split(",")[0])

    def set_selected(self, on: bool):
        if self.property("selected") != on:
            self.setProperty("selected", on)
            self.style().unpolish(self)
            self.style().polish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.activated.emit(self)


class VoicePicker(Dialog):
    """Returns the chosen value in .choice ("preset:<id>", "custom", "vs:…", "sapi:…")."""

    MIN_CARD = 240

    def __init__(self, parent, character: str, rec: dict, presets: list[dict],
                 used: dict[str, list[str]], others: list[tuple[str, str | None]],
                 on_play: Callable[[str], None], favorites=(),
                 is_playing: Callable[[], bool] | None = None):
        super().__init__(parent, f"Choose a voice for {character}",
                         "Voices are grouped by what they sound like and who they suit. Click "
                         "a voice to select it (its play button plays it), then Use voice.", "audio-lines",
                         width=900)
        self.character, self.rec, self.presets = character, rec, presets
        self.used, self.others, self.on_play = used, others, on_play
        self.favorites = list(favorites or [])
        self.is_playing = is_playing
        self.current = ("preset:" + rec["preset"]) if rec.get("preset") and \
            not rec.get("voice_override") else (rec.get("voice_override") or CUSTOM)
        self.choice: str | None = None
        self._tiles: list[VoiceTile] = []
        self._sel: VoiceTile | None = None
        self._heads: list[tuple[QWidget, str]] = []

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = SearchField("Search: name, personality, 'elf', 'tsundere'…")
        self.search.textChanged.connect(lambda _t: self._build())
        bar.addWidget(self.search, 1)
        g = rec.get("gender", "unknown")
        self.gender = SegmentedControl([("all", "All"), ("female", "Female"), ("male", "Male")],
                                       g if g in ("female", "male") else "all")
        self.gender.changed.connect(lambda _v: self._build())
        bar.addWidget(self.gender)
        self.content.addLayout(bar)
        jump = QWidget()                     # one chip per group: jump to it
        jump.setObjectName("transparent")
        self.jump = FlowLayout(jump, spacing=6)
        self.content.addWidget(jump)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setObjectName("clear")
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # never sideways
        self.scroll.setMinimumHeight(360)
        self.content.addWidget(self.scroll, 1)
        self.sticky = QLabel(self.scroll.viewport())
        self.sticky.setObjectName("stickyHead")
        self.sticky.hide()
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._update_sticky())
        self.add_button("Cancel", accept=False)
        self.b_use = button("Use voice", kind="primary", slot=self._use_selected)
        self.b_use.setDefault(True)
        self.buttons.addWidget(self.b_use)
        self._build()

    # ---------------------------------------------------------- content
    def _match(self, p: dict) -> bool:
        g = self.gender.value()
        if g in ("female", "male") and p.get("gender") != g:
            return False
        q = self.search.text().strip().lower()
        if not q:
            return True
        c = CATEGORY.get(category_of(p), {})
        hay = " ".join([p.get("name", ""), p.get("note", ""), p.get("accent", ""),
                        p.get("texture", ""), p.get("gender", ""),
                        p.get("age", ""), p.get("pitch", ""), c.get("title", ""),
                        c.get("kind", ""), " ".join(best_for(p))]).lower()
        return all(w in hay for w in q.split())

    def _grid(self, items: list[dict]) -> GridFlow:
        grid = GridFlow(self.MIN_CARD, 8)
        for p in items:
            from .presets_view import fit_score
            users = [n for n in self.used.get(p["id"], []) if n != self.character]
            pct, _why = fit_score(p, self.character, self.rec, users)
            tile = VoiceTile(p, users, self.current == "preset:" + p["id"], self._play,
                             self.is_playing, match=pct)
            tile.clicked.connect(self._select)
            tile.activated.connect(lambda t: self._use(t.value))
            grid.add(tile)
            self._tiles.append(tile)
        return grid

    def _play(self, pid: str):
        """A new preview stops the previous one: only its tile shows as playing."""
        for t in self._tiles:
            if t.pid != pid:
                try:
                    if t._playing.isActive():
                        t.stop_playing()
                except RuntimeError:
                    pass
        self.on_play(pid)

    def _heading(self, v, title: str, sub: str = ""):
        head = QWidget()
        head.setObjectName("transparent")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 6, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(section(title))
        if sub:
            hl.addWidget(ElidedLabel(sub, "muted"), 1)
        else:
            hl.addStretch(1)
        v.addWidget(head)
        self._heads.append((head, f"{title}  ·  {sub}" if sub else title))

    def _fill_jump(self):
        """The group chips over the list: a click scrolls to that group."""
        from .components import chip
        while self.jump.count():
            w = self.jump.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        from .components import button as _button
        for head, text in self._heads:
            short = _sentence(text.split("  ·  ")[0])
            # links (they scroll the list), not tags
            c = _button(short, "", "ghost", tip=f"Go to {short}",
                        slot=lambda _=False, h=head: self.scroll.verticalScrollBar().setValue(
                            h.y()))
            self.jump.addWidget(c)

    def _build(self):
        keep = self._sel.value if self._sel is not None else None
        self._tiles, self._sel, self._heads = [], None, []
        body = QWidget()
        body.setObjectName("transparent")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 4, 12, 4)
        v.setSpacing(10)
        searching = bool(self.search.text().strip())
        role = self.rec.get("role", "")
        by_id = {p["id"]: p for p in self.presets}
        cur = by_id.get(self.current[7:]) if self.current.startswith("preset:") else None
        if cur is not None and not searching:
            self._heading(v, "Current voice")
            v.addWidget(self._grid([cur]))
        favs = [by_id[f] for f in self.favorites if f in by_id and self._match(by_id[f])]
        if favs and not searching:
            self._heading(v, f"\u2605 Favourites ({len(favs)})", "starred on the Voices page")
            v.addWidget(self._grid(favs))
        if not searching:
            sug = [p for p in suggestions(self.presets, self.rec.get("gender", "unknown"),
                                          role, self.used, self.current[7:]
                                          if self.current.startswith("preset:") else "")
                   if self._match(p)]
            if sug:
                why = f"role: {role}" if role else "same gender, not used yet"
                self._heading(v, f"Suggested for {self.character}", why)
                v.addWidget(self._grid(sug))
        shown = 0
        for c in CATEGORIES:
            items = [p for p in self.presets if category_of(p) == c["key"] and self._match(p)]
            if not items:
                continue
            shown += len(items)
            self._heading(v, f"{c['title']} ({len(items)})",
                          f"{c['kind']}, best for {', '.join(c['best_for'])}"
                          if c["best_for"] else c["kind"])
            v.addWidget(self._grid(items))
        if not searching and self.others:
            self._heading(v, "Other voices")
            for text, value in self.others:
                if value is None:
                    v.addWidget(label(text, "faint"))
                    continue
                row = QHBoxLayout()
                row.addWidget(label(text + ("   (current)" if value == self.current else "")), 1)
                b = button("Use", slot=lambda _=False, val=value: self._use(val))
                b.setEnabled(value != self.current)
                row.addWidget(b)
                v.addLayout(row)
        elif searching and not shown:
            v.addWidget(label("No voice matches that search.", "muted"))
        v.addStretch(1)
        self.scroll.setWidget(body)
        self._fill_jump()
        sel = next((t for t in self._tiles if t.value == keep), None) or \
            next((t for t in self._tiles if t.is_current), None) or \
            (self._tiles[0] if self._tiles else None)
        self._select(sel, scroll=False)
        QTimer.singleShot(0, self._update_sticky)

    # ---------------------------------------------------------- selection
    def _select(self, tile: VoiceTile | None, scroll: bool = True):
        if self._sel is not None and self._sel is not tile:
            try:
                self._sel.set_selected(False)
            except RuntimeError:
                pass
        self._sel = tile
        if tile is not None:
            tile.set_selected(True)
            if scroll:
                self.scroll.ensureWidgetVisible(tile, 0, 40)
        self.b_use.setEnabled(tile is not None and tile.value != self.current)
        self.b_use.setToolTip("")
        if tile is None:
            self.b_use.setText("Use voice")
        elif tile.value == self.current:
            # the button always names its action; why it's off is in the tooltip
            self.b_use.setText("Use voice")
            self.b_use.setToolTip(f"Already {self.character}'s voice")
        else:
            self.b_use.setText(f"Use {tile.name} for {self.character}")

    def _use_selected(self):
        if self._sel is not None and self._sel.value != self.current:
            self._use(self._sel.value)

    def _move(self, dx: int, dy: int):
        tiles = [t for t in self._tiles if t.isVisible()] or self._tiles
        if not tiles:
            return
        if self._sel not in tiles:
            self._select(tiles[0])
            return
        body = self.scroll.widget()
        pos = {t: t.mapTo(body, QPoint(t.width() // 2, t.height() // 2)) for t in tiles}
        me = pos[self._sel]
        if dx:
            i = tiles.index(self._sel) + dx
            if 0 <= i < len(tiles):
                self._select(tiles[i])
            return
        cand = [t for t in tiles if (pos[t].y() - me.y()) * dy > 10]
        if cand:
            best = min(cand, key=lambda t: (abs(pos[t].y() - me.y()), abs(pos[t].x() - me.x())))
            # the nearest row in that direction, the card closest in x on it
            row_y = pos[best].y()
            same = [t for t in cand if abs(pos[t].y() - row_y) < 10]
            self._select(min(same, key=lambda t: abs(pos[t].x() - me.x())))

    def keyPressEvent(self, e):
        k = e.key()
        if self.search.hasFocus() and k not in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Return,
                                                Qt.Key_Enter, Qt.Key_Escape):
            return super().keyPressEvent(e)
        if k in (Qt.Key_Left, Qt.Key_Right):
            self._move(-1 if k == Qt.Key_Left else 1, 0)
        elif k in (Qt.Key_Up, Qt.Key_Down):
            self._move(0, -1 if k == Qt.Key_Up else 1)
        elif k == Qt.Key_Space and self._sel is not None:
            self._sel.play()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._use_selected()
        else:
            super().keyPressEvent(e)

    # ---------------------------------------------------------- sticky headings
    def _update_sticky(self):
        body = self.scroll.widget()
        if body is None or not self._heads:
            self.sticky.hide()
            return
        top = self.scroll.verticalScrollBar().value()
        current = None
        for head, text in self._heads:
            try:
                y = head.mapTo(body, QPoint(0, 0)).y()
            except RuntimeError:
                continue
            if y <= top:
                current = text
            else:
                break
        if current is None or top <= 4:
            self.sticky.hide()
            return
        w = self.scroll.viewport().width()
        self.sticky.setText(self.sticky.fontMetrics().elidedText(current, Qt.ElideRight, w - 24))
        self.sticky.setGeometry(0, 0, w, 30)
        self.sticky.show()
        self.sticky.raise_()

    def _use(self, value: str):
        self.choice = value
        self.accept()

    # for tests
    def tiles(self) -> list[VoiceTile]:
        return list(self._tiles)
