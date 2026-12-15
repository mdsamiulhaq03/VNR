"""Reusable building blocks of the VN Reader design system."""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QRectF,
                            QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QLayout, QLineEdit, QMenu, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from . import theme
from ..config import NARRATOR


# ------------------------------------------------------------------ basics
def vline() -> QFrame:
    f = QFrame()
    f.setObjectName("vline")
    return f


def label(text: str = "", kind: str = "", wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if kind:
        lb.setObjectName(kind)
    lb.setWordWrap(wrap)
    return lb


def section(text: str) -> QLabel:
    """A section heading (sentence case)."""
    t = text.strip()
    if t.isupper():                          # older callers passed "NOW SPEAKING"
        t = t.capitalize()
    return label(t[:1].upper() + t[1:], "section")


def _role(color: str) -> str:
    """Keep a colour's theme role so it follows theme changes (literal if it has none)."""
    return theme.role_of(color) or color


class IconLabel(QLabel):
    """A Lucide icon that follows the theme (unlike a fixed pixmap)."""

    def __init__(self, name: str, color: str = "TEXT", size: int = 16):
        super().__init__()
        self._name, self._color, self._size = name, _role(color), size
        self.setFixedSize(size, size)

    def set_icon(self, name: str, color: str | None = None):
        self._name = name
        if color is not None:
            self._color = _role(color)
        self.update()

    def paintEvent(self, _e):
        super().paintEvent(_e)                  # (a styled background, e.g. emptyIcon)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        # at its own size, centred: a box made bigger (EmptyState's 72 px tile) must
        # not stretch a 30 px glyph into a blurry, blocky one
        s = min(self._size, self.width(), self.height())
        r = QRect((self.width() - s) // 2, (self.height() - s) // 2, s, s)
        p.drawPixmap(r, theme.pixmap(self._name, self._color, self._size))


class ColorDot(QLabel):
    """A small filled circle in a theme colour (e.g. a gender colour)."""

    def __init__(self, color: str = "TEXT_3", size: int = 8):
        super().__init__()
        self._color, self._size = _role(color), size
        self.setFixedSize(size, size)

    def set_color(self, color: str):
        self._color = _role(color)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.resolve(self._color)))
        p.drawEllipse(0, 0, self._size, self._size)


def set_tone(w: QWidget, tone: str):
    """Re-style a widget whose look depends on a [tone="..."] stylesheet rule."""
    w.setProperty("tone", tone)
    w.style().unpolish(w)
    w.style().polish(w)


class Banner(QFrame):
    """An inline message with an optional fix button (errors, warnings, tips)."""

    def __init__(self, text: str, tone: str = "", icon: str = "info", action: str = "",
                 slot=None):
        super().__init__()
        self.setObjectName("banner")
        self.setProperty("tone", tone)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 10, 9)
        lay.setSpacing(10)
        col = {"danger": "DANGER", "warn": "WARN", "ok": "OK"}.get(tone, "TEXT_2")
        self.ic = IconLabel(icon, col, 16)
        lay.addWidget(self.ic, 0, Qt.AlignTop)
        self.text = label(text, wrap=True)
        lay.addWidget(self.text, 1)
        self.btn = button(action, kind="ghost", slot=slot) if action else None
        if self.btn:
            lay.addWidget(self.btn)

    def set_text(self, text: str):
        self.text.setText(text)


def kbd(text: str) -> QLabel:
    return label(text, "kbd")


def button(text: str = "", icon: str = "", kind: str = "", tip: str = "",
           slot=None, checkable: bool = False) -> QPushButton:
    """kind: '' (secondary), 'primary', 'ghost', 'danger' (red text), 'dangerSolid' (red
    fill: a destructive confirm), 'icon'."""
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    b.setAccessibleName((text or tip).strip())
    if icon:
        col = {"primary": "ON_ACCENT", "danger": "DANGER", "ghost": "ACCENT_TEXT",
               "dangerSolid": "#FFFFFF", "quiet": "TEXT_SOFT",
               "link": "ACCENT_TEXT"}.get(kind, "TEXT")
        b.setIcon(theme.icon(icon, col, 16))
        # with text: 6 px of the icon's box is a gap before the words (Fusion's own is ~2)
        b.setIconSize(QSize(21 if text else 15, 15))
    if tip:
        b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def icon_button(icon: str, tip: str = "", slot=None, checkable: bool = False,
                size: int = 16, danger: bool = False) -> QPushButton:
    """An icon-only button: always a tooltip and an accessible name (screen readers).
    danger: red icon, red hover (delete / clear / remove)."""
    b = QPushButton()
    b.setObjectName("iconDanger" if danger else "icon")
    b.setIcon(theme.icon(icon, "DANGER" if danger else "TEXT_2", size,
                         active="DANGER" if danger else "TEXT"))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(tip.split("   ")[0].strip() or icon.replace("-", " "))
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.TabFocus)            # a click doesn't leave a focus ring behind
    b.setFixedSize(size + 14, size + 14)
    if slot:
        b.clicked.connect(slot)
    return b


def fit_bold(b: QPushButton, pad: int = 28) -> None:
    """A checkable button whose label turns bold when checked (segments, chips): as wide
    as its bold label, so "Characters" or "Automatic" are never cut when picked."""
    from PySide6.QtGui import QFontMetrics
    f = QFont(b.font())
    f.setWeight(QFont.DemiBold)
    w = QFontMetrics(f).horizontalAdvance(b.text()) + pad if b.text() else 0
    if not b.icon().isNull():
        w += b.iconSize().width() + (6 if b.text() else pad)
    b.setMinimumWidth(w)


