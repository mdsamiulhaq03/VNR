"""Keep voices that sound alike away from characters who share scenes.

Two voices of the same gender, age and pitch are easy to mix up when their characters
trade lines. Presets are already unique per game; this looks at the script for who talks
with whom (within WINDOW lines of each other, at least MIN_TOGETHER times) and, for a pair
with alike voices, gives the less important character a different one: but only while
that character's voice is still the automatic pick and hasn't been made yet.
"""
from __future__ import annotations

from collections import Counter
from typing import Callable

WINDOW = 12            # script lines: "in the same scene"
MIN_TOGETHER = 3       # times two characters must be that close to count as sharing scenes


def pairs(script, namer: Callable[[str], tuple[str, str]], narrator: str,
          window: int = WINDOW) -> Counter:
    """{frozenset({a, b}): how often a and b speak within `window` lines of each other}.
    namer: script tag -> (character name or "", hint); the narrator is left out."""
    seq = []
    for ln in script.lines:
        name = namer(ln.tag)[0]
        seq.append(name if name and name != narrator else "")
    out: Counter = Counter()
    recent: list[str] = []
    for name in seq:
        if name:
            for other in set(recent):
                if other and other != name:
                    out[frozenset((name, other))] += 1
        recent.append(name)
        if len(recent) > window:
            recent.pop(0)
    return out


def alike(a: dict, b: dict) -> bool:
    """Would a listener mix these two voices up? Same gender, age and pitch."""
    return bool(a and b and a.get("gender") == b.get("gender")
                and a.get("age") == b.get("age") and a.get("pitch") == b.get("pitch"))


def conflicts(together: Counter, voice_of: Callable[[str], dict | None]
              ) -> list[tuple[str, str]]:
    """Pairs (a, b) that share scenes and sound alike, most shared first."""
    out = []
    for pair, n in together.most_common():
        if n < MIN_TOGETHER:
            continue
        a, b = sorted(pair)
        if alike(voice_of(a) or {}, voice_of(b) or {}):
            out.append((a, b))
    return out
