"""The app's live log: what VN Reader is doing, for Settings → Logs.

Everything calls log(source, text). It's cheap and thread-safe (the OCR, speech, hook
and audio threads all write to it): an entry goes into a ring buffer the Logs page
reads, and a separate thread appends it to vnreader.log next to settings.json.

Sources: app, voice (VoiceStudio requests), speech (the speech queue), ocr, hook
(Ren'Py game hook), timing (per-line delay, as in latency.log), error.
"""
from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

MAX_ENTRIES = 3000             # kept in memory for the Logs page
MAX_FILE = 1024 * 1024         # vnreader.log rolls over to vnreader.old.log past this

SOURCES = {"app": "App", "voice": "VoiceStudio", "speech": "Speech", "ocr": "OCR",
           "hook": "Game hook", "timing": "Timing", "perf": "Performance",
           "error": "Errors"}


@dataclass(frozen=True)
class Entry:
    seq: int
    t: float                   # time.time()
    source: str
    level: str                 # "info" / "warn" / "error"
    text: str

    def line(self) -> str:
        ms = int((self.t % 1) * 1000)
        lvl = "" if self.level == "info" else f"{self.level.upper()}  "
        return (f"{time.strftime('%H:%M:%S', time.localtime(self.t))}.{ms:03d}  "
                f"{SOURCES.get(self.source, self.source):<11}  {lvl}{self.text}")


_lock = threading.Lock()
_entries: deque[Entry] = deque(maxlen=MAX_ENTRIES)
_seq = 0
_out: "queue.SimpleQueue[str]" = queue.SimpleQueue()
_writer: threading.Thread | None = None
to_file = True                 # tests turn this off


def log_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "VNReader" / "vnreader.log"


def log(source: str, text: str, level: str = "info") -> None:
    global _seq
    text = str(text).replace("\r", " ").replace("\n", " ⏎ ").strip()
    if not text:
        return
    with _lock:
        _seq += 1
        e = Entry(_seq, time.time(), source, level, text)
        _entries.append(e)
    if to_file:
        _out.put(e.line())
        _ensure_writer()


def warn(source: str, text: str) -> None:
    log(source, text, "warn")


def error(source: str, text: str) -> None:
    log(source, text, "error")


def since(seq: int) -> list[Entry]:
    """Entries newer than seq (all kept ones for 0), oldest first."""
    with _lock:
        if not _entries or _entries[-1].seq <= seq:
            return []
        return [e for e in _entries if e.seq > seq]


def last_seq() -> int:
    with _lock:
        return _seq


def clear() -> None:
    """Empties the Logs page (the file keeps everything)."""
    with _lock:
        _entries.clear()


def short(text: str, n: int = 70) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


# ---- file ----
def _ensure_writer() -> None:
    global _writer
    if _writer is not None and _writer.is_alive():
        return
    with _lock:
        if _writer is not None and _writer.is_alive():
            return
        _writer = threading.Thread(target=_write_loop, name="applog", daemon=True)
        _writer.start()


def _write_loop() -> None:
    path = log_path()
    while True:
        lines = [_out.get()]
        try:                               # write what has piled up in one go
            while len(lines) < 500:
                lines.append(_out.get_nowait())
        except queue.Empty:
            pass
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_FILE:
                path.replace(path.with_name("vnreader.old.log"))
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError:
            pass


# ---- crashes and library warnings ----
class _Handler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            lvl = "error" if record.levelno >= logging.ERROR else "warn"
            log("error" if lvl == "error" else "app",
                f"{record.name}: {record.getMessage()}", lvl)
        except Exception:
            pass


def install() -> None:
    """Send uncaught exceptions (any thread) and library warnings to the log."""
    h = _Handler(logging.WARNING)
    logging.getLogger().addHandler(h)

    old_hook = sys.excepthook

    def hook(tp, val, tb):
        error("error", f"Unhandled {tp.__name__}: {val}{_where(tb)}")
        old_hook(tp, val, tb)
    sys.excepthook = hook

    old_thread = threading.excepthook

    def thread_hook(args):
        name = args.thread.name if args.thread else "?"
        error("error", f"Thread {name}: {args.exc_type.__name__}: {args.exc_value}"
                       f"{_where(args.exc_traceback)}")
        old_thread(args)
    threading.excepthook = thread_hook
    log("app", f"VN Reader started (log file: {log_path()})")


def _where(tb) -> str:
    """' (at file.py:123 in func)' for the innermost frame of a traceback."""
    if tb is None:
        return ""
    while tb.tb_next is not None:
        tb = tb.tb_next
    c = tb.tb_frame.f_code
    return f" (at {Path(c.co_filename).name}:{tb.tb_lineno} in {c.co_name})"