class SegmentedControl(QWidget):
    """A row of mutually exclusive options (like a desktop segmented control)."""
    changed = Signal(object)

    def __init__(self, options: list[tuple[object, str]], value=None, icons: dict | None = None):
        super().__init__()
        self.setObjectName("segmented")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)   # as wide as its options
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self._btns: dict = {}
        for key, text in options:
            b = QPushButton(text)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if icons and key in icons:
                b.setIcon(theme.icon(icons[key], "TEXT_2", 14, active="TEXT"))
                if not text:
                    b.setFixedHeight(26)
            b.clicked.connect(lambda _=False, k=key: self.set_value(k, emit=True))
            lay.addWidget(b)
            self._btns[key] = b
            fit_bold(b)
        self._value = None
        self.set_value(value if value is not None else options[0][0])

    def value(self):
        return self._value

    def set_text(self, key, text: str):
        """Relabel one option (e.g. with a count)."""
        b = self._btns.get(key)
        if b is not None and b.text() != text:
            b.setText(text)
            b.setAccessibleName(text)
            fit_bold(b)
            self.updateGeometry()

    def set_value(self, key, emit: bool = False):
        self._value = key
        for k, b in self._btns.items():
            b.setChecked(k == key)
        if emit:
            self.changed.emit(key)


class SearchField(QLineEdit):
    """A search box with a magnifier. The magnifier is our own label, kept centred in
    resizeEvent: as a Qt leading action it sat low, pushed down by the QSS padding."""

    ICON = 14
    ICON_X = 9

    def __init__(self, placeholder: str = "Search"):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(placeholder)
        self.icon = IconLabel("search", "TEXT_2", self.ICON)
        self.icon.setParent(self)
        self.icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.icon.setToolTip(placeholder)
        self.setTextMargins(self.ICON + 6, 0, 0, 0)
        self.setClearButtonEnabled(True)
        # Qt's own clear button inside the field gets a name too (screen readers, tooltips).
        for b in self.findChildren(QToolButton):
            b.setToolTip("Clear search")
            b.setAccessibleName("Clear search")
        self._place_icon()

    def _place_icon(self):
        self.icon.move(self.ICON_X, (self.height() - self.ICON) // 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_icon()


class EmptyState(QWidget):
    """The one empty state: an icon, a title, one line of text and (optionally) one
    action button."""

    def __init__(self, icon: str, title: str, hint: str = "", action: str = "", slot=None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(6)
        lay.setSpacing(8)
        ic = IconLabel(icon, "ACCENT", 30)
        ic.setObjectName("emptyIcon")
        ic.setFixedSize(72, 72)
        ic.setAlignment(Qt.AlignCenter)
        t = label(title, "emptyTitle")
        t.setAlignment(Qt.AlignCenter)
        h = label(hint, "muted", wrap=True)
        h.setAlignment(Qt.AlignCenter)
        h.setMaximumWidth(440)
        h.setMinimumWidth(320)      # (a centred wrapped label shrinks to ~200 px otherwise)
        lay.addWidget(ic, 0, Qt.AlignHCenter)
        lay.addSpacing(4)
        for w in (t, h):
            lay.addWidget(w, 0, Qt.AlignHCenter)
        if not hint:
            h.hide()
        self.title, self.hint = t, h
        self.action = None
        if action:
            self.set_action(action, slot)

    def set_text(self, title: str, hint: str = ""):
        self.title.setText(title)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))

    def set_action(self, text: str, slot) -> QPushButton:
        """One clear next step under the hint."""
        self.action = button(text, kind="primary", slot=slot)
        self.layout().addSpacing(6)
        self.layout().addWidget(self.action, 0, Qt.AlignHCenter)
        return self.action


class Avatar(QLabel):
    """Initials avatar. `ring` (a character's colour) draws a thin ring around it."""

    def __init__(self, name: str, size: int = 32):
        super().__init__()
        self.setFixedSize(size, size)
        self._name, self._ring, self._size = name, "", size
        self.busy = False                 # this character's voice is being made
        self._phase = 0
        self._spin = QTimer(self, interval=40, timeout=self._turn)
        self.set_name(name, size)

    def set_busy(self, on: bool):
        """A turning accent arc around the avatar (still, with reduced motion) while the
        voice is made: the 10-20 s first-time wait is visible, not a silent pause."""
        if on == self.busy:
            return
        self.busy = on
        if on and not theme.reduced_motion() and self.isVisible():
            self._spin.start()
        else:
            self._spin.stop()
        self.update()

    def _turn(self):
        self._phase = (self._phase + 14) % 360
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self.busy and not theme.reduced_motion():
            self._spin.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._spin.stop()                 # no repaints for a hidden avatar

    def set_name(self, name: str, size: int | None = None, ring: str = ""):
        self._name = name
        self._size = size or self._size
        self._ring = _role(ring) if ring else ""
        self.setFixedSize(self._size, self._size)
        self.update()

    _pix_cache: dict = {}                 # file path -> QPixmap (shared: lists stay quick)
    _pix = None

    def set_image(self, path=None):
        """A portrait inside the circle (and ring) instead of the initials; None: back to
        the initials."""
        pix = None
        if path:
            key = str(path)
            pix = Avatar._pix_cache.get(key)
            if pix is None:
                from PySide6.QtGui import QPixmap
                pix = QPixmap(key)
                if pix.isNull():
                    pix = None
                else:
                    if len(Avatar._pix_cache) > 300:
                        Avatar._pix_cache.clear()
                    Avatar._pix_cache[key] = pix
        self._pix = pix
        self.update()

    def has_image(self) -> bool:
        return self._pix is not None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self._size
        ring = QColor(theme.resolve(self._ring)) if self._ring else None
        w = max(1.5, s / 18) if (ring or self.busy) else 0
        if ring:
            p.setPen(QPen(ring, w))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(w / 2, w / 2, s - w, s - w))
        if self.busy:
            bw = max(2.0, s / 14)
            pen = QPen(QColor(theme.ACCENT), bw)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            span = 110 if self._spin.isActive() else 300
            p.drawArc(QRectF(bw / 2, bw / 2, s - bw, s - bw), -self._phase * 16, span * 16)
        gap = w + (1.5 if (ring or self.busy) else 0)
        p.setPen(Qt.NoPen)
        inner = QRectF(gap, gap, s - 2 * gap, s - 2 * gap)
        if self._pix is not None:
            from PySide6.QtGui import QPainterPath
            clip = QPainterPath()
            clip.addEllipse(inner)
            p.setClipPath(clip)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(inner.toRect(), self._pix)
            return
        p.setBrush(QColor(theme.avatar_color(self._name)))
        p.drawEllipse(inner)
        initial = "N" if self._name == NARRATOR else (self._name.strip()[:1].upper() or "?")
        f = QFont(theme.SANS)
        f.setPixelSize(max(9, int(s * 0.38)))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2 if self._name == NARRATOR else theme.TEXT))
        p.drawText(self.rect(), Qt.AlignCenter, initial)


