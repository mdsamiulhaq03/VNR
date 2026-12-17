"""Background worker: receives lines, synthesizes them sentence by sentence, plays them.

- Every sentence of a line uses the same *cloned* VoiceStudio voice (VoiceBank), so
  the voice never changes after a full stop.
- The first sentence starts playing while later ones are still being synthesized.
- A newer line always wins: it cuts off playback and stops waiting on older work.
- If VoiceStudio fails, a Windows voice of the same gender is used.
- *Stage directions* are never spoken (app/directions.py).
"""
from __future__ import annotations

import contextlib
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from . import applog, directions, latency, profiling, prosody, voices
from .text_clean import split_sentences
from .audio_cache import DiskCache
from .tts.base import TTSCancelled, TTSEngine, TTSError
from .tts.breaker import DOWN, Breaker
from .tts.sapi_fallback import PREFIX as SAPI_PREFIX
from .tts.sapi_fallback import pitch_for


@dataclass
class Line:
    game: str
    speaker: str
    text: str
    char: dict = field(default_factory=dict)     # character record (voice_override etc.)
    language: str = ""                           # ISO 639-1, e.g. "en"
    design: dict = field(default_factory=dict)   # effective voice design (app/voices.py)
    effect: str = ""                             # "phone" / "radio" / "thought" sound, "" = none
    uid: int = 0                                 # tells this line's sentences apart
    heard: tuple = ()                            # PlayLog ids marked heard once it plays
    speed_mult: float = 1.0                      # e.g. a line the player has heard before
    inner: bool = False                          # a thought sounds like one (effects.thought)


Attempt = tuple[TTSEngine, str, dict]            # engine, voice id, synth options
_ABANDONED = object()
_LATE = object()          # a request missed its deadline (it keeps running in the background)

# OmniVoice takes about the same time per request whatever the length (measured: "Yes."
# 2.7 s, one sentence 3.0 s, four sentences 3.2 s at Best on an RTX 3060 Ti). So a line
# is made in as few requests as possible: its first sentence alone (it starts playing
# soonest, at quick-start quality), then everything after it in one request.
FIRST_MIN = 25        # a first sentence shorter than this ("Wait.") takes the next one along
CHUNK_MAX = 280       # longest text per request (~15 s of speech)


def chunks(parts: list[str]) -> list[list[int]]:
    """The sentences of a line grouped into requests: [[0], [1, 2, 3]] etc."""
    if not parts:
        return []
    first = [0]
    while len(first) < len(parts) - 1 and len(" ".join(parts[i] for i in first)) < FIRST_MIN:
        first.append(len(first))
    out, cur, size = [first], [], 0
    for i in range(len(first), len(parts)):
        n = len(parts[i]) + (1 if cur else 0)
        if cur and size + n > CHUNK_MAX:
            out.append(cur)
            cur, size = [], 0
            n = len(parts[i])
        cur.append(i)
        size += n
    if cur:
        out.append(cur)
    return out


