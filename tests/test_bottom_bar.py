"""Bottom bar: who speaks, how far into the line, how loud."""
from app.config import NARRATOR


def test_bottom_bar_follows_the_line(win, monkeypatch):
    assert win.bar_name.isHidden()                       # nothing read yet
    rec = win.cfg.character(win.game, "Mila")
    win._show_line("Mila", "One. Two.", rec, win.cfg.design(win.game, "Mila"))
    assert not win.bar_name.isHidden() and win.bar_name.text() == "Mila"
    win._speaking_uid = 7
    monkeypatch.setattr(win.player, "current", lambda: ((7, 1, 2), 0.5))
    monkeypatch.setattr(win.player, "is_playing", lambda: True)
    win._update_now_playing()
    assert abs(win.bar_progress.value() - 0.75) < 1e-6
    win._show_line(NARRATOR, "Rain.", win.cfg.character(win.game, NARRATOR),
                   win.cfg.design(win.game, NARRATOR))
    assert win.bar_name.text() == "Narrator"