class Dot(QLabel):
    """A small status dot (optionally pulsing)."""

    def __init__(self, color: str = "TEXT_3", size: int = 8):
        super().__init__()
        self._color, self._size = _role(color), size
        self.setFixedSize(size + 4, size + 4)
        self._a = 1.0
        self._t = QTimer(self, interval=60, timeout=self._tick)
        self._phase = 0

    def set_color(self, c: str, pulse: bool = False):
        self._color = _role(c)
        pulse = pulse and not theme.reduced_motion()
        if pulse and not self._t.isActive():
            self._t.start()
        elif not pulse:
            self._t.stop()
            self._a = 1.0
        self.update()

    def _tick(self):
        import math
        self._phase = (self._phase + 1) % 30
        self._a = 0.45 + 0.55 * (0.5 + 0.5 * math.cos(self._phase / 30 * 2 * math.pi))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(theme.resolve(self._color))
        c.setAlphaF(self._a)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(2, 2, self._size, self._size)


def fade_in(widget: QWidget, ms: int = 180):
    ms = theme.motion(ms)
    if not ms:
        return
    fx = widget.graphicsEffect()
    if not isinstance(fx, QGraphicsOpacityEffect):
        fx = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(fx)
    a = QPropertyAnimation(fx, b"opacity", widget)
    a.setDuration(ms)
    a.setStartValue(0.2)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.OutCubic)
    a.start(QPropertyAnimation.DeleteWhenStopped)


# ----------------------------------------------------------------- dialogs
def float_shadow(w: QWidget, blur: int = 28, y: int = 8):
    """The soft shadow under floating things (sheets, popovers, toasts)."""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect
    fx = QGraphicsDropShadowEffect(w)
    fx.setBlurRadius(blur)
    fx.setOffset(0, y)
    c = QColor(0, 0, 0)
    c.setAlphaF(0.16 if theme.MODE == "light" else 0.55)
    fx.setColor(c)
    w.setGraphicsEffect(fx)
    return fx


def _blurred(pm, radius: float = 18.0):
    """A blurred copy of a window snapshot (done small: fast, and softer)."""
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import (QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene)
    small = pm.scaled(max(1, pm.width() // 4), max(1, pm.height() // 4),
                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(small)
    fx = QGraphicsBlurEffect()
    fx.setBlurRadius(radius / 4)
    fx.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(fx)
    scene.addItem(item)
    img = QImage(small.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    scene.render(p, QRectF(img.rect()), QRectF(small.rect()))
    p.end()
    return QPixmap.fromImage(img).scaled(pm.size(), Qt.IgnoreAspectRatio,
                                         Qt.SmoothTransformation)


class Dialog(QDialog):
    """A modal sheet: the window behind it is blurred and dimmed, the card fades in.
    Esc cancels, Enter presses the default (primary) button. Without a visible parent
    window it is an ordinary themed dialog."""

    def __init__(self, parent, title: str, body: str = "", icon: str = "",
                 width: int | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        host = parent.window() if parent is not None else None
        self._sheet = bool(host is not None and host.isVisible() and host.width() > 300
                           and not host.isMinimized())
        self._backdrop = None
        if self._sheet:
            self.setObjectName("sheet")
            self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground)
            snap = host.grab()
            self._backdrop = _blurred(snap)
            g = host.geometry()
            self.setGeometry(g)
            outer = QVBoxLayout(self)
            outer.setContentsMargins(24, 24, 24, 24)
            outer.addStretch(1)
            card = QFrame()
            card.setObjectName("sheetCard")
            card.setMinimumWidth(440)
            if width:                            # wide sheets: up to 90% x 85% of the window
                card.setMaximumWidth(min(width, int(g.width() * 0.9)))
                card.setMinimumWidth(min(width, int(g.width() * 0.9)))
                card.setMaximumHeight(int(g.height() * 0.85))
            else:
                card.setMaximumWidth(560)
            float_shadow(card, 40, 14)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(card)
            row.addStretch(1)
            outer.addLayout(row)
            outer.addStretch(1)
            lay = QVBoxLayout(card)
        else:
            self.setMinimumWidth(440)
            if width:
                self.resize(width, 640)
            lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        if icon:
            head.addWidget(IconLabel(icon, "ACCENT" if icon not in ("trash-2",) else "DANGER",
                                     20), 0, Qt.AlignTop)
        t = label(title, "title")
        t.setWordWrap(True)
        head.addWidget(t, 1)
        lay.addLayout(head)
        self.body = label(body, "muted", wrap=True)
        self.body.setTextFormat(Qt.PlainText)
        lay.addWidget(self.body)
        if not body:
            self.body.hide()
        self.content = QVBoxLayout()
        self.content.setSpacing(8)
        lay.addLayout(self.content)
        lay.addSpacing(8)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.buttons.addStretch(1)
        lay.addLayout(self.buttons)

    def paintEvent(self, e):
        if not self._sheet or self._backdrop is None:
            return super().paintEvent(e)
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._backdrop)
        p.fillRect(self.rect(), QColor(0, 0, 0, 46 if theme.MODE == "light" else 115))

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: theme._first_focus(self))   # never on Cancel
        ms = theme.motion(200)
        if ms:
            self.setWindowOpacity(0.0)
            a = QPropertyAnimation(self, b"windowOpacity", self)
            a.setDuration(ms)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.setEasingCurve(QEasingCurve.OutCubic)
            a.start(QPropertyAnimation.DeleteWhenStopped)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)

    def event(self, e):
        # Qt hands the first focus out when the window is activated (after showEvent):
        # check again then, so the dialog never opens with a ring on Cancel.
        if e.type() == QEvent.WindowActivate and not getattr(self, "_focus_done", False):
            self._focus_done = True
            QTimer.singleShot(0, lambda: theme._first_focus(self))
        return super().event(e)

    def add_button(self, text: str, kind: str = "", accept: bool = True) -> QPushButton:
        b = button(text, kind=kind)
        b.clicked.connect(self.accept if accept else self.reject)
        self.buttons.addWidget(b)
        return b


