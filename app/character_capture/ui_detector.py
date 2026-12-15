"""Where the game's interface is on a screenshot, so a portrait never shows it.

The exclusion mask joins:
  - the dialogue and name areas the user set for OCR (fractions of the window),
  - text OCR finds on the frame, grown to the panel around it,
  - panels found by their edges (a straight brightness step across much of the width:
    the top of a dialogue box, the edge of a menu bar) that have text in them,
  - panels learned before for the same game (kept as fractions, so a resized window
    or fullscreen still lines up).

A panel without text in it is never guessed from edges alone: a long straight edge can
just as well be a table or a window in the background, and character art must not be
cut away for nothing. No Qt here.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

from .models import NormRect, Region

EDGE_STEP = 14.0          # grey levels: a panel's border is at least this sharp...
EDGE_SPAN = 0.40          # ...across this much of the width
SMALL_W = 480             # panels are found on a copy this wide


def _iou(a: NormRect, b: NormRect) -> float:
    ix = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    iy = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    inter = ix * iy
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def _contains(r: NormRect, px: float, py: float) -> bool:
    return r.x <= px <= r.x + r.w and r.y <= py <= r.y + r.h


class ExclusionMask:
    """Regions (fractions of the image) a portrait crop must stay out of."""

    def __init__(self, regions=()):
        self.regions: list[Region] = list(regions)

    def add(self, region: Region) -> None:
        r = region.rect.clamp()
        if r.w <= 0 or r.h <= 0:
            return
        self.regions.append(Region(r, region.kind, region.source))

    def __len__(self) -> int:
        return len(self.regions)

    def rects_px(self, width: int, height: int) -> list[tuple[int, int, int, int]]:
        return [r.rect.to_px(width, height) for r in self.regions]

    def bitmap(self, width: int, height: int, step: int = 4) -> np.ndarray:
        """A boolean picture of the mask, `step` pixels per cell."""
        h, w = max(1, height // step), max(1, width // step)
        m = np.zeros((h, w), bool)
        for x, y, rw, rh in self.rects_px(width, height):
            m[max(0, y // step):max(0, (y + rh + step - 1) // step),
              max(0, x // step):max(0, (x + rw + step - 1) // step)] = True
        return m

    def overlap(self, rect, width: int, height: int) -> float:
        """How much of `rect` (x, y, w, h in pixels) the mask covers, 0..1."""
        x, y, w, h = rect
        if w <= 0 or h <= 0 or not self.regions:
            return 0.0
        total = 0.0
        hits = []
        for rx, ry, rw, rh in self.rects_px(width, height):
            ix = max(0, min(x + w, rx + rw) - max(x, rx))
            iy = max(0, min(y + h, ry + rh) - max(y, ry))
            if ix and iy:
                hits.append((rx, ry, rw, rh))
                total += ix * iy
        if len(hits) > 1:                     # overlapping regions: count once
            step = 4
            bm = self.bitmap(width, height, step)
            sub = bm[max(0, y // step):max(0, (y + h) // step),
                     max(0, x // step):max(0, (x + w) // step)]
            return float(sub.mean()) if sub.size else 0.0
        return min(1.0, total / (w * h))

    def hits(self, rect, width: int, height: int) -> list[tuple[Region, tuple]]:
        """The regions `rect` touches, with their pixel boxes."""
        x, y, w, h = rect
        out = []
        for reg in self.regions:
            rx, ry, rw, rh = reg.rect.to_px(width, height)
            if min(x + w, rx + rw) > max(x, rx) and min(y + h, ry + rh) > max(y, ry):
                out.append((reg, (rx, ry, rw, rh)))
        return out

    def covers_point(self, px: float, py: float, width: int, height: int) -> bool:
        fx, fy = px / width, py / height
        return any(_contains(r.rect, fx, fy) for r in self.regions)

    def learned(self) -> list[Region]:
        """The regions found on screen (worth remembering for this game)."""
        return [r for r in self.regions if r.source in ("ocr", "auto")]


# ---------------------------------------------------------------- the user's areas
def config_regions(regions: dict | None) -> list[Region]:
    """The OCR areas from the settings ({"text": [fx, fy, fw, fh], "name": [...]}),
    padded a little: the text area is set inside the box, the box is bigger."""
    out = []
    for key, kind, px, py in (("text", "dialogue", 0.02, 0.15), ("name", "name", 0.01, 0.25)):
        f = (regions or {}).get(key)
        if not f or len(f) != 4:
            continue
        try:
            x, y, w, h = (float(v) for v in f)
        except (TypeError, ValueError):
            continue
        if w <= 0 or h <= 0:
            continue
        dx, dy = px, h * py + 0.005             # the panel's own edges are found below
        out.append(Region(NormRect(x - dx, y - dy, w + 2 * dx, h + 2 * dy).clamp(),
                          kind, "config"))
    return out


# ---------------------------------------------------------------- panels by their edges
def _gray_small(img) -> np.ndarray:
    from PIL import Image
    im = img.convert("L")
    if im.width > SMALL_W:
        im = im.resize((SMALL_W, max(1, round(im.height * SMALL_W / im.width))),
                       Image.BILINEAR)
    return np.asarray(im, np.float32)


def _runs(row: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """Runs of True in a boolean row, joining gaps up to `gap` cells."""
    idx = np.flatnonzero(row)
    if idx.size == 0:
        return []
    out, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > gap + 1:
            out.append((int(start), int(prev) + 1))
            start = i
        prev = i
    out.append((int(start), int(prev) + 1))
    return out


def edges(img, step: float = EDGE_STEP, span: float = EDGE_SPAN) -> list[tuple]:
    """Horizontal panel borders: (y, x0, x1, sign) as fractions; sign -1 when it is
    darker below the line (the top of a dark box), +1 when lighter."""
    g = _gray_small(img)
    h, w = g.shape
    k = 3
    if h < 4 * k:
        return []
    cs = np.cumsum(np.vstack([np.zeros((1, w), np.float32), g]), axis=0)
    ys = np.arange(k, h - k)
    above = (cs[ys] - cs[ys - k]) / k
    below = (cs[ys + k] - cs[ys]) / k
    d = below - above
    found = []
    for sign in (-1, 1):
        strong = (d * sign) > step
        for i, y in enumerate(ys):
            for x0, x1 in _runs(strong[i], gap=max(2, w // 50)):
                if (x1 - x0) >= span * w:
                    found.append((y, x0, x1, sign))
    # one edge per border: the strongest row of each group of neighbouring rows
    found.sort(key=lambda e: (e[3], e[0]))
    groups: list[list] = []                    # [first row, last row, x0, x1, sign]
    for y, x0, x1, sign in found:
        g = next((g for g in reversed(groups) if g[4] == sign and 0 <= y - g[1] <= 2
                  and min(x1, g[3]) > max(x0, g[2])), None)
        if g is not None:
            g[1], g[2], g[3] = y, min(g[2], x0), max(g[3], x1)
        else:
            groups.append([y, y, x0, x1, sign])
    # the border is in the middle of the rows that see it
    out = [(float(g[0] + g[1]) / 2 / h, g[2] / w, g[3] / w, g[4]) for g in groups]
    return sorted(out)


def grow_to_panel(es, box: NormRect, reach: float = 0.25,
                  gap: float = 0.004) -> NormRect | None:
    """The panel around a block of text: from the nearest border above the text to the
    nearest opposite border below it (or the screen's edge close by). The text's own
    edges are inside the block, so they never count. None when no border frames it."""
    def covers(e):
        return min(e[2], box.x + box.w) - max(e[1], box.x) >= 0.5 * box.w
    top_y, bot_y = box.y, box.y + box.h
    above = [e for e in es if top_y - reach <= e[0] < top_y - gap and covers(e)]
    if not above:
        return None
    top = max(above, key=lambda e: e[0])                  # the nearest one
    below = [e for e in es if bot_y + gap < e[0] <= bot_y + reach and covers(e)
             and e[3] == -top[3]]
    if below:
        bot = min(below, key=lambda e: e[0])
        y1, x0, x1 = bot[0], min(top[1], bot[1]), max(top[2], bot[2])
    elif 1.0 - bot_y <= reach:
        y1, x0, x1 = 1.0, top[1], top[2]                  # the box reaches the bottom
    else:
        return None
    x0, x1 = min(x0, box.x), max(x1, box.x + box.w)
    r = NormRect(x0, top[0], x1 - x0, y1 - top[0])
    return r if 0 < r.w * r.h <= 0.5 else None


# ---------------------------------------------------------------- text from OCR
def _norm_boxes(boxes, width: int, height: int) -> list[NormRect]:
    out = []
    for b in boxes or ():
        try:
            l, t, w, h = (float(v) for v in b[:4])
        except (TypeError, ValueError):
            continue
        if w > 0 and h > 0:
            out.append(NormRect(l / width, t / height, w / width, h / height))
    return out


def _cluster(boxes: list[NormRect]) -> list[list[NormRect]]:
    """Text lines that belong together (close above / below each other)."""
    groups: list[list[NormRect]] = []
    for b in sorted(boxes, key=lambda r: r.y):
        for g in groups:
            last = g[-1]
            gap = b.y - (last.y + last.h)
            if gap < 1.6 * max(b.h, last.h) and \
                    min(b.x + b.w, max(r.x + r.w for r in g)) > min(r.x for r in g) - 0.15:
                g.append(b)
                break
        else:
            groups.append([b])
    return groups


def build_mask(img, regions: dict | None = None, ocr_boxes=None, cached=None,
               detect: bool = True) -> ExclusionMask:
    """The exclusion mask for one frame. ocr_boxes: (left, top, width, height) pixels
    of text OCR found on `img`; cached: Regions remembered for this game."""
    W, H = img.size
    mask = ExclusionMask()
    for r in config_regions(regions):
        mask.add(r)
    for r in cached or ():
        mask.add(Region(r.rect, r.kind, "cache"))
    texts = _norm_boxes(ocr_boxes, W, H)
    es = edges(img) if detect and (texts or regions) else []
    # the dialogue area the user set: grown to its whole box
    for f in [(regions or {}).get("text")]:
        if es and f and len(f) == 4:
            try:
                g = grow_to_panel(es, NormRect(*(float(v) for v in f)).clamp())
            except (TypeError, ValueError):
                g = None
            if g is not None:
                mask.add(Region(g, "panel", "auto"))
    rest = [t for t in texts
            if not any(_contains(r.rect, t.x + t.w / 2, t.y + t.h / 2) for r in mask.regions)]
    groups = []
    for g in _cluster(rest):             # text in a bordered panel: all of the panel
        x0, x1 = min(t.x for t in g), max(t.x + t.w for t in g)
        y0, y1 = min(t.y for t in g), max(t.y + t.h for t in g)
        lh = float(np.median([t.h for t in g]))     # a border is clear of the text
        p = grow_to_panel(es, NormRect(x0, y0, x1 - x0, y1 - y0),
                          gap=max(0.008, 0.5 * lh)) if es else None
        if p is not None:
            mask.add(Region(p, "panel", "auto"))
        else:
            groups.append(g)
    for g in groups:
        lh = float(np.median([t.h for t in g]))
        x0, x1 = min(t.x for t in g), max(t.x + t.w for t in g)
        y0, y1 = min(t.y for t in g), max(t.y + t.h for t in g)
        many = len(g) >= 2 or (x1 - x0) > 0.25
        kind = "dialogue" if many and y0 > 0.45 else ("menu" if lh < 0.035 else "text")
        pad_x = 0.04 if many else 0.6 * lh
        pad_y = 1.0 * lh if many else 0.5 * lh
        mask.add(Region(NormRect(x0 - pad_x, y0 - pad_y, x1 - x0 + 2 * pad_x,
                                 y1 - y0 + 2 * pad_y).clamp(), kind, "ocr"))
    return mask


# ---------------------------------------------------------------- remembered panels
class PanelCache:
    """Panels found before, per game exe, as fractions of the window (JSON file)."""
    MAX = 12

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._data: dict | None = None

    def _load(self) -> dict:
        if self._data is None:
            self._data = {}
            if self.path and self.path.is_file():
                try:
                    d = json.loads(self.path.read_text("utf-8"))
                    if isinstance(d, dict):
                        self._data = d
                except (OSError, ValueError):
                    pass
        return self._data

    def get(self, exe: str) -> list[Region]:
        with self._lock:
            out = []
            for v in self._load().get((exe or "").lower(), []):
                try:
                    x, y, w, h, kind = v
                    out.append(Region(NormRect(float(x), float(y), float(w), float(h)),
                                      str(kind), "cache"))
                except (TypeError, ValueError):
                    continue
            return out

    def remember(self, exe: str, regions: list[Region]) -> None:
        """Keep the panels that were found on screen (dialogue boxes, menus)."""
        key = (exe or "").lower()
        if not key or not regions:
            return
        with self._lock:
            have = self._load().setdefault(key, [])
            rects = [NormRect(*v[:4]) for v in have]
            changed = False
            for r in regions:
                if r.kind not in ("panel", "dialogue", "menu", "name"):
                    continue
                if any(_iou(r.rect, o) > 0.6 for o in rects):
                    continue
                have.append(r.rect.as_list() + [r.kind])
                rects.append(r.rect)
                changed = True
            del have[:-self.MAX]
            if changed and self.path:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(self._data), "utf-8")
                    tmp.replace(self.path)
                except OSError:
                    pass
