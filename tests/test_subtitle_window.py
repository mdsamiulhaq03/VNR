"""Floating subtitles: on / off (hotkey), the line with its highlight, position and
background opacity remembered; the new hotkey reaches old settings once."""
import json

from app.config import Config, DEFAULT_HOTKEYS


def test_toggle_shows_the_current_line(win):
    assert not win.subtitles.isVisible()
    win._toggle_subtitles()
    try:
        assert win.cfg.settings.show_subtitles and win.subtitles.isVisible()
        assert win.settings_view.cb_subtitles.isChecked()
        rec = win.cfg.character(win.game, "Mila")
        win._show_line("Mila", "Hello there.", rec, win.cfg.design(win.game, "Mila"))
        assert "Mila" in win.subtitles.lbl_name.text()
        assert "Hello there." in win.subtitles.lbl_text.text()
        win._subtitle_line("<b>Hello</b> there.")            # the sentence highlight
        assert "<b>Hello</b>" in win.subtitles.lbl_text.text()
    finally:
        win._toggle_subtitles()
    assert not win.subtitles.isVisible()


def test_position_and_opacity_are_saved(win):
    win.subtitles.moved.emit([120, 340])
    assert win.cfg.settings.subtitle_pos == [120, 340]
    win.settings_view.sl_sub_opacity.setValue(40)
    assert abs(win.cfg.settings.subtitle_opacity - 0.4) < 1e-9
    assert abs(win.subtitles.opacity - 0.4) < 1e-9


def test_subtitle_hotkey_is_registered_and_added_to_old_settings(tmp_path):
    assert DEFAULT_HOTKEYS["subtitles"] == "Ctrl+Shift+T"
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"hotkeys": {"toggle": "F2", "replay": "F10"}}), "utf-8")
    hk = Config(p).settings.hotkeys
    assert hk["subtitles"] == "Ctrl+Shift+T" and hk["toggle"] == "F2"   # theirs kept
