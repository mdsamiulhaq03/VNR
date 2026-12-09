"""Group speakers ("Everybody", "Both", "Mia & Leo"): read in the narrator's voice,
shown under their own name, and never counted as a character."""
import tempfile
from pathlib import Path

import pytest

from app import voice_prep
from app.config import NARRATOR, Config
from app.game_scripts.renpy_script import parse
from app.text_clean import is_group_speaker


@pytest.mark.parametrize("name", [
    "Everybody", "everyone!", "All", "Both", "The others", "Everyone else", "All three",
    "Both of them", "Mia & Leo", "Mia and Leo", "Mia, Leo and Ken", "Mia/Leo",
    "Mia + Leo", "Everyone (shouting)"])
def test_groups(name):
    assert is_group_speaker(name)


@pytest.mark.parametrize("name", [
    "", "???", "Alexandra", "Allison", "Bothwell", "Dr. Askarova", "Zalton (thinking)",
    "Bro #1", "You", "Seo-yeon", "Mr. X", "Xander", NARRATOR])
def test_not_groups(name):
    assert not is_group_speaker(name)


def _cfg():
    return Config(Path(tempfile.mkdtemp()) / "s.json")


def test_counted_as_the_narrator_and_never_a_character():
    cfg = _cfg()
    cfg.count_line("G", "Everybody")
    cfg.count_line("G", "Mia & Leo")
    cfg.count_line("G", "Mia")
    chars = cfg.characters("G")
    assert "Everybody" not in chars and "Mia & Leo" not in chars
    assert chars[NARRATOR]["lines"] == 2 and chars["Mia"]["lines"] == 1
    assert set(cfg.met_characters("G")) == {NARRATOR, "Mia"}
    assert cfg.design("G", "Everybody") == cfg.design("G", NARRATOR)


def test_old_group_records_fold_into_the_narrator():
    cfg = _cfg()
    cfg.character("G", NARRATOR)["lines"] = 3
    chars = cfg.characters("G")
    chars["Everybody"] = {"lines": 4, "preset": "x"}
    chars["Both"] = {"lines": 1, "preset": "x", "unmet": True}     # never heard: no lines
    chars["Mia & Leo"] = {"lines": 2, "preset": "x", "portrait": "p.png"}   # set up by hand
    assert "Everybody" not in cfg.met_characters("G")
    assert cfg.absorb_groups("G") == 2
    assert set(chars) == {NARRATOR, "Mia & Leo"}
    assert chars[NARRATOR]["lines"] == 7
    assert not cfg.is_group("G", "Mia & Leo")                     # the user's own character


def test_marked_as_one_character():
    cfg = _cfg()
    assert cfg.is_group("G", "Tom and Jerry")
    cfg.set_not_group("G", "Tom and Jerry")
    assert not cfg.is_group("G", "Tom and Jerry")
    cfg.count_line("G", "Tom and Jerry")
    assert cfg.characters("G")["Tom and Jerry"]["lines"] == 1
    cfg.set_not_group("G", "Tom and Jerry", False)
    assert cfg.absorb_groups("G") == 1


def test_script_plan_gives_group_lines_to_the_narrator():
    rows = ['define m = Character("Mia")', 'define e = Character("Everyone")',
            'define ml = Character("Mia & Leo")', 'label start:']
    rows += ['    m "Hello there."'] * 20
    rows += ['    e "Hooray!"'] * 15
    rows += ['    ml "Together now!"'] * 10
    script = parse({"script.rpy": "\n".join(rows) + "\n"})
    texts, _ids = voice_prep.lines_by_speaker(script, lambda n: (n, ""), read_narrator=False)
    assert set(texts) == {"Mia", NARRATOR} and len(texts[NARRATOR]) == 25
    found = voice_prep.plan(script, lambda n: (n, ""), read_narrator=False)
    assert [p.name for p in found] == [NARRATOR, "Mia"]
    own, _ids = voice_prep.lines_by_speaker(script, lambda n: (n, ""), False,
                                            is_group=lambda n: n == "Everyone")  # game's rule
    assert len(own[NARRATOR]) == 15 and len(own["Mia & Leo"]) == 10


def test_group_line_on_stage(win, monkeypatch):
    spoken = []
    monkeypatch.setattr(win, "_speak", lambda *a, **k: spoken.append((a, k)))
    monkeypatch.setattr(win, "_preview", lambda n: None)
    monkeypatch.setattr(win.skip, "arrive", lambda held: "speak")
    win.cfg.settings.new_character_popup = True
    win.cfg.settings.read_narrator = False          # a group's line is still dialogue
    win._show_and_speak("Everybody", "Cheers!")
    g = win.game
    assert "Everybody" not in win.cfg.characters(g)
    assert win.cfg.characters(g)[NARRATOR]["lines"] == 1
    assert spoken and spoken[0][0][0] == NARRATOR and spoken[0][1]["shown"] == "Everybody"
    assert win.lbl_speaker.text() == "Everybody"
    assert win.history.list.count() >= 1
    pop = getattr(win, "_new_char_popup", None)
    assert pop is None or not pop.isVisible()
    assert win._speaker_tag("Everyone (shouting)")[0] == "Everyone"   # no fuzzy match
