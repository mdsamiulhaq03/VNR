"""Reading the app's own JSON files (settings.json, playlog.json) without ever losing
them.

A file that can't be read used to be treated like a missing one: the app started
with empty settings or history, and the next save wrote over the user's real data. Now
a broken file is first copied aside (`settings.corrupt-<time>.json`), then the snapshot
of an interrupted save (`settings.tmp`) is tried, and only then does the caller start
fresh, with a message the UI can show.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path


def read(path: Path) -> tuple[object | None, str]:
    """(data, problem). A missing file gives (None, ""). A broken one gives the
    recovered data (or None) and a plain-English note of what happened."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, ""
    except OSError as e:
        return None, f"Couldn't open {path.name} ({e})"
    try:
        return json.loads(text), ""
    except ValueError:
        pass
    kept = keep_copy(path)
    where = f" A copy was kept as {kept.name}." if kept else ""
    tmp = path.with_suffix(".tmp")
    try:
        data = json.loads(tmp.read_text(encoding="utf-8"))
        return data, f"{path.name} was damaged: restored the last save in progress.{where}"
    except (OSError, ValueError):
        pass
    return None, f"{path.name} was damaged and couldn't be read: started fresh.{where}"


def keep_copy(path: Path) -> Path | None:
    """Copy a file aside before anything can overwrite it. Never raises."""
    dst = path.with_name(f"{path.stem}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
    try:
        shutil.copy2(path, dst)
        return dst
    except OSError:
        return None
