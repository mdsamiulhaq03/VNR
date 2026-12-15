"""Game script reading: Ren'Py archives, script parsing, matching, the hook."""
import json
import pickle
import socket
import textwrap
import time
import zlib
from pathlib import Path

import pytest

from app.game_scripts import detect, renpy_hook
from app.game_scripts.renpy_script import Matcher, fill_vars, load_folder, parse
from app.game_scripts.rpa import ArchiveError, RpaArchive
from app.sources.hook_source import HookSource

SCRIPT = '''\
define Mila = Character(__("Mila"), color = "#26d55c", outlines=[(2,"#000000",0,0)])
define MC = Character("[MCName]", color="#cc2c00")
define Aida = Character("{size=+10}Aida{/size}")
label start:
    scene bg room with dissolve
    play music "audio/theme.ogg"
    "You and [Mila] both get dressed." with dissolve
    Mila happy "Kharzovya is different though. What's the [StudioName] policy?"
    MC "I guess to just let you guys decide for yourselves."
    Aida "Yes."
    Mila "Yes."
    menu:
        "Agree":
            Mila "Ahh, she's one of those girls.."
    python:
        x = "not dialogue"
    Mila "He said \\"hi\\" to me {i}twice{/i}."
'''


def _write_rpa(path: Path, files: dict[str, bytes], key: int = 0x42424242):
    """A real RPA-3.0 archive, like Ren'Py writes them."""
    body, index = b"", {}
    header_len = 34
    for name, data in files.items():
        off = header_len + len(body)
        index[name] = [(off ^ key, len(data) ^ key, b"")]
        body += data
    idx = zlib.compress(pickle.dumps(index, protocol=2))
    offset = header_len + len(body)
    header = f"RPA-3.0 {offset:016x} {key:08x}\n".encode()
    assert len(header) == header_len
    path.write_bytes(header + body + idx)


# ------------------------------------------------------------------ archives
def test_rpa_reads_files(tmp_path):
    p = tmp_path / "scripts.rpa"
    _write_rpa(p, {"script.rpy": SCRIPT.encode(), "x.png": b"\x89PNG"})
    a = RpaArchive(p)
    assert sorted(a.names()) == ["script.rpy", "x.png"]
    assert a.read("script.rpy").decode() == SCRIPT


def test_rpa_refuses_code_in_index(tmp_path):
    class Evil:
        def __reduce__(self):
            return (print, ("pwned",))
    p = tmp_path / "evil.rpa"
    idx = zlib.compress(pickle.dumps({"a": Evil()}, protocol=2))
    p.write_bytes(f"RPA-3.0 {34:016x} {0:08x}\n".encode() + idx)
    with pytest.raises(ArchiveError):
        RpaArchive(p)


# ------------------------------------------------------------------- parsing
def test_parse_lines_and_characters():
    sc = parse({"script.rpy": SCRIPT, "tl/french/script.rpy": 'Mila "Bonjour."'})
    texts = [(ln.tag, ln.text) for ln in sc.lines]
    assert ("", "You and [Mila] both get dressed.") in texts
    assert ("Mila", "Kharzovya is different though. What's the [StudioName] policy?") in texts
    assert ("Mila", 'He said "hi" to me twice.') in texts          # escapes + tags
    assert all("Bonjour" not in t for _, t in texts)                  # tl/ skipped
    assert all("not dialogue" not in t and "theme" not in t for _, t in texts)
    assert all(t != "Agree" for _, t in texts)                        # menu choice
    assert sc.chars["Mila"].name == "Mila" and sc.chars["Mila"].colour == "#26d55c"
    assert sc.chars["MC"].name == ""                                  # set by the player
    assert sc.chars["Aida"].name == "Aida"


SPACED = '''\
define mc = Character("[mcname]", color="FF8C00")
define n = Character ("Noel", color = "F0E68C")
define g = DynamicCharacter ("g_name")
screen hud():
    text "Not a line"
    zz "Not a line either"
label start:
    show text "Title card" at truecenter
    play music "audio/x.ogg"
    voice "audio/v1.ogg"
    mc "Then why do I feel pain?"
    n "Because you fight me."
    zz "Someone the script never defines."
    mc "So you're a part of me?"
'''


