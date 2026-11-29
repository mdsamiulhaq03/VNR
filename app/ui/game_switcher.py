"""The game switcher: a panel that opens from the game tile at the top of the rail.

The current game (cover, name, status, Play, ⋯ for every game action), a search box, the
other games with their covers and when they were last played, and Game setup / All games.
It only shows choices: the window does the switching (callbacks)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from . import theme
from .components import SearchField, button, float_shadow, icon_button, label


@dataclass
class GameItem:
    name: str
    cover: str | None = None        # cached cover file, if any
    last_played: float = 0.0        # epoch seconds (0 = never)
    tip: str = ""


def ago(t: float, now: float | None = None) -> str:
    """'now', '3h', '2d', '1w', '4m', '2y' since t ('' if never)."""
    if not t:
        return ""
    s = max(0.0, (now or time.time()) - t)
    for unit, n in (("y", 365 * 86400), ("m", 30 * 86400), ("w", 7 * 86400),
                    ("d", 86400), ("h", 3600)):
        if s >= n:
            return f"{int(s // n)}{unit}"
    return "now"


def cover_pixmap(path: str | None, w: int, h: int, name: str = "",
                 radius: float = 6) -> QPixmap:
    """A w×h rounded cover (cropped to fill), or the game's initials on a tile."""
    dpr = 2
    out = QPixmap(w * dpr, h * dpr)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(clip)
    src = QPixmap(path) if path else QPixmap()
    if not src.isNull():
        sc = src.scaled(w * dpr, h * dpr, Qt.KeepAspectRatioByExpanding,
                        Qt.SmoothTransformation)
        x = (sc.width() - w * dpr) // 2
        y = (sc.height() - h * dpr) // 2
        p.drawPixmap(QRectF(0, 0, w, h), sc, QRectF(x, y, w * dpr, h * dpr))
    else:
        p.fillRect(QRectF(0, 0, w, h), QColor(theme.HOVER))
        p.setPen(QColor(theme.TEXT_2))
        f = QFont(theme.HEAD)
        f.setPixelSize(max(9, h // 3))
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter,
                   "".join(x[0] for x in name.split()[:2]).upper() or "?")
    p.end()
    return out


class _GameRow(QPushButton):
    """One game in the list: small cover, name, when last played."""

    def __init__(self, item: GameItem, on_pick: Callable[[str], None]):
        super().__init__()
        self.setObjectName("gameRow")
        self.setCursor(Qt.PointingHandCursor)
        self.item = item
        self.setAccessibleName(item.name)
        if item.tip:
            self.setToolTip(item.tip)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 10, 4)
        lay.setSpacing(10)
        pic = QLabel()
        pic.setPixmap(cover_pixmap(item.cover, 22, 30, item.name, 4))
        pic.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(pic)
        name = label(item.name)
        name.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(name, 1)
        when = label(ago(item.last_played), "number")
        when.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(when)
        self.setFixedHeight(40)
        self.clicked.connect(lambda: on_pick(item.name))


class GameSwitcher(QFrame):
    """Popup panel. Callbacks: pick(name), play(), more(anchor), setup(), all_games()."""

    WIDTH = 330

    def __init__(self, parent: QWidget, current: GameItem | None, status: tuple[str, str],
                 games: list[GameItem], *, pick: Callable[[str], None],
                 play: Callable[[], None], more: Callable[[QWidget], None],
                 setup: Callable[[], None], all_games: Callable[[], None]):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setObjectName("popover")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFixedWidth(self.WIDTH)
        self._pick_cb = pick
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(10)
        lay.addWidget(label("GAME", "statLabel"))

        head = QHBoxLayout()
        head.setSpacing(12)
        if current is not None:
            pic = QLabel()
            pic.setPixmap(cover_pixmap(current.cover, 48, 64, current.name, 8))
            head.addWidget(pic)
            info = QVBoxLayout()
            info.setSpacing(3)
            info.addWidget(label(current.name, "title"))
            text, role = status
            st = label(text, "statusLine")
            st.setProperty("tone", {"OK": "ok", "WARN": "warn", "DANGER": "danger"}.get(role, ""))
            info.addWidget(st)
            head.addLayout(info, 1)
            b_play = icon_button("play", "Play: start the game", lambda: self._do(play),
                                 size=15)
            b_play.setObjectName("roundPrimary")
            b_play.setIcon(theme.icon("play", "ON_ACCENT", 15))
            b_play.setFixedSize(36, 36)
            head.addWidget(b_play)
            b_more = icon_button("ellipsis", "More for this game", size=16)
            b_more.setFixedSize(36, 36)
            b_more.clicked.connect(lambda: self._do(lambda: more(parent)))
            head.addWidget(b_more)
        else:
            head.addWidget(label("No game yet", "title"), 1)
        lay.addLayout(head)

        self.search = SearchField("Find a game…")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        # (the order is by when they were last played: say so)
        lay.addWidget(label("RECENTLY PLAYED", "statLabel"))

        self.rows: list[_GameRow] = []
        box = QWidget()
        box.setObjectName("transparent")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        for g in games:
            if current is not None and g.name == current.name:
                continue
            r = _GameRow(g, lambda n: self._do(lambda: pick(n)))
            v.addWidget(r)
            self.rows.append(r)
        self.empty = label("No other game matches.", "muted")
        self.empty.setVisible(False)
        v.addWidget(self.empty)
        v.addStretch(1)
        sc = QScrollArea()
        sc.setObjectName("clear")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(box)
        sc.setFixedHeight(min(10, max(1, len(self.rows))) * 42 + 4)
        lay.addWidget(sc)
        if not self.rows:
            self.empty.setText("Your other games show up here.")
            self.empty.setVisible(True)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addWidget(button("Game setup", "settings", slot=lambda: self._do(setup)), 1)
        foot.addWidget(button("All games", "gamepad-2", slot=lambda: self._do(all_games)), 1)
        lay.addLayout(foot)
        float_shadow(self)

    def _do(self, fn: Callable[[], None]):
        self.close()
        fn()

    def _filter(self, text: str):
        words = text.lower().split()
        shown = 0
        for r in self.rows:
            ok = all(w in r.item.name.lower() for w in words)
            r.setVisible(ok)
            shown += ok
        self.empty.setVisible(bool(self.rows) and not shown)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            first = next((r for r in self.rows if r.isVisible()), None)
            if first is not None:
                self._do(lambda: self._pick_cb(first.item.name))
                return
        super().keyPressEvent(e)

    def popup_at(self, anchor: QWidget):
        """Open to the right of the anchor (the game tile), its top level with the tile."""
        self.adjustSize()
        g = anchor.mapToGlobal(QPoint(anchor.width() + 6, -6))
        scr = anchor.screen().availableGeometry() if anchor.screen() else None
        if scr is not None:
            g.setY(max(scr.top() + 4, min(g.y(), scr.bottom() - self.height() - 4)))
        self.move(g)
        self.show()
        self.search.setFocus()



