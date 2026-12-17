"""Settings and per-game character voices, stored as JSON in %APPDATA%/VNReader."""
from __future__ import annotations

import json
import re
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

NARRATOR = "(narrator)"

DEFAULT_HOTKEYS = {"toggle": "F9", "replay": "F10", "pause": "F11", "stop": "F8",
                   "advance": "F7", "areas": "F6", "subtitles": "Ctrl+Shift+T",
                   "face": "Ctrl+Shift+F"}

DEFAULT_IGNORE_WORDS = ["Back", "History", "Skip", "Auto", "Save", "Load", "Q.Save", "Q.Load",
                        "QSave", "QLoad", "Prefs", "Settings", "Menu", "Log", "Config", "Hide",
                        "Close", "Options", "System", "Quick", "Main Menu", "Title", "Exit",
                        "Rollback", "Text", "Voice", "Next"]


def _default_presets() -> list[dict]:
    from .presets import defaults
    return defaults()


def _presets_version() -> int:
    from .presets import PRESETS_VERSION
    return PRESETS_VERSION


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / "VNReader"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Settings:
    voicestudio_url: str = "http://127.0.0.1:3900"
    voicestudio_api_key: str = ""
    vs_autostart: bool = True             # start VoiceStudio when it isn't running
    vs_exe: str = ""                      # its program ("" = where its installer puts it)
    vs_model: str = "tts-1"               # the "model" sent with each request (advanced)
    save_vs_profiles: bool = True         # store each character's voice in VoiceStudio
    extra_backup_dir: str = ""            # a daily backup zip also goes here ("" = off)
    vndb_covers: bool = True              # games with no art: look the cover up on VNDB
    vs_quality: str = "best"              # "fast" | "balanced" | "best"
    shape_prosody: bool = True            # stutters, dashes, ellipses reworded for the voice
    vs_fallback: str = "sapi"             # VoiceStudio slow/down: "sapi" | "wait" | "skip"
    quick_start: bool = True              # first sentence on fast quality: starts ~1 s sooner
    prepare_ahead: bool = True            # quiet time: next lines + main cast's voices made ahead
    accent_color: str = ""                # "" = the default blue; "#RRGGBB" = your own
    read_font_px: int = 21                # the line being read (Read page)
    daily_goal_min: int = 60              # Games › Daily goal: minutes a day (0 = off)
    density: str = "comfortable"          # or "compact"
    ui_scale: float = 1.0                 # whole window (applies after a restart)
    reduce_motion: bool = False           # on: no animations (off: follow Windows)
    volume: float = 1.0                   # 0..1
    speed: float = 1.0                    # 0.5..2.0
    muted: bool = False
    read_narrator: bool = True
    pause_when_away: bool = True          # pause voice + reading when another app is in front
    cast_group: str = "voice"             # Cast list: "voice" (by voice type) | "name" | "lines"
    games_cast_view: str = "grid"         # Games page characters: "grid" (photos) | "list"
    games_view_prefs: dict = field(default_factory=dict)   # Games library: sort, view, filters
    games_cast_size: str = "m"            # photo grid tile size: "s" | "m" | "l"
    name_mode: str = "auto"               # "auto" | "always" | "never": name on the top line
    ocr_text_region: list[int] | None = None   # [left, top, width, height] physical px
    ocr_name_region: list[int] | None = None   # optional separate name area (same format)
    ocr_language: str = "en-US"
    ocr_profile: str = "My game"          # name for this game's voice settings
    # profile -> {speaker -> character record (see app/voices.py)}
    voices: dict[str, dict[str, dict]] = field(default_factory=dict)

    # Follow a game window: {"title": str, "exe": str} or None for whole-screen mode.
    target_window: dict | None = None
    background_capture: bool = False
    # exe -> {"text": [fx, fy, fw, fh], "name": [...] | None}  (fractions of client area)
    regions_by_exe: dict[str, dict] = field(default_factory=dict)

    # OCR engine: "paddle" (PaddleOCR, best for game fonts; English) | "windows"
    ocr_engine: str = "paddle"
    ocr_gpu: bool = False                 # PaddleOCR on the GPU (DirectML)
    # OCR image cleanup: "learn" (auto + learned text colour) | "auto" | "color" | "off"
    ocr_mode: str = "learn"
    ocr_mode_v8: bool = True              # old "auto" default was moved to "learn"
    text_color: list[int] | None = None   # [r, g, b]
    color_tolerance: int = 60

    # Fix-up rules: {"find", "replace", "whole_word", "case_sensitive"}
    fixups_global: list[dict] = field(default_factory=list)
    fixups: dict[str, list[dict]] = field(default_factory=dict)   # profile -> rules

    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))

    # Voice presets (see app/presets.py) and a global accent for every voice ("" = off).
    presets: list[dict] = field(default_factory=_default_presets)
    accent_override: str = ""
    # voice key ("instruct|seed") -> {"id": VoiceStudio clone profile id, "label": str}
    vs_voice_bank: dict[str, dict] = field(default_factory=dict)

    # OCR clean-up: lines made of these words are menu buttons, not dialogue.
    ignore_words: list[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_WORDS))
    ocr_autocorrect: bool = True

    # Recent games: profile -> {"exe", "title", "last_played", "lines"}
    games: dict[str, dict] = field(default_factory=dict)

    read_names: bool = False              # speak "Sayori." before her line
    auto_advance: bool = False            # go to the next line when reading is done
    advance_via_hook: bool = True         # a hooked game is moved on by the hook, not a keypress
    advance_key: str = "enter"            # "enter" | "space" | "click" | "ctrl"
    advance_delay: float = 0.8            # seconds to wait after the voice finishes
    skip_threshold_ms: int = 700          # lines faster than this: the player is skipping
    quiet_skip: bool = True               # don't speak (or prepare) lines while skipping
    new_character_popup: bool = True      # a card over the game when someone new speaks
    ach_notify: bool = False              # a card when an achievement unlocks (Settings)
    ach_over_game: bool = True            # ...over the game's corner (else VN Reader's window)
    auto_portrait: bool = False           # no portrait yet + one face on screen: use it
    portrait_min_score: int = 85          # auto portraits: quality (0-100) needed to keep one
    portrait_segment: bool = False        # auto portraits: may cut a character out (model)
    skip_short: int = 0                   # don't read lines shorter than this (0 = all)
    disk_cache_mb: int = 1024             # voice takes kept on disk between sessions (0 = off)
    audio_cache_mb: int = 24              # voice audio kept in memory (replays, ahead)
    # Bookmarked lines (History > Quotes): {"game", "speaker", "text", "t", "note"}
    bookmarks: list[dict] = field(default_factory=list)
    favorite_presets: list[str] = field(default_factory=list)   # ★ on the Voices page
    preset_sort: str = "category"         # Voices page: "category" (grouped) or "name"
    female_regroup_v1: int = 1            # 0 in older settings: 7 female groups -> 5
    show_tray: bool = True                # tray icon next to the clock
    sidebar_collapsed: bool = False
    inspector_open: bool = True
    inspector_width: int = 320
    close_to_tray: bool = True            # closing the window keeps it running in the tray
    tray_hint_shown: bool = False
    show_chat_head: bool = True           # floating control bubble, always on top
    chat_head_pos: list[int] | None = None   # its top-left, logical px (None = right edge)
    float_style: str = "bubble"           # floating control: "bubble" or "mini" (mini-player)
    float_in_capture: bool = False        # bubble / mini-player seen by screen share & shots
    mini_player_pos: list[int] | None = None
    show_subtitles: bool = False          # floating subtitles over the game
    subtitle_pos: list[int] | None = None
    subtitle_opacity: float = 0.75        # of the subtitles' background (text stays solid)
    subtitles_v1: int = 1                 # 0 in older settings: add the subtitles hotkey
    face_v1: int = 1                      # 0 in older settings: add the face hotkey
    setup_done: bool = False              # the first-launch setup guide was shown
    # Built-in preset ids already offered once (new ones get added to old settings, but
    # a preset the user deleted is never brought back).
    preset_defaults_seen: list[str] = field(default_factory=lambda: [
        p["id"] for p in _default_presets()])
    schema_version: int = 9               # see MIGRATIONS (SCHEMA); 0 in files from before it
    presets_version: int = field(default_factory=lambda: _presets_version())
    whisper_fix: int = 1                  # 0 in older settings: see _whisper_fix()
    quality_v3: int = 1                   # 0 in older settings: their quality moves to Best
    theme: str = "system"                 # system / light / dark
    # AI casting (app/ai_cast.py): off by default; nothing is sent anywhere while off.
    ai_cast: bool = False
    ai_provider: str = "online"           # "online" (Gemini…) | "ollama" (this PC)
    ai_online_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    ai_online_model: str = "gemini-3.5-flash"
    ai_online_key: str = ""               # "" = GEMINI_API_KEY (environment or .env)
    ai_ollama_url: str = "http://127.0.0.1:11434"
    ai_ollama_model: str = "qwen3:4b"
    ai_fallback_ollama: bool = True       # the online service fails: ask Ollama
    voices_used_filter: str = "all"       # Voices page: "all" | "used" | "unused" (this game)


