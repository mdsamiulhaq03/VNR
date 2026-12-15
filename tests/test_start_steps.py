"""Before the first line, the card shows the three steps, ticked off from the app."""
from app.sources.capture import CaptureSpec


def test_steps_tick_off_and_make_way_for_the_first_line(win, monkeypatch):
    win._last_shown = None
    win.cfg.settings.target_window = None
    win.ocr.spec = CaptureSpec("screen", None)
    win._update_start_steps()
    st = win.start_steps
    assert not st.isHidden() and win.lbl_text.isHidden()
    marks = [m.text() for m, _t, _b in st.rows]
    assert marks == ["1", "2", "3"]
    win.cfg.settings.target_window = {"title": "Eden", "exe": "Eden.exe"}
    win.ocr.spec = CaptureSpec("screen", [0, 0, 10, 10])
    win._update_start_steps()
    # done steps show a Lucide check (a picture), the open one its number
    assert [m.text() for m, _t, _b in st.rows] == ["", "", "3"]
    assert all(not m.pixmap().isNull() for m, _t, _b in st.rows[:2])
    # the header's "Start reading" is the page's one primary: no second button here
    assert st.rows[2][2].isHidden() and "Start reading" in st.rows[2][1].text()
    win._show_line("Mila", "Hi.", win.cfg.character(win.game, "Mila"),
                   win.cfg.design(win.game, "Mila"))
    assert st.isHidden() and not win.lbl_text.isHidden()
    win.cfg.settings.target_window = None


def test_hook_counts_as_the_areas_step(win):
    win._last_shown = None
    win.ocr.spec = CaptureSpec("screen", None)
    win.cfg.game_info(win.game)["text_source"] = "auto"
    win._on_hook_live(True)
    assert win.start_steps.rows[1][0].text() == "" and         not win.start_steps.rows[1][0].pixmap().isNull()
    assert "hook" in win.start_steps.rows[1][1].text()
    win._on_hook_live(False)
