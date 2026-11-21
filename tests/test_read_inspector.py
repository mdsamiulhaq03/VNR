"""Read page inspector: hook-first layout, one areas list, dimmed last frame."""
from PIL import Image


def test_hook_live_folds_the_areas_into_one_row(win):
    win.cfg.game_info(win.game)["text_source"] = "auto"
    win._on_hook_live(True)
    assert not win.hook_row.isHidden()
    assert win.sec_live.isHidden() and win.sec_areas.isHidden()
    win._toggle_hook_areas()                       # the user opens them anyway
    assert not win.sec_live.isHidden() and not win.sec_areas.isHidden()
    assert win.btn_hook_areas.text() == "Hide areas"
    win._toggle_hook_areas()
    win._on_hook_live(False)                       # OCR again: areas are back
    assert win.hook_row.isHidden() and not win.sec_areas.isHidden()


def test_ocr_only_game_keeps_the_areas(win):
    win.cfg.game_info(win.game)["text_source"] = "ocr"
    win._on_hook_live(True)
    assert win.hook_row.isHidden() and not win.sec_live.isHidden()
    win._on_hook_live(False)


def test_areas_are_one_list_and_setup_guide_hides_when_all_ready(win, monkeypatch):
    assert list(win._check_rows) == ["vs", "window", "text", "name"]
    win._vs_ok = False
    win._update_checklist()
    dot, _title, rule = win._check_rows["vs"]
    assert dot._color == "TEXT_3" and "offline" in rule.text()
    assert not win.btn_setup_guide.isHidden()
    win._vs_ok = True
    monkeypatch.setattr(win.cfg.settings, "target_window", {"title": "G", "exe": "g.exe"})
    from app.sources.capture import CaptureSpec
    win.ocr.spec = CaptureSpec("screen", [0, 0, 10, 10], name=[0, 0, 5, 5])
    win._update_checklist()
    assert win._check_rows["vs"][0]._color == "OK"
    assert win.btn_setup_guide.isHidden()


def test_preview_keeps_the_last_frame_dimmed_when_stopped(app):
    from app.ui.dashboard import AreaPreview
    p = AreaPreview()
    p.resize(220, 120)
    p.set_frame(Image.new("RGB", (200, 80), (250, 250, 250)), [])
    bright = p.pixmap().toImage().pixelColor(50, 30).lightness()
    p.set_idle(True)
    dim = p.pixmap().toImage().pixelColor(50, 30).lightness()
    assert dim < bright and "Start reading" in p.toolTip()
    p.set_idle(False)
    assert p.pixmap().toImage().pixelColor(50, 30).lightness() == bright


def test_stopped_window_marks_the_preview_idle(win):
    win._reading_look = None
    win._update_reading_state()
    assert win.preview.idle is (not win.ocr.running)
