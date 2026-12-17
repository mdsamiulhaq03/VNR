"""Keeping VoiceStudio's model in memory while reading: VoiceStudio unloads it ~15 min
after loading it even while it's in use, and the reload (~6 s) must not fall on a line."""
import threading
import time

from app.tts.voicestudio import VoiceStudioEngine
from tests.test_ocr_loop import _wait
from tests.test_voicestudio_gate import FakeSession, _engine


class R:
    def __init__(self, code=200, body=None):
        self.status_code, self._body = code, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def _loaded(body, code=200):
    e = VoiceStudioEngine()

    class S:
        def get(self, url, **kw):
            assert url.endswith("/model/loaded")
            if isinstance(body, Exception) and not isinstance(body, ValueError):
                raise body
            return R(code, body)
    e._session = S()
    return e.model_loaded()


def test_model_loaded_reads_voicestudios_answer():
    tts = {"id": "tts", "engine_id": "omnivoice", "is_active_engine": True}
    assert _loaded({"models": [tts], "count": 1}) is True
    assert _loaded({"models": [], "count": 0}) is False
    assert _loaded({"models": [{"id": "asr", "is_active_engine": False}]}) is False
    assert _loaded({}, 500) is None                      # can't tell: do nothing
    assert _loaded(ValueError("not json")) is None
    import requests
    assert _loaded(requests.ConnectionError("down")) is None


def test_warm_is_one_tiny_quiet_time_request_after_a_line():
    s = FakeSession(delay=0.15)
    e = _engine(s)
    t = threading.Thread(target=lambda: e.synth("a line", "v"))
    t.start()
    time.sleep(0.03)
    assert e.warm() is True
    t.join(5)
    assert s.order == ["a line", VoiceStudioEngine.WARM_TEXT]   # the line went first


def test_window_warms_only_while_reading_and_only_when_unloaded(win, monkeypatch):
    calls = {"loaded": 0, "warm": 0}
    state = {"loaded": False}

    def loaded():
        calls["loaded"] += 1
        return state["loaded"]

    def warm():
        calls["warm"] += 1
        time.sleep(0.2)
        state["loaded"] = True
        return True
    monkeypatch.setattr(win.vs, "model_loaded", loaded)
    monkeypatch.setattr(win.vs, "warm", warm)
    monkeypatch.setattr(win.vs, "available_nowait", lambda: True)
    win._keep_voice_warm()                               # not reading: nothing
    time.sleep(0.1)
    assert calls == {"loaded": 0, "warm": 0}
    win.ocr._running = True
    try:
        win._keep_voice_warm()
        win._keep_voice_warm()                           # (already checking: not twice)
        assert _wait(lambda: calls["warm"] == 1 and not win._warming, 3)
        win._keep_voice_warm()                           # loaded now: no request
        assert _wait(lambda: calls["loaded"] == 2 and not win._warming, 3)
        assert calls["warm"] == 1
        win.queue.prefer_sapi = True                     # Windows voices: leave it be
        win._keep_voice_warm()
        time.sleep(0.1)
        assert calls["loaded"] == 2
    finally:
        win.ocr._running = False
        win.queue.prefer_sapi = False
