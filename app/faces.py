"""Find faces on a game screenshot, for "portrait from the speaker's face".

Two small ONNX detectors run on every image and their boxes are merged:
  - SCRFD (InsightFace): realistic and 3D-rendered faces (Daz, Honey Select).
  - deepghs anime face detector (YOLOv8): anime faces, incl. 3D anime (Koikatsu).
Both run on the CPU with onnxruntime. A missing or broken model is skipped (logged
once); find() never raises. No Qt here.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import applog

MIN_SIDE = 40            # px: smaller "faces" are background extras or noise
SCRFD_SCORE = 0.5
ANIME_SCORE = 0.35       # the model's own best-F1 threshold is ~0.3
IOU_MERGE = 0.4
BUST_SCALE = 3.2         # portrait: a square this many face-heights wide (to the chest)
HAIR_ABOVE = 0.6         # ...starting this many face-heights above the face
THUMB_SCALE = 1.6        # the picker's close-up (tells two people apart)

MODELS = {"scrfd": "scrfd_2.5g.onnx", "anime": "anime_face_s.onnx"}


def model_dir() -> Path:
    """assets/models (inside the exe when frozen)."""
    import sys
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    return Path(base) / "assets" / "models"


MODEL_DIR: Path | None = None          # tests / the model check point this elsewhere


@dataclass
class Face:
    box: tuple[int, int, int, int]       # x, y, w, h in image pixels
    score: float
    kind: str                            # "scrfd" | "anime"


_lock = threading.Lock()
_sessions: dict[str, object] = {}
_failed: set[str] = set()


def _session(kind: str):
    """The cached onnxruntime session for a detector, or None (missing / broken)."""
    with _lock:
        if kind in _sessions:
            return _sessions[kind]
        if kind in _failed:
            return None
        try:
            import onnxruntime as ort
            f = (MODEL_DIR or model_dir()) / MODELS[kind]
            if not f.is_file():
                raise FileNotFoundError(str(f))
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            s = ort.InferenceSession(str(f), opts, providers=["CPUExecutionProvider"])
        except Exception as e:
            _failed.add(kind)
            applog.warn("app", f"face finder {kind} not available: {e}")
            return None
        _sessions[kind] = s
        return s


def _letterbox(rgb: np.ndarray, size: int = 640):
    """Scale the longer side to `size`, pad bottom/right. Returns (canvas, scale)."""
    import cv2
    h, w = rgb.shape[:2]
    scale = size / max(h, w)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = np.zeros((size, size, 3), np.uint8)
    canvas[:nh, :nw] = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
    return canvas, scale


def _scrfd(rgb: np.ndarray) -> list[Face]:
    s = _session("scrfd")
    if s is None:
        return []
    img, scale = _letterbox(rgb)
    blob = ((img.astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[None]
    outs = s.run(None, {s.get_inputs()[0].name: blob})
    n = len(outs) // 3                     # scores, boxes, (landmarks) per stride
    strides = (8, 16, 32, 64, 128)[:n]
    faces = []
    for i, st in enumerate(strides):
        scores, dist = outs[i].reshape(-1), outs[i + n].reshape(-1, 4) * st
        side = 640 // st
        per = scores.shape[0] // (side * side)          # anchors per location (2)
        ys, xs = np.mgrid[:side, :side]
        centres = np.stack([xs, ys], -1).reshape(-1, 2) * st
        centres = np.repeat(centres, per, axis=0)
        for k in np.where(scores >= SCRFD_SCORE)[0]:
            cx, cy = centres[k]
            x1, y1 = cx - dist[k, 0], cy - dist[k, 1]
            x2, y2 = cx + dist[k, 2], cy + dist[k, 3]
            faces.append(Face((x1 / scale, y1 / scale, (x2 - x1) / scale, (y2 - y1) / scale),
                              float(scores[k]), "scrfd"))
    return faces


def _anime(rgb: np.ndarray) -> list[Face]:
    s = _session("anime")
    if s is None:
        return []
    img, scale = _letterbox(rgb)
    blob = (img.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
    out = s.run(None, {s.get_inputs()[0].name: blob})[0][0]
    if out.shape[0] < out.shape[1]:        # YOLOv8: (5, anchors) -> (anchors, 5)
        out = out.T
    faces = []
    for row in out[out[:, 4] >= ANIME_SCORE]:
        cx, cy, w, h = row[:4]
        faces.append(Face(((cx - w / 2) / scale, (cy - h / 2) / scale, w / scale, h / scale),
                          float(row[4]), "anime"))
    return faces


def _iou(a, b) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0]))
    ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def merge(faces: list[Face], iou: float = IOU_MERGE) -> list[Face]:
    """Non-maximum suppression across both detectors: one box per face."""
    keep: list[Face] = []
    for f in sorted(faces, key=lambda f: -f.score):
        if all(_iou(f.box, k.box) < iou for k in keep):
            keep.append(f)
    return keep


def _rank(faces: list[Face], w: int, h: int) -> list[Face]:
    """Biggest and most central first (the person the scene is about)."""
    def key(f):
        x, y, fw, fh = f.box
        dx = (x + fw / 2 - w / 2) / w
        dy = (y + fh / 2 - h / 2) / h
        return -(fw * fh) / (w * h) * (1.0 - min(0.8, (dx * dx + dy * dy) ** 0.5))
    return sorted(faces, key=key)


def find(img) -> list[Face]:
    """Faces in a PIL image, best first. [] when none (or no detector works)."""
    try:
        rgb = np.asarray(img.convert("RGB"))
        h, w = rgb.shape[:2]
        found = []
        for det in (_scrfd, _anime):
            try:
                found += det(rgb)
            except Exception as e:                 # a model that can't run this image
                applog.warn("app", f"face finder: {det.__name__[1:]} failed: {e}")
        out = []
        for f in merge(found):
            x, y, fw, fh = f.box
            x, y = max(0.0, x), max(0.0, y)
            fw, fh = min(fw, w - x), min(fh, h - y)
            if fw >= MIN_SIDE and fh >= MIN_SIDE:
                out.append(Face((int(x), int(y), int(fw), int(fh)), f.score, f.kind))
        return _rank(out, w, h)
    except Exception as e:
        applog.warn("app", f"face finder failed: {e}")
        return []


def crop(img, face: Face, scale: float = BUST_SCALE, hair: float | None = None):
    """A square bust shot: the hair above the face, the face in the upper third, down
    to the chest. Kept inside the image (shifted rather than cut where possible)."""
    W, H = img.size
    x, y, w, h = face.box
    side = int(max(w, h) * scale)
    side = max(1, min(side, W, H))
    cx = x + w / 2
    top = y - h * (HAIR_ABOVE if hair is None else hair)     # room for the hair
    left = int(min(max(0, cx - side / 2), W - side))
    top = int(min(max(0, top), H - side))
    return img.crop((left, top, left + side, top + side))
