"""Real recordings a voice is cloned from: the user's own takes and the bundled samples.

A VoiceStudio clone is made from one clip plus its exact transcript. Measured on OmniVoice
(RTX 3060 Ti): a 7-10 s reference makes a line in ~3.3 s, 15 s in ~4.3 s and 27 s in
~4.7 s, so a reference is one take of 4-20 s, never a whole script.

Every clip is checked before it is used: length, loudness, clipping, background noise,
and the pitch/voicing check every reference already gets (audio_qa.reference_ok). A clip
that fails is kept (so the user can hear why) but never cloned.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio_qa

# Usable reference length after trimming silence. VoiceStudio takes up to 20 s for OmniVoice
# (its engine list: max_ref_seconds 20, ref_strategy best_window); a longer recording is
# cut to its cleanest 20 s here (best_window) rather than refused.
MIN_S, MAX_S = 4.0, 20.0
STEP_S = 0.5                       # best_window: how far the window moves each step
CLIP_LEVEL = 0.999                 # a sample this loud counts as clipped
MAX_CLIPPED = 0.001                # more than 0.1 % clipped samples: distorted
MIN_DBFS = -38.0                   # quieter speech than this is too faint
MIN_SNR_DB = 18.0                  # speech vs background noise


def _db(x: float) -> float:
    return 20 * np.log10(max(x, 1e-9))


def decode(data: bytes) -> tuple[np.ndarray, int]:
    """Any audio soundfile can read (wav, flac, ogg, mp3) -> mono float32."""
    x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def _frame_rms(x: np.ndarray, sr: int, ms: int = 20) -> np.ndarray:
    n = max(1, int(sr * ms / 1000))
    k = len(x) // n
    if k == 0:
        return np.array([float(np.sqrt((x ** 2).mean()))]) if len(x) else np.zeros(1)
    return np.sqrt((x[:k * n].reshape(k, n) ** 2).mean(axis=1))


def trim(x: np.ndarray, sr: int, pad_s: float = 0.15) -> np.ndarray:
    """Cut leading and trailing silence (keeps a little air around the speech)."""
    rms = _frame_rms(x, sr)
    if not len(rms) or rms.max() <= 0:
        return x
    loud = np.flatnonzero(rms > rms.max() * 0.05)
    if not len(loud):
        return x
    n = len(x) // len(rms)
    a = max(0, loud[0] * n - int(pad_s * sr))
    b = min(len(x), (loud[-1] + 1) * n + int(pad_s * sr))
    return x[a:b]


def to_wav(x: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.clip(x, -1, 1), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def best_window(x: np.ndarray, sr: int, length: float = MAX_S) -> tuple[int, int]:
    """The cleanest `length` seconds of a longer clip, as (start, end) sample indexes:
    the most voiced speech (frames well above the noise floor that aren't hiss: voiced
    sound crosses zero far less often than noise), no clipping, and a start and end that
    aren't in the middle of a word when that can be helped."""
    n = int(length * sr)
    if len(x) <= n:
        return 0, len(x)
    rms = _frame_rms(x, sr)
    fn = max(1, len(x) // len(rms))                  # samples per frame
    floor = float(np.percentile(rms, 10))
    frames = x[:len(rms) * fn].reshape(len(rms), fn)
    zcr = (np.diff(np.signbit(frames), axis=1) != 0).mean(axis=1)
    speech = (rms > max(floor * 4, rms.max() * 0.05)) & (zcr < 0.25)
    clipped = np.abs(x) >= CLIP_LEVEL
    clip_f = np.add.reduceat(clipped[:len(rms) * fn].astype(np.int32),
                             np.arange(0, len(rms) * fn, fn)) > 0
    win, step = max(1, n // fn), max(1, int(STEP_S * sr) // fn)
    best, best_score = 0, -1e9
    cs = np.concatenate([[0], np.cumsum(speech)])
    cc = np.concatenate([[0], np.cumsum(clip_f)])
    for i in range(0, len(rms) - win + 1, step):
        score = (cs[i + win] - cs[i]) - 20 * (cc[i + win] - cc[i])
        if not speech[i]:
            score += 2                                # starts in a pause
        if not speech[min(i + win, len(rms)) - 1]:
            score += 2                                # ends in a pause
        if score > best_score:
            best, best_score = i, score
    a = best * fn
    return a, min(len(x), a + n)


def check(x: np.ndarray, sr: int, gender: str = "unknown") -> tuple[bool, str]:
    """(usable as a clone reference?, why). x is already trimmed."""
    dur = len(x) / sr
    if dur < MIN_S:
        return False, f"too short ({dur:.1f} s, needs {MIN_S:.0f}-{MAX_S:.0f} s)"
    if dur > MAX_S:
        return False, f"too long ({dur:.1f} s, keep it under {MAX_S:.0f} s: one take)"
    clipped = float((np.abs(x) >= CLIP_LEVEL).mean())
    if clipped > MAX_CLIPPED:
        return False, f"clipped ({clipped:.1%} of samples distorted: record a bit quieter)"
    rms = _frame_rms(x, sr)
    speech = float(np.percentile(rms, 90))
    if _db(speech) < MIN_DBFS:
        return False, f"too quiet ({_db(speech):.0f} dBFS: move closer to the mic)"
    floor = float(np.percentile(rms, 10))
    snr = _db(speech) - _db(floor)
    if snr < MIN_SNR_DB:
        return False, f"noisy (speech only {snr:.0f} dB above the background)"
    ok, why = audio_qa.reference_ok(to_wav(x, sr), gender)
    if not ok:
        return False, why
    return True, f"ok ({dur:.1f} s, {why[4:-1] if why.startswith('ok (') else why})"


def prepare_detail(data: bytes, gender: str = "unknown") -> dict:
    """Decode, make mono, trim silence, keep the cleanest MAX_S seconds of a longer
    recording, and check it. -> {"wav", "ok", "why", "dur", "total", "start"} (seconds:
    the clip's length, the whole recording's, where the clip starts in it). Raises
    ValueError for audio that can't be read."""
    try:
        x, sr = decode(data)
    except Exception as e:                       # noqa: BLE001 (any undecodable file)
        raise ValueError(f"couldn't read the audio ({e})") from e
    if not len(x):
        raise ValueError("the file has no audio in it")
    total = len(x) / sr
    x = trim(x, sr)
    lead = 0
    if len(x) > MAX_S * sr:
        a, b = best_window(x, sr, MAX_S)
        lead, x = a, trim(x[a:b], sr)
    start = lead / sr                                # (within the trimmed recording)
    ok, why = check(x, sr, gender)
    return {"wav": to_wav(x, sr), "ok": ok, "why": why, "dur": round(len(x) / sr, 1),
            "total": round(total, 1), "start": round(start, 1)}


def prepare(data: bytes, gender: str = "unknown") -> tuple[bytes, bool, str]:
    """prepare_detail() as (wav bytes, usable, why)."""
    d = prepare_detail(data, gender)
    return d["wav"], d["ok"], d["why"]


def audio_hash(wav: bytes) -> str:
    return hashlib.sha1(wav).hexdigest()[:10]


def save_take(base: Path, preset: dict, take: int, data: bytes, how: str) -> dict:
    """Store a recorded / uploaded take for a voice and record its check result in the
    preset ("takes"). The first usable take becomes the one the voice is cloned from.
    Returns the take's entry."""
    d = prepare_detail(data, preset.get("gender", "unknown"))
    wav, ok, why = d["wav"], d["ok"], d["why"]
    rel = f"{preset['id']}/take{take}.wav"
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(wav)
    info = sf.info(io.BytesIO(wav))
    entry = {"file": rel, "ok": ok, "why": why, "how": how, "audio_hash": audio_hash(wav),
             "dur": round(info.frames / info.samplerate, 1)}
    if d["total"] > MAX_S + 1:                   # a longer recording: which part is used
        entry["src_start"], entry["src_total"] = d["start"], d["total"]
    takes = preset.setdefault("takes", {})
    takes[str(take)] = entry
    if ok and not _usable(preset, str(preset.get("use_take") or "")):
        preset["use_take"] = str(take)
    return entry


def _usable(preset: dict, n: str) -> bool:
    t = (preset.get("takes") or {}).get(n)
    return bool(t and t.get("ok"))


def remove_take(base: Path, preset: dict, take: int) -> None:
    """Delete a take; the voice falls back to another usable take, the bundled sample,
    or its designed voice."""
    takes = preset.get("takes") or {}
    e = takes.pop(str(take), None)
    if e and e.get("file"):
        try:
            (base / e["file"]).unlink()
        except OSError:
            pass
    if str(preset.get("use_take") or "") == str(take):
        preset.pop("use_take", None)
        for n in sorted(takes):
            if takes[n].get("ok"):
                preset["use_take"] = n
                break
    if not takes:
        preset.pop("takes", None)
