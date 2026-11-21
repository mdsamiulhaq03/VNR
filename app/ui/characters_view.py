"""Cast page: every character of this game, as a master–detail editor.

Each character has a voice card (which voice, what it's like, who it suits) with
"Change voice…" (the grouped voice picker, app/ui/voice_picker.py) and a Role, which
steers suggestions and the ✨ "different voice" button. The list can be grouped by
voice type, or sorted by name or by lines.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import voices
from ..config import NARRATOR
from ..presets import CATEGORIES, CATEGORY, category_of
from . import theme
from .components import (Avatar, CollapsibleSection, ColorDot, ElidedLabel, button,
                         icon_button, label, section)
from .components import set_tone
from .presets_view import STATUS as VOICE_STATUS
from .presets_view import (ListRow, MasterDetail, combo, form_label, gender_toggle,
                           shrinkable)

CUSTOM = "custom"
GROUPS = [("voice", "Group by voice type"), ("colour", "Group by colour"),
          ("name", "Sort by name"), ("lines", "Sort by most lines")]


def _hue(hex_colour: str) -> float:
    from PySide6.QtGui import QColor
    c = QColor(hex_colour)
    h = c.hslHueF()
    return 2.0 if h < 0 or c.hslSaturationF() < 0.12 else h      # greys last

__all__ = ["Avatar", "CharactersView", "CharacterCard", "CUSTOM", "voice_value"]


SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.2, 1.3)
FILTERS = [("all", "All"), ("female", "Female"), ("male", "Male"),
           ("unassigned", "Unassigned"), ("main", "Main")]
MAIN_LINES = 20       # "Main characters": this many lines or more (like voice prep)


def matches_filter(key: str, name: str, rec: dict) -> bool:
    if key in ("female", "male"):
        return rec.get("gender") == key
    if key == "unassigned":          # nobody chose their voice or gender yet
        return rec.get("gender", "unknown") == "unknown" or not (
            rec.get("preset") or rec.get("voice_override"))
    if key == "main":
        return name != NARRATOR and int(rec.get("lines", 0)) >= MAIN_LINES
    return True


VOLUMES = (0.5, 0.7, 0.85, 1.0, 1.15, 1.3, 1.5)


def _day(ts: float) -> str:
    import time
    return time.strftime("%d %b %Y", time.localtime(float(ts))).lstrip("0")


def ring_meaning(rec: dict) -> str:
    """What the ring colour around an avatar means (its tooltip)."""
    if isinstance(rec.get("name_colour"), (list, tuple)):
        return "Ring: this character's name colour in the game"
    return {"female": "Ring: female voice", "male": "Ring: male voice"}.get(
        rec.get("gender", ""), "Ring: gender not set yet")


def voice_value(rec: dict) -> str:
    """Current voice choice for a character record."""
    if rec.get("voice_override"):
        return rec["voice_override"]
    if rec.get("preset"):
        return "preset:" + rec["preset"]
    return CUSTOM


def role_combo(current: str) -> QComboBox:
    c = shrinkable(QComboBox())
    c.addItem("Not set", "")
    for cat in CATEGORIES:
        c.addItem(f"— {cat['title']} —", None)
        c.model().item(c.count() - 1).setEnabled(False)
        for r in cat["best_for"]:
            c.addItem("   " + r[:1].upper() + r[1:], r)
    i = c.findData(current) if current else 0
    c.setCurrentIndex(max(0, i))
    return c


class CharacterCard(QWidget):
    """The editor for one character (right side of the Cast page)."""
    changed = Signal(str, dict)          # name, field changes
    voice_chosen = Signal(str, str)      # name, voice value (kept for older callers)
    pick_voice = Signal(str)             # name: open the voice picker
    role_changed = Signal(str, str)      # name, role
    gender_changed = Signal(str, str)    # name, gender
    reroll = Signal(str)
    preview = Signal(str)
    preview_moods = Signal(str)
    menu = Signal(str, object)           # name, global position
    retry = Signal(str)                  # name: try making the voice again

    def __init__(self, name: str, rec: dict, presets: dict[str, dict] | None = None):
        super().__init__()
        self.setObjectName("page")
        self.name = name
        self.presets = presets if isinstance(presets, dict) else {}   # (old callers: a list)
        self._loading = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(16)

        top = QHBoxLayout()
        top.setSpacing(16)
        self.avatar = Avatar(name, 64)
        top.addWidget(self.avatar, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(3)
        self.lbl_name = ElidedLabel("Narrator" if name == NARRATOR else name, "pageTitle")
        self.lbl_sub = label("", "muted", wrap=True)          # gender, lines, role
        self.lbl_seen = label("", "footnote", wrap=True)      # first / last seen
        self.lbl_alias = label("", "footnote", wrap=True)     # also called
        for w in (self.lbl_name, self.lbl_sub, self.lbl_seen, self.lbl_alias):
            info.addWidget(w)
        top.addLayout(info, 1)
        self.btn_moods = button("Moods", "audio-lines",
                                tip="Hear this character in every mood: normal, seductive, "
                                    "aroused, whisper, happy, sad, angry (the first time, the "
                                    "mood voices are made first)",
                                slot=lambda: self.preview_moods.emit(self.name))
        top.addWidget(self.btn_moods)
        b_more = icon_button("ellipsis", "Rename, merge or delete")
        b_more.clicked.connect(lambda: self.menu.emit(
            self.name, b_more.mapToGlobal(b_more.rect().bottomLeft())))
        top.addWidget(b_more)
        lay.addLayout(top)

        # Three folding sections: Voice (what they sound like), Sound (how they're played)
        # and Identity (who they are). The same controls as before, grouped.
        def form_box():
            box = QWidget()
            box.setObjectName("transparent")
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(12)
            f = QFormLayout()
            f.setHorizontalSpacing(16)
            f.setVerticalSpacing(10)
            return box, v, f

        voice_body, voice_v, f_voice = form_box()
        sound_body, sound_v, f_sound = form_box()
        id_body, id_v, f_id = form_box()

        # ---- the voice
        self.voice_box = QFrame()
        self.voice_box.setObjectName("card")
        vb = QHBoxLayout(self.voice_box)
        vb.setContentsMargins(16, 14, 14, 14)
        vb.setSpacing(10)
        txt = QVBoxLayout()
        txt.setSpacing(3)
        self.lbl_voice = QLabel("")
        self.lbl_voice.setObjectName("headline")
        self.lbl_kind = label("", "muted", wrap=True)
        self.lbl_tags = label("", "footnote", wrap=True)
        for w in (self.lbl_voice, self.lbl_kind, self.lbl_tags):
            txt.addWidget(w)
        # The voice's state, the same badge as on the Voices page (+ Retry when failed)
        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.voice_badge = label("", "pill")
        self.voice_badge.hide()
        srow.addWidget(self.voice_badge)
        self.b_retry = button("Retry", "refresh-cw", "ghost", tip="Try making this voice again",
                              slot=lambda: self.retry.emit(self.name))
        self.b_retry.hide()
        srow.addWidget(self.b_retry)
        srow.addStretch(1)
        txt.addLayout(srow)
        vb.addLayout(txt, 1)
        vb.addWidget(button("Preview", "play", tip="Hear this character's voice",
                            slot=lambda: self.preview.emit(self.name)), 0, Qt.AlignTop)
        vb.addWidget(icon_button("sparkles", "A different voice (from the role's group if "
                                 "a role is set)", lambda: self.reroll.emit(self.name)),
                     0, Qt.AlignTop)
        vb.addWidget(button("Change voice…", "audio-lines", "primary",
                            tip="All voices, grouped by kind and who they suit",
                            slot=lambda: self.pick_voice.emit(self.name)), 0, Qt.AlignTop)
        voice_v.addWidget(self.voice_box)
        self.cb_role = role_combo(rec.get("role", ""))
        self.cb_role.setMaximumWidth(420)
        self.cb_role.setToolTip("Who this character is: the voice picker suggests voices "
                                "that suit the role, and choosing one switches to a fitting "
                                "voice")
        self.cb_role.currentIndexChanged.connect(
            lambda _=0: (not self._loading) and self.cb_role.currentData() is not None and
            self.role_changed.emit(self.name, self.cb_role.currentData()))
        f_id.addRow(form_label("Role"), self.cb_role)
        g_lay, self.gbtn = gender_toggle(self, ("female", "male", "unknown"),
                                         lambda g: (not self._loading) and
                                         self.gender_changed.emit(self.name, g))
        f_id.addRow(form_label("Gender"), g_lay)
        self.cb_accent = combo(voices.ACCENTS, rec.get("accent", ""), ("Voice's own accent", ""))
        self.cb_accent.setMaximumWidth(420)
        self.cb_accent.currentIndexChanged.connect(
            lambda _=0: self._field("accent", self.cb_accent.currentData()))
        f_voice.addRow(form_label("Accent"), self.cb_accent)
        self.cb_age = combo(voices.ADULT_AGES, rec.get("age_override", ""),
                            ("Voice's own age", ""))
        self.cb_age.setMaximumWidth(420)
        self.cb_age.setToolTip("Make this character sound younger or older (VoiceStudio "
                               "makes the new voice on the next line, a few seconds once)")
        self.cb_age.currentIndexChanged.connect(
            lambda _=0: self._field("age_override", self.cb_age.currentData()))
        f_voice.addRow(form_label("Age"), self.cb_age)
        self.cb_effect = QComboBox()
        for text, val in (("None", ""), ("On the phone", "phone"), ("Over the radio", "radio")):
            self.cb_effect.addItem(text, val)
        self.cb_effect.setCurrentIndex(max(0, self.cb_effect.findData(rec.get("effect", ""))))
        self.cb_effect.setMaximumWidth(420)
        self.cb_effect.setToolTip("Every line of this character sounds like a call or a "
                                  "radio. A name tag like “(on the phone)” does this for one "
                                  "line only.")
        self.cb_effect.currentIndexChanged.connect(
            lambda _=0: self._field("effect", self.cb_effect.currentData()))
        f_sound.addRow(form_label("Effect"), self.cb_effect)
        # Per-character speed (playback) and pitch (a new voice is made).
        self.cb_speed = QComboBox()
        for v in SPEEDS:
            self.cb_speed.addItem("Normal" if v == 1.0 else f"{v:g}×", v)
        self.cb_speed.setMaximumWidth(420)
        self.cb_speed.setToolTip("How fast this character talks, on top of the speed on the "
                                 "Read page")
        self.cb_speed.currentIndexChanged.connect(
            lambda _=0: self._field("speed", self.cb_speed.currentData()))
        f_sound.addRow(form_label("Speed"), self.cb_speed)
        self.cb_pitch_ov = combo(voices.PITCHES, rec.get("pitch_override", ""),
                                 ("Voice's own pitch", ""))
        self.cb_pitch_ov.setMaximumWidth(420)
        self.cb_pitch_ov.setToolTip("Higher or lower than the voice's own pitch: VoiceStudio "
                                    "makes a new voice on the next line (a few seconds, once)")
        self.cb_pitch_ov.currentIndexChanged.connect(
            lambda _=0: self._field("pitch_override", self.cb_pitch_ov.currentData()))
        self.pitch_label = form_label("Pitch")
        f_voice.addRow(self.pitch_label, self.cb_pitch_ov)
        # Volume, mute and emotion, per character.
        self.cb_volume = QComboBox()
        for v in VOLUMES:
            self.cb_volume.addItem("Normal" if v == 1.0 else f"{int(v * 100)}%", v)
        self.cb_volume.setMaximumWidth(420)
        self.cb_volume.setToolTip("Louder or quieter than the other characters")
        self.cb_volume.currentIndexChanged.connect(
            lambda _=0: self._field("volume", self.cb_volume.currentData()))
        f_sound.addRow(form_label("Volume"), self.cb_volume)
        crow = QHBoxLayout()
        crow.setSpacing(8)
        self.bt_colour = button("Choose…", tip="This character's colour in the transcript, "
                                "History and the mini player", slot=self._pick_colour)
        self.bt_colour_reset = button("Automatic", kind="ghost", tip="Back to the game's name "
                                      "colour (or the gender colour)",
                                      slot=lambda: self._field("colour", ""))
        crow.addWidget(self.bt_colour)
        crow.addWidget(self.bt_colour_reset)
        crow.addStretch(1)
        f_id.addRow(form_label("Colour"), crow)
        self.cb_mute = QCheckBox("Mute: show this character's lines, don't read them")
        self.cb_mute.toggled.connect(lambda on: self._field("muted", on))
        f_sound.addRow(form_label("Mute"), self.cb_mute)
        self.cb_emotion = QCheckBox("Act out moods (angry, sad, whisper, excited…)")
        self.cb_emotion.setToolTip("Off: this character always uses the neutral voice")
        self.cb_emotion.toggled.connect(lambda on: self._field("emotion", on))
        self.emotion_note = label("Emotion is off in Settings", "footnote")
        self.emotion_note.hide()
        ecol = QVBoxLayout()
        ecol.setSpacing(2)
        ecol.addWidget(self.cb_emotion)
        ecol.addWidget(self.emotion_note)
        f_sound.addRow(form_label("Emotion"), ecol)
        voice_v.addLayout(f_voice)
        sound_v.addLayout(f_sound)
        id_v.addLayout(f_id)
        b_manage = button("Rename, merge or delete…", "pencil", "ghost",
                          tip="Rename this character, merge it into another one, or delete "
                              "it")
        b_manage.clicked.connect(lambda: self.menu.emit(
            self.name, b_manage.mapToGlobal(b_manage.rect().bottomLeft())))
        id_v.addWidget(b_manage, 0, Qt.AlignLeft)

        self.custom_row = QWidget()
        self.custom_row.setObjectName("transparent")
        cl = QVBoxLayout(self.custom_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)
        cl.addWidget(section("Custom voice"))
        cf = QFormLayout()
        cf.setHorizontalSpacing(16)
        cf.setVerticalSpacing(10)
        self.cb_pitch = combo(voices.PITCHES, rec.get("pitch", "moderate pitch"))
        self.cb_style = combo(["whisper"], rec.get("style", ""), ("Normal", ""))
        for cb, key, text in ((self.cb_pitch, "pitch", "Pitch"),
                              (self.cb_style, "style", "Style")):
            cb.setMaximumWidth(420)
            cb.currentIndexChanged.connect(lambda _=0, c=cb, k=key: self._field(k, c.currentData()))
            cf.addRow(form_label(text), cb)
        cl.addLayout(cf)
        voice_v.addWidget(self.custom_row)
        self.sections = {}
        for key, title, body in (("voice", "Voice", voice_body), ("sound", "Sound", sound_body),
                                 ("identity", "Identity", id_body)):
            sec = CollapsibleSection(title, body)
            self.sections[key] = sec
            lay.addWidget(sec)
        lay.addWidget(label("Changes apply from this character's next line.", "footnote"))
        lay.addStretch(1)
        self._loading = False
        self.update_rec(rec, {})

    def _pick_colour(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(theme.char_colour(self._rec)), self,
                                  f"{self.name}'s colour")
        if c.isValid():
            self._field("colour", c.name().upper())

    def set_voice_status(self, status: str | None):
        """'ready' / 'making' / 'failed' / '' (not made yet); None: not a made voice
        (Windows or your own VoiceStudio voice), no badge."""
        self.voice_badge.setVisible(status is not None)
        self.b_retry.setVisible(status == "failed")
        if status is None:
            return
        text, tone, tip = VOICE_STATUS.get(status, VOICE_STATUS[""])
        self.voice_badge.setText(text)
        self.voice_badge.setToolTip(tip)
        set_tone(self.voice_badge, tone)

    def set_emotion_master(self, on: bool):
        """Settings > Voice > Emotion: off disables the per-character switch."""
        self.cb_emotion.setEnabled(on)
        self.emotion_note.setVisible(not on)

    def _field(self, key: str, value):
        if not self._loading:
            self.changed.emit(self.name, {key: value})

    def set_sources(self, _sources, _current=""):
        """(Kept for older callers: voices are now chosen in the voice picker.)"""

    def update_rec(self, rec: dict, design: dict):
        self._loading = True
        g = rec.get("gender", "unknown")
        self.gbtn.get(g, self.gbtn["unknown"]).setChecked(True)
        ring = "" if self.name == NARRATOR else theme.char_colour(rec)
        self.avatar.set_name(self.name, 64, ring)
        self.avatar.setToolTip(ring_meaning(rec) if self.name != NARRATOR else "The narrator")
        j = self.cb_role.findData(rec.get("role", "")) if rec.get("role") else 0
        self.cb_role.setCurrentIndex(max(0, j))
        k = self.cb_speed.findData(float(rec.get("speed") or 1.0))
        self.cb_speed.setCurrentIndex(k if k >= 0 else self.cb_speed.findData(1.0))
        k = self.cb_volume.findData(float(rec.get("volume") or 1.0))
        self.cb_volume.setCurrentIndex(k if k >= 0 else self.cb_volume.findData(1.0))
        self.cb_mute.setChecked(bool(rec.get("muted")))
        self._rec = rec
        self.bt_colour_reset.setVisible(bool(rec.get("colour")))
        self.cb_emotion.setChecked(rec.get("emotion", True) is not False)
        for cb, key in ((self.cb_accent, "accent"), (self.cb_age, "age_override"),
                        (self.cb_pitch, "pitch"), (self.cb_style, "style"),
                        (self.cb_pitch_ov, "pitch_override")):
            j = cb.findData(rec.get(key, ""))
            if j >= 0:
                cb.setCurrentIndex(j)
        override = rec.get("voice_override", "")
        preset = self.presets.get(rec.get("preset") or "") if not override else None
        custom = not override and not preset
        self.custom_row.setVisible(custom)
        self.cb_pitch_ov.setVisible(not custom)        # custom voices set pitch below
        self.pitch_label.setVisible(not custom)
        self.cb_pitch_ov.setEnabled(not override)
        self.cb_accent.setEnabled(not override)
        self.cb_age.setEnabled(not override)
        self.btn_moods.setEnabled(not override)       # your own / Windows voice: no moods
        own = "" if rec.get("age_override") else (design or {}).get("age", "")
        self.cb_age.setItemText(0, f"Voice's own age ({own})" if own else "Voice's own age")
        self.cb_accent.setItemText(0, "Custom accent: none" if custom else "Voice's own accent")

        # voice card
        if override.startswith("sapi:"):
            self.lbl_voice.setText(override.split(":", 1)[1].replace("Microsoft ", "")
                                   .replace(" Desktop", ""))
            self.lbl_kind.setText("Windows voice (no emotions)")
            self.lbl_tags.setText("")
        elif override.startswith("vs:"):
            self.lbl_voice.setText("Your VoiceStudio voice")
            self.lbl_kind.setText("A voice from your own VoiceStudio library")
            self.lbl_tags.setText(override[3:])
        elif preset:
            cat = CATEGORY[category_of(preset)]
            self.lbl_voice.setText(preset.get("name", ""))
            self.lbl_kind.setText(f"{cat['title']}: {cat['kind'].lower()}. Best for "
                                  f"{', '.join(preset.get('best_for') or cat['best_for'])}."
                                  + (f"\n{preset['note']}" if preset.get("note") else ""))
            self.lbl_tags.setText(voices.instruct(design) if design else "")
        else:
            self.lbl_voice.setText("Custom voice")
            self.lbl_kind.setText("Made from the settings below")
            self.lbl_tags.setText(voices.instruct(design) if design else "")

        auto = (" (guessed)" if rec.get("gender_auto") and g != "unknown"
                and self.name != NARRATOR else "")
        gname = {"female": "female", "male": "male"}.get(g, "gender unknown")
        n = int(rec.get("lines", 0))
        role = rec.get("role", "")
        plural = "s" if n != 1 else ""
        self.lbl_sub.setText(f"{gname.capitalize()}{auto}  ·  {n:,} line{plural}"
                             + (f"  ·  {role}" if role else ""))
        first, last = rec.get("first_seen"), rec.get("last_seen")
        seen = []
        if first:
            seen.append("First seen " + _day(first))
        if last:
            seen.append(("last seen " if seen else "Last seen ") + _day(last))
        self.lbl_seen.setText(", ".join(seen))
        self.lbl_seen.setVisible(bool(seen))
        aliases = [a for a in rec.get("aliases", []) if a]
        self.lbl_alias.setText("Also called " + ", ".join(aliases) if aliases else "")
        self.lbl_alias.setVisible(bool(aliases))
        self._loading = False


class LazyCards:
    """The characters' editor cards, built the first time each one is shown (or asked
    for). Building every card up front took ~100 ms per character: seconds at startup
    and every time the voice list was refreshed."""

    def __init__(self, md: "MasterDetail"):
        self._md = md
        self._built: dict[str, CharacterCard] = {}
        self._names: dict[str, None] = {}          # every character (ordered)

    def register(self, name: str) -> None:
        self._names[name] = None

    def built(self, name: str) -> "CharacterCard | None":
        return self._built.get(name)

    def _store(self, name: str, card: "CharacterCard") -> None:
        self._built[name] = card

    def __contains__(self, name) -> bool:
        return name in self._names

    def __getitem__(self, name: str) -> "CharacterCard":
        if name not in self._names:
            raise KeyError(name)
        if name not in self._built:
            self._md.detail(name)                    # runs the factory, which stores it
        return self._built[name]

    def get(self, name: str, default=None):
        return self[name] if name in self._names else default

    def __iter__(self):
        return iter(self._names)

    def __len__(self) -> int:
        return len(self._names)

    def values(self):
        """The cards built so far (the rest get the current state when built)."""
        return list(self._built.values())

    def clear(self) -> None:
        self._built.clear()
        self._names.clear()


class CharactersView(QWidget):
    changed = Signal(str, dict)
    voice_chosen = Signal(str, str)
    pick_voice = Signal(str)
    role_changed = Signal(str, str)
    gender_changed = Signal(str, str)
    reroll = Signal(str)
    preview = Signal(str)
    preview_moods = Signal(str)
    reassign_all = Signal()
    refresh = Signal()
    menu = Signal(str, object)
    group_changed = Signal(str)
    merge_tagged = Signal()              # merge "X (thinking)" records into X
    retry = Signal(str)                  # name: make the voice again
    card_built = Signal(str)             # a card was built (lazily): give it its state

    def __init__(self, group: str = "voice"):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.md = MasterDetail("Search characters", (
            "users", "No character selected",
            "Characters appear when they first speak and are remembered for this game."))
        lay.addWidget(self.md)
        self.md.add_footer(self._legend())
        self.cards = LazyCards(self.md)
        self._latest: dict[str, dict] = {}
        self.sources: list[tuple[str, str | None]] = []
        self.presets: dict[str, dict] = {}
        self.group = group
        self._chars: dict[str, dict] = {}
        self._designs: dict[str, dict] = {}

    @staticmethod
    def _legend() -> QWidget:
        """What the avatar rings mean."""
        w = QWidget()
        w.setObjectName("transparent")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(4, 2, 4, 0)
        hl.setSpacing(6)
        for role, text in (("FEMALE", "Female"), ("MALE", "Male"), ("UNKNOWN", "Not set")):
            hl.addWidget(ColorDot(role, 8))
            hl.addWidget(label(text, "footnote"))
            hl.addSpacing(6)
        hl.addStretch(1)
        w.setToolTip("Avatar rings: the character's name colour in the game when known, "
                     "else their voice's gender")
        return w

    def install_toolbar(self, header):
        self.cb_group = QComboBox()
        for key, text in GROUPS:
            self.cb_group.addItem(text, key)
        self.cb_group.setCurrentIndex(max(0, self.cb_group.findData(self.group)))
        self.cb_group.currentIndexChanged.connect(self._group_chosen)
        self.b_merge_tags = button("Merge mood duplicates", "merge", "ghost",
                                   tip="Characters like “Zalton (thinking)” become Zalton, "
                                       "said in that mood",
                                   slot=self.merge_tagged.emit)
        self.b_merge_tags.hide()
        self._update_merge_button()
        from .components import SegmentedControl
        self.chips = SegmentedControl(FILTERS, "all")
        self.chips.setAccessibleName("Show characters")
        self.chips.changed.connect(self.set_filter)
        header.add(self.b_merge_tags, self.chips, self.cb_group, None,
                   button("Refresh voices", "refresh-cw", "ghost",
                          "Reload your VoiceStudio and Windows voices", slot=self.refresh.emit),
                   button("Re-assign voices", "sparkles", tip="Give every character a fresh "
                          "voice that suits their gender and role", slot=self.reassign_all.emit))

    filter_key = "all"

    def set_filter(self, key: str):
        """Filter chips: all / female / male / unassigned / main."""
        self.filter_key = key
        self.md.key_filter = None if key == "all" else             (lambda name: matches_filter(key, name, self._chars.get(name) or {}))
        self.md.refilter()

    def _update_merge_button(self):
        if not hasattr(self, "b_merge_tags"):
            return
        from ..emotion import split_speaker_tag
        n = sum(1 for k in self._chars if k != NARRATOR and split_speaker_tag(k)[0] != k)
        self.b_merge_tags.setText(f"Merge mood duplicates ({n})")
        self.b_merge_tags.setVisible(n > 0)

    def _group_chosen(self, _i):
        self.group = self.cb_group.currentData()
        self.group_changed.emit(self.group)
        self.load(self._chars, self._designs)

    def set_sources(self, presets: list[dict], vs_profiles: list[dict], sapi_voices: list[str]):
        """Voices that aren't presets (for the picker's "Other" section) and the presets
        (for the voice cards)."""
        self.presets = {p["id"]: p for p in presets}
        src: list[tuple[str, str | None]] = [("Custom voice (set age / pitch on the card)",
                                              CUSTOM)]
        mine = [p for p in vs_profiles if not str(p.get("name", "")).startswith("VNR - ")]
        if mine:
            src += [("My VoiceStudio voices", None)]
            src += [(p["name"], "vs:" + p["id"]) for p in mine]
        if sapi_voices:
            src += [("Windows voices", None)]
            src += [(v.split(":", 1)[1].replace("Microsoft ", "").replace(" Desktop", ""), v)
                    for v in sapi_voices]
        self.sources = src
        sig = repr(presets)                  # by value: presets are edited in place
        if self._chars and sig != getattr(self, "_presets_sig", None):
            self.load(self._chars, self._designs)   # groups and labels follow the presets
        self._presets_sig = sig

    def group_of(self, name: str, rec: dict) -> str:
        if name == NARRATOR:
            return "Narrator"
        ov = rec.get("voice_override", "")
        if ov:
            return "Your own and Windows voices"
        p = self.presets.get(rec.get("preset") or "")
        if not p:
            return "Custom voices"
        return CATEGORY[category_of(p)]["title"]

    def _row(self, name: str, rec: dict, design: dict) -> QWidget:
        av = Avatar(name, 30)
        av.set_name(name, 30, "" if name == NARRATOR else theme.char_colour(rec))
        ov = rec.get("voice_override", "")
        voice = ("Windows voice" if ov.startswith("sapi:") else "VoiceStudio voice"
                 if ov.startswith("vs:") else (design.get("label") if rec.get("preset")
                                               else "Custom voice") if design else "")
        if rec.get("role"):
            voice = f"{voice}  ·  {rec['role']}" if voice else rec["role"]
        av.setToolTip(ring_meaning(rec) if name != NARRATOR else "The narrator")
        n_lines = int(rec.get("lines", 0))
        row = ListRow("Narrator" if name == NARRATOR else name, voice or "",
                      f"{n_lines:,}", av)
        # Hear the voice without opening the card (shown on hover / keyboard focus).
        who = "the narrator" if name == NARRATOR else name
        b = icon_button("play", f"Hear {who}", lambda _=False, n=name: self.preview.emit(n),
                        size=14)
        row.trail.addWidget(b)
        row.hover_only(b)
        return row

    def load(self, chars: dict[str, dict], designs: dict[str, dict]):
        self._chars, self._designs = chars, designs
        self._presets_sig = repr(list(self.presets.values()))
        self._update_merge_button()
        keep = self.md.current()
        self.md.clear_all()
        self.cards.clear()
        self._latest.clear()
        names = list(chars)
        lines = lambda n: -int(chars[n].get("lines", 0))      # noqa: E731
        if self.group == "name":
            names.sort(key=lambda n: (n != NARRATOR, n.lower()))
        elif self.group == "lines":
            names.sort(key=lambda n: (n != NARRATOR, lines(n)))
        elif self.group == "colour":                 # like the game's own name colours
            names.sort(key=lambda n: (n != NARRATOR, _hue(theme.char_colour(chars[n])),
                                      lines(n)))
        else:
            order = ["Narrator"] + [c["title"] for c in CATEGORIES] + \
                ["Custom voices", "Your own and Windows voices"]
            names.sort(key=lambda n: (order.index(self.group_of(n, chars[n])), lines(n)))
        last = None
        for name in names:
            if self.group == "voice":
                gname = self.group_of(name, chars[name])
                if gname != last:
                    self.md.add_header(gname)
                    last = gname
            self._add(name, chars[name], designs.get(name, {}))
        if keep in self.cards:
            self.md.select(keep)
        elif names:                         # never an empty detail pane
            self.md.select(names[0])

    def _add(self, name, rec, design):
        self.cards.register(name)
        self.md.add(name, self._row(name, rec, design), lambda n=name: self._build(n),
                    f"{name} {rec.get('role', '')} {self.group_of(name, rec)}")

    def _build(self, name: str) -> "CharacterCard":
        rec = self._latest.pop(name, None) or self._chars.get(name, {})
        design = self._designs.get(name, {})
        card = CharacterCard(name, rec, self.presets)
        card.update_rec(rec, design)
        card.changed.connect(self.changed.emit)
        card.voice_chosen.connect(self.voice_chosen.emit)
        card.pick_voice.connect(self.pick_voice.emit)
        card.role_changed.connect(self.role_changed.emit)
        card.gender_changed.connect(self.gender_changed.emit)
        card.reroll.connect(self.reroll.emit)
        card.preview.connect(self.preview.emit)
        card.preview_moods.connect(self.preview_moods.emit)
        card.menu.connect(self.menu.emit)
        card.retry.connect(self.retry.emit)
        card.set_emotion_master(self.emotion_master)
        self.cards._store(name, card)
        self.card_built.emit(name)
        return card

    emotion_master = True          # Settings > Voice > Emotion

    def set_emotion_master(self, on: bool):
        self.emotion_master = on
        for card in self.cards.values():
            card.set_emotion_master(on)

    def ensure(self, name: str, rec: dict, design: dict):
        self._chars.setdefault(name, rec)
        self._designs[name] = design
        self._latest[name] = rec                     # what a card built later must show
        self._update_merge_button()
        if name in self.cards:
            card = self.cards.built(name)
            if card is not None:                     # not built yet: it'll be built fresh
                card.update_rec(rec, design)
            self.md.set_row(name, self._row(name, rec, design))
            return
        self._add(name, rec, design)

    def select(self, name: str):
        self.md.select(name)
