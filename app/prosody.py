"""Small rewrites of a line's wording so the voice paces it the way it reads.

Text-to-speech reads some written habits badly: a stutter ("w-what", "I-I-I") comes out
as a hyphenated blur, a dash in the middle of a sentence is sometimes ignored and
sometimes a long gap, and "Well...I" can be glued together. This turns them into the
pauses a person would make. It changes only how the line is SPOKEN: History and the
screen keep the original text. [expression tags] such as [sigh] are never touched.
"""
from __future__ import annotations

import re

_TAGS = re.compile(r"(\[[A-Za-z][A-Za-z\-]*\])")          # [sigh], [question-ah], ...
_STUTTER = re.compile(r"\b([A-Za-z])-(?=([A-Za-z]))")      # "w-what", "I-I-I"
_DASH_END = re.compile(r"\s*[—–]\s*$")                      # "But I—"  (cut off)
_DASH_MID = re.compile(r"\s*[—–]\s*")                       # "I—I didn't", "no — wait"
_ELL_RUN = re.compile(r"…(?:\s*[….])+")                     # "… …", "…."  ->  "…"
_ELL_GLUE = re.compile(r"…(?=[A-Za-z0-9])")                 # "Well…I"  ->  "Well… I"


def _stutter(m: re.Match) -> str:
    # a stutter repeats the start of the next word; "X-ray" or "T-shirt" do not
    return m.group(1) + "… " if m.group(1).lower() == m.group(2).lower() else m.group(0)


def _shape_plain(text: str) -> str:
    text = _STUTTER.sub(_stutter, text)
    text = _DASH_END.sub("…", text)
    text = _DASH_MID.sub(", ", text)
    text = _ELL_RUN.sub("…", text)
    text = _ELL_GLUE.sub("… ", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r"([.!?…]),", r"\1", text)                # "…, " / "!, " -> no comma
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text


def shape(text: str) -> str:
    """The line as it should be spoken ("" stays ""). Tags are left exactly as they are."""
    if not text:
        return text
    parts = _TAGS.split(text)                               # odd items are the tags
    out = "".join(p if i % 2 else _shape_plain(p) for i, p in enumerate(parts))
    return out.strip()
