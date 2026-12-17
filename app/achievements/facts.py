"""The numbers achievements are judged on, worked out from what VN Reader recorded:
the play log (sessions, lines seen), settings.json (games, characters, voices) and the
few counters in achievements.json. Nothing here is guessed: a metric that was never
recorded is 0.

Each metric is a Value: what it is now, and (when history allows) a timeline of
(time, value so far) so the date a goal was first reached can be told, e.g. the session
that took the total past 10 hours."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

NARRATOR = "(narrator)"


@dataclass
class Value:
    now: float = 0.0
    timeline: list[tuple[float, float]] | None = None   # rising (when, value so far)

    def reached(self, goal: float) -> float | None:
        """When the value first got to goal (None: not reached, or not known)."""
        if self.timeline is None or self.now < goal:
            return None
        for when, v in self.timeline:
            if v >= goal:
                return when
        return None


@dataclass
class Facts:
    glob: dict[str, Value] = field(default_factory=dict)
    games: dict[str, dict[str, Value]] = field(default_factory=dict)

    def value(self, metric: str, game: str = "") -> Value:
        src = self.games.get(game, {}) if game else self.glob
        return src.get(metric) or Value()


def _cum(events) -> Value:
    """events: [(when, amount)] -> running total."""
    run, tl = 0.0, []
    for when, amt in sorted(events, key=lambda e: e[0]):
        run += amt
        tl.append((when, run))
    return Value(run, tl)


def _best(events) -> Value:
    """events: [(when, value)] -> running maximum."""
    best, tl = 0.0, []
    for when, v in sorted(events, key=lambda e: e[0]):
        if v > best:
            best = v
            tl.append((when, best))
    return Value(best, tl)


def _count(times) -> Value:
    return _cum([(t, 1) for t in times])


def _day_ts(d: date) -> float:
    try:
        return datetime.combine(d, datetime.min.time()).timestamp()
    except (OSError, OverflowError, ValueError):     # (a date Windows can't convert)
        return float((d - date(1970, 1, 1)).days * 86400)


def _hour(ts: float) -> int:
    try:
        return datetime.fromtimestamp(ts).hour
    except (OSError, OverflowError, ValueError):
        return 12


def read_percent(seen: int, script: int) -> int | None:
    """As on the Games page (games_view.read_percent): None when it can't be told."""
    if script <= 0 or seen > script * 1.02:
        return None
    return min(100, round(100 * seen / script))


def _played(s) -> bool:
    return s.seconds > 0 or s.lines > 0


def _p90(delays: list[float]) -> float | None:
    if not delays:
        return None
    d = sorted(delays)
    return d[min(len(d) - 1, int(len(d) * 0.9))]


def _day_metrics(per_day: dict[str, float]) -> dict[str, Value]:
    days = []
    for d, sec in per_day.items():
        if sec > 0:
            try:
                days.append((date.fromisoformat(d), sec))
            except ValueError:
                pass
    days.sort()
    out = {"days_played": _count([_day_ts(d) for d, _s in days]),
           "hour_days": _count([_day_ts(d) for d, s in days if s >= 3600]),
           "marathon_h": _best([(_day_ts(d), s / 3600) for d, s in days])}
    streak, prev, runs, gaps = 0, None, [], []
    for d, _s in days:
        streak = streak + 1 if prev and d - prev == timedelta(days=1) else 1
        if prev:
            gaps.append((_day_ts(d), (d - prev).days - 1))
        prev = d
        runs.append((_day_ts(d), streak))
    out["best_streak"] = _best(runs)
    out["comeback_days"] = _best(gaps)
    played = {d for d, _s in days}
    out["weekends"] = _count([_day_ts(d) for d in played
                              if d.weekday() == 6 and d - timedelta(days=1) in played])
    out["new_year"] = _count([_day_ts(d) for d in played if d.month == 1 and d.day == 1])
    return out


def _session_metrics(sessions) -> dict[str, Value]:
    ss = sorted((s for s in sessions if _played(s)), key=lambda s: s.start)
    end = lambda s: s.end or s.start                       # noqa: E731
    out = {
        "play_hours": _cum([(end(s), s.seconds / 3600) for s in ss]),
        "lines": _cum([(end(s), s.lines) for s in ss]),
        "words": _cum([(end(s), s.words) for s in ss]),
        "sessions": _count([s.start for s in ss]),
        "first_session": _count([s.start for s in ss[:1]]),
        "longest_session_h": _best([(end(s), s.seconds / 3600) for s in ss]),
        "session_lines_max": _best([(end(s), s.lines) for s in ss]),
    }
    hour = lambda s: _hour(s.start)                        # noqa: E731
    out["night_owl"] = _count([end(s) for s in ss if s.seconds >= 600 and 0 <= hour(s) < 4])
    out["early_bird"] = _count([end(s) for s in ss if s.seconds >= 600 and 5 <= hour(s) < 7])
    out["instant"] = _count([end(s) for s in ss if len(s.delays) >= 100
                             and (_p90(s.delays) or 99) < 0.5])
    return out


