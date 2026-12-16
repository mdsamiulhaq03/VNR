"""A game's milestones, worked out from what was recorded: lines read and time played
(summed session by session, so the date it was reached is the session that crossed
it), days in a row, characters met (their first-seen times) and how much of the
story was read. Nothing is stored; they are worked out each time."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

LINES = (1000, 5000, 10000, 25000, 50000)
HOURS = (1, 5, 10, 25, 50)
STREAK = (3, 5, 7, 14, 30)
MET = (5, 10, 20)
ONE_CHAR = (500, 1000, 5000)
STORY = (25, 50, 75, 100)


@dataclass
class Milestone:
    key: str
    title: str
    earned: bool
    when: float | None = None        # epoch, when it was reached (None: not known)
    progress: float = 0.0            # 0-1 towards it (1 when earned)
    detail: str = ""                 # "9 h 05 m of 10 h"


def _fmt_h(sec: float) -> str:
    s = int(sec)
    h, m = s // 3600, (s % 3600) // 60
    return f"{h} h {m:02d} m" if h else f"{m} m"


def compute(sessions, per_day: dict[str, float], first_seen: list[float],
            seen: int = 0, script: int = 0, top_char_lines: int = 0) -> list[Milestone]:
    """Every milestone reached, then the next one of each kind (locked, with its
    progress). First session first."""
    ss = sorted((s for s in sessions if s.seconds > 0 or s.lines), key=lambda s: s.start)
    out: list[Milestone] = []
    if ss:
        out.append(Milestone("first", "First session", True, ss[0].start, 1.0))

    def family(key, steps, title, total, reached_at, detail):
        nxt = None
        for n in steps:
            if total >= n:
                out.append(Milestone(f"{key}{n}", title(n), True, reached_at(n), 1.0))
            elif nxt is None:
                nxt = Milestone(f"{key}{n}", title(n), False, None,
                                max(0.0, min(1.0, total / n)), detail(total, n))
        if nxt is not None:
            out.append(nxt)

    def crossing(values):                    # [(when, running total)]
        def at(n):
            for when, run in values:
                if run >= n:
                    return when
            return None
        return at

    run_l = run_s = 0.0
    lines_at, secs_at = [], []
    for s in ss:
        run_l += s.lines
        run_s += s.seconds
        lines_at.append((s.end or s.start, run_l))
        secs_at.append((s.end or s.start, run_s))
    family("lines", LINES, lambda n: f"{n:,} lines", run_l, crossing(lines_at),
           lambda t, n: f"{int(t):,} of {n:,}")
    family("hours", HOURS, lambda n: f"{n} hour{'s' if n != 1 else ''}", run_s / 3600,
           lambda n: crossing(secs_at)(n * 3600),
           lambda t, n: f"{_fmt_h(t * 3600)} of {n} h")

    # days in a row: the first day each run length was reached
    days = sorted(d for d, v in per_day.items() if v > 0)
    best, cur, prev, reached = 0, 0, None, {}
    for d in days:
        day = date.fromisoformat(d)
        cur = cur + 1 if prev and day - prev == timedelta(days=1) else 1
        prev = day
        if cur > best:
            best = cur
            reached.setdefault(cur, datetime.combine(day, datetime.min.time()).timestamp())
    family("streak", STREAK, lambda n: f"{n}-day streak", best,
           lambda n: reached.get(n), lambda t, n: f"best {int(t)} of {n} days")

    met = sorted(t for t in first_seen if t)
    family("met", MET, lambda n: f"Met {n} characters", len(met),
           lambda n: met[n - 1] if len(met) >= n else None,
           lambda t, n: f"{int(t)} of {n}")

    if top_char_lines:
        family("char", ONE_CHAR, lambda n: f"{n:,} lines with one character", top_char_lines,
               lambda n: None, lambda t, n: f"{int(t):,} of {n:,}")

    if script > 0 and seen <= script * 1.02:
        pct = 100 * seen / script
        family("story", STORY, lambda n: "Story finished" if n == 100 else f"{n}% of the story",
               pct, lambda n: None, lambda t, n: f"{t:.0f}% of {n}%")
    return out
