"""achievements.json: which achievements were unlocked (and when), plus the few counters
VN Reader keeps for achievements that nothing else records (lines read aloud, voice
clips generated, different voices heard). Next to settings.json; loaded and saved like
playlog.json (app/playtime.py PlayLog).

An unlock is written once and never removed: progress is always worked out again from
the recorded data, but an achievement once earned stays earned."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

FILE_VERSION = 1


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _fresh(now: float) -> dict:
    return {"tracked_since": now, "known": [], "unlocked": {},
            "counters": {"global": {}, "games": {}}}


class AchievementStore:
    def __init__(self, path: str | Path, now: float | None = None):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._dirty = False
        now = time.time() if now is None else now
        self.data = _fresh(now)
        from .. import jsonfile
        existed = self.path.exists()
        raw, self.load_problem = jsonfile.read(self.path)
        self.untrusted = bool(self.load_problem)
        self.read_only = self.load_problem.startswith("Couldn't open")
        if isinstance(raw, dict) and isinstance(raw.get("unlocked") or {}, dict):
            self._adopt(raw, now)
            if _int(raw.get("version")) > FILE_VERSION:
                kept = jsonfile.keep_copy(self.path)
                self.load_problem = (f"{self.path.name} was saved by a newer VN Reader: "
                                     "loaded what is understood."
                                     + (f" A copy was kept as {kept.name}." if kept else ""))
        elif raw is not None:
            kept = jsonfile.keep_copy(self.path)
            self.untrusted = True
            self.load_problem = (f"{self.path.name} couldn't be used: started fresh."
                                 + (f" A copy was kept as {kept.name}." if kept else ""))
        self.is_new = not existed and raw is None
        if self.is_new:
            self._dirty = True

    def _adopt(self, raw: dict, now: float) -> None:
        d = self.data
        try:
            d["tracked_since"] = float(raw.get("tracked_since") or now)
        except (TypeError, ValueError):
            d["tracked_since"] = now
        d["known"] = [str(x) for x in (raw.get("known") or []) if x]
        for k, v in (raw.get("unlocked") or {}).items():
            if isinstance(v, dict):
                d["unlocked"][str(k)] = {"at": float(v.get("at") or now),
                                         "reached": v.get("reached"),
                                         "seen": bool(v.get("seen", True))}
        c = raw.get("counters") or {}
        if isinstance(c, dict):
            if isinstance(c.get("global"), dict):
                d["counters"]["global"] = dict(c["global"])
            if isinstance(c.get("games"), dict):
                d["counters"]["games"] = {str(g): dict(v) for g, v in c["games"].items()
                                          if isinstance(v, dict)}

    # ---- counters
    @property
    def tracked_since(self) -> float:
        return float(self.data["tracked_since"])

    def _buckets(self, game: str) -> list[dict]:
        c = self.data["counters"]
        out = [c["global"]]
        if game:
            out.append(c["games"].setdefault(game, {}))
        return out

    def bump(self, name: str, game: str = "", n: int = 1) -> None:
        """Count n more (globally, and for the game when one is given)."""
        if n <= 0:
            return
        with self._lock:
            for b in self._buckets(game):
                b[name] = _int(b.get(name)) + n
            self._dirty = True

    def add_item(self, name: str, game: str, item: str) -> None:
        """Add item to a set counter (e.g. the voices heard)."""
        if not item:
            return
        with self._lock:
            for b in self._buckets(game):
                lst = b.setdefault(name, [])
                if not isinstance(lst, list):
                    lst = b[name] = []
                if item not in lst:
                    lst.append(item)
                    self._dirty = True

    def counter(self, name: str, game: str = "") -> int:
        """A count (or a set counter's size), globally or for one game."""
        with self._lock:
            c = self.data["counters"]
            b = c["games"].get(game, {}) if game else c["global"]
            v = b.get(name)
            return len(v) if isinstance(v, list) else _int(v)

    # ---- unlocks
    def unlocked(self, key: str) -> dict | None:
        with self._lock:
            return self.data["unlocked"].get(key)

    def all_unlocked(self) -> dict[str, dict]:
        with self._lock:
            return dict(self.data["unlocked"])

    def unlock(self, key: str, at: float, reached: float | None, seen: bool = False) -> bool:
        """Record an unlock. False (and nothing changes) when it was already unlocked:
        each achievement unlocks exactly once."""
        with self._lock:
            if key in self.data["unlocked"]:
                return False
            self.data["unlocked"][key] = {"at": at, "reached": reached, "seen": seen}
            self._dirty = True
            return True

    def mark_seen(self, keys) -> None:
        with self._lock:
            for k in keys:
                u = self.data["unlocked"].get(k)
                if u and not u.get("seen"):
                    u["seen"] = True
                    self._dirty = True

    def known(self) -> set[str]:
        with self._lock:
            return set(self.data["known"])

    def set_known(self, ids) -> None:
        with self._lock:
            ids = sorted(set(ids) | set(self.data["known"]))
            if ids != self.data["known"]:
                self.data["known"] = ids
                self._dirty = True

    # ---- games renamed or merged (the history follows the game)
    def rename(self, old: str, new: str) -> None:
        self.merge(old, new)

    def merge(self, src: str, dst: str) -> None:
        """src's unlocks and counters move to dst (the earlier unlock wins)."""
        if not src or src == dst:
            return
        with self._lock:
            u = self.data["unlocked"]
            for k in [k for k in u if k.endswith("@" + src)]:
                rec = u.pop(k)
                nk = k[: -len(src)] + dst
                if nk not in u or float(rec.get("at") or 0) < float(u[nk].get("at") or 0):
                    u[nk] = rec
            games = self.data["counters"]["games"]
            a = games.pop(src, None)
            if a:
                b = games.setdefault(dst, {})
                for name, v in a.items():
                    if isinstance(v, list):
                        b[name] = list(dict.fromkeys(list(b.get(name) or []) + v))
                    else:
                        b[name] = _int(b.get(name)) + _int(v)
            self._dirty = True

    # ---- disk
    def save(self, force: bool = False) -> None:
        with self._lock:
            if not (self._dirty or force):
                return
            data = dict(self.data, version=FILE_VERSION)
            text = json.dumps(data, ensure_ascii=False)
            self._dirty = False             # (a change made while writing marks it again)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.read_only:
                from .. import jsonfile
                jsonfile.write(self.path, text)
        except OSError:
            with self._lock:
                self._dirty = True
