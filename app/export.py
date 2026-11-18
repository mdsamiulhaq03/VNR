"""History export: plain text, Markdown and SubRip subtitles (.srt).

rows: [(time (epoch s), speaker, text, mood)] oldest first. The narrator is
config.NARRATOR. SRT times run from the first line; each caption lasts until the next
line (at most MAX_CAPTION seconds, at least MIN_CAPTION).
"""
from __future__ import annotations

import time

from .config import NARRATOR

MAX_CAPTION = 8.0
MIN_CAPTION = 1.0

FORMATS = {"txt": "Text files (*.txt)", "md": "Markdown (*.md)",
           "srt": "Subtitles (*.srt)"}


def _who(speaker: str) -> str:
    return "" if speaker == NARRATOR else speaker


def as_txt(rows) -> str:
    out = []
    for t, sp, text, mood in rows:
        stamp = time.strftime("%H:%M:%S", time.localtime(t or 0))
        who = _who(sp)
        out.append(f"[{stamp}]  " + (f"{who}: {text}" if who else text) +
                   (f"  ({mood})" if mood else ""))
    return "\n".join(out) + ("\n" if out else "")


def as_md(rows, title: str = "VN Reader history") -> str:
    out = [f"# {title}", ""]
    day = None
    for t, sp, text, mood in rows:
        d = time.strftime("%A %d %B %Y", time.localtime(t or 0))
        if d != day:
            day = d
            out += [f"## {d}", ""]
        who = _who(sp)
        stamp = time.strftime("%H:%M", time.localtime(t or 0))
        line = f"**{who}:** {text}" if who else f"*{text}*"
        out.append(f"- `{stamp}` {line}" + (f" _({mood})_" if mood else ""))
    return "\n".join(out) + "\n"


def _srt_time(s: float) -> str:
    ms = int(round(max(0.0, s) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def as_srt(rows) -> str:
    rows = list(rows)
    if not rows:
        return ""
    t0 = rows[0][0] or 0
    out = []
    for i, (t, sp, text, _mood) in enumerate(rows):
        start = (t or t0) - t0
        nxt = (rows[i + 1][0] or t0) - t0 if i + 1 < len(rows) else start + MAX_CAPTION
        end = start + max(MIN_CAPTION, min(MAX_CAPTION, nxt - start))
        who = _who(sp)
        out += [str(i + 1), f"{_srt_time(start)} --> {_srt_time(end)}",
                f"{who}: {text}" if who else text, ""]
    return "\n".join(out)


def export(rows, fmt: str) -> str:
    return {"md": as_md, "srt": as_srt}.get(fmt, as_txt)(rows)