def _is_group(cfg, game: str, name: str) -> bool:
    try:
        return cfg.is_group(game, name)
    except Exception:                                      # (never stop the count)
        return False


def build(playlog, cfg, store) -> Facts:
    """Everything, globally and per game. playlog: PlayLog, cfg: Config (or anything
    with .settings / .is_group), store: AchievementStore (the counters)."""
    s = cfg.settings
    f = Facts()
    names = list(dict.fromkeys(list(playlog.games) + list(s.games) + list(s.voices)))
    all_sessions, met_times, per_day_all, games_on = [], [], {}, {}
    char_top = hand = portraits = ai = met_total = 0
    played_first, finished, stories, rated, reviews, favs = [], 0, 0, 0, 0, 0
    for g in names:
        sessions = playlog.sessions(g) if g in playlog.games else []
        all_sessions += sessions
        gm = _session_metrics(sessions)
        per_day = playlog.per_day(g) if g in playlog.games else {}
        for d, sec in per_day.items():
            per_day_all[d] = per_day_all.get(d, 0.0) + sec
            if sec > 0:
                games_on[d] = games_on.get(d, 0) + 1
        ss = [x.start for x in sessions if _played(x)]
        if ss:
            played_first.append(min(ss))
        # characters
        chars = s.voices.get(g) or {}
        met = []
        for n, r in chars.items():
            if not isinstance(r, dict):
                continue
            if r.get("portrait"):
                portraits += 1
            if r.get("ai_cast"):
                ai += 1
            if r.get("voice_override") or (r.get("preset_auto") is False and r.get("preset")):
                hand += 1
            if n == NARRATOR or r.get("unmet") or _is_group(cfg, g, n):
                continue
            met.append(float(r.get("first_seen") or 0))
            char_top = max(char_top, int(r.get("lines") or 0))
        met_times += [t for t in met if t]
        met_total += len(met)
        gm["met"] = Value(len(met), _count([t for t in met if t]).timeline)
        # story
        pg = playlog.games.get(g) or {}
        pct = read_percent(len(pg.get("seen") or []), int(pg.get("script_lines") or 0))
        gm["story_pct"] = Value(float(pct or 0))
        gm["complete"] = Value(1.0 if pct == 100 and len(met) >= 20 else 0.0)
        stories += pct == 100
        info = s.games.get(g) or {}
        finished += info.get("status") == "finished"
        try:
            rated += int(pg.get("rating") or 0) > 0
        except (TypeError, ValueError):
            pass
        reviews += bool(str(pg.get("review") or "").strip())
        favs += len([x for x in (pg.get("favourites") or []) if x])
        for name in ("voiced", "generated", "presets_heard"):
            gm[name] = Value(store.counter(name, g) if store else 0)
        f.games[g] = gm

    G = _session_metrics(all_sessions)
    G.update(_day_metrics(per_day_all))
    double = []
    for d, n in games_on.items():
        try:
            if n >= 2:
                double.append(_day_ts(date.fromisoformat(d)))
        except ValueError:
            pass
    G["double_days"] = _count(double)
    G["met"] = Value(met_total, _count(met_times).timeline)
    G["char_lines_max"] = Value(char_top)
    G["hand_voices"] = Value(hand)
    G["portraits"] = Value(portraits)
    G["ai_cast"] = Value(ai)
    G["fav_chars"] = Value(favs)
    G["games_played"] = _count(played_first)
    G["games_finished"] = Value(finished)
    G["stories_done"] = Value(stories)
    G["rated"] = Value(rated)
    G["reviews"] = Value(reviews)
    presets = [p for p in (s.presets or []) if isinstance(p, dict)]
    G["presets_created"] = Value(len([p for p in presets
                                      if str(p.get("id", "")).startswith("u-")]))
    G["recorded_voices"] = Value(len([p for p in presets if p.get("category") == "created"
                                      and p.get("takes")]))
    G["fav_voices"] = Value(len(set(s.favorite_presets or [])))
    for name in ("voiced", "generated", "presets_heard"):
        G[name] = Value(store.counter(name) if store else 0)
    f.glob = G
    return f
