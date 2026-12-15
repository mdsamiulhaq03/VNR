"""Command palette (Ctrl+K): jump to any page, character, voice, game or setting, or run
an action, from the keyboard.

Type to filter (every word must match; matches at the start of a word rank first),
Up/Down to move, Enter to run, Esc to close.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QDialog, QFrame, QListWidget, QListWidgetItem,
                               QStyledItemDelegate, QVBoxLayout)

from . import theme
from .components import SearchField, float_shadow, label


@dataclass
class Command:
    title: str
    kind: str                       # "Page", "Action", "Character", "Voice", "Game", "Setting"
    run: Callable[[], None]
    icon: str = ""
    keys: str = ""                  # shortcut shown on the right
    words: str = ""                 # extra search words


def score(cmd: Command, query: str) -> int | None:
    """Higher is better; None = no match. Every word of the query must appear."""
    q = query.strip().lower()
    if not q:
        return 0
    hay = f"{cmd.title} {cmd.kind} {cmd.words}".lower()
    title = cmd.title.lower()
    total = 0
    for w in q.split():
        i = hay.find(w)
        if i < 0:
            return None
        if title.startswith(w):
            total += 30
        elif f" {w}" in f" {title}":
            total += 20
        elif w in title:
            total += 10
        else:
            total += 1
    return total + (5 if cmd.kind == "Action" else 0)


def ranked(commands: list[Command], query: str, limit: int = 60) -> list[Command]:
    scored = [(s, i, c) for i, c in enumerate(commands)
              if (s := score(c, query)) is not None]
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [c for _s, _i, c in scored[:limit]]


_KEYS = Qt.UserRole + 1


class _KeysDelegate(QStyledItemDelegate):
    """A command row as usual, plus its shortcut as a keycap at the right edge."""

    def paint(self, p: QPainter, opt, index):
        super().paint(p, opt, index)
        keys = index.data(_KEYS)
        if not keys:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(theme.SANS)
        f.setPixelSize(theme.FS_XS)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(keys) + 14
        r = QRectF(opt.rect.right() - 10 - w, opt.rect.center().y() - 10, w, 20)
        p.setPen(QColor(theme.BORDER_HOVER))
        p.setBrush(QColor(theme.ELEVATED))
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(r, Qt.AlignCenter, keys)
        p.restore()


class CommandPalette(QDialog):
    def __init__(self, parent, commands: list[Command]):
        super().__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAccessibleName("Command palette")
        self.commands = commands
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("sheetCard")
        float_shadow(card, 32, 10)
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(6)
        self.search = SearchField("Type a command, page, character, voice, game or setting")
        self.search.setAccessibleName("Search commands")
        self.search.textChanged.connect(self._refresh)
        self.search.installEventFilter(self)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("paletteList")
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setItemDelegate(_KeysDelegate(self.list))
        self.list.setUniformItemSizes(True)
        from PySide6.QtCore import QSize
        self.list.setIconSize(QSize(16, 16))
        self.list.itemActivated.connect(self._run)
        self.list.itemClicked.connect(self._run)
        lay.addWidget(self.list, 1)
        self.hint = label("↑↓ to move  ·  Enter to run  ·  Esc to close", "footnote")
        lay.addWidget(self.hint)
        self.resize(620, 440)
        self._refresh("")

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.search and e.type() == QEvent.KeyPress:
            k = e.key()
            if k in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp):
                n = self.list.count()
                if n:
                    step = {Qt.Key_Down: 1, Qt.Key_Up: -1, Qt.Key_PageDown: 8,
                            Qt.Key_PageUp: -8}[k]
                    r = max(0, min(n - 1, self.list.currentRow() + step))
                    d = 1 if step > 0 else -1
                    while 0 <= r < n and self.list.item(r).data(Qt.UserRole) is None:
                        r += d                          # (a group heading)
                    if 0 <= r < n:
                        self.list.setCurrentRow(r)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it is not None:
                    self._run(it)
                return True
            if k == Qt.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, e)

    GROUPS = {"Page": "Pages", "Action": "Actions", "Character": "Characters",
              "Voice": "Voices", "Game": "Games", "Setting": "Settings"}

    def _refresh(self, text: str):
        """The results grouped under a heading per kind (groups in the order of their best
        result)."""
        self.list.clear()
        found = ranked(self.commands, text)
        order: list[str] = []
        for c in found:
            if c.kind not in order:
                order.append(c.kind)
        for kind in order:
            head = QListWidgetItem(self.GROUPS.get(kind, kind).upper())
            head.setFlags(Qt.NoItemFlags)
            head.setData(Qt.UserRole, None)
            head.setForeground(QColor(theme.TEXT_2))
            f = head.font()
            f.setPointSizeF(max(7.0, f.pointSizeF() - 1.5))
            f.setBold(True)
            head.setFont(f)
            self.list.addItem(head)
            for c in [c for c in found if c.kind == kind]:
                self._add(c)
        first = next((i for i in range(self.list.count())
                      if self.list.item(i).data(Qt.UserRole) is not None), -1)
        if first >= 0:
            self.list.setCurrentRow(first)

    def _add(self, c: Command):
        it = QListWidgetItem(c.title)
        it.setData(_KEYS, c.keys.replace("Return", "Enter") if c.keys else "")
        if c.icon:
            it.setIcon(theme.icon(c.icon, "TEXT_2", 16))
        it.setToolTip(c.kind)
        it.setData(Qt.UserRole, c)
        self.list.addItem(it)

    def visible_titles(self) -> list[str]:
        return [self.list.item(i).data(Qt.UserRole).title for i in range(self.list.count())
                if self.list.item(i).data(Qt.UserRole) is not None]

    def _run(self, it):
        cmd = it.data(Qt.UserRole)
        self.accept()
        if cmd is not None:
            cmd.run()

    def popup(self):
        p = self.parentWidget()
        if p is not None:
            g = p.geometry()
            w = min(640, max(420, int(g.width() * 0.6)))
            self.resize(w, min(480, int(g.height() * 0.7)))
            top = p.mapToGlobal(p.rect().topLeft())
            self.move(top.x() + (p.width() - w) // 2, top.y() + 72)
        self.show()
        self.search.setFocus()
