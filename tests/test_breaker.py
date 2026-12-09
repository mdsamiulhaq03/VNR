"""The VoiceStudio circuit breaker: lines never wait on a stuck server."""
import time

from app.speech_queue import Line, SpeechQueue
from app.tts.breaker import DOWN, SLOW, UP, Breaker
from app.tts.sapi_fallback import PREFIX
from tests.fakes import FakeClock, FakeVoiceStudio


# ---- the state machine, on a fake clock --------------------------------------------
def test_one_failure_is_slow_two_open_it_and_a_success_closes_it():
    b = Breaker(clock=FakeClock().time)
    assert b.state == UP
    b.failure()
    assert b.state == SLOW and b.allow()
    b.failure()
    assert b.state == DOWN and not b.accepting_prefetch()
    b.success()
    assert b.state == UP and b.failures == 0


def test_down_blocks_until_the_health_check_passes_and_backs_off():
    c = FakeClock()
    b = Breaker(clock=c.time)
    b.failure(), b.failure()
    assert not b.allow(lambda: True)          # too soon to even look
    c.advance(6)
    assert not b.allow(lambda: False)         # looked: still dead (next look in 6 s)
    c.advance(5)
    assert not b.allow(lambda: True)          # not due yet
    c.advance(1)
    assert b.allow(lambda: True) and b.state == SLOW   # the test request goes through
    b.failure()                                # ...and fails: down again
    assert b.state == DOWN
    c.advance(23)
    assert not b.allow(lambda: True)          # the gap keeps doubling: 6, 12, now 24 s
    c.advance(1)
    assert b.allow(lambda: True)


def test_deadline_grows_with_the_text_within_bounds():
    d = Breaker.deadline
    assert d(5) == 8.0 and d(100) == 10.0 and d(5000) == 30.0


def test_a_late_answer_closes_the_breaker():
    b = Breaker()
    b.failure()
    b.success()
    assert b.state == UP


# ---- through the queue --------------------------------------------------------------
class _Player:
    def __init__(self):
        self.got = []

    def enqueue_bytes(self, audio, *a, **k):
        self.got.append(audio)

    def stop(self):
        pass


class _Sapi:
    name = "sapi"

    def __init__(self):
        self.calls = []

    def available(self):
        return True

    def voice_for_gender(self, g, s):
        return PREFIX + "x"

    def synth(self, text, voice, speed=1.0, **o):
        self.calls.append(text)
        return b"SAPI" + text.encode()


def _wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def _queue(vs, mode="sapi"):
    pl, sapi = _Player(), _Sapi()
    q = SpeechQueue(vs, sapi, pl)
    q.fallback_mode = lambda: mode
    return q, pl, sapi


def test_two_failures_route_lines_to_the_windows_voice_without_waiting():
    vs = FakeVoiceStudio().script("error", "error")
    q, pl, sapi = _queue(vs)
    for i in range(3):
        q.say(Line("G", "Mila", f"Line number {i}."))
        assert _wait(lambda n=i + 1: len(pl.got) == n)
    q.shutdown()
    assert all(a.startswith(b"SAPI") for a in pl.got)
    assert q.breaker.state == DOWN
    assert len(vs.calls) == 2                  # the third line never asked VoiceStudio


def test_a_slow_server_hands_the_line_to_sapi_and_the_late_take_is_cached(monkeypatch):
    monkeypatch.setattr(Breaker, "deadline", staticmethod(lambda chars: 0.2))
    vs = FakeVoiceStudio(latency=0.0).script("slow:0.6")
    q, pl, sapi = _queue(vs)
    q.say(Line("G", "Mila", "This one is slow."))
    assert _wait(lambda: pl.got)
    assert pl.got[0].startswith(b"SAPI")        # not kept waiting
    assert q.breaker.state == SLOW
    assert _wait(lambda: q.breaker.state == UP)  # the late answer arrived: server is fine
    assert any(k[0] == "voicestudio" for k in q._cache)  # ...and its take is cached
    q.shutdown()


def test_wait_mode_never_gives_up_on_voicestudio():
    vs = FakeVoiceStudio().script("slow:0.3")
    q, pl, sapi = _queue(vs, mode="wait")
    q.say(Line("G", "Mila", "Patience."))
    assert _wait(lambda: pl.got)
    q.shutdown()
    assert pl.got[0].startswith(b"RIFF") and sapi.calls == []


def test_skip_mode_says_nothing_when_voicestudio_fails():
    vs = FakeVoiceStudio().script("error", "error", "ok")
    q, pl, sapi = _queue(vs, mode="skip")
    done = []
    q.on_done = lambda line: done.append(line.text)
    for i in range(2):
        q.say(Line("G", "Mila", f"Dropped {i}."))
        assert _wait(lambda n=i + 1: len(done) == n)
    q.shutdown()
    assert pl.got == [] and sapi.calls == []


def test_a_skipped_line_is_not_counted_as_a_failure():
    vs = FakeVoiceStudio(latency=0.3)
    q, pl, sapi = _queue(vs)
    q.say(Line("G", "Mila", "First, to be replaced."))
    time.sleep(0.05)
    q.say(Line("G", "Mila", "Second wins."))
    assert _wait(lambda: pl.got)
    q.shutdown()
    assert q.breaker.failures == 0


def test_down_server_stops_prefetch():
    vs = FakeVoiceStudio()
    q, pl, sapi = _queue(vs)
    q.breaker.failure(), q.breaker.failure()
    q.prefetch(Line("G", "Mila", "A guess."), whole=True)
    time.sleep(0.2)
    q.shutdown()
    assert vs.calls == []


def test_setting_reaches_the_queue_and_is_saved(win, app):
    from app.ui.settings_view import SettingsView
    assert win.queue.fallback_mode() == "sapi"
    win.cfg.settings.vs_fallback = "skip"
    assert win.queue.fallback_mode() == "skip"
    sv = win.settings_view
    assert isinstance(sv, SettingsView)
    sv.cb_fallback.setCurrentIndex(sv.cb_fallback.findData("wait"))
    assert win.cfg.settings.vs_fallback == "wait"
