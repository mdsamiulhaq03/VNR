"""Full-screen overlay: drag a rectangle to pick a screen region.

Shows a banner (optional "Step 1 of 2" chip, title and hint), draws the box in the
step's colour with a live size readout, and keeps earlier boxes visible (e.g. the name
area while the dialogue area is drawn).

Keys: Esc = cancel · Enter/Space = skip (only when skippable) · right-click or
Backspace = start this box again.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import PALETTES

# Drawn over the game: always the dark palette, whatever the app's theme.
_D = PALETTES["dark"]


def _sans() -> str:
    from . import theme
    return theme.SANS


def _head() -> str:
    from . import theme
    return theme.HEAD


def _mono() -> str:
    from . import theme
    return theme.MONO


def physical_to_logical(rect: list[int]) -> QRect:
    """[l, t, w, h] physical px -> logical Qt coords (per screen DPI)."""
    l, t, w, h = rect
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio()
        pl, pt = g.left(), g.top()
        if pl <= l < pl + g.width() * dpr and pt <= t < pt + g.height() * dpr:
            return QRect(int(pl + (l - pl) / dpr), int(pt + (t - pt) / dpr),
                         int(w / dpr), int(h / dpr))
    return QRect(l, t, w, h)


class RegionPicker(QWidget):
    # left, top, width, height in *physical* pixels (what mss expects)
    picked = Signal(list)
    cancelled = Signal()
    skipped = Signal()
    _read = Signal(int, str)              # (check number, text): the live check's result

    def __init__(self, hint: str = "Drag around the text box.", title: str = "",
                 color: str = "", step: int = 0, total: int = 0,
                 skippable: bool = False, keep: list[tuple[list[int], str, str]] | None = None,
                 reader=None):
        """keep: earlier boxes to show, as (physical rect, label, colour).
        reader: fn(PIL image) -> text, run off the UI thread: while you hold the box
        still, what VN Reader would read from it is shown under it (the live check)."""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        self.hint, self.title = hint, title
        self.color = QColor(color or _D["ACCENT"])
        self.step, self.total = step, total
        self.skippable = skippable
        self.keep = keep or []
        self._start: QPoint | None = None
        self._end: QPoint | None = None
        self.reader = reader
        self._shot = None                  # (PIL image, left, top): the screen under us
        self._check_n = 0
        self._check_text: str | None = None     # None = nothing yet, "" = no text found
        self._checking = False
        from PySide6.QtCore import QTimer
        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(350)
        self._check_timer.timeout.connect(self._run_check)
        self._read.connect(self._got_read)
        geo = QRect()
        for s in QGuiApplication.screens():
            geo = geo.united(s.geometry())
        self.setGeometry(geo)

    def showEvent(self, e):
        if self.reader is not None and self._shot is None:
            try:                       # the screen as it is, before the overlay is drawn
                import mss
                from PIL import Image
                with mss.mss() as m:
                    mon = m.monitors[0]
                    raw = m.grab(mon)
                self._shot = (Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"),
                              mon["left"], mon["top"])
            except Exception:
                self.reader = None     # no live check, the picker works as before
        super().showEvent(e)
        self.activateWindow()
        self.setFocus()

    # ---- drawing ----
    def _banner(self, p: QPainter):
        """The canvas banner: "Step 2 of 2" and the title, the hint, the keys."""
        scr = QGuiApplication.primaryScreen().geometry().translated(
            -self.geometry().topLeft()).intersected(self.rect())
        if scr.isEmpty():
            scr = self.rect()
        w = min(700, scr.width() - 40)
        box = QRectF(scr.center().x() - w / 2, scr.top() + 28, w, 112)
        bg = QColor(_D["CARD"])
        bg.setAlpha(245)
        line = QColor(_D["TEXT"])
        line.setAlpha(26)
        p.setPen(QPen(line, 1))
        p.setBrush(bg)
        p.drawRoundedRect(box, 16, 16)
        x = box.left() + 20
        y = box.top() + 16
        if self.total:
            f = QFont(_sans())
            f.setPixelSize(11)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            text = f"Step {self.step} of {self.total}"
            cw = p.fontMetrics().horizontalAdvance(text) + 18
            chip = QRectF(x, y + 2, cw, 22)
            soft = QColor(_D["ACCENT"])
            soft.setAlphaF(0.2)
            p.setPen(Qt.NoPen)
            p.setBrush(soft)
            p.drawRoundedRect(chip, 11, 11)
            p.setPen(QColor(_D["ACCENT_TEXT"]))
            p.drawText(chip, Qt.AlignCenter, text)
            tx = chip.right() + 10
        else:
            tx = x
        f = QFont(_head())
        f.setPixelSize(19)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor(_D["TEXT"]))
        p.drawText(QRectF(tx, y - 2, box.right() - tx - 20, 30),
                   Qt.AlignLeft | Qt.AlignVCenter, self.title or "Pick an area")
        f = QFont(_sans())
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(_D["TEXT_SOFT"]))
        p.drawText(QRectF(x, y + 32, box.width() - 40, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.hint, Qt.ElideRight, int(box.width() - 40)))
        keys = [("Esc", "cancel")]
        if self.skippable:
            keys.append(("Enter", "skip this box"))
        keys += [("Right-click", "start this box again"), ("Backspace", "start again")]
        kx = x
        ky = y + 62
        for k, t in keys:
            fk = QFont(_mono())
            fk.setPixelSize(10)
            p.setFont(fk)
            kw = p.fontMetrics().horizontalAdvance(k) + 12
            kr = QRectF(kx, ky, kw, 18)
            p.setPen(QPen(QColor(_D["BORDER_HOVER"]), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(kr, 5, 5)
            p.setPen(QColor(_D["TEXT"]))
            p.drawText(kr, Qt.AlignCenter, k)
            ft = QFont(_sans())
            ft.setPixelSize(11)
            p.setFont(ft)
            tw = p.fontMetrics().horizontalAdvance(t)
            p.setPen(QColor(_D["TEXT_2"]))
            p.drawText(QRectF(kr.right() + 6, ky, tw + 2, 18), Qt.AlignLeft | Qt.AlignVCenter, t)
            kx = kr.right() + 6 + tw + 16

    # ---- the live check: what would be read from this box ----
    def _physical(self, r: QRect) -> list[int]:
        g = r.translated(self.geometry().topLeft())   # logical global coords
        screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio()
        sg = screen.geometry()
        left = int(sg.left() + (g.left() - sg.left()) * dpr)
        top = int(sg.top() + (g.top() - sg.top()) * dpr)
        return [left, top, int(g.width() * dpr), int(g.height() * dpr)]

    def _run_check(self):
        if self.reader is None or self._shot is None or not (self._start and self._end):
            return
        r = QRect(self._start, self._end).normalized()
        if r.width() < 16 or r.height() < 10:
            return
        img, ox, oy = self._shot
        left, top, w, h = self._physical(r)
        crop = img.crop((left - ox, top - oy, left - ox + w, top - oy + h))
        self._check_n += 1
        n = self._check_n
        self._checking = True
        self.update()
        reader = self.reader

        def work():
            try:
                text = (reader(crop) or "").strip()
            except Exception:
                text = ""
            try:
                self._read.emit(n, text)
            except RuntimeError:       # the picker is gone
                pass
        import threading
        threading.Thread(target=work, name="region-check", daemon=True).start()

    def _got_read(self, n: int, text: str):
        if n != self._check_n:
            return                     # an older box's read
        self._checking = False
        self._check_text = text
        self.update()

    def _check_card(self, p: QPainter, r: QRect):
        """Under the box: what VN Reader reads there (or that it's reading)."""
        if self.reader is None or (self._check_text is None and not self._checking):
            return
        w = max(260, min(520, r.width()))
        card = QRectF(r.left(), r.bottom() + 34, w, 58)
        if card.bottom() > self.height() - 10:
            card.moveBottom(r.top() - 34)
        bg = QColor(_D["CARD"])
        bg.setAlpha(245)
        line = QColor(_D["TEXT"])
        line.setAlpha(26)
        p.setPen(QPen(line, 1))
        p.setBrush(bg)
        p.drawRoundedRect(card, 12, 12)
        f = QFont(_sans())
        f.setPixelSize(10)
        f.setWeight(QFont.DemiBold)
        f.setLetterSpacing(QFont.PercentageSpacing, 112)
        p.setFont(f)
        found = bool(self._check_text)
        p.setPen(QColor(_D["OK_TEXT"] if found and not self._checking else _D["TEXT_2"]))
        p.drawText(QRectF(card.left() + 14, card.top() + 8, card.width() - 28, 16),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   "READING THIS BOX…" if self._checking else
                   "VN READER READS" if found else "NO TEXT FOUND")
        f = QFont(_sans())
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(_D["TEXT"] if found else _D["TEXT_SOFT"]))
        text = (self._check_text if found else
                "Nothing to read here yet: hold the box over a line, or make it bigger")
        if self._checking and self._check_text is None:
            text = "…"
        p.drawText(QRectF(card.left() + 14, card.top() + 26, card.width() - 28, 24),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(f"“{text}”" if found else text, Qt.ElideRight,
                                              int(card.width() - 28)))

    def _handles(self, p: QPainter, r: QRect, color: QColor):
        """Corner handles on the box being drawn (the canvas)."""
        p.setPen(QPen(color, 2))
        p.setBrush(QColor(_D["TEXT"]))
        for cx, cy in ((r.left(), r.top()), (r.right(), r.top()), (r.left(), r.bottom()),
                       (r.right(), r.bottom())):
            p.drawRoundedRect(QRectF(cx - 5, cy - 5, 10, 10), 2, 2)

    def _box(self, p: QPainter, r: QRect, color: QColor, label: str, clear: bool):
        if clear:
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        fill = QColor(color)
        fill.setAlpha(28)
        p.fillRect(r, fill)
        p.setPen(QPen(color, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 4, 4)
        if label:
            p.setFont(QFont(_mono(), 8, QFont.Medium))
            tw = p.fontMetrics().horizontalAdvance(label) + 16
            tag = QRectF(r.left(), r.top() - 24, tw, 20)
            if tag.top() < 0:
                tag.moveTop(r.bottom() + 4)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(tag, 6, 6)
            p.setPen(QColor(_D["BG"]))   # dark text on the colour
            p.drawText(tag, Qt.AlignCenter, label)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dim = QColor(_D["BG"])
        dim.setAlpha(150)
        p.fillRect(self.rect(), dim)
        origin = self.geometry().topLeft()
        for rect, label, col in self.keep:
            self._box(p, physical_to_logical(rect).translated(-origin), QColor(col), label, True)
        if self._start and self._end:
            r = QRect(self._start, self._end).normalized()
            dpr = (QGuiApplication.screenAt(r.center() + origin) or
                   QGuiApplication.primaryScreen()).devicePixelRatio()
            self._box(p, r, self.color, f"{int(r.width() * dpr)} × {int(r.height() * dpr)}",
                      True)
            self._handles(p, r, self.color)
            self._check_card(p, r)
        self._banner(p)

    # ---- input ----
    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self._restart()
            return
        self._start = self._end = e.position().toPoint()
        self._check_text = None
        self._check_n += 1
        self._checking = False
        self.update()

    def mouseMoveEvent(self, e):
        if self._start:
            self._end = e.position().toPoint()
            if self.reader is not None:
                self._check_timer.start()      # read it once the box holds still
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self._start:
            return
        r = QRect(self._start, e.position().toPoint()).normalized()
        if r.width() < 8 or r.height() < 8:          # a click, not a box: try again
            self._restart()
            return
        self._check_timer.stop()
        self._check_n += 1                    # (a read still running is ignored)
        self.close()
        # Map logical -> physical relative to that screen's origin.
        self.picked.emit(self._physical(r))

    def _restart(self):
        self._start = self._end = None
        self._check_text = None
        self._checking = False
        self._check_n += 1
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.close()
            self.cancelled.emit()
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.skippable:
            self.close()
            self.skipped.emit()
        elif k == Qt.Key_Backspace:
            self._restart()
