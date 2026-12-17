"""Speed work: fewer VoiceStudio requests per line, skipped lines' requests dropped,
the OCR loop skipping work on unchanged frames, and a size-bounded speech cache."""
import io
import threading
import time

import numpy as np
import soundfile as sf

from app.audio.split import split_at_pauses
from app.speech_queue import CHUNK_MAX, Line, SpeechQueue, chunks
from app.sources import ocr_source as m
from app.sources import preprocess
from app.tts.base import TTSCancelled
from tests.test_ocr_loop import _wait, loop  # noqa: F401  (fixture)
from tests.test_voicestudio_gate import FakeSession, _engine


# ------------------------------------------------------------ requests per line
def test_chunks_first_sentence_alone_then_the_rest():
    parts = ["This is the first sentence.", "Second one here.", "Third one here."]
    assert chunks(parts) == [[0], [1, 2]]
    assert chunks(["Just one sentence here."]) == [[0]]
    assert chunks([]) == []


def test_chunks_short_first_sentence_takes_the_next_along():
    assert chunks(["Wait.", "Are you serious right now?", "Fine."]) == [[0, 1], [2]]
    assert chunks(["Wait.", "Okay."]) == [[0], [1]]        # never leaves nothing for later


def test_chunks_long_rest_is_split():
    parts = ["Opening sentence for the line."] + [f"Sentence number {i} " + "x" * 60 + "."
                                                 for i in range(10)]
    groups = chunks(parts)
    assert groups[0] == [0]
    assert sorted(i for g in groups for i in g) == list(range(len(parts)))
    for g in groups[1:]:
        assert len(" ".join(parts[i] for i in g)) <= CHUNK_MAX or len(g) == 1


def test_split_at_pauses_cuts_in_the_silence():
    sr = 24000
    tone = lambda s: (0.5 * np.sin(np.arange(int(sr * s)) * 0.05)).astype(np.float32)
    gap = np.zeros(int(sr * 0.25), np.float32)
    data = np.concatenate([tone(1.0), gap, tone(2.0)])
    a, b = split_at_pauses(data, sr, [1.0, 2.0])
    assert len(a) + len(b) == len(data)
    assert np.array_equal(np.concatenate([a, b]), data)
    cut = len(a) / sr
    assert 1.0 <= cut <= 1.25                         # inside the pause, not mid-word


def test_split_at_pauses_edge_cases():
    sr = 24000
    data = np.ones(100, np.float32)
    assert [len(p) for p in split_at_pauses(data, sr, [1.0])] == [100]
    parts = split_at_pauses(data, sr, [1, 1, 1])
    assert len(parts) == 3 and sum(map(len, parts)) == 100 and all(len(p) for p in parts)


class SplitPlayer:
    paused = False

    def __init__(self):
        self.got = []
        self.ev = threading.Event()

    def enqueue_bytes(self, b, tag=None, effect=None):
        self.got.append(("one", tag))
        self.ev.set()

    def enqueue_parts(self, b, tags, weights, effect=None):
        self.got.append(("parts", tags, weights))
        self.ev.set()

    def stop(self):
        pass

    def is_playing(self):
        return False


class FakeVS:
    name = "vs"

    def __init__(self, delay=0.05):
        self.delay, self.calls = delay, []

    def available(self):
        return True

    def synth(self, text, voice, speed=1.0, **o):
        self.calls.append(text)
        time.sleep(self.delay)
        return b"RIFF" + text.encode()


def test_rest_of_line_is_one_request_tagged_per_sentence():
    vs, pl = FakeVS(), SplitPlayer()
    q = SpeechQueue(vs, None, pl)
    q.say(Line("G", "Aiko", "This is the first sentence. Second one here. And the third.",
               uid=7))
    assert _wait(lambda: len(pl.got) == 2)
    q.shutdown()
    assert vs.calls == ["This is the first sentence.", "Second one here. And the third."]
    assert pl.got[0] == ("one", (7, 0, 3))
    kind, tags, weights = pl.got[1]
    assert kind == "parts" and tags == [(7, 1, 3), (7, 2, 3)]
    assert weights == [len("Second one here."), len("And the third.")]


