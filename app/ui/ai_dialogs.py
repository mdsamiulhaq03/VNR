"""Dialogs for the voice library and AI casting: a new voice by hand, a character's
profile, and recasting one character with AI (preview, then Apply / Regenerate / Cancel).

They only collect choices and show results; the work (and every thread) is in the main
window (app/ui/window/ai.py)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout,
                               QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget)

from .. import profiles, voices
from . import theme
from ..presets import CATEGORIES, default_category, fit_category
from .components import Dialog, button, label, set_tone
from .presets_view import combo, gender_toggle, nice


class NewVoiceDialog(Dialog):
    """A new voice by hand: its name and design (adult ages only), and optionally the
    script its reference is read from."""

    def __init__(self, parent, gender: str = "female"):
        super().__init__(parent, "New voice", "Design a voice. After it's created you can "
                         "also record or upload a real clip for it on its card.", "plus",
                         width=560)
        f = QFormLayout()
        f.setHorizontalSpacing(14)
        f.setVerticalSpacing(8)
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("e.g. Sultry Bartender")
        self.ed_name.setAccessibleName("Voice name")
        f.addRow("Name", self.ed_name)
        g_lay, self.gbtn = gender_toggle(self, ("female", "male"))
        self.gbtn.get(gender, self.gbtn["female"]).setChecked(True)
        box = QWidget()
        box.setObjectName("transparent")
        box.setLayout(g_lay)
        f.addRow("Gender", box)
        self.cb_age = combo(voices.ADULT_AGES, "young adult")
        f.addRow("Age", self.cb_age)
        self.cb_pitch = combo(voices.PITCHES, "moderate pitch")
        f.addRow("Pitch", self.cb_pitch)
        self.cb_accent = combo(voices.ACCENTS, "", ("Any accent", ""))
        f.addRow("Accent", self.cb_accent)
        self.cb_whisper = QCheckBox("Whisper every line")
        f.addRow("Whisper", self.cb_whisper)
        self.cb_cat = QComboBox()
        for c in CATEGORIES:
            self.cb_cat.addItem(c["title"], c["key"])
        self.cb_cat.setCurrentIndex(max(0, self.cb_cat.findData(
            default_category(gender))))
        f.addRow("Group", self.cb_cat)
        self.ed_note = QLineEdit()
        self.ed_note.setPlaceholderText("Personality in a few words (optional)")
        f.addRow("Note", self.ed_note)
        self.ed_script = QPlainTextEdit()
        self.ed_script.setPlaceholderText("Optional: 25–45 words written as this character "
                                          "speaking. The voice copies how this is read.")
        self.ed_script.setMaximumHeight(90)
        f.addRow("Script", self.ed_script)
        self.content.addLayout(f)
        self.add_button("Cancel", accept=False)
        b = self.add_button("Create voice", "primary")
        b.setDefault(True)

    def gender(self) -> str:
        return "male" if self.gbtn["male"].isChecked() else "female"

    def spec(self) -> dict:
        g = self.gender()
        cat = fit_category(self.cb_cat.currentData(), g)
        take = " ".join(self.ed_script.toPlainText().split())
        return {"name": self.ed_name.text().strip() or "New voice", "gender": g,
                "age": self.cb_age.currentData() or "young adult",
                "pitch": self.cb_pitch.currentData() or "moderate pitch",
                "accent": self.cb_accent.currentData() or "",
                "style": "whisper" if self.cb_whisper.isChecked() else "",
                "category": cat, "note": self.ed_note.text().strip(),
                "script": [take, take, take] if len(take.split()) >= 8 else None}


AUDIO_FILTER = "Audio (*.wav *.mp3 *.flac *.ogg *.aiff *.aif);;All files (*)"
AUDIO_TYPES = (".wav", ".mp3", ".flac", ".ogg", ".oga", ".aiff", ".aif")
# What soundfile can't read: say what to do instead of a decoder error.
OTHER_AUDIO = (".m4a", ".aac", ".wma", ".opus", ".webm", ".mp4", ".amr", ".3gp")
LANGUAGES = [("Automatic", "Auto"), ("English", "English"), ("Japanese", "Japanese"),
             ("Chinese", "Chinese"), ("Korean", "Korean"), ("Spanish", "Spanish"),
             ("French", "French"), ("German", "German"), ("Portuguese", "Portuguese"),
             ("Russian", "Russian"), ("Italian", "Italian")]


def _clock(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


def describe_clip(d: dict) -> str:
    """What the dialog says about a checked recording (prepare_detail's result)."""
    from ..voice_refs import MIN_S
    if not d["ok"]:
        why = d["why"]
        if why.startswith("too short"):
            return (f"Too short ({d['dur']:.1f} s of speech). Use at least {MIN_S:.0f} "
                    "seconds of clear speech.")
        return f"Can't use this recording: {why}."
    if d["total"] > d["dur"] + 1:
        return (f"Using {d['dur']:.0f} s from {_clock(d['start'])}–"
                f"{_clock(d['start'] + d['dur'])} of your {d['total']:.0f} s recording "
                "(its cleanest part). Clear recording.")
    return f"{d['dur']:.1f} s of speech. Clear recording."


class RecordingVoiceDialog(Dialog):
    """A new voice cloned from a recording: the file (checked as soon as it's picked,
    playable), a name, Male / Female, an optional description and the language. Create
    stays off until there's a usable clip, a name and a gender.

    play(wav) / stop(): the window's player (the dialog never plays audio itself)."""
    _checked = Signal(object, object)      # (result dict or None, error text), from a thread

    def __init__(self, parent, play=None, stop=None, gender: str = ""):
        super().__init__(parent, "New voice from a recording",
                         "Pick a short recording of one person talking (WAV or MP3, "
                         "4–20 seconds of speech; a longer file is cut to its cleanest "
                         "20 s). The voice is cloned from it and can speak any line.",
                         "audio-lines", width=560)
        self._play, self._stop = play, stop
        self.path = ""
        self.data: bytes | None = None
        self.result: dict | None = None
        self._token = 0
        self._checked.connect(self._on_checked)
        self.setAcceptDrops(True)

        f = QFormLayout()
        f.setHorizontalSpacing(14)
        f.setVerticalSpacing(8)
        # the recording
        rec = QVBoxLayout()
        rec.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.b_choose = button("Choose file…", "upload", slot=self.choose)
        self.b_play = button("Play", "play", "ghost", tip="Hear the recording",
                             slot=self.toggle_play)
        self.b_remove = button("Remove", "x", "ghost", tip="Clear the recording",
                               slot=self.clear)
        for b in (self.b_choose, self.b_play, self.b_remove):
            row.addWidget(b)
        row.addStretch(1)
        rec.addLayout(row)
        self.lbl_file = label("No file yet. You can also drop one here.", "muted", wrap=True)
        rec.addWidget(self.lbl_file)
        self.lbl_check = label("", "statusLine", wrap=True)
        self.lbl_check.hide()
        rec.addWidget(self.lbl_check)
        rbox = QWidget()
        rbox.setObjectName("transparent")
        rbox.setLayout(rec)
        f.addRow("Recording", rbox)
        # who it is
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("e.g. Aunt Mei")
        self.ed_name.setAccessibleName("Voice name")
        self.ed_name.textChanged.connect(self._sync)
        f.addRow("Name", self.ed_name)
        g_lay, self.gbtn = gender_toggle(self, ("female", "male"),
                                         on_click=lambda _g: self._sync())
        if gender in self.gbtn:
            self.gbtn[gender].setChecked(True)
        box = QWidget()
        box.setObjectName("transparent")
        box.setLayout(g_lay)
        f.addRow("Gender", box)
        self.ed_note = QLineEdit()
        self.ed_note.setPlaceholderText("Description or tags (optional), e.g. calm, older sister")
        f.addRow("Description", self.ed_note)
        self.cb_lang = QComboBox()
        for text, key in LANGUAGES:
            self.cb_lang.addItem(text, key)
        self.cb_lang.setToolTip("The language spoken in the recording. Automatic works for "
                                "most clips.")
        f.addRow("Language", self.cb_lang)
        self.content.addLayout(f)
        self.add_button("Cancel", accept=False)
        self.b_create = self.add_button("Create voice", "primary")
        self.b_create.setDefault(True)
        self._sync()

    # ---- the file
    def choose(self):
        from PySide6.QtWidgets import QFileDialog
        path, _f = QFileDialog.getOpenFileName(self, "A recording of the voice", "",
                                               AUDIO_FILTER)
        if path:
            self.load(path)

    def load(self, path: str, data: bytes | None = None):
        """Read and check a file (the check runs on a thread; tests pass data)."""
        import os
        import threading
        self.stop_playing()
        self.path, self.data, self.result = path, None, None
        self._token += 1
        token = self._token
        name = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()
        self.lbl_file.setText(name)
        if ext in OTHER_AUDIO:
            self._show_problem(f"{ext[1:].upper()} files can't be read. Save it as MP3 or WAV "
                               "first.")
            return
        if data is None:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as e:
                self._show_problem(f"Couldn't open the file ({e.strerror or e}).")
                return
        self.lbl_check.setText("Checking the recording…")
        set_tone(self.lbl_check, "")
        self.lbl_check.show()
        self._sync()

        def work(raw=data, g=self.gender() or "unknown"):
            from ..voice_refs import prepare_detail
            try:
                res, err = prepare_detail(raw, g), ""
            except ValueError as e:
                res, err = None, str(e)
            try:
                self._checked.emit((token, raw, res), err)
            except RuntimeError:               # the dialog closed meanwhile
                pass
        threading.Thread(target=work, name="voice-check", daemon=True).start()

    def _on_checked(self, payload, err: str):
        token, raw, res = payload
        if token != self._token:
            return                              # a newer file was picked
        if res is None:
            ext = (self.path.rsplit(".", 1)[-1] if "." in self.path else "").lower()
            self._show_problem("That file couldn't be read as audio. Use a WAV or MP3." if
                               ext not in ("wav", "mp3") else
                               f"That file couldn't be read ({err}).")
            return
        self.data, self.result = raw, res
        self.lbl_check.setText(describe_clip(res))
        set_tone(self.lbl_check, "ok" if res["ok"] else "warn")
        self.lbl_check.show()
        self._sync()

    def _show_problem(self, text: str):
        self.data, self.result = None, None
        self.lbl_check.setText(text)
        set_tone(self.lbl_check, "warn")
        self.lbl_check.show()
        self._sync()

    def clear(self):
        self.stop_playing()
        self._token += 1
        self.path, self.data, self.result = "", None, None
        self.lbl_file.setText("No file yet. You can also drop one here.")
        self.lbl_check.hide()
        self._sync()

    def toggle_play(self):
        if getattr(self, "_playing", False):
            self.stop_playing()
            return
        if self.result and self._play:
            self._play(self.result["wav"])         # what will be cloned (trimmed)
            self._playing = True
            self.b_play.setText("Stop")
            self.b_play.setIcon(theme.icon("square", "TEXT_2", 14))

    def stop_playing(self):
        if getattr(self, "_playing", False) and self._stop:
            self._stop()
        self._playing = False
        self.b_play.setText("Play")
        self.b_play.setIcon(theme.icon("play", "TEXT_2", 14))

    def dragEnterEvent(self, e):                # noqa: N802 (Qt)
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):                     # noqa: N802 (Qt)
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.load(urls[0])

    # ---- the answers
    def gender(self) -> str:
        return next((g for g, b in self.gbtn.items() if b.isChecked()), "")

    def ready(self) -> bool:
        return bool(self.result and self.result["ok"] and self.ed_name.text().strip()
                    and self.gender())

    def _sync(self):
        has = self.result is not None
        self.b_play.setEnabled(has and self._play is not None)
        self.b_remove.setEnabled(bool(self.path))
        self.b_choose.setText("Replace…" if self.path else "Choose file…")
        self.b_create.setEnabled(self.ready())
        missing = [w for w, ok in (("a usable recording", bool(has and self.result["ok"])),
                                   ("a name", bool(self.ed_name.text().strip())),
                                   ("Male or Female", bool(self.gender()))) if not ok]
        self.b_create.setToolTip("Needs " + ", ".join(missing) if missing else "")

    def accept(self):
        if not self.ready():
            return
        self.stop_playing()
        super().accept()

    def reject(self):
        self.stop_playing()
        super().reject()

    def spec(self) -> dict:
        return {"name": self.ed_name.text().strip()[:60], "gender": self.gender(),
                "note": self.ed_note.text().strip(),
                "language": self.cb_lang.currentData() or "Auto",
                "data": self.data, "file": self.path}


