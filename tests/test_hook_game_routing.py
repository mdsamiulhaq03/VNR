"""Every hooked game sends to the same port: each line is filed under the game that
sent it, never under whichever game VN Reader has open (one game's cast used to end up
in another's when the second game was started while the first was still open)."""
import json

from app.game_scripts import renpy_hook
from app.sources.hook_source import HookSource


def _two_games(win, tmp_path):
    a, b = tmp_path / "NatureOfMagic", tmp_path / "CrossRealms"
    for d in (a, b):
        (d / "game").mkdir(parents=True)
    win.cfg.game_info("Nature Test").update(path=str(a), engine="renpy",
                                            renpy_name="The Nature of Magic")
    win.cfg.game_info("Realms Test").update(path=str(b), engine="renpy",
                                            renpy_name="Cross Realms")
    return a, b


def _reading(win, monkeypatch, game):
    said = []
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": said.append((win.game, n, t)))
    win._load_game(game)
    win.ocr._running = True
    for g in ("Nature Test", "Realms Test"):
        win.cfg.game_info(g)["text_source"] = "auto"
    return said


def test_hook_v5_sends_the_game_with_every_line():
    t = renpy_hook.hook_text()
    assert renpy_hook.VERSION >= 5
    assert '"game": _vnr_game' in t and '"dir": _vnr_dir' in t


def test_hook_source_passes_the_game_on():
    got = []
    hs = HookSource(lambda *a: got.append(a))
    hs.feed(json.dumps({"t": "say", "who": "Cerys", "what": "Hi.", "id": "a:1",
                        "game": "The Nature of Magic", "dir": "D:/NoM"}).encode())
    assert got[0][3]["game"] == "The Nature of Magic" and got[0][3]["dir"] == "D:/NoM"
    # an older (v4) hook: the game from its heartbeat
    hs.feed(json.dumps({"t": "hb", "v": 4, "game": "Cross Realms"}).encode())
    hs.feed(json.dumps({"t": "say", "who": "Ginyo", "what": "Yo.", "id": "b:1"}).encode())
    assert got[1][3]["game"] == "Cross Realms" and got[1][3]["dir"] == ""


def test_line_from_another_game_switches_instead_of_mixing(win, tmp_path, monkeypatch):
    a, b = _two_games(win, tmp_path)
    said = _reading(win, monkeypatch, "Nature Test")
    try:
        win._on_hook_line("Ginyo", "Yo.", "game/script_c4.rpy:1",
                          {"how": "screen", "game": "Cross Realms", "dir": str(b)})
        assert "Ginyo" not in win.cfg.characters("Nature Test")
        assert win.game == "Realms Test" and "Ginyo" in win.cfg.characters("Realms Test")
        assert said == [("Realms Test", "Ginyo", "Yo.")]
    finally:
        win.ocr._running = False


def test_folder_match_wins_over_the_name(win, tmp_path, monkeypatch):
    a, b = _two_games(win, tmp_path)
    _reading(win, monkeypatch, "Realms Test")
    try:
        assert win._hook_game({"game": "Something else", "dir": str(a)}) == "Nature Test"
        assert win._hook_game({"game": "the nature of magic", "dir": ""}) == "Nature Test"
        assert win._hook_game({}) is None
    finally:
        win.ocr._running = False


def test_line_from_an_unknown_game_is_not_filed_here(win, tmp_path, monkeypatch):
    _two_games(win, tmp_path)
    said = _reading(win, monkeypatch, "Nature Test")
    try:
        win._on_hook_line("Stranger", "Hello.", "game/x.rpy:1",
                          {"how": "screen", "game": "Some New Game",
                           "dir": str(tmp_path / "elsewhere")})
        assert said == [] and win.game == "Nature Test"
        assert "Stranger" not in win.cfg.characters("Nature Test")
    finally:
        win.ocr._running = False


def test_line_from_the_open_game_reads_as_before(win, tmp_path, monkeypatch):
    a, _b = _two_games(win, tmp_path)
    said = _reading(win, monkeypatch, "Nature Test")
    try:
        win._on_hook_line("Cerys", "Hi.", "scripts/a.rpyc:1",
                          {"how": "screen", "game": "The Nature of Magic", "dir": str(a)})
        assert said == [("Nature Test", "Cerys", "Hi.")]
    finally:
        win.ocr._running = False
