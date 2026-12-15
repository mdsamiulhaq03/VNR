"""Is a portrait candidate good enough to keep? A score from 0 to 100 plus mandatory
failures that reject it whatever the score (the wrong or an uncertain person, text or
interface in the picture, a fade, a cut-off face). No Qt here.

Parts (each 0..1, weighted by QualityPolicy.weights):
  face        how sure the face finder is
  sharpness   Laplacian variance of the face, at a fixed size (blur, upscaled frames)
  ui          no interface or text (checked by OCR where there can be any)
  visibility  the face's size and place in the square, other faces nearby
  exposure    brightness, clipping and contrast
  stability   the frame matches its neighbours (no fade or animation in progress)
"""
from __future__ import annotations

import math

import numpy as np

from .models import QualityPolicy, QualityReport

SHARP_LO, SHARP_HI = 8.0, 120.0     # Laplacian variance of a face at 160 px: blurry..sharp


def _clamp(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else float(v)


def luminance(img) -> tuple[np.ndarray, np.ndarray | None]:
    """(luminance 0..1, alpha weights or None) of a PIL image."""
    if img.mode in ("RGBA", "LA"):
        rgba = np.asarray(img.convert("RGBA"), np.float32) / 255.0
        lum = rgba[..., 0] * 0.299 + rgba[..., 1] * 0.587 + rgba[..., 2] * 0.114
        return lum, rgba[..., 3]
    return np.asarray(img.convert("L"), np.float32) / 255.0, None


def sharpness(img, box=None) -> float:
    """Laplacian variance of `box` (x, y, w, h; the whole image when None), measured at
    160 px high so big and small faces compare."""
    import cv2
    from PIL import Image
    im = img
    if box is not None:
        x, y, w, h = (int(v) for v in box)
        x, y = max(0, x), max(0, y)
        im = img.crop((x, y, min(img.width, x + max(1, w)), min(img.height, y + max(1, h))))
    if im.width < 4 or im.height < 4:
        return 0.0
    from .cropper import on_grey
    g = on_grey(im).convert("L")
    g = g.resize((max(4, round(g.width * 160 / g.height)), 160), Image.BILINEAR)
    lap = cv2.Laplacian(np.asarray(g, np.float32), cv2.CV_32F)
    return float(lap.var())


def sharpness_part(v: float) -> float:
    if v <= SHARP_LO:
        return 0.0
    return _clamp((math.log10(v) - math.log10(SHARP_LO)) /
                  (math.log10(SHARP_HI) - math.log10(SHARP_LO)))


def exposure_part(img) -> tuple[float, float, list[str]]:
    """(part 0..1, mean brightness, notes)."""
    lum, alpha = luminance(img)
    if alpha is not None:
        wgt = alpha > 0.1
        vals = lum[wgt] if wgt.any() else lum.reshape(-1)
    else:
        vals = lum.reshape(-1)
    if vals.size == 0:
        return 0.0, 0.0, ["empty"]
    m, s = float(vals.mean()), float(vals.std())
    notes = []
    part = 1.0
    if m < 0.18:
        part -= (0.18 - m) / 0.18 * 0.8
        notes.append("dark")
    elif m > 0.85:
        part -= (m - 0.85) / 0.15 * 0.6
        notes.append("bright")
    clip = float(((vals < 0.02) | (vals > 0.98)).mean())
    if clip > 0.35:
        part -= 0.4
        notes.append("clipped")
    if s < 0.05:
        part -= 0.5
        notes.append("flat")
    return _clamp(part), m, notes


def face_part(score: float, kind: str) -> float:
    thr = 0.5 if kind == "scrfd" else 0.35
    return 0.5 + 0.5 * _clamp((score - thr) / max(0.05, 0.85 - thr))


def assess(img, *, source: str, policy: QualityPolicy | None = None,
           face=None, face_score: float = 0.0, face_kind: str = "",
           face_px: float | None = None, face_clipped: bool = False,
           others=(), overlap: float = 0.0, text_in_crop: int = 0,
           ocr_checked: bool = False, frame: dict | None = None,
           ambiguous: bool = False) -> QualityReport:
    """Score one candidate.

    img          the cropped candidate (PIL)
    face         the speaker's face box (x, y, w, h) in img's pixels, None = not found
    face_px      the face's height in the source image (before scaling)
    others       other faces' boxes in img's pixels
    overlap      how much of the crop the exclusion mask covers (0..1)
    text_in_crop OCR text boxes inside the crop
    ocr_checked  OCR looked at this crop (or the source can't have interface: sprites)
    frame        {"fade": bool, "diff": 0..1, "single": bool, "eyes": 0..1} for
                 screenshots; None for sprites and assets (always stable)
    """
    pol = policy or QualityPolicy()
    rep = QualityReport()
    fails, notes, parts = rep.fails, rep.notes, rep.parts
    W, H = img.size
    clean_source = source in ("renpy", "asset")

    # identity
    if ambiguous:
        fails.append("ambiguous_speaker")

    # face
    if face is None:
        if source == "renpy" and pol.native_no_face:
            parts["face"] = 0.6
            notes.append("no face found: head from the sprite")
        else:
            parts["face"] = 0.0
            fails.append("no_face")
    else:
        parts["face"] = face_part(face_score, face_kind)

    # sharpness (the face when there is one: a sharp background can't hide a blurry face)
    sv = sharpness(img, face)
    parts["sharpness"] = sharpness_part(sv)
    if parts["sharpness"] < 0.25:
        notes.append(f"blurry ({sv:.0f})")

    # interface and text
    if overlap > 0.0:
        fails.append("ui_overlap")
    if text_in_crop:
        fails.append("text_in_crop")
    parts["ui"] = 0.0 if (overlap or text_in_crop) else \
        1.0 if (ocr_checked or clean_source) else 0.75
    if not (ocr_checked or clean_source):
        notes.append("text not checked")

    # the face in the square
    vis = 1.0
    if face is not None:
        fx, fy, fw, fh = face
        side = float(min(W, H)) or 1.0
        rel = max(fw, fh) / side
        if rel < 0.18:
            vis -= (0.18 - rel) / 0.18 * 0.6
            notes.append("face small in the picture")
        elif rel > 0.6:
            vis -= min(0.6, (rel - 0.6) / 0.4 * 0.6)
            notes.append("face fills the picture")
        dx = abs((fx + fw / 2) / W - 0.5)
        if dx > 0.2:
            vis -= min(0.4, (dx - 0.2) * 2)
            notes.append("face off-centre")
        if fy / H > 0.5:
            vis -= 0.3
            notes.append("face low in the picture")
        if face_clipped:
            fails.append("face_clipped")
        if face_px is not None and face_px < pol.min_face_px:
            fails.append("face_small")
        big = max(fw, fh)
        for o in others or ():
            if max(o[2], o[3]) >= pol.second_face * big:
                fails.append("second_face")
                break
            vis -= 0.1
    else:
        vis = 0.7 if source == "renpy" else 0.0
    parts["visibility"] = _clamp(vis)

    # exposure
    ep, mean, enotes = exposure_part(img)
    parts["exposure"] = ep
    notes.extend(enotes)
    if mean < pol.min_brightness and "empty" not in enotes:
        fails.append("too_dark")

    # stability
    if frame is None:
        parts["stability"] = 1.0
    elif frame.get("fade"):
        parts["stability"] = 0.0
        fails.append("transition")
    else:
        diff = float(frame.get("diff") or 0.0)
        parts["stability"] = 0.8 if frame.get("single") else _clamp(1.0 - diff / 0.08)
        if parts["stability"] < 0.5:
            notes.append("moving")

    w = pol.weights
    total = sum(float(w.get(k, 0)) for k in parts) or 1.0
    rep.score = 100.0 * sum(float(w.get(k, 0)) * v for k, v in parts.items()) / total
    eyes = frame.get("eyes") if frame else None
    if eyes is not None and eyes < 0.7:                 # eyes look closed vs. other frames
        rep.score -= 6.0                                # another frame is likely better
        notes.append("eyes closed?")
    rep.score = max(0.0, min(100.0, rep.score))
    rep.fails = list(dict.fromkeys(fails))
    return rep
