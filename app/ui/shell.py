"""Application shell: the icon rail, page toolbars, page stack and status bar."""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal)
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import theme
from .components import Dot, ElidedLabel, IconLabel, icon_button, label

RAIL_W = 64                       # the icon rail (AB 1): pages are icons, names in tooltips
SIDEBAR_W = SIDEBAR_MINI = RAIL_W  # (old names: the rail never changes width)


class NavButton(QPushButton):
    """A page in the rail: a 40 px icon button; its name is the tooltip and the
    accessible name (screen readers)."""

    SIZE = 40

    def __init__(self, icon: str, text: str, shortcut: str):
        super().__init__()
        self.setObjectName("rail")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._icon, self._text, self._sc = icon, text, shortcut
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setIconSize(QSize(18, 18))
        self.setToolTip(f"{text}   {shortcut}")
        self.setAccessibleName(text)
        self._update_icon()
        self.toggled.connect(lambda _on: self._update_icon())

    def text_label(self) -> str:
        return self._text

    def _update_icon(self):
        col = "ACCENT" if self.isChecked() else "TEXT_2"
        self.setIcon(theme.icon(self._icon, col, 18, active="ACCENT" if self.isChecked()
                                else "TEXT"))

    def set_compact(self, _on: bool):
        """(The rail is always icons.)"""


