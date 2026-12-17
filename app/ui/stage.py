"""The Read page's stage (design "AB 1 · Stage + Console"): the game's cover, blurred, as
the backdrop; the speaker's big portrait; the line in a VN-style dialogue box with the
name tag on its top edge; a waveform split by sentence; the Voice console (this line's
timing, the delay of the last lines, the lines made ahead); the floating control pill.

Everything is painted (no QGraphicsEffect): cheap to update every 200 ms, and nothing is
built per line."""
from __future__ import annotations

import hashlib
import statistics

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme
from .components import StatusChip, label


def _c(role_or_hex: str, alpha: float | None = None) -> QColor:
    c = QColor(theme.resolve(role_or_hex) if not role_or_hex.startswith("#") else role_or_hex)
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


# ------------------------------------------------------------------ backdrop
_BLUR: dict[str, QImage] = {}


def blurred_cover(path: str | None) -> QImage | None:
    """The cover, blurred (scaled down to a few pixels, then smoothly back up), once per
    file; None without a cover."""
    if not path:
        return None
    got = _BLUR.get(path)
    if got is not None:
        return got
    img = QImage(path)
    if img.isNull():
        return None
    small = img.scaled(48, 48, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    small = small.scaled(24, 24, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = small.scaled(480, 480, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    _BLUR[path] = out
    return out


class StageBackdrop(QWidget):
    """The game's cover art, blurred and darkened toward the bottom (dusk glows without
    one). Children sit on top of it."""

    def __init__(self):
        super().__init__()
        self.setObjectName("stage")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._img: QImage | None = None
        self._path: str | None = None

    def set_cover(self, path: str | None):
        if path == self._path:
            return
        self._path = path
        self._img = blurred_cover(path)
        self.update()

    _plain = False

    def set_plain(self, on: bool):
        """Plain page background (the Screenshot tab: no cover glow behind its controls)."""
        if self._plain != on:
            self._plain = on
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(r, _c("BG"))
        if self._plain:
            return
        if self._img is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            im = self._img
            k = max(r.width() / im.width(), r.height() / im.height())
            w, h = im.width() * k, im.height() * k
            p.setOpacity(0.55 if theme.MODE == "dark" else 0.35)
            p.drawImage(QRectF((r.width() - w) / 2, (r.height() - h) / 2, w, h), im)
            p.setOpacity(1.0)
        else:                                       # no cover: three quiet glows
            for cx, cy, rad, col in ((0.30, 0.30, 0.5, "OK"), (0.75, 0.40, 0.55, "MALE"),
                                     (0.55, 0.85, 0.5, "WARN")):
                g = QRadialGradient(r.width() * cx, r.height() * cy,
                                    max(r.width(), r.height()) * rad)
                g.setColorAt(0, _c(col, 0.10 if theme.MODE == "dark" else 0.08))
                g.setColorAt(1, _c(col, 0.0))
                p.fillRect(r, g)
        g = QLinearGradient(0, 0, 0, r.height())    # darker toward the controls
        g.setColorAt(0.0, _c("BG", 0.0))
        g.setColorAt(0.30, _c("BG", 0.0))
        g.setColorAt(1.0, _c("BG", 0.7))
        p.fillRect(r, g)


# ------------------------------------------------------------------ portrait
class StagePortrait(QWidget):
    """The speaker, big: their portrait (or initials on a tint of their colour) in a
    rounded frame glowing in their colour, the name and the voice under it."""

    def __init__(self):
        super().__init__()
        self.setObjectName("stagePortrait")
        self.setMinimumSize(120, 170)
        self.setMaximumWidth(210)
        self.setMaximumHeight(300)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._name = ""
        self._colour = ""
        self._img: QPixmap | None = None
        self._caption = ""
        self._detail = ""
        self._busy = False
        self.setAccessibleName("Speaker")

    def sizeHint(self):
        return QSize(210, 300)

    def hasHeightForWidth(self):
        return False

    def set_speaker(self, name: str, colour: str, image: str | None, caption: str,
                    detail: str = ""):
        """caption: the voice line (with a status dot); detail: "Male · 212 lines"."""
        pm = QPixmap(image) if image else QPixmap()
        self._img = None if pm.isNull() else pm
        self._name, self._colour, self._caption = name, colour, caption
        self._detail = detail
        self.setAccessibleName(f"{name}: {caption}" if caption else name)
        self.update()

    def set_busy(self, on: bool):
        if on != self._busy:
            self._busy = on
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w = min(self.width(), int(self.height() * 0.7))
        h = min(self.height(), int(w / 0.7))
        r = QRectF((self.width() - w) / 2, self.height() - h, w, h).adjusted(0.5, 0.5, -0.5, -0.5)
        col = _c(self._colour or "ACCENT")
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.save()
        p.setClipPath(path)
        if self._img is not None:
            im = self._img
            k = max(r.width() / im.width(), r.height() / im.height())
            iw, ih = im.width() * k, im.height() * k
            p.drawPixmap(QRectF(r.x() + (r.width() - iw) / 2, r.y(), iw, ih), im,
                         QRectF(im.rect()))
        else:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, theme.mix(theme.resolve("CARD"), col.name(), 0.35))
            g.setColorAt(1, theme.resolve("PANEL"))
            p.fillPath(path, g)
            f = QFont(theme.HEAD)
            f.setPixelSize(int(r.width() * 0.28))
            f.setWeight(QFont.Bold)
            p.setFont(f)
            p.setPen(_c("TEXT", 0.55))
            initials = "".join(x[0] for x in self._name.split()[:2]).upper() or "·"
            p.drawText(r.adjusted(0, -r.height() * 0.12, 0, 0), Qt.AlignCenter, initials)
        extra = 16 if self._detail else 0
        cap = QRectF(r.x(), r.bottom() - 96 - extra, r.width(), 96 + extra)   # caption shade
        g = QLinearGradient(cap.topLeft(), cap.bottomLeft())
        g.setColorAt(0, _c("BG", 0.0))
        g.setColorAt(0.55, _c("BG", 0.92))
        g.setColorAt(1, _c("BG", 0.92))
        p.fillRect(cap, g)
        p.restore()
        p.setPen(QPen(_c(self._colour or "ACCENT", 0.55), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 18, 18)
        f = QFont(theme.HEAD)
        f.setPixelSize(19)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(_c("TEXT"))
        name_r = QRectF(r.x() + 12, r.bottom() - 54 - extra, r.width() - 24, 24)
        p.drawText(name_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self._name, Qt.ElideRight, int(name_r.width())))
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        cap_r = QRectF(r.x() + 25, r.bottom() - 29 - extra, r.width() - 37, 16)
        dot = _c("WARN" if self._busy else "OK")
        p.setPen(Qt.NoPen)
        p.setBrush(dot)
        p.drawEllipse(QRectF(r.x() + 12, cap_r.center().y() - 3, 6, 6))
        p.setPen(_c("WARN_TEXT" if self._busy else "OK_TEXT"))
        text = "Making this voice (first time only)" if self._busy else self._caption
        p.drawText(cap_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, int(cap_r.width())))
        if self._detail:
            f.setPixelSize(10)
            p.setFont(f)
            p.setPen(_c("TEXT_SOFT"))
            d_r = QRectF(r.x() + 12, r.bottom() - 28, r.width() - 24, 16)
            p.drawText(d_r, Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self._detail, Qt.ElideRight, int(d_r.width())))


