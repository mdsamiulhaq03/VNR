"""Measurements used to pick reference takes (tools/voice_lab/build.py).

Nothing here listens: these are numbers that correlate with problems a listener would
hear. Transcript accuracy catches mumbling, skipped or invented words; the pitch track
catches squeaky, flat (robotic) or unstable takes; silences catch truncation and dead
air; the timbre fingerprint and median pitch measure how close two voices are, and how
far a clone drifts from its own reference.
"""
from __future__ import annotations

import io
import re

import numpy as np
import requests
import soundfile as sf

from app import audio_qa

# Expected median F0 per pitch tag (Hz). OmniVoice follows the tags loosely, so this is
# a soft preference (a penalty per semitone outside the band), not a filter.
F0_BAND = {
    "female": {"very low pitch": (150, 195), "low pitch": (165, 215),
               "moderate pitch": (190, 245), "high pitch": (215, 285),
               "very high pitch": (245, 340)},
    "male": {"very low pitch": (75, 105), "low pitch": (85, 125),
             "moderate pitch": (100, 145), "high pitch": (125, 175),
             "very high pitch": (150, 210)},
}


def load(wav: bytes) -> tuple[np.ndarray, int]:
    x, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def pitch_track(wav: bytes) -> np.ndarray:
    """F0 (Hz) of every voiced 45 ms frame, with the same estimator as audio_qa, but the
    period refined between samples (parabolic peak): at 8 kHz whole-sample lags move in
    ~0.4 semitone steps, too coarse to tell two voices apart."""
    x, sr = audio_qa.load(wav)
    x, sr = audio_qa._decimate(x, sr)
    fl = int(audio_qa.FRAME_S * sr)
    lo, hi = int(sr / 450), int(sr / 60)
    lags = np.arange(lo, hi)
    out = []
    for a, seg in audio_qa._frames(x, sr):
        win = np.lib.stride_tricks.sliding_window_view(seg, fl)[lags]
        c = (win @ a) / (np.sqrt((a @ a) * (win * win).sum(axis=1)) + 1e-9)
        best = float(c.max())
        if best > audio_qa.VOICED_CORR:
            k = audio_qa._period(c, best)
            lag = float(lags[k])
            if 0 < k < len(c) - 1:
                y0, y1, y2 = c[k - 1], c[k], c[k + 1]
                den = y0 - 2 * y1 + y2
                if den < 0:
                    lag += float(np.clip(0.5 * (y0 - y2) / den, -0.5, 0.5))
            out.append(sr / lag)
    return np.array(out)


