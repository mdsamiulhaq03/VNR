"""Voices made before they're needed, in quiet time.

A character's first line waits 10-20 s while their voice is made. With the game's script
known, the main cast (characters with MIN_LINES+ lines) and whoever speaks soon are made ahead,
while VoiceStudio has nothing else to do (VoiceStudioEngine.idle): the line being read
always goes first.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from . import applog
from .config import NARRATOR
from .text_clean import is_group_speaker, looks_wrong

MIN_LINES = 20        # the "main cast": characters with at least this many script lines


@dataclass
class Plan:
    name: str
    lines: int
    ids: list[str] = field(default_factory=list)       # their script line ids


def shown_as_someone_else(p: Plan, known: set[str], seen: set[str]) -> bool:
    """A character the script names one way but the game shows another (e.g. "MC", the
    player, shown as their chosen name): lines of theirs were already heard, yet the
    name isn't in the Cast. Making their voice ahead would only add a stray character."""
    return p.name not in known and any(i in seen for i in p.ids)


def _namer(script, speaker_tag, read_narrator, is_group):
    """tag -> (character name, effect); name "" = nobody (unreadable name, or the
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
    """({character: [line text]}, {character: [line ids]}) in script order.
    speaker_tag: "X (thinking)" -> ("X", effect). Lines said by several people at once
    ("Everybody", "Mia & Leo") are the narrator's: they never make a character.
    is_group: the game's own rule (Config.is_group); by default the name alone decides."""
    of = _namer(script, speaker_tag, read_narrator, is_group)
    texts: dict[str, list[str]] = {}
    ids: dict[str, list[str]] = {}
    for ln in script.lines:
        name, _fx = of(ln.tag)
        if name:
            texts.setdefault(name, []).append(ln.text)
            ids.setdefault(name, []).append(ln.id)
    return texts, ids


def plan(script, speaker_tag: Callable[[str], tuple[str, str]], read_narrator: bool,
         min_lines: int = MIN_LINES,
         is_group: Callable[[str], bool] | None = None) -> list[Plan]:
    """The characters worth a voice ahead, most lines first.
    speaker_tag: "X (thinking)" -> ("X", effect)."""
    texts, ids = lines_by_speaker(script, speaker_tag, read_narrator, is_group)
    out = []
    for name, items in texts.items():
        if len(items) < min_lines:
            continue
        out.append(Plan(name, len(items), ids[name]))
    out.sort(key=lambda p: (-p.lines, p.name))
    return out


UPCOMING = 40          # script lines looked at, ahead of the one being read


@dataclass
class Upcoming:
    name: str
    first_at: int                       # lines until they first speak (0 = the next line)
    tag: str = ""                       # the script's name for them (a Character variable)
    count: int = 0                      # their lines in the window


def upcoming(script, from_id: str, speaker_tag: Callable[[str], tuple[str, str]],
             read_narrator: bool, is_group: Callable[[str], bool] | None = None,
             n: int = UPCOMING) -> dict[str, Upcoming]:
    """Who speaks in the next n script lines after from_id, and how soon.
    Only a guess (menus and jumps go elsewhere), but the script's order is the best
    one there is. Narrator lines are left out: that voice is always ready."""
    idx = script._index().get(from_id)
    if idx is None:
        return {}
    of = _namer(script, speaker_tag, read_narrator, is_group)
    out: dict[str, Upcoming] = {}
    for i, ln in enumerate(script.lines[idx + 1: idx + 1 + n]):
        name, _fx = of(ln.tag)
        if not name or name == NARRATOR:
            continue
        u = out.get(name)
        if u is None:
            u = out[name] = Upcoming(name, i, tag=ln.tag)
        u.count += 1
    return out


def order(found: list[Plan], ahead: dict[str, Upcoming]) -> list[tuple[str, float]]:
    """Voices to make, best first, as (character, score).

    Score = how likely it is needed soon (1 for the very next line, fading with
    distance) x what it is worth, so a side character about to speak for the first time
    comes before the main cast."""
    most = max((p.lines for p in found), default=0) or 1
    by_name = {p.name: p for p in found}
    base: dict[str, float] = {}

    def best(key, score: float):
        if score > base.get(key, -1):
            base[key] = score

    for p in found:
        best(p.name, 10 * p.lines / most)
    for name, u in ahead.items():
        soon = 1.0 / (1.0 + u.first_at / 8.0)      # 1 now ... 0.17 at 40 lines
        imp = by_name[name].lines / most if name in by_name else 0.0
        best(name, 100 * soon + 10 * imp)
    return sorted(base.items(), key=lambda kv: (-kv[1], kv[0]))


class VoicePrep:
    """Runs the jobs (voices to make) on one thread in quiet time.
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

    def start(self, jobs: list[tuple[str, dict]], what: str = "") -> None:
        """jobs: (label, voice design) in order."""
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
        _label, design = job
        return bool(self.bank.cached(design))

    def _run(self, gen: int, todo: list, what: str) -> None:
        from .voices import voice_key
        self.running = True
        n = len(todo)
        applog.log("app", f"voice prep{f' ({what})' if what else ''}: {n} voice(s) to "
                          "make in quiet time")
        self.on_status(f"Preparing {n} voice{'s' if n != 1 else ''} in quiet time "
                       "(details: Settings → Logs)")
        made = 0
        self.on_progress(0, n)
        try:
            for i, (label, design) in enumerate(todo, 1):
                if not self._live(gen):
                    applog.log("app", "voice prep stopped")
                    return
                if self._done((label, design)):
                    continue
                if not self.bank.vs.available():
                    applog.warn("app", "voice prep paused: VoiceStudio is offline (it "
                                       "continues when VoiceStudio is back)")
                    return
                what_ = label
                applog.log("app", f"voice prep {i}/{n}: making {what_}")
                try:
                    with self.bank._background(voice_key(design)):
                        ok = self.bank.get_profile(design)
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
