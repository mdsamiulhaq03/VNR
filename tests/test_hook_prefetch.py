"""With the game hook, the script's next line is made while this one plays."""
from app.config import NARRATOR
from app.game_scripts.renpy_script import Matcher, parse
from tests.test_game_scripts import SCRIPT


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


# ---- games shipped compiled: ids end in .rpyc, and the hook sends the next lines ----
def test_script_id_matches_the_hooks_ids():
    from app.game_scripts.renpy_script import script_id
    assert script_id("game/script.rpy:5") == "script.rpy:5"
    assert script_id("script.rpyc:5") == "script.rpy:5"            # .rpy text in an .rpa
    assert script_id("game/a/b.rpyc:7") == "a/b.rpy:7"
    assert script_id("") == ""
    sc = parse({"script.rpy": SCRIPT})
    assert sc.next_line(script_id("script.rpyc:%d" % sc.lines[3].line)).text == "Yes."


def _hooked(win, monkeypatch):
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(
                            (line.speaker, line.text)))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.settings.read_names = False
    win.ocr._running = True
    return calls


def test_rpyc_hook_id_still_finds_the_next_line(win, monkeypatch):
    sc = parse({"script.rpy": SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = _hooked(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    try:
        win._on_hook_line("Aida", "Yes.", "script.rpyc:%d" % sc.lines[3].line,
                          {"how": "screen"})
        assert ("Mila", "Yes.") in calls
    finally:
        win.ocr._running = False
        win._matcher = None


def test_the_games_own_next_lines_are_made_ahead(win, monkeypatch):
    """No readable script (compiled only): the hook's list of next lines is used."""
    win._matcher = None
    win.cfg.settings.prepare_ahead = False
    calls = _hooked(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    nxt = [{"who": "Mila", "what": "Over here.", "id": "s.rpyc:2"},
           {"who": "Mila", "what": "Later.", "id": "s.rpyc:3"}]
    try:
        win._on_hook_line("Aida", "Hello.", "s.rpyc:1", {"how": "screen", "next": nxt})
        assert calls == [("Mila", "Over here.")]                    # one line without quiet time
        assert [u["text"] for u in win.up_next] == ["Over here."]
    finally:
        win.ocr._running = False


def test_the_games_list_wins_and_odd_names_are_skipped(win, monkeypatch):
    sc = parse({"script.rpy": SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    win.cfg.settings.prepare_ahead = True
    calls = _hooked(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, NARRATOR)
    nxt = [{"who": "Mila", "what": "From the game.", "id": "x:2"},
           {"who": "def foo(x):", "what": "Odd name.", "id": "x:3"},
           {"who": "", "what": "Narration.", "id": "x:4"}]
    try:
        win._on_hook_line("Aida", "Yes.", "game/" + sc.lines[3].id,
                          {"how": "screen", "next": nxt})
        assert ("Mila", "From the game.") in calls
        assert ("Mila", "Yes.") not in calls                        # not the script's guess
        assert all(t != "Odd name." for _, t in calls)
        assert (NARRATOR, "Narration.") in calls
    finally:
        win.ocr._running = False
        win._matcher = None


def test_look_ahead_depth_follows_how_often_the_guess_is_right(win, monkeypatch):
    """The first line of the hook's `next` list is the guess; straight reading deepens
    the look-ahead, a run of wrong guesses makes it shallow."""
    asked = []
    monkeypatch.setattr(win, "_ahead_lines",
                        lambda lid, extra, n: asked.append(n) or [])
    monkeypatch.setattr(win, "_speak", lambda n, t, h="", shown="": None)
    win.cfg.settings.prepare_ahead = True
    win.cfg.character(win.game, "Mila")
    win.cfg.settings.read_names = False
    win.ocr._running = True
    try:
        def line(i, nxt_text):
            win._on_hook_line("Mila", f"Line {i}.", f"game/s.rpy:{i}",
                              {"how": "screen", "next": [
                                  {"who": "Mila", "what": nxt_text, "id": f"s.rpy:{i + 1}"}]})
        for i in range(12):                       # every guess right
            line(i, f"Line {i + 1}.")
        assert asked[-1] == 5
        for i in range(100, 130):                 # every guess wrong
            line(i, "Never happens.")
        assert asked[-1] == 1
    finally:
        win.ocr._running = False
