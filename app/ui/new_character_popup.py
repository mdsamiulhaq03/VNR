"""A small card that pops up when a new character speaks for the first time.

It floats over the game (frameless, top-most, never takes focus and is hidden from
screen capture, like the chat head), so a wrong gender or voice can be fixed on the
spot: swap Female/Male, pick another voice, or add the character to Main. It goes after
a few seconds (hovering keeps it). Several new characters at once become one card:
"3 new characters: … · Review in Cast".
"""
from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..config import NARRATOR
from . import theme
from .chat_head import _FLAGS, _overlay
from .components import Avatar, ElidedLabel, button, icon_button, label


class NewCharacterPopup(QWidget):
    """actions: move(name, "male"|"female"), voice(name), main(name), review(names).
    info(name) -> dict(rec=…, voice=label, portrait=path or None)."""

    SHOW_MS = 8000
    WIDTH = 380
    MARGIN = 16

    def __init__(self, actions: dict[str, Callable], info: Callable[[str], dict],
                 anchor: Callable[[], QRect | None] = lambda: None):
        super().__init__(None, _FLAGS)
        self.actions, self.info, self.anchor = actions, info, anchor
        _overlay(self)
        self.names: list[str] = []
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("toastFrame")
        self.frame.setAttribute(Qt.WA_StyledBackground, True)
        outer.addWidget(self.frame)
        self.setFixedWidth(self.WIDTH)
        self._body: QWidget | None = None
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        inner = QWidget()
        inner.setObjectName("transparent")
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(14, 12, 10, 12)
        fl.addWidget(inner)
        from .components import TimerEdge
        self.edge = TimerEdge(self._timer, "ACCENT")   # time left before it goes
        fl.addWidget(self.edge)

    # ------------------------------------------------------------ content
    def add(self, name: str):
        """A new character spoke: show it (or add it to the card already showing)."""
        self.add_many([name])

    def add_many(self, names: list[str]):
        names = [n for n in names if n and n != NARRATOR]
        if not names:
            return
        if not self.isVisible():
            self.names = []
        for n in names:
            if n not in self.names:
                self.names.append(n)
        self._rebuild()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(self.SHOW_MS)

    def _clear(self):
        if self._body is not None:
            self._lay.removeWidget(self._body)
            self._body.hide()               # gone now (deleteLater only frees it later)
            self._body.deleteLater()
            self._body = None

    def _rebuild(self):
        self._clear()
        body = QWidget()
        body.setObjectName("transparent")
        if len(self.names) == 1:
            self._one(body, self.names[0])
        else:
            self._many(body, self.names)
        self._lay.addWidget(body)
        self._body = body
        body.show()                                  # (measured below: must be shown)
        self._lay.activate()
        self.frame.layout().activate()
        self.setFixedHeight(self.sizeHint().height())      # (never the last card's size)

    def _close_button(self):
        return icon_button("x", "Close", self.hide, size=14)

    def _one(self, body: QWidget, name: str):
        d = self.info(name) or {}
        rec = d.get("rec") or {}
        h = QHBoxLayout(body)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        av = Avatar(name, 40)
        av.set_name(name, 40, theme.char_colour(rec))
        av.set_image(d.get("portrait"))
        h.addWidget(av, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label("FIRST LINE JUST NOW", "overline"))
        col_ = theme.resolve(theme.char_colour(rec)) if theme.char_colour(rec) else theme.TEXT
        t = QLabel(f"<span style='color:{col_}'>{html.escape(name)}</span>")
        t.setObjectName("popupName")
        t.setTextFormat(Qt.RichText)
        col.addWidget(t)
        g = rec.get("gender", "unknown")
        gtxt = {"female": "female", "male": "male"}.get(g, "gender not known")
        if g in ("female", "male") and rec.get("gender_auto", True):
            gtxt = "guessed " + gtxt
        voice = d.get("voice") or ""
        col.addWidget(label(gtxt, "footnote"))
        # Female | Male (the current one lit; the other switches, with a fitting voice)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        seg.setContentsMargins(0, 6, 0, 0)
        for gk, gt in (("female", "Female"), ("male", "Male")):
            b = button(gt, "", checkable=True,
                       tip=f"{name} is {gk}" + ("" if g == gk else
                                                 ": switch (with a fitting voice)"))
            from .components import gender_icon
            b.setIcon(gender_icon(gk, 11))
            b.setObjectName("segLeft" if gk == "female" else "segRight")
            b.setChecked(g == gk)
            if g != gk:
                b.clicked.connect(lambda _=False, gk=gk: self._act("move", name, gk))
            else:
                b.clicked.connect(lambda _=False, b=b: b.setChecked(True))
            seg.addWidget(b, 1)
        col.addLayout(seg)
        # the voice: hear it, change it
        vbox = QFrame()                              # the voice, in a field
        vbox.setObjectName("fieldBox")
        vrow = QHBoxLayout(vbox)
        vrow.setSpacing(6)
        vrow.setContentsMargins(6, 2, 4, 2)
        play = icon_button("play", f"Hear {name}'s voice",
                           lambda: self._act("play", name), size=14)
        vrow.addWidget(play)
        vrow.addWidget(ElidedLabel(voice or "Voice", ""), 1)
        vrow.addWidget(button("Change voice", "", "ghost", tip="Choose another voice",
                              slot=lambda: self._act("voice", name)))
        col.addSpacing(4)
        col.addWidget(vbox)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 4, 0, 0)
        in_main = rec.get("main_cast") is True
        row.addWidget(button("In Main" if in_main else "Add to Main", "star",
                             "ghost" if in_main else "primary",
                             tip="Add to your Main characters (voice made ahead)",
                             slot=lambda: self._act("main", name)))
        row.addWidget(button("Open in Cast", "", "link", tip="Their card on the Cast page",
                             slot=lambda: self._act("review", [name])))
        row.addStretch(1)
        row.addWidget(label("hover keeps it", "footnote"))
        col.addLayout(row)
        h.addLayout(col, 1)
        h.addWidget(self._close_button(), 0, Qt.AlignTop)

    def _many(self, body: QWidget, names: list[str]):
        """Several new characters: one compact row (their faces, who, Review in Cast)."""
        h = QHBoxLayout(body)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        faces = QHBoxLayout()
        faces.setSpacing(2)
        for n in names[:3]:
            d = self.info(n) or {}
            av = Avatar(n, 26)
            av.set_name(n, 26, theme.char_colour(d.get("rec") or {}))
            av.set_image(d.get("portrait"))
            faces.addWidget(av)
        h.addLayout(faces)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(ElidedLabel(f"{len(names)} new characters", "strong"))
        shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5
                                        else "")
        col.addWidget(ElidedLabel(shown, "footnote"))
        h.addLayout(col, 1)
        h.addWidget(button("Review in Cast", "", "link", tip="Check their gender and voice",
                           slot=lambda: self._act("review", list(names))))
        h.addWidget(self._close_button())

    def _act(self, what: str, *args):
        fn = self.actions.get(what)
        if what in ("review", "voice"):
            self.hide()
        if fn is not None:
            fn(*args)
        if what in ("move", "main") and self.isVisible() and len(self.names) == 1:
            self._rebuild()                      # show the new gender / voice / star
            self._timer.start(self.SHOW_MS)

    # ------------------------------------------------------------ placement
    def _place(self):
        """Top-right of the game window (else of the screen), inside the screen."""
        self.adjustSize()
        area = None
        try:
            area = self.anchor()
        except Exception:
            area = None
        scr = QGuiApplication.primaryScreen()
        if area is not None and area.width() > 0:
            scr = QGuiApplication.screenAt(area.center()) or scr
        avail = scr.availableGeometry()
        box = area.intersected(avail) if area is not None and area.width() > 0 else avail
        if box.isEmpty():
            box = avail
        x = box.right() - self.width() - self.MARGIN
        y = box.top() + self.MARGIN
        self.move(QPoint(max(avail.left(), x), max(avail.top(), y)))

    # Hovering keeps it; leaving restarts the count.
    def enterEvent(self, e):
        self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e):
        if self.isVisible():
            self._timer.start(3000)
        super().leaveEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)
