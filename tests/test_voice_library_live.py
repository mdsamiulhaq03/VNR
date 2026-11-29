"""The 47 built-in voices through the real VoiceStudio API (not mocks).

Slow (about 5 minutes) and needs VoiceStudio running, so it only runs when asked:

    set VNR_LIVE_VOICES=1
    .venv\\Scripts\\python -m pytest -q tests\\test_voice_library_live.py

For every voice: a clone is made from its bundled reference take with the take's exact
transcript (the same request VoiceBank sends), two lines are spoken through
/v1/audio/speech, and each result must be valid audio of a plausible length whose words
come back from speech recognition. Then one character's preset, and a user override,
are spoken end to end through SpeechQueue + VoiceBank. Temporary clones are deleted.
"""
from __future__ import annotations

import io
import os
import threading

import pytest
import requests
import soundfile as sf

from app import presets, voices
from app.config import Config
from app.speech_queue import Line, SpeechQueue
from app.tts.voicestudio import VoiceStudioEngine
from app.voice_bank import VoiceBank
from tools.voice_lab import score

URL = "http://127.0.0.1:3900"
LINES = ("Hey. I didn't think you'd actually come, but I'm really glad you did.",
         "Stay a little longer, would you? I'm not ready for tonight to end.")

pytestmark = pytest.mark.skipif(os.environ.get("VNR_LIVE_VOICES") != "1",
                                reason="set VNR_LIVE_VOICES=1 (needs VoiceStudio)")


@pytest.fixture(scope="module")
def vs():
    e = VoiceStudioEngine(URL, timeout=300)
    if not e.available():
        pytest.skip("VoiceStudio is not running")
    return e


def _check_audio(wav: bytes, text: str, gender: str, session) -> str:
    """'' when the line is fine, else why not."""
    x, sr = sf.read(io.BytesIO(wav), dtype="float32")
    dur = len(x) / sr
    n = len(score.words(text))
    if not 0.12 * n <= dur <= 0.9 * n + 1.5:
        return f"{dur:.1f} s for {n} words"
    m = score.describe(wav, gender)
    if m["clipped"] > 0.002:
        return "clipped"
    if m["voiced"] < 0.3:
        return f"only {m['voiced']:.0%} voiced"
    heard = score.transcribe(session, URL, wav)
    w = score.wer(text, heard)
    if w > 0.25:
        return f"transcript {w:.0%} off: {heard!r}"
    return ""


@pytest.mark.parametrize("pid", [p["id"] for p in presets.DEFAULT_PRESETS])
def test_voice_speaks_through_the_api(vs, pid):
    p = presets.by_id(presets.defaults())[pid]
    ref = presets.active_ref(p)
    assert ref and ref["file"].startswith("asset:"), "no bundled reference take"
    wav = VoiceBank.read_ref(VoiceBank.__new__(VoiceBank), ref)   # (FLAC -> WAV, as the app)
    assert wav[:4] == b"RIFF"
    prof = vs.create_clone_profile(f"VNR-TEST {pid}", wav, ref["text"])
    session = requests.Session()
    try:
        for text in LINES:
            out = vs.synth(text, prof, p.get("speed", 1.0), language="en")
            why = _check_audio(out, text, p["gender"], session)
            assert not why, f"{pid}: {why}"
    finally:
        vs.delete_profile(prof)


class _Player:
    def __init__(self):
        self.chunks = []
        self.done = threading.Event()

    def enqueue_bytes(self, b, tag=None, fx=None):
        self.chunks.append(b)

    def stop(self):
        pass

    def is_playing(self):
        return False


def test_character_preset_and_override_through_the_speech_queue(vs, tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.settings.save_vs_profiles = True
    bank = VoiceBank(cfg, vs)
    cfg.character("Game", "Mara").update(gender="female", preset="f-mara",
                                         voice_override="")
    pl = _Player()
    q = SpeechQueue(vs, None, pl, bank=bank)
    q.on_done = lambda line: pl.done.set()
    made = []
    try:
        d = cfg.design("Game", "Mara")
        assert "|ref:" in voices.voice_key(d)
        q.say(Line("Game", "Mara", LINES[0], cfg.character("Game", "Mara"), "en", d))
        assert pl.done.wait(180), "the line was never spoken"
        assert pl.chunks and pl.chunks[0][:4] == b"RIFF"
        made.append(bank.cached(d))
        assert made[0]                                    # a clone was made and kept
        # The user's own pick wins over the preset (here: the clone itself as a profile).
        pl.chunks.clear()
        pl.done.clear()
        cfg.update_character("Game", "Mara", voice_override=f"vs:{made[0]}")
        rec = cfg.character("Game", "Mara")
        assert rec["preset"] == "f-mara" and rec["voice_override"] == f"vs:{made[0]}"
        q.say(Line("Game", "Mara", LINES[1], rec, "en", cfg.design("Game", "Mara")))
        assert pl.done.wait(180) and pl.chunks
    finally:
        q.shutdown()
        for pid in made:
            vs.delete_profile(pid)
        for key in list(cfg.settings.vs_voice_bank):
            vs.delete_profile(cfg.settings.vs_voice_bank[key].get("id", ""))