def test_parse_spaced_character_and_unknown_tags():
    # CompanionofDarkness writes `Character ("Noel")`: those lines were dropped, so
    # nothing of theirs was made ahead and "the next line" skipped over them.
    from app.game_scripts.renpy_script import Learned
    sc = parse({"script.rpy": SPACED})
    assert sc.speaker("n") == "Noel"
    assert "g" in sc.chars
    texts = [(ln.tag, ln.text) for ln in sc.lines]
    assert texts == [("mc", "Then why do I feel pain?"), ("n", "Because you fight me."),
                     ("zz", "Someone the script never defines."),
                     ("mc", "So you're a part of me?")]   # no screen/show/play/voice
    first = sc.lines[0]
    assert sc.next_line(first.id).tag == "n"
    zz = sc.lines[2]
    assert sc.speaker("zz") == ""                         # unknown until heard
    lr = Learned()
    assert lr.learn(sc, zz.id, "Zed", zz.text)
    assert lr.speaker(sc, "zz") == "Zed"


QUOTED = '''\
define o = Character("Orion")
label start:
    o "Who goes there?"
    "Sect Mate" "Just me, senior brother."
    "Sect Mate" happy "We were told to {b}wait{/b} here." with dissolve
    "???" "You two, follow me."
    "[mcname]" "Coming."
    "..." "..."
    "Narration with no speaker."
    o "Fine."
'''


def test_parse_quoted_speaker():
    # Cross Realms writes most side characters as `"Sect Mate" "text"`: those lines
    # were dropped, so they were never made ahead and broke "the next line".
    from app.game_scripts.renpy_script import Learned
    sc = parse({"script.rpy": QUOTED, "tl/x/script.rpy": '"Sect Mate" "Salut."'})
    got = [(sc.speaker(ln.tag), ln.text) for ln in sc.lines]
    assert got == [("Orion", "Who goes there?"),
                   ("Sect Mate", "Just me, senior brother."),
                   ("Sect Mate", "We were told to wait here."),
                   ("", "You two, follow me."),
                   ("", "Coming."),
                   ("", "Narration with no speaker."),
                   ("Orion", "Fine.")]
    mate = sc.lines[1]
    assert mate.tag == '"Sect Mate"' and sc.lines[2].tag == mate.tag
    assert sc.next_line(sc.lines[0].id).id == mate.id          # chains through both forms
    assert sc.next_line(mate.id).id == sc.lines[2].id
    assert sc.next_line(sc.lines[2].id).tag == '"???"'
    unknown = sc.lines[3]                                      # "???": named by the hook
    lr = Learned()
    assert lr.learn(sc, unknown.id, "???", unknown.text)
    assert lr.speaker(sc, unknown.tag) == "???"
    assert all(ln.text != "Salut." for ln in sc.lines)


def test_match_quoted_speaker_line():
    sc = parse({"script.rpy": QUOTED})
    m = Matcher(sc).match("Just me, senor brother.", "Sect Mate")
    assert m is not None and m.line.text == "Just me, senior brother."


def test_load_folder_from_archive(tmp_path):
    (tmp_path / "game").mkdir()
    _write_rpa(tmp_path / "game" / "scripts.rpa", {"script.rpy": SCRIPT.encode()})
    sc = load_folder(tmp_path)
    assert sc and len(sc.lines) >= 6
    assert detect.detect(tmp_path) == "renpy"
    assert detect.detect(tmp_path / "Game.exe") == "renpy"


def test_load_folder_without_scripts(tmp_path):
    (tmp_path / "game").mkdir()
    (tmp_path / "game" / "script.rpyc").write_bytes(b"compiled")
    assert load_folder(tmp_path) is None
    assert detect.detect(tmp_path) == "renpy"           # the hook still works
    assert detect.detect(tmp_path / "nothing") == "unknown"


# ------------------------------------------------------------------ matching
def test_match_fixes_ocr_and_fills_variables():
    m = Matcher(parse({"s.rpy": SCRIPT}))
    r = m.match("Kharzovya is diferent thouqh. Whats the Studio Hearts po1icy?")
    assert r is not None
    assert r.text == "Kharzovya is different though. What's the Studio Hearts policy?"
    assert r.speaker == "Mila" and r.speaker_sure
    assert m.match("Completely unrelated words about bananas and trains.") is None


def test_short_line_speaker_not_sure():
    m = Matcher(parse({"s.rpy": SCRIPT}))
    r = m.match("Yes.")
    assert r is not None and not r.speaker_sure


def test_fill_vars():
    assert fill_vars("What's the [S] policy?", "Whats the Studio Hearts po1icy?") == \
        "What's the Studio Hearts policy?"
    assert fill_vars("[A] and [B] left.", "Mila and Aida left.") == "Mila and Aida left."
    assert fill_vars("No variables.", "N0 variab1es.") == "No variables."


