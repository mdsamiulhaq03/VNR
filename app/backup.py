"""Backup and restore everything (Settings > Data & performance): one .zip with
settings.json (games, cast, voices, fix-up rules, bookmarks, every setting) and
playlog.json (play time, sessions, lines seen).

Restoring keeps a copy of the current files (*.before-restore) and needs a restart.
"""
from __future__ import annotations

import json
import shutil
import time
import zipfile
from pathlib import Path

FILES = ("settings.json", "playlog.json", "achievements.json")
MARK = "vn_reader_backup.json"


def backup(folder: Path, dest: Path) -> list[str]:
    """Zip the data files in folder into dest. Returns the files saved. The zip is
    written to `<dest>.part` first and renamed when complete, so an interrupted backup
    never leaves a half-written file that looks like a good one."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    saved = []
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for name in FILES:
                p = Path(folder) / name
                if p.exists():
                    z.write(p, name)
                    saved.append(name)
            z.writestr(MARK, json.dumps({"version": 1, "made": time.time(),
                                         "files": saved}))
        from .jsonfile import _fsync_file
        _fsync_file(part)                    # on the disk before it counts as a backup
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return saved


AUTO_PREFIX = "auto-backup-"


def auto_backup(folder: Path, keep: int = 5) -> Path | None:
    """A quiet backup next to the data files before a big change (merging games,
    moving a game to a new version's folder). Keeps the newest `keep`."""
    folder = Path(folder)
    dest = folder / f"{AUTO_PREFIX}{time.strftime('%Y%m%d-%H%M%S')}.zip"
    try:
        n = 1
        while dest.exists():
            dest = folder / f"{AUTO_PREFIX}{time.strftime('%Y%m%d-%H%M%S')}-{n}.zip"
            n += 1
        backup(folder, dest)
        for stale in folder.glob(f"{AUTO_PREFIX}*.zip.part"):   # from a crash
            stale.unlink(missing_ok=True)
        old = sorted(folder.glob(f"{AUTO_PREFIX}*.zip"), key=lambda p: p.stat().st_mtime)
        for p in old[:-keep] if keep > 0 else old:
            p.unlink(missing_ok=True)
    except OSError:
        return None
    return dest


def restore(src: Path, folder: Path) -> list[str]:
    """Put a backup's files back into folder (old ones kept as *.before-restore).
    Raises ValueError for a file that isn't a VN Reader backup."""
    with zipfile.ZipFile(src) as z:
        names = set(z.namelist())
        if MARK not in names:
            raise ValueError("not a VN Reader backup")
        data = {n: z.read(n) for n in FILES if n in names}
    for name, raw in data.items():                           # every file must be valid
        try:
            json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise ValueError(f"{name} in the backup is damaged ({e})") from e
    folder.mkdir(parents=True, exist_ok=True)
    for name, raw in data.items():
        p = folder / name
        if p.exists():
            shutil.copy2(p, p.with_suffix(p.suffix + ".before-restore"))
        from .jsonfile import write_bytes_atomic
        write_bytes_atomic(p, raw)
    return sorted(data)


DAILY_PREFIX = "vn-reader-daily-"


def daily_copy(folder: Path, dest_dir: Path, keep: int = 14) -> Path | None:
    """Once a day: a backup zip of the data files in another folder (e.g. on another
    drive, so a dead disk doesn't take the history with it). Keeps the newest `keep`.
    Returns the zip made, or None (made already today, or the folder can't be used)."""
    dest_dir = Path(dest_dir)
    dest = dest_dir / f"{DAILY_PREFIX}{time.strftime('%Y-%m-%d')}.zip"
    try:
        if dest.exists():
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        backup(folder, dest)
        for stale in dest_dir.glob(f"{DAILY_PREFIX}*.zip.part"):
            stale.unlink(missing_ok=True)
        old = sorted(dest_dir.glob(f"{DAILY_PREFIX}*.zip"))
        for p in old[:-keep] if keep > 0 else old:
            p.unlink(missing_ok=True)
    except OSError:
        return None
    return dest
