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


def _namer(script, speaker_tag, read_narrator, is_group):
    """tag -> (character name, mood hint); name "" = nobody (unreadable name, or the
    narrator with narration off). Cached per tag."""
    is_group = is_group or is_group_speaker
    names: dict[str, tuple[str, str]] = {}

    def of(tag: str) -> tuple[str, str]:
        if tag not in names:
            if not tag:
                names[tag] = (NARRATOR, "") if read_narrator else ("", "")
            else:
                raw = (script.speaker(tag) or "").strip()
                if raw and is_group(raw):
                    names[tag] = (NARRATOR, "")
                else:
                    names[tag] = (speaker_tag(raw) if raw and not looks_wrong(raw)
                                  else ("", ""))
        return names[tag]
    return of


def lines_by_speaker(script, speaker_tag: Callable[[str], tuple[str, str]],
                     read_narrator: bool, is_group: Callable[[str], bool] | None = None):
    """({character: [(text, mood hint)]}, {character: [line ids]}) in script order.
    speaker_tag: "X (thinking)" -> ("X", hint). Lines said by several people at once
    ("Everybody", "Mia & Leo") are the narrator's: they never make a character.
    is_group: the game's own rule (Config.is_group); by default the name alone decides."""
    of = _namer(script, speaker_tag, read_narrator, is_group)
    texts: dict[str, list[tuple[str, str]]] = {}
    ids: dict[str, list[str]] = {}
    for ln in script.lines:
        name, hint = of(ln.tag)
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


UPCOMING = 40          # script lines looked at, ahead of the one being read
COMMON_MOODS = ("whisper", "happy", "sad", "angry")   # made for upcoming speakers, last
MAX_MOOD_JOBS = 12     # most mood clones queued in one run (each is a profile in VoiceStudio)


@dataclass
class Upcoming:
    name: str
    first_at: int                       # lines until they first speak (0 = the next line)
    tag: str = ""                       # the script's name for them (a Character variable)
    count: int = 0                      # their lines in the window
    moods: Counter = field(default_factory=Counter)    # moods those lines use


def upcoming(script, from_id: str, speaker_tag: Callable[[str], tuple[str, str]],
             read_narrator: bool, is_group: Callable[[str], bool] | None = None,
             n: int = UPCOMING) -> dict[str, Upcoming]:
    """Who speaks in the next n script lines after from_id, how soon, and in which moods.
    Only a guess (menus and jumps go elsewhere), but the script's order is the best
    one there is. Narrator lines are left out: that voice is always ready."""
    idx = script._index().get(from_id)
    if idx is None:
        return {}
    of = _namer(script, speaker_tag, read_narrator, is_group)
    out: dict[str, Upcoming] = {}
    for i, ln in enumerate(script.lines[idx + 1: idx + 1 + n]):
        name, hint = of(ln.tag)
        if not name or name == NARRATOR:
            continue
        u = out.get(name)
        if u is None:
            u = out[name] = Upcoming(name, i, tag=ln.tag)
        u.count += 1
        try:
            v = emotion.parse(ln.text, hint=hint).variant
        except Exception:
            v = ""
        if v:
            u.moods[v] += 1
    return out


def order(found: list[Plan], ahead: dict[str, Upcoming],
          max_moods: int = MAX_MOOD_JOBS) -> list[tuple[str, str, float]]:
    """Voices to make, best first, as (character, mood or "", score).

    Score = how likely it is needed soon (1 for the very next line, fading with
    distance) x what it is worth, so a side character about to speak for the first time
    comes before the main cast, and mood clones the next lines use come before the usual
    four (whisper, happy, sad, angry) made last for whoever speaks soon. Those guessed
    moods are capped at max_moods per run: each is another profile in VoiceStudio. The
    main cast's own moods (the ones their script lines use) are never capped."""
    most = max((p.lines for p in found), default=0) or 1
    by_name = {p.name: p for p in found}
    base: dict[str, float] = {}
    sure: dict[tuple[str, str], float] = {}        # moods the main cast's script uses
    guessed: dict[tuple[str, str], float] = {}     # moods the next lines / common ones

    def best(d: dict, key, score: float):
        if score > d.get(key, -1):
            d[key] = score

    for p in found:
        best(base, p.name, 10 * p.lines / most)
        for rank, m in enumerate(p.moods):
            best(sure, (p.name, m), 1.0 - 0.01 * rank + p.lines / most * 0.5)
    for name, u in ahead.items():
        soon = 1.0 / (1.0 + u.first_at / 8.0)      # 1 now ... 0.17 at 40 lines
        imp = by_name[name].lines / most if name in by_name else 0.0
        best(base, name, 100 * soon + 10 * imp)
        for m, k in u.moods.items():
            best(guessed, (name, m), 50 * soon + 5 * k)
        for m in COMMON_MOODS:
            best(guessed, (name, m), 5 * soon)
    for key in sure:                               # already counted as sure
        guessed.pop(key, None)
    out = [(n, "", sc) for n, sc in sorted(base.items(), key=lambda kv: (-kv[1], kv[0]))]
    # moods: the next lines' first (score), the main cast's script moods interleaved by
    # their own score; guessed ones are cut at max_moods
    cut = sorted(guessed.items(), key=lambda kv: (-kv[1], kv[0]))[:max_moods]
    both = list(sure.items()) + cut
    both.sort(key=lambda kv: (-kv[1], kv[0]))
    return out + [(n, m, sc) for (n, m), sc in both]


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
