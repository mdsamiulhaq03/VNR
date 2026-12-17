"""Acceptance checks for the whole window (the redesign's rules, every page):

- no horizontal scrollbar on any pane at 1000, 1280 and 1920 px, light and dark;
- every icon-only button has a tooltip and an accessible name (screen readers);
- buttons that delete / clear / remove things look destructive (red).

Pages are added to READY as their redesign phase lands; the checks then hold for them.
"""
import pytest
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea

from app.ui import theme

PAGES = ["read", "screenshot", "cast", "voices", "fixups", "history", "games", "achievements",
         "settings"]
# Screenshot is a tab of the Read page and Fix-ups a tab of Cast: reach each by its view.
VIEW = {"read": "read_body", "screenshot": "shots", "cast": "chars", "voices": "presets_view",
        "fixups": "fixups", "history": "history", "games": "games_view",
        "achievements": "achievements_view", "settings": "settings_view"}
# Pages whose redesign phase is done (the button rules hold on them). The window chrome
# (sidebar, status bar) is checked from phase 1 on.
READY: set[str] = set(PAGES)                  # every page has had its phase
# Pages still known to scroll sideways until their phase fixes them (must shrink to empty).
OVERFLOW_PENDING: set[str] = set()
WIDTHS = (1000, 1280, 1920)


def _pump(app, n=6):
    for _ in range(n):
        app.processEvents()


def _scrollbars(w) -> list[str]:
    page = w.stack.currentWidget()
    return [f"{type(a).__name__}:{a.objectName() or '-'}"
            for a in page.findChildren(QAbstractScrollArea)
            if a.isVisible() and a.horizontalScrollBar().isVisible()]


def _unlabelled(root) -> list[str]:
    out = []
    for b in root.findChildren(QAbstractButton):
        if b.text().strip() or not b.isVisibleTo(root):
            continue
        if not b.toolTip().strip() or not b.accessibleName().strip():
            out.append(f"{b.objectName() or type(b).__name__} tip={b.toolTip()!r} "
                       f"name={b.accessibleName()!r}")
    return out


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_no_horizontal_scrolling_on_any_page(win, app, mode):  # noqa: F811
    theme.set_mode(mode, animate=False)
    win.show()
    bad = []
    for width in WIDTHS:
        win.resize(width, 760)
        _pump(app)
        for name in PAGES:
            win.tabs.setCurrentWidget(getattr(win, VIEW[name]))
            _pump(app)
            sb = _scrollbars(win)
            if sb and name not in OVERFLOW_PENDING:
                bad.append(f"{mode} {width}px {name}: {', '.join(sb)}")
    theme.set_mode("dark", animate=False)
    assert bad == []


def test_window_chrome_buttons_are_labelled(win, app):  # noqa: F811
    win.show()
    win.resize(1000, 760)                    # narrow: the sidebar is icons only
    _pump(app)
    assert _unlabelled(win.sidebar) == []
    assert _unlabelled(win.statusBar()) == []


@pytest.mark.parametrize("name", PAGES)
def test_icon_buttons_have_tooltips_and_names(win, app, name):  # noqa: F811
    if name not in READY:
        pytest.skip(f"{name}: its redesign phase hasn't landed yet")
    win.show()
    win.resize(1280, 800)
    win.tabs.setCurrentWidget(getattr(win, VIEW[name]))
    _pump(app)
    assert _unlabelled(win.stack.currentWidget()) == []


def test_status_text_never_clips_mid_word(win, app):  # noqa: F811
    win.show()
    win.resize(1000, 760)
    _pump(app)
    long = "Voice 'Diane': trying again (whispery (1.2 s of breath in a 4.0 s take))"
    _pump(app)                                       # startup messages first
    win._status_msg(long)
    lbl = win.st_msg
    shown = super(type(lbl), lbl).text()           # what is painted
    assert lbl.text() == long                       # what it means
    if shown != long:
        assert shown.endswith("…")
        head = shown[:-1]
        assert long.startswith(head)
        assert long[len(head)] in " ,;:·-(" or long[len(head) - 1] in " ,;:·-("
        assert lbl.toolTip() == long