# ---------------------------------------------------------------------- hook
def test_hook_install_and_remove(tmp_path):
    (tmp_path / "game").mkdir()
    keep = tmp_path / "game" / "script.rpy"
    keep.write_text("label start:\n    return\n")
    assert not renpy_hook.installed(tmp_path)
    f = renpy_hook.install(tmp_path / "Game.exe")
    assert f.parent == tmp_path / "game" and renpy_hook.installed(tmp_path)
    (tmp_path / "game" / (renpy_hook.FILE + "c")).write_bytes(b"compiled by the game")
    assert renpy_hook.uninstall(tmp_path)
    assert not renpy_hook.installed(tmp_path)
    assert list((tmp_path / "game").iterdir()) == [keep]


def test_uninstall_never_deletes_a_foreign_file(tmp_path):
    (tmp_path / "game").mkdir()
    f = tmp_path / "game" / renpy_hook.FILE
    f.write_text("# the game's own file\n")
    renpy_hook.uninstall(tmp_path)
    assert f.exists()


def test_hook_python_compiles():
    """The hook's python block must be valid Python (Ren'Py runs it as is)."""
    text = renpy_hook.hook_text()
    body = text.split("init 999 python:\n", 1)[1]
    compile(textwrap.dedent(body), "hook", "exec")


def _run_hook(who_obj, screen_who=None, events=("begin", "show_done"),
              what="Hi {i}there{/i}.", old_renpy=None, game=None, chars=None):
    """old_renpy: the store's _last_say_who expression on a Ren'Py without
    renpy.last_say() (7.4 and older); it evaluates to who_obj."""
    """Run the hook's code with a fake Ren'Py; returns the packets VN Reader gets."""
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(0.5)
    port = rx.getsockname()[1]
    body = textwrap.dedent(renpy_hook.hook_text().split("init 999 python:\n", 1)[1])
    body = body.replace(str(renpy_hook.PORT), str(port))

    class FakeRenpy:
        @staticmethod
        def filter_text_tags(s, allow=None):
            return s.replace("{i}", "").replace("{/i}", "")

        @staticmethod
        def substitute(s):
            return s.replace("[n]", "Mila")

        @staticmethod
        def last_say():
            return type("L", (), {"who": who_obj})()

        @staticmethod
        def get_filename_line():
            return ("game/day8.rpy", 1258)

        @staticmethod
        def get_screen_variable(name, screen=None):
            if screen_who is None:
                raise KeyError(name)
            return screen_who

    if old_renpy is not None:
        del FakeRenpy.last_say
        FakeRenpy.store = type("S", (), {"_last_say_who": old_renpy or None})
        FakeRenpy.python = type("P", (), {"py_eval": staticmethod(
            lambda e: who_obj if e == old_renpy else None)})
    if game is not None:                       # the running script (hook v6 look-ahead)
        FakeRenpy.game = game
        if not hasattr(FakeRenpy, "python"):
            FakeRenpy.python = type("P", (), {"py_eval": staticmethod(
                lambda e: (chars or {})[e])})
    cfg = type("C", (), {"all_character_callbacks": [], "periodic_callbacks": [],
                         "name": "Studio Hearts"})()
    exec(body, {"renpy": FakeRenpy, "config": cfg})
    for ev in events:
        cfg.all_character_callbacks[0](ev, interact=True, what=what)
    cfg.periodic_callbacks[0]()
    out = []
    try:
        while True:
            out.append(json.loads(rx.recvfrom(65536)[0]))
    except socket.timeout:
        pass
    rx.close()
    return out


class _Char:
    """A Ren'Py character as the hook sees it: str() is Ren'Py's own name for it."""
    def __init__(self, shown, dynamic=False, prefix=None, suffix=None, screen="say"):
        self._shown, self.dynamic, self.screen = shown, dynamic, screen
        self.who_prefix, self.who_suffix = prefix, suffix
        self.name = (lambda: shown) if dynamic else shown

    def __str__(self):
        if isinstance(self._shown, Exception):
            raise self._shown
        return self._shown


def _says(packets):
    return [p for p in packets if p["t"] == "say"]


def test_hook_takes_the_name_from_the_name_box():
    (p,) = _says(_run_hook(_Char("ignored"), screen_who="[n] (thinking)"))
    assert (p["who"], p["what"], p["id"], p["how"]) ==         ("Mila (thinking)", "Hi there.", "game/day8.rpy:1258", "screen")
    assert not p["odd"]


