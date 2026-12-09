"""Learning from the player's corrections, per game.

Fixing the same mistake again and again is a sign it should stop happening. This keeps
count of two kinds of correction and turns a consistent habit into a rule:

  speaker  "Who said it?" in History: lines read as "Mlia" were always Mila's. After
           SPEAKER_AFTER of the same fix the name becomes an alias of the character.
  mood     "Wrong mood…": a character's lines that come out "angry" keep being set to
           neutral. After MOOD_AFTER of the same fix that character's "angry" lines
           are neutral by themselves.

A habit counts only when it is consistent: the same fix is more than twice as common as
every other fix of the same thing. Every learned rule is listed (Fix-ups page) with an
undo; an undone rule is never learned again for that game. Nothing here changes the
dialogue text: speaker names and moods only.
"""
from __future__ import annotations

import time
from typing import Callable

from .config import NARRATOR

SPEAKER_AFTER = 2
MOOD_AFTER = 3


class Corrections:
    """A view on one game's record (cfg.game_info(game)); state lives in info["learn"]."""

    def __init__(self, info: dict, now: Callable[[], float] = time.time):
        self.info = info
        self.now = now

    @property
    def state(self) -> dict:
        st = self.info.setdefault("learn", {})
        st.setdefault("counts", {})
        st.setdefault("rules", [])
        st.setdefault("vetoed", [])
        return st

    # ---- what was learned ----
    def rules(self, kind: str = "") -> list[dict]:
        return [r for r in self.state["rules"] if not kind or r.get("kind") == kind]

    def has(self, rule_id: str) -> bool:
        return any(r["id"] == rule_id for r in self.state["rules"])

    def mood_rules(self, speaker: str) -> dict[str, str]:
        """{mood the app guessed: mood the player always sets} for this speaker."""
        return {r["a"]: r["b"] for r in self.rules("mood") if r.get("who") == speaker}

    def mood_for(self, speaker: str, detected: str) -> str | None:
        return self.mood_rules(speaker).get(detected)

    # ---- counting ----
    def _bump(self, key: str) -> int:
        counts = self.state["counts"]
        counts[key] = int(counts.get(key, 0)) + 1
        return counts[key]

    def _consistent(self, prefix: str, key: str, n: int) -> bool:
        """The fix is more than twice as common as all other fixes of the same thing."""
        others = sum(int(v) for k, v in self.state["counts"].items()
                     if k.startswith(prefix) and k != key)
        return n > 2 * others

    def _learn(self, rule: dict) -> dict | None:
        if rule["id"] in self.state["vetoed"] or self.has(rule["id"]):
            return None
        rule["at"] = self.now()
        self.state["rules"].append(rule)
        return rule

    def record_speaker(self, old: str, new: str) -> dict | None:
        """The player moved a line from `old` to `new`. Returns the rule when this
        correction makes one (the caller then makes it happen), else None."""
        old, new = (old or "").strip(), (new or "").strip()
        if not old or not new or old == new or NARRATOR in (old, new):
            return None
        key = f"speaker|{old}|{new}"
        n = self._bump(key)
        if n < SPEAKER_AFTER or not self._consistent(f"speaker|{old}|", key, n):
            return None
        return self._learn({"id": key, "kind": "speaker", "a": old, "b": new, "n": n})

    def record_mood(self, speaker: str, detected: str, chosen: str) -> dict | None:
        """The player set `chosen` ("" = neutral) on a line of `speaker` that the app
        had read as `detected`."""
        speaker, detected, chosen = speaker or "", detected or "", chosen or ""
        if not speaker or speaker == NARRATOR or detected == chosen or not detected:
            return None
        key = f"mood|{speaker}|{detected}|{chosen}"
        n = self._bump(key)
        if n < MOOD_AFTER or not self._consistent(f"mood|{speaker}|{detected}|", key, n):
            return None
        return self._learn({"id": key, "kind": "mood", "who": speaker, "a": detected,
                            "b": chosen, "n": n})

    # ---- undo ----
    def remove(self, rule_id: str) -> dict | None:
        """Undo a learned rule: it goes, and is not learned again for this game."""
        for r in self.state["rules"]:
            if r["id"] == rule_id:
                self.state["rules"].remove(r)
                self.state["counts"].pop(rule_id, None)
                if rule_id not in self.state["vetoed"]:
                    self.state["vetoed"].append(rule_id)
                return r
        return None

    @staticmethod
    def describe(rule: dict) -> str:
        if rule["kind"] == "speaker":
            return f"“{rule['a']}” is {rule['b']}"
        who, a, b = rule.get("who", ""), rule["a"], rule["b"] or "neutral"
        return f"{who}: “{a}” lines are {b}"