def test_hotkey_hints_hide_instead_of_clipping(win, app):  # noqa: F811
    win.show()
    win.resize(1920, 760)
    _pump(app)
    wide = win.st_keys.isVisible()
    win.resize(1000, 760)
    _pump(app)
    keys = win.st_keys
    assert wide
    assert (not keys.isVisible()) or keys.width() >= keys.sizeHint().width()


def test_reading_state_pill_and_dot(win, app):  # noqa: F811
    win._reading_look = None
    win._update_reading_state()
    assert win.st_state.text.text() == "Stopped" and not hasattr(win, "pill_reading")
    win._status_msg("Couldn't make a stable voice for Mila: HTTP 500")
    assert win._reading_state()[1] == "DANGER"
    win._clear_status()
    assert win._reading_state() == ("Stopped", "TEXT_3", False)


# ------------------------------------------------------------------ Read page
def test_read_start_button_is_the_one_primary_and_turns_red(win, app):  # noqa: F811
    from app.ui.shell import PageHeader
    win._update_ocr_button()
    assert PageHeader.kind_of(win.btn_ocr) == "primary"
    assert win.btn_ocr.text().startswith("Start reading")
    win.ocr._running = True
    try:
        win._update_ocr_button()
        assert win.btn_ocr.text().startswith("Stop") and win.btn_ocr.property("tone") == "danger"
    finally:
        win.ocr._running = False
        win._update_ocr_button()
    prim = [b for b in win.read_page.header.findChildren(type(win.btn_ocr))
            if PageHeader.kind_of(b) == "primary" and b.isVisibleTo(win.read_page)]
    assert prim == [win.btn_ocr]


def test_transcript_is_chat_order_filters_and_highlights(win, app):  # noqa: F811
    from app.config import NARRATOR
    t = win.transcript
    t.add("Mila", "First line.", "FEMALE")
    t.add(NARRATOR, "The rain stops.")
    t.add("Aida", "Second line.", "")
    rows = [t.item(i).data(0x0100) for i in range(t.count())]
    assert rows == [("Mila", "First line."), (NARRATOR, "The rain stops."), ("Aida", "Second line.")]
    t.set_filter(who="Mila")
    assert [t.item(i).isHidden() for i in range(t.count())] == [False, True, True]
    t.set_filter(query="rain")
    assert [t.item(i).isHidden() for i in range(t.count())] == [True, False, True]
    t.set_filter()
    win._speak("Aida", "Second line.")
    assert t.delegate.playing == ("Aida", "Second line.")
    win.queue.stop()


def test_transcript_now_speaking_and_gender(win, app):  # noqa: F811
    win.show()
    win.tabs.setCurrentWidget(win.read_body)
    win._toggle_transcript(True)                 # (a side panel, opened from the header)
    t = win.transcript
    t.resize(400, 200)
    for i in range(60):
        t.add("Mila" if i == 5 else "Aida", f"Line {i}.", "")
    t.to_latest()
    app.processEvents()
    t.set_playing("Mila", "Line 5.")            # scrolled out of view: the pill shows
    app.processEvents()
    assert t.now.isVisible()
    t.now.click()
    app.processEvents()
    assert t.currentItem().data(0x0100) == ("Mila", "Line 5.") and not t.now.isVisible()
    # Male / Female from a line's menu
    win.queue.stop()
    win._line_action("gender:male", "Mila", "Line 5.")
    assert win.cfg.character(win.game, "Mila")["gender"] == "male"
    assert t.gender_of("Mila") == "male"
    win._line_action("gender:female", "Mila", "Line 5.")
    assert win.cfg.character(win.game, "Mila")["gender"] == "female"
    win.queue.stop()
    t.set_playing("", "")


def test_reading_text_keeps_its_plain_value(win, app):  # noqa: F811
    win.lbl_text.setText("It is <quiet> & calm.")
    assert win.lbl_text.text() == "It is <quiet> & calm."
    assert win.lbl_text.maximumWidth() < 2000            # a reading measure, not the full card