# ------------------------------------------------------------------ dialogue box
class DialogueBox(QFrame):
    """The line card: a rounded panel whose top edge carries the speaker's name tag.
    Its layout's first row (the tag row) straddles the edge: the panel is painted from
    TAG_OVERLAP px down."""

    TAG_OVERLAP = 16

    def __init__(self):
        super().__init__()
        self.setObjectName("dialogueBox")
        self._colour = ""

    def set_colour(self, colour: str):
        self._colour = colour
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, self.TAG_OVERLAP + 0.5, -0.5, -0.5)
        bg = _c("PANEL", 0.9)
        p.setBrush(bg)
        p.setPen(QPen(_c(self._colour or "ACCENT", 0.45), 1))
        p.drawRoundedRect(r, 18, 18)


class NameTag(QLabel):
    """The speaker's name on a chip of their colour (text dark or light, whichever
    reads)."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("nameTag")
        self._colour = ""
        self._gender = ""
        f = QFont(theme.HEAD)
        f.setPixelSize(14)
        f.setWeight(QFont.Bold)
        self.setFont(f)
        self.setContentsMargins(13, 5, 13, 5)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

    def set_colour(self, colour: str):
        self._colour = colour
        self.update()

    def set_gender(self, gender: str):
        """"male" / "female" / "unknown" (a shape before the name), "" for none."""
        self._gender = gender if gender in ("male", "female", "unknown") else ""
        self.setContentsMargins(30 if self._gender else 13, 5, 13, 5)
        self.updateGeometry()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg = _c(self._colour or "ACCENT")
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        lum = 0.2126 * bg.redF() + 0.7152 * bg.greenF() + 0.0722 * bg.blueF()
        ink = QColor(theme.mix(theme.BG, bg.name(), 0.12)) if lum > 0.45 else QColor(theme.WHITE)
        p.setFont(self.font())
        if self._gender:
            p.setPen(QPen(ink, 2))
            p.setBrush(Qt.NoBrush)
            cy = self.height() / 2
            box = QRectF(13, cy - 5, 10, 10)
            if self._gender == "male":
                p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 1.5, 1.5)
            elif self._gender == "female":
                p.drawEllipse(box.adjusted(0.5, 0.5, -0.5, -0.5))
            else:
                path = QPainterPath()
                path.moveTo(box.center().x(), box.top())
                path.lineTo(box.right(), cy)
                path.lineTo(box.center().x(), box.bottom())
                path.lineTo(box.left(), cy)
                path.closeSubpath()
                p.drawPath(path)
        p.setPen(ink)
        p.drawText(self.contentsRect(), Qt.AlignCenter, self.text())


# ------------------------------------------------------------------ waveform
class SentenceWave(QWidget):
    """The line as a waveform cut into its sentences (each as wide as its share of the
    text): spoken ones dim, the one being spoken bright up to the playhead, the rest
    dark; "2 / 3" at the end. Bars take the real voice level as it plays (a quiet shape
    from the text before that)."""

    BAR, GAP, SEG_GAP = 3, 2, 10
    RES = 64                      # amplitude samples kept per sentence

    def __init__(self):
        super().__init__()
        self.setObjectName("sentenceWave")
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._parts: list[str] = []
        self._amp: list[list[float]] = []
        self._cur = -1                # sentence being spoken (-1: none / finished)
        self._frac = 0.0
        self._done = False
        self.setAccessibleName("Waveform")

    def set_parts(self, parts: list[str]):
        self._parts = list(parts or [])
        self._amp = []
        for s in self._parts:          # a stable shape per sentence (from its text)
            h = hashlib.md5(s.encode("utf-8")).digest()
            self._amp.append([0.22 + (h[i % len(h)] / 255) * 0.5 *
                              (0.6 + 0.4 * abs(((i * 7) % 23) / 11.5 - 1))
                              for i in range(self.RES)])
        self._cur, self._frac, self._done = -1, 0.0, False
        self._label()
        self.update()

    def set_position(self, i: int, frac: float, level: float = 0.0):
        """Sentence i of the line is being spoken, frac of the way through."""
        if not self._amp:
            return
        i = max(0, min(i, len(self._amp) - 1))
        frac = max(0.0, min(1.0, frac))
        if level > 0:
            k = min(self.RES - 1, int(frac * self.RES))
            v = max(0.18, min(1.0, 0.25 + level * 1.4))
            for j in range(max(0, k - 1), min(self.RES, k + 2)):
                self._amp[i][j] = v
        self._cur, self._frac, self._done = i, frac, False
        self._label()
        self.update()

    def finish(self):
        if not self._done:
            self._cur, self._done = -1, True
            self._label()
            self.update()

    def _label(self):
        n = len(self._parts)
        i = (n if self._done else self._cur + 1) if n else 0
        self.setAccessibleDescription(f"Sentence {i} of {n}" if n else "")

    def paintEvent(self, _e):
        if not self._amp:
            return
        p = QPainter(self)
        f = QFont(theme.MONO)
        f.setPixelSize(11)
        p.setFont(f)
        n = len(self._amp)
        tag = f"{(n if self._done else max(0, self._cur + 1))} / {n}"
        tw = p.fontMetrics().horizontalAdvance(tag) + 12
        avail = max(40.0, self.width() - tw - (n - 1) * self.SEG_GAP)
        step = self.BAR + self.GAP
        total_bars = max(n * 4, int(avail // step))
        lens = [max(1, len(s)) for s in self._parts]
        whole = sum(lens)
        h = self.height()
        hi, mid = _c("ACCENT"), _c("ACCENT", 0.55)
        lo = QColor(theme.mix(theme.BG, theme.ACCENT, 0.32))
        head = _c("TEXT")
        x = 0.0
        for si, amps in enumerate(self._amp):
            nb = max(4, round(total_bars * lens[si] / whole))
            playhead = min(nb - 1, int(self._frac * nb))
            for bi in range(nb):
                a = amps[min(self.RES - 1, int(bi / nb * self.RES))]
                bh = max(3.0, a * (h - 2))
                if self._done or si < self._cur:
                    col = mid
                elif si == self._cur:
                    col = hi if bi <= playhead else lo
                else:
                    col = lo
                if si == self._cur and bi == playhead:
                    col = head                 # the playhead: one bright bar
                p.fillRect(QRectF(x, (h - bh) / 2, self.BAR, bh), col)
                x += step
            x += self.SEG_GAP
        p.setPen(_c("TEXT_2"))
        p.drawText(QRectF(self.width() - tw, 0, tw, h), Qt.AlignRight | Qt.AlignVCenter, tag)


# ------------------------------------------------------------------ voice console
class DelayBars(QWidget):
    """The delay of the last lines (newest right): green under 0.5 s, amber under 1.5 s,
    red above."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(30)
        self._vals: list[float] = []

    def set_values(self, vals: list[float]):
        if vals != self._vals:
            self._vals = list(vals)
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        n = 14
        vals = self._vals[-n:]
        if not vals:
            p.setPen(_c("TEXT_3"))
            f = QFont(theme.SANS)
            f.setPixelSize(11)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, "No lines yet")
            return
        gap = 3
        bw = (self.width() - gap * (n - 1)) / n
        x = self.width() - len(vals) * (bw + gap) + gap
        for v in vals:
            col = _c("OK" if v < 0.5 else "WARN" if v < 1.5 else "DANGER")
            bh = max(3.0, min(1.0, v / 3.0) * self.height())
            p.fillRect(QRectF(x, self.height() - bh, bw, bh), col)
            x += bw + gap


