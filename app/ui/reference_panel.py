"""The Voices page's "Reference" section: a voice's reference script and its recordings.

A clone copies the voice *and* delivery of one short recording (4-20 s). So each voice has
a script of short takes (3 to 8 passages) written as that character speaking; the user can
read one take into the microphone (or upload a clip) and the voice is then cloned from it.
A built-in voice comes with its own reference take (made from one of its passages by
tools/voice_lab). Text alone never makes a new voice: a voice with no recording at all has
its designed voice read take 1, and that reading becomes the reference.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QPlainTextEdit, QRadioButton,
                               QVBoxLayout, QWidget)

from ..presets import active_ref, script_edited, script_takes
from ..ref_scripts import word_count
from .components import button, label, set_tone

TAKE_KIND = ("everyday delivery", "signature trait", "softer moment")
MAX_TAKES = 10                      # the longest built-in script (main voices)


def take_kind(n: int, total: int) -> str:
    return TAKE_KIND[n - 1] if total <= 3 else f"passage {n} of {total}"


class _Take(QWidget):
    def __init__(self, n: int, panel: "ReferencePanel"):
        super().__init__()
        self.setObjectName("transparent")
        self.n = n
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(f"Take {n}", "strong"))
        self.kind = label(TAKE_KIND[n - 1] if n <= 3 else "", "footnote")
        head.addWidget(self.kind)
        head.addStretch(1)
        self.words = label("", "number")
        head.addWidget(self.words)
        v.addLayout(head)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName(f"Take {n} text")
        self.text.setFixedHeight(78)
        self.text.textChanged.connect(self._count)
        v.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.b_rec = button("Record", "mic", tip="Read this take aloud into your microphone "
                            "(6-20 s, a quiet room, in the character's voice; it stops by "
                            "itself at 20 s)",
                            slot=lambda: panel.record.emit(n))
        row.addWidget(self.b_rec)
        row.addWidget(button("Upload", "upload", "ghost", tip="Use an audio file of someone "
                             "reading this take (wav, mp3, flac, ogg or aiff; 4-20 s, a longer "
                             "file is cut to its cleanest 20 s)",
                             slot=lambda: panel.upload.emit(n)))
        self.b_play = button("", "play", "ghost", tip="Hear the recording",
                             slot=lambda: panel.play.emit(n))
        row.addWidget(self.b_play)
        self.b_del = button("", "trash-2", "ghost", tip="Delete this recording",
                            slot=lambda: panel.remove.emit(n))
        row.addWidget(self.b_del)
        row.addStretch(1)
        v.addLayout(row)
        row2 = QHBoxLayout()                       # (a second row: fits narrow panes)
        row2.setSpacing(8)
        self.status = label("No recording", "pill")
        row2.addWidget(self.status)
        self.use = QRadioButton("Clone from this take")
        self.use.setToolTip("The voice is cloned from this recording")
        self.use.toggled.connect(lambda on: on and not panel._loading and panel.use.emit(n))
        row2.addWidget(self.use)
        row2.addStretch(1)
        v.addLayout(row2)
        self.why = label("", "footnote", wrap=True)
        v.addWidget(self.why)

    def _count(self):
        self.words.setText(f"{word_count(self.text.toPlainText())} words")


class ReferencePanel(QWidget):
    save_script = Signal(object)       # list of 3+ takes, or None = back to the default
    record = Signal(int)
    upload = Signal(int)
    play = Signal(int)
    use = Signal(int)
    remove = Signal(int)
    preview = Signal()                 # hear the voice as it is cloned now
    compare = Signal()                 # the recording, then the cloned voice

    def __init__(self):
        super().__init__()
        self.setObjectName("transparent")
        self._loading = False
        self._editing = False
        self._p: dict = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        src = QHBoxLayout()
        src.setSpacing(8)
        self.lbl_source = label("", "strong", wrap=True)
        src.addWidget(self.lbl_source, 1)
        self.b_preview = button("Preview cloned voice", "play", "primary",
                                tip="Hear this voice as it is cloned now (from the chosen "
                                    "recording, else the designed voice reading take 1)",
                                slot=self.preview.emit)
        src.addWidget(self.b_preview, 0, Qt.AlignTop)
        self.b_compare = button("Compare", "volume-2", "ghost",
                                tip="Your recording, then the cloned voice, one after the other",
                                slot=self.compare.emit)
        src.addWidget(self.b_compare, 0, Qt.AlignTop)
        v.addLayout(src)
        v.addWidget(label("Read a take aloud in the character's voice (6-20 s: two or three "
                          "sentences are enough, stop when you like), or upload a clip: the "
                          "voice is cloned from that recording and keeps its delivery on every "
                          "line. VoiceStudio writes down what was said. Text alone can't "
                          "create a voice: without a recording, the designed voice reads the "
                          "start of take 1.", "footnote", wrap=True))
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(button("Copy script", "copy", "ghost", tip="Copy every take",
                             slot=self._copy))
        self.b_edit = button("Edit", "pencil", "ghost", tip="Change the takes",
                             slot=self._edit)
        bar.addWidget(self.b_edit)
        self.b_save = button("Save", "check", "primary", slot=self._save)
        bar.addWidget(self.b_save)
        self.b_cancel = button("Cancel", "", "ghost", slot=self._cancel)
        bar.addWidget(self.b_cancel)
        self.b_reset = button("Reset to default", "rotate-ccw", "ghost",
                              tip="Back to the built-in script",
                              slot=lambda: self.save_script.emit(None))
        bar.addWidget(self.b_reset)
        bar.addStretch(1)
        self.total = label("", "number")
        bar.addWidget(self.total)
        v.addLayout(bar)
        self.group = QButtonGroup(self)
        self.takes = []
        self._n = 3                        # takes shown (the voice's script length)
        for n in range(1, MAX_TAKES + 1):
            t = _Take(n, self)
            self.group.addButton(t.use)
            t.text.textChanged.connect(self._total)
            self.takes.append(t)
            v.addWidget(t)
        self.b_save.hide()
        self.b_cancel.hide()

    # ---- script
    def _texts(self) -> list[str]:
        return [t.text.toPlainText().strip() for t in self.takes[:self._n]]

    def _total(self):
        self.total.setText(f"{sum(word_count(x) for x in self._texts())} words")

    def _copy(self):
        QGuiApplication.clipboard().setText(
            "\n\n".join(f"Take {i}: {x}" for i, x in enumerate(self._texts(), 1)))

    def _edit(self):
        self._editing = True
        for t in self.takes:
            t.text.setReadOnly(False)
        self.takes[0].text.setFocus()
        self._buttons()

    def _cancel(self):
        self._editing = False
        self.set_preset(self._p)

    def _save(self):
        texts = self._texts()
        if any(not x for x in texts):
            return
        self._editing = False
        for t in self.takes:
            t.text.setReadOnly(True)
        self._buttons()
        self.save_script.emit(texts)

    def _buttons(self):
        e = self._editing
        self.b_edit.setVisible(not e)
        self.b_save.setVisible(e)
        self.b_cancel.setVisible(e)
        self.b_reset.setVisible(not e and script_edited(self._p))

    # ---- state
    def set_preset(self, p: dict):
        self._p = p
        self._loading = True
        texts = script_takes(p) or ("", "", "")
        if not self._editing:
            self._n = max(3, min(MAX_TAKES, len(texts)))
            for t in self.takes:
                t.setVisible(t.n <= self._n)
                t.kind.setText(take_kind(t.n, self._n))
            for t, x in zip(self.takes, texts):
                if t.text.toPlainText() != x:
                    t.text.setPlainText(x)
                t.text.setReadOnly(True)
        ref = active_ref(p)
        self.b_compare.setEnabled(bool(ref and str(ref.get("file", "")).startswith("rec:")))
        if ref and str(ref.get("file", "")).startswith("asset:"):
            self.lbl_source.setText(f"Cloned from its bundled reference take: {ref['source']}")
        elif ref:
            self.lbl_source.setText(f"Cloned from a real voice: {ref['source']}")
        elif texts[0]:
            self.lbl_source.setText("Designed voice reading take 1 (no recording yet)")
        else:
            self.lbl_source.setText("Designed voice (no script or recording)")
        takes = p.get("takes") or {}
        use = str(p.get("use_take") or "")
        for t in self.takes:
            e = takes.get(str(t.n))
            if e:
                ok = bool(e.get("ok"))
                t.status.setText(f"Ready · {e.get('dur', 0):g} s" if ok else "Not usable")
                set_tone(t.status, "ok" if ok else "danger")
                t.why.setText("" if ok else e.get("why", ""))
            else:
                t.status.setText("No recording")
                set_tone(t.status, "")
                t.why.setText("")
            t.why.setVisible(bool(t.why.text()))
            t.b_play.setEnabled(bool(e))
            t.b_del.setEnabled(bool(e))
            t.use.setEnabled(bool(e and e.get("ok")))
            t.use.setChecked(bool(e and e.get("ok")) and use == str(t.n))
        if not any(t.use.isChecked() for t in self.takes):
            self.group.setExclusive(False)
            for t in self.takes:
                t.use.setChecked(False)
            self.group.setExclusive(True)
        self._buttons()
        self._total()
        self._loading = False

    def set_recording(self, n: int | None, seconds: float = 0.0):
        """Take n is being recorded (its button turns into Stop), or nothing is."""
        for t in self.takes:
            rec = t.n == n
            t.b_rec.setText(f"Stop  {seconds:4.1f} s" if rec else "Record")
            t.b_rec.setEnabled(n is None or rec)
