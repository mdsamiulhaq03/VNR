"""A resume point (the last line read) and 'prepare every voice now'."""
from app import voice_prep


def _quiet(win, monkeypatch):
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    return toasts


def test_the_last_line_read_is_remembered_per_game(win, monkeypatch):
    _quiet(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "First line.", "game/s.rpy:1", {"how": "screen"})
        win._on_hook_line("Mila", "Second line.", "game/s.rpy:2", {"how": "screen"})
        r = win.cfg.game_info(win.game)["resume"]
        assert (r["who"], r["text"], r["id"]) == ("Mila", "Second line.", "s.rpy:2")
        assert r["at"] > 0
        win._on_hook_line("Mila", "First line.", "game/s.rpy:1",
                          {"how": "screen", "rollback": True})   # went back: not progress
        assert win.cfg.game_info(win.game)["resume"]["text"] == "Second line."
    finally:
        win.ocr._running = False


def test_narration_has_no_speaker_and_long_text_is_cut(win, monkeypatch):
    _quiet(win, monkeypatch)
    win.cfg.settings.read_narrator = True
    win._show_and_speak("", "x" * 1000)
    r = win.cfg.game_info(win.game)["resume"]
    assert r["who"] == "" and len(r["text"]) == 400


def test_where_i_stopped_shows_it_or_says_nothing_yet(win, monkeypatch):
    from app.ui.window import games
    shown = []
    monkeypatch.setattr(games, "info_dialog", lambda parent, title, text: shown.append(text))
    win._where_stopped("Never Read")
    assert "No line has been read" in shown[-1]
    win.cfg.game_info("Eden")["resume"] = {"who": "Mila", "text": "Hello.", "id": "s.rpy:9",
                                           "at": 1_700_000_000}
    win._where_stopped("Eden")
    assert "Mila: Hello." in shown[-1] and "s.rpy:9" in shown[-1]


def test_prepare_every_voice_covers_the_whole_cast_not_just_the_main_one(win, monkeypatch):
    toasts = _quiet(win, monkeypatch)
    win.bank.enabled = lambda: True
    win.bank.cached = lambda design: ""
    win._vs_ok = True
    for n in ("Mila", "Yuki", "Extra One"):
        win.cfg.character("Cast Game", n)
    win.cfg.character("Cast Game", "Yuki")["voice_override"] = "sapi:Zira"   # not made by us
    started = []
    monkeypatch.setattr(win.prep, "start", lambda jobs, what="": started.append(jobs))
    n = win._rehearse_cast("Cast Game")
    names = {j[0] for j in started[-1] if not j[2]}
    assert names == {"Mila", "Extra One"} and n == 2     # Yuki has her own voice
    assert toasts[-1].startswith("Making 2 voices")


def test_prepare_every_voice_waits_for_voicestudio_and_skips_finished_work(win, monkeypatch):
    toasts = _quiet(win, monkeypatch)
    win.bank.enabled = lambda: True
    win._vs_ok = False
    assert win._rehearse_cast(win.game) == 0 and "isn't ready" in toasts[-1]
    win._vs_ok = True
    win.cfg.character("Done Game", "Mila")
    win.bank.cached = lambda design: "clone-id"          # everything exists already
    started = []
    monkeypatch.setattr(win.prep, "start", lambda jobs, what="": started.append(jobs))
    assert win._rehearse_cast("Done Game") == 0 and not started
    assert "already made" in toasts[-1]
    assert voice_prep.Plan("x", 0)