class GameTile(QAbstractButton):
    """The current game at the top of the rail: its cover (or initials), a ring in the
    accent and a status dot (green reading, amber paused). Click: the game switcher."""

    W, H = 44, 58

    def __init__(self):
        super().__init__()
        self.setObjectName("gameTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.W + 8, self.H + 8)
        self._name = ""
        self._cover: QPixmap | None = None
        self._dot = ""                    # "" / colour role
        self.setAccessibleName("Switch game")

    def set_game(self, name: str, cover_path: str | None):
        self._name = name or ""
        pm = QPixmap(cover_path) if cover_path else QPixmap()
        self._cover = None if pm.isNull() else pm.scaled(
            self.W * 2, self.H * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self.setToolTip(f"{self._name}: switch game" if self._name else "Pick a game")
        self.setAccessibleName(f"Game: {self._name}. Switch game" if self._name
                               else "Pick a game")
        self.update()

    def set_dot(self, role: str):
        if role != self._dot:
            self._dot = role
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, self.W, self.H)
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        if self._cover is not None:
            p.save()
            p.setClipPath(path)
            pm = self._cover
            sx = max(0, (pm.width() - self.W * 2) // 2)
            sy = max(0, (pm.height() - self.H * 2) // 2)
            p.drawPixmap(r, pm, QRectF(sx, sy, self.W * 2, self.H * 2))
            p.restore()
        else:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor(theme.HOVER))
            g.setColorAt(1, QColor(theme.ELEVATED))
            p.fillPath(path, g)
            p.setPen(QColor(theme.TEXT_2))
            f = QFont(theme.HEAD)
            f.setPixelSize(15)
            f.setWeight(QFont.Bold)
            p.setFont(f)
            initials = "".join(w[0] for w in self._name.split()[:2]).upper() or "+"
            p.drawText(r, Qt.AlignCenter, initials)
        ring = QColor(theme.ACCENT if (self.underMouse() or self.isDown()) else theme.BORDER_HOVER)
        p.setPen(QPen(ring, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 10, 10)
        if self._dot:
            c = QColor(theme.resolve(self._dot))
            d = QRectF(r.right() - 7, r.bottom() - 7, 12, 12)
            p.setPen(QPen(QColor(theme.SIDEBAR), 2))
            p.setBrush(c)
            p.drawEllipse(d)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.ACCENT), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 12, 12)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class Sidebar(QWidget):
    """The 64 px icon rail: the game tile on top, the pages, Settings at the bottom.
    (Kept as "Sidebar": the window and tests talk to it by that name.)"""
    page_requested = Signal(int)
    collapse_toggled = Signal(bool)

    def __init__(self, logo_path: str = ""):
        super().__init__()
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(RAIL_W)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(6)
        self.top = QVBoxLayout()            # the game tile
        self.top.setAlignment(Qt.AlignHCenter)
        self.top.setSpacing(0)
        lay.addLayout(self.top)
        lay.addSpacing(8)
        self.items: list[NavButton] = []
        self.nav = QVBoxLayout()
        self.nav.setSpacing(6)
        self.nav.setAlignment(Qt.AlignHCenter)
        lay.addLayout(self.nav)
        lay.addStretch(1)
        self.bottom = QVBoxLayout()
        self.bottom.setSpacing(6)
        self.bottom.setAlignment(Qt.AlignHCenter)
        lay.addLayout(self.bottom)
        self.compact = True
        self.compact_hide: list = []
        self.compact_show: list = []

    def add(self, icon: str, text: str, shortcut: str, bottom: bool = False) -> int:
        b = NavButton(icon, text, shortcut)
        i = len(self.items)
        b.clicked.connect(lambda _=False, i=i: self.page_requested.emit(i))
        self.items.append(b)
        (self.bottom if bottom else self.nav).addWidget(b, 0, Qt.AlignHCenter)
        return i

    def select(self, i: int):
        for k, b in enumerate(self.items):
            b.setChecked(k == i)

    def toggle(self):
        """(Ctrl+B: the rail has nothing to fold; kept so the shortcut does no harm.)"""

    def set_compact(self, on: bool, animate: bool = False):
        """(The rail is always compact.)"""


class PageHeader(QWidget):
    """Top bar of every page, 56 px: title (and a smaller subtitle under it) on the left,
    actions on the right in a fixed order: the one primary button, then secondary
    buttons, then icon buttons (tooltips), destructive ones last."""

    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        self.setObjectName("toolbar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(theme.HEADER_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 0, 16, 0)
        lay.setSpacing(8)
        head = QVBoxLayout()
        head.setSpacing(0)
        head.addStretch(1)
        self.title = ElidedLabel(title, "pageTitle")
        self.title.setMinimumWidth(80)
        head.addWidget(self.title)
        self.subtitle = ElidedLabel(subtitle, "pageSubtitle")
        head.addWidget(self.subtitle)
        head.addStretch(1)
        self.head = head
        if not subtitle:
            self.subtitle.hide()
        lay.addLayout(head, 1)
        self.actions = lay                       # (callers that insert widgets themselves)
        self._groups = {}
        for k in ("primary", "secondary", "icon", "danger"):
            g = QHBoxLayout()
            g.setSpacing(4 if k in ("icon", "danger") else 8)
            lay.addLayout(g)
            self._groups[k] = g

    @staticmethod
    def kind_of(w: QWidget) -> str:
        n = w.objectName()
        if n in ("primary", "dangerSolid"):
            return "primary"
        if n == "iconDanger":
            return "danger"
        if n == "icon":
            return "icon"
        return "secondary"

    def add(self, *widgets):
        for w in widgets:
            if w is None:
                continue                          # spacing comes from the groups
            self._groups[self.kind_of(w)].addWidget(w)

    def set_subtitle(self, text: str):
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))

    def set_subtitle_widget(self, w: QWidget):
        """A richer subtitle line (e.g. stats + a live timer) in place of the text one."""
        self.subtitle.hide()
        self.head.insertWidget(self.head.indexOf(self.subtitle) + 1, w)


class Page(QWidget):
    """A page = header + body."""

    def __init__(self, title: str, body: QWidget | None = None, subtitle: str = ""):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = PageHeader(title, subtitle)
        lay.addWidget(self.header)
        self.body_layout = lay
        if body is not None:
            lay.addWidget(body, 1)

    def set_body(self, body: QWidget):
        self.body_layout.addWidget(body, 1)


class ToolRow(QWidget):
    """A toolbar row inside a page (for a tab within the page). Same add() and order as
    the page header: primary, secondary, icon buttons, destructive; right-aligned."""

    def __init__(self, lead: QWidget | None = None):
        super().__init__()
        self.setObjectName("transparent")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 10, 16, 4)
        lay.setSpacing(8)
        if lead is not None:
            lay.addWidget(lead)
        lay.addStretch(1)
        self._groups = {}
        for k in ("primary", "secondary", "icon", "danger"):
            g = QHBoxLayout()
            g.setSpacing(4 if k in ("icon", "danger") else 8)
            lay.addLayout(g)
            self._groups[k] = g

    def add(self, *widgets):
        for w in widgets:
            if w is not None:
                self._groups[PageHeader.kind_of(w)].addWidget(w)