def confirm(parent, title: str, body: str, ok: str = "OK", destructive: bool = False,
            icon: str = "") -> bool:
    d = Dialog(parent, title, body, icon or ("trash-2" if destructive else "circle-help"))
    d.add_button("Cancel", accept=False)
    b = d.add_button(ok, "dangerSolid" if destructive else "primary")
    b.setDefault(True)
    return d.exec() == QDialog.Accepted


def confirm_destructive(parent, title: str, body: str, ok: str = "Delete") -> bool:
    """Every delete / clear / remove asks first, with a red button naming the action."""
    return confirm(parent, title, body, ok=ok, destructive=True)


def prompt(parent, title: str, body: str, text: str = "", ok: str = "Save",
           placeholder: str = "") -> tuple[str, bool]:
    d = Dialog(parent, title, body, "square-pen")
    ed = QLineEdit(text)
    ed.setPlaceholderText(placeholder)
    ed.selectAll()
    d.content.addWidget(ed)
    d.add_button("Cancel", accept=False)
    b = d.add_button(ok, "primary")
    b.setDefault(True)
    ok_ = d.exec() == QDialog.Accepted
    return ed.text(), ok_


def info(parent, title: str, body: str, icon: str = "info"):
    d = Dialog(parent, title, body, icon)
    d.add_button("OK", "primary").setDefault(True)
    d.exec()


# ------------------------------------------------------------- layout & text
class ElidedLabel(QLabel):
    """One line that never clips mid-word: it ends in "…" at a word boundary when too
    narrow, and the full text is in the tooltip. mode: Qt.ElideRight, or Qt.ElideMiddle
    for paths."""

    def __init__(self, text: str = "", kind: str = "", mode=Qt.ElideRight):
        super().__init__()
        if kind:
            self.setObjectName(kind)
        self._full, self._mode = "", mode
        self.full_tip = ""             # a fixed tooltip (else: the full text when cut)
        # Asks for its whole text, shrinks (with "…") only when the layout must.
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str):                    # noqa: N802 (Qt API)
        self._full = text or ""
        self._elide()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = self.fontMetrics()
        w = max(0, self.contentsRect().width() - 2)
        full = self._full
        shown = full
        if full and fm.horizontalAdvance(full) > w:
            if self._mode == Qt.ElideMiddle:
                shown = fm.elidedText(full, Qt.ElideMiddle, w)
            else:
                cut = fm.elidedText(full, Qt.ElideRight, w).rstrip("…")
                if " " in cut and not full.startswith(cut + " "):
                    cut = cut[:cut.rfind(" ")]       # end on a whole word
                cut = cut.rstrip(" ,;:·-(")
                shown = cut + "…" if cut else fm.elidedText(full, Qt.ElideRight, w)
        QLabel.setText(self, shown)
        self.setToolTip(self.full_tip or (full if shown != full else ""))

    def set_tip(self, tip: str):
        self.full_tip = tip
        self._elide()

    def _extra(self) -> int:
        m = self.contentsMargins()
        pad = m.left() + m.right()
        self.ensurePolished()
        # stylesheet padding isn't in contentsMargins: measure it from the shown text
        base = QLabel.sizeHint(self).width()
        shown = self.fontMetrics().horizontalAdvance(QLabel.text(self))
        return max(pad, base - shown) + 4

    def sizeHint(self):
        h = super().sizeHint()
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + self._extra(), h.height())

    def minimumSizeHint(self):
        fm = self.fontMetrics()
        first = self._full.split(" ")[0] if self._full else ""
        # room for a short word and the "…"
        return QSize(min(fm.horizontalAdvance(first[:6] + "…"), 64) + self._extra(),
                     super().sizeHint().height())


def dot_icon(color: str, size: int = 10):
    """A filled round dot as an icon (status lights), in a theme colour or role."""
    from PySide6.QtGui import QIcon, QPixmap
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.resolve(color)))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QIcon(pm)


