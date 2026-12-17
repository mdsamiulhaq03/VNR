"""The Achievements page: your level and XP, what's unlocked, the latest unlocks, and
every achievement (global and per game) with filters, search and a detail panel.

The page shows what app/achievements works out; it never unlocks anything itself."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout,
                               QWidget)

from ..achievements import defs, engine
from . import theme
from .ach_widgets import AchCard, _day, _font, detail
from .components import (EmptyState, GridFlow, SearchField, SegmentedControl, StatCard,
                         ValueBar, chip, label)

SORTS = [("progress", "Closest first"), ("rarity", "Rarest first"),
         ("recent", "Recently unlocked"), ("name", "Name")]


class LevelBadge(QWidget):
    """The level in a ring that fills with the XP towards the next level."""

    def __init__(self, size: int = 96):
        super().__init__()
        self.level, self.frac = 1, 0.0
        self.setFixedSize(size, size)

    def set(self, level: int, frac: float):
        self.level, self.frac = level, max(0.0, min(1.0, frac))
        self.setAccessibleName(f"Level {level}, {self.frac * 100:.0f}% to the next")
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(7, 7, -7, -7)
        p.setPen(QPen(QColor(theme.TRACK), 9))
        p.drawEllipse(r)
        pen = QPen(QColor(theme.ACCENT), 9)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        if self.frac > 0:
            p.drawArc(r, 90 * 16, -int(self.frac * 360 * 16))
        p.setPen(QColor(theme.TEXT_3))
        p.setFont(_font(10, QFont.Bold))
        p.drawText(QRectF(0, r.top() + 18, self.width(), 14), Qt.AlignCenter, "LEVEL")
        p.setPen(QColor(theme.TEXT))
        p.setFont(_font(30, QFont.Bold, head=True))
        p.drawText(QRectF(0, r.top() + 28, self.width(), 40), Qt.AlignCenter, str(self.level))


class RarityStrip(QWidget):
    """Unlocked / total per rarity, as five small coloured counters."""

    def __init__(self):
        super().__init__()
        self.counts: dict[str, tuple[int, int]] = {}
        self.setFixedHeight(46)

    def set(self, counts):
        self.counts = counts
        self.setAccessibleName(", ".join(f"{defs.RARITY_LABEL[r]} {a} of {t}"
                                         for r, (a, t) in counts.items()))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(defs.RARITIES)
        gap = 8
        w = (self.width() - gap * (n - 1)) / n
        for i, r in enumerate(defs.RARITIES):
            a, t = self.counts.get(r, (0, 0))
            box = QRectF(i * (w + gap), 0, w, self.height())
            c = QColor(theme.rarity(r))
            bg = QColor(c)
            bg.setAlphaF(0.10)
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(box, 10, 10)
            p.setPen(c)
            p.setFont(_font(10.5, QFont.Bold))
            p.drawText(box.adjusted(12, 6, -12, 0), Qt.AlignLeft | Qt.AlignTop,
                       defs.RARITY_LABEL[r].upper())
            p.setPen(QColor(theme.TEXT))
            p.setFont(_font(14, QFont.Bold, head=True))
            p.drawText(box.adjusted(12, 0, -12, -6), Qt.AlignLeft | Qt.AlignBottom,
                       f"{a}")
            p.setPen(QColor(theme.TEXT_3))
            p.setFont(_font(11.5))
            p.drawText(box.adjusted(12, 0, -12, -7), Qt.AlignRight | Qt.AlignBottom,
                       f"of {t}")


class AchievementsView(QWidget):
    """provider() -> (items: list[Progress], tracked_since: float)."""

    def __init__(self, provider: Callable[[], tuple[list, float]]):
        super().__init__()
        self.provider = provider
        self.items: list = []
        self.tracked_since = 0.0
        self._sig = None
        self._cat = ""                    # "" = every category
        self._pop = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("clear")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("transparent")
        self.scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(28, 22, 28, 28)
        v.setSpacing(16)
        self._lay = v

        # ---- hero: level, XP, the numbers
        hero = QFrame()
        hero.setObjectName("card")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(20, 18, 20, 18)
        hl.setSpacing(20)
        self.badge = LevelBadge(104)
        hl.addWidget(self.badge, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(label("ACHIEVEMENT LEVEL", "overline"))
        self.lbl_level = label("", "heroTitle")
        col.addWidget(self.lbl_level)
        self.xp_bar = ValueBar(0, 8, "ACCENT")
        self.xp_bar.setMaximumWidth(420)
        col.addWidget(self.xp_bar)
        self.lbl_xp = label("", "footnote")
        col.addWidget(self.lbl_xp)
        col.addStretch(1)
        hl.addLayout(col, 1)
        # the closest locked ones, on the right
        self.next_col = QVBoxLayout()
        self.next_col.setSpacing(6)
        nxt = QWidget()
        nxt.setObjectName("transparent")
        nxt.setFixedWidth(340)
        nxt.setLayout(self.next_col)
        hl.addWidget(nxt, 0, Qt.AlignVCenter)
        v.addWidget(hero)
        self.stats = GridFlow(min_w=170, spacing=12, fit=True)
        v.addWidget(self.stats)
        self.rarity = RarityStrip()
        v.addWidget(self.rarity)

        # ---- recently unlocked
        self.recent_head = label("Recently unlocked", "libSection")
        v.addWidget(self.recent_head)
        self.recent = GridFlow(min_w=280, spacing=12)
        self.recent.max_rows = 1
        v.addWidget(self.recent)

        # ---- filters
        tools = QHBoxLayout()
        tools.setSpacing(10)
        self.search = SearchField("Search achievements")
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(320)
        self._search_timer = QTimer(self, singleShot=True, interval=150,
                                    timeout=self._rebuild_grid)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        tools.addWidget(self.search)
        self.status = SegmentedControl([("all", "All"), ("unlocked", "Unlocked"),
                                        ("locked", "Locked")], "all")
        self.status.changed.connect(lambda _k: self._rebuild_grid())
        tools.addWidget(self.status)
        self.scope = QComboBox()
        self.scope.setAccessibleName("Which achievements")
        self.scope.currentIndexChanged.connect(lambda _i: self._rebuild_grid())
        tools.addWidget(self.scope)
        self.sort = QComboBox()
        self.sort.setAccessibleName("Sort")
        for k, t in SORTS:
            self.sort.addItem(t, k)
        self.sort.currentIndexChanged.connect(lambda _i: self._rebuild_grid())
        tools.addWidget(self.sort)
        tools.addStretch(1)
        v.addLayout(tools)
        cats = QHBoxLayout()
        cats.setSpacing(6)
        self.cat_chips: dict[str, object] = {}
        for key, text in [("", "All")] + [(k, t) for k, t, _i in defs.CATEGORIES]:
            b = chip(text, checkable=True, slot=lambda _c=False, k=key: self._set_cat(k))
            self.cat_chips[key] = b
            cats.addWidget(b)
        cats.addStretch(1)
        v.addLayout(cats)
        self.cat_chips[""].setChecked(True)

        self.groups = QVBoxLayout()
        self.groups.setSpacing(12)
        v.addLayout(self.groups)
        self.empty = EmptyState("trophy", "No achievements match",
                                "Try another search, category or filter.")
        self.empty.hide()
        v.addWidget(self.empty)
        v.addStretch(1)

    # ------------------------------------------------------------ data
    def refresh(self, force: bool = False):
        items, since = self.provider()
        sig = tuple((p.key, p.earned, round(p.value, 2)) for p in items)
        if sig == self._sig and not force:
            return
        self._sig, self.items, self.tracked_since = sig, items, since
        self._fill_scope()
        self._fill_header()
        self._rebuild_grid()

    def _fill_scope(self):
        cur = self.scope.currentData()
        games = sorted({p.game for p in self.items if p.game}, key=str.lower)
        self.scope.blockSignals(True)
        self.scope.clear()
        self.scope.addItem("All achievements", "*")
        self.scope.addItem("Global", "")
        for g in games:
            self.scope.addItem(g, g)
        i = self.scope.findData(cur) if cur is not None else 0
        self.scope.setCurrentIndex(max(0, i))
        self.scope.blockSignals(False)

    def _fill_header(self):
        s = engine.summary(self.items)
        self.badge.set(s.level, s.level_xp / s.level_need if s.level_need else 1.0)
        self.lbl_level.setText(f"Level {s.level}")
        self.xp_bar.set_value(s.level_xp / s.level_need if s.level_need else 1.0)
        self.lbl_xp.setText(f"{s.xp:,} XP  ·  {s.level_need - s.level_xp:,} XP to "
                            f"level {s.level + 1}")
        self.stats.clear()
        pct = 100 * s.unlocked / s.total if s.total else 0
        glob = [p for p in self.items if not p.game]
        self.stats.add(StatCard("trophy", "Unlocked", f"{s.unlocked:,}", f"of {s.total:,}",
                                progress=s.unlocked / s.total if s.total else 0))
        self.stats.add(StatCard("lock", "Locked", f"{s.total - s.unlocked:,}",
                                foot=f"{sum(p.ach.hidden and not p.earned for p in self.items)}"
                                     " hidden"))
        self.stats.add(StatCard("gem", "Points", f"{s.xp:,}", "XP"))
        self.stats.add(StatCard("target", "Completion", f"{pct:.0f}", "%",
                                foot=f"Global {sum(p.earned for p in glob)} of {len(glob)}"))
        self.rarity.set(s.by_rarity)
        while self.next_col.count():
            it = self.next_col.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        near = sorted((p for p in self.items if not p.earned and not p.masked
                       and p.fraction > 0), key=lambda p: -p.fraction)[:3]
        if near:
            self.next_col.addWidget(label("ALMOST THERE", "overline"))
        for p in near:
            row = QHBoxLayout()
            row.setSpacing(8)
            t = label(p.ach.title + (f"  ·  {p.game}" if p.game else ""), "footnote")
            t.setToolTip(p.ach.desc)
            row.addWidget(t, 1)
            row.addWidget(label(f"{p.fraction * 100:.0f}%", "footnote"))
            box = QWidget()
            box.setObjectName("transparent")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(3)
            bl.addLayout(row)
            bl.addWidget(ValueBar(p.fraction, 4, "ACCENT"))
            self.next_col.addWidget(box)
        rec = engine.recent(self.items, 6)
        self.recent.clear()
        for p in rec:
            self.recent.add(self._card(p))
        self.recent_head.setVisible(bool(rec))
        self.recent.setVisible(bool(rec))

    # ------------------------------------------------------------ filters
    def _set_cat(self, key: str):
        self._cat = key
        for k, b in self.cat_chips.items():
            b.setChecked(k == key)
        self._rebuild_grid()

    def visible_items(self) -> list:
        q = self.search.text().strip().lower()
        st = self.status.value()
        scope = self.scope.currentData()
        out = []
        for p in self.items:
            if self._cat and p.ach.category != self._cat:
                continue
            if st == "unlocked" and not p.earned or st == "locked" and p.earned:
                continue
            if scope not in (None, "*") and p.game != scope:
                continue
            if q:
                if p.masked:
                    continue                      # (hidden ones can't be searched for)
                hay = f"{p.ach.title} {p.ach.desc} {p.game} {p.ach.rarity}".lower()
                if q not in hay:
                    continue
            out.append(p)
        return out

    def _sorted(self, items: list) -> list:
        how = self.sort.currentData()
        rank = defs.RARITIES.index
        if how == "rarity":
            key = lambda p: (-rank(p.ach.rarity), not p.earned, p.ach.title)   # noqa: E731
        elif how == "recent":
            key = lambda p: (not p.earned, -float((p.unlock or {}).get("at") or 0),  # noqa
                             -float((p.unlock or {}).get("reached") or 0), -p.fraction)
        elif how == "name":
            key = lambda p: (p.masked, p.ach.title.lower())                    # noqa: E731
        else:   # closest first: unlocked, then nearly there, then far; hidden last
            key = lambda p: (p.masked, bool(p.game), not p.earned, -p.fraction,  # noqa
                             rank(p.ach.rarity))
        return sorted(items, key=key)

    def _card(self, p) -> AchCard:
        c = AchCard(p)
        c.clicked.connect(lambda it, c=c: self._open(it, c))
        return c

    def _rebuild_grid(self):
        while self.groups.count():
            w = self.groups.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        items = self.visible_items()
        self.cards: dict[str, AchCard] = {}
        for key, text, _icon in defs.CATEGORIES:
            group = self._sorted([p for p in items if p.ach.category == key])
            if not group:
                continue
            got = sum(p.earned for p in group)
            head = label(f"{text}   {got} / {len(group)}", "libSection")
            self.groups.addWidget(head)
            grid = GridFlow(min_w=280, spacing=12)
            for p in group:
                c = self._card(p)
                self.cards[p.key] = c
                grid.add(c)
            self.groups.addWidget(grid)
        self.empty.setVisible(not items)

    # ------------------------------------------------------------ detail
    def _open(self, item, card):
        if self._pop is not None:
            self._pop.close()
        self._pop = detail(item, self, card, self.tracked_since)

    def show_detail(self, key: str):
        """Open one achievement (from the unlock card): clear filters that hide it."""
        if key not in getattr(self, "cards", {}):
            self.search.clear()
            self.status.set_value("all")
            self.scope.setCurrentIndex(0)
            self._set_cat("")
        c = self.cards.get(key)
        if c is None:
            return
        self.scroll.ensureWidgetVisible(c, 0, 80)
        QTimer.singleShot(0, lambda: self._open(c.item, c))

    def since_text(self) -> str:
        return _day(self.tracked_since)