class _UpRow(QWidget):
    """A line made ahead: a disc in the speaker's colour ringed by its state, the name
    and the line, the state on the right (ready / making 0.8 s / ...)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("transparent")
        self.setFixedHeight(36)
        self._name = self._text = self._state = ""
        self._colour = ""
        self._secs = ""

    def set(self, name: str, text: str, state: str, colour: str, t0: float | None = None):
        import time
        secs = f"{time.monotonic() - t0:.1f}" if t0 and state == "making" else ""
        if (name, text, state, colour, secs) != (self._name, self._text, self._state,
                                                 self._colour, self._secs):
            self._name, self._text, self._state, self._colour = name, text, state, colour
            self._secs = secs
            self.setToolTip(f"{name}: {text}")
            self.update()

    def state_text(self) -> tuple[str, str]:
        return {"ready": ("ready", "OK_TEXT"),
                "queued": ("waiting", "TEXT_3"),         # (VoiceStudio makes one at a time)
                "making": (f"making {self._secs} s" if self._secs else "making…", "WARN_TEXT"),
                "no voice": ("making the voice", "WARN_TEXT"),
                "failed": ("couldn't make it", "DANGER_TEXT"),
                "dropped": ("skipped", "TEXT_3"),
                "ask": ("waits for a name", "WARN_TEXT")}.get(self._state, ("", "TEXT_3"))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ring = {"ready": "OK", "making": "WARN", "queued": "BORDER_HOVER", "no voice": "WARN",
                "failed": "DANGER",
                "dropped": "BORDER_HOVER", "ask": "WARN"}.get(self._state, "BORDER_HOVER")
        d = QRectF(3, 3, 30, 30)
        p.setPen(QPen(_c(ring), 2))
        p.setBrush(QColor(theme.mix(theme.BG, theme.resolve(self._colour or "UNKNOWN"), 0.35)))
        p.drawEllipse(d)
        f = QFont(theme.SANS)
        f.setPixelSize(10)
        p.setFont(f)
        st, st_role = self.state_text()
        sw = p.fontMetrics().horizontalAdvance(st) + 4 if st else 0
        p.setPen(_c(st_role))
        p.drawText(QRectF(self.width() - sw, 0, sw, self.height()),
                   Qt.AlignRight | Qt.AlignVCenter, st)
        f.setPixelSize(12)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(_c(self._colour or "TEXT"))
        x = 43
        w = self.width() - x - sw - 6
        p.drawText(QRectF(x, 1, w, 17), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self._name, Qt.ElideRight, int(w)))
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(_c("TEXT_SOFT"))
        p.drawText(QRectF(x, 18, w, 17), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self._text, Qt.ElideRight, int(w)))


class _AskBar(QFrame):
    """Under an Up next line that needs you: "Name not set · Name it" (a name the game
    sets while you play), or "It's Lora · Someone else" (a new name close to one in the
    Cast). on_ask(kind, ask, speaker) is the console's."""

    def __init__(self, console: "VoiceConsole"):
        super().__init__()
        self.console = console
        self.setObjectName("warnNote")
        self.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 5, 6, 5)
        h.setSpacing(6)
        self.text = label("", wrap=False)
        h.addWidget(self.text, 1)
        self.b_yes = QPushButton("")
        self.b_no = QPushButton("Someone else")
        for b in (self.b_yes, self.b_no):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            h.addWidget(b)
        self.b_no.setObjectName("quiet")
        self.b_yes.clicked.connect(lambda: self._answer(True))
        self.b_no.clicked.connect(lambda: self._answer(False))
        self._key = None
        self._ask: dict = {}
        self._who = ""

    def set(self, ask: dict | None, who: str):
        key = (tuple(sorted((ask or {}).items())), who)
        if key == self._key:
            return
        self._key = key
        self._ask, self._who = dict(ask or {}), who
        if not ask:
            self.hide()
            return
        if ask.get("kind") == "name":
            self.setObjectName("warnNote")
            self.text.setText("Name not set yet")
            self.text.show()
            self.b_yes.setText("Name it")
            self.b_yes.setObjectName("warnSolid")
            self.b_yes.setToolTip("The game sets this name while you play (often your own "
                                  "character's): type it, and these lines are made ahead")
            self.b_no.hide()
        else:
            self.setObjectName("transparent")
            self.text.hide()
            self.b_yes.setText(f"It's {ask.get('who', '')}")
            self.b_yes.setObjectName("softAccent")
            self.b_yes.setToolTip(f"{who} is {ask.get('who', '')}: the same character and "
                                  "voice")
            self.b_no.setToolTip(f"{who} is a new character (not asked again)")
            self.b_no.show()
        for w in (self, self.b_yes):
            w.style().unpolish(w)
            w.style().polish(w)
        self.show()

    def _answer(self, yes: bool):
        fn = getattr(self.console, "on_ask", None)
        if fn is not None:
            fn(self._ask.get("kind", ""), self._ask, self._who, yes)