class FadeStack(QStackedWidget):
    """Page stack with a short fade when switching (180 ms; none with reduced motion)."""

    def set_page(self, i: int):
        if i == self.currentIndex():
            return
        self.setCurrentIndex(i)
        ms = theme.motion(180)
        if not ms:
            return
        w = self.currentWidget()
        fx = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(fx)
        a = QPropertyAnimation(fx, b"opacity", w)
        a.setDuration(ms)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.finished.connect(lambda w=w: w.setGraphicsEffect(None))
        a.start(QPropertyAnimation.DeleteWhenStopped)


class TabsAdapter:
    """Keeps the old QTabWidget-style calls working (setCurrentWidget, currentWidget,
    currentChanged, setCurrentIndex, indexOf) on top of the sidebar + page stack."""

    def __init__(self, stack: FadeStack, sidebar: Sidebar, pages: list[QWidget],
                 content_of: dict):
        self.stack, self.sidebar, self.pages = stack, sidebar, pages
        self._content_of = content_of       # inner widget -> page index
        # Tabs inside a page: content -> (its QStackedWidget, index). Widgets only, no
        # callbacks: a lambda holding the window here would make a reference cycle that
        # Python's GC may then free on a worker thread (a crash in Qt).
        self._inner: dict = {}
        self.currentChanged = stack.currentChanged

    def setCurrentIndex(self, i: int):
        if 0 <= i < len(self.pages):
            self.stack.set_page(i)
            self.sidebar.select(i)

    def currentIndex(self) -> int:
        return self.stack.currentIndex()

    def indexOf(self, w) -> int:
        if w in self.pages:
            return self.pages.index(w)
        return self._content_of.get(id(w), -1)

    def setCurrentWidget(self, w):
        i = self.indexOf(w)
        if i >= 0:
            self.setCurrentIndex(i)
            inner = self._inner.get(id(w))
            if inner:
                inner[0].setCurrentIndex(inner[1])   # a tab inside the page (Fix-ups)

    def currentWidget(self):
        """The content widget being shown, like QTabWidget: the page's main content, or
        the tab inside the page that is open (e.g. Screenshot on the Read page)."""
        i = self.stack.currentIndex()
        default = None
        for wid, idx in self._content_of.items():
            if idx != i:
                continue
            inner = self._inner.get(wid)
            if inner is None:
                default = default or self._widgets[wid]
            elif inner[0].currentIndex() == inner[1]:
                return self._widgets[wid]
        if default is not None:
            return default
        return self.pages[i] if 0 <= i < len(self.pages) else None

    _widgets: dict = {}

    def register(self, content, index: int, inner: tuple | None = None):
        """inner: (QStackedWidget, i) when the content is a tab inside the page."""
        if not hasattr(self, "_inner"):
            self._inner = {}
        self._content_of[id(content)] = index
        self._widgets[id(content)] = content
        if inner:
            self._inner[id(content)] = inner

    def count(self) -> int:
        return len(self.pages)


class StatusSegment(QWidget):
    """A piece of the status bar: optional dot or icon + text. Emits clicked when it
    has a click action (set_clickable)."""
    clicked = Signal(object)            # global position

    def __init__(self, icon: str = "", text: str = "", dot: bool = False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(6)
        self.dot = Dot() if dot else None
        if self.dot:
            lay.addWidget(self.dot)
        if icon:
            self.ic = IconLabel(icon, "TEXT_2", 12)
            lay.addWidget(self.ic)
        self.text = ElidedLabel(text)
        self.text.setMinimumWidth(30)
        lay.addWidget(self.text, 1)
        self._clickable = False
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def set(self, text: str, color: str | None = None, pulse: bool = False, tip: str = ""):
        self.text.setText(text)
        if self.dot is not None and color:
            self.dot.set_color(color, pulse)
        self.setToolTip(tip or (text if self.text.toolTip() else ""))

    def set_clickable(self, on: bool = True):
        self._clickable = on
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)

    def mousePressEvent(self, e):
        if self._clickable and e.button() == Qt.LeftButton:
            self.clicked.emit(self.mapToGlobal(self.rect().topLeft()))
            return
        super().mousePressEvent(e)
