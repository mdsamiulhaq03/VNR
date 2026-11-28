"""Quality options say how long the voice takes to start."""


def test_quality_options_show_their_speed(win):
    from app.ui.settings_view import QUALITY
    texts = dict(QUALITY)
    assert texts["fast"].startswith("Instant") and "~1 s per sentence" in texts["fast"]
    assert "~1.5 s per sentence" in texts["balanced"]
    assert "~3 s per sentence" in texts["best"]
    cb = win.settings_view.cb_quality
    assert [cb.itemText(i) for i in range(cb.count())] == [t for _k, t in QUALITY]