def test_hook_falls_back_to_renpys_own_name():
    # e.g. Desert Stalker: Character(pov_view, dynamic=True, who_suffix=" (thinking)")
    (p,) = _says(_run_hook(_Char("Zalton", dynamic=True, suffix=" (thinking)")))
    assert (p["who"], p["how"], p["dyn"], p["odd"]) == ("Zalton (thinking)", "renpy", True,
                                                        False)
    (p,) = _says(_run_hook(_Char("Zalton", prefix="Younger ")))
    assert p["who"] == "Younger Zalton" and not p["dyn"]


def test_hook_marks_a_name_it_cant_work_out():
    (p,) = _says(_run_hook(_Char(TypeError("not a name"))))
    assert p["who"] == "" and p["odd"] and p["how"] == "none"


def test_hook_on_old_renpy_without_last_say():
    # e.g. Grandma's House (Ren'Py 7.4.8): only _last_say_who = "a" is there
    (p,) = _says(_run_hook(_Char("Amelia"), old_renpy="a"))
    assert (p["who"], p["how"], p["odd"]) == ("Amelia", "renpy", False)
    (p,) = _says(_run_hook(_Char("ignored"), screen_who="Thomas", old_renpy="mc"))
    assert p["who"] == "Thomas"
    (p,) = _says(_run_hook(_Char("ignored"), old_renpy=""))      # narration: who is None
    assert p["who"] == "" and not p["odd"]


def test_hook_sends_each_line_once():
    packets = _run_hook(_Char("Mila"), events=("begin", "show_done", "show_done", "end"))
    assert len(_says(packets)) == 1                       # {w} pauses: still one line
    late = _run_hook(_Char("Mila"), events=("begin", "end"))
    assert len(_says(late)) == 1                          # no show_done: sent at the end
    hb = [p for p in packets if p["t"] == "hb"]
    assert hb and hb[0]["v"] == renpy_hook.VERSION and hb[0]["game"] == "Studio Hearts"


def test_hook_version_and_update(tmp_path):
    (tmp_path / "game").mkdir()
    assert renpy_hook.installed_version(tmp_path) == 0 and not renpy_hook.needs_update(tmp_path)
    old = renpy_hook.hook_text().replace(f"hook v{renpy_hook.VERSION}:", "hook v1:")
    (tmp_path / "game" / renpy_hook.FILE).write_text(old)
    assert renpy_hook.installed_version(tmp_path) == 1 and renpy_hook.needs_update(tmp_path)
    renpy_hook.install(tmp_path)
    assert renpy_hook.installed_version(tmp_path) == renpy_hook.VERSION
    assert not renpy_hook.needs_update(tmp_path)


def test_hook_source_dedupes_and_goes_offline(monkeypatch):
    import app.sources.hook_source as hs
    got, live = [], []
    src = HookSource(lambda *a: got.append(a), on_live=live.append, port=0)
    say = json.dumps({"t": "say", "who": "Mila", "what": "Hello  there.", "id": "a:1"}).encode()
    src.feed(say)
    src.feed(say)                              # {w} pause: same statement again
    src.feed(json.dumps({"t": "say", "who": "", "what": "Narration.", "id": "a:2"}).encode())
    src.feed(b"not json")
    assert [g[:3] for g in got] == [("Mila", "Hello there.", "a:1"), ("", "Narration.", "a:2")]
    assert live == [True]
    later = time.monotonic() + 10
    monkeypatch.setattr(hs.time, "monotonic", lambda: later)
    src._check_live()
    assert live == [True, False] and not src.live


def test_hook_source_udp_roundtrip():
    got = []
    src = HookSource(lambda *a: got.append(a), port=0)
    # port 0 is not usable for a client to find: bind to a free port explicitly
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    src.port = s.getsockname()[1]
    s.close()
    assert src.start()
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx.sendto(json.dumps({"t": "say", "who": "Aida", "what": "Hi.", "id": "x:1"}).encode(),
              ("127.0.0.1", src.port))
    end = time.time() + 2
    while not got and time.time() < end:
        time.sleep(0.02)
    src.stop()
    assert [g[:3] for g in got] == [("Aida", "Hi.", "x:1")]


def test_old_style_player_name_is_filled():
    """Games with config.old_substitutions write names as %(player_name)s: the hook
    fills them from the game's store, and the look-ahead learns them like [player]."""
    import textwrap

    from app.game_scripts import renpy_hook
    from app.game_scripts.renpy_script import fill_vars
    t = renpy_hook.hook_text()
    src = t[t.index("    import re as _vnr_re"):t.index("    def _vnr_clean")]
    ns = {"player_name": "Sam"}
    exec(textwrap.dedent(src), ns)
    assert ns["_vnr_fill"]("The %(player_name)s I knew. 100% sure.") == \
        "The Sam I knew. 100% sure."
    assert ns["_vnr_fill"]("%(nobody)s!") == "%(nobody)s!"      # unknown: left alone
    assert renpy_hook.VERSION >= 3                                 # old hooks get rewritten
    assert fill_vars("The %(player_name)s I used to know.",
                     "The Sam I used to know.") == "The Sam I used to know."


