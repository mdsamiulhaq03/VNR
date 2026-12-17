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

from .. import profiling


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
        self.fade_ms = 25              # stop() lets the sound die away this long (0 = cut)
        self._tail: np.ndarray | None = None    # the fade-out still to play after a stop()
        self._tail_pos = 0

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

    def stop(self, fade: bool = True) -> None:
        """Drop everything queued. What is playing at this moment fades out over fade_ms
        instead of being cut (a cut is a click); a new line queued meanwhile starts after
        the fade. Nothing fades when paused, idle, or with fade=False."""
        with self._lock:
            self._tail, self._tail_pos = (self._make_tail() if fade else None), 0
            self._chunks.clear()
            self._tags.clear()
            self._cur = None
            self._cur_tag = None
            self._pos = 0
            self._fresh = False
            self._idle.set()

    def _make_tail(self) -> np.ndarray | None:
        """The next few ms of the chunk now playing, ramped down to silence (lock held)."""
        if self.paused or self._cur is None or not self._sr or self.fade_ms <= 0:
            return None
        n = min(int(self._sr * self.fade_ms / 1000), len(self._cur) - self._pos)
        if n <= 1:
            return None
        seg = self._cur[self._pos:self._pos + n].copy()
        seg *= np.linspace(1.0, 0.0, n, dtype=np.float32)
        return seg

    def is_playing(self) -> bool:
        return not self._idle.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def close(self) -> None:
        self.stop(fade=False)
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
            tail_n = 0
            if self._tail is not None:               # a stop() is fading out: play that first
                tail_n = min(frames, len(self._tail) - self._tail_pos)
                out[:tail_n] = self._tail[self._tail_pos:self._tail_pos + tail_n] * vol
                filled = tail_n
                self._tail_pos += tail_n
                if self._tail_pos >= len(self._tail):
                    self._tail = None
            while filled < frames and self._tail is None:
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
            ended = False
            if self._cur is None and not self._chunks:
                ended = profiling.ON and not self._idle.is_set()
                self._idle.set()
            real = filled - tail_n                  # (the fade-out is not "first audio")
            started, self._fresh = self._fresh and real > 0, self._fresh and real == 0
            if profiling.ON and (started or ended):
                tag = self._cur_tag
                profiling.event("play_start" if started else "play_end",
                                uid=tag[0] if isinstance(tag, tuple) and tag else None)
        if started:
            try:
                self.on_start()
            except Exception:
                pass
        self.level = float(np.sqrt(np.mean(out * out))) if frames else 0.0
