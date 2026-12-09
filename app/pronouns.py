"""A character's gender from how the story refers to them ("Mila smiled. She turned away.").

A name list guesses from the name alone; the script says it outright. Only narration-like
evidence counts: the stretch of text right after a character's name (the rest of that
sentence and the next one), and only when no other character's name is in that stretch
("Mila told Ben she was late" could be either). A character is called female or male
only with enough evidence and a clear majority; otherwise nothing is said.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MIN_EVIDENCE = 4          # pronouns seen before a call is made
MIN_SHARE = 0.85          # the winning side's share of them

_F = re.compile(r"\b(?:she|her|hers|herself)\b", re.I)
_M = re.compile(r"\b(?:he|him|his|himself)\b", re.I)
_SENT = re.compile(r"(?<=[.!?…])\s+")


@dataclass
class Evidence:
    female: int = 0
    male: int = 0

    @property
    def gender(self) -> str:
        n = self.female + self.male
        if n < MIN_EVIDENCE:
            return ""
        if self.female / n >= MIN_SHARE:
            return "female"
        if self.male / n >= MIN_SHARE:
            return "male"
        return ""


def _window(text: str, end: int) -> str:
    """The rest of the sentence the name is in, and the next sentence."""
    rest = text[end:]
    parts = _SENT.split(rest, maxsplit=2)
    return " ".join(parts[:2])


def collect(lines: list[tuple[str, bool]], names: list[str]) -> dict[str, Evidence]:
    """lines: [(text, is_narration)] in script order. Returns the evidence per name."""
    names = sorted({n for n in names if n and n.strip()}, key=len, reverse=True)
    if not names:
        return {}
    rx = re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in names) + r")(?!\w)")
    out: dict[str, Evidence] = {}
    for i, (text, narr) in enumerate(lines):
        for m in rx.finditer(text):
            win = _window(text, m.end())
            if narr and i + 1 < len(lines) and lines[i + 1][1] and not rx.search(lines[i + 1][0]):
                win += " " + _SENT.split(lines[i + 1][0], maxsplit=1)[0]   # "Mila smiled." / "She left."
            if rx.search(win):
                continue                    # another character's name in the way
            ev = out.setdefault(m.group(1), Evidence())
            ev.female += len(_F.findall(win))
            ev.male += len(_M.findall(win))
    return out


def guess(lines: list[tuple[str, bool]], names: list[str]) -> dict[str, str]:
    """{name: 'female' | 'male'} for the names the story is clear about."""
    return {n: ev.gender for n, ev in collect(lines, names).items() if ev.gender}
