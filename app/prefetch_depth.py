"""How many script lines to make ahead of the one being read.

Reading straight through, the next lines are exactly what the hook predicted, so making
more of them ahead pays off. In a branchy stretch (menus, jumps, conditions) the guess
for the next line is often wrong; every wrong guess is GPU time taken from the line that
is really coming, so the depth falls until the guesses are right again.
"""
from __future__ import annotations

from collections import deque

MIN_DEPTH, BASE_DEPTH, MAX_DEPTH = 1, 3, 5


def norm(text: str) -> str:
    return " ".join((text or "").split())


class DepthTuner:
    def __init__(self, window: int = 20, min_samples: int = 6):
        self._hits: deque[bool] = deque(maxlen=window)
        self.min_samples = min_samples
        self.predicted = ""                 # the next line as last guessed (normalised)

    def guessed(self, next_text: str) -> None:
        """Record what the next line is expected to be (call when prefetching)."""
        self.predicted = norm(next_text)

    def arrived(self, text: str) -> bool | None:
        """A line arrived: was it the one guessed? None when nothing was guessed."""
        if not self.predicted:
            return None
        hit = norm(text) == self.predicted
        self.predicted = ""
        self._hits.append(hit)
        return hit

    def reset(self) -> None:
        self._hits.clear()
        self.predicted = ""

    @property
    def rate(self) -> float | None:
        if len(self._hits) < self.min_samples:
            return None
        return sum(self._hits) / len(self._hits)

    def depth(self) -> int:
        r = self.rate
        if r is None:
            return BASE_DEPTH
        if r >= 0.85:
            return MAX_DEPTH
        if r >= 0.6:
            return BASE_DEPTH
        if r >= 0.3:
            return 2
        return MIN_DEPTH
