"""Voices made before they're needed, in quiet time.

A character's first line waits 10-20 s while their voice is made, and a mood voice
(seductive, whisper, ...) is only used once it exists. With the game's script known, the
main cast (characters with MIN_LINES+ lines) and the moods their lines use are made ahead,
while VoiceStudio has nothing else to do (VoiceStudioEngine.idle): the line being read
always goes first.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from . import applog, emotion
from .config import NARRATOR
from .text_clean import is_group_speaker, looks_wrong

MIN_LINES = 20        # the "main cast": characters with at least this many script lines
MIN_MOOD = 3          # a mood voice is made ahead if the character's lines use it this often


@dataclass
class Plan:
    name: str
    lines: int
    moods: list[str] = field(default_factory=list)     # most-used first
    ids: list[str] = field(default_factory=list)       # their script line ids


def shown_as_someone_else(p: Plan, known: set[str], seen: set[str]) -> bool:
    """A character the script names one way but the game shows another (e.g. "MC", the
    player, shown as their chosen name): lines of theirs were already heard, yet the
    name isn't in the Cast. Making their voice ahead would only add a stray character."""
    return p.name not in known and any(i in seen for i in p.ids)


def lines_by_speaker(script, speaker_tag: Callable[[str], tuple[str, str]],
                     read_narrator: bool, is_group: Callable[[str], bool] | None = None):
    """({character: [(text, mood hint)]}, {character: [line ids]}) in script order.
    speaker_tag: "X (thinking)" -> ("X", hint). Lines said by several people at once
    ("Everybody", "Mia & Leo") are the narrator's: they never make a character.
    is_group: the game's own rule (Config.is_group); by default the name alone decides."""
    is_group = is_group or is_group_speaker
    texts: dict[str, list[tuple[str, str]]] = {}
    ids: dict[str, list[str]] = {}
    names: dict[str, tuple[str, str]] = {}
    for ln in script.lines:
        if ln.tag not in names:
            if not ln.tag:
                names[ln.tag] = (NARRATOR, "") if read_narrator else ("", "")
            else:
                raw = (script.speaker(ln.tag) or "").strip()
                if raw and is_group(raw):
                    names[ln.tag] = (NARRATOR, "")
                else:
                    names[ln.tag] = speaker_tag(raw) if raw and not looks_wrong(raw)                         else ("", "")
        name, hint = names[ln.tag]
        if name:
            texts.setdefault(name, []).append((ln.text, hint))
            ids.setdefault(name, []).append(ln.id)
    return texts, ids


def plan(script, speaker_tag: Callable[[str], tuple[str, str]], read_narrator: bool,
         min_lines: int = MIN_LINES, min_mood: int = MIN_MOOD,
         is_group: Callable[[str], bool] | None = None) -> list[Plan]:
    """The characters worth a voice ahead, most lines first, each with the moods its
    lines use (most-used first). speaker_tag: "X (thinking)" -> ("X", hint)."""
    texts, ids = lines_by_speaker(script, speaker_tag, read_narrator, is_group)
    out = []
    for name, items in texts.items():
        if len(items) < min_lines:
            continue
        used = Counter()
        for text, hint in items:
            try:
                v = emotion.parse(text, hint=hint).variant
            except Exception:
                v = ""
            if v:
                used[v] += 1
        moods = [m for m, n in sorted(used.items(), key=lambda kv: (-kv[1], kv[0]))
                 if n >= min_mood]
        out.append(Plan(name, len(items), moods, ids[name]))
    out.sort(key=lambda p: (-p.lines, p.name))
    return out


class VoicePrep:
    """Runs the jobs (base voices first, then mood voices) on one thread in quiet time.
    start() replaces any earlier run; stop() ends it after the request in progress."""

    def __init__(self, bank, on_status: Callable[[str], None] = lambda s: None,
                 on_progress: Callable[[int, int], None] = lambda done, total: None):
        self.bank = bank
        self.on_status = on_status
        self._on_progress = on_progress         # (done, total); (0, 0) = not running
        self._gen = 0
        self._lock = threading.Lock()
        self.running = False

    def on_progress(self, done: int, total: int) -> None:
        try:
            self._on_progress(done, total)
        except RuntimeError:                    # the window closed meanwhile
            pass

    def stop(self) -> None:
        with self._lock:
            self._gen += 1

    def start(self, jobs: list[tuple[str, dict, str]], what: str = "") -> None:
        """jobs: (label, voice design, mood or "") in order."""
        with self._lock:
            self._gen += 1
            gen = self._gen
        todo = [j for j in jobs if not self._done(j)]
        if not todo:
            applog.log("app", f"voice prep: every voice{f' for {what}' if what else ''} "
                              "is already made")
            return
        threading.Thread(target=self._run, args=(gen, todo, what), name="voice-prep",
                         daemon=True).start()

    def _live(self, gen: int) -> bool:
        return gen == self._gen and self.bank.enabled()

    def _done(self, job) -> bool:
        _label, design, mood = job
        if not mood:
            return bool(self.bank.cached(design))
        e = self.bank.cfg.settings.vs_voice_bank.get(self.bank._variant_key(design, mood))
        return bool(e and e.get("id"))

    def _run(self, gen: int, todo: list, what: str) -> None:
        from .voices import voice_key
        self.running = True
        n = len(todo)
        base = sum(1 for j in todo if not j[2])
        applog.log("app", f"voice prep{f' ({what})' if what else ''}: {base} voice(s) and "
                          f"{n - base} mood voice(s) to make in quiet time")
        self.on_status(f"Preparing {n} voice{'s' if n != 1 else ''} in quiet time "
                       "(details: Settings → Logs)")
        made = 0
        self.on_progress(0, n)
        try:
            for i, (label, design, mood) in enumerate(todo, 1):
                if not self._live(gen):
                    applog.log("app", "voice prep stopped")
                    return
                if self._done((label, design, mood)):
                    continue
                if not self.bank.vs.available():
                    applog.warn("app", "voice prep paused: VoiceStudio is offline (it "
                                       "continues when VoiceStudio is back)")
                    return
                what_ = f"{label} ({mood})" if mood else label
                applog.log("app", f"voice prep {i}/{n}: making {what_}")
                try:
                    with self.bank._background(voice_key(design)):
                        ok = self.bank.ensure_variant(design, mood) if mood \
                            else self.bank.get_profile(design)
                except Exception as e:                  # never kill the thread
                    ok = ""
                    applog.error("app", f"voice prep: {what_}: {e}")
                if self._live(gen):
                    self.on_progress(i, n)
                if ok:
                    made += 1
                    applog.log("app", f"voice prep {i}/{n}: {what_} ready")
                elif self._live(gen):
                    applog.warn("app", f"voice prep {i}/{n}: couldn't make {what_}")
            if self._live(gen):
                self.on_status(f"Voices ready: {made} made in quiet time")
                applog.log("app", f"voice prep done: {made} of {n} made")
        finally:
            self.running = False
            if gen == self._gen:                # a newer run reports for itself
                self.on_progress(0, 0)
