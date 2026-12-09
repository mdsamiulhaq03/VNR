"""Play a recorded hook session (tools/record_hook.py) back through the app.

The packets go through the same HookSource.feed() a real game's UDP datagrams do, into a
real window, with a fake voice server and no sound: what comes out is what the app would
have asked the voice to say, in order, and what it would have done to the game.
"""
import json
import time
from pathlib import Path

from app.sources.hook_source import HookSource
from tests.fakes import FakeVoiceStudio


class RecordingPlayer:
    """Takes the audio and does nothing with it."""
    paused = False

    def __init__(self):
        self.audio = []

    def enqueue_bytes(self, audio, *a, **k):
        self.audio.append(audio)

    def enqueue_parts(self, audio, *a, **k):
        self.audio.append(audio)

    def stop(self, *a, **k):
        pass

    def is_playing(self):
        return False

    def current(self):
        return None, 0.0


def load(path) -> list[dict]:
    return [json.loads(ln) for ln in Path(path).read_text("utf-8").splitlines() if ln.strip()]


def replay(win, packets: list[dict], settle: float = 0.15):
    """Feed every packet to the window; returns (fake voice server, line callbacks seen)."""
    vs = FakeVoiceStudio()
    win.queue.primary = vs
    win.queue.player = RecordingPlayer()
    win.ocr._running = True
    handled = []
    hs = HookSource(lambda who, text, lid, extra: (handled.append((who, text, lid)),
                                                   win._on_hook_line(who, text, lid, extra)),
                    port=0)
    for p in packets:
        hs.feed(json.dumps(p).encode("utf-8"))
        time.sleep(settle)                   # lines arrive a moment apart, like a reader's clicks
    return vs, handled, hs
