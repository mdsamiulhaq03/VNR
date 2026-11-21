"""Status bar: OCR confidence, voice delay, requests waiting (only what applies)."""


def test_stats_show_what_applies(win, monkeypatch):
    win._last_ocr_score, win._last_latency = None, None
    monkeypatch.setattr(type(win.queue), "prefetching", property(lambda s: 0))
    win._update_stats_segment()
    assert win.st_stats.isHidden()                         # nothing to say yet
    win.cfg.game_info(win.game)["text_source"] = "auto"
    win._last_ocr_score, win._last_latency = 0.94, 1.02
    monkeypatch.setattr(type(win.queue), "prefetching", property(lambda s: 2))
    win._update_stats_segment()
    text = win.st_stats.text.text()
    assert "OCR 94%" in text and "1.0 s" in text and "2 waiting" in text
    assert not win.st_stats.isHidden()
    win._on_hook_live(True)                                # the hook: no OCR figure
    win._update_stats_segment()
    assert "OCR" not in win.st_stats.text.text()
    win._on_hook_live(False)


def test_ocr_reading_carries_its_confidence():
    from app.sources.ocr_source import Reading
    assert Reading().score is None