def _migrate(data: dict) -> dict:
    # v1/v2 stored voices as {speaker: "voice string"}.
    voices = data.get("voices") or {}
    for game, chars in list(voices.items()):
        if not isinstance(chars, dict):
            voices[game] = {}
            continue
        for name, rec in list(chars.items()):
            if isinstance(rec, str):
                override = "" if rec in ("", "default") else (
                    rec if rec.startswith(("sapi:", "vs:")) else "vs:" + rec)
                chars[name] = {"voice_override": override, "legacy": True}
    return data


_VOICE_FIELDS = {"preset", "accent", "age", "age_override", "pitch", "style", "vibe", "seed",
                 "gender", "gender_auto", "voice_override", "legacy", "vs_profile_id"}


def _replace_presets(s: "Settings") -> None:
    """A new built-in voice set: every old preset goes (the user's own too) and every
    character gets a voice from the new set. The old clones stay in vs_voice_bank until
    VoiceBank.prune() deletes them from VoiceStudio."""
    from .presets import PRESETS_VERSION, defaults
    from .voices import complete_character
    s.presets = defaults()
    s.preset_defaults_seen = sorted(p["id"] for p in s.presets)
    s.favorite_presets = []                  # (stars on voices that are gone)
    old_ids = {e.get("id") for e in s.vs_voice_bank.values() if e.get("id")}
    for game, chars in s.voices.items():
        rebuilt: dict[str, dict] = {}
        for name, rec in chars.items():
            if not isinstance(rec, dict):
                continue
            keep = {k: rec[k] for k in ("gender", "gender_auto", "role") if k in rec}
            over = rec.get("voice_override") or ""
            if over and not (over.startswith("vs:") and over[3:] in old_ids):
                keep["voice_override"] = over        # the user's own pick stays
            new = complete_character(name, keep, rebuilt, s.presets)
            for k, v in rec.items():                 # bookkeeping (aliases, lines, …)
                if k not in _VOICE_FIELDS:
                    new.setdefault(k, v)
            rebuilt[name] = new
        s.voices[game] = rebuilt
    s.presets_version = PRESETS_VERSION


