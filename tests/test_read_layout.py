"""Read page layout: playback controls in the side panel, compact header."""
from PySide6.QtCore import Qt


def test_playback_lives_in_the_side_panel(win):
    assert win.inspector.isAncestorOf(win.cb_auto)
    assert win.inspector.isAncestorOf(win.speed_chips[1.25])
    assert not win.inspector.isAncestorOf(win.btn_ocr)


def test_speed_presets_and_custom(win):
    win.speed_chips[1.25].click()
    assert win.sl_speed.value() == 125
    assert win.speed_chips[1.25].isChecked() and not win.chip_custom.isChecked()
    assert win.chip_custom.text() == "Custom…"
    win.sl_speed.setValue(110)                     # from the Custom… slider
    assert win.chip_custom.isChecked() and win.chip_custom.text() == "1.10×"
    assert not any(c.isChecked() for c in win.speed_chips.values())
    win._open_speed_pop()
    assert win.speed_pop.isVisible()
    win.speed_pop.hide()
    win.speed_chips[1.0].click()


def test_header_icons_have_hotkey_tips(win):
    assert "Ctrl+I" in win.btn_inspector.toolTip()
    assert "Ctrl+Shift+S" in win.btn_setup.toolTip()
    assert win.cfg.settings.hotkeys.get("areas", "F6") in win.btn_areas.toolTip()


def test_subtitle_is_short_with_the_long_form_as_tooltip(win):
    from app.ui.dashboard import stats_chips
    win.lbl_stats.set_chips(stats_chips(39, 196, False, 1_700_000_000))
    assert win.lbl_stats.text() == "39 chars  ·  196 lines"
    assert win.lbl_stats.toolTip().startswith("39 characters, 196 lines read, last ")


def test_game_picker_shows_the_name_only(win):
    win._refresh_recent()
    i = win.cb_recent.findData(win.game)
    if i >= 0:
        assert win.cb_recent.itemText(i).endswith(win.game)
        assert "character" in win.cb_recent.itemData(i, Qt.ToolTipRole)
