"""Clean up a captured text area before OCR: dark text on a plain white background.

Modes:
  auto  - Otsu threshold; the minority class is treated as text.
  color - keep only pixels close to the chosen text colour (best for busy backgrounds).
  off   - no cleanup, just upscale.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps


def otsu_threshold(gray: np.ndarray) -> int:
    """Otsu's threshold (vectorised: same result as the classic loop, ~20x faster; it
    runs on every frame the reading area is watched)."""
    hist = np.bincount(gray.ravel(), minlength=256)[:256].astype(np.float64)
    total = gray.size
    if total == 0:
        return 127
    t = np.arange(256, dtype=np.float64)
    w_b = np.cumsum(hist)
    sum_b = np.cumsum(t * hist)
    w_f = total - w_b
    ok = (w_b > 0) & (w_f > 0)
    if not ok.any():
        return 127
    with np.errstate(divide="ignore", invalid="ignore"):
        m_b = sum_b / w_b
        m_f = (sum_b[-1] - sum_b) / w_f
        var = np.where(ok, w_b * w_f * (m_b - m_f) ** 2, -1.0)
    return int(np.argmax(var))              # first maximum, like the loop


def text_mask(img: Image.Image, mode: str = "auto", color: list[int] | None = None,
              tolerance: int = 60) -> np.ndarray | None:
    """Boolean array, True where text pixels are. None for mode 'off'."""
    if mode == "off":
        return None
    if mode == "color" and color:
        rgb = np.asarray(img.convert("RGB"), dtype=np.int32)
        diff = rgb - np.array(color[:3], dtype=np.int32)
        # squared distance against tolerance²: the same test without a square root
        return np.einsum("ijk,ijk->ij", diff, diff) <= float(tolerance) ** 2
    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    t = otsu_threshold(gray)
    bright = gray > t
    # Text covers less of the box than the background does.
    return bright if bright.mean() < 0.5 else ~bright


def process(img: Image.Image, mode: str = "auto", color: list[int] | None = None,
            tolerance: int = 60, scale: int | None = None) -> Image.Image:
    """Image ready for OCR."""
    if scale is None:                     # small text boxes need more magnification
        scale = 3 if img.height < 150 else 2
    mask = text_mask(img, mode, color, tolerance)
    if mask is None:
        out = img
    else:
        out = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8), "L")
    out = out.resize((out.width * scale, out.height * scale), Image.LANCZOS)
    return ImageOps.expand(out, border=12, fill=255 if mask is not None else (0, 0, 0))


def signature(img: Image.Image, mode: str = "auto", color: list[int] | None = None,
              tolerance: int = 60) -> np.ndarray:
    """Small fingerprint used to tell when the text has stopped changing."""
    mask = text_mask(img, mode, color, tolerance)
    if mask is None:
        small = img.convert("L").resize((96, 24))
        return np.asarray(small, dtype=np.float32)
    m = Image.fromarray((mask * 255).astype(np.uint8), "L").resize((96, 24), Image.BOX)
    return np.asarray(m, dtype=np.float32)
