"""With the game hook, the script's next line is made while this one plays."""
from app.config import NARRATOR
from app.game_scripts.renpy_script import Matcher, parse
from tests.test_game_scripts import SCRIPT
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def test_next_line_follows_the_script():
    sc = parse({"script.rpy": SCRIPT})
    ids = [ln.id for ln in sc.lines]
    nxt = sc.next_line(ids[3])                       # Aida "Yes." -> Mila "Yes."
    assert nxt.text == "Yes." and sc.speaker(nxt.tag) == "Mila"
    assert sc.next_line(ids[-1]) is None
    assert sc.next_line("other.rpy:1") is None


def test_hook_line_prefetches_the_next_known_speaker(win, monkeypatch):
    sc = parse({"script.rpy": SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(
                            (line.speaker, line.text, background or kw.get("tier") == "bg")))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.character(win.game, "Mila")
    win.cfg.settings.read_names = False
    ids = [ln.id for ln in sc.lines]
    win.ocr._running = True
    try:
        win._on_hook_line("Aida", "Yes.", "game/" + ids[3], {"how": "screen"})
        assert ("Mila", "Yes.", True) in calls       # next line, in the background
        calls.clear()
        # Next line has a [variable] never seen -> no guess for it. Unknown speaker ->
        # no new character. (Lines after those may still be guessed.)
        win._on_hook_line("Mila", "x", "game/" + ids[0], {"how": "screen"})
        assert all("[" not in t and "policy" not in t for _, t, _ in calls)
        assert all(sp != "MC" for sp, _, _ in calls)
        assert "MC" not in win.cfg.characters(win.game)
        assert not win._learned.vars                 # "x" isn't that line: nothing learned
    finally:
        win.ocr._running = False
        win._matcher = None


def test_narration_skipped_when_narrator_is_off(win, monkeypatch):
    sc = parse({"script.rpy": 'label a:\n    m "Hi."\n    "The door opens."\n'
                              'define m = Character("Mila")\n'})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(line))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.settings.read_narrator = False
    win.cfg.character(win.game, NARRATOR)
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "Hi.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert calls == []
    finally:
        win.ocr._running = False
        win._matcher = None
        win.cfg.settings.read_narrator = True


# ---- characters whose name is a variable (often the hero) ----
HERO = '''\
define mc = Character("[player]")
define b = Character("Bishop Mara")
label start:
    b "Welcome, traveller."
    mc "Thank you."
    b "Rest here, [player]."
    mc "I will."
'''


def test_learned_names_and_variables():
    from app.game_scripts.renpy_script import Learned
    sc = parse({"s.rpy": HERO})
    ids = [ln.id for ln in sc.lines]
    lr = Learned()
    assert lr.speaker(sc, "mc") == ""                        # not known from the script
    assert lr.fill("Rest here, [player].") is None
    assert lr.learn(sc, ids[1], "Orion", "Thank you.")
    assert lr.speaker(sc, "mc") == "Orion"
    assert lr.learn(sc, ids[2], "Bishop Mara", "Rest here, Orion.")
    assert lr.fill("Rest here, [player].") == "Rest here, Orion."
    assert not lr.learn(sc, ids[1], "Orion", "Thank you.")   # nothing new
    # Round trip through the settings record.
    again = Learned(lr.to_dict())
    assert again.speaker(sc, "mc") == "Orion" and again.vars == lr.vars


def test_learned_tag_with_two_names_is_not_trusted():
    from app.game_scripts.renpy_script import Learned
    sc = parse({"s.rpy": HERO})
    ids = [ln.id for ln in sc.lines]
    lr = Learned()
    lr.learn(sc, ids[1], "Orion", "Thank you.")
    lr.learn(sc, ids[3], "Guard", "I will.")                 # same tag, another person
    assert lr.speaker(sc, "mc") == ""
    lr.learn(sc, ids[1], "Orion", "Thank you.")              # stays untrusted
    assert lr.speaker(sc, "mc") == ""
    assert Learned(lr.to_dict()).speaker(sc, "mc") == ""
    assert not lr.learn(sc, "other.rpy:9", "X", "y")         # unknown line id


def test_hero_with_a_variable_name_is_prepared_ahead(win, monkeypatch):
    """The bug behind half the 'made now' lines: the next line of a character whose
    name is a variable was never prepared."""
    sc = parse({"s.rpy": HERO})
    ids = [ln.id for ln in sc.lines]
    win._matcher, win._matcher_game = Matcher(sc), win.game
    win._learned = __import__("app.game_scripts.renpy_script", fromlist=["Learned"]).Learned()
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append((line.speaker, line.text)))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.settings.read_names = False
    win.ocr._running = True
    try:
        win._on_hook_line("Bishop Mara", "Welcome, traveller.", "game/" + ids[0], {})
        assert calls == []                       # the hero's name isn't known yet
        win._on_hook_line("Orion", "Thank you.", "game/" + ids[1], {})
        calls.clear()
        win._on_hook_line("Bishop Mara", "Rest here, Orion.", "game/" + ids[2], {})
        assert ("Orion", "I will.") in calls     # now prepared ahead
        rec = win.cfg.game_info(win.game).get("script_learned")
        assert rec["names"]["mc"] == "Orion" and rec["vars"]["[player]"] == "Orion"
        calls.clear()
        win._on_hook_line("Orion", "Thank you.", "game/" + ids[1], {})
        assert ("Bishop Mara", "Rest here, Orion.") in calls   # [variable] filled
    finally:
        win.ocr._running = False
        win._matcher = None
        win.cfg.settings.games.get(win.game, {}).pop("script_learned", None)
