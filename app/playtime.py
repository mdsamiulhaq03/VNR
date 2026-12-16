"""Play time and per-game history (Games tab).

PlayClock counts seconds only while voices are spoken (plus the short pause
before the next one), with reading on and the game in front.
PlayLog keeps sessions, script lines seen, notes and hidden state per game in
playlog.json next to settings.json (saved every 30 s and when a session ends).
"""
from __future__ import annotations

import calendar
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path


FILE_VERSION = 1          # "version" in playlog.json; a newer file is kept as a copy


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def default_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "VNReader" / "playlog.json"


@dataclass
class Session:
    start: float                     # epoch seconds
    end: float = 0.0
    seconds: float = 0.0             # counted play time (game in front, reading on)
    lines: int = 0
    words: int = 0
    new_chars: int = 0
    delays: list[float] = field(default_factory=list)      # voice delays (s), max 500
    sources: dict[str, int] = field(default_factory=dict)  # "hook" / "script" / "ocr"
    fixed: int = 0                   # OCR misreads corrected by the script
    days: dict[str, float] = field(default_factory=dict)   # "YYYY-MM-DD" -> seconds

    @property
    def avg_delay(self) -> float | None:
        return sum(self.delays) / len(self.delays) if self.delays else None

    @property
    def p90_delay(self) -> float | None:
        if not self.delays:
            return None
        d = sorted(self.delays)
        return d[min(len(d) - 1, int(len(d) * 0.9))]


