"""User fix-up rules (pronunciation / OCR corrections) and speaker-name matching."""
from __future__ import annotations

import difflib
import re


_compiled: dict[tuple, re.Pattern | None] = {}


def pattern(rule: dict) -> re.Pattern | None:
    """The rule's compiled pattern; None when it is empty or an invalid regex."""
    find = (rule.get("find") or "").strip()
    if not find:
        return None
    regex = bool(rule.get("regex"))
    key = (find, regex, bool(rule.get("whole_word", True)), bool(rule.get("case_sensitive")))
    if key in _compiled:
        return _compiled[key]
    pat = find if regex else re.escape(find)
    if key[2]:
        pat = rf"(?<!\w)(?:{pat})(?!\w)"
    try:
        out = re.compile(pat, 0 if key[3] else re.IGNORECASE)
    except re.error:
        out = None
    if len(_compiled) > 2000:
        _compiled.clear()
    _compiled[key] = out
    return out


def regex_error(find: str) -> str:
    """'' if find is a valid regular expression, else what is wrong with it."""
    try:
        re.compile(find)
        return ""
    except re.error as e:
        return str(e)


def apply(text: str, rules: list[dict], count: bool = False) -> str:
    """Rules applied in order. Regex rules may use groups in the replacement (\\1).
    count: a confirmed line: each rule that changed it gets hits += 1 and last_used."""
    for r in rules:
        pat = pattern(r)
        if pat is None:
            continue
        rep = r.get("replace") or ""
        if r.get("regex"):
            def sub(m, rep=rep):
                try:
                    return m.expand(rep)
                except (re.error, IndexError):
                    return rep
        else:
            def sub(_m, rep=rep):
                return rep
        text, n = pat.subn(sub, text)
        if n and count:
            import time
            r["hits"] = int(r.get("hits", 0)) + n
            r["last_used"] = time.time()
    return re.sub(r"\s+", " ", text).strip()


def match_speaker(name: str, known: list[str], cutoff: float = 0.8) -> str:
    """Map an OCR'd name onto an already-known speaker if it's a near miss."""
    if not name or name in known:
        return name
    lower = {k.lower(): k for k in known}
    if name.lower() in lower:
        return lower[name.lower()]
    hit = difflib.get_close_matches(name.lower(), list(lower), n=1, cutoff=cutoff)
    return lower[hit[0]] if hit else name