def _char_speed(line: "Line") -> float:
    """A character's own speed (Cast page: some talk faster or slower), 1.0 by default."""
    try:
        return max(0.5, min(2.0, float((line.char or {}).get("speed") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _voice_speed(line: "Line") -> float:
    """The voice's own pace (a preset can talk slower or faster), 1.0 by default."""
    try:
        return max(0.7, min(1.3, float((line.design or {}).get("speed") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _char_volume(line: "Line") -> float:
    """A character's own volume (Cast page), 1.0 by default."""
    try:
        return max(0.1, min(2.0, float((line.char or {}).get("volume") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _voice_volume(line: "Line") -> float:
    """The voice's own volume (Voices page: every character using it), 1.0 by default."""
    try:
        return max(0.3, min(2.0, float((line.design or {}).get("volume") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _with_volume(fx, vol: float):
    """The sound effect (or none) followed by the character's volume."""
    if abs(vol - 1.0) < 1e-3:
        return fx
    import numpy as np

    def apply(data, sr):
        out = fx(data, sr) if fx is not None else data
        return np.clip(np.asarray(out, dtype=np.float32) * vol, -1.0, 1.0)
    return apply


def _join(parts: list[str], idx: list[int]) -> str:
    return " ".join(parts[i] for i in idx)


class SpeechQueue:
    def __init__(self, primary: TTSEngine, fallback: TTSEngine | None, player,
                 speed_getter: Callable[[], float] = lambda: 1.0,
                 on_status: Callable[[str], None] = lambda s: None,
                 bank=None, cache_size: int = 256):
        self.primary = primary
        self.fallback = fallback
        self.player = player
        self.bank = bank
        self.retakes = {}                  # (game, speaker, text) -> take number
        self.expression_tags: set[str] = set()       # filled from VoiceStudio at startup
        self.on_done: Callable[[Line], None] = lambda line: None   # line fully played
        # What to do when VoiceStudio is slow or down: "sapi" (a Windows voice for the line,
        # then back when VoiceStudio is), "wait" (keep waiting) or "skip" (say nothing).
        self.shape_text: Callable[[], bool] = lambda: True   # app/prosody.py on the spoken text
        self.fallback_mode: Callable[[], str] = lambda: "sapi"
        # takes kept on disk between sessions (app/audio_cache.py); None = off
        self.disk: DiskCache | None = None
        # is this clone id a main-cast voice? Their takes are the last to leave the disk
        self.is_pinned: Callable[[str], bool] = lambda voice: False
        self.breaker = Breaker()
        self.breaker.on_change = self._breaker_changed
        # first audio of a line handed to the player (playback has started)
        self.on_start: Callable[[Line], None] = lambda line: None
        # a clip was made by an engine (not from a cache): engine -> None (any thread)
        self.on_made: Callable[[object], None] = lambda engine: None
        # Steps for a line's FIRST sentence (e.g. 8 = fast) so the voice starts sooner;
        # None = same quality as the rest.
        self.quick_steps: Callable[[], int | None] = lambda: None
        self._inflight: dict[tuple, threading.Event] = {}
        # Cache counters for diagnostics: lines found ready ("hit"), made on the spot
        # ("made"), prefetches made/found, waits that joined a request in flight,
        # evictions.
        self.stats: Counter = Counter()
        self._wanted: dict[tuple, int] = {}    # in-flight keys a line is waiting for
        self.speed_getter = speed_getter
        self.on_status = on_status
        self._cache: OrderedDict[tuple, bytes] = OrderedDict()
        self._cache_size = cache_size
        self._cache_bytes = 0
        self.cache_budget = 24 * 1024 * 1024   # ~8 minutes of speech: replays, prefetches
        self._cache_lock = threading.Lock()
        self._cond = threading.Condition()
        self._pending: Line | None = None
        self._gen = 0
        self.last: Line | None = None
        # The sentences each recent line is spoken as (uid -> list), so the screen can
        # highlight the one playing (the player reports (uid, index, count) tags).
        self.sentences: OrderedDict[int, list[str]] = OrderedDict()
        self._stop = False
        # Prefetches: each belongs to an epoch; cancel_prefetch() starts a new one and
        # every request of an older epoch not sent yet is dropped (skipping, stop).
        self._pf_epoch = 0
        self._pf_live = 0                      # prefetch threads still running
        self._pf_lock = threading.Lock()
        self.dropped = 0                       # requests dropped unsent (perf log)
        # perf hook: on_timing(uid, stage, ms) — "tts" (first audio ready), "queue"
        self.on_timing: Callable[[int, str, float], None] = lambda uid, stage, ms: None
        self._thread = threading.Thread(target=self._run, name="speech", daemon=True)
        self._thread.start()

    MAX_PREFETCH = 6       # more guesses than this at once are not made (skipping)

    def say(self, line: Line) -> None:
        """Speak this line now: whatever plays stops, and older lines are forgotten
        (only the newest pending line is kept)."""
        with self._cond:
            self._gen += 1
            self._pending = line
            self._cond.notify_all()
        self.player.stop()

    def replay(self) -> None:
        if self.last:
            self.say(self.last)

    # A new take of a line ("make this line again"): its clone requests get another seed,
    # so the same voice says it differently; the line keeps that take for the session.
    retakes: dict

    def retake(self) -> int:
        """Make the last line's voice again and play it. Returns its take number (0 =
        there's no line)."""
        line = self.last
        if line is None:
            return 0
        key = (line.game, line.speaker, line.text)
        n = self.retakes.get(key, 0) + 1
        self.retakes[key] = n
        while len(self.retakes) > 200:
            self.retakes.pop(next(iter(self.retakes)))
        self.say(line)
        return n

    def _with_take(self, line: Line, plan: list[Attempt]) -> list[Attempt]:
        """The plan with this line's take seed on its clone requests (none: unchanged).
        A designed voice ("default") keeps its seed: that seed is the voice itself."""
        take = self.retakes.get((line.game, line.speaker, line.text), 0)
        if not take:
            return plan
        return [(e, v, {**o, "seed": 1000 + take * 7919})
                if e is self.primary and v != "default" else (e, v, o) for e, v, o in plan]

    def stop(self) -> None:
        with self._cond:
            self._gen += 1
            self._pending = None
            self._cond.notify_all()
        self.player.stop()
        self.cancel_prefetch()

    def clear_cache(self) -> None:
        """Forget every voice clip kept in memory (Settings > Data & performance)."""
        with self._cache_lock:
            self._cache.clear()
            self._cache_bytes = 0

    def cancel_prefetch(self) -> None:
        """Drop every prefetch request not sent yet (the line it guessed is gone)."""
        with self._pf_lock:
            self._pf_epoch += 1

    @property
    def prefetching(self) -> int:
        return self._pf_live

    def shutdown(self, wait: float = 0.0) -> None:
        """Stop for good. wait: seconds to let the speech thread finish (on exit, so it
        never feeds a closed audio stream); it never waits for VoiceStudio itself."""
        with self._cond:
            self._stop = True
            self._gen += 1
            self._cond.notify_all()
        self.player.stop()
        t = getattr(self, "_thread", None)
        if wait > 0 and t is not None and t is not threading.current_thread():
            t.join(wait)

    # ---- routing ----
    # "Use Windows voices for now" (VoiceStudio offline): this session only, cleared when
    # VoiceStudio is back. Lines then go straight to SAPI, no waiting on VoiceStudio.
    prefer_sapi = False

    def attempts(self, line: Line, profile_id: str = "") -> list[Attempt]:
        rec = line.char or {}
        d = line.design or rec
        override = rec.get("voice_override") or ""
        sapi_try: Attempt | None = None
        if self.fallback is not None:
            if override.startswith(SAPI_PREFIX):
                sapi_try = (self.fallback, override, {})
            else:
                voice = getattr(self.fallback, "voice_for_gender", lambda g, s: "")(
                    d.get("gender", ""), d.get("seed", 0))
                sapi_try = (self.fallback, voice, {"pitch": pitch_for(d)})
        if override.startswith(SAPI_PREFIX) or (self.prefer_sapi and sapi_try):
            return [sapi_try] if sapi_try else []

        lang = {"language": line.language} if line.language else {}
        design = {"instruct": voices.instruct(d), "seed": d.get("seed"), **lang}
        out: list[Attempt] = []
        if override.startswith("vs:"):
            out.append((self.primary, override[3:], lang))
        else:
            if profile_id:
                out.append((self.primary, profile_id, lang))
            out.append((self.primary, "default", design))   # only if the clone failed
        if sapi_try:
            out.append(sapi_try)
        return out

    # ---- worker ----
    def _run(self) -> None:
        # The Windows voices' list (each line's fallback voice is picked from it): read
        # now, on this thread, instead of on the first line (~150 ms of COM).
        load = getattr(self.fallback, "voices", None)
        if load is not None:
            try:
                load()
            except Exception:
                pass
        while True:
            with self._cond:
                while self._pending is None and not self._stop:
                    self._cond.wait()
                if self._stop:
                    return
                line, gen, self._pending = self._pending, self._gen, None
            hold = getattr(self.primary, "line_coming", None)
            held = contextlib.ExitStack()
            if hold is not None:             # (see VoiceStudioEngine.line_coming)
                held.enter_context(hold())
            try:
                self._say_line(line, gen, held.close)
            finally:
                held.close()

    def _say_line(self, line: Line, gen: int, release: Callable[[], None]) -> None:
        """Speak one line taken up by _run. release(): background requests may go again
        (called once the line's first request is made)."""
        self.last = line
        t_line = time.monotonic()
        latency.mark("queue")                  # the worker has taken the line up
        if profiling.ON:
            profiling.event("q_take", uid=line.uid, who=line.speaker)
        d = self.direct(line)
        if not d.spoken:                 # only stage directions: nothing to say
            release()
            self._wait_played(line, gen)
            return
        speed = (self.speed_getter() * _char_speed(line) * _voice_speed(line)
                 * (line.speed_mult or 1.0))
        override = (line.char or {}).get("voice_override") or ""

        profile_id = ""
        if self.bank is not None and line.design and not override \
                and not self.prefer_sapi and self.primary.available():
            profile_id = self.bank.cached(line.design)
            if not profile_id and self.bank.enabled():
                self.on_status(f"Preparing {line.design.get('label')}'s voice (first time "
                               "only)…")
                r = self._abandonable(lambda: self.bank.get_profile(line.design), gen)
                if r is _ABANDONED:
                    return
                profile_id = r or ""
                if not profile_id and self.bank.enabled() and r is not None:
                    self.on_status("Couldn't prepare a stable voice: using the designed "
                                   "voice (it may vary between sentences)")
        plan = self._with_take(line, self.attempts(line, profile_id))

        finished = True
        started = False
        quick = self.quick_steps()
        parts = split_sentences(d.spoken)
        applog.log("speech", f"line {line.uid} {line.speaker or 'narrator'}: "
                             f"{len(parts)} sentence(s) in {len(chunks(parts))} request(s), "
                             f"voice {plan[0][1] if plan else '?'}  "
                             f"{applog.short(d.spoken, 60)!r}")
        self.sentences[line.uid] = parts
        if profiling.ON:
            profiling.event("prep", uid=line.uid, chunks=len(chunks(parts)),
                            chars=len(d.spoken), sentences=len(parts),
                            profile=bool(profile_id))
        while len(self.sentences) > 20:
            self.sentences.popitem(last=False)
        from .audio import effects
        thought = d.thought or line.effect == "thought"
        base = None if line.effect == "thought" else effects.get(line.effect)
        if line.inner and thought:                   # an inner voice: softer, a light echo
            base = effects.chain(effects.thought, base)
        fx = _with_volume(base, min(2.0, _char_volume(line) * _voice_volume(line)))
        for c, idx in enumerate(chunks(parts)):
            if gen != self._gen:
                finished = False
                break
            steps = quick if c == 0 else None
            how: list = []
            text = _join(parts, idx)
            if profiling.ON:
                profiling.event("chunk_req", uid=line.uid, c=c, chars=len(text),
                                steps=steps)
            audio = self._make(plan, text, speed, steps, how, gen)
            if c == 0:
                release()                    # its first request is made: the hold ends
            if profiling.ON:
                profiling.event("chunk_got", uid=line.uid, c=c, how=how[0] if how else "",
                                ok=audio is not _ABANDONED and audio is not None)
            if c == 0:
                latency.mark("voice", how[0] if how else "")
                if audio is not _ABANDONED and audio is not None:
                    try:
                        self.on_timing(line.uid, "tts",
                                       (time.monotonic() - t_line) * 1000)
                    except Exception:
                        pass
            if audio is _ABANDONED or audio is None:
                finished = audio is None          # a failed line still counts as done
                break
            with self._cond:
                if gen != self._gen:     # a newer line arrived meanwhile
                    finished = False
                    break
                try:
                    t_post = time.perf_counter() if profiling.ON else 0.0
                    self._enqueue(audio, line.uid, idx, parts, fx)
                    if profiling.ON:
                        profiling.event("post", uid=line.uid, c=c,
                                        ms=(time.perf_counter() - t_post) * 1000)
                except TypeError:        # a player without tags (older / test players)
                    self.player.enqueue_bytes(audio)
                except Exception as e:   # bad audio / no output device
                    self.on_status(f"Playback error: {e}")
                    break
            if not started:
                started = True
                try:
                    self.on_start(line)
                except Exception:
                    pass
        if finished:
            self._wait_played(line, gen)


    def _enqueue(self, audio: bytes, uid: int, idx: list[int], parts: list[str], fx) -> None:
        """Queue one request's audio, tagged per sentence (uid, index, count) so the
        screen can highlight the one playing. fx: the phone / radio sound or None (the
        cache keeps the clean audio)."""
        n = len(parts)
        split = getattr(self.player, "enqueue_parts", None)
        if len(idx) > 1 and split is not None:
            split(audio, [(uid, i, n) for i in idx], [len(parts[i]) for i in idx], fx)
        elif fx is None:
            self.player.enqueue_bytes(audio, (uid, idx[0], n))
        else:
            self.player.enqueue_bytes(audio, (uid, idx[0], n), fx)

    # ---- stage directions ----
    def direct(self, line: Line) -> directions.Cleaned:
        """The line with stage directions removed."""
        d = directions.clean(line.text)
        if d.spoken and getattr(self, "shape_text", lambda: True)():
            d.spoken = prosody.shape(d.spoken)     # how it is said; History keeps the text
        return d

    def _breaker_changed(self, old: str, new: str) -> None:
        applog.log("speech", f"VoiceStudio breaker: {old} -> {new}")
        if new == DOWN:
            self.on_status("VoiceStudio isn't answering: lines use "
                           + ("a Windows voice" if self.fallback_mode() == "sapi"
                              else "no voice") + " until it is back")
        elif old == DOWN:
            self.on_status("VoiceStudio is back")

    def _make(self, plan: list[Attempt], text: str, speed: float, steps: int | None,
              how: list, gen: int):
        """One request's audio, through the circuit breaker (app/tts/breaker.py): a
        VoiceStudio that misses its deadline or fails twice in a row stops holding the
        line up; a Windows voice speaks it (or nothing, per fallback_mode) until the
        server answers again. Returns audio, None (nothing to play) or _ABANDONED."""
        prim = [a for a in plan if a[0] is self.primary]
        rest = [a for a in plan if a[0] is not self.primary]
        mode = self.fallback_mode()
        if not prim or mode == "wait":
            return self._abandonable(
                lambda: self._synth_any(plan, text, speed, steps, how), gen, cancel=True)
        down = not self.breaker.allow(self.primary.available)
        r = None
        if not down:
            deadline = self.breaker.deadline(len(text)) if mode == "sapi" and rest else None
            r = self._abandonable(
                lambda: self._synth_any(prim, text, speed, steps, how, report=False),
                gen, cancel=True, deadline=deadline)
            if r is _ABANDONED:
                return r
            if r is not _LATE and r is not None:
                if how != ["ready"]:             # a cache hit says nothing of the server
                    self.breaker.success()
                return r
            if gen != self._gen or self._stop:   # cancelled (a newer line), not a failure
                return _ABANDONED
            self.breaker.failure()
            applog.warn("speech", "VoiceStudio " + ("missed its deadline" if r is _LATE
                                                    else "failed") + f": {applog.short(text, 50)!r}")
        if mode == "skip" or not rest:
            return None
        if gen != self._gen:
            return _ABANDONED
        if not down:
            self.on_status("VoiceStudio is slow: using a Windows voice for this line")
        return self._synth_any(rest, text, speed, steps, how)

    def _wait_played(self, line: Line, gen: int) -> None:
        """Tell on_done once the line has fully played (used for auto-advance)."""
        playing = getattr(self.player, "is_playing", lambda: False)
        with self._cond:
            while gen == self._gen and not self._stop and \
                    (playing() or getattr(self.player, "paused", False)):
                self._cond.wait(0.1)
            if gen != self._gen or self._stop:
                return
        try:
            self.on_done(line)
        except Exception:
            pass

    def _abandonable(self, fn: Callable, gen: int, cancel: bool = False,
                     deadline: float | None = None):
        """Run fn in a helper thread; stop waiting as soon as a newer line arrives
        (the work itself finishes in the background, e.g. a voice still gets saved).
        cancel: requests fn makes that are still waiting for VoiceStudio once a newer
        line arrived are dropped instead of sent (a skipped line's speech would only
        hold up the new line's). deadline: seconds to wait at most; then _LATE is returned
        and fn runs on; if it then succeeds, the breaker hears of it."""
        box: dict = {}
        done = threading.Event()
        t_end = None if deadline is None else time.monotonic() + deadline
        when = getattr(self.primary, "cancel_when", None) if cancel else None

        def job():
            try:
                if when is not None:
                    with when(lambda: gen != self._gen or self._stop):
                        box["r"] = fn()
                else:
                    box["r"] = fn()
            except TTSCancelled:
                pass                    # a newer line took over: nothing to report
            except Exception as e:      # never kill the worker
                applog.error("speech", f"{type(e).__name__}: {e}")
                self.on_status(f"Speech error: {e}")
            finally:
                done.set()
                if box.get("late") and box.get("r") is not None:
                    self.breaker.success()      # it answered, just not in time
                    applog.log("speech", "VoiceStudio answered late; the take is cached")
                with self._cond:
                    self._cond.notify_all()

        threading.Thread(target=job, daemon=True).start()
        with self._cond:
            while not done.is_set() and gen == self._gen and not self._stop:
                if t_end is not None and time.monotonic() >= t_end:
                    box["late"] = True
                    if done.is_set():             # finished this very moment
                        box["late"] = False
                        break
                    return _LATE
                self._cond.wait(0.2)
        if not done.is_set() or gen != self._gen:
            return _ABANDONED
        return box.get("r")

    # ---- prefetch ----
    def prefetch(self, line: Line, background: bool = False, whole: bool = False,
                 stale: Callable[[], bool] | None = None, tier: str = "",
                 on_state: Callable[[str], None] | None = None) -> None:
        """Start making the first sentence of a line that is probably coming (the OCR is
        still confirming it, or it's the next line of the game's script). Nothing is
        played; say() later finds the audio ready, or waits for this request instead of
        sending a second one. background: a guess, so it waits for the line being read.
        whole: make every request of the line, not just the first. stale: once true, the
        requests not sent yet are dropped (the guess was wrong). tier: "bg" (= background)
        or "idle" (only while VoiceStudio has nothing else to do). on_state (any thread):
        "queued", then "ready" / "dropped" / "failed"; "no voice" when the character's
        voice isn't made yet; "making" when its request reaches VoiceStudio (one at a
        time: the others wait); nothing when no request is sent at all."""
        def state(s: str):
            if on_state is not None:
                try:
                    on_state(s)
                except Exception:
                    pass
        if self.primary is None:
            return
        # Never block the caller (the UI thread) on a /health request.
        avail = getattr(self.primary, "available_nowait", None) or self.primary.available
        if not avail():
            return
        if not self.breaker.accepting_prefetch():
            return                                   # VoiceStudio is down: no guesses
        if self._pf_live >= self.MAX_PREFETCH and tier != "line":
            return                                   # skipping: guesses pile up
        override = (line.char or {}).get("voice_override") or ""
        if override.startswith(SAPI_PREFIX):
            state("ready")
            return                                   # Windows voices are instant anyway
        d = self.direct(line)
        profile_id = ""
        if self.bank is not None and line.design and not override:
            profile_id = self.bank.cached(line.design)
            if not profile_id and self.bank.enabled():
                state("no voice")
                return                               # its voice isn't made yet
        attempt = next((a for a in self.attempts(line, profile_id)
                        if a[0] is self.primary), None)
        sentences = split_sentences(d.spoken) if d.spoken else []
        if attempt is None or not sentences:
            return
        engine, voice, opts = attempt
        groups = chunks(sentences)
        quick = self.quick_steps()
        # Exactly what _run sends: the first request at quick-start steps, the rest at
        # full quality, so say() finds each one ready.
        jobs = [self._prepared(engine, opts, _join(sentences, g), quick if c == 0 else None)
                for c, g in enumerate(groups if whole else groups[:1])]
        # (the same speed _run asks for, a heard-before line's faster pace included, or
        # the line would find nothing made ahead under its key)
        speed = (self.speed_getter() * _char_speed(line) * _voice_speed(line)
                 * (line.speed_mult or 1.0))

        tier = tier or ("bg" if background else "")
        if tier != "idle":
            latency.mark("prefetch")
        if profiling.ON:
            profiling.event("pf_start", who=line.speaker, tier=tier or "line",
                            jobs=len(jobs), chars=len(d.spoken),
                            speed_mult=line.speed_mult)
        block = {"bg": getattr(engine, "background", None),
                 "idle": getattr(engine, "idle", None)}.get(tier)
        when = getattr(engine, "cancel_when", None)
        cur: dict = {"key": None}
        # A line said while this request still waits its turn needs it now: it then
        # goes like a line (see _synth).
        urgent = lambda: cur["key"] in self._wanted      # noqa: E731
        epoch = self._pf_epoch

        def gone() -> bool:
            """Drop it unsent: prefetches were cancelled (skipping / stop) or the
            caller's guess went stale; never while a line waits for this request."""
            if urgent():
                return False
            if epoch != self._pf_epoch or self._stop:
                return True
            return bool(stale is not None and stale())

        def job():
            try:
                with contextlib.ExitStack() as stack:
                    if block is not None:
                        try:
                            stack.enter_context(block(urgent=urgent))
                        except TypeError:                # an engine without urgency
                            stack.enter_context(block())
                    if when is not None:
                        stack.enter_context(when(gone))
                    sent = getattr(engine, "when_sent", None)
                    if sent is not None:          # "making" only once VoiceStudio has it
                        stack.enter_context(sent(lambda: state("making")))
                    for say, o in jobs:
                        if self._stop or gone():
                            self.dropped += 1
                            state("dropped")
                            return
                        cur["key"] = self._key(engine, voice, o, say, speed)
                        try:
                            self._synth(engine, voice, o, say, speed)
                        except TTSCancelled:
                            self.dropped += 1
                            state("dropped")
                            return                   # the guess was wrong: stop here
                        except Exception:
                            state("failed")
                            return                   # say() will retry and report
                    state("ready")
            finally:
                with self._pf_lock:
                    self._pf_live -= 1
        with self._pf_lock:
            self._pf_live += 1
        state("queued")
        threading.Thread(target=job, name="prefetch", daemon=True).start()

    def _prepared(self, engine: TTSEngine, opts: dict, text: str,
                  steps: int | None) -> tuple[str, dict]:
        """Text and options exactly as sent to the engine (so prefetch and say() match)."""
        say = text
        if engine is self.primary:
            if self.expression_tags:
                say = directions.add_tags(text, self.expression_tags)
            if steps:
                opts = {**opts, "steps": steps}
        else:
            say = directions.strip_tags(text)           # a Windows voice would read "[sigh]"
        return say, opts

    def _synth_any(self, plan: list[Attempt], text: str, speed: float,
                   steps: int | None = None, how: list | None = None,
                   report: bool = True) -> bytes | None:
        last_err = None
        for i, (engine, voice, opts) in enumerate(plan):
            if engine is self.primary and not engine.available():
                last_err = "VoiceStudio is offline"
                continue
            say, opts = self._prepared(engine, opts, text, steps)
            try:
                audio = self._synth(engine, voice, opts, say, speed, how)
                if i > 0 and engine is self.fallback and engine is not plan[0][0]:
                    self.on_status(f"{last_err or 'VoiceStudio failed'}: using a Windows voice")
                return audio
            except TTSCancelled:
                raise                            # not a failure: don't try a Windows voice
            except TTSError as e:
                last_err = str(e)
        if report:
            self.on_status(f"TTS error: {last_err}")
            applog.error("speech", f"no voice for {applog.short(text, 50)!r}: {last_err}")
        return None

    @staticmethod
    def _key(engine: TTSEngine, voice: str, opts: dict, text: str, speed: float) -> tuple:
        tag = getattr(engine, "cache_tag", None)
        return (engine.name, tag() if callable(tag) else (), voice,
                tuple(sorted(opts.items())), round(speed, 2), text)

    # VoiceStudio (OmniVoice) is asked for at most this speed; anything faster
    # is done on the finished audio (app/audio/stretch.py, same pitch). Asked for 1.5x,
    # OmniVoice squeezes the line too short and loses words (measured: a 1.5x line came
    # out unintelligible, the same line at 1.1x + stretch was word-perfect).
    ENGINE_MAX_SPEED = 1.1

    def _engine_synth(self, engine: TTSEngine, text: str, voice: str, speed: float,
                      opts: dict) -> bytes:
        if speed > self.ENGINE_MAX_SPEED and engine is not self.fallback:
            audio = engine.synth(text, voice, self.ENGINE_MAX_SPEED, **opts)
            from .audio.stretch import stretch_wav
            try:
                return stretch_wav(audio, speed / self.ENGINE_MAX_SPEED)
            except Exception as e:                 # never lose the line over this
                applog.warn("speech", f"time-stretch failed ({e}): normal speed")
                return audio
        return engine.synth(text, voice, speed, **opts)

    def _disk_get(self, engine: TTSEngine, key: tuple) -> bytes | None:
        if self.disk is None or engine is not self.primary:
            return None                          # (a Windows voice is instant anyway)
        try:
            if profiling.ON:
                t0 = time.perf_counter()
                got = self.disk.get(key)
                profiling.event("disk_get", ms=(time.perf_counter() - t0) * 1000,
                                hit=got is not None)
                return got
            return self.disk.get(key)
        except Exception as e:                   # the disk never stops a line
            applog.warn("speech", f"saved takes unavailable: {e}")
            return None

    def _disk_put(self, engine: TTSEngine, key: tuple, audio: bytes, voice: str) -> None:
        if self.disk is None or engine is not self.primary:
            return
        try:
            t0 = time.perf_counter() if profiling.ON else 0.0
            self.disk.put(key, audio, pin=bool(self.is_pinned(voice)))
            if profiling.ON:
                profiling.event("disk_put", ms=(time.perf_counter() - t0) * 1000,
                                kb=len(audio) // 1024)
        except Exception as e:
            applog.warn("speech", f"couldn't save a take: {e}")

    def set_disk_limit(self, mb: int, root=None) -> None:
        """Saved takes: size limit in MB (0 = off). root: folder, on first use."""
        if mb <= 0:
            self.disk = None
        elif self.disk is None:
            if root is not None:
                self.disk = DiskCache(root, mb)
        else:
            self.disk.set_limit(mb)

    def _synth(self, engine: TTSEngine, voice: str, opts: dict, text: str,
               speed: float, how: list | None = None) -> bytes:
        """how (optional) gets "ready" / "waited for prefetch" / "made now"."""
        key = self._key(engine, voice, opts, text, speed)
        note = "ready"
        while True:
            with self._cache_lock:
                if key in self._cache:
                    self._cache.move_to_end(key)
                    self.stats["hit" if how is not None else "prefetch_hit"] += 1
                    if note != "ready":
                        self.stats["joined"] += 1
                    if how is not None:
                        how.append(note)
                        applog.log("speech", f"{note}: {applog.short(text, 50)!r}")
                    return self._cache[key]
                busy = self._inflight.get(key)
                if busy is None:                 # nobody is making it: we do
                    busy = self._inflight[key] = threading.Event()
                    self.stats["made" if how is not None else "prefetch_made"] += 1
                    if how is not None:
                        how.append("made now")
                    break
            note = "waited for prefetch"
            # Same request already made ahead: wait for it. A line (not another
            # prefetch) marks it wanted, so a prefetch still queued goes like a line.
            want = how is not None
            if want:
                with self._cache_lock:
                    self._wanted[key] = self._wanted.get(key, 0) + 1
            try:
                busy.wait(120)
            finally:
                if want:
                    with self._cache_lock:
                        n = self._wanted.get(key, 1) - 1
                        if n > 0:
                            self._wanted[key] = n
                        else:
                            self._wanted.pop(key, None)
            with self._cache_lock:
                if key not in self._cache and self._inflight.get(key) is busy:
                    self._inflight.pop(key, None)    # it hung: make it ourselves
        try:
            audio = self._disk_get(engine, key)
            if audio is not None:
                if how:
                    how[-1] = "ready"           # not the server's doing (the breaker)
                self.stats["disk_hit"] += 1
                applog.log("speech", f"from disk: {applog.short(text, 50)!r}")
            else:
                audio = self._engine_synth(engine, text, voice, speed, opts)
                self._disk_put(engine, key, audio, voice)
                try:
                    self.on_made(engine)
                except Exception:
                    pass
            with self._cache_lock:
                old = self._cache.pop(key, None)
                self._cache_bytes -= len(old) if old else 0
                self._cache[key] = audio
                self._cache_bytes += len(audio)
                # Oldest out first, by count and by size (a cached line is its WAV:
                # ~50 KB per second of speech).
                while len(self._cache) > 1 and (len(self._cache) > self._cache_size
                                                or self._cache_bytes > self.cache_budget):
                    self._cache_bytes -= len(self._cache.popitem(last=False)[1])
                    self.stats["evicted"] += 1
            return audio
        finally:
            with self._cache_lock:
                self._inflight.pop(key, None)
            busy.set()