class ProfileDialog(Dialog):
    """A character's profile. Fields the AI filled carry an "AI" mark; typing in one
    makes it yours (automatic analysis never overwrites it)."""
    regenerate = Signal()
    _done = Signal(object, str)          # (record or None, error) from the main window

    def __init__(self, parent, name: str, rec: dict, ai_on: bool):
        shown = "the narrator" if name == "(narrator)" else name
        super().__init__(parent, f"{shown[:1].upper()}{shown[1:]}: profile",
                         "Who this character is. AI casting reads it with their lines; "
                         "what you type here always wins.", "user", width=620)
        self.name = name
        self.edits: dict[str, QWidget] = {}
        self.marks: dict[str, QWidget] = {}
        self._orig: dict[str, str] = {}
        f = QFormLayout()
        f.setHorizontalSpacing(14)
        f.setVerticalSpacing(8)
        options = {"personality": profiles.PERSONALITIES, "story_role": profiles.STORY_ROLES,
                   "speaking_style": profiles.SPEAKING_STYLES}
        for key, title, hint in profiles.FIELDS:
            row = QHBoxLayout()
            row.setSpacing(6)
            if key in options:
                w = QComboBox()
                w.setEditable(True)
                w.addItem("")
                w.addItems(options[key])
                w.lineEdit().setPlaceholderText(hint)
            elif key == "accent":
                w = QComboBox()
                w.addItem("No preference", "")
                for a in voices.ACCENTS:
                    w.addItem(nice(a), a)
            elif key == "pitch":
                w = QComboBox()
                w.addItem("No preference", "")
                for p in voices.PITCHES:
                    w.addItem(nice(p), p)
            elif key in ("description", "notes", "voice_direction"):
                w = QPlainTextEdit()
                w.setPlaceholderText(hint)
                w.setMaximumHeight(56)
            else:
                w = QLineEdit()
                w.setPlaceholderText(hint)
            w.setAccessibleName(title)
            row.addWidget(w, 1)
            mark = label("AI", "pill")
            set_tone(mark, "accent")
            mark.setToolTip("Filled in by AI casting from the dialogue. Edit it to make it "
                            "yours.")
            mark.setFixedWidth(34)
            sp = mark.sizePolicy()                   # hidden, it keeps its room: every
            sp.setRetainSizeWhenHidden(True)         # field ends at the same edge
            mark.setSizePolicy(sp)
            mark.setAlignment(Qt.AlignCenter)
            mark.hide()
            row.addWidget(mark, 0, Qt.AlignVCenter)
            self.edits[key] = w
            self.marks[key] = mark
            f.addRow(title, row)
        self.content.addLayout(f)
        self.lbl_status = label("", "footnote", wrap=True)
        self.lbl_status.setTextFormat(Qt.RichText)
        self.content.addWidget(self.lbl_status)
        self.b_regen = button("Regenerate AI fields", "sparkles", "ghost",
                              tip="Ask the AI again. Only the fields marked AI change; "
                                  "yours stay.", slot=self._regen)
        self.b_regen.setVisible(ai_on)
        self.buttons.insertWidget(0, self.b_regen)
        self.add_button("Cancel", accept=False)
        b = self.add_button("Save", "primary")
        b.setDefault(True)
        self._done.connect(self._finished)
        self.set_profile(rec)

    def _text(self, key: str) -> str:
        w = self.edits[key]
        if isinstance(w, QPlainTextEdit):
            return " ".join(w.toPlainText().split())
        if isinstance(w, QComboBox) and not w.isEditable():
            return w.currentData() or ""
        if isinstance(w, QComboBox):
            return w.currentText().strip()
        return w.text().strip()

    def set_profile(self, rec: dict):
        prof = profiles.get(rec)
        self._orig = {}
        for key in profiles.KEYS:
            f = prof.get(key) or {}
            v = f.get("value", "")
            w = self.edits[key]
            if isinstance(w, QPlainTextEdit):
                w.setPlainText(v)
            elif isinstance(w, QComboBox) and not w.isEditable():
                i = w.findData(v)
                w.setCurrentIndex(max(0, i))
            elif isinstance(w, QComboBox):
                w.setCurrentText(v)
            else:
                w.setText(v)
            self._orig[key] = self._text(key)
            self.marks[key].setVisible(bool(v) and f.get("source") == "ai")

    def changes(self) -> dict[str, str]:
        """The fields the user changed (they become the user's own)."""
        return {k: self._text(k) for k in profiles.KEYS if self._text(k) != self._orig.get(k)}

    def _regen(self):
        self.b_regen.setEnabled(False)
        self.lbl_status.setText("Asking the AI…")
        self.regenerate.emit()

    def _finished(self, rec, error: str):
        self.b_regen.setEnabled(True)
        if error:
            import html as _h
            self.lbl_status.setText(theme.img_tag("x", "DANGER") + "&nbsp; " + _h.escape(str(error)))
            return
        keep = self.changes()                # what was typed meanwhile stays
        self.set_profile(rec)
        for k, v in keep.items():
            w = self.edits[k]
            if isinstance(w, QPlainTextEdit):
                w.setPlainText(v)
            elif isinstance(w, QComboBox) and not w.isEditable():
                w.setCurrentIndex(max(0, w.findData(v)))
            elif isinstance(w, QComboBox):
                w.setCurrentText(v)
            else:
                w.setText(v)
        self.lbl_status.setText(theme.img_tag("check", "OK") + "&nbsp; AI fields updated")


