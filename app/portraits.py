"""Character portraits (optional): a small square picture shown instead of the initials.

A portrait comes from the game screen (drag a box), a dropped image file, or the
clipboard (Ctrl+V). It is centre-cropped to a square, kept as a 256 px PNG in
%APPDATA%\\VNReader\\portraits and named by a random id stored in the character's record
("portrait"), so renaming or merging a character never moves a file, and the picture
stays when the game's folder is deleted for a new version.
"""
from __future__ import annotations

import io
import re
import uuid
from pathlib import Path

SIZE = 256              # sharp on high-DPI screens; shown smaller
_ID = re.compile(r"^[0-9a-f]{16}$")


def folder(base: Path) -> Path:
    """base: the folder holding settings.json."""
    return Path(base) / "portraits"


def path(base: Path, pid: str) -> Path | None:
    """The portrait file for an id, or None (no id, a bad id, or the file is gone)."""
    if not pid or not _ID.match(str(pid)):
        return None
    p = folder(base) / f"{pid}.png"
    return p if p.is_file() else None


def square(img):
    """Centre-crop a PIL image to a square and scale it to SIZE (RGBA kept)."""
    from PIL import Image
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    w, h = img.size
    s = min(w, h)
    if s <= 0:
        raise ValueError("empty image")
    left, top = (w - s) // 2, (h - s) // 2
    img = img.crop((left, top, left + s, top + s))
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def save(base: Path, img) -> str:
    """Save a PIL image as a new portrait; returns its id."""
    pid = uuid.uuid4().hex[:16]
    d = folder(base)
    d.mkdir(parents=True, exist_ok=True)
    square(img).save(d / f"{pid}.png", "PNG")
    return pid


def save_bytes(base: Path, data: bytes) -> str:
    """Save an encoded image (PNG, JPEG, WebP, BMP…) as a new portrait; returns its id.
    Raises ValueError when the data isn't a readable image."""
    from PIL import Image, UnidentifiedImageError
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise ValueError("not an image") from e
    return save(base, img)


def save_file(base: Path, file: str | Path) -> str:
    return save_bytes(base, Path(file).read_bytes())


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def is_image_file(name: str) -> bool:
    return str(name).lower().endswith(IMAGE_EXT)


def delete(base: Path, pid: str) -> None:
    p = path(base, pid)
    if p is not None:
        try:
            p.unlink()
        except OSError:
            pass
