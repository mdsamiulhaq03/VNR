"""The Games library's logic, without Qt: badges, the primary action, search, sorting,
filters, and the numbers on a game's page. Everything here is worked out from what
VN Reader already records (settings.games, the cast, playlog.json); nothing is
estimated. A number that can't be known is None, never 0."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .config import NARRATOR

NEW_DAYS = 7               # "New": added this recently and not started
UPDATED_DAYS = 14          # "Updated 1.2": a new version this recently

SORTS = [("recent", "Last played"), ("az", "A to Z"), ("added", "Added"),
         ("playtime", "Play time")]
CHIPS = [("all", "All"), ("playing", "Playing"), ("not_started", "Not started"),
         ("finished", "Finished"), ("on_hold", "On hold"), ("dropped", "Dropped")]
BADGE_FILTERS = [("updated", "Updated"), ("new", "New"), ("missing", "Folder missing")]


# ------------------------------------------------------------------ one game
def version(info: dict) -> str:
    """The version to show: the one typed in, else the one read from the game."""
    return str(info.get("version") or info.get("version_auto") or "")


def played(sessions) -> bool:
    return any(s.seconds > 0 or s.lines for s in sessions)


def added_at(info: dict, sessions) -> float:
    """When the game joined the library: recorded since this version, else the first
    session (older games), else when it was last played; 0 when nothing is known."""
    if info.get("added"):
        return float(info["added"])
    starts = [s.start for s in sessions if s.start]
    if starts:
        return min(starts)
    return float(info.get("last_played") or 0)


def last_played(info: dict, sessions) -> float:
    return max([float(info.get("last_played") or 0)] + [s.end for s in sessions])


def last_update(info: dict) -> dict | None:
    """The newest version change ({"v", "exe", "at"}), or None. The first version seen
    (when the game was added) isn't a change."""
    vs = [v for v in info.get("versions") or [] if isinstance(v, dict) and v.get("at")]
    if len(vs) < 2:
        return None
    return max(vs, key=lambda v: float(v["at"]))


def badges(info: dict, sessions, *, missing: bool, live: bool,
           now: float | None = None) -> list[tuple[str, str]]:
    """(key, text) badges, most important first: "now" Playing now, "missing" Folder
    missing, "updated" Updated 1.2, "new" New, "not_started" Not started."""
    now = now or time.time()
    out = []
    if live:
        out.append(("now", "Playing now"))
    if missing:
        out.append(("missing", "Folder missing"))
    up = last_update(info)
    if up and now - float(up["at"]) <= UPDATED_DAYS * 86400:
        out.append(("updated", f"Updated {up['v']}" if up.get("v") else "Updated"))
    has_played = played(sessions)
    if not has_played and info.get("added") and now - float(info["added"]) <= NEW_DAYS * 86400:
        out.append(("new", "New"))
    if not has_played:
        out.append(("not_started", "Not started"))
    return out


def primary_action(sessions, missing: bool) -> str:
    """"locate" (the folder is gone), "resume" (played before) or "play"."""
    if missing:
        return "locate"
    return "resume" if played(sessions) else "play"


def chip_of(info: dict, sessions) -> str:
    """The status chip a game falls under (CHIPS keys)."""
    st = info.get("status", "playing") or "playing"
    if st == "playing" and not played(sessions):
        return "not_started"
    return st


def matches(query: str, name: str, info: dict) -> bool:
    """Every word of the query is in the title, developer, tags, genres or version."""
    words = query.lower().split()
    if not words:
        return True
    hay = " ".join([name, info.get("renpy_name") or "", info.get("developer") or "",
                    " ".join(info.get("tags") or []), " ".join(info.get("genres") or []),
                    version(info)]).lower()
    return all(w in hay for w in words)


@dataclass
class Filters:
    chip: str = "all"
    developer: str = ""
    tag: str = ""                       # a tag or a genre
    badges: set[str] = field(default_factory=set)
    hidden: bool = False                # also show hidden games

    def active(self) -> int:
        """How many filters beyond the status chip are on (for the button's count)."""
        return bool(self.developer) + bool(self.tag) + len(self.badges) + bool(self.hidden)

    def keep(self, info: dict, sessions, badge_keys: set[str], hidden: bool) -> bool:
        if hidden and not self.hidden:
            return False
        if self.chip != "all" and chip_of(info, sessions) != self.chip:
            return False
        if self.developer and (info.get("developer") or "") != self.developer:
            return False
        if self.tag and self.tag not in (info.get("tags") or []) + (info.get("genres") or []):
            return False
        return not self.badges or bool(self.badges & badge_keys)


