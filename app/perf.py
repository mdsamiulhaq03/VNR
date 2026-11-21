"""Per-line performance log (Settings → Logs → Performance).

One entry per line that reaches the app: how it was handled (spoken / skipped), how
long the UI thread spent on it, OCR and TTS times, the VoiceStudio queue and how many
requests were dropped unsent. Plus "UI stall" entries when the UI thread was blocked
(a watchdog timer that should fire every 100 ms came late).

Lines are cheap dicts kept per uid until their TTS time arrives (or a newer line
replaces them), then written through applog under the source "perf".
"""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from collections import Counter, OrderedDict

from . import applog

_lock = threading.Lock()
_open: "OrderedDict[int, dict]" = OrderedDict()
counters = {"lines": 0, "spoken": 0, "skipped": 0, "stalls": 0, "emotion_runs": 0}


def _fmt(uid: int, d: dict) -> str:
    parts = [f"line {uid}", d.get("how", "?")]
    for k, label in (("gap", "gap"), ("ui", "ui"), ("ocr", "ocr"), ("tts", "tts")):
        if k in d:
            parts.append(f"{label} {d[k]:.0f}ms")
    for k in ("queue", "prefetch", "dropped"):
        if k in d:
            parts.append(f"{k} {d[k]}")
    if d.get("emotion") is not None:
        parts.append("emotion " + ("on" if d["emotion"] else "off"))
    return "  ".join(parts)


def line(uid: int, **fields) -> None:
    """Start (or add to) a line's entry. how="spoken" waits for its TTS time; any
    other entry is written at once."""
    counters["lines"] += 1
    how = fields.get("how", "")
    if how.startswith("skip"):
        counters["skipped"] += 1
    elif how == "spoken":
        counters["spoken"] += 1
    with _lock:
        _open[uid] = dict(fields)
        if how != "spoken":
            d = _open.pop(uid)
            applog.log("perf", _fmt(uid, d))
        while len(_open) > 8:                 # never got audio (stopped, replaced)
            old_uid, d = _open.popitem(last=False)
            d["how"] = d.get("how", "") + " (cut off)"
            applog.log("perf", _fmt(old_uid, d))


def timing(uid: int, stage: str, ms: float, **more) -> None:
    """A later measurement of a line (e.g. tts from the speech thread): writes it."""
    with _lock:
        d = _open.pop(uid, None)
    if d is None:
        return
    d[stage] = ms
    d.update(more)
    applog.log("perf", _fmt(uid, d))


def stall(ms: float, where: str = "") -> None:
    counters["stalls"] += 1
    recent_stalls.append((time.time(), round(ms), where))
    del recent_stalls[:-50]
    applog.warn("perf", f"UI stall {ms:.0f}ms (the window didn't respond)"
                        + (f" in {where}" if where else ""))


recent_stalls: list[tuple[float, int, str]] = []      # (time, ms, where) for diagnostics

_APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _where(frame) -> str:
    """The app's own innermost frames of a stack, e.g.
    'ui.main_window._refresh_ready:3364 < ui.main_window._on_ready:183'."""
    stack = traceback.extract_stack(frame)
    ours = [f for f in stack if os.path.abspath(f.filename).startswith(_APP_DIR)]
    use = (ours or stack)[-3:]
    parts = []
    for f in reversed(use):
        if f in ours:            # relpath only here: other files may be on another drive
            mod = os.path.splitext(os.path.relpath(os.path.abspath(f.filename), _APP_DIR))[0]
            mod = mod.replace(os.sep, ".")
        else:
            mod = os.path.splitext(os.path.basename(f.filename))[0]
        parts.append(f"{mod}.{f.name}:{f.lineno}")
    return " < ".join(parts)


class StallSampler:
    """Finds out *what* blocked the UI thread. The UI calls beat() from a fast timer;
    this thread notices when the beats stop (the UI is stuck) and samples the UI
    thread's stack while it is stuck. The most common place is reported with the
    stall. Costs one wake-up every 50 ms and nothing on the UI thread."""

    def __init__(self, thread_id: int, threshold: float = 0.25, period: float = 0.05):
        self.thread_id, self.threshold, self.period = thread_id, threshold, period
        self._last = time.perf_counter()
        self._samples: Counter = Counter()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="stall-sampler", daemon=True)
        self._thread.start()

    def beat(self) -> None:
        self._last = time.perf_counter()

    def take(self) -> str:
        """Where the last stall was (most sampled place), and forget it."""
        with self._lock:
            top = self._samples.most_common(1)
            self._samples.clear()
        return top[0][0] if top else ""

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        next_sample = 0.0
        while not self._stop.wait(self.period):
            now = time.perf_counter()
            if now - self._last < self.threshold:
                next_sample = 0.0
                continue
            if now < next_sample:
                continue
            next_sample = now + 0.1                     # up to 10 samples a second
            frame = sys._current_frames().get(self.thread_id)
            if frame is None:
                continue
            try:
                where = _where(frame)
            except Exception:
                continue
            finally:
                del frame
            with self._lock:
                self._samples[where] += 1


_sampler: StallSampler | None = None


def sampler() -> StallSampler:
    """The one sampler for the UI (main) thread, started on first use."""
    global _sampler
    if _sampler is None:
        _sampler = StallSampler(threading.main_thread().ident)
    return _sampler


def note(text: str) -> None:
    applog.log("perf", text)