def timbre(wav: bytes) -> np.ndarray:
    """Average log spectrum in 32 bands, 0..6 kHz, over loud frames (tools/check_voices)."""
    x, sr = load(wav)
    n = 1024
    frames = [x[i:i + n] for i in range(0, len(x) - n, n // 2)]
    loud = [f for f in frames if np.sqrt((f * f).mean()) > 0.02] or frames
    spec = np.mean([np.abs(np.fft.rfft(f * np.hanning(n))) for f in loud], axis=0)
    top = int(len(spec) * min(1.0, 6000 / (sr / 2)))
    bands = np.array_split(spec[:top], 32)
    return np.log1p(np.array([b.mean() for b in bands]))


def cos_dist(a, b) -> float:
    a, b = np.asarray(a), np.asarray(b)
    return float(1 - a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def silences(wav: bytes) -> dict:
    """Leading/trailing silence and the longest pause inside (s), clipped share."""
    x, sr = load(wav)
    n = max(1, sr // 50)                       # 20 ms frames
    k = len(x) // n
    if k == 0:
        return {"lead": 0.0, "tail": 0.0, "gap": 0.0, "clipped": 0.0}
    rms = np.sqrt((x[:k * n].reshape(k, n) ** 2).mean(axis=1))
    loud = rms > max(rms.max() * 0.05, 1e-4)
    idx = np.flatnonzero(loud)
    if not len(idx):
        return {"lead": k * 0.02, "tail": 0.0, "gap": 0.0, "clipped": 0.0}
    gap = run = 0
    for v in loud[idx[0]:idx[-1] + 1]:
        run = 0 if v else run + 1
        gap = max(gap, run)
    return {"lead": idx[0] * 0.02, "tail": (k - 1 - idx[-1]) * 0.02, "gap": gap * 0.02,
            "clipped": float((np.abs(x) >= 0.999).mean())}


def semitones(a: float, b: float) -> float:
    if a <= 0 or b <= 0:
        return 99.0
    return float(abs(12 * np.log2(a / b)))


def describe(wav: bytes, gender: str, pitch_tag: str = "") -> dict:
    """Everything measured about one take."""
    a = audio_qa.analyse(wav)
    f0s = pitch_track(wav)
    if len(f0s) > 5:
        a["f0"] = float(np.median(f0s))          # the finer estimate
    spread = float(np.std(12 * np.log2(f0s / np.median(f0s)))) if len(f0s) > 5 else 0.0
    band = F0_BAND.get(gender, {}).get(pitch_tag)
    out_of_band = 0.0
    if band and a["f0"] > 0:
        lo, hi = band
        if a["f0"] < lo:
            out_of_band = semitones(a["f0"], lo)
        elif a["f0"] > hi:
            out_of_band = semitones(a["f0"], hi)
    return {"dur": round(a["dur"], 2), "f0": round(a["f0"], 1), "voiced": round(a["voiced"], 3),
            "f0_spread": round(spread, 2), "out_of_band": round(out_of_band, 2),
            "timbre": [round(float(v), 4) for v in timbre(wav)], **silences(wav)}


# ------------------------------------------------------------------ transcripts
_TAG = re.compile(r"\[[^\]]*\]")
_NUM = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
        "6": "six", "7": "seven", "8": "eight", "9": "nine", "10": "ten"}
# Interjections an ASR writes several ways, or a reaction tag turns into.
_NOISE = {"ha", "haha", "hahaha", "heh", "hehe", "ah", "oh", "uh", "um", "mm", "mmm", "hmm",
          "hm", "eh", "huh", "aw"}
_SAME = ((r"\ball right\b", "alright"), (r"\bok\b", "okay"), (r"\bo\.k\.", "okay"),
         (r"\bmr\.", "mister"), (r"\bmrs\.", "missus"))


def words(text: str) -> list[str]:
    text = _TAG.sub(" ", text.lower()).replace("’", "'")
    for rx, to in _SAME:
        text = re.sub(rx, to, text)
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    out = []
    for w in text.split():
        w = w.strip("'")
        w = _NUM.get(w, w)
        if w and w not in _NOISE:
            out.append(w)
    return out


def wer(ref: str, hyp: str) -> float:
    """Word error rate of hyp against ref (edit distance on words / ref words)."""
    r, h = words(ref), words(hyp)
    if not r:
        return 0.0 if not h else 1.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / len(r)


ASR_WORKER = "http://127.0.0.1:3911"     # tools/voice_lab/asr_worker.py (GPU), if running


def transcribe(session: requests.Session, base_url: str, wav: bytes) -> str:
    """The take's words: the local GPU worker when it runs, else VoiceStudio's own
    /v1/audio/transcriptions (slower here: WhisperX on the CPU)."""
    try:
        r = session.post(f"{ASR_WORKER}/transcribe", data=wav, timeout=120,
                         headers={"Content-Type": "audio/wav"})
        if r.status_code == 200:
            return (r.json() or {}).get("text", "")
    except requests.RequestException:
        pass
    r = session.post(f"{base_url}/v1/audio/transcriptions",
                     files={"file": ("take.wav", wav, "audio/wav")},
                     data={"language": "en", "response_format": "json"}, timeout=180)
    r.raise_for_status()
    return (r.json() or {}).get("text", "")
