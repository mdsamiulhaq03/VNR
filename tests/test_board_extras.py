"""The board features that needed something behind them: mood sureness, a new take of a
line, a voice's own volume, Undo on the Voices page, Cast a character, Up next's
questions, the daily goal and the region picker's live check."""
from PySide6.QtCore import QPoint, Qt

from app import emotion, voices
from app.speech_queue import Line, SpeechQueue, _voice_volume


# ---- mood: how sure, and from what
def test_mood_says_how_sure_it_is_and_why():
    d = emotion.parse("*smiles* Hi there.")
    assert d.mood == "happy" and d.sure == 95 and "smiles" in d.why
    assert emotion.parse("Hello~").sure == 60
    assert emotion.parse("x", hint="!sad").sure == 100
    plain = emotion.parse("Just a line.")
    assert plain.mood == "" and plain.sure == 0


def test_mood_chip_shows_the_percent(win):
    win._show_and_speak("Mila", "*smiles* Hello there.")
    assert "95%" in win.mood_btn.text()
    assert "stage direction" in win.mood_btn.toolTip()


# ---- a new take of the line
class _Eng:
    name = "vs"

    def available(self):
        return True


def test_a_retake_gives_the_clone_a_new_seed_and_keeps_the_voice():
    q = SpeechQueue.__new__(SpeechQueue)
    q.primary = _Eng()
    q.retakes = {}
    said = []
    q.say = said.append
    q.last = None
    assert q.retake() == 0                       # nothing spoken yet
    q.last = Line("G", "Mila", "Hello.")
    plan = [(q.primary, "profile-1", {"language": "en"}),
            (q.primary, "default", {"seed": 42})]
    assert q._with_take(q.last, plan) == plan    # take 1: as it was
    assert q.retake() == 1 and said == [q.last]
    taken = q._with_take(q.last, plan)
    assert taken[0][2]["seed"] != taken[1][2]["seed"] == 42   # the design's seed stays
    assert q.retake() == 2
    assert q._with_take(q.last, plan)[0][2]["seed"] != taken[0][2]["seed"]


# ---- a voice's own volume
def test_a_voice_has_its_own_volume():
    p = {"id": "x", "name": "Mira", "gender": "female", "volume": 1.3}
    d = voices.effective({"preset": "x"}, {"x": p})
    assert d.get("volume") == 1.3
    assert _voice_volume(Line("G", "A", "t", design=d)) == 1.3
    assert _voice_volume(Line("G", "A", "t")) == 1.0


def test_studio_volume_slider_saves_on_the_voice(win):
    win._go("voices") if hasattr(win, "_go") else None
    pv = win.presets_view
    pid = next(iter(pv._presets))
    pv.md.select(pid)
    card = pv.cards[pid]
    card.sl_vvol.setValue(card.sl_vvol.maximum())
    p = win._find_preset(pid)
    assert float(p.get("volume") or 1) > 1.0


# ---- Undo on the Voices page
def test_undo_puts_the_last_voice_change_back(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda design: None)
    pv = win.presets_view
    pid = next(iter(pv._presets))
    p = win._find_preset(pid)
    before = p.get("speed")
    win._preset_changed(pid, {"speed": 1.2})
    assert pv.b_undo.isVisibleTo(pv.b_undo.parentWidget()) or not pv.lbl_last.isHidden()
    assert "speed 1.2×" in pv.lbl_last.text()
    win._preset_undo()
    assert p.get("speed") == before
    assert pv.lbl_last.isHidden()


# ---- Cast a character
def test_cast_a_character_ranks_voices_for_the_picked_one(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda design: None)
    win.cfg.character(win.game, "Lora")["gender"] = "female"
    win._reload_characters()
    pv = win.presets_view
    pv._cast_dirty = True
    pv._apply_cast()
    pv.set_mode("cast")
    panel = pv.cast_panel
    assert pv.mode_stack.currentWidget() is panel and panel.list.count() >= 1
    names = [panel.list.item(i).data(Qt.UserRole) for i in range(panel.list.count())]
    panel.pick("Lora")
    rows = [panel.rows.itemAt(i).widget() for i in range(panel.rows.count())]
    assert rows and "Lora" in names
    got = []
    pv.assign.connect(lambda pid, n: got.append((pid, n)))
    from PySide6.QtWidgets import QPushButton
    use = [b for b in rows[0].findChildren(QPushButton) if b.text().startswith("Use for")]
    if use:
        use[0].click()
        assert got and got[0][1] == "Lora"
    pv.set_mode("library")
    assert pv.mode_stack.currentWidget() is pv.md


