"""Switching Windows' sound output (speakers -> headphones) moves the voice with it."""
import time

import numpy as np

from app.audio import player as player_mod
from app.audio.devices import DeviceWatcher


def test_watcher_calls_back_only_when_the_device_changes():
    ids = iter(["speakers", "speakers", "headphones", "headphones", "headphones"])
    seen = []
    w = DeviceWatcher(lambda: seen.append(1), interval=0.02,
                      get_id=lambda: next(ids, "headphones"))
    w.start()
    time.sleep(0.3)
    w.stop()
    assert seen == [1] and w.current == "headphones"


def test_reopen_refreshes_devices_and_keeps_the_queue(monkeypatch):
    opened, calls = [], []

    class FakeStream:
        active = True

        def __init__(self, **kw):
            opened.append(kw["samplerate"])

        def start(self):
            pass

        def abort(self):
            calls.append("abort")

        def close(self):
            calls.append("close")

    monkeypatch.setattr(player_mod.sd, "OutputStream", FakeStream)
    monkeypatch.setattr(player_mod.sd, "_terminate", lambda: calls.append("terminate"))
    monkeypatch.setattr(player_mod.sd, "_initialize", lambda: calls.append("init"))
    p = player_mod.Player()
    p.enqueue(np.zeros(4800, np.float32), 24000, tag="line")
    assert opened == [24000]
    p.reopen()
    assert calls == ["abort", "close", "terminate", "init"]
    assert opened == [24000, 24000]                 # a new stream on the new device
    assert p.is_playing()                            # the queued line plays on
    p.close()


def test_reopen_before_any_audio_opens_nothing(monkeypatch):
    opened = []
    monkeypatch.setattr(player_mod.sd, "OutputStream", lambda **kw: opened.append(kw))
    monkeypatch.setattr(player_mod.sd, "_terminate", lambda: None)
    monkeypatch.setattr(player_mod.sd, "_initialize", lambda: None)
    p = player_mod.Player()
    p.reopen()
    assert opened == []                              # opened on the first line instead
