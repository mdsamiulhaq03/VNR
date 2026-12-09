"""Lines the player has heard before: skip them, read them fast, or read as usual."""
from app.playtime import PlayLog
from app.speech_queue import Line, SpeechQueue
from tests.fakes import FakeVoiceStudio


# ---- PlayLog -----------------------------------------------------------------------
def test_heard_is_separate_from_seen(tmp_path):
    pl = PlayLog(tmp_path / "p.json")
    pl.mark_seen("G", "script.rpy:1")
    assert not pl.is_heard("G", "script.rpy:1")
    pl.mark_heard("G", "script.rpy:1", "")
    assert pl.is_heard("G", "script.rpy:1") and not pl.is_heard("G", "script.rpy:2")


def test_heard_survives_a_reload_and_is_capped(tmp_path):
    pl = PlayLog(tmp_path / "p.json")
    pl.HEARD_MAX = 3
    for i in range(5):
        pl.mark_heard("G", f"k{i}")
    assert not pl.is_heard("G", "k0") and pl.is_heard("G", "k4")
    pl.save(force=True)
    again = PlayLog(tmp_path / "p.json")
    assert again.is_heard("G", "k4") and not again.is_heard("G", "k1")
    assert "_heard_set" not in (tmp_path / "p.json").read_text("utf-8")


def test_line_key_ignores_spacing_but_not_speaker_or_game():
    k = PlayLog.line_key
    assert k("G", "Mila", "Hello   there.") == k("G", "Mila", "Hello there.")
    assert k("G", "Mila", "Hi.") != k("G", "Yuki", "Hi.")
    assert k("G", "Mila", "Hi.") != k("H", "Mila", "Hi.")


# ---- SpeechQueue: heard only once playback has started ------------------------------
class _Player:
    def enqueue_bytes(self, *a, **k):
        pass

    def stop(self):
        pass


def test_queue_reports_start_after_first_audio_and_not_for_a_failed_line():
    import time
    vs = FakeVoiceStudio().script("ok", "error")
    started = []
    q = SpeechQueue(vs, None, _Player())
    q.on_start = lambda line: started.append(line.text)
    q.say(Line("G", "Mila", "First.", heard=("a",)))
    t = time.time()
    while not started and time.time() - t < 3:
        time.sleep(0.01)
    q.say(Line("G", "Mila", "Second one fails."))
    time.sleep(0.3)
    q.shutdown()
    assert started == ["First."]


def test_fast_lines_are_spoken_faster():
    import time
    vs = FakeVoiceStudio()
    q = SpeechQueue(vs, None, _Player())
    for text, mult in (("Normal pace.", 1.0), ("Hurry up.", 1.4)):
        n = len(vs.calls)
        q.say(Line("G", "Mila", text, speed_mult=mult))
        t = time.time()
        while len(vs.calls) == n and time.time() - t < 3:
            time.sleep(0.01)
    q.shutdown()
    normal, fast = vs.calls[0]["speed"], vs.calls[1]["speed"]
    assert fast > normal                  # the engine's own cap (1.1), the rest is stretched


# ---- the window: policy per game ----------------------------------------------------
def _hook(win, text, lid, seen=False):
    win._on_hook_line("Mila", text, lid, {"how": "screen", "seen": seen})


def _setup(win, monkeypatch, policy):
    spoken = []

    def speak(n, t, h="", shown=""):
        spoken.append((t, win._speak_ctx))
        win._speak_ctx = None
    monkeypatch.setattr(win, "_speak", speak)
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.character(win.game, "Mila")
    win.cfg.game_info(win.game)["heard_policy"] = policy
    win.cfg.settings.read_names = False
    win.ocr._running = True
    return spoken


def test_default_policy_reads_everything(win, monkeypatch):
    spoken = _setup(win, monkeypatch, "read")
    try:
        _hook(win, "Hello.", "game/s.rpy:1", seen=True)
        assert [t for t, _ in spoken] == ["Hello."]
    finally:
        win.ocr._running = False


def test_skip_policy_skips_lines_the_game_says_were_seen(win, monkeypatch):
    spoken = _setup(win, monkeypatch, "skip")
    try:
        _hook(win, "New line.", "game/s.rpy:1", seen=False)
        _hook(win, "Old line.", "game/s.rpy:2", seen=True)
        assert [t for t, _ in spoken] == ["New line."]
    finally:
        win.ocr._running = False


def test_skip_policy_uses_our_own_record_when_the_game_forgot(win, monkeypatch):
    spoken = _setup(win, monkeypatch, "skip")
    win.playlog.mark_heard(win.game, "s.rpy:7")
    win.playlog.mark_heard(win.game, win.playlog.line_key(win.game, "Mila", "By hash."))
    try:
        _hook(win, "By id.", "game/s.rpy:7", seen=False)
        _hook(win, "By hash.", "game/s.rpy:8", seen=False)
        _hook(win, "Fresh.", "game/s.rpy:9", seen=False)
        assert [t for t, _ in spoken] == ["Fresh."]
    finally:
        win.ocr._running = False


def test_fast_policy_speaks_heard_lines_with_a_speed_boost(win, monkeypatch):
    spoken = _setup(win, monkeypatch, "fast")
    try:
        _hook(win, "New line.", "game/s.rpy:1", seen=False)
        _hook(win, "Old line.", "game/s.rpy:2", seen=True)
        (_, c1), (_, c2) = spoken
        assert c1[1] == 1.0 and c2[1] == win.HEARD_FAST
        assert c2[0] == "s.rpy:2"
    finally:
        win.ocr._running = False


def test_policy_is_set_per_game_and_read_clears_it(win):
    win._set_heard_policy(win.game, "skip")
    assert win.cfg.game_info(win.game)["heard_policy"] == "skip"
    win._set_heard_policy(win.game, "fast")
    assert win.cfg.game_info(win.game)["heard_policy"] == "fast"
    win._set_heard_policy(win.game, "read")
    assert "heard_policy" not in win.cfg.game_info(win.game)


def test_queue_start_marks_the_line_heard(win):
    win.queue.on_start(Line(win.game, "Mila", "Hi.", heard=("s.rpy:3", "h:abc")))
    assert win.playlog.is_heard(win.game, "s.rpy:3") and win.playlog.is_heard(win.game, "h:abc")
