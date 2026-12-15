"""Hook v9: the speaker's sprite on each line, and drawing it on request. The hook's
in-game code runs here against a stand-in `renpy` module (no game needed); the app side
talks to it over real localhost UDP."""
import json
import socket
import sys
import tempfile
import textwrap
import threading
import time
import types
from pathlib import Path

import pytest

from app.character_capture.models import SpriteInfo
from app.character_capture.renpy_extractor import new_sprite_path, sprite_dir, white_path
from app.game_scripts import renpy_hook
from app.sources.hook_source import HookSource


# ------------------------------------------------------------------ the in-game code
class _Entry:
    def __init__(self, tag, d):
        self.tag, self.displayable = tag, d
        self.show_time, self.animation_time = 1.0, 0.5


def _fake_renpy(*, render=True, shown=("eileen",)):
    saved = []
    draw = types.SimpleNamespace(screenshot=lambda r: ("surface", r)) if render else None
    display = types.SimpleNamespace(
        draw=draw,
        render=types.SimpleNamespace(render=lambda d, w, h, st, at: ("render", d, w, h, st, at)),
        core=types.SimpleNamespace(get_time=lambda: 3.0))
    if not render:
        del display.render
    layers = {"master": [_Entry(t, f"<{t} displayable>") for t in shown]}
    ctx = types.SimpleNamespace(scene_lists=types.SimpleNamespace(layers=layers))
    store = types.SimpleNamespace(
        Fixed=lambda *kids, **kw: ("Fixed", kids, kw),
        Solid=lambda c: ("Solid", c), _last_say_who=None, build=None)
    renpy = types.SimpleNamespace(
        display=display, game=types.SimpleNamespace(context=lambda: ctx), store=store,
        version_tuple=(8, 1, 3, 23091805),
        get_say_image_tag=lambda: "eileen",
        get_attributes=lambda tag: ("happy", "uniform"),
        get_image_bounds=lambda tag: (960.0, 120.0, 480.0, 960.0),
        get_showing_tags=lambda layer="master": set(shown),
        filter_text_tags=lambda s, allow=(): s)
    return renpy, saved


def _hook_env(renpy, port):
    """Run the hook's init block with `renpy` and a config, returning its globals."""
    body = renpy_hook.TEMPLATE.format(version=renpy_hook.VERSION, port=port)
    body = textwrap.dedent(body.split("init 999 python:\n", 1)[1])
    config = types.SimpleNamespace(all_character_callbacks=[], periodic_callbacks=[],
                                   name="Test", basedir="C:/g", screen_width=1920,
                                   screen_height=1080, save_directory="t")
    env = {"renpy": renpy, "config": config, "__name__": "store"}
    exec(compile(body, "zz_vnreader_hook.rpy", "exec"), env)
    return env


@pytest.fixture
def listener():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(2)
    yield s
    s.close()


def _recv(sock):
    return json.loads(sock.recvfrom(65536)[0].decode("utf-8"))


def test_sprite_info_reports_the_exact_image_shown(listener):
    renpy, _ = _fake_renpy()
    env = _hook_env(renpy, listener.getsockname()[1])
    c = types.SimpleNamespace(image_tag="other")
    info = env["_vnr_sprite_info"](c)
    assert info["tag"] == "eileen"                       # get_say_image_tag wins
    assert info["attrs"] == ["happy", "uniform"]
    assert info["bounds"] == [960.0, 120.0, 480.0, 960.0]
    assert info["scr"] == [1920, 1080] and info["rv"] == [8, 1, 3] and info["render"]
    s = SpriteInfo.from_packet(info)
    assert s.name == "eileen happy uniform" and s.bounds_px(1280, 720) == (640, 80, 320, 640)


def test_no_image_tag_means_no_guess(listener):
    renpy, _ = _fake_renpy()
    renpy.get_say_image_tag = lambda: None
    env = _hook_env(renpy, listener.getsockname()[1])
    info = env["_vnr_sprite_info"](types.SimpleNamespace(image_tag=None))
    assert "tag" not in info and "bounds" not in info


def _render(env, listener, path, tag="eileen"):
    env["_vnr_render"]({"t": "sprite", "req": 7, "tag": tag, "path": str(path)})
    return _recv(listener)


def test_render_refuses_paths_outside_the_sprite_folder(listener, tmp_path):
    renpy, _ = _fake_renpy()
    env = _hook_env(renpy, listener.getsockname()[1])
    reply = _render(env, listener, tmp_path / "x.png")
    assert reply["t"] == "sprite" and reply["req"] == 7 and not reply["ok"]
    assert "refused" in reply["err"]
    reply = _render(env, listener, sprite_dir() / "x.txt")
    assert "refused" in reply["err"]


def test_render_unsupported_and_not_shown(listener):
    renpy, _ = _fake_renpy(render=False)
    env = _hook_env(renpy, listener.getsockname()[1])
    assert env["_vnr_sprite_info"](types.SimpleNamespace())["render"] is False
    reply = _render(env, listener, new_sprite_path())
    assert not reply["ok"] and reply["err"] == "unsupported"
    renpy, _ = _fake_renpy(shown=("lucy",))
    env = _hook_env(renpy, listener.getsockname()[1])
    reply = _render(env, listener, new_sprite_path())
    assert not reply["ok"] and reply["err"] == "not shown"


