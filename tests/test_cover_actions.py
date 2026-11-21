"""Games library cover cards: actions on the card itself."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def _show_games(win, app, game, **info):
    win.cfg.game_info(game).update(**info)
    win.cfg.settings.games[game]["lines"] = 3
    win.tabs.setCurrentWidget(win.games_view)
    win.games_view.refresh()
    app.processEvents()
    row = win.games_view._rows[game]
    row.resize(320, row.H)
    row.grab()                                       # paints: the badge rects are known
    return row


def test_missing_folder_badge_points_to_the_new_version(win, app, tmp_path, monkeypatch):
    gone = tmp_path / "Game-0.5"                     # deleted by the player: normal
    row = _show_games(win, app, win.game, path=str(gone), exe="Game-0.5.exe")
    assert row.MISSING in row.badges and row._missing_rect is not None
    asked = []
    monkeypatch.setattr(win, "_game_folder_dialog", lambda g: asked.append(g))
    win.games_view.folder_requested.disconnect()
    win.games_view.folder_requested.connect(win._game_folder_dialog)
    QTest.mouseClick(row, Qt.LeftButton, pos=row._missing_rect.center().toPoint())
    assert asked == [win.game]


def test_present_folder_has_no_button(win, app, tmp_path):
    row = _show_games(win, app, win.game, path=str(tmp_path), exe="")
    assert row.MISSING not in row.badges and row._missing_rect is None


def test_double_click_and_hover_continue(win, app, tmp_path, monkeypatch):
    row = _show_games(win, app, win.game, path=str(tmp_path), exe="")
    went = []
    win.games_view.continue_requested.disconnect()
    win.games_view.continue_requested.connect(went.append)
    QTest.mouseDClick(row, Qt.LeftButton, pos=row.rect().center())
    assert went == [win.game]
    row.hover = True
    row.grab()
    assert row._continue_rect is not None
    QTest.mouseClick(row, Qt.LeftButton, pos=row._continue_rect.center().toPoint())
    assert went == [win.game, win.game]


def test_bright_art_gets_a_darker_scrim(app, tmp_path):
    from PySide6.QtGui import QColor, QPixmap
    from app.ui.games_view import _CoverRow
    paths = {}
    for name, colour in (("white", "#f4f4f4"), ("dark", "#202020")):
        pm = QPixmap(320, 180)
        pm.fill(QColor(colour))
        paths[name] = str(tmp_path / f"{name}.png")
        pm.save(paths[name])
    light = _CoverRow("A", "sub", False, [], paths["white"])
    dark = _CoverRow("B", "sub", False, [], paths["dark"])
    assert light.light_art and not dark.light_art
    for r in (light, dark):
        r.resize(320, r.H)
    # Behind the status line, the bright card is now dark enough for light text (AA).
    px = light.grab().toImage().pixelColor(200, light.H - 18)
    lum = 0.2126 * px.redF() + 0.7152 * px.greenF() + 0.0722 * px.blueF()
    assert lum < 0.18
