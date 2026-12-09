"""Turn raw VN text into something a TTS engine reads nicely."""
from __future__ import annotations

import re

_TAG = re.compile(r"\{[^{}]*\}")          # Ren'Py {i}..{/i}, {w}, {color=..}
_VAR = re.compile(r"\[[^\[\]]*\]")        # leftover [variable] substitutions
_ELLIPSIS = re.compile(r"(?:\.{2,}|…+)")
_DASHES = re.compile(r"[-–—]{2,}")
_SPACE = re.compile(r"\s+")
_SPEAKABLE = re.compile(r"\w", re.UNICODE)
# Hearts are kept: they mark a flirty line and app/emotion.py removes them before speaking.
_HEARTS = re.compile(r"[♪♫☆★]")
_LONG_RUN = re.compile(r"([A-Za-z])\1{3,}")


def clean(text: str) -> str:
    if not text:
        return ""
    text = text.replace("{{", "{").replace("[[", "[")
    text = _TAG.sub("", text)
    text = _VAR.sub("", text)
    text = _ELLIPSIS.sub("…", text)
    text = _DASHES.sub("—", text)
    text = text.replace("　", " ")
    text = _HEARTS.sub("", text)                    # ♪ ☆ aren't spoken
    text = _LONG_RUN.sub(r"\1\1\1", text)           # "Ahhhhhhhh" -> "Ahhh" (voice-friendly)
    text = re.sub(r"([!?])\1{2,}", r"\1\1", text)   # "!!!!" -> "!!"
    text = _SPACE.sub(" ", text).strip()
    # Lines like "..." or "!?" carry no words: nothing to speak.
    if not _SPEAKABLE.search(text):
        return ""
    return text


_SPLIT = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+|(?<=[。！？])[」』”）]*")
_CJK_END = re.compile(r"[。！？」』”）]$")
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def split_sentences(text: str, min_len: int = 12) -> list[str]:
    """Split a line into sentences so the first one can start playing sooner.

    Tiny pieces ("Mr.", "Oh!") are merged with the next one to avoid choppy speech.
    """
    parts = [p.strip() for p in _SPLIT.split(text) if p and p.strip()]
    if _CJK.search(text):
        min_len = max(4, min_len // 2)     # CJK packs more into each character
    out: list[str] = []
    buf = ""
    for p in parts:
        if buf:
            buf = buf + ("" if _CJK_END.search(buf) else " ") + p
        else:
            buf = p
        if len(buf) >= min_len:
            out.append(buf)
            buf = ""
    if buf:
        if out and len(buf) < min_len:
            out[-1] = out[-1] + ("" if _CJK_END.search(out[-1]) else " ") + buf
        else:
            out.append(buf)
    return out or ([text] if text else [])


def clean_name(name: str) -> str:
    return _SPACE.sub(" ", _TAG.sub("", name or "")).strip()


_CODEY = re.compile(r"<\s*(function|bound method|built-in|lambda|class|object)\b|\bobject at\b|"
                    r"\bat 0x[0-9a-fA-F]+|0x[0-9a-fA-F]{6,}|^(None|True|False)$")
_UNFILLED = re.compile(r"\[[^\]]*\]|\{[^}]*\}|%\(?\w*\)?[sd]\b")


def looks_wrong(name: str) -> bool:
    """A speaker name that can't be what the game shows: program code ('<function
    pov_view at 0x…>'), unfilled placeholders ('[player_name]'), or not a name at all
    (too long, a sentence, mostly symbols). Real names like "You", "???", "Bro #1",
    "Seo-yeon", "Dr. Askarova" or "Zalton (thinking)" pass."""
    n = (name or "").strip()
    if not n:
        return False                       # no name = narration, not a wrong name
    if _CODEY.search(n) or _UNFILLED.search(n):
        return True
    if len(n) > 40 or len(n.split()) > 5:
        return True
    letters = sum(c.isalpha() for c in n)
    return n not in ("???", "??", "?", "...", "…") and letters < len(n.replace(" ", "")) / 2


# Several people at once: lines said by a crowd or a pair have no character of their own.
# They are read in the narrator's voice and never counted as a character.
_GROUP_WORDS = {
    "everybody", "everyone", "everyone else", "all", "both", "together", "crowd", "group",
    "others", "chorus", "audience", "unison", "voices", "students", "girls", "boys", "kids",
    "everybody else", "us", "them", "you all", "y'all", "all of us", "all of them",
    "all of you", "both of us", "both of them", "both of you", "all together",
    "everyone together", "the two", "the two of them", "the girls", "the boys",
}
_GROUP_ALL = re.compile(r"^(all|both|the)\s+(two|three|four|five|six|together)$")
_MOOD_TAG = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$")
_JOIN = re.compile(r"\s*(?:&|\+|/|,|\s(?:and|x)\s)\s*", re.IGNORECASE)


def is_group_speaker(name: str) -> bool:
    """A speaker name that is several people at once: "Everybody", "All", "Both",
    "The others", "Mia & Leo", "Mia, Leo and Ken", "Mia/Leo". "???", single names
    ("Alexandra", "Dr. Askarova") and names with a mood tag on one person
    ("Zalton (thinking)") are not groups."""
    n = _MOOD_TAG.sub("", (name or "").strip()).strip()
    if not n or n.startswith("("):
        return False
    low = _SPACE.sub(" ", n.lower()).strip(" .!?:…")
    if low.startswith("the ") and low[4:] in _GROUP_WORDS:
        return True
    if low in _GROUP_WORDS or _GROUP_ALL.match(low):
        return True
    parts = [p.strip() for p in _JOIN.split(n)]
    if len(parts) < 2 or not all(parts):
        return False
    from .name_split import looks_like_name
    return all(any(c.isalpha() for c in p) and looks_like_name(p, loose=True) for p in parts)