def test_render_draws_the_shown_image_over_black_and_white(listener, monkeypatch):
    saved = []
    pg = types.SimpleNamespace(image=types.SimpleNamespace(
        save=lambda surf, path: saved.append((surf, path))))
    monkeypatch.setitem(sys.modules, "pygame_sdl2", pg)
    renpy, _ = _fake_renpy()
    env = _hook_env(renpy, listener.getsockname()[1])
    path = new_sprite_path()
    reply = _render(env, listener, path)
    assert reply["ok"], reply
    assert len(saved) == 2
    (s1, p1), (s2, p2) = saved
    assert Path(p1) == Path(str(path).lower()) or Path(p1).name == path.name.lower()
    assert Path(p2).name == white_path(path).name.lower()
    # each: the shown displayable in a screen-sized box over a solid colour, at its
    # current show / animation time (3.0 - 1.0, 3.0 - 0.5)
    for ((_surface, render), _path), colour in zip(saved, ("#000", "#fff")):
        _r, box, w, h, st, at = render
        assert box[1][0] == ("Solid", colour) and box[1][1] == "<eileen displayable>"
        assert (w, h, st, at) == (1920, 1080, 2.0, 2.5)


def test_say_packet_carries_the_sprite(listener):
    renpy, _ = _fake_renpy()
    renpy.last_say = lambda: types.SimpleNamespace(
        who=types.SimpleNamespace(image_tag="eileen", screen="say", __str__=None))
    renpy.get_screen_variable = lambda name, screen=None: "Eileen"
    renpy.get_filename_line = lambda: ("game/script.rpy", 12)
    renpy.substitute = lambda s: s
    renpy.is_seen = lambda ever=True: False
    renpy.in_rollback = lambda: False
    renpy.game.script = types.SimpleNamespace(lookup=lambda x: None)
    renpy.game.context = (lambda ctx: (lambda: ctx))(types.SimpleNamespace(
        current=None, scene_lists=renpy.game.context().scene_lists))
    env = _hook_env(renpy, listener.getsockname()[1])
    say = env["_vnr_say"]
    say("begin", what="Hello there.")
    say("show_done")
    msg = _recv(listener)
    assert msg["t"] == "say" and msg["v"] == renpy_hook.VERSION
    assert msg["spr"]["tag"] == "eileen" and msg["spr"]["attrs"] == ["happy", "uniform"]


def test_look_ahead_reads_translate_say_nodes(listener):
    """Ren'Py 8.1+ compiles every line of dialogue to TranslateSay (a Say subclass):
    the hook's look-ahead must read those, or prepare-ahead never has anything to make."""
    class Node:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    class Say(Node):
        pass

    class TranslateSay(Say):
        pass

    class Scene(Node):
        pass

    c = Node(name="Ana")
    third = TranslateSay(who="c", what="Third.", filename="game/s.rpy", linenumber=4, next=None)
    scene = Scene(next=third)
    second = Say(who=None, what="Second.", filename="game/s.rpy", linenumber=2, next=scene)
    first = TranslateSay(who="c", what="First.", filename="game/s.rpy", linenumber=1,
                         next=second)
    renpy, _ = _fake_renpy()
    renpy.substitute = lambda s: s
    renpy.game.script = types.SimpleNamespace(lookup=lambda name: first)
    renpy.game.context = (lambda ctx: (lambda: ctx))(types.SimpleNamespace(
        current="first", scene_lists=renpy.game.context().scene_lists))
    env = _hook_env(renpy, listener.getsockname()[1])
    env["c"] = c
    env["_vnr_char_name"] = lambda who: "Ana" if who == "c" else ""
    ahead = env["_vnr_ahead"]()
    assert [d["what"] for d in ahead] == ["Second.", "Third."]
    assert ahead[1]["who"] == "Ana" and ahead[1]["id"] == "game/s.rpy:4"

    # a dialogue type a later Ren'Py might add: any Say subclass counts (renpy.ast.Say)
    class FutureSay(Say):
        pass

    third.__class__ = FutureSay
    renpy.ast = types.SimpleNamespace(Say=Say)
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Second.", "Third."]


def _ahead_env(listener, nodes, start, game_vars=None, return_stack=None):
    """The hook's look-ahead over a little script: `nodes` maps label -> node."""
    renpy, _ = _fake_renpy()
    renpy.substitute = lambda s: s
    calls = []

    def py_eval(expr):
        calls.append(expr)
        return eval(expr, {}, dict(game_vars or {}))

    renpy.python = types.SimpleNamespace(py_eval=py_eval)
    renpy.game.script = types.SimpleNamespace(lookup=lambda name: nodes[name])
    ctx = types.SimpleNamespace(current=start, return_stack=list(return_stack or []),
                                scene_lists=renpy.game.context().scene_lists)
    renpy.game.context = lambda: ctx
    env = _hook_env(renpy, listener.getsockname()[1])
    env["_vnr_char_name"] = lambda who: who or ""
    return env, ctx, calls