# ------------------------------------------------------------- Screenshot page
def test_screenshot_split_view_and_recent_strip(win, app):  # noqa: F811
    import types
    from PIL import Image
    v = win.shots
    assert v.stack.currentIndex() == 0 and v.recent_empty.isVisibleTo(v)
    img = Image.new("RGB", (640, 360), (40, 40, 60))
    res = types.SimpleNamespace(boxes=[(20, 280, 40, 300)], name_box=None, method="auto-detected")
    v.show_result(img, res, "Mila", "Hello there.")
    assert v.stack.currentIndex() == 1
    assert v.ed_speaker.text() == "Mila" and v.ed_text.toPlainText() == "Hello there."
    said = []
    v.replay.connect(lambda who, text: said.append((who, text)))
    v.ed_text.setPlainText("Hello there, friend.")
    v._read_again()
    assert said == [("Mila", "Hello there, friend.")]          # the edited line is spoken
    v.show_start()
    assert len(v._recent) == 1 and not v.recent_empty.isVisibleTo(v)


def test_screenshot_fixup_opens_fixups_prefilled(win, app):  # noqa: F811
    n = win.fixups.table.rowCount()
    win._fixup_from_screenshot("Eldoria")
    assert win.tabs.currentWidget() is win.fixups
    assert win.fixups.table.rowCount() == n + 1
    assert win.fixups.table.item(n, 0).text() == "Eldoria"


# ------------------------------------------------------------------ Cast page
def test_cast_selects_a_character_on_load(win, app):  # noqa: F811
    win.cfg.character(win.game, "Mila")
    win._reload_characters()
    assert win.chars.md.current() is not None             # never an empty detail pane


def test_reassign_voices_asks_first(win, app, monkeypatch):  # noqa: F811
    from app.ui.window import voices as mw
    win.cfg.character(win.game, "Mila")
    before = dict(win.cfg.characters(win.game)["Mila"])
    asked = []
    monkeypatch.setattr(mw, "confirm_destructive", lambda *a, **k: asked.append(a) or False)
    win._reassign_all()
    assert asked and win.cfg.characters(win.game)["Mila"].get("preset") == before.get("preset")


def test_character_speed_scales_speech():
    from app.speech_queue import Line, _char_speed
    assert _char_speed(Line("G", "A", "x", {"speed": 1.2})) == 1.2
    assert _char_speed(Line("G", "A", "x", {})) == 1.0
    assert _char_speed(Line("G", "A", "x", {"speed": "bad"})) == 1.0


# ------------------------------------------------------- Voices page + picker
def test_voice_picker_keyboard_and_selection(win, app):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent
    from app.ui.voice_picker import VoicePicker
    rec = {"gender": "female", "preset": "f-celeste"}
    played = []
    dlg = VoicePicker(win, "Aida", rec, win.cfg.settings.presets, {}, win.chars.sources,
                      played.append)
    dlg.resize(900, 700)
    dlg.show()
    app.processEvents()
    assert not dlg.scroll.horizontalScrollBar().isVisible()      # never sideways
    assert dlg._sel is not None and dlg._sel.is_current          # starts on the current one
    assert not dlg.b_use.isEnabled()                              # it's already in use

    def key(k):
        dlg.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
        app.processEvents()
    dlg.setFocus()
    key(Qt.Key_Right)
    assert dlg._sel is dlg.tiles()[1] and dlg.b_use.isEnabled()
    key(Qt.Key_Space)
    assert played == [dlg.tiles()[1].pid]
    key(Qt.Key_Return)
    assert dlg.choice == "preset:" + dlg.tiles()[1].pid


def test_voice_status_badges_and_destructive_confirms(win, app, monkeypatch):  # noqa: F811
    from app.ui.window import voices as mw
    st = win._preset_status()
    assert set(st.values()) <= {"ready", "making", "failed", ""}
    asked = []
    monkeypatch.setattr(mw, "confirm_destructive", lambda *a, **k: asked.append(a) or False)
    n = len(win.cfg.settings.presets)
    pid = win.cfg.settings.presets[0]["id"]
    win._preset_delete(pid)
    win._preset_reset()
    assert len(asked) == 2 and len(win.cfg.settings.presets) == n   # nothing changed


