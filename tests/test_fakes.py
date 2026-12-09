import pytest

from app.tts.base import TTSError
from tests.fakes import FakeClock, FakeVoiceStudio


def test_clock_sleep_moves_time_without_waiting():
    c = FakeClock(10.0)
    c.sleep(30)
    assert c.time() == 40.0


def test_script_runs_in_order_then_falls_back_to_default():
    vs = FakeVoiceStudio().script("error", "bad")
    with pytest.raises(TTSError):
        vs.synth("a", "v")
    assert vs.synth("b", "v") == b""
    assert vs.synth("c", "v").startswith(b"RIFF")
    assert [c["step"] for c in vs.calls] == ["error", "bad", "ok"]


def test_slow_and_down_use_the_fake_clock():
    c = FakeClock(0.0)
    vs = FakeVoiceStudio(clock=c).script("slow:7", "down")
    vs.synth("a", "v")
    assert c.time() == 7.0
    with pytest.raises(TTSError, match="unreachable"):
        vs.synth("b", "v")
    assert not vs.available()