class PlayLog:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_path()
        self._lock = threading.RLock()
        self.games: dict[str, dict] = {}
        self._dirty = False
        from . import jsonfile
        raw, self.load_problem = jsonfile.read(self.path)
        self.untrusted = bool(self.load_problem)          # see Config._load
        self.read_only = self.load_problem.startswith("Couldn't open")
        if isinstance(raw, dict) and isinstance(raw.get("games") or {}, dict):
            self.games = raw.get("games") or {}
            if _int(raw.get("version")) > FILE_VERSION:      # saved by a newer VN Reader
                kept = jsonfile.keep_copy(self.path)
                self.load_problem = (f"{self.path.name} was saved by a newer VN Reader: "
                                     "loaded what is understood."
                                     + (f" A copy was kept as {kept.name}." if kept else ""))
        elif raw is not None:                        # readable JSON, wrong shape
            kept = jsonfile.keep_copy(self.path)
            self.untrusted = True
            self.load_problem = (f"{self.path.name} couldn't be used: started fresh."
                                 + (f" A copy was kept as {kept.name}." if kept else ""))

    # ---- records ----
    def game(self, name: str) -> dict:
        with self._lock:
            g = self.games.setdefault(name, {})
            g.setdefault("sessions", [])
            g.setdefault("seen", [])
            g.setdefault("notes", "")
            g.setdefault("hidden", False)
            return g

    def sessions(self, name: str) -> list[Session]:
        with self._lock:
            out = []
            for d in self.game(name)["sessions"]:
                try:
                    out.append(Session(**d))
                except TypeError:
                    pass
            return out

    def put_session(self, name: str, s: Session) -> None:
        """Add or update a session (matched by its start time)."""
        with self._lock:
            lst = self.game(name)["sessions"]
            d = asdict(s)
            d["delays"] = d["delays"][-500:]
            for i, old in enumerate(lst):
                if old.get("start") == s.start:
                    lst[i] = d
                    break
            else:
                lst.append(d)
            self._dirty = True

    def mark_seen(self, name: str, line_id: str) -> None:
        if not line_id:
            return
        with self._lock:
            g = self.game(name)
            seen = g.setdefault("_seen_set", None)
            if seen is None:
                seen = g["_seen_set"] = set(g["seen"])
            if line_id not in seen:
                seen.add(line_id)
                g["seen"].append(line_id)
                self._dirty = True

    HEARD_MAX = 60000                # ids kept per game (oldest dropped first)

    @staticmethod
    def line_key(game: str, speaker: str, text: str) -> str:
        """A stable id for a line that has no script id (OCR), or whose game wiped its
        own "seen" data: a hash of the game, speaker and text."""
        import hashlib
        t = " ".join((text or "").split())
        key = "\n".join((game, speaker, t))
        return "h:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

    def mark_heard(self, name: str, *keys: str) -> None:
        """The player was read these ids aloud (call when playback has started, not when
        the line merely arrived: a skipped or interrupted line isn't heard)."""
        keys = [k for k in keys if k]
        if not keys:
            return
        with self._lock:
            g = self.game(name)
            heard = g.setdefault("_heard_set", None)
            if heard is None:
                g.setdefault("heard", [])
                heard = g["_heard_set"] = set(g["heard"])
            new = [k for k in keys if k not in heard]
            if not new:
                return
            heard.update(new)
            g["heard"].extend(new)
            if len(g["heard"]) > self.HEARD_MAX:
                for k in g["heard"][:len(g["heard"]) - self.HEARD_MAX]:
                    heard.discard(k)
                del g["heard"][:len(g["heard"]) - self.HEARD_MAX]
            self._dirty = True

    def is_heard(self, name: str, *keys: str) -> bool:
        with self._lock:
            g = self.game(name)
            heard = g.get("_heard_set")
            if heard is None:
                g.setdefault("heard", [])
                heard = g["_heard_set"] = set(g["heard"])
            return any(k and k in heard for k in keys)

    def seen_count(self, name: str) -> int:
        return len(self.game(name)["seen"])

    def set_notes(self, name: str, text: str) -> None:
        with self._lock:
            self.game(name)["notes"] = text
            self._dirty = True

    def set_hidden(self, name: str, hidden: bool) -> None:
        with self._lock:
            self.game(name)["hidden"] = hidden
            self._dirty = True

    PERSONAL = ("rating", "review", "favourites")     # the player's own, in Notes

    def personal(self, name: str) -> dict:
        """The player's rating (0-5), review and favourite characters for this game."""
        with self._lock:
            g = self.game(name)
            r = g.get("rating", 0)
            return {"rating": max(0, min(5, _int(r))),
                    "review": str(g.get("review") or ""),
                    "favourites": [str(x) for x in (g.get("favourites") or []) if x]}

    def set_personal(self, name: str, **values) -> None:
        """Set any of rating / review / favourites (others are ignored)."""
        with self._lock:
            g = self.game(name)
            for k, v in values.items():
                if k not in self.PERSONAL:
                    continue
                if k == "rating":
                    v = max(0, min(5, _int(v)))
                elif k == "favourites":
                    v = list(dict.fromkeys(str(x) for x in (v or []) if x))
                else:
                    v = str(v or "")
                if g.get(k) != v:
                    g[k] = v
                    self._dirty = True

    def set_total_lines(self, name: str, n: int) -> None:
        with self._lock:
            if self.game(name).get("script_lines") != n:
                self.game(name)["script_lines"] = n
                self._dirty = True

    def rename(self, old: str, new: str) -> None:
        with self._lock:
            if old in self.games and new not in self.games:
                self.games[new] = self.games.pop(old)
                self._dirty = True

    def merge(self, src: str, dst: str) -> bool:
        """Fold game `src`'s history into `dst`: sessions, lines seen, notes. src is
        removed. False when src has no history."""
        with self._lock:
            if src == dst or src not in self.games:
                return False
            a = self.games.pop(src)
            b = self.game(dst)
            starts = {x.get("start") for x in b["sessions"]}
            b["sessions"] = sorted(b["sessions"] + [x for x in a.get("sessions", [])
                                                    if x.get("start") not in starts],
                                   key=lambda x: x.get("start", 0))
            b["seen"] = list(dict.fromkeys(b["seen"] + list(a.get("seen", []))))
            b.pop("_seen_set", None)
            na, nb = (a.get("notes") or "").strip(), (b.get("notes") or "").strip()
            if na and na != nb:
                b["notes"] = f"{nb}\n\n— from {src} —\n{na}" if nb else na
            if not b.get("script_lines") and a.get("script_lines"):
                b["script_lines"] = a["script_lines"]
            if not b.get("rating") and a.get("rating"):
                b["rating"] = a["rating"]
            ra, rb = (a.get("review") or "").strip(), (b.get("review") or "").strip()
            if ra and ra != rb:
                b["review"] = f"{rb}\n\n{ra}" if rb else ra
            if a.get("favourites"):
                b["favourites"] = list(dict.fromkeys((b.get("favourites") or []) +
                                                     list(a["favourites"])))
            self._dirty = True
            return True

    def remove(self, name: str) -> None:
        with self._lock:
            if self.games.pop(name, None) is not None:
                self._dirty = True

    def save(self, force: bool = False) -> None:
        with self._lock:
            if not (self._dirty or force):
                return
            data = {"version": FILE_VERSION, "games": {
                n: {k: v for k, v in g.items() if not k.startswith("_")}
                for n, g in self.games.items()}}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if not self.read_only:
                    from . import jsonfile
                    jsonfile.write(self.path, json.dumps(data, ensure_ascii=False))
                self._dirty = False
            except OSError:
                pass

    # ---- summaries ----
    def total_seconds(self, name: str) -> float:
        return sum(s.seconds for s in self.sessions(name))

    def per_day(self, name: str | None = None) -> dict[str, float]:
        """{"YYYY-MM-DD": seconds} for one game, or all games when name is None."""
        out: dict[str, float] = {}
        for n in ([name] if name else list(self.games)):
            for s in self.sessions(n):
                for day, sec in s.days.items():
                    out[day] = out.get(day, 0.0) + sec
        return out

    def last_days(self, name: str | None, n: int = 14,
                  today: date | None = None) -> list[tuple[str, float]]:
        today = today or date.today()
        per = self.per_day(name)
        return [((today - timedelta(days=k)).isoformat(),
                 per.get((today - timedelta(days=k)).isoformat(), 0.0))
                for k in range(n - 1, -1, -1)]

    def history_months(self, name: str | None,
                       today: date | None = None) -> list[tuple[int, int]]:
        """(year, month) of every month from the first one with play time up to this
        month, newest first, with no gaps (so ‹ › never jumps over a month). The current
        month is always there, so the chart can open on it before anything was played."""
        today = today or date.today()
        first = (today.year, today.month)
        for day, sec in self.per_day(name).items():
            if sec > 0:
                try:
                    d = date.fromisoformat(day)
                except ValueError:
                    continue
                first = min(first, (d.year, d.month))
        out, (y, m) = [], (today.year, today.month)
        while (y, m) >= first:
            out.append((y, m))
            y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        return out

    def month_days(self, name: str | None, year: int,
                   month: int) -> list[tuple[str, float]]:
        """[(YYYY-MM-DD, seconds)] for every day of one month, 0 for days not played."""
        per = self.per_day(name)
        days = calendar.monthrange(year, month)[1]
        out = []
        for k in range(1, days + 1):
            iso = date(year, month, k).isoformat()
            out.append((iso, per.get(iso, 0.0)))
        return out

    def records(self, name: str) -> dict:
        ss = [s for s in self.sessions(name) if s.seconds > 0 or s.lines]
        per = self.per_day(name)
        delays = [d for s in ss for d in s.delays]
        days = sorted(per)
        return {
            "sessions": len(ss),
            "total": sum(s.seconds for s in ss),
            "longest": max((s.seconds for s in ss), default=0.0),
            "average": (sum(s.seconds for s in ss) / len(ss)) if ss else 0.0,
            "best_day": max(per.items(), key=lambda kv: kv[1]) if per else None,
            "first": min((s.start for s in ss), default=0.0),
            "days_played": len([d for d in per.values() if d > 0]),
            "streak": _streak(days),
            "words": sum(s.words for s in ss),
            "lines": sum(s.lines for s in ss),
            "fastest_delay": min(delays) if delays else None,
            "avg_delay": (sum(delays) / len(delays)) if delays else None,
        }


