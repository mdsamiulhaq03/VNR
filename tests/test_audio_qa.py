"""Reference-clip checks (app/audio_qa.py): clean voices pass at any pitch, whispers
fail. A fixed 50 % voiced limit used to reject good deep male voices as "whispery"."""
import io

import numpy as np
import pytest
import soundfile as sf

from app import audio_qa

SR = 24000


def _wav(x: np.ndarray) -> bytes:
    b = io.BytesIO()
    sf.write(b, (x / (np.abs(x).max() + 1e-9) * 0.6).astype(np.float32), SR, format="WAV")
    return b.getvalue()


def _envelope(n: int, rng) -> np.ndarray:
    """Syllables with short pauses, like speech."""
    env = np.zeros(n)
    i = 0
    while i < n:
        syl = int(rng.uniform(0.12, 0.3) * SR)
        env[i:i + syl] = np.hanning(min(syl, n - i))
        i += syl + int(rng.uniform(0.02, 0.12) * SR)
    return env


def _formants(x: np.ndarray) -> np.ndarray:
    """A crude vocal tract: resonances near 500, 1500 and 2500 Hz."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    gain = sum(np.exp(-((f - c) / 180) ** 2) for c in (500, 1500, 2500)) + 0.05
    return np.fft.irfft(X * gain, len(x))


def voice(f0: float, seconds: float = 6, seed: int = 1, breath: float = 0.08) -> bytes:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    pitch = f0 * (1 + 0.06 * np.sin(2 * np.pi * 0.7 * t) + 0.01 * rng.standard_normal(n).cumsum() / np.sqrt(n))
    phase = np.cumsum(pitch) / SR
    pulses = (np.mod(phase, 1.0) < 0.08).astype(float)           # glottal pulses
    x = _formants(pulses) + breath * rng.standard_normal(n) * 0.05
    return _wav(x * _envelope(n, rng))


def whisper(seconds: float = 6, seed: int = 2) -> bytes:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    return _wav(_formants(rng.standard_normal(n)) * _envelope(n, rng))


@pytest.mark.parametrize("f0,gender", [(80, "male"), (110, "male"), (200, "female"),
                                       (280, "female")])
def test_clean_voices_pass_at_any_pitch(f0, gender):
    ok, why = audio_qa.reference_ok(voice(f0), gender)
    assert ok, why
    a = audio_qa.analyse(voice(f0))
    assert abs(a["f0"] - f0) / f0 < 0.15                        # pitch found, not an octave off


@pytest.mark.parametrize("gender", ["male", "female", "unknown"])
def test_whispers_fail_for_every_voice(gender):
    ok, why = audio_qa.reference_ok(whisper(), gender)
    assert not ok and why.startswith("whispery")
    assert audio_qa.analyse(whisper())["voiced"] < 0.2


def test_limits_by_gender():
    assert audio_qa.voiced_min("male") < audio_qa.voiced_min("female")
    assert audio_qa.voiced_min("nonsense") == audio_qa.voiced_min("unknown")
    assert audio_qa.clear_enough(0.65, "male") and not audio_qa.clear_enough(0.65, "female")


def test_too_short_and_bad_audio():
    assert audio_qa.reference_ok(voice(150, seconds=2), "female")[1].startswith("too short")
    ok, why = audio_qa.reference_ok(b"not a wav", "male")
    assert not ok and why.startswith("bad audio")


def test_squeaky_male_is_rejected():
    ok, why = audio_qa.reference_ok(voice(320), "male")
    assert not ok and why.startswith("unnatural pitch")


def test_rejected_takes_are_kept_only_when_asked(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    monkeypatch.delenv("VNR_QA_DUMP", raising=False)
    audio_qa.dump_rejected(b"RIFF", "Mila", "whispery (10% voiced)")
    assert not (tmp_path / "qa").exists()
    monkeypatch.setenv("VNR_QA_DUMP", "1")
    audio_qa.dump_rejected(b"RIFF", "Mila", "whispery (10% voiced)")
    files = list((tmp_path / "qa").glob("*.wav"))
    assert len(files) == 1 and "Mila" in files[0].name