# ---- Up next: "It's X / Someone else", "Name it"
def test_a_new_name_close_to_a_cast_name_is_asked(win):
    win.cfg.character(win.game, "Lora")
    win.cfg.character(win.game, "Young Lora")["unmet"] = True
    assert win._similar_speaker("Young Lora") == "Lora"
    assert win._similar_speaker("Lora") == ""            # met: never asked
    win._up_next_answer("same", {"kind": "same", "who": "Lora"}, "Young Lora", False)
    assert win._similar_speaker("Young Lora") == ""      # "Someone else": not asked again


def test_its_x_merges_the_new_name_into_the_character(win):
    win.cfg.character(win.game, "Lora")["lines"] = 3
    win.cfg.character(win.game, "Lora?")["unmet"] = True
    win._up_next_answer("same", {"kind": "same", "who": "Lora"}, "Lora?", True)
    chars = win.cfg.characters(win.game)
    assert "Lora?" not in chars and "lora?" in win.cfg.alias_map(win.game)


def test_up_next_rows_show_the_question(win):
    c = win.console
    asked = []
    c.on_ask = lambda *a: asked.append(a)
    c.set_up_next([{"name": "mc", "text": "Hi.", "state": "ask",
                    "ask": {"kind": "name", "tag": "mc"}},
                   {"name": "Lora?", "text": "Wait…", "state": "queued",
                    "ask": {"kind": "same", "who": "Lora"}}], lambda n: "")
    a0, a1 = c.up_asks[0], c.up_asks[1]
    assert not a0.isHidden() and a0.b_yes.text() == "Name it"
    assert not a1.isHidden() and a1.b_yes.text() == "It's Lora" and not a1.b_no.isHidden()
    a1.b_no.click()
    assert asked[-1][:2] == ("same", {"kind": "same", "who": "Lora"}) and asked[-1][3] is False


def test_name_it_teaches_the_script_the_name(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Alex", True))
    win.cfg.settings.games.setdefault(win.game, {})
    win._up_next_answer("name", {"kind": "name", "tag": "mc"}, "mc", True)
    assert win._learned.names["mc"] == "Alex"
    assert win.cfg.settings.games[win.game]["script_learned"]["names"]["mc"] == "Alex"


# ---- daily goal
def test_daily_goal_card_and_its_minutes(win):
    from PySide6.QtWidgets import QLabel
    gv = win.games_view
    gv.refresh()
    texts = [w.text() for w in gv.findChildren(QLabel)]
    assert "Daily goal" in texts
    gv._set_goal(30)
    assert win.cfg.settings.daily_goal_min == 30
    texts = " ".join(w.text() for w in gv.findChildren(QLabel))
    assert "of 30 m today" in texts


# ---- the region picker's live check
def test_region_picker_reads_the_box_while_you_hold_it(app, qtbot=None):
    from PIL import Image
    from app.ui.region_picker import RegionPicker
    seen = []

    def reader(img):
        seen.append(img.size)
        return "Hello there."
    rp = RegionPicker("hint", reader=reader)
    rp._shot = (Image.new("RGB", (4000, 3000)), -2000, -1500)   # (no real screenshot)
    rp._start, rp._end = QPoint(100, 100), QPoint(400, 160)
    rp._run_check()
    import time
    for _ in range(100):
        app.processEvents()
        if rp._check_text is not None:
            break
        time.sleep(0.01)
    assert rp._check_text == "Hello there." and seen
    rp.grab()                                     # paints the result card
    rp._restart()
    assert rp._check_text is None
    rp.close()
