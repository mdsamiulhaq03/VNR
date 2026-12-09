"""The VN Reader hook for Ren'Py games: one small script file in the game's game/
folder. While the game runs, it sends every line of dialogue (exact text and speaker)
to VN Reader over the local network (127.0.0.1 only), so no OCR is needed.

Removing it (or deleting the file) puts the game back exactly as it was. The game must
be restarted once after installing or removing it.
"""
from __future__ import annotations

from pathlib import Path

from .detect import game_root

PORT = 47811
VERSION = 8     # 8: ital (whole line in {i}); 7: v, sid, seq on every packet; seen, rollback on lines; ident (save dir|build), cmd port (advance)
FILE = "zz_vnreader_hook.rpy"
MARKER = "# VN Reader hook"

# Works on Ren'Py 7 (Python 2) and 8 (Python 3): no f-strings. Never raises inside the
# game: every call is wrapped.
TEMPLATE = '''\
# VN Reader hook v{version}: sends each line of dialogue to VN Reader on this PC
# (127.0.0.1:{port}). Safe to delete; VN Reader's "Remove game hook" does that.
init 999 python:
    import socket as _vnr_socket
    import json as _vnr_json
    import time as _vnr_time

    try:
        _vnr_sock = _vnr_socket.socket(_vnr_socket.AF_INET, _vnr_socket.SOCK_DGRAM)
    except Exception:
        _vnr_sock = None

    # A private port VN Reader can send commands to (advance the line): every game binds
    # its own, so several games never clash. Read from the game's own thread below.
    try:
        _vnr_cmd = _vnr_socket.socket(_vnr_socket.AF_INET, _vnr_socket.SOCK_DGRAM)
        _vnr_cmd.bind(("127.0.0.1", 0))
        _vnr_cmd.setblocking(False)
        _vnr_cmd_port = _vnr_cmd.getsockname()[1]
    except Exception:
        _vnr_cmd, _vnr_cmd_port = None, 0

    # Every packet carries the protocol version, a session id (changes each time the game
    # starts) and a counter that only goes up, so VN Reader can tell an old or repeated
    # packet from the newest one.
    _vnr_sid = int(_vnr_time.time() * 1000)
    _vnr_n = [0]

    def _vnr_send(d):
        try:
            if _vnr_sock is not None:
                _vnr_n[0] += 1
                d["v"], d["sid"], d["seq"] = {version}, _vnr_sid, _vnr_n[0]
                d["cmd"] = _vnr_cmd_port
                _vnr_sock.sendto(_vnr_json.dumps(d).encode("utf-8"), ("127.0.0.1", {port}))
        except Exception:
            pass

    import re as _vnr_re
    _vnr_pct = _vnr_re.compile(r"%\\((\\w+)\\)[sdif]")

    def _vnr_fill(s):
        """Old-style "%(player_name)s" names, filled the way the game shows them
        (games with config.old_substitutions); anything unknown is left as it is."""
        def one(m):
            try:
                v = globals().get(m.group(1))     # the game's store
                return m.group(0) if v is None else u"%s" % (v,)
            except Exception:
                return m.group(0)
        try:
            return _vnr_pct.sub(one, s) if "%(" in s else s
        except Exception:
            return s

    def _vnr_clean(s):
        try:
            return renpy.filter_text_tags(s, allow=[])
        except Exception:
            return s

    try:
        _vnr_strs = (str, unicode)
    except NameError:
        _vnr_strs = (str,)

    _vnr_line = {{"id": None, "what": "", "sent": True, "next": [],
                 "seen": False, "rollback": False, "ital": False}}

    def _vnr_seen_before():
        """True when the player has already seen this line in any playthrough."""
        try:
            return bool(renpy.is_seen(ever=True))
        except Exception:
            return False

    def _vnr_rolling_back():
        try:
            return bool(renpy.in_rollback())
        except Exception:
            return False

    # Which game sent a line: every hooked game uses the same port, so VN Reader files
    # each line under the game it came from, not under whichever game it has open.
    try:
        _vnr_game = u"%s" % (config.name,)
    except Exception:
        _vnr_game = ""
    try:
        _vnr_dir = u"%s" % (config.basedir,)
    except Exception:
        _vnr_dir = ""

    # The game's own identity: its save folder name and build name. They stay the same in
    # a new version of the game, unlike its folder or .exe, so VN Reader can tell it is
    # the same game after an update.
    try:
        _vnr_ident = u"%s|%s" % (getattr(config, "save_directory", "") or "",
                                 getattr(getattr(renpy.store, "build", None), "name", "")
                                 or "")
    except Exception:
        _vnr_ident = ""

    def _vnr_name_of(c):
        """The speaker's name as the player sees it: the name box of the game's say
        screen first, else Ren'Py's own name for the character."""
        try:
            scr = getattr(c, "screen", None) or "say"
            who = renpy.get_screen_variable("who", screen=scr)
            if isinstance(who, _vnr_strs) and who.strip():
                return who, "screen"
        except Exception:
            pass
        try:
            if c is not None:
                who = str(c)               # Ren'Py resolves dynamic names here
                pre = getattr(c, "who_prefix", None) or ""
                suf = getattr(c, "who_suffix", None) or ""
                if isinstance(pre, _vnr_strs) and isinstance(suf, _vnr_strs):
                    who = pre + who + suf
                if isinstance(who, _vnr_strs):
                    return who, "renpy"
        except Exception:
            pass
        return None, "none"

    def _vnr_last_who():
        """The Character that said the current line (None = narration).
        Ren'Py 7.5+/8 have renpy.last_say(); older ones (e.g. 7.4) only keep the
        speaker's expression ("mc") in _last_say_who."""
        if hasattr(renpy, "last_say"):
            try:
                return getattr(renpy.last_say(), "who", None)
            except Exception:
                pass
        try:
            w = getattr(renpy.store, "_last_say_who", None)
            if w is None:
                return None
            if isinstance(w, _vnr_strs):
                return renpy.python.py_eval(w)
            return w
        except Exception:
            return None

    def _vnr_char_name(who):
        """A say statement's speaker expression ("mc", None) as the name the game would
        show now ("" = narration or unknown)."""
        if not who:
            return ""
        try:
            c = renpy.python.py_eval(who)
            if c is None or getattr(c, "name", "") is None:
                return ""
            name = str(c)
            pre = getattr(c, "who_prefix", None) or ""
            suf = getattr(c, "who_suffix", None) or ""
            if isinstance(pre, _vnr_strs) and isinstance(suf, _vnr_strs):
                name = pre + name + suf
            if "[" in name:
                name = renpy.substitute(name)
            return _vnr_clean(_vnr_fill(name)).strip()
        except Exception:
            return ""

    _vnr_stop = ("Menu", "If", "While", "Call", "Return")

    def _vnr_ahead(n=5):
        """The next few lines of dialogue the script will reach from the current one
        (up to a menu, a condition or a call, where the way on isn't known yet). Read
        from the running game, so it works when only compiled scripts ship."""
        out = []
        try:
            script = renpy.game.script
            node = script.lookup(renpy.game.context().current)
            node = getattr(node, "next", None)
            steps = 0
            while node is not None and len(out) < n and steps < 200:
                steps += 1
                kind = type(node).__name__
                if kind in _vnr_stop:
                    break
                if kind == "Translate":
                    block = getattr(node, "block", None)
                    node = block[0] if block else node.next
                    continue
                if kind == "Jump":
                    if getattr(node, "expression", False):
                        break
                    node = script.lookup(node.target)
                    continue
                if kind == "Say" and node.who != "extend":
                    what = _vnr_clean(_vnr_fill(renpy.substitute(node.what or "")))
                    if what.strip():
                        out.append({{"who": _vnr_char_name(node.who), "what": what,
                                    "id": "%s:%s" % (node.filename, node.linenumber)}})
                node = getattr(node, "next", None)
        except Exception:
            pass
        return out

    def _vnr_flush():
        line = _vnr_line
        if line["sent"] or line["id"] is None:
            return
        line["sent"] = True
        c = _vnr_last_who()
        who, how = (None, "none") if c is None else _vnr_name_of(c)
        odd = c is not None and who is None
        if who:
            try:
                if "[" in who:
                    who = renpy.substitute(who)
            except Exception:
                pass
            who = _vnr_clean(_vnr_fill(who)).strip()
        try:
            dyn = bool(getattr(c, "dynamic", False))
        except Exception:
            dyn = False
        _vnr_send({{"t": "say", "who": who or "", "what": line["what"], "id": line["id"],
                   "how": how, "odd": odd, "dyn": dyn, "game": _vnr_game,
                   "dir": _vnr_dir, "ident": _vnr_ident, "next": line["next"],
                   "seen": line["seen"],
                   "rollback": line["rollback"], "ital": line["ital"]}})

    def _vnr_say(event, interact=True, **kw):
        if not interact:
            return
        try:
            if event == "begin":
                _vnr_flush()               # a line whose show_done never came
                what = kw.get("what")
                if what is None:
                    what = renpy.substitute(globals().get("_last_say_what") or "")
                try:
                    loc = "%s:%s" % renpy.get_filename_line()
                except Exception:
                    loc = ""
                _vnr_line["id"], _vnr_line["what"] = loc, _vnr_clean(_vnr_fill(what))
                try:                       # the whole line italic: an inner thought
                    w = what.strip()
                    _vnr_line["ital"] = (w.startswith("{{i}}") and w.endswith("{{/i}}")
                                         and w.count("{{i}}") == 1)
                except Exception:
                    _vnr_line["ital"] = False
                _vnr_line["next"] = _vnr_ahead()
                _vnr_line["seen"] = _vnr_seen_before()
                _vnr_line["rollback"] = _vnr_rolling_back()
                _vnr_line["sent"] = False
            elif event in ("show_done", "end"):
                _vnr_flush()               # the name box is up now
        except Exception:
            pass

    def _vnr_dismiss(line_id):
        """Move the game on, as if the player had clicked: only while the line VN Reader
        asked about is still the one on screen, and never on a choice menu."""
        try:
            if line_id != _vnr_line["id"]:
                return                     # the game has moved on already
            if renpy.get_screen("choice") is not None:
                return
            renpy.queue_event("dismiss")
        except Exception:
            pass

    def _vnr_poll():
        if _vnr_cmd is None:
            return
        for _i in range(8):
            try:
                data = _vnr_cmd.recv(4096)
            except Exception:
                return                     # nothing waiting
            try:
                msg = _vnr_json.loads(data.decode("utf-8"))
                if msg.get("t") == "dismiss":
                    _vnr_dismiss(msg.get("id"))
            except Exception:
                pass

    def _vnr_beat(_last=[0.0]):
        _vnr_poll()
        try:
            now = _vnr_time.time()
            if now - _last[0] >= 1.0:
                _last[0] = now
                _vnr_send({{"t": "hb", "v": {version}, "game": _vnr_game, "dir": _vnr_dir,
                            "ident": _vnr_ident}})
        except Exception:
            pass

    config.all_character_callbacks.append(_vnr_say)
    config.periodic_callbacks.append(_vnr_beat)
'''


