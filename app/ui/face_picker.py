"""A small card over the game: "Whose face is Amelia?" with one picture per face found.

Like the other floating cards it never takes focus (the game keeps the keyboard and is
never paused by it): click a face to use it, × (or waiting) cancels.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from .chat_head import _FLAGS, _overlay
from .components import icon_button, label

THUMB = 112


def _pixmap(img) -> QPixmap:
    """PIL image -> a THUMB-sized QPixmap."""
    im = img.convert("RGB")
    im.thumbnail((THUMB * 2, THUMB * 2))
    data = im.tobytes("raw", "RGB")
    q = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(q).scaled(THUMB, THUMB, Qt.KeepAspectRatio,
                                       Qt.SmoothTransformation)


class FacePicker(QWidget):
    picked = Signal(int)

    SHOW_MS = 20000
    MARGIN = 16

    def __init__(self, name: str, crops: list):
        super().__init__(None, _FLAGS)
        _overlay(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("toastFrame")
        frame.setAttribute(Qt.WA_StyledBackground, True)
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 10, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label(f"Whose face is {name}?", "section"), 1)
        x = icon_button("x", "Cancel", self.close, size=14)
        x.setFocusPolicy(Qt.NoFocus)
        head.addWidget(x)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.buttons: list[QToolButton] = []
        for i, img in enumerate(crops):
            b = QToolButton()
            b.setFocusPolicy(Qt.NoFocus)
            b.setIcon(_pixmap(img))
            b.setIconSize(_pixmap(img).size())
            b.setText(str(i + 1))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setObjectName("faceChoice")
            b.setToolTip(f"Use face {i + 1} for {name}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=i: self._choose(k))
            row.addWidget(b)
            self.buttons.append(b)
        lay.addLayout(row)
        lay.addWidget(label(f"Click the right one · closes by itself in "
                            f"{self.SHOW_MS // 1000} s", "footnote"))
        self._timer = QTimer(self, singleShot=True, interval=self.SHOW_MS, timeout=self.close)
        from .components import TimerEdge
        lay.addWidget(TimerEdge(self._timer))
        self.setAttribute(Qt.WA_DeleteOnClose)

    def _choose(self, i: int):
        self.picked.emit(i)
        self.close()

    def popup(self, anchor: QRect | None = None):
        """Show near the top middle of the game (or the screen)."""
        self.adjustSize()
        if anchor is None or anchor.isEmpty():
            anchor = QGuiApplication.primaryScreen().availableGeometry()
        self.move(anchor.center().x() - self.width() // 2, anchor.top() + self.MARGIN * 3)
        self.show()
        self.raise_()
        self._timer.start()