# ------------------------------------------------------------------ numbers
def stats(log, game: str, today: date | None = None) -> dict:
    """The Statistics tab: totals, sessions, averages, streaks, this week, and the
    charts' data. All from the play log."""
    from .playtime import current_streak
    today = today or date.today()
    rec = log.records(game)
    per = log.per_day(game)
    week = sum(v for d, v in per.items()
               if d >= (today - timedelta(days=today.weekday())).isoformat())
    week_days = len([1 for d, v in per.items() if v > 0 and
                     d >= (today - timedelta(days=today.weekday())).isoformat()])
    ss = [s for s in log.sessions(game) if s.seconds > 0 or s.lines]
    return {
        "total": rec["total"], "sessions": rec["sessions"], "days_played": rec["days_played"],
        "average": rec["average"] if rec["sessions"] else None,
        "longest": rec["longest"] if rec["sessions"] else None,
        "longest_at": max(ss, key=lambda s: s.seconds).start if ss else None,
        "best_day": rec["best_day"], "streak": current_streak(per, today),
        "best_streak": rec["streak"], "week": week, "week_days": week_days,
        "first": rec["first"] or None,
        "last30": [(d, s) for d, s in log.last_days(game, 30, today)],
        "heat": heat_levels(per, today),
        "hours": hours_of_day(ss), "weekdays": weekdays(ss),
    }


def heat_levels(per_day: dict[str, float], today: date | None = None,
                weeks: int = 12) -> list[tuple[str, int]]:
    """(day, level 0-4) for the last `weeks` weeks, week by week (Monday first), as a
    heatmap reads them column after column. Days after today are level -1."""
    today = today or date.today()
    start = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    top = max(per_day.values(), default=0) or 1
    out = []
    for k in range(weeks * 7):
        d = start + timedelta(days=k)
        if d > today:
            out.append((d.isoformat(), -1))
            continue
        v = per_day.get(d.isoformat(), 0.0)
        lv = 0 if v <= 0 else min(4, 1 + int(3.999 * v / top))
        out.append((d.isoformat(), lv))
    return out


def hours_of_day(sessions) -> list[int]:
    """How many sessions started in each hour of the day (local time)."""
    out = [0] * 24
    for s in sessions:
        out[datetime.fromtimestamp(s.start).hour] += 1
    return out


def weekdays(sessions) -> list[int]:
    """How many sessions started on each weekday, Monday first."""
    out = [0] * 7
    for s in sessions:
        out[datetime.fromtimestamp(s.start).weekday()] += 1
    return out


def characters(voices: dict) -> list[dict]:
    """The cast met so far (not the narrator), most lines first: name, lines, record."""
    out = []
    for n, r in (voices or {}).items():
        if n == NARRATOR or not isinstance(r, dict) or r.get("unmet"):
            continue
        out.append({"name": n, "lines": int(r.get("lines", 0) or 0), "rec": r,
                    "first_seen": float(r.get("first_seen") or 0) or None,
                    "last_seen": float(r.get("last_seen") or 0) or None})
    out.sort(key=lambda c: (-c["lines"], c["name"].lower()))
    return out


def reading(voices: dict, log, game: str) -> dict:
    """The Reading tab. lines_read / script are None when unknown."""
    rec = log.records(game)
    g = log.game(game)
    seen = log.seen_count(game)
    script = int(g.get("script_lines") or 0)
    if script <= 0 or seen > script * 1.02:          # unknown, or from another version
        script = 0
    cast = characters(voices)
    spoken = sum(c["lines"] for c in cast)
    narr = int(((voices or {}).get(NARRATOR) or {}).get("lines", 0) or 0)
    sources: dict[str, int] = {}
    for s in log.sessions(game):
        for k, n in s.sources.items():
            sources[k] = sources.get(k, 0) + n
    from .playtime import lines_per_hour
    pace = lines_per_hour(rec["lines"], rec["total"])
    left_h = ((script - seen) / pace) if (script and pace) else None
    return {
        "seen": seen, "script": script or None,
        "progress": (seen / script) if script else None,
        "lines": rec["lines"], "words": rec["words"],
        "dialogue": spoken, "narration": narr, "cast": cast,
        "sources": sources, "pace": pace, "left_hours": left_h,
    }


def monthly_totals(per_day: dict[str, float], months: int = 12,
                   today: date | None = None) -> list[tuple[str, float]]:
    """("2026-12", seconds) for the last `months` months, oldest first."""
    today = today or date.today()
    y, m = today.year, today.month
    keys = []
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    keys.reverse()
    tot = {k: 0.0 for k in keys}
    for d, v in per_day.items():
        if d[:7] in tot:
            tot[d[:7]] += v
    return [(k, tot[k]) for k in keys]
