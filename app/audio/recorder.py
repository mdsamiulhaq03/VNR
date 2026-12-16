"""Records one reference take from the default microphone (sounddevice, no extra deps).

start() opens the input and collects audio on sounddevice's thread; stop() returns the
take as WAV bytes. It stops by itself after MAX_S (a reference is one take of up to 20 s).
"""
from __future__ import annotations

import io
import threading
import time

import numpy as np
import soundfile as sf

RATE = 24000
MAX_S = 20.5


class Recorder:
    def __init__(self):
        self._stream = None
        self._blocks: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._t0 = 0.0
        self.level = 0.0
        self.error = ""

    @property
    def active(self) -> bool:
        return self._stream is not None

    def elapsed(self) -> float:
        return time.monotonic() - self._t0 if self.active else 0.0

    def full(self) -> bool:
        return self.elapsed() >= MAX_S

    def start(self) -> bool:
        """Open the microphone. False (and .error) when there is none or it's busy."""
        import sounddevice as sd
        self.stop()
        self._blocks, self.level, self.error = [], 0.0, ""

        def cb(indata, _frames, _time, _status):
            x = indata[:, 0].copy()
            with self._lock:
                self._blocks.append(x)
            self.level = float(np.sqrt((x * x).mean())) if len(x) else 0.0
        try:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                          callback=cb)
            self._stream.start()
        except Exception as e:                     # noqa: BLE001 (no mic, busy, denied)
            self._stream = None
            self.error = f"couldn't open the microphone ({e})"
            return False
        self._t0 = time.monotonic()
        return True

    def stop(self) -> bytes:
        """Close the microphone; the take as WAV bytes (b'' if nothing was recorded)."""
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:                      # noqa: BLE001
                pass
        with self._lock:
            blocks, self._blocks = self._blocks, []
        self.level = 0.0
        if not blocks:
            return b""
        buf = io.BytesIO()
        sf.write(buf, np.concatenate(blocks), RATE, format="WAV", subtype="PCM_16")
        return buf.getvalue()
