"""Portraits from screenshots of the game window: the universal fallback, for every
game (OCR, clipboard and hooked ones). No Qt here.

A few frames are taken over half a second after a line appears. Each one is looked at
on its own: the faces on it, which of them is the speaker, crops that stay clear of the
interface, and a quality score. The best crop of the best frame wins. Frames from a fade
or an animation (their brightness or picture differs from the others) are dropped.

The speaker is only ever taken to be:
  - the one face on screen, or
  - the face inside the speaker's sprite, when the Ren'Py hook says where it is.
Several faces with no such hint: nothing is saved (the biggest face is not
necessarily the one speaking).
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field

import numpy as np

from .. import faces
from . import cropper, quality_validator
from .models import CaptureResult, QualityPolicy, QualityReport
from .ui_detector import ExclusionMask, build_mask

FRAME_DELAYS_MS = (0, 150, 300, 450)
MAJOR = 0.35            # faces smaller than this (vs. the biggest) are not "people"
MAX_CROPS = 4           # crops tried per frame


def grab_frames(grab, delays_ms=FRAME_DELAYS_MS, sleep=time.sleep) -> list:
    """Call grab() at each delay (ms after the first); frames that fail are skipped."""
    out, t0 = [], time.monotonic()
    for d in delays_ms:
        wait = d / 1000.0 - (time.monotonic() - t0)
        if wait > 0:
            sleep(wait)
        try:
            img = grab()
        except Exception:
            img = None
        if img is not None:
            out.append(img)
    return out


def _small(img) -> np.ndarray:
    from PIL import Image
    return np.asarray(img.convert("L").resize((64, 36), Image.BILINEAR), np.float32) / 255.0


def frame_hash(img) -> str:
    q = (_small(img) * 15).astype(np.uint8).tobytes()
    return hashlib.sha1(q).hexdigest()[:10]


def frame_context(frames, policy: QualityPolicy) -> list[dict]:
    """Per frame: {"fade", "diff", "single", "mean"}. A frame much darker than the
    brightest is mid-fade; frames that keep getting brighter or darker to the end mean
    the whole capture is inside a transition."""
    if not frames:
        return []
    if len(frames) == 1:
        m = float(_small(frames[0]).mean())
        return [{"fade": False, "diff": 0.0, "single": True, "mean": m}]
    smalls = [_small(f) for f in frames]
    means = [float(s.mean()) for s in smalls]
    hi = max(means) or 1e-3
    steps = np.diff(means)
    still_fading = (len(steps) >= 2 and (np.all(steps > 0.004) or np.all(steps < -0.004))
                    and abs(means[-1] - means[0]) / hi > policy.fade_delta)
    fades = []
    for i, f in enumerate(frames):
        fade = still_fading or (hi - means[i]) / hi > policy.fade_delta
        if f.size != frames[0].size:
            fade = True                         # the window changed size meanwhile
        fades.append(bool(fade))
    # movement is measured among the settled frames only (a fade isn't movement)
    settled = [s for s, fd in zip(smalls, fades) if not fd]
    med = np.median(np.stack(settled), axis=0) if len(settled) >= 2 else None
    out = []
    for i in range(len(frames)):
        if fades[i] or med is None:
            diff, single = 0.0, not fades[i]    # one settled frame: nothing to compare
        else:
            diff, single = float(np.abs(smalls[i] - med).mean()), False
        out.append({"fade": fades[i], "diff": diff, "single": single, "mean": means[i]})
    return out


def _center_in(box, rect) -> bool:
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    rx, ry, rw, rh = rect
    return rx <= cx <= rx + rw and ry <= cy <= ry + rh


def associate(found, hint_px=None, mask: ExclusionMask | None = None,
              size=(1, 1)) -> tuple:
    """(speaker Face | None, other faces, why). Faces inside the interface (e.g. a
    side image in the dialogue box) are left out."""
    W, H = size
    people = [f for f in found if not (mask is not None and len(mask) and
                                       mask.covers_point(f.box[0] + f.box[2] / 2,
                                                         f.box[1] + f.box[3] / 2, W, H))]
    if not people:
        return None, [], "no face" if not found else "faces only inside the interface"
    big = max(max(f.box[2], f.box[3]) for f in people)
    major = [f for f in people if max(f.box[2], f.box[3]) >= MAJOR * big]
    if hint_px is not None:
        inside = [f for f in major if _center_in(f.box, hint_px)]
        if len(inside) == 1:
            sp = inside[0]
            return sp, [f for f in people if f is not sp], "the speaker's sprite"
        if len(inside) > 1:
            return None, people, "several faces in the speaker's sprite"
        if len(major) > 1:
            return None, people, "no face where the speaker's sprite is"
    if len(major) == 1:
        sp = major[0]
        return sp, [f for f in people if f is not sp], "the only face"
    return None, people, f"{len(major)} faces and no way to tell who is speaking"


def _eye_energy(img, box) -> float:
    """Edge energy across the eyes (higher when they are open)."""
    x, y, w, h = box
    band = (int(x + 0.15 * w), int(y + 0.30 * h), max(2, int(0.7 * w)), max(2, int(0.25 * h)))
    return quality_validator.sharpness(img, band)


def _iou(a, b) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0]))
    ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def _rel(box, rect) -> tuple:
    return box[0] - rect[0], box[1] - rect[1], box[2], box[3]


def _inside_crop(box, rect, frac: float = 0.5) -> bool:
    x, y, w, h = box
    rx, ry, rw, rh = rect
    iw = max(0, min(x + w, rx + rw) - max(x, rx))
    ih = max(0, min(y + h, ry + rh) - max(y, ry))
    return w * h > 0 and iw * ih >= frac * w * h


def _text_in(rect, boxes) -> int:
    n = 0
    for b in boxes or ():
        if _inside_crop(b[:4], rect, 0.3):
            n += 1
    return n


@dataclass
class ScreenOutcome:
    best: CaptureResult | None = None                    # best candidate (any verdict)
    results: list = field(default_factory=list)          # every candidate scored
    mask: ExclusionMask | None = None
    faces: list = field(default_factory=list)            # per frame: list[Face]
    speaker: list = field(default_factory=list)          # per frame: Face | None
    reasons: list = field(default_factory=list)


def extract(frames, *, regions=None, hint_px=None, ocr=None, cached=(),
            policy: QualityPolicy | None = None, tried=frozenset(),
            find=None, detect_panels: bool = True) -> ScreenOutcome:
    """Score portrait crops of the speaker across `frames` (PIL images of the window).

    ocr(img) -> [(left, top, width, height), ...] text boxes, or None (no OCR);
    cached: Regions remembered for this game; tried: attempt keys not to repeat."""
    pol = policy or QualityPolicy()
    find = find or faces.find
    out = ScreenOutcome()
    if not frames:
        out.reasons.append("no frames")
        return out
    first = frames[0]
    W, H = first.size
    boxes = []
    if ocr is not None:
        try:
            boxes = list(ocr(first) or [])
        except Exception as e:
            out.reasons.append(f"OCR failed: {e}")
            ocr = None
    out.mask = mask = build_mask(first, regions, boxes, cached, detect=detect_panels)
    ctx = frame_context(frames, pol)

    speakers = []
    for i, img in enumerate(frames):
        found = find(img) if img.size == (W, H) else []
        sp, others, why = associate(found, hint_px, mask, (W, H))
        out.faces.append(found)
        out.speaker.append(sp)
        speakers.append((sp, others, why))
    # eyes: compare the same face across frames (a blink loses to an open-eyed frame)
    ref = next((s for s, _o, _w in speakers if s is not None), None)
    energies = []
    for i, (sp, _o, _w) in enumerate(speakers):
        if sp is not None and ref is not None and _iou(sp.box, ref.box) > 0.3:
            energies.append(_eye_energy(frames[i], sp.box))
        else:
            energies.append(None)
    top = max([e for e in energies if e] or [0.0])

    for i, img in enumerate(frames):
        sp, others, why = speakers[i]
        if sp is None:
            out.reasons.append(f"frame {i + 1}: {why}")
            if "tell who" in why or "several" in why or "no face where" in why:
                rep = QualityReport(fails=["ambiguous_speaker"], notes=[why])
                out.results.append(CaptureResult(img, "screen", rep,
                                                 key=f"screen:{frame_hash(img)}:amb",
                                                 meta={"frame": i}))
            continue
        fctx = dict(ctx[i])
        if energies[i] is not None and top > 0:
            fctx["eyes"] = energies[i] / top
        fh = frame_hash(img)
        clipped = faces_clipped(sp.box, W, H)
        crops = cropper.candidate_crops(sp.box, W, H, mask)[:MAX_CROPS]
        if not crops:
            out.reasons.append(f"frame {i + 1}: no crop keeps the head clear of the "
                               "interface")
        for k, c in enumerate(crops):
            key = f"screen:{fh}:{c.rect[0]},{c.rect[1]},{c.rect[2]}"
            if key in tried:
                continue
            piece = cropper.cut(img, c.rect)
            in_crop = [_rel(o.box, c.rect) for o in others if _inside_crop(o.box, c.rect)]
            rep = quality_validator.assess(
                piece, source="screen", policy=pol, face=_rel(sp.box, c.rect),
                face_score=sp.score, face_kind=sp.kind, face_px=max(sp.box[2], sp.box[3]),
                face_clipped=clipped, others=in_crop, overlap=c.overlap,
                text_in_crop=_text_in(c.rect, boxes), ocr_checked=ocr is not None,
                frame=fctx)
            out.results.append(CaptureResult(piece, "screen", rep, key=key, face=sp.box,
                                             crop=c.rect,
                                             meta={"frame": i, "crop": k, "why": why,
                                                   "moved": c.moved, "scale": c.scale}))

    # The best candidates get one more OCR pass on the crop itself, at full size (small
    # text can hide from the whole-frame pass).
    # Text found in one crop is put back on the frame, so the other crops that hold it
    # fail too; the next best crop is then checked, until one is clean.
    if ocr is not None:
        for _round in range(4):
            ranked = sorted(out.results, key=lambda r: (not r.report.ok, -r.score))
            r = ranked[0] if ranked else None
            if r is None or not r.report.ok or r.crop is None:
                break
            try:
                found = [b for b in (ocr(r.image) or []) if b[3] >= 6]
            except Exception:
                found = []
            if not found:
                r.report.notes.append("crop checked for text")
                break
            cx, cy = r.crop[0], r.crop[1]
            seen = [(b[0] + cx, b[1] + cy, b[2], b[3]) for b in found]
            frame = r.meta.get("frame")
            for o in out.results:
                if o.crop is not None and o.meta.get("frame") == frame and                         _text_in(o.crop, seen) and "text_in_crop" not in o.report.fails:
                    o.report.fails.append("text_in_crop")
                    o.report.parts["ui"] = 0.0
    ranked = sorted(out.results, key=lambda r: (not r.report.ok, -r.score))
    out.best = ranked[0] if ranked else None
    return out


def faces_clipped(box, width: int, height: int, margin: int = 2) -> bool:
    """A face touching the window's edge is (probably) cut off."""
    x, y, w, h = box
    return x <= margin or y <= margin or x + w >= width - margin or y + h >= height - margin