# ---- hook v6: the next lines, read from the running game's script ----
class _Node:
    def __init__(self, **kw):
        self.next = None
        self.__dict__.update(kw)


def _node(kind, **kw):
    return type(kind, (_Node,), {})(**kw)


def _chain(*nodes):
    for a, b in zip(nodes, nodes[1:]):
        a.next = b
    return nodes


def _game(nodes, labels=None):
    names = {"cur": nodes[0], **(labels or {})}

    class Script:
        @staticmethod
        def lookup(name):
            return names[name]
    return type("G", (), {"script": Script,
                          "context": staticmethod(lambda: type("X", (), {"current": "cur"})())})


def test_hook_sends_the_next_lines_up_to_a_menu():
    say = lambda who, what, no: _node("Say", who=who, what=what, filename="s.rpyc",
                                      linenumber=no)
    target = _chain(_node("Label"), say("m", "After the jump.", 20), say("m", "Never.", 21))
    tl = _node("Translate", block=[say(None, "The door {i}opens{/i}.", 3)])
    nodes = _chain(say("m", "Now.", 1), _node("Show"), say("m", "Hi, [n].", 2), tl,
                   say("extend", " more", 4), _node("Jump", target="far", expression=False),
                   *target)
    tl.block[0].next = tl.next
    (p,) = _says(_run_hook(_Char("Mila"), game=_game(nodes, {"far": target[0]}),
                           chars={"m": _Char("Mila", prefix="Ms. ")}))
    assert p["next"] == [{"who": "Ms. Mila", "what": "Hi, Mila.", "id": "s.rpyc:2"},
                         {"who": "", "what": "The door opens.", "id": "s.rpyc:3"},
                         {"who": "Ms. Mila", "what": "After the jump.", "id": "s.rpyc:20"},
                         {"who": "Ms. Mila", "what": "Never.", "id": "s.rpyc:21"}]   # (up to 5)
    menu = _chain(say("m", "Now.", 1), _node("Menu"), say("m", "Hidden.", 2))
    (p,) = _says(_run_hook(_Char("Mila"), game=_game(menu), chars={"m": _Char("Mila")}))
    assert p["next"] == []                              # a choice: the way on isn't known


def test_hook_without_a_script_still_sends_the_line():
    (p,) = _says(_run_hook(_Char("Mila")))              # no renpy.game: nothing ahead
    assert p["next"] == [] and p["what"] == "Hi there."


def test_hook_source_keeps_the_next_lines():
    got = []
    src = HookSource(lambda *a: got.append(a), port=0)
    src.feed(json.dumps({"t": "say", "who": "A", "what": "Hi.", "id": "a:1", "next": [
        {"who": "B", "what": "  Yo  there ", "id": "a:2"}, {"who": 5, "what": "x"},
        "junk", {"who": "C", "what": ""}]}).encode())
    src.feed(json.dumps({"t": "say", "who": "A", "what": "Hi.", "id": "a:3",
                         "next": "junk"}).encode())
    assert got[0][3]["next"] == [{"who": "B", "what": "Yo there", "id": "a:2"}]
    assert got[1][3]["next"] == []


def test_dynamic_character_name_is_learned_not_read_literally():
    """DynamicCharacter("persistent.mc_name") names a variable: the speaker is unknown
    until the game says it (else every prepared line goes to "persistent.mc_name" and
    the player's character is voiced late)."""
    from app.game_scripts.renpy_script import Learned, parse
    sc = parse({"script.rpy": 'define mc = DynamicCharacter("persistent.mc_name", '
                              'color="#0044ff")\n'
                              'define p = Character("player_name", dynamic=True)\n'
                              'define o = Character("Olivia")\n'
                              'label start:\n    mc "Where am I?"\n    mc "Hello?"\n'
                              '    o "Hi."\n'})
    assert sc.speaker("mc") == "" and sc.speaker("p") == ""
    assert sc.speaker("o") == "Olivia"
    assert sc.chars["mc"].colour == "#0044ff"
    learned = Learned()
    first = sc.lines[0]
    assert learned.learn(sc, first.id, "Orion", first.text)
    assert learned.speaker(sc, "mc") == "Orion"