class _N:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Say(_N):
    pass


class If(_N):
    pass


class Call(_N):
    pass


class Return(_N):
    pass


class Menu(_N):
    pass


def _say(text, nxt=None, n=1):
    return Say(who="Ana", what=text, filename="game/s.rpy", linenumber=n, next=nxt)


def test_look_ahead_follows_an_if_by_the_game_variables(listener):
    after = _say("After.")
    yes, no = _say("Liked.", after), _say("Not liked.", after)
    cond = If(entries=[("liked and points > 2", [yes]), ("True", [no])], next=after)
    start = _say("Start.", cond)
    env, _ctx, _ = _ahead_env(listener, {"start": start}, "start",
                              {"liked": True, "points": 3})
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Liked.", "After."]
    env, _ctx, _ = _ahead_env(listener, {"start": start}, "start",
                              {"liked": False, "points": 3})
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Not liked.", "After."]


def test_look_ahead_never_runs_a_condition_that_calls_something(listener):
    cond = If(entries=[("renpy.random.random() < 0.5", [_say("Lucky.")])], next=None)
    start = _say("Start.", _say("Before.", cond))
    env, _ctx, calls = _ahead_env(listener, {"start": start}, "start")
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Before."]
    assert calls == []                          # not evaluated at all


def test_look_ahead_follows_calls_and_returns(listener):
    back = _say("Back again.")
    inner = _say("Inside the call.", Return(next=None))
    start = _say("Start.", Call(label="scene2", expression=False, next=back))
    env, _ctx, _ = _ahead_env(listener, {"start": start, "scene2": inner}, "start")
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Inside the call.", "Back again."]


def test_look_ahead_returns_to_the_game_call_stack_without_changing_it(listener):
    caller = _say("In the caller.")
    start = _say("Last line of the scene.", Return(next=None))
    env, ctx, _ = _ahead_env(listener, {"start": start, "site": caller}, "start",
                             return_stack=["site"])
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["In the caller."]
    assert ctx.return_stack == ["site"]         # the game's own stack is untouched


def test_look_ahead_stops_at_a_menu(listener):
    start = _say("Start.", _say("Choose.", Menu(next=_say("Never."))))
    env, _ctx, _ = _ahead_env(listener, {"start": start}, "start")
    assert [d["what"] for d in env["_vnr_ahead"]()] == ["Choose."]


# ------------------------------------------------------------------ the app side
def test_hook_source_passes_the_sprite_on():
    got = []
    hs = HookSource(lambda *a: got.append(a), port=0)
    spr = {"tag": "eileen", "attrs": ["happy"], "bounds": [1, 2, 3, 4], "scr": [10, 10]}
    hs.feed(json.dumps({"t": "say", "who": "Eileen", "what": "Hi.", "id": "a:1",
                        "spr": spr, "v": 9, "sid": 1, "seq": 1, "cmd": 5}).encode())
    assert got and got[0][3]["spr"] == spr
    hs.feed(json.dumps({"t": "say", "who": "Eileen", "what": "Hi again.", "id": "a:2",
                        "spr": "junk", "v": 9, "sid": 1, "seq": 2}).encode())
    assert got[1][3]["spr"] is None


def test_request_sprite_round_trip_over_udp():
    hs = HookSource(lambda *a: None, port=0)
    assert hs.start()
    app_port = hs._sock.getsockname()[1]
    game = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    game.bind(("127.0.0.1", 0))
    game.settimeout(2)
    asked = []

    def the_game():
        data, _ = game.recvfrom(4096)
        msg = json.loads(data)
        asked.append(msg)
        reply = {"t": "sprite", "req": msg["req"], "ok": True, "err": "",
                 "v": 9, "sid": 42, "seq": 2}
        game.sendto(json.dumps(reply).encode(), ("127.0.0.1", app_port))
    try:
        hs.feed(json.dumps({"t": "hb", "v": 9, "sid": 42, "seq": 1}).encode())  # live
        t = threading.Thread(target=the_game, daemon=True)
        t.start()
        ok, err = hs.request_sprite(game.getsockname()[1], "eileen", "C:/x.png", timeout=2)
        assert ok and not err
        assert asked[0]["t"] == "sprite" and asked[0]["tag"] == "eileen"
        # no answer (an old hook): a clean failure, not a hang
        t0 = time.monotonic()
        ok, err = hs.request_sprite(game.getsockname()[1], "eileen", "C:/x.png",
                                    timeout=0.3)
        assert not ok and "no answer" in err and time.monotonic() - t0 < 2
    finally:
        hs.stop()
        game.close()


def test_request_sprite_needs_a_live_hook():
    hs = HookSource(lambda *a: None, port=0)
    ok, err = hs.request_sprite(1234, "eileen", "x.png")
    assert not ok and "isn't running" in err


def test_sprite_folder_is_in_temp():
    assert sprite_dir().parent.parent == Path(tempfile.gettempdir())
