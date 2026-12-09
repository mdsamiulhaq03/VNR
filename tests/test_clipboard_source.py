"""Reading text copied by Textractor and similar programs."""
from app.sources.clipboard_source import MAX_CHARS, ClipboardSource


def _src(ours=False):
    got = []
    s = ClipboardSource(got.append, is_ours=lambda: ours)
    return s, got


def test_a_copied_line_becomes_an_event_without_a_speaker():
    s, got = _src()
    assert s.feed_text("  He opened   the\ndoor. ")
    ev = got[0]
    assert ev.text == "He opened the door." and ev.who == "" and ev.source == "clipboard"
    assert s.live


def test_the_same_line_twice_is_one_line_and_a_later_repeat_is_new():
    s, got = _src()
    s.feed_text("One."), s.feed_text("One."), s.feed_text("Two."), s.feed_text("One.")
    assert [e.text for e in got] == ["One.", "Two.", "One."]


def test_things_that_are_not_dialogue_are_ignored():
    s, got = _src()
    for t in ("", "   ", "…!?", "♪♪", "x" * (MAX_CHARS + 1)):
        assert not s.feed_text(t)
    assert got == [] and s.dropped >= 4


def test_nothing_is_taken_while_vn_reader_itself_is_in_front():
    s, got = _src(ours=True)
    assert not s.feed_text("Copied with VN Reader's own copy button.")
    assert got == []


def test_stopped_means_nothing_and_japanese_text_counts():
    s, got = _src()
    s.stop()
    assert not s.feed_text("Hello.")
    s.start()
    assert s.feed_text("彼は扉を開けた。") and got[0].text == "彼は扉を開けた。"


def test_not_live_before_any_line():
    s, _ = _src()
    assert not s.live


# ---- the real clipboard and the window ----------------------------------------------------
def test_the_watcher_reads_the_real_clipboard(app):
    from PySide6.QtGui import QGuiApplication

    from app.sources.clipboard_source import ClipboardWatcher
    got = []
    w = ClipboardWatcher(got.append)
    assert w.start()
    QGuiApplication.clipboard().setText("Line from Textractor.")
    app.processEvents()
    assert [e.text for e in got] == ["Line from Textractor."]
    w.stop()
    QGuiApplication.clipboard().setText("Ignored after stop.")
    app.processEvents()
    assert len(got) == 1


def _spoken(win, monkeypatch):
    said = []
    monkeypatch.setattr(win, "_speak", lambda n, t, h="", shown="": said.append((n, t)))
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.settings.read_narrator = True
    win.ocr._running = True
    return said


def test_in_a_clipboard_game_a_copied_line_is_read_by_the_narrator(win, monkeypatch):
    from app.dialogue import DialogueEvent
    said = _spoken(win, monkeypatch)
    win.cfg.game_info(win.game)["text_source"] = "clipboard"
    try:
        win._on_clipboard_event(DialogueEvent.from_clipboard("A line from an RPG Maker game."))
        from app.config import NARRATOR
        assert said == [(NARRATOR, "A line from an RPG Maker game.")]
        r = win.cfg.game_info(win.game)["resume"]
        assert r["text"] == "A line from an RPG Maker game."
    finally:
        win.ocr._running = False


def test_other_text_sources_ignore_the_clipboard(win, monkeypatch):
    from app.dialogue import DialogueEvent
    said = _spoken(win, monkeypatch)
    try:
        for src in ("auto", "hook", "ocr", "files"):
            win.cfg.game_info(win.game)["text_source"] = src
            win._on_clipboard_event(DialogueEvent.from_clipboard("Should not be read."))
        assert said == []
    finally:
        win.ocr._running = False


def test_clipboard_mode_rests_ocr_and_the_hook_ignores_nothing_else(win):
    win.cfg.game_info(win.game)["text_source"] = "clipboard"
    win._auto_paused = False
    win._sync_ocr_pause()
    assert win.ocr.paused
    win.cfg.game_info(win.game)["text_source"] = "ocr"
    win._sync_ocr_pause()
    assert not win.ocr.paused


def test_no_speaker_message_when_the_narrator_is_off(win, monkeypatch):
    from app.dialogue import DialogueEvent
    _spoken(win, monkeypatch)
    win.cfg.settings.read_narrator = False
    win.cfg.game_info(win.game)["text_source"] = "clipboard"
    msgs = []
    monkeypatch.setattr(win, "_status_msg", lambda m, ms=0: msgs.append(m))
    try:
        win._on_clipboard_event(DialogueEvent.from_clipboard("Silent line."))
        assert any("Read the narrator" in m for m in msgs)
    finally:
        win.ocr._running = False
