"""Voice takes kept on disk between sessions.

A line made once is not made again: re-reading a game, replaying History, or coming back
after a restart plays the saved take instantly instead of waiting for the voice server.
Entries are named by a hash of everything that decides the audio (see
SpeechQueue._key: engine and model, the voice's clone id, speed, text), plus
VERSION below. Bump VERSION whenever the text processing or the audio finishing changes,
so old takes are never played for new settings.

  * Writes are atomic (a power cut leaves no half file).
  * A file that doesn't look like a whole WAV is deleted and counts as a miss.
  * Over the size limit, the least recently used takes go first. Takes of the main cast
    are kept in their own folder ("pin") and are only trimmed once nothing else is left.
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path
from typing import Callable

from . import applog, jsonfile

# 2: VoiceStudio 0.6.1 keeps a line's quiet last consonant or breath (it used to cut or
#    fade it), so takes made before then are made again.
VERSION = 2
MARK = "version.txt"      # the VERSION the takes on disk were made for


def wav_ok(data: bytes) -> bool:
    """A whole WAV: RIFF/WAVE header, a data chunk, and a length that matches (or the
    open-ended length some servers write when streaming)."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return False
    declared = int.from_bytes(data[4:8], "little")
    if declared not in (0, 0xFFFFFFFF) and declared + 8 != len(data):
        return False
    return b"data" in data[12:256]


class DiskCache:
    def __init__(self, root: str | Path, max_mb: int = 1024,
                 validate: Callable[[bytes], bool] = wav_ok):
        self.root = Path(root)
        self.max_bytes = int(max_mb) * 1024 * 1024
        self.validate = validate
        self._lock = threading.Lock()
        self._size: int | None = None            # bytes on disk (counted on first use)
        self.hits = self.misses = self.bad = self.evicted = 0
        self._drop_old_versions()

    def _drop_old_versions(self) -> None:
        """Takes of an older VERSION are never played again (VERSION is in their name):
        delete them once instead of letting them fill the size limit."""
        mark = self.root / MARK
        try:
            if mark.read_text(encoding="utf-8").strip() == str(VERSION):
                return
        except (OSError, ValueError):
            pass
        old = self._files(False) + self._files(True)
        if old:
            self.clear()
            applog.log("speech", f"removed {len(old)} saved take(s) made for an older "
                                 f"version (now v{VERSION})")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            jsonfile.write_bytes_atomic(mark, str(VERSION).encode("utf-8"))
        except OSError as e:
            applog.warn("speech", f"couldn't mark the saved takes' version: {e}")

    # ---- naming ----
    @staticmethod
    def name(key: tuple) -> str:
        return hashlib.sha1(f"{VERSION}|{key!r}".encode("utf-8")).hexdigest()

    def _path(self, name: str, pin: bool) -> Path:
        return self.root / ("pin" if pin else name[:2]) / f"{name}.wav"

    def _find(self, name: str) -> Path | None:
        for pin in (True, False):
            p = self._path(name, pin)
            if p.is_file():
                return p
        return None

    # ---- read / write ----
    def get(self, key: tuple) -> bytes | None:
        p = self._find(self.name(key))
        if p is None:
            self.misses += 1
            return None
        try:
            data = p.read_bytes()
        except OSError:
            self.misses += 1
            return None
        if not self.validate(data):
            self.bad += 1
            applog.warn("speech", f"saved take {p.name} is damaged: removed")
            self._remove(p)
            return None
        try:
            os.utime(p)                          # most recently used
        except OSError:
            pass
        self.hits += 1
        return data

    def put(self, key: tuple, audio: bytes, pin: bool = False) -> bool:
        if self.max_bytes <= 0 or not audio or not self.validate(audio):
            return False                         # never save what get() would refuse
        with self._lock:
            self._ensure_size()                  # before the file exists: never counted twice
        name = self.name(key)
        dest = self._path(name, pin)
        other = self._path(name, not pin)        # moving between pinned and not
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_file():
                os.utime(dest)
                return True
            jsonfile.write_bytes_atomic(dest, audio)
        except OSError as e:
            applog.warn("speech", f"couldn't save a take: {e}")
            return False
        with self._lock:
            self._size += len(audio)
        if other.is_file():
            self._remove(other)
        self.trim()
        return True

    # ---- size ----
    def _files(self, pinned: bool) -> list[tuple[float, int, Path]]:
        out = []
        base = self.root / "pin" if pinned else self.root
        if not base.is_dir():
            return out
        it = base.glob("*.wav") if pinned else (
            p for d in base.iterdir() if d.is_dir() and d.name != "pin"
            for p in d.glob("*.wav"))
        for p in it:
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((st.st_mtime, st.st_size, p))
        return out

    def _ensure_size(self) -> None:
        if self._size is None:
            self._size = sum(s for _m, s, _p in self._files(False) + self._files(True))

    def _remove(self, p: Path) -> None:
        try:
            n = p.stat().st_size
            p.unlink()
        except OSError:
            return
        with self._lock:
            self._ensure_size()
            self._size = max(0, self._size - n)

    def trim(self) -> None:
        """Delete least recently used takes until under 90% of the limit (unpinned first)."""
        with self._lock:
            self._ensure_size()
            if self._size <= self.max_bytes:
                return
        goal = int(self.max_bytes * 0.9)
        for pinned in (False, True):
            for _m, _s, p in sorted(self._files(pinned)):
                if self._size <= goal:
                    return
                self._remove(p)
                self.evicted += 1

    def set_limit(self, mb: int) -> None:
        self.max_bytes = int(mb) * 1024 * 1024
        self.trim()

    def info(self) -> tuple[int, int]:
        """(bytes, takes) on disk."""
        files = self._files(False) + self._files(True)
        with self._lock:
            self._size = sum(s for _m, s, _p in files)
        return self._size, len(files)

    def clear(self) -> None:
        for _m, _s, p in self._files(False) + self._files(True):
            try:
                p.unlink()
            except OSError:
                pass
        with self._lock:
            self._size = 0
