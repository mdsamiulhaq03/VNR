"""Fast speeds: VoiceStudio is asked for at most a mild speed-up, the rest is done on the
finished audio (same pitch), so no word is lost (OmniVoice loses words at 1.5x)."""
import io

import numpy as np
import soundfile as sf

from app.audio.stretch import stretch, stretch_wav
from app.speech_queue import SpeechQueue
from app.tts.base import TTSEngine


def _tone(seconds=2.0, sr=24000, f0=200.0):
    t = np.arange(int(seconds * sr)) / sr
    return (0.3 * np.sin(2 * np.pi * f0 * t)).astype(np.float32), sr


def _wav(x, sr):
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _pitch(x, sr):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.argmax(spec) * sr / len(x)


def test_stretch_keeps_the_pitch_and_changes_the_length():
    x, sr = _tone(2.0)
    y = stretch(x, sr, 1.5)
    assert abs(len(y) / sr - 2.0 / 1.5) < 0.05                 # 1.5x faster
    assert abs(_pitch(y, sr) - 200.0) < 5                       # same pitch
    z = stretch(x, sr, 0.8)
    assert abs(len(z) / sr - 2.0 / 0.8) < 0.05 and abs(_pitch(z, sr) - 200.0) < 5
    assert stretch(x, sr, 1.0) is x
    w = stretch_wav(_wav(x, sr), 1.5)
    assert abs(sf.info(io.BytesIO(w)).duration - 2.0 / 1.5) < 0.05


class Eng(TTSEngine):
    name = "voicestudio"

    def __init__(self):
        self.speeds = []

    def synth(self, text, voice, speed=1.0, **o):
        self.speeds.append(speed)
        x, sr = _tone(2.0)
        return _wav(x, sr)


class Pl:
    def stop(self):
        pass

    def enqueue_bytes(self, *a, **k):
        pass


def test_engine_gets_at_most_a_mild_speed_and_the_rest_is_stretched():
    vs, sapi = Eng(), Eng()
    sapi.name = "sapi"
    q = SpeechQueue(vs, sapi, Pl())
    try:
        audio = q._engine_synth(vs, "Hello there.", "v", 1.5, {})
        assert vs.speeds == [SpeechQueue.ENGINE_MAX_SPEED]
        assert abs(sf.info(io.BytesIO(audio)).duration - 2.0 / (1.5 / 1.1)) < 0.05
        q._engine_synth(vs, "Hello there.", "v", 1.05, {})        # mild: the engine does it
        assert vs.speeds[-1] == 1.05
        q._engine_synth(sapi, "Hello there.", "v", 1.5, {})       # Windows voices: own rate
        assert sapi.speeds == [1.5]
    finally:
        q.shutdown()
