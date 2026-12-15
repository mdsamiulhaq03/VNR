"""One automatic portrait attempt: try each source in turn until one gives a picture
that is clean and certainly of the right character.

  1. the speaker's sprite, drawn by the game (Ren'Py hook v9+)
  2. the game's own image files
  3. screenshots of the window (several frames; crops clear of the interface)
  4. a cut-out of the character (optional model), when a screenshot crop was nearly
     good but the interface or background was in the way

Every attempt has a key; one that failed is not tried again this session (assets that
failed are remembered on disk too), so each retry looks at something new. Nothing is
saved over a portrait the user chose, nor over a better automatic one. No Qt here.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import cropper, quality_validator, renpy_extractor, screenshot_extractor, segmenter
from .asset_extractor import index_for
from .models import (SOURCE_RANK, CaptureRequest, CaptureResult, QualityPolicy,
                     should_replace, source_of)
from .ui_detector import PanelCache


@dataclass
class Deps:
    """What the pipeline may use (all optional: a missing one skips its source)."""
    render_sprite: Callable | None = None     # SpriteInfo -> (PIL | None, error)
    grab_frames: Callable | None = None       # () -> [PIL, ...]
    ocr: Callable | None = None               # PIL -> [(l, t, w, h), ...]
    script: object = None                     # the game's parsed Script
    find: Callable | None = None              # faces.find (tests replace it)
    segment: bool = False                     # allowed to cut characters out
    assets: bool = True                       # allowed to search the game's files


@dataclass
class Attempt:
    source: str
    key: str
    verdict: str
    score: float
    reasons: list = field(default_factory=list)

    def line(self) -> str:
        r = "; ".join(self.reasons[:3])
        return f"{self.source}: {self.verdict} {self.score:.0f}" + (f" ({r})" if r else "")


@dataclass
class Outcome:
    result: CaptureResult | None = None        # to save (None: nothing good enough)
    best: CaptureResult | None = None          # the best candidate seen (for the log)
    attempts: list = field(default_factory=list)

    def summary(self) -> str:
        return " | ".join(a.line() for a in self.attempts) or "nothing to try"


class Pipeline:
    def __init__(self, policy: QualityPolicy | None = None, cache_dir: Path | None = None):
        self.policy = policy or QualityPolicy()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.panels = PanelCache(self.cache_dir / "panels.json" if self.cache_dir else None)
        self._tried: dict[tuple, set] = {}
        self._lock = threading.Lock()

    def tried(self, game: str, name: str) -> set:
        with self._lock:
            return self._tried.setdefault((game, name), set())

    def _note(self, out: Outcome, res: CaptureResult | None, source: str, reasons,
              tried: set) -> None:
        verdict = res.report.verdict(self.policy) if res is not None else "none"
        rs = list(reasons) if isinstance(reasons, (list, tuple)) else [str(reasons)]
        if res is not None:
            rs = res.report.fails + rs
        out.attempts.append(Attempt(source, res.key if res else "", verdict,
                                    res.score if res else 0.0, rs))
        if res is not None and verdict != "save" and res.key:
            tried.add(res.key)
        if res is not None and (out.best is None or
                                (res.report.ok, res.score) > (out.best.report.ok,
                                                              out.best.score)):
            out.best = res

    def _accept(self, req: CaptureRequest, res: CaptureResult | None) -> bool:
        return should_replace(req.has_portrait, req.existing_src, req.existing_score, res,
                              self.policy)

    def run(self, req: CaptureRequest, deps: Deps) -> Outcome:
        pol = self.policy
        out = Outcome()
        tried = self.tried(req.game, req.name)

        # 1. the sprite, from the game
        if req.sprite is not None and req.sprite.tag and deps.render_sprite:
            res, why = renpy_extractor.extract(req.sprite, deps.render_sprite, pol, tried,
                                               deps.find)
            self._note(out, res, "renpy", [why], tried)
            if self._accept(req, res):
                out.result = res
                return out
        # A screenshot can't beat a sprite or asset the character already has.
        # 2. the game's files
        if deps.assets and req.folder:
            ix = index_for(req.folder, self.cache_dir / "assets" if self.cache_dir else None,
                           deps.script)
            if ix is not None:
                res, reasons = ix.extract(req.name, req.tags, req.sprite, pol, tried,
                                          deps.find)
                self._note(out, res, "asset", reasons[-3:], tried)
                if self._accept(req, res):
                    out.result = res
                    return out
        # 3. screenshots (never over a portrait from the sprite or the game's files)
        if deps.grab_frames is None:
            return out
        if req.has_portrait and SOURCE_RANK.get(source_of(req.existing_src), 0) > \
                SOURCE_RANK["screen"]:
            return out
        frames = deps.grab_frames() or []
        if not frames:
            out.attempts.append(Attempt("screen", "", "none", 0.0, ["no picture of the game"]))
            return out
        W, H = frames[0].size
        hint = req.sprite.bounds_px(W, H) if req.sprite is not None else None
        so = screenshot_extractor.extract(
            frames, regions=req.regions, hint_px=hint, ocr=deps.ocr,
            cached=self.panels.get(req.exe), policy=pol, tried=tried, find=deps.find)
        if so.mask is not None and deps.ocr is not None:
            self.panels.remember(req.exe, so.mask.learned())
        for r in so.results:                    # failed crops: not again
            if r.report.verdict(pol) != "save" and r.key:
                tried.add(r.key)
        self._note(out, so.best, "screen", so.reasons[-3:], tried)
        if self._accept(req, so.best):
            out.result = so.best
            return out
        # 4. a cut-out of the character, when a crop was close
        if deps.segment and segmenter.available() and so.best is not None and so.mask:
            res = self._segmented(frames, so, deps)
            if res is not None:
                self._note(out, res, "segment", [], tried)
                if self._accept(req, res):
                    out.result = res
        return out

    def _segmented(self, frames, so, deps: Deps) -> CaptureResult | None:
        """Cut the speaker out of the best frame, with the interface removed, and crop
        the portrait from that."""
        best = so.best
        soft = {"ui_overlap"}
        if not (set(best.report.fails) <= soft and best.face is not None
                and best.report.score >= self.policy.retry_min - 10):
            return None
        i = int(best.meta.get("frame", 0))
        img = frames[i]
        W, H = img.size
        x, y, w, h = best.face
        r = cropper.bust_rect(best.face, W, H)
        side = r[2]
        region = (max(0, r[0]), max(0, r[1]), min(W, r[0] + side) - max(0, r[0]),
                  min(H, r[1] + side) - max(0, r[1]))
        piece = img.crop((region[0], region[1], region[0] + region[2],
                          region[1] + region[3]))
        excl = [(rx - region[0], ry - region[1], rw, rh)
                for rx, ry, rw, rh in so.mask.rects_px(W, H)]
        cut = segmenter.cutout(piece, excl)
        if cut is None:
            return None
        face = (x - region[0], y - region[1], w, h)
        if so.mask.covers_point(x + w / 2, y + h / 2, W, H):
            return None                       # the face itself is behind the interface
        sp = next((f for f in so.faces[i] if f.box == best.face), None)
        rep = quality_validator.assess(
            cut, source="segment", policy=self.policy, face=face,
            face_score=sp.score if sp else 0.5, face_kind=sp.kind if sp else "anime",
            face_px=max(w, h), ocr_checked=deps.ocr is not None,
            text_in_crop=len([b for b in (deps.ocr(cut) if deps.ocr else []) or []
                              if b[3] >= 6]),
            frame=None)
        return CaptureResult(cut, "segment", rep, key=f"segment:{best.key}", face=best.face,
                             crop=region, meta={"frame": i})
