"""Screenshot tab: drop or paste a screenshot and it's read aloud by itself.

Before any image: a compact drop zone, and the screenshots read this session as a strip
of thumbnails (kept in memory only, never written to disk). With an image: a split view,
the screenshot with the name and dialogue boxes outlined on the left, and the speaker
and line (editable) on the right, with Read again, Copy text and Add fix-up.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from . import theme
from .components import (Avatar, ElidedLabel, Skeleton, button, chip, label,
                         section)
from .settings_view import pil_to_pixmap

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
RECENT_MAX = 12            # screenshots kept (in memory) for the Recent strip


def qimage_to_pil(qimg) -> Image.Image | None:
    if qimg is None or qimg.isNull():
        return None
    from PySide6.QtCore import QBuffer, QIODevice
    buf = QBuffer()
    buf.open(QIODevice.ReadWrite)
    qimg.save(buf, "PNG")
    import io
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGB")


class DropZone(QLabel):
    """Accepts dropped screenshots. Empty: an invitation to drop or paste. With an image:
    the screenshot with the found name / dialogue outlined in their area colours."""
    dropped = Signal(list)          # [PIL images]

    def __init__(self, compact: bool = False):
        super().__init__()
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(180 if compact else 240)
        self.setSizePolicy(QSizePolicy.Expanding,
                           QSizePolicy.Fixed if compact else QSizePolicy.Expanding)
        if compact:
            self.setFixedHeight(200)
        self.setAccessibleName("Drop a screenshot here")
        self._img: Image.Image | None = None
        self._boxes: list = []
        self._name_box = None
        self._hover = False
        self._empty()

    def _empty(self):
        self.setText("")
        self._style()
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._img is not None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        pm = theme.pixmap("image-plus", "ACCENT" if self._hover else "TEXT_2", 28)
        p.drawPixmap(int(cx - 14), int(cy - 50), pm)
        f = p.font()
        f.setPixelSize(theme.FS_MD)
        f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(0, cy - 12, self.width(), 24), Qt.AlignCenter,
                   "Drop a screenshot, or press Ctrl+V")
        f.setPixelSize(theme.FS_SM)
        f.setWeight(f.Weight.Normal)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(0, cy + 14, self.width(), 20), Qt.AlignCenter,
                   "Take one with Win+Shift+S or PrtScn: it's read aloud by itself. "
                   "Several at once are read in order.")
        p.end()

    def _style(self):
        self.setObjectName("dropArea")
        self.setProperty("hover", self._hover)
        self.style().unpolish(self)
        self.style().polish(self)

    # ---- drag & drop ----
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasImage() or any(Path(u.toLocalFile()).suffix.lower() in IMAGE_EXT
                                for u in md.urls()):
            self._hover = True
            self._style()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._hover = False
        self._style()

    def dropEvent(self, e):
        self._hover = False
        self._style()
        self.dropped.emit(images_from_mime(e.mimeData()))
        e.acceptProposedAction()

    # ---- showing a result ----
    def show_image(self, img: Image.Image, boxes=None, name_box=None):
        self._img, self._boxes, self._name_box = img, list(boxes or []), name_box
        self.setText("")
        self.setProperty("filled", True)          # a solid frame around a screenshot
        self._style()
        self._render()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._render()

    def _render(self):
        if self._img is None:
            return
        pm = pil_to_pixmap(self._img)
        w, h = max(80, self.width() - 16), max(60, self.height() - 16)
        scaled = pm.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        k = scaled.width() / max(1, pm.width())
        p = QPainter(scaled)
        p.setRenderHint(QPainter.Antialiasing)
        if self._name_box:
            l, t, bw, bh = self._name_box
            p.setPen(QPen(QColor(theme.NAME), 2))
            p.drawRoundedRect(QRectF((l - 4) * k, (t - 4) * k, (bw + 8) * k, (bh + 8) * k), 5, 5)
        for b in self._boxes:
            bh, top, left, bw = b
            if not bw:
                continue
            p.setPen(QPen(QColor(theme.DIALOGUE), 2))
            p.drawRoundedRect(QRectF((left - 3) * k, (top - 3) * k, (bw + 6) * k, (bh + 6) * k),
                              4, 4)
        p.end()
        self.setPixmap(scaled)


def images_from_mime(md) -> list[Image.Image]:
    out = []
    for u in md.urls():
        f = Path(u.toLocalFile())
        if f.suffix.lower() in IMAGE_EXT and f.exists():
            try:
                out.append(Image.open(f).convert("RGB"))
            except Exception:
                pass
    if not out and md.hasImage():
        img = qimage_to_pil(md.imageData())
        if img is not None:
            out.append(img)
    return out


def _thumb(img: Image.Image, h: int = 72) -> QIcon:
    t = img.copy()
    t.thumbnail((int(h * 16 / 9), h))
    return QIcon(pil_to_pixmap(t))


class ScreenshotView(QWidget):
    read_request = Signal(object)      # PIL image -> MainWindow reads and speaks it
    replay = Signal(str, str)          # speaker, text
    fixup_requested = Signal(str)      # a word to add a pronunciation fix for
    game_chip_clicked = Signal(object)  # global position: pick another game

    def __init__(self, game_getter):
        super().__init__()
        self.game_getter = game_getter
        self._queue: list[Image.Image] = []
        self.busy = False
        self._last = ("", "")
        self._recent: list[dict] = []          # {"img", "result", "speaker", "text"}
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(16)
        # A standard 32 px button (was a small chip): "Game: Eden ⌄".
        self.game_chip = button("", "chevron-down",
                                tip="Characters, voices and word memory of this game are "
                                    "used. Click to read as another game.")
        self.game_chip.setLayoutDirection(Qt.RightToLeft)      # the chevron after the name
        self.game_chip.clicked.connect(lambda: self.game_chip_clicked.emit(
            self.game_chip.mapToGlobal(self.game_chip.rect().bottomLeft())))

        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # ---- before any image: compact drop zone + recent screenshots
        start = QWidget()
        start.setObjectName("transparent")
        sl = QVBoxLayout(start)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(16)
        self.zone_start = DropZone(compact=True)
        self.zone_start.dropped.connect(self.add_images)
        sl.addWidget(self.zone_start)
        self.recent_title = section("Recent screenshots")
        sl.addWidget(self.recent_title)
        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(8)
        self.recent_row.addStretch(1)
        rw = QWidget()
        rw.setObjectName("transparent")
        rw.setLayout(self.recent_row)
        rs = QScrollArea()
        rs.setObjectName("clear")
        rs.setWidget(rw)
        rs.setWidgetResizable(True)
        rs.setFrameShape(QFrame.NoFrame)
        rs.setFixedHeight(104)
        rs.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_scroll = rs
        sl.addWidget(rs)
        self.recent_empty = label("Screenshots you read this session show up here (they're "
                                  "kept in memory only, never saved).", "muted", wrap=True)
        sl.addWidget(self.recent_empty)
        sl.addStretch(1)
        self.stack.addWidget(start)

        # ---- with an image: image | result
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.setStyleSheet("QSplitter::handle { background: transparent; }")   # a gap
        self.zone = DropZone()
        self.zone.dropped.connect(self.add_images)
        split.addWidget(self.zone)
        res = QFrame()
        res.setObjectName("panel")
        res.setMinimumWidth(300)
        res.setMaximumWidth(520)          # the screenshot gets the room
        rl = QVBoxLayout(res)
        rl.setContentsMargins(16, 16, 16, 16)
        rl.setSpacing(10)
        who = QHBoxLayout()
        who.setSpacing(10)
        self.av = Avatar("?", 32)
        who.addWidget(self.av)
        self.ed_speaker = QLineEdit()
        self.ed_speaker.setObjectName("titleEdit")
        self.ed_speaker.setPlaceholderText("Speaker")
        self.ed_speaker.setAccessibleName("Speaker")
        self.ed_speaker.setToolTip("Who says it: edit if it was read wrong")
        who.addWidget(self.ed_speaker, 1)
        rl.addLayout(who)
        self.lbl_method = ElidedLabel("", "footnote")
        rl.addWidget(self.lbl_method)
        # While OCR runs: a skeleton of the result.
        self.skeleton = QWidget()
        self.skeleton.setObjectName("transparent")
        kl = QVBoxLayout(self.skeleton)
        kl.setContentsMargins(0, 4, 0, 4)
        kl.setSpacing(10)
        for w in (None, None, 180):
            kl.addWidget(Skeleton(14, w))
        kl.addStretch(1)
        rl.addWidget(self.skeleton)
        self.ed_text = QPlainTextEdit()
        self.ed_text.setAccessibleName("Recognized text")
        self.ed_text.setPlaceholderText("The recognized line appears here")
        self.ed_text.setToolTip("The recognized line: fix it here, then Read again")
        rl.addWidget(self.ed_text, 1)
        br = QHBoxLayout()
        br.setSpacing(8)
        self.b_again = button("Read again", "play", "primary",
                              tip="Speak the line as it is now (after your edits)",
                              slot=self._read_again)
        self.b_copy = button("Copy text", "copy",
                             slot=lambda: QGuiApplication.clipboard().setText(
                                 self.ed_text.toPlainText()))
        self.b_fix = button("Add fix-up", "replace", "ghost",
                            tip="Select a word in the text, then add a pronunciation or "
                                "spelling fix for it on the Fix-ups page",
                            slot=self._fixup)
        br.addWidget(self.b_again)
        br.addWidget(self.b_copy)
        br.addWidget(self.b_fix)
        br.addStretch(1)
        rl.addLayout(br)
        self.lbl_queue = ElidedLabel("", "footnote")
        rl.addWidget(self.lbl_queue)
        split.addWidget(res)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.stack.addWidget(split)
        self._loading(False)
        self._buttons(False)
        self._refresh_recent()

        sc = QShortcut(QKeySequence.Paste, self)
        sc.setContext(Qt.WidgetWithChildrenShortcut)
        sc.activated.connect(self.paste)
        self.refresh_game()

    # ---- header
    def install_toolbar(self, header):
        self.b_new = button("New screenshot", "image-plus",
                            tip="Back to the drop zone and recent screenshots",
                            slot=self.show_start)
        header.add(button("Paste", "clipboard-paste", "primary",
                          "Read the screenshot on the clipboard   Ctrl+V", slot=self.paste),
                   self.game_chip, self.b_new)
        self.b_new.setVisible(False)

    def refresh_game(self):
        game = self.game_getter()
        self.game_chip.setText(f"Game: {game}")
        self.game_chip.setAccessibleName(f"Read as game: {game}")

    # ---- states
    def show_start(self):
        self.stack.setCurrentIndex(0)
        if hasattr(self, "b_new"):
            self.b_new.setVisible(False)

    def _show_result_view(self):
        self.stack.setCurrentIndex(1)
        if hasattr(self, "b_new"):
            self.b_new.setVisible(True)

    def _loading(self, on: bool):
        self.skeleton.setVisible(on)
        self.ed_text.setVisible(not on)

    def _buttons(self, on: bool):
        for b in (self.b_again, self.b_copy, self.b_fix):
            b.setEnabled(on)

    # ---- input
    def paste(self):
        cb = QApplication.clipboard()
        imgs = images_from_mime(cb.mimeData())
        if not imgs:
            msg = ("The clipboard has no image: take a screenshot first (Win+Shift+S or "
                   "PrtScn), then press Ctrl+V.")
            if self.stack.currentIndex() == 1:
                self.lbl_method.setText(msg)
            else:
                self.recent_empty.setText(msg)
                self.recent_empty.show()
            return
        self.add_images(imgs)

    def add_images(self, imgs: list):
        self._queue += [i for i in imgs if i is not None]
        self._next()

    def _next(self):
        if self.busy or not self._queue:
            self._show_queue()
            return
        img = self._queue.pop(0)
        self._show_queue()
        self.busy = True
        self._show_result_view()
        self.zone.show_image(img)
        self.av.set_name("?")
        self.ed_speaker.setText("")
        self.ed_speaker.setPlaceholderText("Reading…")
        self.ed_text.setPlainText("")
        self.lbl_method.setText("Reading the screenshot…")
        self._loading(True)
        self._buttons(False)
        self.read_request.emit(img)

    def _show_queue(self):
        n = len(self._queue)
        self.lbl_queue.setText(f"{n} more screenshot{'s' if n != 1 else ''} waiting"
                               if n else "")

    # ---- result
    def show_result(self, img, result, speaker: str, text: str, remember: bool = True):
        """Called by MainWindow when the screenshot has been read (and is being spoken)."""
        from ..config import NARRATOR
        self._show_result_view()
        self._loading(False)
        self.zone.show_image(img, result.boxes if result else [],
                             result.name_box if result else None)
        self.ed_speaker.setPlaceholderText("Speaker")
        if text:
            self.av.set_name(speaker)
            self.ed_speaker.setText("Narrator" if speaker == NARRATOR else speaker)
            self.ed_text.setPlainText(text)
            self.lbl_method.setText({"saved areas": "Read from this game's saved areas",
                                     "auto-detected": "Name and dialogue found automatically"
                                     }.get(result.method, "") if result else "")
            self._last = (speaker, text)
            self._buttons(True)
        else:
            self.av.set_name("?")
            self.ed_speaker.setText("")
            self.ed_text.setPlainText("")
            self.lbl_method.setText("No dialogue found: try a screenshot with the dialogue "
                                    "box visible, or set this game's areas (F6).")
            self._buttons(False)
        if remember:
            self._recent.insert(0, {"img": img, "result": result, "speaker": speaker,
                                    "text": text})
            del self._recent[RECENT_MAX:]
            self._refresh_recent()

    def done(self):
        """The current screenshot has been spoken: read the next one."""
        self.busy = False
        self._next()

    def _read_again(self):
        from ..config import NARRATOR
        text = self.ed_text.toPlainText().strip()
        who = self.ed_speaker.text().strip() or self._last[0]
        if who == "Narrator":
            who = NARRATOR
        if text:
            self.replay.emit(who, text)

    def _fixup(self):
        word = self.ed_text.textCursor().selectedText().strip()
        self.fixup_requested.emit(word)

    # ---- recent strip (memory only)
    def _refresh_recent(self):
        while self.recent_row.count() > 1:
            w = self.recent_row.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        for i, r in enumerate(self._recent):
            b = QPushButton()
            b.setObjectName("icon")
            b.setIcon(_thumb(r["img"]))
            b.setIconSize(QSize(128, 72))
            b.setFixedSize(140, 84)
            who = "Narrator" if r["speaker"] == "(narrator)" else (r["speaker"] or "No dialogue")
            tip = f"{who}: {r['text'][:80]}" if r["text"] else "No dialogue found"
            b.setToolTip(tip)
            b.setAccessibleName(f"Recent screenshot: {tip}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, r=r: self.show_result(
                r["img"], r["result"], r["speaker"], r["text"], remember=False))
            self.recent_row.insertWidget(i, b)
        has = bool(self._recent)
        self.recent_scroll.setVisible(has)
        self.recent_empty.setVisible(not has)