class StatTile(QFrame):
    """A small number with its caption under it (the console's "This session")."""

    def __init__(self, value: str = "–", caption: str = ""):
        super().__init__()
        self.setObjectName("statTile")
        self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(0)
        self.value = label(value, "tileValue")
        self.caption = label(caption, "tileLabel")
        v.addWidget(self.value)
        v.addWidget(self.caption)

    def set(self, value: str, tip: str = ""):
        if self.value.text() != value:
            self.value.setText(value)
        self.setToolTip(tip)


class VoiceConsole(QWidget):
    """Right panel (the canvas "Voice console"): the engine state, where the voice of
    this line came from and how fast, the delay of the last lines, a note when a line
    was late, the lines made ahead, and this session's numbers."""

    UP = 3

    def __init__(self):
        super().__init__()
        self.setObjectName("voiceConsole")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(label("VOICE CONSOLE", "overline"), 1)
        self.source = StatusChip("Stopped")
        head.addWidget(self.source)
        lay.addLayout(head)
        # Until the first line there's nothing to time: one line says so (in place of
        # three rows of dashes and an empty chart).
        self.idle = label("Idle: timings show here after the first line.", "footnote",
                          wrap=True)
        lay.addWidget(self.idle)
        self.timing = QWidget()
        self.timing.setObjectName("transparent")
        tl = QVBoxLayout(self.timing)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(7)
        self.rows: dict[str, tuple[QLabel, QLabel]] = {}
        for key, title, tip in (
                ("shown", "Line shown", "Time from the line appearing in the game to VN "
                                        "Reader having its text"),
                ("voice", "Voice", "Whether the voice was made ahead, waited for, or made "
                                   "on the spot"),
                ("sound", "First sound", "Time from the line appearing to the voice "
                                         "starting"),
                ("queue", "Queue", "Lines made ahead and ready, and lines being made")):
            r = QHBoxLayout()
            r.setSpacing(6)
            t = label(title, "consoleKey")
            t.setToolTip(tip)
            v = label("—", "consoleVal")
            v.setTextFormat(Qt.RichText)
            r.addWidget(t, 1)
            r.addWidget(v)
            tl.addLayout(r)
            self.rows[key] = (t, v)
        tl.addSpacing(5)
        self.bars = DelayBars()
        tl.addWidget(self.bars)
        self.median = label("Delay per line  —", "footnote")
        tl.addWidget(self.median)
        self.late = QFrame()
        self.late.setObjectName("lateNote")
        ll = QVBoxLayout(self.late)
        ll.setContentsMargins(9, 7, 9, 7)
        self.late_text = label("", wrap=True)
        ll.addWidget(self.late_text)
        self.late.hide()
        tl.addWidget(self.late)
        lay.addWidget(self.timing)
        self.timing.hide()
        up_head = label("UP NEXT", "overline")
        lay.addSpacing(4)
        lay.addWidget(up_head)
        self.up: list[_UpRow] = []
        self.up_asks: list[_AskBar] = []
        self.up_items: list[QWidget] = []
        self.on_ask = None              # fn(kind, ask, speaker, yes): the window's
        for _ in range(self.UP):
            item = QWidget()
            item.setObjectName("transparent")
            iv = QVBoxLayout(item)
            iv.setContentsMargins(0, 0, 0, 0)
            iv.setSpacing(4)
            r = _UpRow()
            iv.addWidget(r)
            ask = _AskBar(self)
            ask.hide()
            al = QHBoxLayout()
            al.setContentsMargins(40, 0, 0, 0)
            al.addWidget(ask)
            iv.addLayout(al)
            item.hide()
            lay.addWidget(item)
            self.up.append(r)
            self.up_asks.append(ask)
            self.up_items.append(item)
        self.up_empty = label("The next lines show here while the game hook reads.",
                              "footnote", wrap=True)
        lay.addWidget(self.up_empty)
        self.ai_note = label("", "footnote", wrap=True)   # AI casting · 24 of 83 · …
        self.ai_note.hide()
        lay.addWidget(self.ai_note)
        lay.addStretch(1)                          # (the card fills the panel's height)
        self.session_head = label("THIS SESSION", "overline")
        lay.addWidget(self.session_head)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.tiles = {k: StatTile("–", c) for k, c in (("time", "reading"), ("lines", "lines"),
                                                     ("ahead", "made ahead"))}
        for t in self.tiles.values():
            tiles.addWidget(t, 1)
        lay.addLayout(tiles)
        self._marks_id = None

    def set_ai_note(self, text: str):
        self.ai_note.setText(text)
        self.ai_note.setVisible(bool(text))

    def set_source(self, text: str, tone: str, tip: str | None = None):
        if self.source.text() != text.removeprefix("● ") or \
                self.source.property("tone") != tone:
            self.source.set(text, tone)
        if tip is not None:
            self.source.setToolTip(tip)

    def set_queue(self, ready: int, making: int):
        ok, warn = theme.resolve("OK_TEXT"), theme.resolve("WARN_TEXT")
        parts = []
        if ready:
            parts.append(f'<span style="color:{ok}">{ready} ready</span>')
        if making:
            parts.append(f'<span style="color:{warn}">{making} making</span>')
        self.rows["queue"][1].setText(" · ".join(parts) or "empty")

    def set_session(self, minutes: str, lines: str, ahead: str, ahead_tip: str = ""):
        self.tiles["time"].set(minutes, "Time read this session")
        self.tiles["lines"].set(lines, "Lines read this session")
        self.tiles["ahead"].set(ahead, ahead_tip or "Lines whose voice was ready when shown")

    def set_timing(self, marks: list, history: list[float]):
        """marks: the last line's [(stage, secs, note)] (app/latency.py)."""
        key = (id(marks), len(marks), len(history), history[-1] if history else None)
        if key == self._marks_id:
            return
        self._marks_id = key
        timed = bool(history or marks)
        if self.timing.isHidden() == timed:
            self.timing.setVisible(timed)
            self.idle.setVisible(not timed)
        self.bars.set_values(history)
        if history:
            slow = sum(1 for v in history[-14:] if v >= 1.5)
            danger = theme.resolve("DANGER_TEXT")
            self.median.setTextFormat(Qt.RichText)
            self.median.setText(f"Delay per line · median {statistics.median(history):.2f} s"
                                + (f' · <span style="color:{danger}">{slow} slow</span>'
                                   if slow else ""))
        if not marks:
            return
        first = next((t for s, t, _n in marks if s in ("hook", "ocr1", "stable")), 0.0)
        voice = [(t, n) for s, t, n in marks if s == "voice"]
        note = voice[-1][1] if voice else ""
        total = marks[-1][1]
        how = {"": "made ahead", "ready": "made ahead", "waited for prefetch": "waited",
               "made now": "made now"}.get(note, note or "made ahead")
        tone = {"made ahead": "ok", "waited": "warn", "made now": "danger"}.get(how, "")
        self._val("shown", f"{first:.2f} s", "")
        self._val("voice", how, tone)
        self._val("sound", f"{total:.2f} s",
                  "ok" if total < 0.5 else "warn" if total < 1.5 else "danger")
        late = how == "made now" and total >= 1.5
        self.late_text.setText("This line was made late: it wasn't in the queue yet "
                               "(skipped ahead, or a new voice).")
        self.late.setVisible(late)

    def _val(self, key: str, text: str, tone: str):
        v = self.rows[key][1]
        v.setText(text)
        if v.property("tone") != tone:
            v.setProperty("tone", tone)
            v.style().unpolish(v)
            v.style().polish(v)

    def set_up_next(self, items: list[dict], colour_of):
        shown = items[:self.UP]
        for row, ask, item, it in zip(self.up, self.up_asks, self.up_items, shown):
            row.set(it.get("name", ""), it.get("text", ""), it.get("state", ""),
                    colour_of(it.get("name", "")), it.get("t0"))
            ask.set(it.get("ask"), it.get("name", ""))
            item.show()
        for item in self.up_items[len(shown):]:
            item.hide()
        self.up_empty.setVisible(not shown)
        self.set_queue(sum(1 for it in items if it.get("state") == "ready"),
                       sum(1 for it in items if it.get("state") in ("making", "no voice")))


