"""Per-game reading preferences carried over from a similar game.

A new game starts from the choices you made for the games most like it (same engine,
read most recently) instead of from the bare defaults. Only preferences are copied: the
text source, how heard lines are treated, emotion, inner-thought sound. Never the cast,
history, folders, or anything that belongs to one game's files.
"""
from __future__ import annotations

COPY_KEYS = ("text_source", "heard_policy", "inner_effect", "emotion")


def has_prefs(info: dict) -> bool:
    """Has this game been given any of the copyable preferences yet?"""
    return any(k in info for k in COPY_KEYS if k != "text_source") or \
        info.get("text_source", "auto") != "auto"


def similar_games(games: dict[str, dict], game: str) -> list[tuple[str, int]]:
    """Other games that have preferences worth copying, most similar first:
    (name, score). Same engine counts most, then having been played lately."""
    me = games.get(game) or {}
    out = []
    for name, info in games.items():
        if name == game or not isinstance(info, dict) or not has_prefs(info):
            continue
        score = 10 if me.get("engine") and info.get("engine") == me.get("engine") else 0
        out.append((name, score, float(info.get("last_played") or 0)))
    out.sort(key=lambda t: (-t[1], -t[2], t[0].lower()))
    return [(n, s) for n, s, _t in out]


def copy_prefs(games: dict[str, dict], src: str, dst: str) -> list[str]:
    """Copy the preferences src has to dst (which keeps what it has that src lacks).
    Returns the keys copied."""
    a, b = games.get(src) or {}, games.setdefault(dst, {})
    copied = []
    for k in COPY_KEYS:
        if k in a and b.get(k) != a[k]:
            b[k] = a[k]
            copied.append(k)
    return copied


LABELS = {"text_source": "text source", "heard_policy": "lines heard before",
          "inner_effect": "inner thoughts", "emotion": "emotion"}


def describe(keys: list[str]) -> str:
    return ", ".join(LABELS[k] for k in keys) or "nothing new"
