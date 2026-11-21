"""Quick checks on generated speech, used to reject bad voice reference clips.

VoiceStudio's voice design occasionally produces a whisper or a squeaky,
unnaturally high voice. A clone made from such a clip whispers/squeaks on every
line, so reference clips are checked before they're used.
"""
from __future__ import annotations

import io
import os
import time

import numpy as np
import soundfile as sf


def load(wav: bytes) -> tuple[np.ndarray, int]:
    x, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def _frames(x: np.ndarray, sr: int):
    """Yields (frame, lagged window) for speech frames (skips silence)."""
    fl, hop = int(FRAME_S * sr), int(0.01 * sr)
    hi = int(sr / 60)
    rms_all = float(np.sqrt((x ** 2).mean())) + 1e-9
    for i in range(0, len(x) - fl - hi, hop):
        seg = x[i:i + fl + hi] - x[i:i + fl + hi].mean()
        a = seg[:fl]
        if np.sqrt((a ** 2).mean()) < 0.3 * rms_all:
            continue
        yield a, seg


FRAME_S = 0.045     # analysis frame: >= 3 periods of a deep 70 Hz voice
VOICED_CORR = 0.7   # self-similarity that counts a frame as voiced


def _decimate(x: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
    """Down to ~8 kHz for speed (pitch lives well below 4 kHz), low-pass filtered
    first: plain sample-dropping folded hiss into the pitch band and made deep voices
    look "whispery"."""
    if sr <= 8000:
        return x, sr
    step = sr // 8000
    k = np.ones(step, np.float32) / step
    x = np.convolve(x, np.convolve(k, k), mode="same")[::step]
    return x, sr // step


def _period(c: np.ndarray, best: float) -> int:
    """Index of the pitch period: the first peak nearly as strong as the best one.
    Two or three periods correlate about as well as one, so plain argmax often
    reported half the real pitch (a 280 Hz voice as 140 Hz)."""
    peaks = np.flatnonzero((c[1:-1] >= c[:-2]) & (c[1:-1] >= c[2:]) &
                           (c[1:-1] >= 0.9 * best)) + 1
    return int(peaks[0]) if len(peaks) else int(np.argmax(c))


def analyse(wav: bytes) -> dict:
    """{'voiced': share of speech frames that are voiced, 'f0': median pitch Hz, 'dur': s}"""
    x, sr = load(wav)
    dur = len(x) / sr
    x, sr = _decimate(x, sr)
    fl = int(FRAME_S * sr)
    lo, hi = int(sr / 450), int(sr / 60)
    lags = np.arange(lo, hi)
    speech = voiced = 0
    pitches = []
    for a, seg in _frames(x, sr):
        speech += 1
        # Normalized cross-correlation of the frame with itself shifted by each lag.
        win = np.lib.stride_tricks.sliding_window_view(seg, fl)[lags]
        num = win @ a
        den = np.sqrt((a @ a) * (win * win).sum(axis=1)) + 1e-9
        c = num / den
        best = float(c.max())
        if best > VOICED_CORR:
            voiced += 1
            pitches.append(sr / lags[_period(c, best)])
    return {"voiced": voiced / max(1, speech),
            "f0": float(np.median(pitches)) if pitches else 0.0,
            "dur": dur}


_F0_RANGE = {"male": (65, 210), "female": (140, 380), "unknown": (65, 380)}

# Share of voiced frames below which a take counts as whispery, and above which it is
# clear enough to stop looking for a better one. Deep voices have fewer voiced frames
# in normal speech (a clean 80 Hz male voice measures ~50-75 %), while real whispers
# stay under ~20 % for every voice; a fixed 50 % rejected good male takes.
_VOICED_MIN = {"male": 0.35, "female": 0.5, "unknown": 0.4}
_VOICED_CLEAR = {"male": 0.6, "female": 0.85, "unknown": 0.7}


def voiced_min(gender: str) -> float:
    return _VOICED_MIN.get(gender, _VOICED_MIN["unknown"])


def clear_enough(voiced: float, gender: str) -> bool:
    """A take this clear won't be beaten by another one: stop making more."""
    return voiced >= _VOICED_CLEAR.get(gender, _VOICED_CLEAR["unknown"])


def reference_ok(wav: bytes, gender: str, age: str = "", slack: int = 0) -> tuple[bool, str]:
    """Is this a clean, natural-sounding reference clip for that kind of voice?
    slack: extra Hz allowed above the normal range (excited / angry takes)."""
    try:
        a = analyse(wav)
    except Exception as e:     # undecodable audio
        return False, f"bad audio ({e})"
    lo, hi = _F0_RANGE.get(gender, _F0_RANGE["unknown"])
    if age == "child":
        hi = 450
    hi += slack
    if a["dur"] < 3:
        return False, f"too short ({a['dur']:.1f}s)"
    if a["voiced"] < voiced_min(gender):
        return False, f"whispery ({a['voiced']:.0%} voiced)"
    if not lo <= a["f0"] <= hi:
        return False, f"unnatural pitch ({a['f0']:.0f} Hz)"
    return True, f"ok ({a['voiced']:.0%} voiced, {a['f0']:.0f} Hz)"


def dump_rejected(wav: bytes, label: str, why: str) -> None:
    """With VNR_QA_DUMP=1, keep rejected reference takes in %APPDATA%\VNReader\qa so
    the checks can be tuned on real takes. Off by default; never raises."""
    if not os.environ.get("VNR_QA_DUMP"):
        return
    try:
        from .config import config_dir
        folder = config_dir() / "qa"
        folder.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() else "_" for ch in f"{label} {why}")[:80]
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{safe}.wav").write_bytes(wav)
    except Exception:
        pass