def _streak(days: list[str]) -> int:
    """Longest run of consecutive days played."""
    best = cur = 0
    prev = None
    for d in days:
        day = date.fromisoformat(d)
        cur = cur + 1 if prev and day - prev == timedelta(days=1) else 1
        best, prev = max(best, cur), day
    return best


def current_streak(per_day: dict[str, float], today: date | None = None) -> int:
    """Days in a row played, up to today (or up to yesterday, if today isn't played
    yet: the streak isn't lost until the day is over)."""
    today = today or date.today()
    played = {d for d, s in per_day.items() if s > 0}
    day = today if today.isoformat() in played else today - timedelta(days=1)
    n = 0
    while day.isoformat() in played:
        n += 1
        day -= timedelta(days=1)
    return n


def lines_per_hour(lines: int, seconds: float) -> float | None:
    """Reading speed; None until there's at least 5 minutes of play."""
    return lines / (seconds / 3600) if seconds >= 300 and lines else None


def milestones(lines: int, hours: float, top_char_lines: int, streak: int) -> list[str]:
    """Badges earned, e.g. "1,000 lines"."""
    out = [f"{n:,} lines" for n in (100, 1000, 5000, 10000, 50000) if lines >= n]
    out += [f"{h} hour{'s' if h != 1 else ''}" for h in (1, 10, 50, 100, 500) if hours >= h]
    out += [f"{n:,} lines with one character" for n in (500, 1000, 5000) if top_char_lines >= n]
    out += [f"{n} days in a row" for n in (3, 7, 30) if streak >= n]
    return out


