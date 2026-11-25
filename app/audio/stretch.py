"""Speed speech up (or down) without changing its pitch: WSOLA time-stretching.

Why: asked for a fast speed (e.g. 1.5x), OmniVoice squeezes the line into too short a
duration and the last word can be lost (measured: a 1.5x line came out unintelligible
while the same line at 1.0x was clean). So VoiceStudio is asked for at most a mild speed
up and the rest is done here, on the finished audio, where nothing can be dropped.

WSOLA (waveform-similarity overlap-add): the output is built from overlapping windows
of the input taken at the new rate, each one shifted slightly to where it lines up best
with the previous one, so the voice keeps its pitch and sounds natural. numpy only.
"""
from __future__ import annotations

import io

import numpy as np
import soundfile as sf


def stretch(x: np.ndarray, sr: int, rate: float) -> np.ndarray:
    """x played `rate` times faster (rate > 1) or slower (< 1), same pitch."""
    if abs(rate - 1.0) < 0.01 or len(x) < sr // 10:
        return x
    win = int(sr * 0.030)                    # 30 ms windows
    win += win % 2
    hop_out = win // 2                       # 50 % overlap in the output
    hop_in = hop_out * rate                  # read the input faster / slower
    tol = int(sr * 0.010)                    # look +-10 ms for the best match
    window = np.hanning(win).astype(np.float32)
    n_out = int(len(x) / rate) + win
    out = np.zeros(n_out + win, np.float32)
    norm = np.zeros(n_out + win, np.float32)
    pad = np.concatenate([np.zeros(tol, np.float32), x.astype(np.float32),
                          np.zeros(win + tol + int(hop_in) + 2, np.float32)])
    prev_tail = None
    pos_out = 0
    k = 0
    while True:
        centre = int(round(k * hop_in))
        if centre >= len(x):
            break
        base = centre + tol                  # index in pad
        if prev_tail is None:
            best = base
        else:
            # Pick the shift whose start sounds most like the end of the last window.
            seg = pad[base - tol: base + tol + hop_out]
            if len(seg) < 2 * tol + hop_out:
                best = base
            else:
                corr = np.correlate(seg, prev_tail, mode="valid")
                best = base - tol + int(np.argmax(corr))
        frame = pad[best: best + win]
        if len(frame) < win:
            break
        out[pos_out: pos_out + win] += frame * window
        norm[pos_out: pos_out + win] += window
        prev_tail = pad[best + hop_out: best + hop_out + hop_out]
        pos_out += hop_out
        k += 1
    norm[norm < 1e-3] = 1.0
    y = out / norm
    return y[: max(1, int(len(x) / rate))]


def stretch_wav(wav: bytes, rate: float) -> bytes:
    """The same for a WAV file (any format soundfile reads); returns 16-bit WAV."""
    if abs(rate - 1.0) < 0.01:
        return wav
    x, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
    y = stretch(x.mean(axis=1), sr, rate)
    buf = io.BytesIO()
    sf.write(buf, np.clip(y, -1, 1), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()
