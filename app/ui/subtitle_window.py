"""Floating subtitles: the line being read, over the game, like film subtitles.

Frameless and always on top; it never takes focus from the game and is invisible to
screen capture (so OCR never reads it). Drag it anywhere; its place is remembered.
The background's opacity is a setting (the text stays fully opaque). The speaker's
name is in their colour and the sentence being spoken is highlighted, like on the
Read page. Toggle: Ctrl+Shift+T by default (Settings → Hotkeys).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from . import theme
from .chat_head import _FLAGS, _overlay

W = 760
RADIUS = 14


class SubtitleWindow(QWidget):
    moved = Signal(list)                 # new top-left [x, y] after a drag
    double_clicked = Signal()            # open VN Reader

    def __init__(self, opacity: float = 0.75):
        super().__init__(None, _FLAGS)
        _overlay(self)
        self.setFixedWidth(W)
        self.opacity = opacity
        self._press: QPoint | None = None
        self._start = QPoint()
        self.setAccessibleName("Subtitles")
        self.setToolTip("Subtitles · drag to move · double-click: open VN Reader")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 12, 22, 14)
        lay.setSpacing(4)
        self.lbl_name = QLabel("")
        self.lbl_name.setObjectName("subtitleName")
        self.lbl_name.setTextFormat(Qt.RichText)
        self.lbl_text = QLabel("")
        self.lbl_text.setObjectName("subtitleText")
        self.lbl_text.setTextFormat(Qt.RichText)
        self.lbl_text.setWordWrap(True)
        for w in (self.lbl_name, self.lbl_text):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            w.setAlignment(Qt.AlignHCenter | Qt.AlignTop)      # like film subtitles
            lay.addWidget(w)
        from PySide6.QtWidgets import QSizePolicy
        self.lbl_name.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._top_timer = QTimer(self, interval=1500, timeout=self._stay_on_top)
        self.set_line("", "", "")

    # ------------------------------------------------------------ content
    def set_line(self, speaker: str, html_text: str, colour: str = ""):
        """speaker: '' for narration. html_text: the line (with the sentence highlight)."""
        import html as _h
        self.lbl_name.setVisible(bool(speaker))
        col = theme.resolve(colour) if colour else theme.TEXT_2
        self.lbl_name.setText(f"<span style='color:{col}'>{_h.escape(speaker)}</span>")
        self.lbl_text.setText(html_text or "")
        lay = self.layout()                       # exactly as tall as the text needs
        h = lay.heightForWidth(self.width()) if lay.hasHeightForWidth() else -1
        if h > 0:
            self.setFixedHeight(h)
        else:
            self.adjustSize()

    def set_opacity(self, v: float):
        self.opacity = max(0.2, min(1.0, float(v)))
        self.update()

    # ------------------------------------------------------------ show / place
    def place(self, pos: list[int] | None):
        if pos and len(pos) == 2 and QGuiApplication.screenAt(
                QPoint(pos[0] + self.width() // 2, pos[1] + 20)):
            self.move(int(pos[0]), int(pos[1]))
        else:                                    # low and centred, like film subtitles
            ag = QGuiApplication.primaryScreen().availableGeometry()
            self.move(ag.center().x() - self.width() // 2, ag.bottom() - 220)

    def set_shown(self, on: bool):
        if on:
            self.show()
            self._stay_on_top()
            self._top_timer.start()
        else:
            self._top_timer.stop()
            self.hide()

    def _stay_on_top(self):
        if self.isVisible():
            from .. import winapi
            winapi.keep_topmost(int(self.winId()))

    # ------------------------------------------------------------ paint
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        bg = QColor(theme.BG)
        bg.setAlphaF(self.opacity)
        p.fillPath(path, bg)

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._start = self.pos()

    def mouseMoveEvent(self, e):
        if self._press is not None:
            self.move(self._start + e.globalPosition().toPoint() - self._press)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._press is not None:
            moved = (e.globalPosition().toPoint() - self._press).manhattanLength()
            self._press = None
            if moved >= QApplication.startDragDistance():
                self.moved.emit([self.x(), self.y()])

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.double_clicked.emit()
