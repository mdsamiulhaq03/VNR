"""Interrupting a line fades the sound out instead of cutting it (a cut clicks)."""
import numpy as np

from app.audio.player import Player

SR = 24000


def _player(samples: np.ndarray) -> Player:
    p = Player()
    p._sr = SR                                   # (no real stream: the callback is driven here)
    p._chunks.append(samples.astype(np.float32))
    p._tags.append("t")
    p._idle.clear()
    return p


def _pull(p: Player, frames: int) -> np.ndarray:
    buf = np.zeros((frames, 1), dtype=np.float32)
    p._callback(buf, frames, None, None)
    return buf[:, 0].copy()


def test_a_stop_during_loud_audio_ramps_to_silence_without_a_jump():
    p = _player(np.ones(SR, dtype=np.float32))
    assert np.allclose(_pull(p, 480), 1.0)
    p.stop()
    after = _pull(p, 1200)                       # 50 ms
    n = int(SR * 0.025)
    assert after[0] > 0.95                       # starts where the sound was (no jump down)
    assert np.all(np.diff(after[:n]) <= 1e-6)    # falls steadily
    assert np.allclose(after[n:], 0.0)           # then silence
    assert p._tail is None and not p.is_playing()


def test_without_a_fade_it_is_cut_at_once():
    p = _player(np.ones(SR, dtype=np.float32))
    _pull(p, 480)
    p.stop(fade=False)
    assert np.allclose(_pull(p, 480), 0.0)


def test_fade_ms_zero_cuts_and_a_paused_player_does_not_fade():
    p = _player(np.ones(SR, dtype=np.float32))
    _pull(p, 480)
    p.fade_ms = 0
    p.stop()
    assert p._tail is None
    q = _player(np.ones(SR, dtype=np.float32))
    _pull(q, 480)
    q.paused = True
    q.stop()
    assert q._tail is None


def test_nothing_playing_means_no_fade():
    p = Player()
    p._sr = SR
    p.stop()
    assert p._tail is None and np.allclose(_pull(p, 480), 0.0)


def test_a_short_remainder_fades_over_what_is_left():
    p = _player(np.ones(520, dtype=np.float32))
    _pull(p, 500)                                # 20 samples left
    p.stop()
    out = _pull(p, 100)
    assert out[0] > 0.9 and np.allclose(out[20:], 0.0)


def test_the_next_line_starts_after_the_fade_not_over_it():
    p = _player(np.ones(SR, dtype=np.float32))
    _pull(p, 480)
    p.stop()
    p._chunks.append(np.full(4800, 0.5, dtype=np.float32))
    p._tags.append("next")
    p._idle.clear()
    out = _pull(p, 2400)
    n = int(SR * 0.025)
    assert np.all(out[:n] <= 1.0) and out[0] > 0.9
    assert np.allclose(out[n:], 0.5)             # the new line, from the end of the fade


def test_volume_applies_to_the_fade_and_first_audio_is_not_the_fade():
    p = _player(np.ones(SR, dtype=np.float32))
    p.volume = 0.5
    _pull(p, 480)
    starts = []
    p.on_start = lambda: starts.append(1)
    p.stop()
    p._fresh = True                              # a new line was queued meanwhile
    out = _pull(p, 240)                          # the fade only
    assert out[0] <= 0.5 + 1e-6 and not starts
    p._chunks.append(np.ones(1000, dtype=np.float32))
    p._tags.append("x")
    _pull(p, 1200)                               # fade ends, the new line begins
    assert starts == [1]