def hook_text() -> str:
    return TEMPLATE.format(version=VERSION, port=PORT)


def _game_dir(path: str | Path) -> Path:
    root = game_root(path)
    return root / "game" if (root / "game").is_dir() else root


def installed_version(path: str | Path) -> int:
    """Version of the hook in the game's folder (0 = none)."""
    try:
        f = _game_dir(path) / FILE
        if not f.is_file():
            return 0
        head = (f.read_text("utf-8", "replace").splitlines() or [""])[0]
    except OSError:
        return 0
    if not head.startswith(MARKER):
        return 0
    try:
        return int(head[len(MARKER):].split(":")[0].strip().lstrip("v"))
    except ValueError:
        return 1


def needs_update(path: str | Path) -> bool:
    """An older hook is installed (newer VN Reader): rewrite it."""
    v = installed_version(path)
    return 0 < v < VERSION


def installed(path: str | Path) -> bool:
    try:
        f = _game_dir(path) / FILE
        return f.is_file() and f.read_text("utf-8", "replace").startswith(MARKER)
    except OSError:
        return False


def install(path: str | Path) -> Path:
    """Write the hook into the game's game/ folder. Returns the file written."""
    d = _game_dir(path)
    if not d.is_dir():
        raise FileNotFoundError(f"No game folder at {d}")
    f = d / FILE
    f.write_text(hook_text(), "utf-8")
    return f


def uninstall(path: str | Path) -> bool:
    """Remove the hook (and the compiled copy the game made of it)."""
    d = _game_dir(path)
    removed = False
    for name in (FILE, FILE + "c", FILE[:-4] + ".rpyc"):
        f = d / name
        if f.exists():
            try:
                if name == FILE and not f.read_text("utf-8", "replace").startswith(MARKER):
                    continue                    # not ours: never delete a game's file
                f.unlink()
                removed = True
            except OSError:
                pass
    return removed
