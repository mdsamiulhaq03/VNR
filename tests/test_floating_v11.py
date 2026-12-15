"""Mini-player: secondary controls on hover (all in the menu); held-reading notes with
Resume on the mini-player and the bubble."""
from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QEnterEvent


def _mini(win):
    win._set_float_style("mini")
    return win.chat_head


def test_mini_player_hover_controls_and_menu(win):
    mp = _mini(win)
    try:
        mp.update_state(True, False, False, False)          # reading
        # the canvas mini player: every control in view while reading
        for n in ("pause", "replay", "stop", "skip", "face", "auto", "mute", "open"):
            assert not mp.buttons[n].isHidden(), n
        for n in mp.HOVER_ONLY:                              # (start reading: not now)
            assert mp.buttons[n].isHidden(), n
        mp.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        mp.leaveEvent(QEvent(QEvent.Leave))
        mp.update_state(False, False, False, False)         # stopped: Start stays shown
        assert not mp.buttons["toggle"].isHidden()
        actions = {a for _t, a in mp.menu_items() if a}
        assert {"toggle", "pause", "replay", "stop", "auto", "mute", "open"} <= actions
    finally:
        win._set_float_style("bubble")


def test_paused_away_note_and_resume(win, monkeypatch):
    monkeypatch.setattr(type(win.ocr), "running", property(lambda s: True))
    win._auto_paused = True
    win._update_chat_head()
    assert win.chat_head.pill.note.text().strip() == "Paused: the game isn't in front"
    assert not win.chat_head.pill.b_resume.isHidden()
    win._resume_held()
    assert win._away_override and not win._auto_paused
    assert win.chat_head.pill.note.isHidden()
    win._away_override = False


def test_skipping_note_on_the_mini_player(win, monkeypatch):
    mp = _mini(win)
    try:
        monkeypatch.setattr(type(win.ocr), "running", property(lambda s: True))
        win._set_skipping(True)
        assert mp.note.text().endswith("Skipping…") and not mp.note_row.isHidden()
        assert mp.text.isHidden()
        win._set_skipping(False)
        assert mp.note_row.isHidden() and not mp.text.isHidden()
    finally:
        win._set_float_style("bubble")
