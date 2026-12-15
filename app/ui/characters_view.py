"""Cast page: every character of this game, as a master–detail editor.

Each character has a voice card (which voice, what it's like, who it suits) with
"Change voice…" (the grouped voice picker, app/ui/voice_picker.py) and a Role, which
steers suggestions and the ✨ "different voice" button. The list can be grouped by
voice type, or sorted by name or by lines.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from .. import profiles, voices
from ..config import NARRATOR
from ..presets import CATEGORIES, CATEGORY, category_of
from . import theme
from .components import (Avatar, CollapsibleSection, ElidedLabel, button, icon_button, label,
                         section)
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
FILTERS = [("all", "All"), ("main", "Main cast"), ("female", "Female"), ("male", "Male"),
           ("unassigned", "No gender"), ("attention", "Needs attention")]
CARD_MOODS = ["whisper", "happy", "sad", "angry", "seductive", "aroused"]
GENDER_GROUPS = ("male", "female", "unassigned")


def in_main(rec: dict) -> bool:
    """In the Main characters group: only when the user put them there (never automatic;
    the 20+-line voice prep is separate, see voices.in_main_cast)."""
    return rec.get("main_cast") is True


def gender_group(rec: dict) -> str:
    """Exactly one of male / female / unassigned (a guessed gender counts)."""
    g = rec.get("gender", "unknown")
    return g if g in ("male", "female") else "unassigned"


def matches_filter(key: str, name: str, rec: dict) -> bool:
    if key in GENDER_GROUPS:
        return gender_group(rec) == key
    if key == "main":
        return in_main(rec)
    if key == "attention":                 # (the view adds same-voice and failed voices)
        sg = rec.get("ai_suggest")
        return isinstance(sg, dict) and bool(sg.get("preset")) and \
            sg["preset"] != rec.get("preset")
    return True


def gender_mismatch(rec: dict, presets: dict[str, dict]) -> str:
    """The voice's gender when it differs from the character's set gender ('' when they
    agree, either is unknown, or the character's gender is only a guess)."""
    g = rec.get("gender", "unknown")
    if g not in ("female", "male") or rec.get("gender_auto") or rec.get("voice_override"):
        return ""
    p = presets.get(rec.get("preset") or "") or {}
    vg = p.get("gender", "")
    return vg if vg in ("female", "male") and vg != g else ""


PORTRAIT_BASE = None      # the settings folder (set by the main window): portraits live there


def portrait_file(rec: dict):
    """The character's portrait file, or None (no portrait: the initial is shown)."""
    if PORTRAIT_BASE is None or not rec.get("portrait"):
        return None
    from .. import portraits
    return portraits.path(PORTRAIT_BASE, rec["portrait"])


# The Filters popover: groups combine (AND), options within a group add up (OR).
FILTER_GROUPS = [
    ("status", "Voice", [("assigned", "Assigned"), ("unassigned", "Unassigned"),
                         ("ai", "AI cast"), ("manual", "Picked by you")]),
    ("gender", "Gender", [("female", "Female"), ("male", "Male"), ("unknown", "Not set")]),
    ("type", "Voice type", [("builtin", "Built-in"), ("custom", "Custom"),
                            ("ai_made", "AI-generated")]),
    ("heard", "Heard", [("heard", "Heard"), ("unheard", "Not heard yet")]),
    ("role", "Role", []),               # options: the roles this game's cast has
    ("story_role", "Story role", []),
]


def voice_source(rec: dict) -> str:
    """'ai' (AI cast), 'manual' (picked by the user) or '' (automatic)."""
    if rec.get("voice_override") or rec.get("preset_auto") is False:
        return "manual"
    if rec.get("ai_cast"):
        return "ai"
    return ""


def facets(name: str, rec: dict, presets: dict[str, dict]) -> dict[str, set]:
    """Which filter options a character has."""
    ov = rec.get("voice_override") or ""
    p = presets.get(rec.get("preset") or "") if not ov else None
    status = {"assigned" if (ov or p) else "unassigned"}
    src = voice_source(rec)
    if src:
        status.add(src)
    if ov:
        kind = {"custom"}
    elif p:
        kind = {"ai_made"} if p.get("ai_made") else (
            {"custom"} if str(p.get("id", "")).startswith("u-") else {"builtin"})
    else:
        kind = {"custom"}
    g = rec.get("gender")
    return {"status": status, "gender": {g if g in ("female", "male") else "unknown"},
            "type": kind,
            "heard": {"heard" if int(rec.get("lines", 0) or 0) > 0 else "unheard"},
            "role": {rec["role"]} if rec.get("role") else set(),
            "story_role": {profiles.value(rec, "story_role")}
            if profiles.value(rec, "story_role") else set()}


def char_matches(name: str, rec: dict, chosen: dict[str, set], presets: dict) -> bool:
    if not any(chosen.values()):
        return True
    have = facets(name, rec, presets)
    return all(not want or (have.get(g, set()) & want) for g, want in chosen.items())


def search_text(name: str, rec: dict, presets: dict[str, dict], group: str = "") -> str:
    """Everything a character is found by: name, other names, voice name, gender, roles
    and profile."""
    ov = rec.get("voice_override") or ""
    p = presets.get(rec.get("preset") or "") if not ov else None
    voice = ("windows voice" if ov.startswith("sapi:") else "voicestudio voice" if ov
             else (p.get("name", "") if p else "custom voice"))
    g = rec.get("gender") or "unknown"
    src = voice_source(rec)
    parts = ["narrator" if name == NARRATOR else name, *(rec.get("aliases") or []), voice,
             (p or {}).get("_own_name", ""), g, "unassigned" if g not in ("male", "female")
             else "", rec.get("role", ""), group,
             "ai cast" if src == "ai" else "picked by you" if src == "manual" else "",
             profiles.search_text(rec)]
    return " ".join(x for x in parts if x).lower()


def filter_counts(chars: dict[str, dict]) -> dict[str, int]:
    return {k: sum(1 for n, r in chars.items() if matches_filter(k, n, r))
            for k, _t in FILTERS}


VOLUMES = (0.5, 0.7, 0.85, 1.0, 1.15, 1.3, 1.5)


def _day(ts: float) -> str:
    import time
    return time.strftime("%d %b %Y", time.localtime(float(ts))).lstrip("0")


def ring_meaning(rec: dict) -> str:
    """What the ring colour around an avatar means (its tooltip)."""
    g = rec.get("gender", "")
    guessed = ("\nGender guessed from the name: right-click to move it" if
               rec.get("gender_auto", True) and g in ("female", "male") else "")
    if isinstance(rec.get("name_colour"), (list, tuple)):
        return "Ring: this character's name colour in the game" + guessed
    return {"female": "Ring: female voice", "male": "Ring: male voice"}.get(
        g, "Ring: gender not set yet") + guessed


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


class MoodTile(QPushButton):
    """A mood in the drawer's 3 × 2 grid: the mood, and under it whether its voice is
    made (green), being made (amber) or not yet. A click plays it."""

    def __init__(self, mood: str):
        super().__init__(mood)
        self.setObjectName("moodTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(44)
        self.mood = mood
        self.state = ""

    def set_state(self, state: str):
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, _e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hot = self.underMouse() or self.isDown()
        p.setPen(QPen(QColor(theme.ACCENT if self.hasFocus() else
                             theme.BORDER_HOVER if hot else theme.BORDER), 1))
        p.setBrush(QColor(theme.HOVER if hot else theme.ELEVATED))
        p.drawRoundedRect(r, 10, 10)
        f = QFont(theme.SANS)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(r.x(), r.y() + 5, r.width(), 18), Qt.AlignCenter, self.mood)
        text, role = {"ok": ("made", "OK_TEXT"), "warn": ("making…", "WARN_TEXT")}.get(
            self.state, ("not yet", "TEXT_2"))
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(QColor(theme.resolve(role)))
        p.drawText(QRectF(r.x(), r.y() + 22, r.width(), 15), Qt.AlignCenter, text)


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
    main_toggled = Signal(str)           # name: into / out of the Main characters group
    # name, action, payload: ("grab", None) from the game screen, ("bytes", png/jpg…),
    # ("file", path) a chosen / dropped file, ("clear", None). Portraits are optional.
    portrait = Signal(str, str, object)
    recast_ai = Signal(str)              # name: Recast with AI (a proposal first)
    preview_mood = Signal(str, str)      # name, mood
    edit_profile = Signal(str)           # name: open the profile editor
    use_suggestion = Signal(str)         # name: take the AI's suggested voice
    dismiss_suggestion = Signal(str)
    voice_from_profile = Signal(str)     # name: design a new voice from the profile

    def __init__(self, name: str, rec: dict, presets: dict[str, dict] | None = None):
        super().__init__()
        self.setObjectName("drawerCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.name = name
        self.presets = presets if isinstance(presets, dict) else {}   # (old callers: a list)
        self._loading = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 20)       # (a drawer beside the Cast grid)
        lay.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)
        self.avatar = Avatar(name, 56)
        self.avatar.setCursor(Qt.PointingHandCursor)
        self.avatar.mousePressEvent = lambda e: (
            self._portrait_menu() if e.button() == Qt.LeftButton else None)
        top.addWidget(self.avatar, 0, Qt.AlignVCenter)
        # Portrait (optional): drop a picture anywhere on the card, or Ctrl+V on the Cast
        # page (CharactersView pastes to the shown card).
        self.setAcceptDrops(True)
        info = QVBoxLayout()
        info.setSpacing(3)
        self.lbl_name = QLabel("Narrator" if name == NARRATOR else name)
        self.lbl_name.setObjectName("drawerName")
        self.lbl_name.setTextFormat(Qt.RichText)
        from .components import GenderMark
        self.gmark = GenderMark(rec.get("gender", "unknown"))
        self.gmark.setVisible(name != NARRATOR)
        nrow = QHBoxLayout()
        nrow.setSpacing(8)
        nrow.addWidget(self.gmark, 0, Qt.AlignVCenter)
        nrow.addWidget(self.lbl_name, 1)
        self.lbl_sub = label("", "soft", wrap=True)           # gender · age · main cast
        self.lbl_seen = label("", "footnote", wrap=True)      # first / last seen
        self.lbl_alias = label("", "footnote", wrap=True)     # also called
        info.addStretch(1)
        info.addLayout(nrow)
        for w in (self.lbl_sub, self.lbl_alias):
            info.addWidget(w)
        info.addStretch(1)
        top.addLayout(info, 1)
        lay.addLayout(top)
        acts = top                                    # ★ and ⋯ at the right of the name
        self.btn_moods = button("Moods", "audio-lines",
                                tip="Hear this character in every mood: normal, seductive, "
                                    "aroused, whisper, happy, sad, angry (the first time, the "
                                    "mood voices are made first)",
                                slot=lambda: self.preview_moods.emit(self.name))
        self.btn_moods.setObjectName("link")       # (beside the MOODS heading)
        self.btn_moods.setText("Hear all")
        from PySide6.QtGui import QIcon as _QIcon
        self.btn_moods.setIcon(_QIcon())
        self.btn_main = button("", "star", "icon", checkable=True,
                               slot=lambda: self.main_toggled.emit(self.name))
        self.btn_main.setObjectName("softToggle")
        self.btn_main.setFixedSize(32, 32)
        top.addWidget(self.btn_main, 0, Qt.AlignVCenter)
        b_more = icon_button("ellipsis", "Move, rename, merge or delete")
        b_more.clicked.connect(lambda: self.menu.emit(
            self.name, b_more.mapToGlobal(b_more.rect().bottomLeft())))
        top.addWidget(b_more, 0, Qt.AlignVCenter)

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
        self.voice_box.setObjectName("voiceRow")
        col = QVBoxLayout(self.voice_box)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(9)
        vb = QHBoxLayout()
        vb.setSpacing(10)
        b_play = icon_button("play", "Hear this character's voice",
                             lambda: self.preview.emit(self.name), size=14)
        b_play.setObjectName("roundLight")
        b_play.setIcon(theme.icon("play", "BG", 14))
        b_play.setFixedSize(40, 40)
        vb.addWidget(b_play, 0, Qt.AlignVCenter)
        txt = QVBoxLayout()
        txt.setSpacing(1)
        self.lbl_voice = QLabel("")
        self.lbl_voice.setObjectName("voiceName")
        self.lbl_voice.setWordWrap(True)
        self.lbl_kind = label("", "muted", wrap=True)
        self.lbl_kind.hide()                          # (its tooltip: the voice's kind)
        self.lbl_tags = label("", "footnote", wrap=True)
        self.lbl_tags.setObjectName("voiceTags")
        for w in (self.lbl_voice, self.lbl_kind, self.lbl_tags):
            txt.addWidget(w)
        vb.addLayout(txt, 1)
        b_change = button("Change", "", tip="All voices, grouped by kind and who they suit",
                          slot=lambda: self.pick_voice.emit(self.name))
        b_change.setObjectName("small")
        vb.addWidget(b_change, 0, Qt.AlignVCenter)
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
        self.lbl_source = label("", "pill")
        self.lbl_source.hide()
        srow.addWidget(self.lbl_source)
        self.lbl_ai_why = ElidedLabel("", "footnote")
        srow.addWidget(self.lbl_ai_why, 1)
        col.addLayout(vb)
        col.addLayout(srow)
        voice_v.addWidget(self.voice_box)
        more_body, more_v, _ = form_box()        # folded: accent, age, pitch, AI…
        more_v.addWidget(button("A different voice", "sparkles", "ghost",
                                tip="A different voice (from the role's group if a role "
                                    "is set)", slot=lambda: self.reroll.emit(self.name)),
                         0, Qt.AlignLeft)
        # Asking the AI about this character only (who chose the voice: on the voice card).
        arow = QHBoxLayout()
        arow.setSpacing(8)
        self.b_recast = button("Recast with AI", "wand-sparkles", "ghost",
                               tip="The AI reads this character's lines and profile and "
                                   "suggests a voice (or a new one). Only this character; "
                                   "nothing changes until you apply it.",
                               slot=lambda: self.recast_ai.emit(self.name))
        arow.addWidget(self.b_recast, 0, Qt.AlignTop)
        more_v.addLayout(arow)
        # Moods: a 3 × 2 grid, coloured by state (made ✓ / being made … / not yet).
        from PySide6.QtWidgets import QGridLayout
        mgrid = QGridLayout()
        mgrid.setContentsMargins(0, 0, 0, 0)
        mgrid.setSpacing(6)
        self.mood_chips = {}
        for i, m in enumerate(CARD_MOODS):
            c = MoodTile(m)
            c.setCursor(Qt.PointingHandCursor)
            c.setToolTip(f"Hear {name} {m}")
            c.clicked.connect(lambda _=False, mm=m: self.preview_mood.emit(self.name, mm))
            self.mood_chips[m] = c
            mgrid.addWidget(c, i // 3, i % 3)
        mbox = QWidget()
        mbox.setObjectName("transparent")
        mbox.setLayout(mgrid)
        mhead = QHBoxLayout()
        mhead.addWidget(label("MOODS", "overline"))
        mhead.addStretch(1)
        mhead.addWidget(self.btn_moods)
        voice_v.addLayout(mhead)
        voice_v.addWidget(mbox)
        self.lbl_last = label("", "footnote", wrap=True)     # their last line (bottom)
        self.lbl_last.hide()
        # An AI suggestion for a character already heard (never applied by itself).
        self.suggest_box = QFrame()
        self.suggest_box.setObjectName("suggestCard")
        sb = QHBoxLayout(self.suggest_box)
        sb.setContentsMargins(12, 10, 10, 10)
        sb.setSpacing(10)
        from .components import IconLabel as _IconLabel
        sb.addWidget(_IconLabel("sparkles", "ACCENT_TEXT", 16), 0, Qt.AlignVCenter)
        self.lbl_suggest = label("", "noteText", wrap=True)
        sb.addWidget(self.lbl_suggest, 1)
        b_use = button("Use", "", "primary", tip="Switch to the suggested voice",
                       slot=lambda: self.use_suggestion.emit(self.name))
        b_use.setProperty("small", True)
        sb.addWidget(b_use, 0, Qt.AlignVCenter)
        sb.addWidget(icon_button("x", "Dismiss the suggestion",
                                 lambda: self.dismiss_suggestion.emit(self.name), size=14),
                     0, Qt.AlignVCenter)
        self.suggest_box.hide()
        voice_v.addWidget(self.suggest_box)
        # Two important characters with the same voice: say so, offer another voice.
        self.clash_box = QFrame()
        self.clash_box.setObjectName("warnCard")
        cb = QHBoxLayout(self.clash_box)
        cb.setContentsMargins(12, 10, 10, 10)
        cb.setSpacing(10)
        from .components import IconLabel
        cb.addWidget(IconLabel("triangle-alert", "WARN_TEXT", 15), 0, Qt.AlignVCenter)
        self.lbl_clash = label("", "noteText", wrap=True)
        self.lbl_clash.setTextFormat(Qt.RichText)
        cb.addWidget(self.lbl_clash, 1)
        b_diff = button("Different voice", "", tip="Pick another voice that suits this "
                        "character", slot=lambda: self.reroll.emit(self.name))
        b_diff.setObjectName("small")
        cb.addWidget(b_diff, 0, Qt.AlignVCenter)
        self.clash_box.hide()
        voice_v.addWidget(self.clash_box)
        # The voice's gender doesn't match the character's (set, not guessed).
        self.gender_box = QFrame()
        self.gender_box.setObjectName("warnCard")
        gb = QHBoxLayout(self.gender_box)
        gb.setContentsMargins(12, 10, 10, 10)
        gb.setSpacing(10)
        gb.addWidget(IconLabel("triangle-alert", "WARN_TEXT", 15), 0, Qt.AlignVCenter)
        self.lbl_gender_warn = label("", "noteText", wrap=True)
        gb.addWidget(self.lbl_gender_warn, 1)
        b_cv = button("Change voice", "", tip="All voices, grouped by kind and who they suit",
                      slot=lambda: self.pick_voice.emit(self.name))
        b_cv.setObjectName("small")
        gb.addWidget(b_cv, 0, Qt.AlignVCenter)
        self.gender_box.hide()
        voice_v.addWidget(self.gender_box)
        # Volume (a slider over the same steps as Sound › Volume) and Read aloud (the
        # opposite of Mute), in view as on the board.
        vrow = QHBoxLayout()
        vrow.setSpacing(10)
        from .components import IconLabel as _Ic2
        vrow.addWidget(_Ic2("volume-1", "TEXT_SOFT", 15))
        from PySide6.QtWidgets import QSlider
        self.sl_volume = QSlider(Qt.Horizontal, minimum=0, maximum=len(VOLUMES) - 1)
        self.sl_volume.setPageStep(1)
        self.sl_volume.setAccessibleName(f"{name}'s volume")
        self.sl_volume.setToolTip("Louder or quieter than the other characters")
        self.sl_volume.valueChanged.connect(
            lambda i: (not self._loading) and self.cb_volume.setCurrentIndex(i))
        vrow.addWidget(self.sl_volume, 1)
        self.lbl_volume = label("100%", "pillMono")
        self.lbl_volume.setFixedWidth(38)
        vrow.addWidget(self.lbl_volume)
        vrow.addWidget(label("Read aloud", "soft"))
        self.cb_aloud = QCheckBox()
        self.cb_aloud.setAccessibleName(f"Read {name}'s lines aloud")
        self.cb_aloud.setToolTip("Off: their lines are shown, not read aloud (mute)")
        self.cb_aloud.toggled.connect(
            lambda on: (not self._loading) and self.cb_mute.setChecked(not on))
        vrow.addWidget(self.cb_aloud)
        voice_v.addLayout(vrow)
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
        self.cb_effect.hide()
        # Per-character speed (playback) and pitch (a new voice is made).
        self.cb_speed = QComboBox()
        for v in SPEEDS:
            self.cb_speed.addItem("Normal" if v == 1.0 else f"{v:g}×", v)
        self.cb_speed.setMaximumWidth(420)
        self.cb_speed.setToolTip("How fast this character talks, on top of the speed on the "
                                 "Read page")
        self.cb_speed.currentIndexChanged.connect(
            lambda _=0: self._field("speed", self.cb_speed.currentData()))
        self.cb_speed.hide()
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
        self.cb_volume.hide()
        self.sound_vals = {}
        # Speed / Volume / Effect: a dropdown-looking value (chevron, border) in the same
        # form as Mute and Emotion, so labels line up and the values read as changeable.
        for title, cb in (("Speed", self.cb_speed), ("Volume", self.cb_volume),
                          ("Effect", self.cb_effect)):
            val = QPushButton("")
            val.setObjectName("valueLink")
            val.setCursor(Qt.PointingHandCursor)
            val.setIcon(theme.icon("chevron-down", "TEXT_2", 12))
            val.setLayoutDirection(Qt.RightToLeft)          # the chevron after the value
            val.setMinimumWidth(140)
            val.setToolTip(cb.toolTip() + "\nClick to change")
            val.setAccessibleName(title)
            val.clicked.connect(lambda _=False, c=cb, b=val: self._value_menu(c, b))
            f_sound.addRow(form_label(title), val)
            sound_v.addWidget(cb)
            self.sound_vals[title] = val
            cb.currentIndexChanged.connect(lambda _=0, t=title: self._show_value(t))
        self.cb_volume.currentIndexChanged.connect(self._volume_shown)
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
        self.cb_mute = QCheckBox("Show lines, don't read them")
        self.cb_mute.setToolTip("Mute: this character's lines are shown, not read aloud")
        self.cb_mute.toggled.connect(lambda on: self._field("muted", on))
        f_sound.addRow(form_label("Mute"), self.cb_mute)
        self.cb_emotion = QCheckBox("Act out moods")
        self.cb_emotion.setToolTip("Angry, sad, whisper, excited… Off: this character always "
                                   "uses the neutral voice")
        self.cb_emotion.toggled.connect(lambda on: self._field("emotion", on))
        self.emotion_note = label("Emotion is off in Settings", "footnote")
        self.emotion_note.hide()
        ecol = QVBoxLayout()
        ecol.setSpacing(2)
        ecol.addWidget(self.cb_emotion)
        ecol.addWidget(self.emotion_note)
        f_sound.addRow(form_label("Emotion"), ecol)
        more_v.addLayout(f_voice)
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
        more_v.addWidget(self.custom_row)
        self.voice_more = CollapsibleSection("More", more_body, open_=False, row=True)
        self.voice_more.set_summary("Accent, age, pitch, a different voice, Recast with AI")
        self._rows_box = QWidget()
        self._rows_box.setObjectName("sectionRows")
        self._rows_box.setAttribute(Qt.WA_StyledBackground, True)
        self._rows = QVBoxLayout(self._rows_box)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self._rows.addWidget(self.voice_more)
        # Profile (who they are, for AI casting and you): part of Identity.
        id_v.addWidget(section("Profile"))
        self.lbl_profile = label("", "muted", wrap=True)
        self.lbl_profile.setTextFormat(Qt.RichText)
        id_v.addWidget(self.lbl_profile)
        prow = QHBoxLayout()
        prow.setSpacing(6)
        prow.addWidget(button("Edit profile…", "user", "ghost",
                              tip="Personality, description, role, speaking style, voice "
                                  "direction and notes for AI casting",
                              slot=lambda: self.edit_profile.emit(self.name)))
        self.b_from_profile = button(
            "Make a voice from this profile", "wand-sparkles", "ghost",
            tip="Design a new voice for this character from the profile (accent and pitch "
                "as written; age, pitch and style from the personality and speaking style), "
                "reading their own lines. You see it before it's used.",
            slot=lambda: self.voice_from_profile.emit(self.name))
        prow.addWidget(self.b_from_profile)
        prow.addStretch(1)
        id_v.addLayout(prow)
        self.sections = {}
        for key, title, body in (("voice", "Voice", voice_body), ("sound", "Sound", sound_body),
                                 ("identity", "Identity", id_body)):
            sec = CollapsibleSection(title, body, open_=key == "voice", row=key != "voice")
            self.sections[key] = sec
            if key == "voice":
                sec.head.hide()                       # (always open: the drawer's body)
                lay.addWidget(sec)
                voice_v.addWidget(self._rows_box)
            else:
                self._rows.addWidget(sec)
        id_v.insertWidget(0, self.lbl_seen)
        lay.addStretch(1)
        lay.addWidget(self.lbl_last)
        self._loading = False
        self.update_rec(rec, {})

    def set_clash(self, others: list[str], lines: dict[str, int] | None = None):
        """others: important characters with the same voice ([] hides the warning)."""
        self.clash_box.setVisible(bool(others))
        if not others:
            return
        import html
        lines = lines or {}

        def who(n):
            k = lines.get(n, 0)
            return f"<b>{html.escape(n)}</b> ({k:,} line{'s' if k != 1 else ''})"
        shown = ", ".join(who(n) for n in others[:3]) + (
            f" and {len(others) - 3} more" if len(others) > 3 else "")
        self.lbl_clash.setText(f"Same voice as {shown}")

    # ---- portrait (optional) ----
    def _portrait_menu(self):
        from PySide6.QtWidgets import QMenu
        has = self.avatar.has_image()
        m = QMenu(self)
        m.addAction(theme.icon("crosshair", "TEXT_2", active="ON_ACCENT"),
                    "Grab from the game screen…",
                    lambda: self.portrait.emit(self.name, "grab", None))
        m.addAction(theme.icon("clipboard-paste", "TEXT_2", active="ON_ACCENT"),
                    "Paste picture\tCtrl+V", self.paste_portrait)
        m.addAction(theme.icon("folder-open", "TEXT_2", active="ON_ACCENT"),
                    "Choose a file…", self._choose_portrait)
        if has:
            m.addSeparator()
            m.addAction(theme.icon("eraser", "TEXT_2", active="ON_ACCENT"),
                        "Remove portrait (back to the initial)",
                        lambda: self.portrait.emit(self.name, "clear", None))
        m.exec(self.avatar.mapToGlobal(self.avatar.rect().bottomLeft()))

    def _choose_portrait(self):
        from PySide6.QtWidgets import QFileDialog
        f, _ = QFileDialog.getOpenFileName(
            self, f"Portrait for {self.name}", "",
            "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if f:
            self.portrait.emit(self.name, "file", f)

    @staticmethod
    def _image_bytes(img) -> bytes:
        """A QImage as PNG bytes."""
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        buf.close()
        return bytes(ba.data())

    def _from_mime(self, md) -> tuple[str, object] | None:
        """("file", path) or ("bytes", png) from dropped / pasted data, else None."""
        from .. import portraits
        if md.hasUrls():
            for u in md.urls():
                f = u.toLocalFile()
                if f and portraits.is_image_file(f):
                    return "file", f
        if md.hasImage():
            img = md.imageData()
            if img is not None and not img.isNull():
                return "bytes", self._image_bytes(img)
        return None

    def paste_portrait(self):
        from PySide6.QtGui import QGuiApplication
        got = self._from_mime(QGuiApplication.clipboard().mimeData())
        if got:
            self.portrait.emit(self.name, *got)
        else:
            self.portrait.emit(self.name, "none", None)       # "no picture to paste"

    def dragEnterEvent(self, e):
        md = e.mimeData()
        from .. import portraits
        if md.hasImage() or any(portraits.is_image_file(u.toLocalFile())
                                for u in md.urls() if u.isLocalFile()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        got = self._from_mime(e.mimeData())
        if got:
            e.acceptProposedAction()
            self.portrait.emit(self.name, *got)

    def _pick_colour(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(theme.char_colour(self._rec)), self,
                                  f"{self.name}'s colour")
        if c.isValid():
            self._field("colour", c.name().upper())

    def set_mood_states(self, ready: dict):
        """ready: {mood: True when its voice is made, "making" while it's made}."""
        for m, c in self.mood_chips.items():
            st = ready.get(m)
            state = "ok" if st is True else "warn" if st == "making" else ""
            if isinstance(c, MoodTile):
                c.set_state(state)
            else:
                c.setText(f"{m} ✓" if state == "ok" else f"{m}…" if state == "warn" else m)
            c.setToolTip(f"Hear {self.name} {m}" + (" (clip ready)" if state == "ok" else
                         " (being made now)" if state == "warn" else
                         " (made the first time it's needed)"))
            if c.property("state") != state:
                c.setProperty("state", state)
                c.style().unpolish(c)
                c.style().polish(c)

    def _value_menu(self, cb, anchor):
        """Speed / Volume / Effect: the options in a small menu."""
        from PySide6.QtGui import QActionGroup
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        grp = QActionGroup(m)
        for i in range(cb.count()):
            a = m.addAction(cb.itemText(i))
            a.setCheckable(True)
            a.setChecked(i == cb.currentIndex())
            a.triggered.connect(lambda _=False, i=i: cb.setCurrentIndex(i))
            grp.addAction(a)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _show_value(self, title: str):
        b = getattr(self, "sound_vals", {}).get(title)
        if b is None:
            return
        if title == "Speed":
            b.setText(f"{float(self.cb_speed.currentData() or 1.0):.2f}×")
        elif title == "Volume":
            b.setText(f"{int(round(float(self.cb_volume.currentData() or 1.0) * 100))}%")
        else:
            b.setText((self.cb_effect.currentText() or "None").lower())

    def _volume_shown(self, i: int):
        if not hasattr(self, "lbl_volume"):
            return
        self.lbl_volume.setText(f"{int(round(float(self.cb_volume.currentData() or 1) * 100))}%")
        self.sl_volume.blockSignals(True)
        self.sl_volume.setValue(i)
        self.sl_volume.blockSignals(False)

    def set_last_line(self, text: str):
        self.lbl_last.setText(f"Last line: “{text}”" if text else "")
        self.lbl_last.setVisible(bool(text))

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

    def set_ai_busy(self, on: bool):
        self.b_recast.setEnabled(not on)
        self.b_recast.setText("Asking the AI…" if on else "Recast with AI")

    def _show_ai(self, rec: dict):
        src = voice_source(rec)
        self.lbl_source.setText({"ai": "AI cast", "manual": "Picked by you"}.get(src, ""))
        set_tone(self.lbl_source, "accent" if src == "ai" else "")
        self.lbl_source.setToolTip({"ai": "The AI chose this voice. AI casting may change "
                                          "it while the character hasn't been heard yet.",
                                    "manual": "You chose this voice: AI casting never "
                                              "changes it by itself."}.get(src, ""))
        self.lbl_source.setVisible(bool(src))
        why = rec.get("ai_why") if src == "ai" else ""
        self.lbl_ai_why.setText(f"“{why}”" if why else "")
        sug = rec.get("ai_suggest") or {}
        p = self.presets.get(sug.get("preset") or "") if isinstance(sug, dict) else None
        if p and sug.get("preset") != rec.get("preset"):
            self.lbl_suggest.setText(f"AI suggests <b>{p.get('name', '')}</b>"
                                     + (f": {sug['why']}" if sug.get("why") else ""))
            self.lbl_suggest.setTextFormat(Qt.RichText)
            self.suggest_box.show()
        else:
            self.suggest_box.hide()
        prof = profiles.get(rec)
        if prof:
            rows = []
            for k, f in prof.items():
                mark = " <span style='color:%s'>· AI</span>" % theme.ACCENT \
                    if f["source"] == "ai" else ""
                v = f["value"].replace("&", "&amp;").replace("<", "&lt;")
                rows.append(f"<b>{profiles.LABELS[k]}</b>: {v}{mark}")
            self.lbl_profile.setText("<br>".join(rows))
        else:
            self.lbl_profile.setText("No profile yet. Add one so AI casting knows who "
                                     "this character is.")

    def _field(self, key: str, value):
        if not self._loading:
            self.changed.emit(self.name, {key: value})

    def set_sources(self, _sources, _current=""):
        """(Kept for older callers: voices are now chosen in the voice picker.)"""

    def update_rec(self, rec: dict, design: dict):
        self._loading = True
        g = rec.get("gender", "unknown")
        self.gbtn.get(g, self.gbtn["unknown"]).setChecked(True)
        on = in_main(rec)
        self.btn_main.setChecked(on)
        self.btn_main.setAccessibleName("In Main" if on else "Add to Main")
        self.btn_main.setIcon(theme.icon("star", "ACCENT" if on else "TEXT_2", 16))
        self.btn_main.setToolTip("In your Main characters (click to take out)" if on else
                                 "Add to your Main characters (their voice is made ahead)")
        ring = "" if self.name == NARRATOR else theme.char_colour(rec)
        self.avatar.set_name(self.name, 52, ring)
        self.avatar.set_image(portrait_file(rec))
        self.avatar.setToolTip((ring_meaning(rec) if self.name != NARRATOR else "The narrator")
                               + "\nPortrait (optional): click, drop a picture on this card, "
                                 "or press Ctrl+V")
        j = self.cb_role.findData(rec.get("role", "")) if rec.get("role") else 0
        self.cb_role.setCurrentIndex(max(0, j))
        k = self.cb_speed.findData(float(rec.get("speed") or 1.0))
        self.cb_speed.setCurrentIndex(k if k >= 0 else self.cb_speed.findData(1.0))
        k = self.cb_volume.findData(float(rec.get("volume") or 1.0))
        self.cb_volume.setCurrentIndex(k if k >= 0 else self.cb_volume.findData(1.0))
        self.sl_volume.setValue(self.cb_volume.currentIndex())
        self.lbl_volume.setText(f"{int(round(float(self.cb_volume.currentData() or 1) * 100))}%")
        self.cb_mute.setChecked(bool(rec.get("muted")))
        self.cb_aloud.setChecked(not rec.get("muted"))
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

        self.voice_box.setToolTip(self.lbl_kind.text())
        vg = gender_mismatch(rec, self.presets)
        self.gender_box.setVisible(bool(vg))
        if vg:
            self.lbl_gender_warn.setText(f"The voice is {vg}; this character is set as "
                                         f"{g}.")
        auto = (" (guessed)" if rec.get("gender_auto") and g != "unknown"
                and self.name != NARRATOR else "")
        gname = {"female": "Female", "male": "Male"}.get(g, "Gender not set")
        n = int(rec.get("lines", 0))
        role = rec.get("role", "")
        plural = "s" if n != 1 else ""
        age = (rec.get("age_override") or (design or {}).get("age", "")).replace("-", " ")
        parts = [gname + auto] + ([age] if age else []) + ([role] if role else []) + \
            (["Main cast"] if on else [])
        self.lbl_sub.setText(" · ".join(parts))
        self.gmark.set_gender(g)
        eff = (self.cb_effect.currentText() or "None").lower()
        spd = float(self.cb_speed.currentData() or 1.0)
        self.sections["sound"].set_summary(
            f"Act out moods {'on' if self.cb_emotion.isChecked() else 'off'} · effect {eff} · "
            f"speed {'normal' if spd == 1.0 else f'{spd:g}×'}")
        id_bits = [x for x in (role[:1].upper() + role[1:] if role else "Role not set",
                               gname.lower(), "own colour" if rec.get("colour") else "",
                               "profile" if profiles.get(rec) else "no profile yet",
                               ("first seen " + _day(rec["first_seen"]))
                               if rec.get("first_seen") else "") if x]
        self.sections["identity"].set_summary(", ".join(id_bits))
        self.lbl_sub.setToolTip(f"{n:,} line{plural}")
        shown = "Narrator" if self.name == NARRATOR else self.name
        from html import escape
        self.lbl_name.setText(escape(shown))
        for t in ("Speed", "Volume", "Effect"):
            self._show_value(t)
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
        self._show_ai(rec)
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


TILE = (176, 226)                  # Cast grid tile (w, h): the canvas "Portrait grid"
PIC_H = 150                        # the portrait inside the tile
STATUS_CHIP = {"ready": ("Ready", "OK"), "making": ("Making voice", "WARN"),
               "failed": ("Failed · retry", "DANGER"), "": ("Not made yet", "TEXT_2")}
_TEXT_ROLE = {"OK": "OK_TEXT", "WARN": "WARN_TEXT", "DANGER": "DANGER_TEXT"}


from .components import paint_gender_mark  # noqa: E402  (the tiles' gender marks)


class PortraitTile(QWidget):
    """A character in the Cast grid (the canvas tile): their portrait (or initials on
    their colour) with marks top left (main, AI, same voice as someone, a suggestion),
    the gender as a shape top right, the voice's state bottom left and ▶ bottom right;
    under it the name with the line count, the voice and why, and a bar of the six
    mood voices (made / being made / not yet)."""

    def __init__(self, name: str, rec: dict, subtitle: str, lines: int,
                 marks: list[tuple], play):
        super().__init__()
        self.setObjectName("transparent")
        self.setFixedSize(*TILE)
        self.setAttribute(Qt.WA_Hover)
        self.name = name
        self.shown = "Narrator" if name == NARRATOR else name
        self.colour = "" if name == NARRATOR else theme.char_colour(rec)
        self.gender = "" if name == NARRATOR else rec.get("gender", "unknown")
        self.subtitle, self.lines = subtitle, lines
        self.marks = marks                     # (icon, role, tooltip[, text])
        self.status: str | None = None
        self.moods: list = []                  # True / "making" / False per mood
        from PySide6.QtGui import QPixmap
        img = portrait_file(rec)
        pm = QPixmap(str(img)) if img else QPixmap()
        self.pm = None if pm.isNull() else pm
        self.setToolTip(f"{self.shown}: {subtitle}" if subtitle else self.shown)
        self.setAccessibleName(self.shown)
        self.b_play = icon_button("play", f"Hear {'the narrator' if name == NARRATOR else name}",
                                  play, size=12)
        self.b_play.setParent(self)
        self.b_play.setObjectName("tilePlay")
        self.b_play.setIcon(theme.icon("play", "BG", 12))
        self.b_play.setFixedSize(30, 30)
        self.b_play.hide()
        self.trail = QHBoxLayout()             # (ListRow's API: unused in the grid)

    def set_status(self, status: str | None):
        if status != self.status:
            self.status = status
            self.update()

    def set_moods(self, states: list):
        if list(states) != self.moods:
            self.moods = list(states)
            made = sum(1 for s in self.moods if s is True)
            self.setToolTip(self.toolTip().split("\n")[0] +
                            f"\n{made} of {len(self.moods)} moods made" if self.moods else
                            self.toolTip())
            self.update()

    def resizeEvent(self, e):
        self.b_play.move(self.width() - 7 - 8 - 30, 7 + PIC_H - 8 - 30)
        super().resizeEvent(e)

    def _pic_h(self) -> int:
        return PIC_H

    def _sync_play(self):
        self.b_play.setVisible(self.underMouse() or bool(self.property("selected"))
                               or self.b_play.hasFocus())

    def enterEvent(self, e):
        self.b_play.show()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._sync_play()
        super().leaveEvent(e)

    def changeEvent(self, e):
        super().changeEvent(e)

    def event(self, e):
        if e.type() == e.Type.DynamicPropertyChange:
            self._sync_play()
        return super().event(e)

    def paintEvent(self, _e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QLinearGradient, QPainter, QPainterPath, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        card = QPainterPath()
        card.addRoundedRect(r, 14, 14)
        p.fillPath(card, QColor(theme.CARD))
        pic = QRectF(r.x() + 6, r.y() + 6, r.width() - 12, PIC_H)
        clip = QPainterPath()
        clip.addRoundedRect(pic, 11, 11)
        p.save()
        p.setClipPath(clip)
        col = QColor(theme.resolve(self.colour) if self.colour else theme.ACCENT)
        if self.pm is not None:
            im = self.pm
            k = max(pic.width() / im.width(), pic.height() / im.height())
            w, h = im.width() * k, im.height() * k
            p.drawPixmap(QRectF(pic.x() + (pic.width() - w) / 2, pic.y(), w, h), im,
                         QRectF(im.rect()))
        else:
            # No portrait: the initial on the character's colour (top light, bottom deep).
            g = QLinearGradient(pic.topLeft(), pic.bottomLeft())
            g.setColorAt(0, QColor(theme.mix(theme.CARD, col.name(), 0.62)))
            g.setColorAt(1, QColor(theme.mix(theme.BG, col.name(), 0.22)))
            p.fillRect(pic, g)
            f = QFont(theme.HEAD)
            f.setPixelSize(int(PIC_H * 0.36))
            f.setWeight(QFont.Bold)
            p.setFont(f)
            ink = QColor(theme.WHITE)
            ink.setAlphaF(0.85)
            p.setPen(ink)
            initial = (self.shown.strip()[:1] or "?").upper()
            p.drawText(pic.adjusted(0, -12, 0, -12), Qt.AlignCenter, initial)
        p.restore()
        hover = self.underMouse()
        sel = bool(self.property("selected"))        # (set by MasterDetail: detail open)
        p.setPen(QPen(QColor(theme.ACCENT if sel else theme.BORDER_HOVER if hover
                             else theme.BORDER), 2 if sel else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5) if sel else r, 14, 14)
        shade = QColor(theme.BG)
        shade.setAlphaF(0.78)
        # marks, top left: icons (star, clash, suggestion) or a word (AI)
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        x = pic.x() + 8
        for m in self.marks:
            icon, role = m[0], m[1]
            text = m[3] if len(m) > 3 else ""
            w = (p.fontMetrics().horizontalAdvance(text) + 10) if text else 20
            box = QRectF(x, pic.y() + 8, max(20, w), 20)
            p.setPen(Qt.NoPen)
            p.setBrush(shade)
            p.drawRoundedRect(box, 6, 6)
            ink = QColor(theme.resolve(role))
            if text:
                p.setPen(ink)
                p.drawText(box, Qt.AlignCenter, text)
            elif icon:
                pm_ = theme.pixmap(icon, ink.name(), 12, 2.5)
                p.drawPixmap(QRectF(box.x() + 4, box.y() + 4, 12, 12), pm_, QRectF(pm_.rect()))
            x += box.width() + 4
        # the gender, top right
        if self.gender:
            gb = QRectF(pic.right() - 28, pic.y() + 8, 20, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(shade)
            p.drawRoundedRect(gb, 6, 6)
            paint_gender_mark(p, QRectF(gb.x() + 5, gb.y() + 5, 10, 10), self.gender,
                              QColor(theme.gender_color(self.gender)))
        # the voice's state, bottom left
        if self.status is not None:
            text, role = STATUS_CHIP.get(self.status, STATUS_CHIP[""])
            f.setWeight(QFont.Normal)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(text) + 27
            chip_r = QRectF(pic.x() + 8, pic.bottom() - 30, tw, 22)
            bg = QColor(theme.BG)
            bg.setAlphaF(0.82)
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(chip_r, 11, 11)
            tone = QColor(theme.resolve(_TEXT_ROLE.get(role, role)))
            p.setBrush(QColor(theme.resolve(role)))
            p.drawEllipse(QRectF(chip_r.x() + 8, chip_r.center().y() - 3, 6, 6))
            p.setPen(tone)
            p.drawText(chip_r.adjusted(19, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, text)

        # name + lines, the voice, the mood bar
        y = pic.bottom() + 6
        x0, x1 = r.x() + 7, r.right() - 7
        f = QFont(theme.MONO)
        f.setPixelSize(11)
        p.setFont(f)
        num = f"{self.lines:,}"
        nw = p.fontMetrics().horizontalAdvance(num) + 4
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(x1 - nw, y, nw, 20), Qt.AlignRight | Qt.AlignVCenter, num)
        f = QFont(theme.HEAD)
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x0, y, x1 - x0 - nw - 6, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.shown, Qt.ElideRight,
                                              int(x1 - x0 - nw - 6)))
        f = QFont(theme.SANS)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_SOFT))
        p.drawText(QRectF(x0, y + 21, x1 - x0, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.subtitle, Qt.ElideRight, int(x1 - x0)))
        if self.moods:
            n = len(self.moods)
            gap = 3
            seg = (x1 - x0 - gap * (n - 1)) / n
            p.setPen(Qt.NoPen)
            for i, st in enumerate(self.moods):
                p.setBrush(QColor(theme.OK if st is True else theme.WARN if st == "making"
                                  else theme.BORDER_HOVER))
                p.drawRoundedRect(QRectF(x0 + i * (seg + gap), y + 43, seg, 4), 2, 2)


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
    main_toggled = Signal(str)           # name: into / out of Main characters
    portrait = Signal(str, str, object)  # see CharacterCard.portrait
    recast_ai = Signal(str)
    edit_profile = Signal(str)
    use_suggestion = Signal(str)
    dismiss_suggestion = Signal(str)
    voice_from_profile = Signal(str)
    recast_all = Signal()                # Recast with AI: the whole cast
    preview_mood = Signal(str, str)      # name, mood: hear them in that mood

    def __init__(self, group: str = "voice"):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.md = MasterDetail("Search characters", (
            "users", "No character selected",
            "Characters appear when they first speak and are remembered for this game."))
        # Design "Portrait Grid": the cast as portrait tiles; the card is a drawer.
        from PySide6.QtCore import QSize
        self.md.grid_mode(QSize(*TILE), 400)
        lay.addWidget(self.md)
        self.md.search.setPlaceholderText("Search characters")
        self.md.search.setToolTip("Finds characters by name, other names, voice, gender, "
                                  "role and profile (every word, in any order)")
        # Filters (a compact popover) + how many match, and what to do when none does.
        frow = QHBoxLayout()
        frow.setContentsMargins(0, 0, 0, 0)
        frow.setSpacing(6)
        self.chip_slot = frow                      # (the filter chips go first: toolbar)
        self.b_filters = button("Filters", "funnel", "ghost",
                                tip="Show only some characters: voice, gender, type, heard, "
                                    "role", slot=self._filters_menu)
        frow.addWidget(self.b_filters)
        self.b_clear = button("Clear all", "x", "ghost", tip="Clear the search and every "
                              "filter", slot=self.clear_filters)
        self.b_clear.hide()
        frow.addWidget(self.b_clear)
        frow.addStretch(1)
        self.lbl_count = label("", "footnote")
        frow.addWidget(self.lbl_count)
        fbox = QWidget()
        fbox.setObjectName("transparent")
        fbox.setLayout(frow)
        self.md.left_layout.insertWidget(1, fbox)
        from .components import IconLabel as _Ic
        self.attention = QFrame()
        self.attention.setObjectName("attentionBar")
        ab = QHBoxLayout(self.attention)
        ab.setContentsMargins(12, 0, 8, 0)
        ab.setSpacing(10)
        ab.addWidget(_Ic("triangle-alert", "WARN_TEXT", 15))
        self.lbl_att = label("", "attTitle")
        ab.addWidget(self.lbl_att)
        self.lbl_att_why = ElidedLabel("", "soft")
        ab.addWidget(self.lbl_att_why, 1)
        b_rev = QPushButton("Review")
        b_rev.setObjectName("warnSolid")
        b_rev.setCursor(Qt.PointingHandCursor)
        b_rev.setToolTip("Show only the characters that need a look")
        b_rev.clicked.connect(lambda: self.set_filter("attention"))
        ab.addWidget(b_rev)
        self.attention.setFixedHeight(40)
        self.attention.hide()
        self.md.left_layout.insertWidget(2, self.attention)
        self.no_match = QWidget()
        self.no_match.setObjectName("transparent")
        nm = QVBoxLayout(self.no_match)
        nm.setContentsMargins(4, 8, 4, 8)
        self.lbl_no_match = label("", "muted", wrap=True)
        nm.addWidget(self.lbl_no_match)
        nm.addWidget(button("Clear filters", "x", "ghost", slot=self.clear_filters),
                     0, Qt.AlignLeft)
        self.no_match.hide()
        self.md.left_layout.insertWidget(4, self.no_match)
        self.chosen: dict[str, set] = {g: set() for g, _t, _o in FILTER_GROUPS}
        self.md.filtered.connect(self._show_count)
        self.cards = LazyCards(self.md)
        self._latest: dict[str, dict] = {}
        self.sources: list[tuple[str, str | None]] = []
        self.presets: dict[str, dict] = {}
        self.group = group
        self._chars: dict[str, dict] = {}
        self._designs: dict[str, dict] = {}
        self._tiles: dict[str, PortraitTile] = {}
        self._clashes: dict = {}
        # Ctrl+V anywhere on the Cast page: the picture becomes the shown character's
        # portrait (the search box keeps its own paste).
        from PySide6.QtGui import QKeySequence, QShortcut
        sc = QShortcut(QKeySequence.Paste, self)
        sc.setContext(Qt.WidgetWithChildrenShortcut)
        sc.activated.connect(self._paste)

    def _paste(self):
        from PySide6.QtWidgets import QApplication
        if QApplication.focusWidget() is self.md.search:
            self.md.search.paste()
            return
        name = self.md.current()
        card = self.cards.built(name) if name is not None else None
        if card is not None:
            card.paste_portrait()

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
        self.chips.setProperty("pills", True)      # small pills (the Cast board)
        self.chips.layout().setSpacing(6)
        self.chips.changed.connect(self.set_filter)
        self.chip_slot.insertWidget(0, self.chips)
        self.chip_slot.insertSpacing(1, 6)
        self.cb_group.setParent(self)              # (its value; chosen from ⋯)
        self.cb_group.hide()
        self.md.search.setFixedWidth(230)          # the search, in the header row
        b_more = icon_button("ellipsis", "Sort, re-assign voices, refresh voices")
        b_more.clicked.connect(lambda: self._toolbar_menu(b_more))
        self.b_recast_all = button(
            "Recast with AI", "wand-sparkles", "primary",
            tip="Let AI choose voices for the whole cast from their lines (changes the "
                "voices you didn't pick yourself; others get a suggestion)",
            slot=self.recast_all.emit)
        header.add(self.b_recast_all, self.b_merge_tags, self.md.search, b_more)

    def set_ai_progress(self, done: int, total: int, running: bool = True):
        """Recast with AI while it runs: "Casting… 24 / 83"; back to itself when done."""
        b = getattr(self, "b_recast_all", None)
        if b is None:
            return
        if running:
            b.setText(f"Casting… {done} / {total}" if total else "Casting…")
            b.setEnabled(False)
        else:
            b.setText("Recast with AI")
            b.setEnabled(True)

    def _toolbar_menu(self, anchor):
        """The header's ⋯: how the cast is grouped, re-assign and refresh voices."""
        from PySide6.QtGui import QActionGroup
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.addSection("Sort")
        grp = QActionGroup(m)
        for i in range(self.cb_group.count()):
            a = m.addAction(self.cb_group.itemText(i))
            a.setCheckable(True)
            a.setChecked(i == self.cb_group.currentIndex())
            a.triggered.connect(lambda _=False, i=i: self.cb_group.setCurrentIndex(i))
            grp.addAction(a)
        m.addSeparator()
        m.addAction(theme.icon("sparkles", "TEXT_2"), "Re-assign voices",
                    self.reassign_all.emit).setToolTip(
            "Give every character a fresh voice that suits their gender and role")
        m.addAction(theme.icon("refresh-cw", "TEXT_2"), "Refresh voices",
                    self.refresh.emit).setToolTip("Reload your VoiceStudio and Windows voices")
        m.setToolTipsVisible(True)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    filter_key = "all"

    def set_filter(self, key: str):
        """Filter chips: all / male / female / unassigned / main (they combine with the
        Filters popover and the search)."""
        self.filter_key = key
        if hasattr(self, "chips") and self.chips.value() != key:
            self.chips.set_value(key)
        self._apply_filters()

    def _apply_filters(self):
        key, chosen = self.filter_key, {g: set(v) for g, v in self.chosen.items() if v}
        if key == "all" and not chosen:
            self.md.key_filter = None
        else:
            def keep(name):
                rec = self._chars.get(name) or {}
                if key == "attention":
                    return self.needs_attention(name, rec) and \
                        char_matches(name, rec, chosen, self.presets)
                return matches_filter(key, name, rec) and \
                    char_matches(name, rec, chosen, self.presets)
            self.md.key_filter = keep
        n = sum(len(v) for v in chosen.values())
        self.b_filters.setText(f"Filters · {n}" if n else "Filters")
        self.b_clear.setVisible(bool(n or key != "all" or self.md.search.text().strip()))
        self.md.refilter()

    def set_chosen(self, group: str, option: str, on: bool):
        if group not in self.chosen:
            return
        (self.chosen[group].add if on else self.chosen[group].discard)(option)
        self._apply_filters()

    def clear_filters(self):
        for v in self.chosen.values():
            v.clear()
        self.md.search.blockSignals(True)
        self.md.search.clear()
        self.md.search.blockSignals(False)
        self.set_filter("all")

    def filter_options(self) -> list[tuple[str, str, list[tuple[str, str]]]]:
        """The popover's groups, roles from this game's cast."""
        roles = sorted({r.get("role") for r in self._chars.values() if r.get("role")})
        story = sorted({profiles.value(r, "story_role") for r in self._chars.values()
                        if profiles.value(r, "story_role")})
        out = []
        for g, title, opts in FILTER_GROUPS:
            if g == "role":
                opts = [(r, r[:1].upper() + r[1:]) for r in roles]
            elif g == "story_role":
                opts = [(r, r) for r in story]
            if opts:
                out.append((g, title, opts))
        return out

    def _filters_menu(self):
        from PySide6.QtWidgets import QMenu, QWidgetAction
        from .components import FlowLayout, chip
        m = QMenu(self)
        box = QWidget()
        box.setObjectName("transparent")
        v = QVBoxLayout(box)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        for g, title, opts in self.filter_options():
            v.addWidget(label(title, "footnote"))
            row = QWidget()
            row.setObjectName("transparent")
            flow = FlowLayout(row, spacing=4)
            for key, text in opts:
                c = chip(text, checkable=True)
                c.setChecked(key in self.chosen[g])
                c.toggled.connect(lambda on, g=g, k=key: self.set_chosen(g, k, on))
                flow.addWidget(c)
            row.setMinimumWidth(320)
            v.addWidget(row)
        v.addWidget(button("Clear all", "x", "ghost", slot=lambda: (self.clear_filters(),
                                                                     m.close())),
                    0, Qt.AlignLeft)
        act = QWidgetAction(m)
        act.setDefaultWidget(box)
        m.addAction(act)
        m.exec(self.b_filters.mapToGlobal(self.b_filters.rect().bottomLeft()))

    def _show_count(self, shown: int, total: int):
        how = dict(GROUPS).get(getattr(self, "group", "voice"), "")
        how = how.replace("Group by ", "by ").replace("Sort by ", "by ")
        self.lbl_count.setText(f"{shown} of {total} shown" if shown != total else
                               (f"{total} shown · {how}" if total else ""))
        none = total > 0 and shown == 0
        if none:
            q = self.md.search.text().strip()
            self.lbl_no_match.setText(f"No characters match “{q}”." if q and not
                                      self.md.key_filter else
                                      "No characters match these filters"
                                      + (f" and “{q}”." if q else "."))
        self.no_match.setVisible(none)
        if hasattr(self, "b_clear"):
            n = sum(len(v) for v in self.chosen.values())
            self.b_clear.setVisible(bool(n or self.filter_key != "all"
                                         or self.md.search.text().strip()))

    def refresh_search(self, name: str):
        rec = self._chars.get(name)
        if rec is not None:
            self.md.set_search_text(name, search_text(name, rec, self.presets,
                                                      self.group_of(name, rec)))
            self.md.refilter()

    def needs_attention(self, name: str, rec: dict) -> bool:
        """Something to look at: same voice as another character, a voice that failed,
        or an AI suggestion not taken yet."""
        if name in self._clashes or matches_filter("attention", name, rec):
            return True
        if gender_mismatch(rec, self.presets):
            return True
        if self.status_of is not None:
            try:
                return self.status_of(name) == "failed"
            except Exception:
                return False
        return False

    def update_counts(self):
        """The chips say how many are in each group ("Male 14")."""
        if not hasattr(self, "chips"):
            return
        counts = filter_counts(self._chars)
        counts["attention"] = sum(1 for n, r in self._chars.items()
                                  if self.needs_attention(n, r))
        # The canvas: plain chips (the count in the tooltip), and an amber count on
        # "Needs attention" only when someone needs a look.
        for key, text in FILTERS:
            n = counts.get(key, 0)
            att = key == "attention" and n
            self.chips.set_text(key, f"{text}  {n}" if att else text)
            b_ = self.chips._btns.get(key)
            if b_ is not None and self._chars:
                b_.setToolTip(f"{text}: {n} character{'s' if n != 1 else ''}")
        self._update_attention(counts.get("attention", 0))
        b = self.chips._btns.get("attention")          # amber when someone needs a look
        if b is not None:
            tone = "warn" if counts.get("attention") else ""
            if b.property("tone") != tone:
                b.setProperty("tone", tone)
                b.style().unpolish(b)
                b.style().polish(b)

    def _update_attention(self, n: int):
        """The amber bar over the grid: how many need a look and why (first few)."""
        if not hasattr(self, "attention"):
            return
        if not n or self.filter_key == "attention":
            self.attention.hide()
            return
        why = []
        for name, rec in self._chars.items():
            shown = "Narrator" if name == NARRATOR else name
            if name in self._clashes:
                other = next(iter(self._clashes[name]), "")
                if other and f"{other} and {shown} sound the same" not in why:
                    why.append(f"{shown} and {other} sound the same")
            elif self.status_of is not None and self._safe_status(name) == "failed":
                why.append(f"{shown}'s voice failed")
            elif gender_mismatch(rec, self.presets):
                why.append(f"{shown}'s voice doesn't match their gender")
            elif matches_filter("attention", name, rec):
                why.append(f"AI suggests a voice for {shown}")
            if len(why) >= 4:
                break
        self.lbl_att.setText(f"{n} need{'s' if n == 1 else ''} attention")
        self.lbl_att_why.setText(" · ".join(why))
        self.attention.show()

    def _safe_status(self, name: str):
        try:
            return self.status_of(name)
        except Exception:
            return None

    _clashes: dict[str, list[str]] = {}

    def _lines(self) -> dict[str, int]:
        return {n: int(r.get("lines", 0) or 0) for n, r in self._chars.items()}

    def _update_clashes(self, skip: str = "") -> None:
        """Recompute who shares a voice; rows and cards whose warning changed follow
        (skip: a row being rebuilt anyway)."""
        new = voices.clashes(self._chars)
        old, self._clashes = self._clashes, new
        lines = None
        for n in set(old) | set(new):
            if old.get(n) == new.get(n) or n not in self.cards:
                continue
            if n != skip:
                self.md.set_row(n, self._row(n, self._chars[n], self._designs.get(n, {})))
            card = self.cards.built(n)
            if card is not None:
                lines = lines or self._lines()
                card.set_clash(new.get(n, []), lines)

    def clash_count(self) -> int:
        return len(self._clashes)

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
        from ..voice_bank import is_own_vs
        mine = [p for p in vs_profiles if is_own_vs(p)]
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
        av.set_image(portrait_file(rec))
        ov = rec.get("voice_override", "")
        shown_p = self.presets.get(rec.get("preset") or "")
        voice = ("Windows voice" if ov.startswith("sapi:") else "VoiceStudio voice"
                 if ov.startswith("vs:") else ((shown_p or {}).get("name") or
                                               design.get("label") if rec.get("preset")
                                               else "Custom voice") if design else "")
        how = {"ai": "AI cast", "manual": "picked by you"}.get(voice_source(rec), "")
        extra = how or rec.get("role", "")
        if extra:
            voice = f"{voice}  ·  {extra}" if voice else extra
        av.setToolTip(ring_meaning(rec) if name != NARRATOR else "The narrator")
        n_lines = int(rec.get("lines", 0))
        if self.md.grid:
            return self._tile(name, rec, voice or "", n_lines)
        row = ListRow("Narrator" if name == NARRATOR else name, voice or "",
                      f"{n_lines:,}", av)
        same = self._clashes.get(name)
        if same:
            warn = QLabel()
            warn.setPixmap(theme.icon("triangle-alert", "WARN", 12).pixmap(12, 12))
            warn.setToolTip("Same voice as " + ", ".join(same))
            row.trail.addWidget(warn)
        if voice_source(rec) == "ai":
            ai = label("AI", "pill")
            set_tone(ai, "accent")
            ai.setToolTip("Voice chosen by AI casting" + (
                f": {rec['ai_why']}" if rec.get("ai_why") else ""))
            row.trail.addWidget(ai)
        if isinstance(rec.get("ai_suggest"), dict) and rec["ai_suggest"].get("preset") and \
                rec["ai_suggest"]["preset"] != rec.get("preset"):
            sg = QLabel()
            sg.setPixmap(theme.icon("sparkles", "ACCENT", 12).pixmap(12, 12))
            sg.setToolTip("The AI suggests another voice: open the card")
            row.trail.addWidget(sg)
        if in_main(rec):
            star = QLabel()
            star.setPixmap(theme.icon("star", "ACCENT", 12).pixmap(12, 12))
            star.setToolTip("In your Main characters")
            row.trail.addWidget(star)
        # Right-click: move to a group, Main, rename, merge, delete.
        row.setContextMenuPolicy(Qt.CustomContextMenu)
        row.customContextMenuRequested.connect(
            lambda p, r=row, n=name: self.menu.emit(n, r.mapToGlobal(p)))
        # Hear the voice without opening the card (shown on hover / keyboard focus).
        who = "the narrator" if name == NARRATOR else name
        b = icon_button("play", f"Hear {who}", lambda _=False, n=name: self.preview.emit(n),
                        size=14)
        row.trail.addWidget(b)
        row.hover_only(b)
        return row

    status_of = None                 # fn(name) -> voice status (the window sets it)
    moods_of = None                  # fn(name) -> the six mood voices' states (the window)

    def set_tile_moods(self, name: str, states: list):
        t = getattr(self, "_tiles", {}).get(name)
        if t is not None:
            try:
                t.set_moods(states)
            except RuntimeError:
                pass

    def _tile(self, name: str, rec: dict, subtitle: str, n_lines: int) -> PortraitTile:
        marks = []
        if in_main(rec):
            marks.append(("star", "ACCENT_TEXT", "In your Main characters"))
        if voice_source(rec) == "ai":
            marks.append(("", "ACCENT_TEXT", "Voice chosen by AI casting" + (
                f": {rec['ai_why']}" if rec.get("ai_why") else ""), "AI"))
        same = self._clashes.get(name)
        if same:
            marks.append(("triangle-alert", "WARN_TEXT", "Same voice as " + ", ".join(same)))
        if isinstance(rec.get("ai_suggest"), dict) and rec["ai_suggest"].get("preset") and \
                rec["ai_suggest"]["preset"] != rec.get("preset"):
            marks.append(("sparkles", "WARN_TEXT", "The AI suggests another voice: open the card"))
        t = PortraitTile(name, rec, subtitle, n_lines, marks,
                         lambda _=False, n=name: self.preview.emit(n))
        if marks:
            t.setToolTip(t.toolTip() + "\n" + "\n".join(m[2] for m in marks))
        if self.status_of is not None:
            try:
                t.set_status(self.status_of(name))
            except Exception:
                pass
        if self.moods_of is not None:
            try:
                t.set_moods(self.moods_of(name))
            except Exception:
                pass
        t.setContextMenuPolicy(Qt.CustomContextMenu)
        t.customContextMenuRequested.connect(
            lambda p, w=t, n=name: self.menu.emit(n, w.mapToGlobal(p)))
        self._tiles[name] = t
        return t

    def set_tile_status(self, name: str, status: str | None):
        t = getattr(self, "_tiles", {}).get(name)
        if t is not None:
            try:
                t.set_status(status)
            except RuntimeError:                 # replaced meanwhile
                pass

    def load(self, chars: dict[str, dict], designs: dict[str, dict]):
        self._tiles = {}
        self._chars, self._designs = chars, designs
        self._presets_sig = repr(list(self.presets.values()))
        self._update_merge_button()
        keep = self.md.current()
        self.md.clear_all()
        self.cards.clear()
        self._latest.clear()
        self._clashes = voices.clashes(chars)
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
        self.update_counts()
        self._apply_filters()                # the search and filters stay as they were
        if keep in self.cards:
            self.md.select(keep)
        elif names:                         # never an empty detail pane
            self.md.select(names[0])

    def _add(self, name, rec, design):
        self.cards.register(name)
        self.md.add(name, self._row(name, rec, design), lambda n=name: self._build(n),
                    search_text(name, rec, self.presets, self.group_of(name, rec)))

    def _build(self, name: str) -> "CharacterCard":
        rec = self._latest.pop(name, None) or self._chars.get(name, {})
        design = self._designs.get(name, {})
        card = CharacterCard(name, rec, self.presets)
        card.update_rec(rec, design)
        card.set_clash(self._clashes.get(name, []), self._lines())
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
        card.main_toggled.connect(self.main_toggled.emit)
        card.portrait.connect(self.portrait.emit)
        card.recast_ai.connect(self.recast_ai.emit)
        card.edit_profile.connect(self.edit_profile.emit)
        card.use_suggestion.connect(self.use_suggestion.emit)
        card.dismiss_suggestion.connect(self.dismiss_suggestion.emit)
        card.voice_from_profile.connect(self.voice_from_profile.emit)
        card.preview_mood.connect(self.preview_mood.emit)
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
        self._chars[name] = rec                      # the latest (groups and counts use it)
        self._designs[name] = design
        self._latest[name] = rec                     # what a card built later must show
        self._update_merge_button()
        self.update_counts()
        if name in self.cards:
            self._update_clashes(skip=name)
            card = self.cards.built(name)
            if card is not None:                     # not built yet: it'll be built fresh
                card.update_rec(rec, design)
                card.set_clash(self._clashes.get(name, []), self._lines())
            self.md.set_row(name, self._row(name, rec, design))
            self.md.set_search_text(name, search_text(name, rec, self.presets,
                                                      self.group_of(name, rec)))
            return
        self._add(name, rec, design)
        self._update_clashes(skip=name)

    def select(self, name: str):
        self.md.select(name)
