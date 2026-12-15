"""Portraits from the speaker's own sprite in a running Ren'Py game (hook v9+).

The hook says which image the speaker is shown as (its tag, attributes and place on
screen). Asked, the game draws exactly that displayable - transforms, ATL, layered
images and composites included - into a transparent PNG in VN Reader's temp folder,
and the portrait is cut from it: no dialogue box, no other characters, no background.

Older Ren'Py versions without renpy.render_to_surface answer "unsupported"; the sprite's
place on screen still tells the screenshot path which face is the speaker's. No Qt here.
"""
from __future__ import annotations

import tempfile
import time
import uuid
from pathlib import Path

from .. import faces
from . import cropper, quality_validator
from .models import CaptureResult, QualityPolicy, QualityReport, SpriteInfo

MAJOR = 0.35


def sprite_dir() -> Path:
    """Where the game writes sprites (the hook refuses any other folder)."""
    return Path(tempfile.gettempdir()) / "VNReader" / "sprites"


def new_sprite_path() -> Path:
    d = sprite_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{uuid.uuid4().hex[:16]}.png"


def cleanup(max_age_s: float = 600.0) -> None:
    """Remove old sprite files (each one is read once)."""
    try:
        now = time.time()
        for f in sprite_dir().glob("*.png"):
            try:
                if now - f.stat().st_mtime > max_age_s:
                    f.unlink()
            except OSError:
                pass
    except OSError:
        pass


def white_path(path: Path) -> Path:
    """The game draws the sprite over black into `path` and over white into this."""
    return path.with_name(path.stem + "_w.png")


def matte(over_black, over_white):
    """The sprite with its transparency, from two pictures of it over black and over
    white (difference matting: alpha = 1 - (white - black) / 255)."""
    import numpy as np
    from PIL import Image
    if over_white is None or over_black.size != over_white.size:
        return over_black.convert("RGBA")
    b = np.asarray(over_black.convert("RGB"), np.float32)
    w = np.asarray(over_white.convert("RGB"), np.float32)
    a = np.clip(1.0 - (w - b).mean(axis=2) / 255.0, 0.0, 1.0)
    rgb = np.where(a[..., None] > 0.01, b / np.maximum(a[..., None], 1e-3), 0.0)
    out = np.dstack([np.clip(rgb, 0, 255), a * 255.0]).round().astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def key_for(sprite: SpriteInfo) -> str:
    return f"renpy:{sprite.name}"


def from_image(img, source: str = "renpy", policy: QualityPolicy | None = None,
               key: str = "", find=None, meta: dict | None = None) -> tuple:
    """Cut a portrait from one character image (a rendered sprite or a game asset).
    Returns (CaptureResult | None, reason)."""
    pol = policy or QualityPolicy()
    find = find or faces.find
    trimmed, bbox = cropper.alpha_trim(img)
    if bbox is None:
        return None, "the image is empty (fully transparent)"
    W, H = trimmed.size
    if min(W, H) < 32:
        return None, "the image is too small"
    probe = cropper.on_grey(trimmed)
    scale = 1.0
    if max(W, H) > 1600:                      # big sprites: find faces on a smaller copy
        from PIL import Image
        scale = 1600 / max(W, H)
        probe = probe.resize((max(1, round(W * scale)), max(1, round(H * scale))),
                             Image.BILINEAR)
    found = []
    for f in find(probe):
        x, y, w, h = f.box
        found.append(faces.Face((int(x / scale), int(y / scale), int(w / scale),
                                 int(h / scale)), f.score, f.kind))
    meta = dict(meta or {})
    if found:
        big = max(max(f.box[2], f.box[3]) for f in found)
        major = [f for f in found if max(f.box[2], f.box[3]) >= MAJOR * big]
        if len(major) > 1:
            rep = QualityReport(fails=["ambiguous_speaker"],
                                notes=[f"{len(major)} faces in one character image"])
            return CaptureResult(trimmed, source, rep, key=key, meta=meta), \
                "several faces in the image"
        sp = major[0]
        crops = cropper.candidate_crops(sp.box, W, H, None, pad=True)
        if not crops:
            return None, "no crop keeps the head"
        c = crops[0]
        piece = cropper.cut(trimmed, c.rect)
        others = [(o.box[0] - c.rect[0], o.box[1] - c.rect[1], o.box[2], o.box[3])
                  for o in found if o is not sp]
        rep = quality_validator.assess(
            piece, source=source, policy=pol,
            face=(sp.box[0] - c.rect[0], sp.box[1] - c.rect[1], sp.box[2], sp.box[3]),
            face_score=sp.score, face_kind=sp.kind, face_px=max(sp.box[2], sp.box[3]),
            others=others, ocr_checked=True)
        return CaptureResult(piece, source, rep, key=key, face=sp.box, crop=c.rect,
                             meta=meta), "face"
    if source != "renpy" or not pol.native_no_face:
        rep = QualityReport(fails=["no_face"], notes=["no face found"])
        return CaptureResult(trimmed, source, rep, key=key, meta=meta), "no face found"
    rect = cropper.head_from_sprite(trimmed)
    if rect is None:
        return None, "no face and no transparency to find the head by"
    piece = cropper.cut(trimmed, rect)
    rep = quality_validator.assess(piece, source=source, policy=pol, ocr_checked=True)
    return CaptureResult(piece, source, rep, key=key, crop=rect,
                         meta={**meta, "head_from_top": True}), "head from the sprite's top"


def extract(sprite: SpriteInfo | None, render, policy: QualityPolicy | None = None,
            tried=frozenset(), find=None) -> tuple:
    """render(sprite) -> (PIL image | None, error text). Returns (CaptureResult | None,
    reason)."""
    if sprite is None or not sprite.tag:
        return None, "the game gave no image tag for the speaker"
    if not render:
        return None, "the game can't be asked for sprites"
    key = key_for(sprite)
    if key in tried:
        return None, "this sprite was tried before"
    try:
        img, err = render(sprite)
    except Exception as e:
        img, err = None, str(e) or type(e).__name__
    if img is None:
        return None, f"the game didn't draw the sprite: {err or 'no answer'}"
    return from_image(img, "renpy", policy, key, find,
                      {"tag": sprite.tag, "attrs": list(sprite.attrs)})
