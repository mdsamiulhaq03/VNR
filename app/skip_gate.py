"""Skip detection: lines that change faster than a person reads are being skipped.

While the player holds the game's skip key, lines arrive every few dozen ms. Speaking
(or even preparing) each one only builds a backlog, so:

- a line that arrives less than `threshold` after the previous one starts "skipping";
- while skipping, lines are only shown and logged ("hold"), never spoken;
- the first line that stays on screen for `threshold` ends skipping and is spoken.

Pure logic with an injectable clock: the window drives settle() from a timer.
"""
from __future__ import annotations

import time
from typing import Callable

DEFAULT_MS = 700


class SkipGate:
    def __init__(self, threshold_ms: int = DEFAULT_MS,
                 clock: Callable[[], float] = time.monotonic):
        self.threshold_ms = threshold_ms
        self.clock = clock
        self.skipping = False
        self._last: float | None = None
        self._held = None                # the newest line not spoken yet (while skipping)
        self._held_at = 0.0
        self.skipped = 0                 # lines not spoken in the current skip
        self.total_skipped = 0

    @property
    def threshold(self) -> float:
        return max(0.05, self.threshold_ms / 1000.0)

    def arrive(self, line=None) -> str:
        """A new line is on screen. Returns "speak" (say it now), "enter" (skipping just
        started: stop what plays, hold this line) or "hold" (still skipping)."""
        now = self.clock()
        gap = None if self._last is None else now - self._last
        self._last = now
        fast = gap is not None and gap < self.threshold
        if self.skipping:
            self._hold(line, now)
            return "hold"
        if fast:
            self.skipping = True
            self.skipped = 0
            self._hold(line, now)
            return "enter"
        return "speak"

    def _hold(self, line, now: float) -> None:
        if self._held is not None:
            self.skipped += 1
            self.total_skipped += 1
        self._held, self._held_at = line, now

    def due(self) -> float:
        """Seconds until the held line has stayed long enough (0: now)."""
        if not self.skipping or self._held is None:
            return 0.0
        return max(0.0, self._held_at + self.threshold - self.clock())

    def settle(self):
        """Timer callback: if the held line stayed on screen long enough, skipping ends
        and that line is returned (to be spoken); else None."""
        if not self.skipping or self._held is None:
            return None
        if self.clock() - self._held_at < self.threshold - 1e-3:
            return None
        line, self._held = self._held, None
        self.skipping = False
        return line

    def reset(self) -> None:
        self.skipping, self._held, self._last = False, None, None