def _migrate_presets_v5(s: "Settings") -> list[str]:
    """v4 -> v5 (the 47-voice library). Unlike _replace_presets nothing is re-cast at
    random and nothing the user chose is dropped:
      * every character on an old built-in voice gets the new voice of the same kind
        (presets.LEGACY_PRESET_MAP). Hand-picked ones (preset_auto False) keep that voice
        even if someone else in the game now has it too (the Cast page shows the clash);
        automatic ones that would collide get the next free voice;
      * voice_overrides stay. One pointing at an old built-in voice's own VoiceStudio
        clone (deleted with that voice) becomes the mapped built-in voice instead;
      * the user's own voices stay (a "Like X" vibe of an old voice follows the map);
        favourites, per-game voice names and removed voices follow the map;
      * recordings made for an old built-in voice are not carried over (the files stay
        in voice_refs). Returns what changed, for the log."""
    from .presets import LEGACY_PRESET_MAP as MAP, PRESETS_VERSION, defaults, fit_category
    from .voices import pick_preset
    notes: list[str] = []
    new_builtin = defaults()
    new_ids = {p["id"] for p in new_builtin}
    own = []
    for p in s.presets:
        pid = str(p.get("id") or "")
        if pid in MAP or pid in new_ids or not pid:
            if p.get("takes"):
                notes.append(f"recordings for old voice {p.get('name') or pid} not carried over")
            continue                                  # an old (or already new) built-in
        p = dict(p)
        if p.get("vibe") in MAP:
            p["vibe"] = MAP[p["vibe"]]
        p["category"] = fit_category(p.get("category"), p.get("gender") or "female")
        own.append(p)
    s.presets = new_builtin + own
    s.preset_defaults_seen = sorted(new_ids)
    s.favorite_presets = list(dict.fromkeys(MAP.get(x, x) for x in s.favorite_presets
                                            if MAP.get(x, x) in new_ids or
                                            any(o["id"] == x for o in own)))
    # Old built-in clones: bank entry id -> the old preset its key belongs to.
    clone_of: dict[str, str] = {}
    for key, e in (s.vs_voice_bank or {}).items():
        parts = key.split("#")[0].split("|")
        if len(parts) >= 3 and parts[2] in MAP and isinstance(e, dict) and e.get("id"):
            clone_of[e["id"]] = parts[2]
    by_id = {p["id"]: p for p in s.presets}
    for game, chars in s.voices.items():
        if not isinstance(chars, dict):
            continue
        for name, rec in chars.items():
            if not isinstance(rec, dict):
                continue
            over = str(rec.get("voice_override") or "")
            if over.startswith("vs:") and over[3:] in clone_of:
                rec["voice_override"] = ""
                rec["preset"] = MAP[clone_of[over[3:]]]
                notes.append(f"{game}/{name}: override of old voice clone -> "
                             f"{rec['preset']}")
            old = rec.get("preset")
            if old in MAP:
                rec["preset"] = MAP[old]
        # Automatic picks that now share a voice: hand-picked ones keep it, then the main
        # cast, the one with the most lines, one already heard, one of the voice's gender;
        # the rest move on to a free voice.
        def rank(kv):
            r = kv[1] if isinstance(kv[1], dict) else {}
            voice = by_id.get(r.get("preset") or "", {})
            return (r.get("preset_auto") is not False, r.get("main_cast") is not True,
                    -int(r.get("lines") or 0), bool(r.get("unmet")),
                    r.get("gender") != voice.get("gender"))
        held: dict[str, str] = {}
        for name, rec in sorted(chars.items(), key=rank):
            if not isinstance(rec, dict) or not rec.get("preset") or rec.get("voice_override"):
                continue
            pid = rec["preset"]
            if pid not in by_id:
                continue
            if pid not in held or rec.get("preset_auto") is False:
                held.setdefault(pid, name)
                continue
            others = {k: v for k, v in chars.items() if k != name and isinstance(v, dict)}
            narrator = name == NARRATOR
            new = pick_preset(rec.get("gender", "unknown"), others, s.presets,
                              rec.get("role", ""), narrator=narrator)
            if new:
                notes.append(f"{game}/{name}: {pid} already used by {held[pid]} -> {new}")
                rec["preset"] = new
                held[new] = name
        info = (s.games or {}).get(game)
        if isinstance(info, dict):
            if info.get("removed_voices"):
                info["removed_voices"] = sorted({MAP.get(x, x) for x in info["removed_voices"]})
            if isinstance(info.get("voice_names"), dict):
                info["voice_names"] = {MAP.get(k, k): v for k, v in info["voice_names"].items()
                                       if MAP.get(k, k) in by_id}
    s.presets_version = PRESETS_VERSION
    return notes


def _whisper_fix(s: "Settings") -> None:
    """Once: characters that were given a whisper preset (Yumi, Raven) automatically get a
    normal voice, since those whisper every line. Picking one again later sticks."""
    from .voices import pick_preset
    whisper = {p["id"] for p in s.presets if p.get("style") == "whisper"}
    for chars in s.voices.values():
        for name, rec in chars.items():
            if isinstance(rec, dict) and rec.get("preset") in whisper \
                    and not rec.get("voice_override"):
                others = {k: v for k, v in chars.items() if k != name}
                pid = pick_preset(rec.get("gender", "unknown"), others, s.presets)
                if pid and pid not in whisper:
                    rec["preset"] = pid
    s.whisper_fix = 1


# ---- schema migrations ---------------------------------------------------------------
# Settings carry `schema_version`. Each step below runs once on a file older than it, in
# order; to change the stored shape, append a step (next number, flag None), bump SCHEMA
# and add a test. Steps 1-6 were separate "_v1/_v3/…" flags before there was a number:
# a file that still has the flag set counts as having had that step.
SCHEMA = 9


def _m_quality(s: "Settings") -> None:         # 4-8 step voices crackled: default to Best
    s.vs_quality, s.quality_v3 = "best", 1


def _m_female_regroup(s: "Settings") -> None:  # the casting-studio regroup
    from .presets import LEGACY_CATEGORY
    for p in s.presets:
        if p.get("category") in LEGACY_CATEGORY:
            p["category"] = LEGACY_CATEGORY[p["category"]]
    s.female_regroup_v1 = 1


def _m_subtitles_hotkey(s: "Settings") -> None:   # new hotkey: add it, keep the rest
    s.hotkeys = {**s.hotkeys, "subtitles": s.hotkeys.get("subtitles")
                 or DEFAULT_HOTKEYS["subtitles"]}
    s.subtitles_v1 = 1


def _m_face_hotkey(s: "Settings") -> None:        # new hotkey: add it, keep the rest
    s.hotkeys = {**s.hotkeys, "face": s.hotkeys.get("face") or DEFAULT_HOTKEYS["face"]}
    s.face_v1 = 1


def _m_ocr_mode(s: "Settings") -> None:           # the old default "auto" -> "learn"
    if s.ocr_mode == "auto":
        s.ocr_mode = "learn"
    s.ocr_mode_v8 = True


def _m_vs_fallback(s: "Settings") -> None:        # new: what to do when VoiceStudio is slow
    if s.vs_fallback not in ("sapi", "wait", "skip"):
        s.vs_fallback = "sapi"


def _m_no_moods(s: "Settings") -> None:          # moods were removed: drop what they kept
    for info in s.games.values():
        if not isinstance(info, dict):
            continue
        info.pop("emotion", None)
        info.pop("mood_fixes", None)
        learn = info.get("learn")
        if isinstance(learn, dict):
            learn["rules"] = [r for r in learn.get("rules") or []
                              if not (isinstance(r, dict) and r.get("kind") == "mood")]
            learn["counts"] = {k: v for k, v in (learn.get("counts") or {}).items()
                               if not str(k).startswith("mood|")}
            learn["vetoed"] = [k for k in learn.get("vetoed") or []
                               if not str(k).startswith("mood|")]
    for chars in s.voices.values():
        for rec in (chars or {}).values():
            if isinstance(rec, dict):
                rec.pop("emotion", None)


