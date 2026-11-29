"""Reading and writing the app's own JSON files (settings.json, playlog.json) without
ever losing them.

Writing: every save goes to `<name>.tmp`, is flushed to the disk (fsync) and only then
renamed over the real file, so a power cut leaves either the old file or the new one,
never a zero-filled one. Before a save replaces a good file, a last-good copy
(`<name>.bak.json`, at most every few minutes) and one copy a day
(`snapshots/<name>-YYYYMMDD.json`, the last 14 days) are kept.

Reading: a file that can't be read is first copied aside (`<name>.corrupt-<time>.json`),
then the newest copy that reads is restored: the interrupted save (`.tmp`), the
last-good copy, the daily snapshots, then the automatic backup zips. Only when none
reads does the caller start fresh, with a message the UI can show.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import zipfile
from pathlib import Path

BAK_EVERY = 600          # s: the last-good copy is refreshed at most this often
SNAPSHOT_DAYS = 14       # daily copies kept
SNAPSHOT_DIR = "snapshots"
AUTO_PREFIX = "auto-backup-"     # backup.AUTO_PREFIX (no import: backup imports us)


# ------------------------------------------------------------------ writing
def _fsync_file(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _fsync_dir(folder: Path) -> None:
    """The rename itself on the disk (POSIX). Windows can't open a folder like this:
    NTFS journals the rename, so it's skipped there."""
    if os.name == "nt":
        return
    try:
        fd = os.open(str(folder), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write `data` to `path` so that a crash or power cut at any moment leaves either
    the old file or the new one. Raises OSError (the old file is then untouched)."""
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    _fsync_dir(path.parent)


def bak_path(path: Path) -> Path:
    path = Path(path)
    return path.with_name(f"{path.stem}.bak{path.suffix}")


def snapshot_path(path: Path, day: str | None = None) -> Path:
    path = Path(path)
    day = day or time.strftime("%Y%m%d")
    return path.parent / SNAPSHOT_DIR / f"{path.stem}-{day}{path.suffix}"


def _reads(path: Path) -> bool:
    try:
        json.loads(Path(path).read_text(encoding="utf-8"))
        return True
    except (OSError, ValueError):
        return False


def _copy_synced(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    _fsync_file(part)
    part.replace(dst)


def keep_good_copies(path: Path, now: float | None = None) -> None:
    """Before `path` is replaced: if it reads, keep it as the last-good copy (when that
    is older than BAK_EVERY) and as today's snapshot (once a day). Never raises."""
    path = Path(path)
    now = time.time() if now is None else now
    try:
        if not path.is_file():
            return
        bak = bak_path(path)
        bak_old = not bak.is_file() or now - bak.stat().st_mtime >= BAK_EVERY
        snap = snapshot_path(path, time.strftime("%Y%m%d", time.localtime(now)))
        if not (bak_old or not snap.is_file()):
            return
        if not _reads(path):
            return                          # a damaged file never replaces a good copy
        if bak_old:
            _copy_synced(path, bak)
        if not snap.is_file():
            _copy_synced(path, snap)
            prune_snapshots(path)
    except OSError:
        pass


def prune_snapshots(path: Path, keep: int = SNAPSHOT_DAYS) -> None:
    path = Path(path)
    folder = path.parent / SNAPSHOT_DIR
    try:
        snaps = sorted(folder.glob(f"{path.stem}-*{path.suffix}"))
    except OSError:
        return
    for old in snaps[:-keep] if keep > 0 else snaps:
        try:
            old.unlink()
        except OSError:
            pass


def write(path: Path, text: str, keep_copies: bool = True) -> None:
    """Save the app's JSON file: last-good copies first (unless `keep_copies` is False:
    the data in memory isn't trusted yet), then the atomic, fsynced write."""
    path = Path(path)
    if keep_copies:
        keep_good_copies(path)
    write_bytes_atomic(path, text.encode("utf-8"))


# ------------------------------------------------------------------ reading
def _age(seconds: float) -> str:
    m = max(0, int(seconds // 60))
    if m < 2:
        return "just now"
    if m < 120:
        return f"{m} minutes old"
    h = m // 60
    if h < 48:
        return f"{h} hours old"
    return f"{h // 24} days old"


def _from_file(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8")), p.stat().st_mtime
    except (OSError, ValueError):
        return None


def _from_zips(path: Path):
    """The newest automatic backup zip that has a readable copy of this file."""
    try:
        zips = sorted(path.parent.glob(f"{AUTO_PREFIX}*.zip"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for z in zips:
        try:
            with zipfile.ZipFile(z) as zf:
                return json.loads(zf.read(path.name).decode("utf-8")), z.stat().st_mtime
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue
    return None


def recover(path: Path):
    """(data, label, saved at) from the newest copy of `path` that reads, else None."""
    path = Path(path)
    tries = [(path.with_suffix(".tmp"), "the last save in progress"),
             (bak_path(path), "the last good copy")]
    try:
        snaps = sorted((path.parent / SNAPSHOT_DIR).glob(f"{path.stem}-*{path.suffix}"),
                       reverse=True)
    except OSError:
        snaps = []
    tries += [(s, "the daily copy") for s in snaps]
    for p, label in tries:
        got = _from_file(p)
        if got is not None:
            return got[0], label, got[1]
    got = _from_zips(path)
    if got is not None:
        return got[0], "the automatic backup", got[1]
    return None


def read(path: Path) -> tuple[object | None, str]:
    """(data, problem). A missing file gives (None, ""). A broken one gives the
    recovered data (or None) and a plain-English note of what happened."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        got = recover(path) if (bak_path(path).is_file() or
                                (path.parent / SNAPSHOT_DIR).is_dir()) else None
        if got is None:
            return None, ""
        data, label, t = got
        return data, (f"{path.name} was missing: restored {label} "
                      f"({_age(time.time() - t)}).")
    except OSError as e:
        return None, f"Couldn't open {path.name} ({e})"
    try:
        return json.loads(text), ""
    except ValueError:
        pass
    kept = keep_copy(path)
    where = f" A copy was kept as {kept.name}." if kept else ""
    got = recover(path)
    if got is not None:
        data, label, t = got
        return data, (f"{path.name} was damaged: restored {label} "
                      f"({_age(time.time() - t)}).{where}")
    return None, f"{path.name} was damaged and couldn't be read: started fresh.{where}"


def keep_copy(path: Path) -> Path | None:
    """Copy a file aside before anything can overwrite it. Never raises."""
    dst = path.with_name(f"{path.stem}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
    try:
        shutil.copy2(path, dst)
        return dst
    except OSError:
        return None