# ---------------------------------------------------------------- Fix-ups page
def test_fixups_inline_add_switches_and_test_box(win, app, monkeypatch):  # noqa: F811
    from app.ui import fixups_view as fv
    v = win.fixups
    v.rb_game.setChecked(True)
    v.table.setRowCount(0)
    v._save()
    assert v.stack.currentWidget() is v.empty                    # the empty state
    v.ed_find.setText("Eldoria")
    v.ed_repl.setText("El-dor-ia")
    v._add_new()
    assert v.stack.currentWidget() is v.table and v.table.rowCount() == 1
    rules = win.cfg.game_fixups(win.game)
    assert rules[-1]["find"] == "Eldoria" and rules[-1]["whole_word"] is True
    v._switch(0, 3).setChecked(True)                              # Match case switch
    assert win.cfg.game_fixups(win.game)[-1]["case_sensitive"] is True
    v.ed_test.setText("Welcome to Eldoria")
    assert "El-dor-ia" in v.lbl_test.text()
    asked = []
    monkeypatch.setattr(fv, "confirm_destructive", lambda *a, **k: asked.append(a) or False)
    v._clear_all()
    assert asked and v.table.rowCount() == 1                      # asked; kept
    monkeypatch.setattr(fv, "confirm_destructive", lambda *a, **k: True)
    v._clear_all()
    assert v.table.rowCount() == 0 and win.cfg.game_fixups(win.game) == []


def test_fixups_game_words_are_removable_chips(win, app):  # noqa: F811
    v = win.fixups
    win.cfg.add_game_word(win.game, "Kharzovya")
    v._reload_words()
    chips = [v.words_flow.itemAt(i).widget() for i in range(v.words_flow.count())]
    hit = [c for c in chips if c.text().startswith("Kharzovya")]
    assert hit
    hit[0].click()
    assert "Kharzovya" not in [w for w, _ in win.cfg.word_entries(win.game)]


# ---------------------------------------------------------------- History page
def test_history_sessions_filter_play_all_and_clear(win, app, monkeypatch):  # noqa: F811
    from app.ui import history_view as hv
    h = win.history
    h._clear(confirmed=True)
    h.new_session()
    h.add("Mila", "One.", "FEMALE")
    h.add("Aida", "Two.")
    h.new_session()
    h.add("Mila", "Three.")
    from app.ui.dashboard import _HEADER
    heads = [h.list.item(i) for i in range(h.list.count()) if h.list.item(i).data(_HEADER)]
    assert len(heads) == 2 and h.count() == 3
    h.who.setCurrentIndex(h.who.findData("Mila"))
    assert [it.isHidden() for it in h.line_items()] == [False, True, False]
    said = []
    h.replay_requested.connect(lambda sp, t: said.append(t))
    h.play_all()                                   # the lines shown, one after another
    h.on_line_done()
    h.on_line_done()
    assert said == ["One.", "Three."]
    h.who.setCurrentIndex(0)
    asked = []
    monkeypatch.setattr(hv, "confirm_destructive", lambda *a, **k: asked.append(a) or False)
    h._clear()                                     # in the window: no question,
    assert not asked and h.count() == 0            # cleared at once, with Undo
    win.toast._acted()
    assert h.count() == 3
    h.notify = None                                # without a toast: asks first
    h._clear()
    assert asked and h.count() == 3


# ------------------------------------------------------------------ Games page
def test_milestones_show_earned_and_next():
    from app.playtime import milestone_states
    st = dict(milestone_states(1200, 2.0, 600, 4))
    assert st["100 lines"] and st["1,000 lines"] and st["5,000 lines"] is False
    assert "10,000 lines" not in st                      # only the next one is shown
    assert st["1 hour"] and st["10 hours"] is False
    assert st["500 lines with one character"] and st["3 days in a row"]


def test_games_character_click_opens_cast(win, app, tmp_path):  # noqa: F811
    g = win.game
    win.cfg.character(g, "Mila")["lines"] = 3
    win.tabs.setCurrentWidget(win.games_view)
    app.processEvents()
    v = win.games_view
    v.show_game(g)
    v.cast.view_seg.set_value("list", emit=True)
    chars = v.cast.table
    asked = []
    v.character_requested.connect(lambda game, n: asked.append(n))
    row = next(r for r in range(chars.rowCount()) if chars.item(r, 0).data(0x0100) == "Mila")
    chars.cellClicked.emit(row, 0)
    assert asked == ["Mila"]
    win.cfg.settings.games_cast_view = "grid"


