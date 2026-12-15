"""Optional: cut a character out of a screenshot (anime-seg ISNet, ONNX, ~170 MB).

Only used when Settings allow it (portrait_segment), the model has been downloaded
(tools/get_face_models.py --seg) and a screenshot portrait needs it (a character
standing behind a dialogue box). The face finders still decide who is in the picture;
this only removes what isn't the character. No Qt here.
"""
from __future__ import annotations

import threading

import numpy as np

from .. import applog, faces

MODEL = "anime_seg_isnetis.onnx"
SIZE = 1024

_lock = threading.Lock()
_session = None
_failed = False


def model_path():
    return (faces.MODEL_DIR or faces.model_dir()) / MODEL


def available() -> bool:
    return not _failed and model_path().is_file()


def _get():
    global _session, _failed
    with _lock:
        if _session is not None or _failed:
            return _session
        try:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            provs = ["CPUExecutionProvider"]
            if "DmlExecutionProvider" in ort.get_available_providers():
                provs.insert(0, "DmlExecutionProvider")
            _session = ort.InferenceSession(str(model_path()), opts, providers=provs)
        except Exception as e:
            _failed = True
            applog.warn("app", f"character cut-out not available: {e}")
        return _session


def mask(img) -> np.ndarray | None:
    """The character's alpha (0..1 floats, img's size), or None."""
    s = _get()
    if s is None:
        return None
    import cv2
    rgb = np.asarray(img.convert("RGB"), np.float32) / 255.0
    h0, w0 = rgb.shape[:2]
    if h0 > w0:
        h, w = SIZE, max(1, int(SIZE * w0 / h0))
    else:
        h, w = max(1, int(SIZE * h0 / w0)), SIZE
    ph, pw = SIZE - h, SIZE - w
    canvas = np.zeros((SIZE, SIZE, 3), np.float32)
    canvas[ph // 2:ph // 2 + h, pw // 2:pw // 2 + w] = cv2.resize(rgb, (w, h))
    blob = canvas.transpose(2, 0, 1)[None]
    try:
        out = s.run(None, {s.get_inputs()[0].name: blob})[0][0]
    except Exception as e:
        applog.warn("app", f"character cut-out failed: {e}")
        return None
    m = np.transpose(out, (1, 2, 0))[ph // 2:ph // 2 + h, pw // 2:pw // 2 + w]
    m = cv2.resize(m, (w0, h0))
    return np.clip(m.reshape(h0, w0), 0.0, 1.0)


def cutout(img, exclude=None):
    """img as RGBA with only the character opaque; `exclude` (x, y, w, h boxes) are made
    transparent too (the interface in front of the character). None without a model."""
    from PIL import Image
    m = mask(img)
    if m is None:
        return None
    a = (m * 255).astype(np.uint8)
    for x, y, w, h in exclude or ():
        a[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = 0
    rgba = img.convert("RGBA")
    rgba.putalpha(Image.fromarray(a, "L"))
    return rgba
