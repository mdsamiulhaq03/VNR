"""Voice prep follows the story: whoever speaks in the next lines is made first."""
from app import voice_prep
from app.config import NARRATOR
from app.game_scripts.renpy_script import Matcher, parse
from app.voice_prep import Plan, Upcoming

SCRIPT = '''\
define m = Character("Mila")
define y = Character("Yuki")
define z = Character("Zed")
define q = Character("Quill")
label start:
    m "Line one."
    m "Line two."
    "Narration here."
    y "Yuki speaks."
    m "Mila again."
    z "Zed shows up late."
    q "And Quill after him."
'''


def _script():
    return parse({"script.rpy": SCRIPT})


def _tag(raw):
    return raw, ""


def test_upcoming_lists_who_speaks_how_soon_and_leaves_the_narrator_out():
    sc = _script()
    first = sc.lines[0].id
    up = voice_prep.upcoming(sc, first, _tag, True)
    assert list(up) == ["Mila", "Yuki", "Zed", "Quill"]          # in order of appearance
    assert up["Mila"].first_at == 0 and up["Yuki"].first_at == 2
    assert up["Mila"].count == 2 and NARRATOR not in up
    assert up["Zed"].tag == "z"


def test_upcoming_is_limited_to_the_window_and_unknown_position_is_empty():
    sc = _script()
    assert list(voice_prep.upcoming(sc, sc.lines[0].id, _tag, True, n=2)) == ["Mila"]
    assert voice_prep.upcoming(sc, "nope.rpy:1", _tag, True) == {}


def test_a_speaker_about_to_talk_comes_before_the_main_cast():
    found = [Plan("Mila", 100), Plan("Yuki", 50)]
    ahead = {"Zed": Upcoming("Zed", 1, 1)}               # a side character, speaks next
    jobs = voice_prep.order(found, ahead)
    assert [n for n, _ in jobs] == ["Zed", "Mila", "Yuki"]


def test_without_a_look_ahead_the_order_is_the_old_one():
    found = [Plan("Mila", 100), Plan("Yuki", 50)]
    jobs = voice_prep.order(found, {})
    assert [n for n, _ in jobs] == ["Mila", "Yuki"]


# ---- the window --------------------------------------------------------------------
def test_reading_restarts_prep_with_the_speaker_who_is_coming(win, monkeypatch):
    sc = _script()
    win._matcher, win._matcher_game = Matcher(sc), win.game
    win._vs_ok = True
    win.cfg.settings.prepare_ahead = True
    win.bank.enabled = lambda: True
    win.bank.cached = lambda design: ""              # no voice made yet
    started = []
    monkeypatch.setattr(win.prep, "start", lambda jobs, what="": started.append(
        [j[0] for j in jobs]))
    monkeypatch.setattr(win, "_meet_ahead", lambda name, tag: win.cfg.character(
        win.game, name) is not None)
    win._prep_found = (win.game, [Plan("Mila", 100)])
    win.cfg.character(win.game, "Mila")
    win.PREP_EVERY = 1
    win._prep_n = 0
    win._prep_upcoming(sc.lines[0].id)
    assert started, "prep was not restarted"
    names = started[-1]
    assert names[0] == "Mila" and "Yuki" in names       # Yuki speaks within the window
