"""Achievements judged against the facts: progress for every one, and the unlocks.

check() is the only thing that unlocks. It unlocks each achievement whose goal is met
and that isn't stored yet, exactly once. Achievements VN Reader didn't know about before
(the first run, or ones added in an update) whose goal was already met by past play are
unlocked quietly, dated from history where it can be told, instead of popping up all at
once."""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import defs
from .defs import Ach


@dataclass
class Progress:
    ach: Ach
    game: str                        # "" for a global achievement
    value: float
    reached: float | None            # when the goal was first met (from history)
    unlock: dict | None              # {"at", "reached", "seen"} once unlocked

    @property
    def key(self) -> str:
        return self.ach.key(self.game)

    @property
    def earned(self) -> bool:
        return self.unlock is not None

    @property
    def fraction(self) -> float:
        if self.earned:
            return 1.0
        g = self.ach.goal
        return max(0.0, min(1.0, self.value / g)) if g > 0 else 0.0

    @property
    def masked(self) -> bool:
        """A hidden achievement not unlocked yet: no name, description or progress."""
        return self.ach.hidden and not self.earned

    @property
    def when(self) -> float | None:
        """The date to show: when it was reached, else when it was unlocked."""
        if not self.unlock:
            return None
        return self.unlock.get("reached") or self.unlock.get("at")

    def text(self) -> str:
        return defs.progress_text(self.ach.metric, self.value, self.ach.goal)


def evaluate(facts, store) -> list[Progress]:
    """Every global achievement, then each game's (games with any history, plus games
    gone from the library that still have unlocks)."""
    unl = store.all_unlocked() if store else {}
    out = [Progress(a, "", facts.value(a.metric).now, facts.value(a.metric).reached(a.goal),
                    unl.get(a.key())) for a in defs.GLOBAL]
    games = [g for g, m in facts.games.items()
             if any(v.now > 0 for k, v in m.items() if k in ("play_hours", "lines", "met"))]
    for k in unl:
        g = k.partition("@")[2]
        if g and g not in games:
            games.append(g)
    for g in games:
        for a in defs.PER_GAME:
            v = facts.value(a.metric, g)
            out.append(Progress(a, g, v.now, v.reached(a.goal), unl.get(a.key(g))))
    return out


def check(facts, store, now: float | None = None) -> tuple[list[Progress], list[Progress]]:
    """Unlock what was earned. (new, quiet): new ones to announce, and ones earned
    before VN Reader knew about them, unlocked without an announcement."""
    now = time.time() if now is None else now
    known = store.known()
    new, quiet = [], []
    for p in evaluate(facts, store):
        if p.earned or p.value < p.ach.goal:
            continue
        silent = p.ach.id not in known
        reached = p.reached if silent else (p.reached or now)
        if store.unlock(p.key, now, reached, seen=silent):
            p.unlock = store.unlocked(p.key)
            (quiet if silent else new).append(p)
    store.set_known(a.id for a in defs.ALL)
    return new, quiet


@dataclass
class Summary:
    unlocked: int
    total: int
    xp: int
    level: int
    level_xp: int
    level_need: int
    by_rarity: dict[str, tuple[int, int]]    # rarity -> (unlocked, total)


def summary(items: list[Progress]) -> Summary:
    xp = sum(p.ach.xp for p in items if p.earned)
    lv, into, need = defs.level_for(xp)
    rar = {r: (sum(1 for p in items if p.ach.rarity == r and p.earned),
               sum(1 for p in items if p.ach.rarity == r)) for r in defs.RARITIES}
    return Summary(sum(p.earned for p in items), len(items), xp, lv, into, need, rar)


def recent(items: list[Progress], n: int = 6) -> list[Progress]:
    got = [p for p in items if p.earned]
    got.sort(key=lambda p: (float(p.unlock.get("at") or 0),
                            float(p.unlock.get("reached") or 0)), reverse=True)
    return got[:n]
