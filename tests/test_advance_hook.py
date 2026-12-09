"""Auto-advance from inside the game: VN Reader asks the hook, the hook queues "dismiss"."""
import json
import socket
import textwrap
import time

from app.game_scripts import renpy_hook
from app.sources.hook_source import HookSource


class _FakeRenpy:
    def __init__(self, screens=()):
        self.events, self.screens = [], set(screens)

    def queue_event(self, name, up=False, **kw):
        self.events.append(name)

    def get_screen(self, name):
        return object() if name in self.screens else None

    @staticmethod
    def filter_text_tags(s, allow=None):
        return s

    @staticmethod
    def substitute(s):
        return s

    @staticmethod
    def last_say():
        return type("L", (), {"who": None})()

    @staticmethod
    def get_filename_line():
        return ("game/a.rpy", 7)


def _boot(screens=()):
    """The hook's code running against a fake Ren'Py; returns (globals, renpy, packets
    received by a fake VN Reader, its socket)."""
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(0.5)
    body = textwrap.dedent(renpy_hook.hook_text().split("init 999 python:\n", 1)[1])
    body = body.replace(str(renpy_hook.PORT), str(rx.getsockname()[1]))
    fr = _FakeRenpy(screens)
    cfg = type("C", (), {"all_character_callbacks": [], "periodic_callbacks": [],
                         "name": "G", "save_directory": "G-1"})()
    g = {"renpy": fr, "config": cfg}
    exec(body, g)
    return g, fr, cfg, rx


def _packets(rx):
    out = []
    try:
        while True:
            out.append(json.loads(rx.recvfrom(65536)[0]))
    except socket.timeout:
        return out


def _show_line(cfg):
    cfg.all_character_callbacks[0]("begin", interact=True, what="Hello.")
    cfg.all_character_callbacks[0]("show_done", interact=True, what="Hello.")


def _send(port, msg):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(json.dumps(msg).encode(), ("127.0.0.1", port))
    time.sleep(0.05)


def test_every_packet_announces_the_command_port():
    g, fr, cfg, rx = _boot()
    _show_line(cfg)
    cfg.periodic_callbacks[0]()
    pk = _packets(rx)
    assert pk and all(p["cmd"] and p["cmd"] == pk[0]["cmd"] for p in pk)
    assert pk[0]["cmd"] != renpy_hook.PORT


def test_a_dismiss_for_the_line_on_screen_queues_the_event():
    g, fr, cfg, rx = _boot()
    _show_line(cfg)
    port = _packets(rx)[0]["cmd"]
    _send(port, {"t": "dismiss", "id": "game/a.rpy:7"})
    cfg.periodic_callbacks[0]()
    assert fr.events == ["dismiss"]


def test_a_dismiss_for_a_line_already_gone_does_nothing():
    g, fr, cfg, rx = _boot()
    _show_line(cfg)
    port = _packets(rx)[0]["cmd"]
    _send(port, {"t": "dismiss", "id": "game/a.rpy:6"})          # the game moved on
    cfg.periodic_callbacks[0]()
    assert fr.events == []


def test_a_choice_menu_is_never_dismissed():
    g, fr, cfg, rx = _boot(screens={"choice"})
    _show_line(cfg)
    port = _packets(rx)[0]["cmd"]
    _send(port, {"t": "dismiss", "id": "game/a.rpy:7"})
    cfg.periodic_callbacks[0]()
    assert fr.events == []


def test_junk_on_the_command_port_is_ignored():
    g, fr, cfg, rx = _boot()
    _show_line(cfg)
    port = _packets(rx)[0]["cmd"]
    for junk in (b"\xff\xfe", b"[1]", b'{"t": "launch_missiles"}', b'{"t": "dismiss"}'):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(junk, ("127.0.0.1", port))
    time.sleep(0.05)
    cfg.periodic_callbacks[0]()
    assert fr.events == []


# ---- VN Reader's side ----------------------------------------------------------------
def test_send_dismiss_reaches_a_listening_port_and_needs_a_live_hook():
    hs = HookSource(lambda *a: None, port=0)
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    srv.settimeout(1)
    port = srv.getsockname()[1]
    assert not hs.send_dismiss(port, "a:1")                  # hook not heard from yet
    hs.feed(json.dumps({"t": "hb", "v": 7, "game": "G"}).encode())
    assert hs.send_dismiss(port, "a:1")
    assert json.loads(srv.recv(4096)) == {"t": "dismiss", "id": "a:1"}
    assert not hs.send_dismiss(0, "a:1")                     # no port announced
    srv.close()


def test_the_command_port_comes_through_with_the_line():
    got = []
    hs = HookSource(lambda who, text, lid, extra: got.append(extra), port=0)
    hs.feed(json.dumps({"t": "say", "who": "A", "what": "Hi.", "id": "a:1",
                        "cmd": 51234}).encode())
    assert got[0]["cmd"] == 51234


# ---- the window ----------------------------------------------------------------------
def _ready(win, monkeypatch):
    monkeypatch.setattr(win, "_speak", lambda n, t, h="", shown="": None)
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.character(win.game, "Mila")
    win.cfg.settings.auto_advance = True
    win.cfg.settings.advance_via_hook = True
    win.ocr._running = True
    sent, keys = [], []
    monkeypatch.setattr(win.hook, "send_dismiss",
                        lambda port, lid: (sent.append((port, lid)), True)[1])
    monkeypatch.setattr(win, "_resolve_hwnd", lambda: 1234)
    from app import winapi
    monkeypatch.setattr(winapi, "send_advance", lambda *a, **k: keys.append(a))
    return sent, keys


def test_auto_advance_asks_the_hook_first_and_presses_a_key_only_if_nothing_moves(
        win, monkeypatch):
    sent, keys = _ready(win, monkeypatch)
    win.ADVANCE_FALLBACK_MS = 40
    try:
        win._on_hook_line("Mila", "Hello.", "game/s.rpy:1", {"how": "screen", "cmd": 5555})
        win._advance()
        assert sent == [(5555, "game/s.rpy:1")] and keys == []
        end = time.time() + 2
        while not keys and time.time() < end:               # the game ignored it
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
            time.sleep(0.01)
        assert len(keys) == 1
    finally:
        win.ocr._running = False


def test_no_key_when_the_game_moved_on_by_itself(win, monkeypatch):
    sent, keys = _ready(win, monkeypatch)
    win.ADVANCE_FALLBACK_MS = 60
    from PySide6.QtWidgets import QApplication
    try:
        win._on_hook_line("Mila", "One.", "game/s.rpy:1", {"how": "screen", "cmd": 5555})
        win._advance()
        win._on_hook_line("Mila", "Two.", "game/s.rpy:2", {"how": "screen", "cmd": 5555})
        end = time.time() + 0.4
        while time.time() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        assert keys == []                                    # the new line cancelled it
    finally:
        win.ocr._running = False


def test_the_setting_off_or_an_ocr_line_uses_the_key(win, monkeypatch):
    sent, keys = _ready(win, monkeypatch)
    try:
        win._on_hook_line("Mila", "Hello.", "game/s.rpy:1", {"how": "screen", "cmd": 5555})
        win.cfg.settings.advance_via_hook = False
        win._advance()
        assert sent == [] and len(keys) == 1
        win.cfg.settings.advance_via_hook = True
        win._advance_cmd = None                              # the last line was OCR
        win._advance()
        assert sent == [] and len(keys) == 2
    finally:
        win.ocr._running = False