def test_prefetch_matches_the_first_request():
    """A short first sentence is sent together with the next one: the prefetch must
    make exactly that text, or say() would find nothing ready."""
    vs, pl = FakeVS(delay=0.2), SplitPlayer()
    q = SpeechQueue(vs, None, pl)
    line = Line("G", "Aiko", "Wait. Are you serious right now? I told you so yesterday.")
    q.prefetch(line)
    time.sleep(0.05)
    q.say(line)
    assert _wait(lambda: len(pl.got) == 2)
    q.shutdown()
    assert vs.calls == ["Wait. Are you serious right now?", "I told you so yesterday."]


def test_player_enqueue_parts_tags_each_piece(monkeypatch):
    from app.audio import player as player_mod
    p = player_mod.Player()
    got = []
    monkeypatch.setattr(p, "enqueue", lambda data, sr, tag=None, effect=None:
                        got.append((len(data), tag)))
    sr = 24000
    buf = io.BytesIO()
    sf.write(buf, np.concatenate([np.full(sr, 0.4, np.float32), np.zeros(sr // 4, np.float32),
                                  np.full(sr, 0.4, np.float32)]), sr, format="WAV")
    p.enqueue_parts(buf.getvalue(), ["a", "b"], [1, 1])
    assert [t for _, t in got] == ["a", "b"]
    assert sum(n for n, _ in got) == sr * 2 + sr // 4


# ------------------------------------------------------- skipped lines' requests
def test_stale_request_is_dropped_before_it_is_sent():
    s = FakeSession(delay=0.3)
    e = _engine(s)
    first = threading.Thread(target=lambda: e.synth("being made", "v"))
    first.start()
    time.sleep(0.05)                          # VoiceStudio is busy with it
    skipped = {"v": False}
    out = {}

    def waiting():
        try:
            with e.cancel_when(lambda: skipped["v"]):
                out["r"] = e.synth("skipped line", "v")
        except TTSCancelled:
            out["r"] = "cancelled"
    t = threading.Thread(target=waiting)
    t.start()
    time.sleep(0.05)
    skipped["v"] = True                       # the player clicked on
    t.join(2)
    first.join(2)
    assert out["r"] == "cancelled"
    assert s.order == ["being made"]          # the skipped line was never sent


def test_new_line_drops_old_lines_queued_requests():
    """Clicking through lines quickly: only the line being made and the newest one
    reach VoiceStudio."""
    from app.tts.voicestudio import VoiceStudioEngine
    s = FakeSession(delay=0.25)
    e = _engine(s)
    e.available = lambda: True
    pl = SplitPlayer()
    q = SpeechQueue(e, None, pl)
    for i in range(4):
        q.say(Line("G", "Aiko", f"Line number {i} is here.", uid=i + 1))
        time.sleep(0.05)
    assert _wait(lambda: any(g[1] and g[1][0] == 4 for g in pl.got if g[0] == "one"), 4)
    q.shutdown()
    assert s.order[-1] == "Line number 3 is here."
    assert len(s.order) <= 2
    assert isinstance(e, VoiceStudioEngine)


# ------------------------------------------------------------------- cache size
def test_cache_is_bounded_by_size():
    vs, pl = FakeVS(delay=0), SplitPlayer()
    q = SpeechQueue(vs, None, pl)
    q.cache_budget = 100
    for i in range(10):
        q._synth(vs, "v", {}, f"text {i} " + "x" * 30, 1.0)
    q.shutdown()
    assert q._cache_bytes == sum(len(v) for v in q._cache.values()) <= 100
    assert len(q._cache) >= 1


# ------------------------------------------------------------------ OCR loop
def test_otsu_matches_the_classic_loop():
    def classic(gray):
        hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
        total, sum_all = gray.size, np.dot(np.arange(256), hist)
        w_b = sum_b = 0.0
        best_t, best_var = 127, -1.0
        for t in range(256):
            w_b += hist[t]
            if w_b == 0:
                continue
            w_f = total - w_b
            if w_f == 0:
                break
            sum_b += t * hist[t]
            var = w_b * w_f * (sum_b / w_b - (sum_all - sum_b) / w_f) ** 2
            if var > best_var:
                best_var, best_t = var, t
        return best_t
    rng = np.random.default_rng(3)
    for i in range(100):
        g = rng.integers(0, 256, (rng.integers(1, 40), rng.integers(1, 40)), dtype=np.uint8)
        if i % 5 == 0:
            g[:] = g.flat[0]
        assert preprocess.otsu_threshold(g) == classic(g)


def test_still_frame_is_ocrd_once_per_line(loop, monkeypatch):  # noqa: F811
    src, screen, spoken = loop
    reads = []
    real = m.make_ocr

    def counting(o):
        ocr = real(o)
        rd = ocr.read_dialogue
        ocr.read_dialogue = lambda img, opts: reads.append(1) or rd(img, opts)
        return ocr
    monkeypatch.setattr(m, "make_ocr", counting)
    screen.text = "A perfectly still dialogue box."
    src.start()
    assert _wait(lambda: spoken)
    time.sleep(0.3)
    assert spoken == [("Mila", "A perfectly still dialogue box.")]
    assert len(reads) == 1           # the confirming read reused the identical frame


# ------------------------------------------------------------------- live log
def test_applog_ring_buffer_and_since():
    from app import applog
    start = applog.last_seq()
    applog.log("voice", "first\nentry")
    applog.error("ocr", "broken")
    new = applog.since(start)
    assert [e.source for e in new] == ["voice", "ocr"]
    assert "⏎" in new[0].text and new[1].level == "error"
    assert "VoiceStudio" in new[0].line() and "ERROR" in new[1].line()
    assert applog.since(applog.last_seq()) == []


def test_voicestudio_requests_are_logged():
    from app import applog
    s = FakeSession(delay=0.01)
    e = _engine(s)
    start = applog.last_seq()
    e.synth("Hello from the log test.", "v", steps=8)
    got = [x.text for x in applog.since(start) if x.source == "voice"]
    assert any("/v1/audio/speech" in t and "8 steps" in t and "Hello from the log" in t
               for t in got)


def test_logs_page_shows_entries_live(qtbot=None):
    from PySide6.QtWidgets import QApplication
    from app import applog
    from app.ui.logs_view import LogsView
    app = QApplication.instance() or QApplication([])
    v = LogsView()
    v.show()
    applog.log("hook", "game/script.rpy:12: Mila | 'A live line.'")
    applog.warn("voice", "VoiceStudio offline (test)")
    end = time.time() + 3
    while "A live line." not in v.view.toPlainText() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert "A live line." in v.view.toPlainText()
    v.cb_source.setCurrentIndex([k for k, _ in __import__(
        "app.ui.logs_view", fromlist=["FILTERS"]).FILTERS].index("!"))
    text = v.view.toPlainText()
    assert "offline (test)" in text and "A live line." not in text
    v.ed_find.setText("nothing matches this")
    assert v.view.toPlainText() == ""
    v.close()


# ------------------------------------------------------------ stall sampler
def test_stall_sampler_names_the_function_that_blocked():
    from app import perf as perf_mod
    ready = threading.Event()
    box = {}

    def stuck_in_slow_thing():
        time.sleep(0.6)

    def ui():
        box["s"] = perf_mod.StallSampler(threading.get_ident(), threshold=0.15, period=0.02)
        ready.set()
        for _ in range(5):
            box["s"].beat()
            time.sleep(0.02)
        stuck_in_slow_thing()
        box["s"].beat()

    t = threading.Thread(target=ui)
    t.start()
    t.join(5)
    assert ready.is_set()
    s = box["s"]
    try:
        assert "stuck_in_slow_thing" in s.take()
        assert s.take() == ""                       # taken: forgotten
    finally:
        s.stop()


def test_stall_message_says_where(monkeypatch):
    from app import applog, perf as perf_mod
    got = []
    monkeypatch.setattr(applog, "warn", lambda src, text: got.append(text))
    perf_mod.stall(420, "ui.main_window._refresh_ready:3364")
    assert got and "420ms" in got[0] and "_refresh_ready" in got[0]
    assert perf_mod.recent_stalls[-1][1:] == (420, "ui.main_window._refresh_ready:3364")


# ------------------------------------------------------------ voice-ready refresh
def test_refresh_ready_is_incremental(win, monkeypatch):
    presets = win.cfg.settings.presets
    first, second = presets[0]["id"], presets[1]["id"]
    states = {}
    monkeypatch.setattr(win.bank, "status",
                        lambda d: states.get(d.get("_pid"), ""))
    real_design = win._preset_design
    monkeypatch.setattr(win, "_preset_design",
                        lambda pid, by_id=None: dict(real_design(pid, by_id), _pid=pid))
    win._reload_presets()                              # every card shown once
    updated = []
    real_update = win.presets_view.update
    monkeypatch.setattr(win.presets_view, "update",
                        lambda p, st: (updated.append((p["id"], st)), real_update(p, st)))
    win._refresh_ready()
    assert updated == []                               # nothing changed: nothing rebuilt
    states[first] = "ready"
    win._refresh_ready()
    assert updated == [(first, "ready")]
    assert win.presets_view._status[first] == "ready"
    updated.clear()
    win._refresh_ready(force=second)                   # e.g. re-rolled: same state, new seed
    assert updated == [(second, "")]


def test_voice_ready_signals_are_coalesced(win, monkeypatch, app):
    calls = []
    monkeypatch.setattr(win, "_refresh_ready", lambda force="": calls.append(1))
    win._ready_timer.timeout.disconnect()
    win._ready_timer.timeout.connect(win._refresh_ready)
    for _ in range(5):
        win.bridge.voice_ready.emit("k")
    app.processEvents()
    import time as _t
    end = _t.time() + 2
    while not calls and _t.time() < end:
        app.processEvents()
        _t.sleep(0.02)
    _t.sleep(0.2)
    app.processEvents()
    assert calls == [1]                                # five voices ready -> one refresh


# ------------------------------------------------------- cache key and counters
def test_quality_or_model_change_never_reuses_old_audio():
    """The engine's diffusion steps (Quality) and model weren't in the cache key: after
    changing Quality, lines could still play the old quality's audio."""
    s = FakeSession(delay=0)
    e = _engine(s)
    pl = SplitPlayer()
    q = SpeechQueue(e, None, pl)
    try:
        q._synth(e, "v", {}, "Same line.", 1.0)
        q._synth(e, "v", {}, "Same line.", 1.0)
        assert s.order == ["Same line."]                  # second one from the cache
        e.num_step = 6                                    # Quality: Instant
        q._synth(e, "v", {}, "Same line.", 1.0)
        assert len(s.order) == 2
        e.model = "omnivoice-hq"
        q._synth(e, "v", {}, "Same line.", 1.0)
        assert len(s.order) == 3
        assert q.stats["prefetch_made"] == 3 and q.stats["prefetch_hit"] == 1
    finally:
        q.shutdown()


def test_model_setting_is_sent():
    sent = []

    class S(FakeSession):
        def post(self, url, json=None, **kw):
            sent.append(json)
            return super().post(url, json=json, **kw)
    e = _engine(S(delay=0))
    e.synth("Hi.", "v")
    e.model = "omnivoice"
    e.synth("Hi.", "v")
    e.model = ""
    e.synth("Hi.", "v")
    assert [b["model"] for b in sent] == ["tts-1", "omnivoice", "tts-1"]


def test_line_cache_counters():
    vs, pl = FakeVS(delay=0), SplitPlayer()
    q = SpeechQueue(vs, None, pl)
    try:
        q._synth(vs, "v", {}, "Made ahead.", 1.0)                   # a prefetch
        q._synth(vs, "v", {}, "Made ahead.", 1.0, how=[])           # the line: ready
        q._synth(vs, "v", {}, "Made now.", 1.0, how=[])
        assert q.stats["prefetch_made"] == 1 and q.stats["hit"] == 1
        assert q.stats["made"] == 1
    finally:
        q.shutdown()


def test_windows_voice_list_is_read_before_the_first_line():
    """Each line's fallback voice is picked from the Windows voices' list; reading that
    list (COM, ~150 ms) happens when the speech thread starts, not on the first line."""
    import threading
    from app.speech_queue import SpeechQueue
    from tests.fakes import FakeVoiceStudio

    class Sapi:
        name = "sapi"

        def __init__(self):
            self.loaded_on = None

        def voices(self):
            self.loaded_on = threading.current_thread().name
            return []

        def available(self):
            return True

    class P:
        paused = False

        def stop(self, *a, **k): pass
        def is_playing(self): return False

    sapi = Sapi()
    q = SpeechQueue(FakeVoiceStudio(), sapi, P())
    deadline = time.time() + 3
    while sapi.loaded_on is None and time.time() < deadline:
        time.sleep(0.01)
    q.shutdown()
    assert sapi.loaded_on == "speech"              # the speech thread, before any line
