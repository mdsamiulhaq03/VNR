"""Cover art for the Games library.

Ren'Py games ship their main-menu background (game/gui/main_menu.png): a good cover.
It is read once (never changed) and a small copy is kept in %APPDATA%\\VNReader\\covers,
so the cover stays when the game's folder is deleted for a new version. Making a cover
reads a big image: call make() off the UI thread.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

SIZE = (480, 270)          # 16:9 thumbnail
_CANDIDATES = ("gui/main_menu.png", "gui/main_menu.jpg", "gui/main_menu.webp",
               "gui/game_menu.png", "gui/game_menu.jpg", "gui/game_menu.webp")


def cache_path(base: Path, game: str) -> Path:
    """Where this game's cover is kept: base is the folder holding settings.json; the
    file is named by a hash of the game's name (any name is a safe file name)."""
    return Path(base) / "covers" / (hashlib.sha1(game.encode("utf-8")).hexdigest()[:16]
                                    + ".jpg")


def cached(base: Path, game: str) -> Path | None:
    p = cache_path(base, game)
    return p if p.is_file() else None


_EXT = (".png", ".jpg", ".jpeg", ".webp")


def find_art(folder: str | Path):
    """The game's menu background: a file Path, or (archive Path, name inside it) when
    the game packs its images in an .rpa archive. None when there's none."""
    if not folder:
        return None
    root = Path(folder)
    try:
        for base in (root / "game", root):
            for rel in _CANDIDATES:
                if (base / rel).is_file():
                    return base / rel
            sub = base / "gui" / "main_menu"          # some games use a folder of parts
            if sub.is_dir():
                imgs = [f for f in sub.rglob("*") if f.suffix.lower() in _EXT and f.is_file()]
                if imgs:
                    return max(imgs, key=lambda f: f.stat().st_size)   # the background
        game = root / "game" if (root / "game").is_dir() else root
        for arc in sorted(game.glob("*.rpa")):
            from .game_scripts.rpa import RpaArchive
            try:
                names = set(RpaArchive(arc).names())
            except Exception:
                continue
            for rel in _CANDIDATES:
                if rel in names:
                    return arc, rel
    except OSError:
        return None
    return None


def _open_art(art):
    from PIL import Image
    if isinstance(art, tuple):                        # inside an .rpa archive
        import io
        from .game_scripts.rpa import RpaArchive
        return Image.open(io.BytesIO(RpaArchive(art[0]).read(art[1])))
    return Image.open(art)


def make(base: Path, game: str, folder: str | Path) -> Path | None:
    """Make (or remake) the cached cover from the game folder. None when the game has
    no usable art or the folder is gone. Never raises."""
    art = find_art(folder)
    if art is None:
        return None
    try:
        from PIL import Image, ImageOps
        with _open_art(art) as im:
            im = ImageOps.fit(im.convert("RGB"), SIZE, Image.LANCZOS)
            dst = cache_path(base, game)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp")
            im.save(tmp, "JPEG", quality=85)
            tmp.replace(dst)
            return dst
    except Exception:
        return None


def rename(base: Path, old: str, new: str) -> None:
    """A game was renamed or merged: its cover goes with it (if the new name has none)."""
    src, dst = cache_path(base, old), cache_path(base, new)
    try:
        if src.is_file() and not dst.exists():
            src.replace(dst)
    except OSError:
        pass