def test_games_cast_photo_grid(win, app, tmp_path):  # noqa: F811
    from PIL import Image

    from app import portraits
    from app.ui import characters_view as cv
    g = win.game
    win.cfg.character(g, "Mila")["lines"] = 5
    win.cfg.character(g, "Bob")["lines"] = 0
    old_base = cv.PORTRAIT_BASE
    cv.PORTRAIT_BASE = tmp_path
    try:
        win.cfg.character(g, "Mila")["portrait"] = portraits.save(
            tmp_path, Image.new("RGB", (40, 60), (200, 50, 50)))
        win.cfg.settings.games_cast_view = "grid"
        win.games_view._cast_state.clear()
        win.tabs.setCurrentWidget(win.games_view)
        app.processEvents()
        v = win.games_view
        v.show_game(g)
        cast = v.cast
        assert cast.view() == "grid" and cast.table is None
        tiles = {t.name: t for t in cast.grid.cards}
        assert {"Mila", "Bob"} <= set(tiles)
        assert tiles["Mila"].has_image() and not tiles["Bob"].has_image()
        # a click opens Cast; ▶ plays the voice
        opened, played = [], []
        v.character_requested.connect(lambda game, n: opened.append(n))
        v.preview_requested.connect(lambda game, n: played.append((game, n)))
        tiles["Mila"].clicked.emit("Mila")
        tiles["Mila"].btn.click()
        assert opened == ["Mila"] and played == [(g, "Mila")]
        # Spoken only hides the silent ones; Name sorts alphabetically
        cast.spoken.click()
        assert "Bob" not in [t.name for t in cast.grid.cards]
        assert "of" in cast.title.text()
        cast.spoken.click()
        cast.sort_chips["name"].click()
        names = [t.name for t in cast.grid.cards]
        assert names == sorted(names, key=str.lower)
        # size and view are remembered
        cast.size_seg.set_value("l", emit=True)
        assert win.cfg.settings.games_cast_size == "l"
        cast.view_seg.set_value("list", emit=True)
        assert win.cfg.settings.games_cast_view == "list" and cast.table is not None
        assert not cast.size_seg.isVisibleTo(cast)
    finally:
        cv.PORTRAIT_BASE = old_base
        win.cfg.settings.games_cast_view = "grid"
        win.cfg.settings.games_cast_size = "m"


# --------------------------------------------------------------- Settings page
def test_appearance_prefs_apply_live(win, app):  # noqa: F811
    sv = win.settings_view
    try:
        sv._accent("#8B5CF6")
        assert theme.ACCENT == "#8B5CF6" and "#8B5CF6" in app.styleSheet()
        sv.cb_read_px.setCurrentIndex(sv.cb_read_px.findData(28))
        assert theme.FS_READ == 28 and win.cfg.settings.read_font_px == 28
        sv.seg_density.set_value("compact", emit=True)
        assert theme.DENSITY == "compact" and "padding: 4px 12px" in app.styleSheet()
    finally:
        sv._accent("")
        sv.cb_read_px.setCurrentIndex(sv.cb_read_px.findData(21))
        sv.seg_density.set_value("comfortable", emit=True)
    assert theme.ACCENT == theme._DEFAULT[theme.MODE]["ACCENT"] and theme.FS_READ == 21


def test_hotkey_conflicts_are_flagged(win, app):  # noqa: F811
    from PySide6.QtGui import QKeySequence
    sv = win.settings_view
    old = sv.hk_edits["replay"].keySequence()
    try:
        sv.hk_edits["replay"].setKeySequence(QKeySequence("F9"))     # same as start / stop
        warn = sv._check_hotkeys()
        assert warn["replay"] and warn["toggle"]
        assert sv.hk_edits["replay"].property("invalid") is True
    finally:
        sv.hk_edits["replay"].setKeySequence(old)
        sv._save_hotkeys()
    sv.set_hotkey_problems([])          # (a running VN Reader may hold the real keys)
    assert not any(sv._check_hotkeys().values())


def test_logs_level_filter(win, app):  # noqa: F811
    from app import applog
    v = win.settings_view.logs
    applog.log("voice", "an ordinary line")
    applog.error("speech", "a broken thing")
    v.cb_level.setCurrentIndex(v.cb_level.findData("error"))
    text = v.view.toPlainText()
    assert "a broken thing" in text and "an ordinary line" not in text
    v.cb_level.setCurrentIndex(0)