class ReadProgress(QWidget):
    """The Read header's progress: where you are in the story over a thin bar, the
    percent and the time left (the game's script size and your reading speed)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("transparent")
        self.setFixedWidth(250)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.where = label("", "soft")
        self.rest = label("", "mono")
        top.addWidget(self.where, 1)
        top.addWidget(self.rest)
        v.addLayout(top)
        from .components import ValueBar
        self.bar = ValueBar(0.0, 4)
        v.addWidget(self.bar)

    def set(self, where: str, frac: float | None, rest: str, tip: str = ""):
        self.where.setText(where)
        self.rest.setText(rest)
        self.bar.set_value(frac or 0.0)
        self.bar.setVisible(frac is not None)
        self.setToolTip(tip)


# ------------------------------------------------------------------ control pill
class ControlPill(QFrame):
    """The floating playback controls at the bottom of the stage."""

    def __init__(self):
        super().__init__()
        self.setObjectName("controlPill")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(6, 6, 6, 6)
        self.lay.setSpacing(6)

    def add(self, *widgets):
        for w in widgets:
            self.lay.addWidget(w, 0, Qt.AlignVCenter)

    def divider(self):
        d = QFrame()
        d.setObjectName("vline")
        d.setFixedHeight(22)
        self.lay.addSpacing(4)
        self.lay.addWidget(d, 0, Qt.AlignVCenter)
        self.lay.addSpacing(4)


__all__ = ["StageBackdrop", "StagePortrait", "DialogueBox", "NameTag", "SentenceWave",
           "VoiceConsole", "ControlPill", "ReadProgress", "StatTile"]
