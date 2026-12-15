"""Square portrait crops around a face that keep the whole head, some shoulders, and
stay clear of the game's interface. No Qt here.

The first crop is the one portraits have always used (3.2 face-heights wide, starting
0.6 face-heights above the face), so nothing changes where nothing is in the way. When
it would reach into a dialogue box, it is moved up or sideways, then made tighter
(down to 2 face-heights), before it is given up.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .. import faces

SCALES = (faces.BUST_SCALE, 2.9, 2.6, 2.3, 2.0)
HAIRS = (faces.HAIR_ABOVE, 0.45, 0.3)


@dataclass
class Crop:
    rect: tuple            # x, y, side, side in the source image's pixels
    scale: float
    hair: float
    overlap: float = 0.0   # how much of it the exclusion mask covers
    moved: bool = False    # moved away from the interface
    padded: bool = False   # reaches outside the image (filled with transparency)


def bust_rect(face_box, width: int, height: int, scale: float = faces.BUST_SCALE,
              hair: float | None = None, pad: bool = False) -> tuple[int, int, int, int]:
    """The square bust crop (same maths as faces.crop). pad=True lets it reach outside
    the image (sprites, which get transparent padding) instead of shifting inside."""
    x, y, w, h = face_box
    side = int(max(w, h) * scale)
    if not pad:
        side = max(1, min(side, width, height))
    cx = x + w / 2
    top = y - h * (faces.HAIR_ABOVE if hair is None else hair)
    if pad:
        return int(cx - side / 2), int(top), side, side
    left = int(min(max(0, cx - side / 2), width - side))
    top = int(min(max(0, top), height - side))
    return left, top, side, side


def head_box(face_box) -> tuple[float, float, float, float]:
    """What must be inside every crop: the face, the forehead and some hair."""
    x, y, w, h = face_box
    return x - 0.1 * w, y - 0.3 * h, 1.2 * w, 1.35 * h


def keeps_head(rect, face_box, width: int, height: int) -> bool:
    hx, hy, hw, hh = head_box(face_box)
    hx, hy = max(0.0, hx), max(0.0, hy)                # the head can't go past the image
    hr, hb = min(float(width), hx + hw), min(float(height), hy + hh)
    x, y, s, s2 = rect
    return x <= hx + 0.5 and y <= hy + 0.5 and x + s >= hr - 0.5 and y + s2 >= hb - 0.5


def _inside(rect, width: int, height: int) -> bool:
    x, y, w, h = rect
    return x >= 0 and y >= 0 and x + w <= width and y + h <= height


def _move_clear(rect, face_box, width: int, height: int, mask) -> tuple | None:
    """Move a crop off the interface it touches (up above a box below the face, down
    below a bar above it, sideways from a panel beside it). None when it can't be."""
    x, y, s, _ = rect
    fx, fy, fw, fh = face_box
    fcx, fcy = fx + fw / 2, fy + fh / 2
    for _round in range(3):
        hits = mask.hits((x, y, s, s), width, height)
        if not hits:
            return x, y, s, s
        for _reg, (rx, ry, rw, rh) in hits:
            if ry >= fcy:                                  # below the face
                y = min(y, ry - s)
            elif ry + rh <= fcy:                           # above it
                y = max(y, ry + rh)
            elif rx >= fcx:                                # beside it, to the right
                x = min(x, rx - s)
            elif rx + rw <= fcx:                           # to the left
                x = max(x, rx + rw)
            else:
                return None                                # the face is in it
        x, y = int(x), int(y)
        if not _inside((x, y, s, s), width, height):
            return None
    return (x, y, s, s) if not mask.hits((x, y, s, s), width, height) else None


def candidate_crops(face_box, width: int, height: int, mask=None, pad: bool = False,
                    scales=SCALES, hairs=HAIRS, limit: int = 8) -> list[Crop]:
    """Crops to try for one face, best first: clear of the mask, widest, unmoved."""
    out: list[Crop] = []
    seen = set()
    for scale in scales:
        for hair in hairs:
            r = bust_rect(face_box, width, height, scale, hair, pad)
            ov = mask.overlap(r, width, height) if mask is not None and len(mask) else 0.0
            moved = False
            if ov > 0:
                fixed = _move_clear(r, face_box, width, height, mask)
                if fixed is not None:
                    r, ov, moved = fixed, 0.0, True
            if not keeps_head(r, face_box, width, height) or r in seen:
                continue
            seen.add(r)
            out.append(Crop(r, scale, hair, ov, moved, pad and not _inside(r, width, height)))
    out.sort(key=lambda c: (c.overlap > 0, c.overlap, -c.scale, c.moved, -c.hair))
    return out[:limit]


def cut(img, rect):
    """The crop as an image; parts outside the image are transparent."""
    from PIL import Image
    x, y, w, h = (int(v) for v in rect)
    if x >= 0 and y >= 0 and x + w <= img.width and y + h <= img.height:
        return img.crop((x, y, x + w, y + h))
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    src = img.convert("RGBA")
    canvas.paste(src.crop((max(0, x), max(0, y), min(img.width, x + w),
                           min(img.height, y + h))), (max(0, -x), max(0, -y)))
    return canvas


def has_alpha(img) -> bool:
    return img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)


def alpha_trim(img, threshold: int = 8):
    """Crop transparent padding away. Returns (image, bbox) — bbox None when the image
    is fully transparent; images without transparency come back as they are."""
    if not has_alpha(img):
        return img, (0, 0, img.width, img.height)
    rgba = img.convert("RGBA")
    a = np.asarray(rgba.getchannel("A"))
    ys, xs = np.nonzero(a > threshold)
    if ys.size == 0:
        return rgba, None
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    return rgba.crop(box), (box[0], box[1], box[2] - box[0], box[3] - box[1])


def on_grey(img, level: int = 128):
    """A transparent sprite over plain grey (what the face finders expect)."""
    from PIL import Image
    if not has_alpha(img):
        return img.convert("RGB")
    rgba = img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (level, level, level, 255))
    return Image.alpha_composite(bg, rgba).convert("RGB")


def head_from_sprite(img) -> tuple[int, int, int, int] | None:
    """No face found on a sprite: a square around the top of the figure (its head),
    from the transparency. None for an image without transparency."""
    if not has_alpha(img):
        return None
    a = np.asarray(img.convert("RGBA").getchannel("A")) > 8
    ys = np.flatnonzero(a.any(axis=1))
    if ys.size == 0:
        return None
    top, bottom = int(ys[0]), int(ys[-1]) + 1
    fig_h = bottom - top
    xs_all = np.flatnonzero(a.any(axis=0))
    fig_w = int(xs_all[-1] - xs_all[0] + 1)
    side = int(min(max(fig_h * 0.36, 1), max(fig_w, 1) * 1.1, fig_h))
    band = a[top:top + max(1, side // 2)]
    cols = np.flatnonzero(band.any(axis=0))
    cx = (cols[0] + cols[-1] + 1) / 2 if cols.size else img.width / 2
    return int(cx - side / 2), int(top - 0.04 * side), side, side
