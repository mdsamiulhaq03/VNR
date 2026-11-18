"""Per-line performance log (Settings → Logs → Performance).

One entry per line that reaches the app: how it was handled (spoken / skipped), how
long the UI thread spent on it, OCR and TTS times, the VoiceStudio queue and how many
requests were dropped unsent. Plus "UI stall" entries when the UI thread was blocked
(a watchdog timer that should fire every 100 ms came late).

Lines are cheap dicts kept per uid until their TTS time arrives (or a newer line
replaces them), then written through applog under the source "perf".
"""
from __future__ import annotations

import threading
from collections import OrderedDict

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


def stall(ms: float) -> None:
    counters["stalls"] += 1
    applog.warn("perf", f"UI stall {ms:.0f}ms (the window didn't respond)")


def note(text: str) -> None:
    applog.log("perf", text)
