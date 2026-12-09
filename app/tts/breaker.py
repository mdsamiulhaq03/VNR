"""A circuit breaker for the voice server.

A line should never wait minutes for a VoiceStudio that is stuck or gone. The breaker
watches how requests go and decides, per line, whether to ask VoiceStudio at all:

  up    requests go out as usual
  slow  the last request failed or missed its deadline; the next one is the test
  down  two in a row failed: lines go straight to the fallback (a Windows voice) without
        waiting. Now and then (growing from 6 s to 60 s) the server's health is checked;
        when it answers, one request is let through, and if that one is on time the
        breaker is up again.

Late answers are not wasted: the request that missed its deadline keeps running and its
audio lands in the speech cache for the next time the line is wanted.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

UP, SLOW, DOWN = "up", "slow", "down"


class Breaker:
    FAIL_LIMIT = 2            # failures in a row that open the breaker
    PROBE_FIRST = 6.0         # s until the first health check once down
    PROBE_MAX = 60.0

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self.state = UP
        self.failures = 0
        self._probe_at = 0.0
        self._probe_gap = self.PROBE_FIRST
        self.on_change: Callable[[str, str], None] = lambda old, new: None

    # ---- deadlines ----
    @staticmethod
    def deadline(chars: int) -> float:
        """Seconds a request of this many characters may take before the line goes to the
        fallback: a request takes about the same time whatever its length (3 s typical on
        a mid-range GPU), so this is generous: 8 s at least, 30 s at most."""
        return min(30.0, max(8.0, 6.0 + 0.04 * chars))

    # ---- routing ----
    def allow(self, healthy: Callable[[], bool] = lambda: True) -> bool:
        """May this line be sent to the server? When down, only after a successful
        health check at the probe times (then one request is the test)."""
        with self._lock:
            if self.state != DOWN:
                return True
            now = self.clock()
            if now < self._probe_at:
                return False
            self._probe_at = now + self._probe_gap
            self._probe_gap = min(self.PROBE_MAX, self._probe_gap * 2)
        try:
            ok = bool(healthy())
        except Exception:
            ok = False
        if not ok:
            return False
        self._set(SLOW)
        return True

    def accepting_prefetch(self) -> bool:
        return self.state != DOWN

    # ---- outcomes ----
    def success(self) -> None:
        with self._lock:
            self.failures = 0
            self._probe_gap = self.PROBE_FIRST
        self._set(UP)

    def failure(self) -> None:
        with self._lock:
            self.failures += 1
            opened = self.failures >= self.FAIL_LIMIT
            if opened:
                self._probe_at = self.clock() + self._probe_gap
        self._set(DOWN if opened else SLOW)

    def _set(self, new: str) -> None:
        with self._lock:
            old, self.state = self.state, new
        if old != new:
            try:
                self.on_change(old, new)
            except Exception:
                pass