def _m_ach_quiet(s: "Settings") -> None:       # achievement pop-ups: off unless turned on
    s.ach_notify = False


# (step, the legacy flag it replaces or None, function)
MIGRATIONS = [
    (1, "quality_v3", _m_quality),
    (2, "whisper_fix", lambda s: _whisper_fix(s)),
    (3, "female_regroup_v1", _m_female_regroup),
    (4, "subtitles_v1", _m_subtitles_hotkey),
    (5, "face_v1", _m_face_hotkey),
    (6, "ocr_mode_v8", _m_ocr_mode),
    (7, None, _m_vs_fallback),
    (8, None, _m_no_moods),
    (9, None, _m_ach_quiet),
]


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or (config_dir() / "settings.json")
        self._lock = threading.RLock()
        self._migrated = False
        self.load_problem = ""                   # shown once by the UI when not ""
        self.migration_notes: list[str] = []     # what the v4 -> v5 voice move changed
        self.settings = self._load()
        if self.migration_notes:
            from . import applog
            for n in self.migration_notes:
                applog.log("voices", f"voice library v5: {n}")
        if self._migrated:
            self.save()                          # the new voice set sticks

    def _load(self) -> Settings:
        from . import jsonfile
        raw, self.load_problem = jsonfile.read(self.path)
        # Anything but a clean read: the data may be incomplete, so nothing is deleted
        # from it this run (VoiceStudio voices) - see `untrusted`. A file that is there
        # but couldn't be opened is never saved over this run (it may be fine).
        self.untrusted = bool(self.load_problem)
        self.read_only = self.load_problem.startswith("Couldn't open")
        if raw is None:
            return Settings()
        try:
            if not isinstance(raw, dict):
                raise TypeError("not a settings object")
            data = _migrate(raw)
            known = {k: v for k, v in data.items() if k in Settings.__dataclass_fields__}
            s = Settings(**known)
        except (ValueError, TypeError, AttributeError) as e:
            kept = jsonfile.keep_copy(self.path)        # readable JSON, wrong shape
            self.untrusted = True
            self.load_problem = (f"{self.path.name} couldn't be used ({e}): started fresh."
                                 + (f" A copy was kept as {kept.name}." if kept else ""))
            return Settings()
        from .presets import PRESETS_VERSION, defaults
        version = int(data.get("presets_version") or 0)
        if version == 4:                                  # the 50-voice set -> 47 voices
            self.migration_notes = _migrate_presets_v5(s)
            self._migrated = True
        elif version < PRESETS_VERSION:                   # much older settings
            _replace_presets(s)
            self._migrated = True
        else:
            seen = set(s.preset_defaults_seen)
            have = {p.get("id") for p in s.presets}
            for p in defaults():
                if p["id"] not in seen and p["id"] not in have:
                    s.presets.append(p)          # a new built-in voice
            s.preset_defaults_seen = sorted(seen | {p["id"] for p in defaults()})
        have = int(data.get("schema_version") or 0)
        if have > SCHEMA:                       # written by a newer VN Reader
            kept = jsonfile.keep_copy(self.path)
            self.load_problem = (f"{self.path.name} was saved by a newer VN Reader "
                                 f"(schema {have}, this one knows {SCHEMA}): loaded what is "
                                 "understood." + (f" A copy was kept as {kept.name}."
                                                  if kept else ""))
        elif self._run_migrations(s, data, have):
            self._migrated = True
        return s

    @staticmethod
    def _run_migrations(s: "Settings", data: dict, have: int) -> bool:
        """Run the steps this file hasn't had, in order. True when anything ran or the
        schema number changed (so the file is rewritten with it)."""
        ran = False
        for step, flag, fn in MIGRATIONS:
            if have >= step or (flag and data.get(flag)):
                continue
            fn(s)
            ran = True
        s.schema_version = SCHEMA
        return ran or have != SCHEMA

    def save(self) -> None:
        with self._lock:
            self._dirty = False
            self._seq = getattr(self, "_seq", 0) + 1
            seq, snap = self._seq, asdict(self.settings)
        self._write(seq, snap)

    def _write(self, seq: int, snap: dict) -> None:
        io = self.__dict__.setdefault("_io_lock", threading.Lock())
        with io:
            if seq <= getattr(self, "_written", 0):
                return                          # a newer snapshot is already on disk
            if getattr(self, "read_only", False):
                self._written = seq             # the real file couldn't be opened: keep it
                return
            from . import jsonfile
            jsonfile.write(self.path, json.dumps(snap, indent=2, ensure_ascii=False))
            self._written = seq

    SAVE_EVERY = 1.5       # s: changes made while reading are written at most this often

    def save_soon(self) -> None:
        """Mark the settings changed; a background thread writes them within
        SAVE_EVERY seconds (per-line counters: never a disk write per line)."""
        self._dirty = True
        if getattr(self, "_saver", None) is None:
            self._saver = threading.Thread(target=self._save_loop, name="cfg-save",
                                           daemon=True)
            self._saver.start()

    def _save_loop(self) -> None:
        import time
        while True:
            time.sleep(self.SAVE_EVERY)
            if not getattr(self, "_dirty", False):
                continue
            try:
                with self._lock:
                    self._dirty = False
                    self._seq = getattr(self, "_seq", 0) + 1
                    seq, snap = self._seq, asdict(self.settings)
                self._write(seq, snap)
            except (RuntimeError, OSError):        # changed mid-copy / disk busy: retry
                self._dirty = True

    def flush(self) -> None:
        """Write pending changes now (on exit)."""
        if getattr(self, "_dirty", False):
            self.save()

    # ---- per-game characters ----
    def characters(self, game: str) -> dict[str, dict]:
        with self._lock:
            return self.settings.voices.setdefault(game, {})

    def met_characters(self, game: str) -> dict[str, dict]:
        """The characters to show: everyone except those voice prep made ahead from the
        script ("unmet") who haven't spoken yet, and groups ("Everybody", "Mia & Leo")."""
        return {n: r for n, r in self.characters(game).items()
                if not r.get("unmet") and not self.is_group(game, n)}

    # ---- groups: several people at once, read by the narrator ----
    @staticmethod
    def _kept_by_user(rec: dict | None) -> bool:
        """A record the user set up by hand (own voice or portrait): never a group."""
        return bool(rec) and bool(rec.get("voice_override") or rec.get("portrait"))

    def is_group(self, game: str, name: str) -> bool:
        """Is this speaker several people at once ("Everybody", "Mia & Leo")? Those lines
        are read by the narrator and never counted as a character. Names the user marked
        as a real character, or set up with their own voice or portrait, are not."""
        from .text_clean import is_group_speaker
        if not name or name == NARRATOR or not is_group_speaker(name):
            return False
        if name in self.not_groups(game):
            return False
        return not self._kept_by_user(self.characters(game).get(name))

    def not_groups(self, game: str) -> set[str]:
        """Names that look like a group but are one real character in this game."""
        return {str(x) for x in (self.game_info(game).get("not_group") or [])}

    def set_not_group(self, game: str, name: str, real: bool = True) -> None:
        """Mark a group-looking name as one real character (or undo that)."""
        with self._lock:
            info = self.game_info(game)
            names = [x for x in (info.get("not_group") or []) if x != name]
            if real:
                names.append(name)
            info["not_group"] = names
            self.save()

    def absorb_groups(self, game: str) -> int:
        """Group records left from before ("Everybody", "Mia & Leo"): their line counts
        go to the narrator and the records are removed. Returns how many."""
        with self._lock:
            chars = self.characters(game)
            groups = [n for n in chars if self.is_group(game, n)]
            if not groups:
                return 0
            nar = chars.get(NARRATOR)
            for g in groups:
                rec = chars.pop(g)
                if nar is not None and not rec.get("unmet"):
                    nar["lines"] = int(nar.get("lines", 0)) + int(rec.get("lines", 0))
            self.save()
            return len(groups)

    def character(self, game: str, speaker: str) -> dict:
        """The record for a speaker; created (with a fresh voice design) if new."""
        from .voices import complete_character   # local import: avoids a cycle
        key = speaker or NARRATOR
        if self.is_group(game, key):          # "Everybody", "Mia & Leo": the narrator
            key = NARRATOR
        with self._lock:
            chars = self.characters(game)
            rec = chars.get(key)
            if rec is None or rec.get("legacy") or "preset" not in rec:
                others = {k: v for k, v in chars.items() if k != key}
                keep = {k: rec[k] for k in ("gender", "gender_auto", "voice_override")
                        if rec and k in rec and not rec.get("legacy")}
                extra = {k: rec[k] for k in ("portrait", "portrait_src", "portrait_score",
                                             "main_cast", "unmet")
                         if rec and rec.get(k) is not None}
                if rec and rec.get("legacy"):
                    keep["voice_override"] = rec.get("voice_override", "")
                chars[key] = complete_character(key, keep, others, self.game_presets(game))
                chars[key].update(extra)
                if rec and isinstance(rec.get("profile"), dict):
                    chars[key]["profile"] = rec["profile"]
                elif "profile" not in chars[key]:
                    from .profiles import basic
                    prof = basic(key, narrator=key == NARRATOR)
                    if prof:
                        chars[key]["profile"] = prof
                import time
                chars[key].setdefault("first_seen",
                                      (rec or {}).get("first_seen") or time.time())
                self.save()
            return chars[key]

    # ---- voices per game: removed here only, renamed here only ----
    def removed_voices(self, game: str) -> set[str]:
        """Voices taken out of this game (the other games keep them)."""
        info = self.settings.games.get(game) or {}
        return {str(x) for x in (info.get("removed_voices") or [])}

    def game_presets(self, game: str) -> list[dict]:
        """The voices this game can use: every voice, minus the ones removed from it."""
        gone = self.removed_voices(game) if game else set()
        if not gone:
            return self.settings.presets
        return [p for p in self.settings.presets if p["id"] not in gone]

    def voice_names(self, game: str) -> dict[str, str]:
        """{voice id: this game's own name for it}."""
        info = self.settings.games.get(game) or {}
        names = info.get("voice_names")
        return dict(names) if isinstance(names, dict) else {}

    def voice_name(self, game: str, pid: str) -> str:
        """The name a voice has in this game (its own name unless renamed here)."""
        own = self.voice_names(game).get(pid) if game else None
        if own:
            return own
        p = next((x for x in self.settings.presets if x["id"] == pid), None)
        return (p or {}).get("name", "")

    def set_voice_name(self, game: str, pid: str, name: str) -> None:
        """Rename a voice for this game only ('' or its own name = back to its own)."""
        name = (name or "").strip()
        p = next((x for x in self.settings.presets if x["id"] == pid), None)
        with self._lock:
            info = self.game_info(game)
            names = dict(info.get("voice_names") or {})
            if not name or (p and name == p.get("name")):
                names.pop(pid, None)
            else:
                names[pid] = name[:60]
            if names:
                info["voice_names"] = names
            else:
                info.pop("voice_names", None)
            self.save()

    def remove_voice(self, game: str, pid: str) -> list[str]:
        """Take a voice out of this game only. Its characters here need another voice;
        returns their names (the caller re-casts them). Other games are untouched."""
        with self._lock:
            info = self.game_info(game)
            gone = list(dict.fromkeys(list(info.get("removed_voices") or []) + [pid]))
            info["removed_voices"] = gone
            names = dict(info.get("voice_names") or {})
            if names.pop(pid, None) is not None:
                if names:
                    info["voice_names"] = names
                else:
                    info.pop("voice_names", None)
            users = [n for n, r in self.characters(game).items()
                     if r.get("preset") == pid and not r.get("voice_override")]
            self.save()
            return users

    def restore_voice(self, game: str, pid: str) -> None:
        with self._lock:
            info = self.game_info(game)
            gone = [x for x in (info.get("removed_voices") or []) if x != pid]
            if gone:
                info["removed_voices"] = gone
            else:
                info.pop("removed_voices", None)
            self.save()

    def voice_used_anywhere(self, pid: str) -> bool:
        return any(r.get("preset") == pid and not r.get("voice_override")
                   for chars in self.settings.voices.values() for r in chars.values()
                   if isinstance(r, dict))

    def design(self, game: str, speaker: str) -> dict:
        """Effective voice design (preset + character + global accent)."""
        from .presets import by_id
        from .voices import complete_character, effective
        key = speaker or NARRATOR
        if self.is_group(game, key):          # "Everybody", "Mia & Leo": the narrator
            key = NARRATOR
        with self._lock:
            chars = self.characters(game)
            rec = chars.get(key)
            others = None if rec is not None else {k: v for k, v in chars.items()}
        if rec is None:
            # Only a look-up (a voice's state, a label): never adds the speaker to this
            # game. Asking about the last speaker of the game just closed used to file
            # them, and the rest of that cast, under the game opened next.
            rec = complete_character(key, {}, others, self.game_presets(game))
        elif rec.get("legacy") or "preset" not in rec:
            rec = self.character(game, speaker)
        return effective(rec, by_id(self.settings.presets), self.settings.accent_override,
                         speaker or NARRATOR)

    def game_info(self, game: str) -> dict:
        """This game's record: exe, title, lines, last_played, and (once set) path (the
        game's folder), engine ("renpy" | "unknown") and text_source
        ("auto" | "hook" | "files" | "ocr")."""
        with self._lock:
            return self.settings.games.setdefault(game, {})

    def touch_game(self, game: str, exe: str = "", title: str = "") -> None:
        import time
        g = self.settings.games.setdefault(game, {})
        if exe:
            g["exe"], g["title"] = exe, title
        g["last_played"] = time.time()
        g.setdefault("added", g["last_played"])
        self.save()

    def count_line(self, game: str, speaker: str) -> None:
        import time
        with self._lock:
            g = self.settings.games.setdefault(game, {})
            g["lines"] = int(g.get("lines", 0)) + 1
            g["last_played"] = time.time()
            rec = self.character(game, speaker)
            rec["lines"] = int(rec.get("lines", 0)) + 1
            rec["last_seen"] = time.time()
            if rec.pop("unmet", None):        # made ahead by voice prep: met only now
                rec["first_seen"] = rec["last_seen"]
            rec.setdefault("first_seen", rec["last_seen"])
            self.save_soon()

    def delete_game(self, game: str) -> None:
        s = self.settings
        with self._lock:
            exe = (s.games.get(game) or {}).get("exe", "")
            s.games.pop(game, None)
            gone = s.voices.pop(game, None) or {}
            from . import portraits
            for rec in gone.values():
                if isinstance(rec, dict) and rec.get("portrait"):
                    portraits.delete(self.path.parent, rec["portrait"])
            s.fixups.pop(game, None)
            if exe and not any((i.get("exe") or "").lower() == exe.lower()
                               for i in s.games.values()):
                s.regions_by_exe.pop(exe.lower(), None)
                t = s.target_window or {}
                if (t.get("exe") or "").lower() == exe.lower():
                    s.target_window = None
            if s.ocr_profile == game:
                rest = self.recent_games()
                s.ocr_profile = rest[0][0] if rest else "My game"
            self.save()

    def rename_game(self, old: str, new: str) -> str:
        """Rename a game: its characters, fix-ups, words, folder and stats move with it.
        Returns the new name ("" if it can't be used: empty or already taken)."""
        new = new.strip()
        s = self.settings
        with self._lock:
            if not new or new == old or new in s.games or new in s.voices:
                return "" if new != old else old
            for d in (s.games, s.voices, s.fixups):
                if old in d:
                    d[new] = d.pop(old)
            if s.ocr_profile == old:
                s.ocr_profile = new
            self.save()
        from . import covers
        covers.rename(self.path.parent, old, new)                   # the cached cover art follows
        return new

    def relink_exe(self, game: str, old: str, new: str) -> None:
        """A new version of the game has a different .exe name: the game now uses `new`,
        and the reading area learned for `old` comes along."""
        s = self.settings
        with self._lock:
            info = s.games.setdefault(game, {})
            info["exe"] = new
            if old and new and old.lower() != new.lower():
                regs = s.regions_by_exe.get(old.lower())
                cur = s.regions_by_exe.get(new.lower())
                if regs and not (cur and (cur.get("text") or cur.get("name"))):
                    s.regions_by_exe[new.lower()] = dict(regs)
                t = s.target_window or {}
                if (t.get("exe") or "").lower() == old.lower():
                    s.target_window = {"exe": new, "title": t.get("title", "")}
            self.save()

    def merge_game(self, src: str, dst: str) -> bool:
        """Fold game `src` into `dst` (two entries for one game, e.g. an older version):
        characters, fix-ups and counts move over; dst's own settings win. src is removed.
        Returns False when there's nothing to do."""
        s = self.settings
        if src == dst or src not in s.games and src not in s.voices:
            return False
        with self._lock:
            a = s.games.pop(src, {}) or {}
            b = s.games.setdefault(dst, {})
            for k, v in a.items():
                if k not in b or b[k] in ("", None, [], {}):
                    b[k] = v
            b["lines"] = int(b.get("lines", 0) or 0) + int(a.get("lines", 0) or 0)
            b["last_played"] = max(float(a.get("last_played", 0) or 0),
                                   float(b.get("last_played", 0) or 0))
            if a.get("tags") or b.get("tags"):
                b["tags"] = list(dict.fromkeys((b.get("tags") or []) + (a.get("tags") or [])))
            if a.get("genres") or b.get("genres"):
                b["genres"] = list(dict.fromkeys((b.get("genres") or []) +
                                                 (a.get("genres") or [])))
            added = [float(x) for x in (a.get("added"), b.get("added")) if x]
            if added:
                b["added"] = min(added)
            if a.get("versions"):
                seen = {(v.get("v"), v.get("exe")) for v in b.get("versions") or []}
                b["versions"] = sorted((b.get("versions") or []) +
                                       [v for v in a["versions"]
                                        if (v.get("v"), v.get("exe")) not in seen],
                                       key=lambda v: float(v.get("at") or 0))
            src_chars = s.voices.pop(src, {}) or {}
            dst_chars = s.voices.setdefault(dst, {})
            for name, rec in src_chars.items():
                have = dst_chars.get(name)
                if have is None:
                    dst_chars[name] = rec
                    continue
                have["lines"] = int(have.get("lines", 0) or 0) + int(rec.get("lines", 0) or 0)
                if rec.get("aliases"):
                    have["aliases"] = list(dict.fromkeys(have.get("aliases", []) +
                                                         rec["aliases"]))
                for k in ("first_seen", "last_seen"):
                    if rec.get(k):
                        pick = min if k == "first_seen" else max
                        have[k] = pick(rec[k], have.get(k) or rec[k])
            rules = s.fixups.setdefault(dst, [])
            seen = {((r.get("find") or "").lower(), (r.get("replace") or "").lower())
                    for r in rules}
            for r in s.fixups.pop(src, []) or []:
                key = ((r.get("find") or "").lower(), (r.get("replace") or "").lower())
                if key not in seen:
                    rules.append(r)
                    seen.add(key)
            if s.ocr_profile == src:
                s.ocr_profile = dst
            self.save()
        from . import covers
        covers.rename(self.path.parent, src, dst)               # keeps dst's own cover if it has one
        return True

    def absorb_broken(self, game: str, name: str = "") -> int:
        """Characters with names that can't be real ('<function pov_view at 0x…>', from
        an older game hook): with `name` (the real name of a character whose name the
        game works out at run time) the broken record becomes that character, keeping
        its voice; extra broken records are folded in. Broken aliases are dropped.
        Returns how many broken records were handled."""
        from .text_clean import looks_wrong
        with self._lock:
            chars = self.characters(game)
            broken = [n for n in chars if n != NARRATOR and looks_wrong(n)]
            for rec in chars.values():
                if rec.get("aliases"):
                    rec["aliases"] = [a for a in rec["aliases"] if not looks_wrong(a)]
            if not broken or not name or looks_wrong(name) or name == NARRATOR:
                if not broken:
                    self.save()
                return 0
            count = len(broken)
            if name not in chars:                    # becomes the real character
                first = broken.pop(0)
                items = [(name if k == first else k, v) for k, v in chars.items()]
                chars.clear()
                chars.update(items)
            dst = chars[name]
            for b in broken:
                dst["lines"] = int(dst.get("lines", 0)) + int(chars.pop(b).get("lines", 0))
            self.save()
            return count

    def delete_character(self, game: str, name: str) -> bool:
        if name == NARRATOR:
            return False
        with self._lock:
            rec = self.characters(game).pop(name, None)
            self.save()
        if rec is not None and rec.get("portrait"):
            from . import portraits
            portraits.delete(self.path.parent, rec["portrait"])
        return rec is not None

    def tagged_pairs(self, game: str) -> list[tuple[str, str]]:
        """Characters that are another character with a name tag ("Zalton (thinking)" ->
        "Zalton"), from before tags were understood. [(tagged name, base name)]"""
        from .directions import split_speaker_tag
        out = []
        for name in self.characters(game):
            if name == NARRATOR:
                continue
            base, _fx = split_speaker_tag(name)
            if base != name and base:
                out.append((name, base))
        return out

    def fold_tagged(self, game: str) -> list[tuple[str, str]]:
        """Merge every "X (tag)" record into X (renamed to X if there's no X yet). Also
        drops aliases and fix-up rules that only stripped a tag (left by earlier manual
        merges), so those lines get their sound again. Returns the pairs merged."""
        from .directions import split_speaker_tag
        with self._lock:
            pairs = self.tagged_pairs(game)
            chars = self.characters(game)
            for src, dst in pairs:
                if src not in chars:
                    continue
                if dst in chars:
                    a = chars.pop(src)
                    b = chars[dst]
                    b["lines"] = int(b.get("lines", 0)) + int(a.get("lines", 0))
                    if a.get("aliases"):
                        b["aliases"] = list(dict.fromkeys(b.get("aliases", []) + a["aliases"]))
                else:                                   # becomes X, keeping its voice
                    items = [(dst if k == src else k, v) for k, v in chars.items()]
                    chars.clear()
                    chars.update(items)
            for name, rec in chars.items():
                if rec.get("aliases"):
                    rec["aliases"] = [a for a in rec["aliases"]
                                      if split_speaker_tag(a)[0].lower() != name.lower()
                                      or split_speaker_tag(a)[0] == a]
            rules = self.game_fixups(game)
            keep = [r for r in rules
                    if not (r.get("find") and split_speaker_tag(r["find"])[0] != r["find"]
                            and split_speaker_tag(r["find"])[0].lower()
                            == (r.get("replace") or "").lower())]
            if len(keep) != len(rules):
                rules[:] = keep
            self.save()
            return pairs

    def merge_character(self, game: str, src: str, dst: str) -> None:
        """Fold a misread duplicate (src) into the real character (dst)."""
        if src == dst or src == NARRATOR:
            return
        with self._lock:
            chars = self.characters(game)
            a = chars.pop(src, None)
            if a is None:
                return
            b = self.character(game, dst)
            b["lines"] = int(b.get("lines", 0)) + int(a.get("lines", 0))
            # src's own name and the names it was renamed from now mean dst, whatever
            # the line comes from (game hook, OCR, script): without this a hooked game's
            # next line from "Anya?" made her again
            b["aliases"] = list(dict.fromkeys(list(b.get("aliases") or []) +
                                              list(a.get("aliases") or []) + [src]))
            if a.get("portrait"):                # dst's own picture wins, else src's
                if b.get("portrait"):
                    from . import portraits
                    portraits.delete(self.path.parent, a["portrait"])
                else:
                    b["portrait"] = a["portrait"]
                    for k in ("portrait_src", "portrait_score"):
                        if k in a:
                            b[k] = a[k]
                        else:
                            b.pop(k, None)
            if a.get("main_cast") is True and b.get("main_cast") is not True:
                b["main_cast"] = True
            if a.get("profile") and not b.get("profile"):    # dst's own profile wins
                b["profile"] = a["profile"]
            rules = self.game_fixups(game)
            # A misread like "Sayorl" is also fixed in the dialogue; a name that differs
            # by punctuation ("Anya?") isn't: the rule would eat the "?" from "Anya? Is
            # that you?". The alias above covers the speaker either way.
            plain = re.fullmatch(r"[\w' .-]+", src) is not None and src.strip(" .") == src
            if plain and not any(r.get("find", "").lower() == src.lower() for r in rules):
                rules.append({"find": src, "replace": dst, "whole_word": True,
                              "case_sensitive": False})
            self.save()

    def rename_character(self, game: str, old: str, new: str) -> str:
        """Rename a character (keeps voice, gender and counts). Renaming onto an existing
        character merges the two. The old name is kept as an alias, so when the game
        shows it again the line still goes to this character (only the speaker name is
        mapped; dialogue text is never changed). Returns the new name ('' = no change)."""
        new = (new or "").strip()
        if not new or new == old or old == NARRATOR or new == NARRATOR:
            return ""
        with self._lock:
            chars = self.characters(game)
            if old not in chars:
                return ""
            if new in chars:
                self.merge_character(game, old, new)
                return new
            rec = chars[old]
            aliases = [a for a in rec.get("aliases", []) if a.lower() != new.lower()]
            if old.lower() not in (a.lower() for a in aliases):
                aliases.append(old)
            rec["aliases"] = aliases
            # Keep the dict order stable: rebuild with the key swapped.
            items = [(new if k == old else k, v) for k, v in chars.items()]
            chars.clear()
            chars.update(items)
            self.save()
            return new

    def alias_map(self, game: str) -> dict[str, str]:
        """{old name (lower case) -> current name} for renamed characters."""
        out = {}
        for name, rec in self.characters(game).items():
            for a in rec.get("aliases", []) if isinstance(rec, dict) else []:
                out[a.lower()] = name
        return out

    def used_voice_keys(self) -> set[str]:
        """Voice keys still needed by some character or preset (for pruning clones)."""
        from .presets import by_id
        from .voices import effective, voice_key
        ps = by_id(self.settings.presets)
        acc = self.settings.accent_override
        keys = {voice_key(effective({"preset": pid}, ps, acc)) for pid in ps}
        with self._lock:                     # (runs on a thread while the cast changes)
            cast = [(n, r) for chars in list(self.settings.voices.values())
                    for n, r in list(chars.items())]
        for name, rec in cast:
            if isinstance(rec, dict) and "preset" in rec and not rec.get("voice_override"):
                keys.add(voice_key(effective(rec, ps, acc, name)))
        return keys

    def recent_games(self) -> list[tuple[str, dict]]:
        names = set(self.settings.games) | {g for g, c in self.settings.voices.items()
                                            if len(c) > 1}
        items = [(n, self.settings.games.get(n, {})) for n in names]
        return sorted(items, key=lambda kv: -kv[1].get("last_played", 0))

    def update_character(self, game: str, speaker: str, **changes) -> dict:
        with self._lock:
            rec = self.character(game, speaker)
            rec.update(changes)
            self.save()
            return rec

    # ---- fix-ups ----
    # ---- per-game word memory (never auto-corrected) ----
    LEARN_AFTER = 3          # a new word is trusted after this many different lines

    def game_words(self, game: str) -> list[str]:
        """The user's words plus words learned from this game's lines."""
        g = self.settings.games.get(game) or {}
        learned = [w for w, n in (g.get("learned") or {}).items() if n >= self.LEARN_AFTER]
        return list(dict.fromkeys(list(g.get("words") or []) + learned))

    def word_entries(self, game: str) -> list[tuple[str, bool]]:
        """[(word, learned_automatically)] for the Fix-ups tab."""
        g = self.settings.games.get(game) or {}
        mine = list(g.get("words") or [])
        auto = [w for w, n in (g.get("learned") or {}).items()
                if n >= self.LEARN_AFTER and w.lower() not in {m.lower() for m in mine}]
        return [(w, False) for w in mine] + [(w, True) for w in sorted(auto, key=str.lower)]

    def learn_words(self, game: str, words: list[str]) -> list[str]:
        """Count words from one confirmed line; returns words that just became trusted."""
        if not words:
            return []
        new = []
        with self._lock:
            g = self.settings.games.setdefault(game, {})
            learned = g.setdefault("learned", {})
            blocked = {w.lower() for w in g.get("blocked") or []}
            for w in dict.fromkeys(words):           # once per line
                if w.lower() in blocked:
                    continue
                key = next((k for k in learned if k.lower() == w.lower()), w)
                learned[key] = int(learned.get(key, 0)) + 1
                if learned[key] == self.LEARN_AFTER:
                    new.append(key)
            if len(learned) > 3000:                  # keep it small: drop one-offs
                for k in [k for k, n in learned.items() if n < 2][:1000]:
                    learned.pop(k, None)
            self.save_soon()
        return new

    def add_game_word(self, game: str, word: str) -> None:
        word = word.strip()
        if not word:
            return
        with self._lock:
            g = self.settings.games.setdefault(game, {})
            words = g.setdefault("words", [])
            if word.lower() not in {w.lower() for w in words}:
                words.append(word)
            g["blocked"] = [b for b in g.get("blocked") or [] if b.lower() != word.lower()]
            self.save()

    def remove_game_word(self, game: str, word: str) -> None:
        with self._lock:
            g = self.settings.games.setdefault(game, {})
            g["words"] = [w for w in g.get("words") or [] if w.lower() != word.lower()]
            learned = g.get("learned") or {}
            for k in [k for k in learned if k.lower() == word.lower()]:
                learned.pop(k)
                g.setdefault("blocked", []).append(k)       # don't learn it again
            self.save()

    # ---- learned dialogue text colour ----
    def learned_text_colour(self, game: str) -> list[int] | None:
        return (self.settings.games.get(game) or {}).get("text_color_auto")

    def record_text_colour(self, game: str, rgb) -> bool:
        """Remember the dialogue colour of one line. After 5 lines that agree, it
        becomes this game's learned text colour (re-learned if lines keep disagreeing).
        Returns True when the learned colour changed."""
        import numpy as np
        if rgb is None:
            return False
        with self._lock:
            g = self.settings.games.setdefault(game, {})
            samples = (g.get("colour_samples") or [])[-7:] + [[int(v) for v in rgb[:3]]]
            g["colour_samples"] = samples
            cur = g.get("text_color_auto")
            last5 = np.array(samples[-5:], dtype=float)
            if len(last5) < 5:
                return False
            med = np.median(last5, axis=0)
            agree = bool(np.all(np.linalg.norm(last5 - med, axis=1) < 40))
            if not agree:
                return False
            new = [int(v) for v in med]
            if cur and np.linalg.norm(np.array(cur) - med) < 40:
                return False
            g["text_color_auto"] = new
            self.save()
            return True

    def game_fixups(self, game: str) -> list[dict]:
        return self.settings.fixups.setdefault(game, [])

    def all_fixups(self, game: str) -> list[dict]:
        return list(self.settings.fixups_global) + list(self.settings.fixups.get(game, []))

    # ---- window-relative regions ----
    def window_regions(self, exe: str) -> dict:
        return self.settings.regions_by_exe.setdefault(exe.lower(), {"text": None, "name": None})
