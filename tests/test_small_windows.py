"""The smaller windows (design row "Smaller windows"): countdown edge, toast, game setup."""
from PySide6.QtCore import QTimer


def test_timer_edge_follows_the_close_timer(app):
    from app.ui.components import TimerEdge
    t = QTimer(singleShot=True, interval=10000)
    e = TimerEdge(t)
    assert e.fraction() == 1.0                     # not running (e.g. hovered): full
    t.start()
    assert 0.9 < e.fraction() <= 1.0
    t.stop()


def test_toast_is_one_line_when_it_fits(win, app):
    win._toast("Voice saved for Mila")
    app.processEvents()
    lbl = win.toast.lbl
    assert lbl.minimumWidth() >= lbl.fontMetrics().horizontalAdvance("Voice saved for Mila")


def test_game_setup_is_in_cards(win, app):
    from PySide6.QtWidgets import QFrame
    win._open_setup()
    app.processEvents()
    cards = [f for f in win.setup_dlg.findChildren(QFrame) if f.objectName() == "setupCard"]
    assert len(cards) == 4
    win.setup_dlg.hide()