class FlowLayout(QLayout):
    """Wraps its items onto as many rows as the width needs (chips, badges). Never
    makes its parent wider than it is."""

    def __init__(self, parent=None, spacing: int = 8):
        super().__init__(parent)
        self._items: list = []
        self._sp = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):                          # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):                              # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):                              # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):                    # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):                      # noqa: N802
        return True

    def heightForWidth(self, w):                      # noqa: N802
        return self._place(QRect(0, 0, w, 0), dry=True)

    def setGeometry(self, r):                         # noqa: N802
        super().setGeometry(r)
        self._place(r, dry=False)

    def sizeHint(self):                               # noqa: N802
        return self.minimumSize()

    def minimumSize(self):                            # noqa: N802
        s = QSize(0, 0)
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def clear(self):
        while self._items:
            it = self._items.pop()
            if it.widget():
                it.widget().hide()          # gone now, not when Qt gets round to it
                it.widget().deleteLater()
        self.invalidate()

    def _place(self, r, dry: bool) -> int:
        m = self.contentsMargins()
        left = r.x() + m.left()
        x, y = left, r.y() + m.top()
        right = r.right() - m.right()
        line = 0
        for it in self._items:
            wd = it.widget()
            if wd is not None and wd.isHidden():
                continue
            hint = it.sizeHint()
            w = min(hint.width(), max(10, right - left + 1))
            if x + w - 1 > right and x > left:
                x = left
                y += line + self._sp
                line = 0
            if not dry:
                it.setGeometry(QRect(QPoint(x, y), QSize(w, hint.height())))
            x += w + self._sp
            line = max(line, hint.height())
        return y + line - r.y() + m.bottom()


