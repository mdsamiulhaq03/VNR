"""Real recordings a voice is cloned from: the user's own takes and the bundled samples.

A VoiceStudio clone is made from one clip plus its exact transcript. Measured on OmniVoice
(RTX 3060 Ti): a 7-10 s reference makes a line in ~3.3 s, 15 s in ~4.3 s and 27 s in
~4.7 s, so a reference is one take of 5-15 s, never a whole script.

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

MIN_S, MAX_S = 4.0, 10.0           # usable reference length after trimming silence (OmniVoice: 3-10 s)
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


def prepare(data: bytes, gender: str = "unknown") -> tuple[bytes, bool, str]:
    """Decode, make mono, trim silence and check a recording.
    -> (wav bytes, usable, why). Raises ValueError for audio that can't be read."""
    try:
        x, sr = decode(data)
    except Exception as e:                       # noqa: BLE001 (any undecodable file)
        raise ValueError(f"couldn't read the audio ({e})") from e
    x = trim(x, sr)
    ok, why = check(x, sr, gender)
    return to_wav(x, sr), ok, why


def audio_hash(wav: bytes) -> str:
    return hashlib.sha1(wav).hexdigest()[:10]


def save_take(base: Path, preset: dict, take: int, data: bytes, how: str) -> dict:
    """Store a recorded / uploaded take for a voice and record its check result in the
    preset ("takes"). The first usable take becomes the one the voice is cloned from.
    Returns the take's entry."""
    wav, ok, why = prepare(data, preset.get("gender", "unknown"))
    rel = f"{preset['id']}/take{take}.wav"
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(wav)
    info = sf.info(io.BytesIO(wav))
    entry = {"file": rel, "ok": ok, "why": why, "how": how, "audio_hash": audio_hash(wav),
             "dur": round(info.frames / info.samplerate, 1)}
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
