"""Shared test doubles: a scriptable VoiceStudio engine and a fake clock.

FakeClock makes waits instant: sleep() moves time forward instead of blocking, so a test
of a 30 s deadline takes microseconds.

FakeVoiceStudio is a TTSEngine whose behaviour per call comes from a script:
    vs = FakeVoiceStudio(latency=0.0)
    vs.script("ok", "error", "slow:5", "bad", "ok")   # first five calls
After the script runs out it keeps using `default` ("ok").
Steps: ok | error | busy (HTTP 429) | slow:<seconds> | bad (empty audio) | down (unreachable).
"""
from __future__ import annotations

import threading
import time

from app.tts.base import TTSEngine, TTSError


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start
        self._lock = threading.Lock()

    def time(self) -> float:
        return self.now

    monotonic = time
    perf_counter = time

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.now += max(0.0, seconds)

    def advance(self, seconds: float) -> None:
        self.sleep(seconds)


class FakeVoiceStudio(TTSEngine):
    name = "voicestudio"

    def __init__(self, latency: float = 0.0, clock: FakeClock | None = None,
                 default: str = "ok"):
        self.latency = latency
        self.clock = clock
        self.default = default
        self.calls: list[dict] = []
        self.online = True
        self._steps: list[str] = []
        self._lock = threading.Lock()

    # ---- scripting ----
    def script(self, *steps: str) -> "FakeVoiceStudio":
        with self._lock:
            self._steps = list(steps)
        return self

    def _next(self) -> str:
        with self._lock:
            return self._steps.pop(0) if self._steps else self.default

    def _wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        (self.clock.sleep if self.clock else time.sleep)(seconds)

    # ---- TTSEngine ----
    def available(self) -> bool:
        return self.online

    def cache_tag(self):
        return ("fake", 0)

    def synth(self, text, voice, speed=1.0, **opts) -> bytes:
        step = self._next()
        self.calls.append({"text": text, "voice": voice, "speed": speed, "step": step,
                           "opts": opts})
        self._wait(self.latency)
        kind, _, arg = step.partition(":")
        if kind == "slow":
            self._wait(float(arg or 5))
        elif kind == "down":
            self.online = False
            raise TTSError("VoiceStudio unreachable")
        elif kind == "busy":
            raise TTSError("HTTP 429")
        elif kind == "error":
            raise TTSError("HTTP 500")
        elif kind == "bad":
            return b""
        return b"RIFF" + text.encode()