class GridFlow(QWidget):
    """A responsive grid of cards (the desktop version of CSS repeat(auto-fill,
    minmax(min_w, 1fr))): as many equal columns as fit, cards stretch to fill them,
    never a horizontal scroll."""
    resized = Signal()                            # its width changed (columns may too)

    def __init__(self, min_w: int = 240, spacing: int = 12, fit: bool = False):
        """fit: like CSS auto-fit, never more columns than cards (a few cards stretch to
        fill the row); else like auto-fill (empty columns keep cards at their width)."""
        super().__init__()
        self.setObjectName("transparent")
        self._min, self._sp, self._fit = min_w, spacing, fit
        self.cards: list[QWidget] = []
        self.max_rows: int | None = None          # show only this many rows (the rest wait)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def add(self, w: QWidget):
        w.setParent(self)
        w.show()
        self.cards.append(w)
        self._relayout()

    def clear(self):
        for w in self.cards:
            w.deleteLater()
        self.cards = []
        self._relayout()

    def columns(self, width: int | None = None) -> int:
        width = self.width() if width is None else width
        return max(1, (width + self._sp) // (self._min + self._sp))

    def hasHeightForWidth(self):                      # noqa: N802
        return True

    def heightForWidth(self, w):                      # noqa: N802
        return self._layout(w, dry=True)

    def sizeHint(self):                               # noqa: N802
        return QSize(self._min, self._layout(max(self.width(), self._min), dry=True))

    def minimumSizeHint(self):                        # noqa: N802
        return QSize(min(self._min, 160), 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()
        if e.oldSize().width() != e.size().width():
            self.resized.emit()

    def _relayout(self):
        h = self._layout(self.width(), dry=False)
        if self.minimumHeight() != h:
            self.setMinimumHeight(h)
        self.updateGeometry()

    def _layout(self, width: int, dry: bool) -> int:
        vis = [c for c in self.cards if not c.isHidden() or getattr(c, "_clipped", False)]
        if not vis or width <= 0:
            return 0
        cols = self.columns(width)
        if self._fit:
            cols = max(1, min(cols, len(vis)))
        if self.max_rows:                          # beyond the rows: hidden until shown
            keep = vis[:cols * self.max_rows]
            if not dry:
                for c in vis[len(keep):]:
                    c._clipped = True
                    c.hide()
                for c in keep:
                    if getattr(c, "_clipped", False):
                        c._clipped = False
                        c.show()
            vis = keep
        elif not dry:
            for c in vis:
                if getattr(c, "_clipped", False):
                    c._clipped = False
                    c.show()
        cw = (width - self._sp * (cols - 1)) / cols
        y = 0
        for r in range(0, len(vis), cols):
            row = vis[r:r + cols]
            h = max(self._height(c, int(cw)) for c in row)
            if not dry:
                for i, c in enumerate(row):
                    c.setGeometry(int(i * (cw + self._sp)), y, int(cw), h)
            y += h + self._sp
        return max(0, y - self._sp)

    @staticmethod
    def _height(c: QWidget, w: int) -> int:
        """A card's height at width w (its layout's height-for-width when it has one)."""
        lay = c.layout()
        if lay is not None and lay.hasHeightForWidth():
            return max(lay.heightForWidth(w), c.minimumSizeHint().height())
        if c.hasHeightForWidth():
            hw = c.heightForWidth(w)
            if hw > 0:
                return hw
        return c.sizeHint().height()


def chip(text: str, checkable: bool = False, tip: str = "", slot=None,
         removable: bool = False) -> QPushButton:
    """A small rounded tag. checkable: a filter chip. removable: shows ✕ (slot removes)."""
    b = QPushButton(text + ("  ✕" if removable else ""))
    b.setObjectName("chipBtn")
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setAccessibleName(("Remove " if removable else "") + text)
    if tip or removable:
        b.setToolTip(tip or f"Remove {text}")
    if slot:
        b.clicked.connect(slot)
    return b


class Popover(QFrame):
    """A small floating panel under a button (like a menu, but holding widgets: a
    slider, a few fields). Click outside or press Esc to close it."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popover")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 10, 12, 10)
        self.lay.setSpacing(8)

    def open_below(self, anchor: QWidget, focus: QWidget | None = None):
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry() if anchor.screen() else None
        if screen is not None:                  # keep it on the screen
            pos.setX(max(screen.left(), min(pos.x(), screen.right() - self.width())))
            if pos.y() + self.height() > screen.bottom():
                pos.setY(anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 4)
        self.move(pos)
        self.show()
        (focus or self).setFocus()


class Callout(QFrame):
    """An inline note above a form: tone '' (info), 'warn' or 'danger'."""

    def __init__(self, text: str, tone: str = "", icon: str = "info"):
        super().__init__()
        self.setObjectName("callout")
        self.setProperty("tone", tone)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        col = {"warn": "WARN", "danger": "DANGER"}.get(tone, "ACCENT")
        lay.addWidget(IconLabel(icon, col, 16), 0, Qt.AlignTop)
        self.text = label(text, "body", wrap=True)
        lay.addWidget(self.text, 1)


class Skeleton(QFrame):
    """A placeholder block that gently pulses while something loads (still with
    reduce motion)."""

    def __init__(self, height: int = 14, width: int | None = None):
        super().__init__()
        self.setObjectName("skeleton")
        self.setFixedHeight(height)
        if width:
            self.setFixedWidth(width)
        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.9)
        self.setGraphicsEffect(self._fx)
        self._anim = None
        ms = theme.motion(900)
        if ms:
            a = QPropertyAnimation(self._fx, b"opacity", self)
            a.setDuration(ms)
            a.setStartValue(0.45)
            a.setKeyValueAt(0.5, 0.95)
            a.setEndValue(0.45)
            a.setEasingCurve(QEasingCurve.InOutSine)
            a.setLoopCount(-1)
            self._anim = a

    def showEvent(self, e):
        super().showEvent(e)
        if self._anim is not None:
            self._anim.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self._anim is not None:
            self._anim.stop()


class CollapsibleSection(QWidget):
    """A titled section whose body folds away. row=True: the canvas drawer row ("More ·
    Accent, age, effect… ›"): the title, a one-line summary, a chevron at the right, a
    hairline under it."""
    toggled = Signal(bool)

    def __init__(self, title: str, body: QWidget | None = None, open_: bool = True,
                 row: bool = False):
        super().__init__()
        self.setObjectName("transparent")
        self.row = row
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8 if not row else 0)
        head = QWidget()
        head.setObjectName("sectionRow" if row else "collapseHead")
        head.setAttribute(Qt.WA_StyledBackground, row)
        self.head = head
        hl = QHBoxLayout(head)
        hl.setContentsMargins(2 if row else 0, 0, 2 if row else 0, 0)
        hl.setSpacing(10 if row else 6)
        self.btn = QPushButton(title)
        self.btn.setObjectName("disclosure")      # a heading, not an accent link
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setAccessibleName(f"{title}: show or hide")
        f = self.btn.font()
        f.setWeight(QFont.DemiBold)
        self.btn.setFont(f)
        self.btn.clicked.connect(lambda: self.set_open(not self._open, emit=True))
        hl.addWidget(self.btn)
        self.summary = ElidedLabel("", "sectionSummary") if row else None
        if row:
            head.setFixedHeight(44)
            self.btn.setFixedWidth(84)
            self.summary.setCursor(Qt.PointingHandCursor)
            self.summary.mousePressEvent = lambda _e: self.set_open(not self._open, emit=True)
            hl.addWidget(self.summary, 1)
            self.chev = QLabel()
            self.chev.setObjectName("transparent")
            hl.addWidget(self.chev)
        else:
            hl.addStretch(1)
        self.extra = QHBoxLayout()           # trailing widgets (legend, counts)
        self.extra.setSpacing(8)
        hl.addLayout(self.extra)
        lay.addWidget(head)
        self.body = body or QWidget()
        if row:
            wrap = QWidget()
            wrap.setObjectName("transparent")
            wl = QVBoxLayout(wrap)
            wl.setContentsMargins(2, 10, 2, 12)
            wl.addWidget(self.body)
            self._wrap = wrap
            lay.addWidget(wrap)
        else:
            self._wrap = None
            lay.addWidget(self.body)
        self._title = title
        self._open = True
        self.set_open(open_)

    def set_summary(self, text: str):
        if self.summary is not None:
            self.summary.setText(text)

    def set_open(self, on: bool, emit: bool = False):
        self._open = on
        self.body.setVisible(on)
        if self._wrap is not None:
            self._wrap.setVisible(on)
            self.chev.setPixmap(theme.pixmap("chevron-down" if on else "chevron-right",
                                             "TEXT_2", 15))
            self.btn.setIcon(QIcon())
            self.summary.setVisible(not on)
        else:
            self.btn.setIcon(theme.icon("chevron-down" if on else "chevron-right", "TEXT_2", 14))
        self.btn.setToolTip(("Hide " if on else "Show ") + self._title.lower())
        if emit:
            self.toggled.emit(on)

    def is_open(self) -> bool:
        return self._open


class SplitButton(QWidget):
    """A main action with a ▾ for its variants (e.g. New voice ▾ Female / Male)."""

    def __init__(self, text: str, icon: str = "", slot=None, kind: str = ""):
        super().__init__()
        self.setObjectName("transparent")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        self.main = button(text, icon, kind, slot=slot)
        self.more = QPushButton()
        if kind:
            self.more.setObjectName(kind)
        self.more.setIcon(theme.icon("chevron-down", "ON_ACCENT" if kind == "primary"
                                     else "TEXT", 14))
        self.more.setFixedWidth(30)
        self.more.setToolTip(f"{text}: more options")
        self.more.setAccessibleName(f"{text}: more options")
        self.more.setCursor(Qt.PointingHandCursor)
        lay.addWidget(self.main)
        lay.addWidget(self.more)
        self.menu = QMenu(self)
        self.more.clicked.connect(lambda: self.menu.exec(
            self.more.mapToGlobal(self.more.rect().bottomLeft())))


def toggle_switch(text: str = "", checked: bool = False, tip: str = "", slot=None) -> QCheckBox:
    """An on/off switch (the themed QCheckBox draws as a switch)."""
    c = QCheckBox(text)
    c.setChecked(checked)
    c.setCursor(Qt.PointingHandCursor)
    c.setAccessibleName(text or tip)
    if tip:
        c.setToolTip(tip)
    if slot:
        c.toggled.connect(slot)
    return c


# ---------------------------------------------------------------- stat cards
class Sparkline(QWidget):
    """A small bar chart (e.g. play time per day): the newest bar on the right, the
    highest in full accent and the rest fainter. Painted from theme tokens."""

    def __init__(self, values: list[float] | None = None, height: int = 34):
        super().__init__()
        self.setFixedHeight(height)
        self.values: list[float] = []
        self.set_values(values or [])

    def set_values(self, values: list[float]) -> None:
        self.values = [max(0.0, float(v)) for v in values]
        self.update()

    def paintEvent(self, _e):
        if not self.values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n, top = len(self.values), max(self.values) or 1.0
        gap = 3.0
        bw = max(2.0, (self.width() - gap * (n - 1)) / n)
        h = self.height()
        for i, v in enumerate(self.values):
            x = i * (bw + gap)
            bh = max(2.0, (h - 2) * v / top) if v > 0 else 2.0
            col = QColor(theme.ACCENT if v > 0 else theme.BORDER)
            if v > 0:
                col.setAlphaF(0.45 + 0.55 * v / top)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, h - bh, bw, bh), 1.5, 1.5)


def paint_gender_mark(p: QPainter, box: QRectF, gender: str, colour: QColor) -> None:
    """The gender as an outlined shape: male a square, female a circle, other a
    diamond (the canvas marks; colour is not the only cue)."""
    from PySide6.QtGui import QPainterPath
    p.setPen(QPen(colour, 2))
    p.setBrush(Qt.NoBrush)
    r = box.adjusted(1, 1, -1, -1)
    if gender == "male":
        p.drawRoundedRect(r, 1.5, 1.5)
    elif gender == "female":
        p.drawEllipse(r)
    else:
        path = QPainterPath()
        c = r.center()
        path.moveTo(c.x(), r.top())
        path.lineTo(r.right(), c.y())
        path.lineTo(c.x(), r.bottom())
        path.lineTo(r.left(), c.y())
        path.closeSubpath()
        p.drawPath(path)


def gender_icon(gender: str, size: int = 12) -> QIcon:
    """The gender shape (square / circle / diamond) as an icon, in its colour."""
    from PySide6.QtGui import QPixmap
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    paint_gender_mark(p, QRectF(1, 1, size - 2, size - 2), gender,
                      QColor(theme.gender_color(gender)))
    p.end()
    return QIcon(pm)


class GenderMark(QWidget):
    """A character's gender as a small shape in its colour."""

    def __init__(self, gender: str = "unknown", size: int = 11):
        super().__init__()
        self.setFixedSize(size + 2, size + 2)
        self.gender = gender
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_gender(self, g: str):
        if g != self.gender:
            self.gender = g
            self.setToolTip({"male": "Male", "female": "Female"}.get(g, "Gender not set"))
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_gender_mark(p, QRectF(1, 1, self.width() - 2, self.height() - 2), self.gender,
                          QColor(theme.gender_color(self.gender)))


class StatusChip(QLabel):
    """A rounded status chip with a dot painted in front (the canvas "● Game hook",
    "● Engine ready"): tone "ok" / "warn" / "danger" colours chip and dot; no tone, no
    dot. A leading "● " in the text is dropped (the dot is drawn, not typed)."""

    def __init__(self, text: str = "", tone: str = ""):
        super().__init__()
        self.setObjectName("statusChip")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.set(text, tone)

    def setText(self, text: str):                     # noqa: N802 (Qt name)
        super().setText((text or "").removeprefix("● ").removeprefix("●"))

    def set(self, text: str, tone: str = "", tip: str | None = None):
        self.setText(text)
        if self.property("tone") != tone:
            self.setProperty("tone", tone)
            self.style().unpolish(self)
            self.style().polish(self)
        self.setIndent(14 if tone else 0)
        if tip is not None:
            self.setToolTip(tip)
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        tone = self.property("tone") or ""
        if not tone:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.resolve({"ok": "OK", "warn": "WARN",
                                         "danger": "DANGER"}.get(tone, "TEXT_3"))))
        cr = self.contentsRect()
        p.drawEllipse(QRectF(cr.x() + 1, self.height() / 2 - 3.5, 7, 7))


class ValueBar(QWidget):
    """A thin rounded progress bar (story progress, memory used)."""

    def __init__(self, value: float = 0.0, height: int = 6, role: str = "ACCENT"):
        super().__init__()
        self.setFixedHeight(height)
        self.role = role
        self.value = 0.0
        self.set_value(value)

    def set_value(self, v: float) -> None:
        self.value = max(0.0, min(1.0, float(v)))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())
        rad = self.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TRACK))
        p.drawRoundedRect(r, rad, rad)
        if self.value > 0:
            p.setBrush(QColor(getattr(theme, self.role, theme.ACCENT)))
            p.drawRoundedRect(QRectF(0, 0, max(self.height(), r.width() * self.value),
                                     self.height()), rad, rad)


