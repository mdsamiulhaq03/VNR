"""Inner thoughts sound like thoughts: softer, with a light echo (per game)."""
import time

import numpy as np

from app.audio import effects
from app.speech_queue import Line, SpeechQueue
from tests.fakes import FakeVoiceStudio
from tests.test_game_scripts import _Char, _run_hook, _says

SR = 24000


def _tone(n=SR, amp=0.5, f=220.0):
    t = np.arange(n) / SR
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


# ---- the effect -------------------------------------------------------------------
def test_thought_is_quieter_keeps_length_and_adds_an_echo():
    x = _tone()
    y = effects.thought(x, SR)
    assert y.dtype == np.float32 and len(y) == len(x)
    assert _rms(y) < _rms(x)                              # quieter than the spoken voice
    burst = np.zeros(SR, dtype=np.float32)
    burst[2000:2200] = _tone(200, 0.5, 300.0)             # a click of sound, then silence
    out = effects.thought(burst, SR)
    assert _rms(out[3500:5000]) > 0.01 * _rms(burst[2000:2200])   # something after it: echo
    assert _rms(out[:1500]) < 0.02 * _rms(burst[2000:2200])   # (almost) nothing before it


def test_thought_never_clips_and_survives_tiny_input():
    loud = effects.thought(np.full(SR, 0.99, dtype=np.float32), SR)
    assert float(np.max(np.abs(loud))) <= 1.0
    assert len(effects.thought(np.zeros(5, dtype=np.float32), SR)) == 5


def test_chain_and_get():
    assert effects.get("thought") is effects.thought
    assert effects.chain(None, None) is None
    assert effects.chain(effects.thought, None) is effects.thought
    both = effects.chain(effects.thought, effects.phone)
    x = _tone()
    assert np.allclose(both(x, SR), effects.phone(effects.thought(x, SR), SR))


# ---- through the queue ------------------------------------------------------------
class _Player:
    def __init__(self):
        self.fx, self.got = [], []

    def enqueue_bytes(self, audio, tag=None, effect=None):
        self.got.append(audio)
        self.fx.append(effect)

    def stop(self):
        pass


def _speak(text, inner=True, mood_hint=""):
    vs = FakeVoiceStudio()
    pl = _Player()
    q = SpeechQueue(vs, None, pl)
    q.say(Line("G", "Mila", text, inner=inner, mood_hint=mood_hint))
    end = time.time() + 5
    while not pl.got and time.time() < end:
        time.sleep(0.01)
    q.shutdown()
    return pl.fx[0]


def test_a_bracketed_thought_gets_the_effect():
    assert _speak("(I wonder what she wants.)") is not None


def test_a_name_tag_thought_gets_the_effect():
    assert _speak("I wonder what she wants.", mood_hint="thought") is not None


def test_spoken_dialogue_and_a_switched_off_game_get_none():
    assert _speak("I wonder what she wants.") is None
    assert _speak("(I wonder what she wants.)", inner=False) is None


# ---- the hook flags a line that is all italic --------------------------------------
def _ital(what):
    (p,) = _says(_run_hook(_Char("Mila"), what=what))
    return p["ital"]


def test_hook_flags_only_a_line_wholly_in_italics():
    assert _ital("{i}I wonder what she wants.{/i}") is True
    assert _ital("  {i}Maybe.{/i} ") is True
    assert _ital("I {i}really{/i} wonder.") is False       # emphasis, not a thought
    assert _ital("{i}One{/i} and {i}two{/i}") is False
    assert _ital("Plain line.") is False


def test_the_italic_flag_makes_the_line_a_thought(win, monkeypatch):
    seen = []
    monkeypatch.setattr(win, "_speak", lambda n, t, h="", shown="": seen.append(h))
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.character(win.game, "Mila")
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "Maybe.", "game/s.rpy:1", {"how": "screen", "ital": True})
        win._on_hook_line("Mila", "Maybe not.", "game/s.rpy:2", {"how": "screen"})
        assert seen == ["thought", ""]
    finally:
        win.ocr._running = False


def test_the_per_game_switch(win):
    from app.speech_queue import Line  # noqa: F401
    assert win._make_line("Mila", "Hi.").inner is True
    win._set_inner_effect(win.game, False)
    assert win._make_line("Mila", "Hi.").inner is False
    win._set_inner_effect(win.game, True)
    assert "inner_effect" not in win.cfg.game_info(win.game)
    assert win._make_line("Mila", "Hi.").inner is True
