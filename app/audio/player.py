"""Gapless chunk player: enqueue audio pieces, they play back-to-back.

One output stream stays open; the callback pulls the next queued chunk. Supports
stop (drops everything queued), pause, and live volume.
"""
from __future__ import annotations

import io
import threading
from collections import deque

import numpy as np
import sounddevice as sd
import soundfile as sf


def _to_mono(data: np.ndarray) -> np.ndarray:
    if data.ndim == 2:
        data = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
    return np.ascontiguousarray(data, dtype=np.float32)


def _resample(data: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(data) == 0:
        return data
    n = int(round(len(data) * dst / src))
    x = np.linspace(0, len(data) - 1, n, dtype=np.float64)
    return np.interp(x, np.arange(len(data)), data).astype(np.float32)


class Player:
    def __init__(self):
        self._lock = threading.Lock()
        self._chunks: deque[np.ndarray] = deque()
        self._cur: np.ndarray | None = None
        self._pos = 0
        self._stream: sd.OutputStream | None = None
        self._stream_lock = threading.RLock()   # opening / closing / reopening the stream
        self._sr: int | None = None
        self._idle = threading.Event()
        self._idle.set()
        self.volume = 1.0
        self.paused = False
        self.level = 0.0        # loudness of the audio being played right now (0..1)
        self.on_start = lambda: None   # sound starts after silence (audio thread: keep cheap)
        self._fresh = False
        self._tags: deque = deque()    # one tag per queued chunk (e.g. which sentence)
        self._cur_tag = None
        self.effect = None             # optional fn(samples, sr) -> samples (radio / phone)

    # ---- public API ----
    def enqueue_bytes(self, audio: bytes, tag=None, effect=None) -> None:
        """tag: anything that says what this audio is (current() reports it while it
        plays). effect: fn(samples, sr) -> samples applied before playing."""
        data, sr = sf.read(io.BytesIO(audio), dtype="float32", always_2d=True)
        self.enqueue(data, sr, tag, effect)

    def enqueue(self, data: np.ndarray, sr: int, tag=None, effect=None) -> None:
        data = _to_mono(data)
        if effect is not None:
            try:
                data = np.asarray(effect(data, sr), dtype=np.float32)
            except Exception:
                pass                       # never lose the line over an effect
        self._ensure_stream(sr)
        data = _resample(data, sr, self._sr)
        with self._lock:
            if self._idle.is_set():
                self._fresh = True
            self._chunks.append(data)
            self._tags.append(tag)
            self._idle.clear()

    def enqueue_parts(self, audio: bytes, tags: list, weights: list[float],
                      effect=None) -> None:
        """One piece of audio holding several sentences: played as one, but cut at the
        pauses so current() reports each sentence's own tag while it plays."""
        from .split import split_at_pauses
        data, sr = sf.read(io.BytesIO(audio), dtype="float32", always_2d=True)
        data = _to_mono(data)
        if effect is not None:            # on the whole piece: filters need no seams
            try:
                data = np.asarray(effect(data, sr), dtype=np.float32)
            except Exception:
                pass
        for piece, tag in zip(split_at_pauses(data, sr, weights), tags):
            self.enqueue(piece, sr, tag)

    def current(self):
        """(tag, how far through it 0..1) of the audio playing now; (None, 0) if none."""
        with self._lock:
            if self._cur is None or not len(self._cur):
                return None, 0.0
            return self._cur_tag, self._pos / len(self._cur)

    def play_bytes(self, audio: bytes) -> None:
        """Replace whatever is playing with this audio."""
        self.stop()
        self.enqueue_bytes(audio)

    def stop(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._tags.clear()
            self._cur = None
            self._cur_tag = None
            self._pos = 0
            self._fresh = False
            self._idle.set()

    def is_playing(self) -> bool:
        return not self._idle.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def close(self) -> None:
        self.stop()
        with self._stream_lock:
            s, self._stream = self._stream, None
        if s is not None:
            try:
                s.abort()
                s.close()
            except Exception:
                pass

    def reopen(self) -> None:
        """Windows' default output changed (speakers -> headphones): reopen the stream on
        it. PortAudio's device list is refreshed first (it's kept from startup). What is
        queued keeps playing, now on the new device."""
        with self._stream_lock:
            s, self._stream = self._stream, None
            if s is not None:
                try:
                    s.abort()                 # (never hold self._lock here: the callback
                    s.close()                 #  takes it, and close() waits for it)
                except Exception:
                    pass
            try:
                sd._terminate()
                sd._initialize()
            except Exception:
                pass
            if s is not None and self._sr:
                self._open(self._sr)

    # ---- internals ----
    def _ensure_stream(self, sr: int) -> None:
        with self._stream_lock:
            if self._stream is not None and self._stream.active:
                return
            if self._stream is not None:
                try:
                    self._stream.close()
                except Exception:
                    pass
            self._open(sr)

    def _open(self, sr: int) -> None:
        self._sr = sr
        self._stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32",
                                       callback=self._callback, latency="low")
        self._stream.start()

    def _callback(self, outdata, frames, _time, _status):
        out = outdata[:, 0]
        if self.paused:
            out.fill(0)
            return
        filled = 0
        vol = self.volume
        with self._lock:
            while filled < frames:
                if self._cur is None:
                    if not self._chunks:
                        break
                    self._cur = self._chunks.popleft()
                    self._cur_tag = self._tags.popleft() if self._tags else None
                    self._pos = 0
                take = min(frames - filled, len(self._cur) - self._pos)
                out[filled:filled + take] = self._cur[self._pos:self._pos + take] * vol
                filled += take
                self._pos += take
                if self._pos >= len(self._cur):
                    self._cur = None
            if filled < frames:
                out[filled:] = 0
            if self._cur is None and not self._chunks:
                self._idle.set()
            started, self._fresh = self._fresh and filled > 0, self._fresh and filled == 0
        if started:
            try:
                self.on_start()
            except Exception:
                pass
        self.level = float(np.sqrt(np.mean(out * out))) if frames else 0.0