class RecastDialog(Dialog):
    """Recast one character: the AI's proposal next to the current voice. Nothing changes
    until Apply."""
    ask = Signal(list)                   # voice ids already suggested (to exclude)
    preview = Signal(object)             # the proposal: hear it
    _done = Signal(object, str)          # (proposal or None, error) from the main window

    def __init__(self, parent, name: str, current: str, manual: bool,
                 describe, title: str = "", body: str = "", heading: str = "AI suggests"):
        shown = "the narrator" if name == "(narrator)" else name
        super().__init__(parent, title or f"Recast {shown} with AI",
                         body or "The AI reads their lines and profile and picks the voice "
                         "that fits. Nothing changes until you apply it.", "wand-sparkles",
                         width=600)
        self.describe = describe            # proposal -> (title, details)
        self.proposal = None
        self.tried: list[str] = []
        cur = QFrame()
        cur.setObjectName("card")
        cl = QVBoxLayout(cur)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.addWidget(label("Now", "footnote"))
        cl.addWidget(label(current, "strong", wrap=True))
        self.content.addWidget(cur)
        new = QFrame()
        new.setObjectName("card")
        nl = QVBoxLayout(new)
        nl.setContentsMargins(14, 10, 14, 10)
        nl.addWidget(label(heading, "footnote"))
        self.lbl_new = label("Asking the AI…", "headline", wrap=True)
        nl.addWidget(self.lbl_new)
        from PySide6.QtWidgets import QProgressBar
        self.busy = QProgressBar()                 # moving while the AI is asked
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setAccessibleName("Asking the AI")
        nl.addWidget(self.busy)
        self.lbl_details = label("", "muted", wrap=True)
        nl.addWidget(self.lbl_details)
        self.lbl_why = label("", "footnote", wrap=True)
        nl.addWidget(self.lbl_why)
        prow = QHBoxLayout()
        self.b_hear = button("Hear it", "play", tip="Hear one of their lines in this voice",
                             slot=lambda: self.proposal and self.preview.emit(self.proposal))
        self.b_hear.setEnabled(False)
        prow.addWidget(self.b_hear)
        prow.addStretch(1)
        nl.addLayout(prow)
        self.content.addWidget(new)
        self.lbl_warn = label("This replaces a voice you picked yourself." if manual else "",
                              "footnote", wrap=True)
        self.lbl_warn.setVisible(manual)
        self.content.addWidget(self.lbl_warn)
        self.b_regen = button("Regenerate", "refresh-cw", "ghost",
                              tip="Ask again for a different voice", slot=self._again)
        self.b_regen.setEnabled(False)
        self.buttons.insertWidget(0, self.b_regen)
        self.add_button("Cancel", accept=False)
        self.b_apply = self.add_button("Apply", "primary")
        self.b_apply.setEnabled(False)
        self._done.connect(self._finished)

    def start(self):
        self.ask.emit(list(self.tried))

    def _again(self):
        self.b_regen.setEnabled(False)
        self.b_apply.setEnabled(False)
        self.b_hear.setEnabled(False)
        self.lbl_new.setText("Asking the AI…")
        self.busy.show()
        self.lbl_details.setText("")
        self.lbl_why.setText("")
        self.ask.emit(list(self.tried))

    def _finished(self, proposal, error: str):
        self.busy.hide()
        self.b_regen.setEnabled(True)
        if error or not proposal:
            self.proposal = None
            self.lbl_new.setText("No suggestion")
            self.lbl_details.setText(error or "The AI didn't suggest a voice.")
            self.lbl_why.setText("")
            self.b_apply.setEnabled(False)
            self.b_hear.setEnabled(False)
            return
        self.proposal = proposal
        if proposal.get("preset"):
            self.tried.append(proposal["preset"])
        title, details = self.describe(proposal)
        self.lbl_new.setText(title)
        self.lbl_details.setText(details)
        self.lbl_why.setText(f"Why: {proposal['why']}" if proposal.get("why") else "")
        self.b_apply.setEnabled(True)
        self.b_hear.setEnabled(bool(proposal.get("preset")))