class AreasPreview(QWidget):
    """Where the name and dialogue areas sit in the game window (a small diagram):
    areas as (x, y, w, h) fractions of the window."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(92)
        self.text = self.name = None
        self.setAccessibleName("Where the name and dialogue areas are")

    def set_areas(self, text, name):
        self.text, self.name = text, name
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BG_2))
        p.drawRoundedRect(r, 10, 10)
        for area, role in ((self.name, "NAME"), (self.text, "DIALOGUE")):
            if not area:
                continue
            x, y, w, h = area
            box = QRectF(r.x() + x * r.width(), r.y() + y * r.height(),
                         max(6.0, w * r.width()), max(4.0, h * r.height()))
            c = QColor(theme.resolve(role))
            p.setPen(QPen(c, 2))
            fill = QColor(c)
            fill.setAlphaF(0.12)
            p.setBrush(fill)
            p.drawRoundedRect(box, 3, 3)
        if not (self.text or self.name):
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(r, Qt.AlignCenter, "No areas marked yet")


class ProgressRing(QWidget):
    """A ring that fills clockwise (story progress), the percent in the middle."""

    def __init__(self, value: float = 0.0, size: int = 64):
        super().__init__()
        self.value = max(0.0, min(1.0, value))
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        p.setPen(QPen(QColor(theme.TRACK), 8))
        p.drawEllipse(r)
        pen = QPen(QColor(theme.ACCENT), 8)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        if self.value > 0:
            p.drawArc(r, 90 * 16, -int(self.value * 360 * 16))
        f = QFont(theme.HEAD)
        f.setPixelSize(13)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(self.rect(), Qt.AlignCenter, f"{self.value * 100:.0f}%")


class StatCard(QFrame):
    """A bento card for one number: a small uppercase label with an icon, an optional
    status chip, the big value with its unit, an optional sparkline or bar, and a
    footnote. Like a system monitor's tiles."""

    def __init__(self, icon: str, caption: str, value: str, unit: str = "", *,
                 chip: str = "", chip_tone: str = "", foot: str = "",
                 spark: list[float] | None = None, progress: float | None = None,
                 tip: str = "", ring: bool = False):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.lbl_caption = label(caption.upper(), "statLabel")
        top.addWidget(self.lbl_caption)
        top.addStretch(1)
        self.chip = label(chip, "pill")
        if chip_tone:
            self.chip.setProperty("tone", chip_tone)
        self.chip.setVisible(bool(chip))
        if ring and progress is not None:          # ring left, the words beside it
            self.lbl_caption.setParent(None)
            self.ring = ProgressRing(progress)
            self.lbl_value = label(value, "statValue")
            self.lbl_value.hide()
            self.lbl_unit = label(unit, "statUnit")
            self.lbl_unit.hide()
            self.spark = self.bar = None
            h = QHBoxLayout()
            h.setSpacing(14)
            h.addWidget(self.ring, 0, Qt.AlignVCenter)
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addStretch(1)
            col.addWidget(self.lbl_caption)
            self.lbl_foot = label(foot, "statFoot", wrap=True)
            col.addWidget(self.lbl_foot)
            col.addStretch(1)
            h.addLayout(col, 1)
            lay.addLayout(h, 1)
            self.setAccessibleName(f"{caption}: {value} {unit}".strip())
            if tip:
                self.setToolTip(tip)
            return
        lay.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.lbl_value = label(value, "statValue")
        # baseline, not bottom: "1 day" with 30 px and 13 px type shares one baseline
        row.addWidget(self.lbl_value, 0, Qt.AlignBaseline)
        self.lbl_unit = label(unit, "statUnit")
        self.lbl_unit.setVisible(bool(unit))
        row.addWidget(self.lbl_unit, 0, Qt.AlignBaseline)
        row.addStretch(1)
        lay.addLayout(row)
        cr = QHBoxLayout()                          # the chip, under the number
        cr.addWidget(self.chip)
        cr.addStretch(1)
        lay.addLayout(cr)
        self.spark = None
        self.bar = None
        self.ring = None
        if spark is not None:
            self.spark = Sparkline(spark)
            lay.addWidget(self.spark)
        elif progress is not None and ring:
            self.ring = ProgressRing(progress)
            row.addWidget(self.ring, 0, Qt.AlignVCenter)
        elif progress is not None:
            self.bar = ValueBar(progress)
            lay.addWidget(self.bar)
        lay.addStretch(1)
        self.lbl_foot = label(foot, "statFoot", wrap=True)
        self.lbl_foot.setVisible(bool(foot))
        lay.addWidget(self.lbl_foot)
        self.setAccessibleName(f"{caption}: {value} {unit}".strip())
        if tip:
            self.setToolTip(tip)


class TimerEdge(QWidget):
    """A thin bar along a floating card's bottom edge that shrinks as the card's own
    close timer runs down (full while the timer is stopped, e.g. on hover). Still with
    reduced motion."""

    def __init__(self, timer: QTimer, colour: str = "ACCENT", height: int = 3):
        super().__init__()
        self.timer, self.colour = timer, colour
        self.setFixedHeight(height)
        self._tick = QTimer(self, interval=80, timeout=self._step)

    def showEvent(self, e):
        if not theme.reduced_motion():
            self._tick.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._tick.stop()
        super().hideEvent(e)

    def _step(self):
        if self.isVisible():
            self.update()

    def fraction(self) -> float:
        t = self.timer
        if not t.isActive() or t.interval() <= 0 or theme.reduced_motion():
            return 1.0
        return max(0.0, min(1.0, t.remainingTime() / t.interval()))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BORDER))
        w = int(self.width() * self.fraction())
        p.fillRect(0, 0, w, self.height(), QColor(theme.resolve(self.colour)))
