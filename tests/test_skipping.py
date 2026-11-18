"""Skipping through a game must never freeze the app or leave a backlog of old lines."""
import threading
import time

from app.skip_gate import SkipGate
from app.speech_queue import Line, SpeechQueue
from app.tts.base import TTSCancelled, TTSEngine
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_gate_normal_reading_speaks_every_line():
    c = Clock()
    g = SkipGate(700, clock=c)
    for _ in range(5):
        assert g.arrive("x") == "speak"
        c.t += 2.0
    assert not g.skipping


def test_gate_fast_lines_hold_then_the_line_that_stays_is_spoken():
    c = Clock()
    g = SkipGate(700, clock=c)
    assert g.arrive("a") == "speak"
    c.t += 0.05
    assert g.arrive("b") == "enter"            # skipping starts
    for i in range(50):
        c.t += 0.05
        assert g.arrive(f"l{i}") == "hold"
    assert g.settle() is None                  # not on screen long enough yet
    assert abs(g.due() - 0.7) < 1e-6
    c.t += 0.71
    assert g.settle() == "l49"                 # only the newest line, once
    assert not g.skipping
    assert g.settle() is None
    assert g.skipped == 50                     # b + l0..l48 were never spoken
    c.t += 2.0
    assert g.arrive("next") == "speak"


def test_gate_threshold_is_adjustable():
    c = Clock()
    g = SkipGate(200, clock=c)
    g.arrive("a")
    c.t += 0.3
    assert g.arrive("b") == "speak"            # 300 ms apart: not skipping at 200 ms


class SlowEngine(TTSEngine):
    """Each request takes `secs`; a request made inside cancel_when(stale) leaves
    without being made once stale() is true."""
    name = "slow"

    def __init__(self, secs=0.05):
        self.secs = secs
        self.made = []
        self._local = threading.local()
        self._lock = threading.Lock()

    def available(self):
        return True

    def cancel_when(self, stale):
        import contextlib

        @contextlib.contextmanager
        def cm():
            self._local.stale = stale
            try:
                yield
            finally:
                self._local.stale = None
        return cm()

    def synth(self, text, voice, speed=1.0, **opts):
        with self._lock:                      # one at a time, like VoiceStudio
            stale = getattr(self._local, "stale", None)
            if stale is not None and stale():
                raise TTSCancelled("skipped")
            time.sleep(self.secs)
            self.made.append(text)
        return b"RIFF"


class NullPlayer:
    paused = False

    def stop(self):
        pass

    def enqueue_bytes(self, audio, tag=None, effect=None):
        pass

    def is_playing(self):
        return False


def test_cancel_prefetch_drops_requests_not_sent_yet():
    eng = SlowEngine(0.05)
    q = SpeechQueue(eng, None, NullPlayer())
    q.expressive = lambda: False
    try:
        for i in range(20):
            q.prefetch(Line("g", "A", f"Line number {i} here."))
        assert q.prefetching <= SpeechQueue.MAX_PREFETCH    # guesses are capped
        q.cancel_prefetch()
        deadline = time.time() + 3
        while q.prefetching and time.time() < deadline:
            time.sleep(0.02)
        assert q.prefetching == 0
        # At most the request(s) already being made finish; the rest never ran.
        assert len(eng.made) <= 2
    finally:
        q.shutdown()


def test_say_keeps_only_the_newest_line():
    eng = SlowEngine(0.2)
    q = SpeechQueue(eng, None, NullPlayer())
    q.expressive = lambda: False
    try:
        for i in range(30):
            q.say(Line("g", "A", f"Old line {i}.", uid=i + 1))
        q.say(Line("g", "A", "The newest line.", uid=99))
        deadline = time.time() + 3
        while "The newest line." not in eng.made and time.time() < deadline:
            time.sleep(0.02)
        assert "The newest line." in eng.made
        time.sleep(0.3)
        # Nothing old is made after the newest line (no backlog).
        assert eng.made[-1] == "The newest line."
        assert len(eng.made) <= 3
    finally:
        q.shutdown()


def test_holding_skip_never_blocks_the_ui(win, monkeypatch):
    """300 lines 20 ms apart through the real window: each is handled fast, none is
    spoken while skipping, and the line that stays is spoken once."""
    from PySide6.QtWidgets import QApplication
    spoken = []
    monkeypatch.setattr(win.queue, "say", lambda line: spoken.append(line.text))
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.settings.skip_threshold_ms = 300
    win.cfg.settings.quiet_skip = True
    win.cfg.settings.read_names = False
    win.ocr._running = True
    saves = []
    real_save = win.cfg.save
    monkeypatch.setattr(win.cfg, "save", lambda: (saves.append(1), real_save()))
    try:
        win._show_and_speak("Mila", "First line, read normally.")
        assert spoken == ["First line, read normally."]
        took = []
        for i in range(300):
            t = time.perf_counter()
            win._show_and_speak("Mila", f"Skipped line {i}.")
            QApplication.processEvents()
            took.append(time.perf_counter() - t)
            time.sleep(0.002)
        took.sort()
        worst, median = took[-1], took[len(took) // 2]
        assert win.skip.skipping and win.skip_pill.isVisibleTo(win.skip_pill.parent())
        assert spoken == ["First line, read normally."]        # nothing while skipping
        # Typical line a few ms; the worst (a batch of rows laid out) well under the
        # 300 ms skip threshold even on a busy machine.
        assert median < 0.03, f"median {median * 1000:.0f} ms per line on the UI thread"
        assert worst < 0.25, f"a line took {worst * 1000:.0f} ms on the UI thread"
        assert len(saves) < 5                                   # no disk write per line
        # The player stops skipping: the line on screen is spoken within ~1 s.
        t = time.perf_counter()
        while len(spoken) < 2 and time.perf_counter() - t < 2:
            QApplication.processEvents()
            time.sleep(0.01)
        assert spoken[-1] == "Skipped line 299."
        assert time.perf_counter() - t < 1.0
        assert not win.skip.skipping and win.skip_pill.isHidden()
        # Every skipped line still reached the transcript.
        from app.ui.dashboard import _SPEAKER
        rows = [win.transcript.item(i).data(_SPEAKER) for i in range(win.transcript.count())]
        assert ("Mila", "Skipped line 150.") in rows and ("Mila", "Skipped line 299.") in rows
    finally:
        win.ocr._running = False
        win.skip.reset()


def test_stop_during_skipping_speaks_nothing_later(win, monkeypatch):
    from PySide6.QtWidgets import QApplication
    spoken = []
    monkeypatch.setattr(win.queue, "say", lambda line: spoken.append(line.text))
    win.cfg.settings.skip_threshold_ms = 200
    win.cfg.settings.quiet_skip = True
    win.ocr._running = True
    try:
        win._show_and_speak("Mila", "One.")
        win._show_and_speak("Mila", "Two.")
        win._show_and_speak("Mila", "Three.")
        assert win.skip.skipping
        t = time.perf_counter()
        win._stop_voice()                     # F8
        assert time.perf_counter() - t < 0.1
        end = time.perf_counter() + 0.5
        while time.perf_counter() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        assert spoken == ["One."]
    finally:
        win.ocr._running = False
        win.skip.reset()