def milestone_states(lines: int, hours: float, top_char_lines: int,
                     streak: int) -> list[tuple[str, bool]]:
    """Every milestone earned (True), plus the next one of each kind (False)."""
    families = [
        [(f"{n:,} lines", lines >= n) for n in (100, 1000, 5000, 10000, 50000)],
        [(f"{h} hour{'s' if h != 1 else ''}", hours >= h) for h in (1, 10, 50, 100, 500)],
        [(f"{n:,} lines with one character", top_char_lines >= n) for n in (500, 1000, 5000)],
        [(f"{n} days in a row", streak >= n) for n in (3, 7, 30)],
    ]
    out: list[tuple[str, bool]] = []
    for fam in families:
        out += [m for m in fam if m[1]]
        nxt = next((m for m in fam if not m[1]), None)
        if nxt:
            out.append(nxt)
    return out


def fmt_duration(seconds: float, short: bool = False) -> str:
    s = int(seconds)
    h, m = s // 3600, (s % 3600) // 60
    if short:
        return f"{h} h {m:02d} m" if h else f"{m} m"
    return f"{h}:{m:02d}:{s % 60:02d}"


class PlayClock:
    """Counts play time for one session. tick(now, counting, speaking) is called often
    (every 250 ms); time is added only while `counting` is True (reading on, game in
    front, voice not paused) AND a voice is playing or ended at most GAP seconds ago
    (reading it, clicking on). A long break, a menu or skipping (no voice) stops it;
    the next voice starts it again. Nothing counts before the session's first voice."""

    MAX_STEP = 5.0                    # never add more than this per tick (sleep, hangs)
    GAP = 15.0                        # after a voice ends, keep counting this long

    def __init__(self, log: PlayLog, game: str, now: float | None = None):
        self.log, self.game = log, game
        self.session = Session(start=now if now is not None else time.time())
        self._last: float | None = None
        self.counting = False
        self._last_put = 0.0
        self.last_voice: float | None = None   # last tick a voice was playing
        self._speaking = False
        self.idle = True

    def tick(self, now: float, counting: bool, speaking: bool | None = None) -> None:
        """speaking: a voice is playing now (None = as on the last tick)."""
        if speaking is not None:
            self._speaking = speaking
        if self._speaking:
            self.last_voice = now
        self.idle = self.last_voice is None or now - self.last_voice > self.GAP
        counting = counting and not self.idle
        if counting and self.counting and self._last is not None:
            step = max(0.0, min(self.MAX_STEP, now - self._last))
            self.session.seconds += step
            day = datetime.fromtimestamp(now).date().isoformat()
            self.session.days[day] = self.session.days.get(day, 0.0) + step
        self.counting, self._last = counting, now
        if now - self._last_put >= 30:
            self.flush(now)

    def line(self, text: str, source: str, new_char: bool = False, fixed: bool = False,
             now: float | None = None):
        s = self.session
        s.lines += 1
        s.words += len(text.split())
        s.new_chars += int(new_char)
        s.sources[source] = s.sources.get(source, 0) + 1
        s.fixed += int(fixed)

    def delay(self, seconds: float) -> None:
        self.session.delays.append(round(seconds, 3))

    def flush(self, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        self._last_put = now
        self.session.end = now
        self.log.put_session(self.game, self.session)
        self.log.save()
