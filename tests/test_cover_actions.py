"""Games library poster cards: the action on the card itself."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def _show_games(win, app, game, **info):
    win.cfg.game_info(game).update(**info)
    win.cfg.settings.games[game]["lines"] = 3
    win.tabs.setCurrentWidget(win.games_view)
    win.games_view.back()
    win.games_view.refresh()
    app.processEvents()
    card = win.games_view._cards[game]
    card.resize(180, card.heightForWidth(180))
    card.grab()
    return card


def test_missing_folder_card_points_to_the_new_version(win, app, tmp_path, monkeypatch):
    gone = tmp_path / "Game-0.5"                     # deleted by the player: normal
    card = _show_games(win, app, win.game, path=str(gone), exe="Game-0.5.exe")
    assert card.kind == "locate" and card.warn and "Folder missing" in card.meta
    asked = []
    monkeypatch.setattr(win, "_game_folder_dialog", lambda g: asked.append(g))
    win.games_view.folder_requested.disconnect()
    win.games_view.folder_requested.connect(win._game_folder_dialog)
    QTest.mouseClick(card, Qt.LeftButton, pos=card._button().center().toPoint())
    assert asked == [win.game]


def test_present_folder_card_plays(win, app, tmp_path):
    card = _show_games(win, app, win.game, path=str(tmp_path), exe="")
    assert card.kind in ("play", "resume") and not card.warn


def test_button_and_double_click_play_click_opens_the_page(win, app, tmp_path):
    card = _show_games(win, app, win.game, path=str(tmp_path), exe="")
    gv = win.games_view
    went = []
    gv.play_requested.disconnect()
    gv.play_requested.connect(went.append)
    QTest.mouseClick(card, Qt.LeftButton, pos=card._button().center().toPoint())
    assert went == [win.game]
    QTest.mouseDClick(card, Qt.LeftButton, pos=card.rect().topLeft() + card.rect().center() / 2)
    assert went == [win.game, win.game]
    gv.back()
    QTest.mouseClick(card, Qt.LeftButton, pos=card.rect().topLeft() + card.rect().center() / 2)
    assert gv.showing_profile() and gv.current == win.game
    gv.back()
    assert not gv.showing_profile()
