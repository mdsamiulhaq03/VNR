"""One game's characters never show up in another game's Cast (or on its Games page).
Asking about a voice (its state, its label) used to create the character: switching
games while the last game's speaker was still on screen filed them under the new game
(Eden's cast ended up in The Nature of Magic)."""
from app.config import NARRATOR


def test_looking_up_a_voice_adds_no_one(win):
    cfg = win.cfg
    d = cfg.design("Some Game", "Stranger")
    assert d and "Stranger" not in cfg.characters("Some Game")
    win._voice_label("Stranger", "Some Game")
    assert "Stranger" not in cfg.characters("Some Game")


def test_switching_games_keeps_each_cast_its_own(win, app, monkeypatch):
    cfg = win.cfg
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    win._use_game("Eden")
    names = ("Witch of Darkness", "Yuki", "Natasha", "Natasha, Gianna and Yuki")
    for n in names:
        win._show_and_speak(n, f"Hello from {n}.")
        app.processEvents()
    win._ui_refresh()
    win._use_game("The Nature of Magic")
    for _ in range(10):
        app.processEvents()
    win._sync_busy()
    win._refresh_ready()
    win._refresh_games_view()
    app.processEvents()
    assert set(cfg.characters("The Nature of Magic")) <= {NARRATOR}
    # A group speaker is read by the narrator and never becomes a character (d301f6f).
    assert set(names[:3]) <= set(cfg.characters("Eden"))
    assert names[3] not in cfg.characters("Eden")
