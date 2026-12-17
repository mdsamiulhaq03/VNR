"""Receives lines from the VN Reader hook running inside a game (see
app/game_scripts/renpy_hook.py): exact text and speaker, the moment they're shown."""
from __future__ import annotations

import json
import socket
import threading
import time
from typing import Callable

from .. import latency, profiling
from ..dialogue import DialogueEvent
from ..game_scripts.renpy_hook import PORT

LIVE_FOR = 3.0          # s: the hook counts as live this long after its last heartbeat


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _next_lines(raw) -> list[dict]:
    """The lines the game's script reaches next (hook v6+), as {who, what, id}; anything
    malformed is dropped."""
    if not isinstance(raw, list):
        return []
    out = []
    for d in raw[:5]:
        if not isinstance(d, dict):
            continue
        what = " ".join(str(d.get("what") or "").split())
        who = d.get("who") or ""
        if what and isinstance(who, str):
            out.append({"who": who.strip(), "what": what, "id": str(d.get("id") or "")})
    return out


class HookSource:
    def __init__(self, on_line: Callable[..., None],
                 on_live: Callable[[bool], None] = lambda live: None, port: int = PORT):
        # on_line(speaker, text, line id, extra): extra = {"odd": the game gave no usable
        # name, "how": where the name came from}; on_live(True/False) when the hook
        # comes/goes.
        self.on_line = on_line
        self.on_event: Callable[[DialogueEvent], None] | None = None   # optional: the same line as a DialogueEvent
        self.name = "hook"
        self.on_live = on_live
        self.port = port
        self.game = ""                       # config.name reported by the game
        self.dir = ""                        # ...and its folder (config.basedir), hook v5+
        self.ident = ""                      # ...and its save folder|build name (hook v7+)
        self._seen = 0.0
        self._was_live = False
        self._last_id = None
        self._newest: dict[int, int] = {}    # hook session id -> newest packet number seen
        self.stale_dropped = 0               # packets dropped for being old or repeated
        self.version = 0                     # protocol version of the last packet
        self._sock: socket.socket | None = None
        self._stop = False
        self.error = ""
        self._req = 0                        # sprite requests (hook v9+)
        self._waiting: dict[int, list] = {}  # request id -> [Event, reply]
        self._req_lock = threading.Lock()

    @property
    def live(self) -> bool:
        return time.monotonic() - self._seen < LIVE_FOR

    def start(self) -> bool:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("127.0.0.1", self.port))
            s.settimeout(0.5)
        except OSError as e:                 # port taken (a second VN Reader?)
            self.error = str(e)
            return False
        self._sock = s
        threading.Thread(target=self._run, name="hook", daemon=True).start()
        return True

    def stop(self) -> None:
        self._stop = True

    def _run(self) -> None:
        while not self._stop:
            try:
                data, _addr = self._sock.recvfrom(65536)
            except socket.timeout:
                self._check_live()
                continue
            except OSError:
                break
            self.feed(data)
        try:
            self._sock.close()
        except OSError:
            pass

    def feed(self, data: bytes) -> None:
        """Handle one packet (also used by tests)."""
        try:
            msg = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(msg, dict):
            return
        if not self._fresh(msg):
            return
        self._seen = time.monotonic()
        self._check_live()
        if msg.get("t") == "hb":
            self.game = str(msg.get("game") or self.game)
            self.dir = str(msg.get("dir") or "")
            self.ident = str(msg.get("ident") or self.ident)
        elif msg.get("t") == "sprite":
            with self._req_lock:
                w = self._waiting.get(_int(msg.get("req")))
            if w is not None:
                w[1] = msg
                w[0].set()
        elif msg.get("t") == "say":
            text = " ".join(str(msg.get("what") or "").split())
            lid = str(msg.get("id") or "")
            if not text or (lid and lid == self._last_id):
                return                       # {w} pauses send the same line again
            self._last_id = lid
            latency.changed()
            latency.mark("hook")
            if profiling.ON:
                profiling.event("line_in", src="hook", trace=latency.current_id(), id=lid,
                                chars=len(text), next=len(msg.get("next") or []))
            try:
                extra = self._extra(msg)
                who = str(msg.get("who") or "")
                if self.on_event is not None:
                    self.on_event(DialogueEvent.from_hook(who, text, lid, extra))
                self.on_line(who, text, lid, extra)
            except Exception:
                pass

    def _extra(self, msg: dict) -> dict:
        """What a line carries besides who, text and id (the shape the window has always
        been given). An older hook sends less: its game and folder come from its last
        heartbeat."""
        return {"odd": bool(msg.get("odd")), "how": str(msg.get("how") or ""),
                "dyn": bool(msg.get("dyn")),
                # hook v7+: the packet's place in the game's stream, whether the player
                # has seen this line before, and rollback
                "seq": _int(msg.get("seq")), "sid": _int(msg.get("sid")),
                "ident": str(msg.get("ident") or ("" if "game" in msg else self.ident)),
                "cmd": _int(msg.get("cmd")),            # the game's command port
                "ital": bool(msg.get("ital")),          # hook v8+: all in italics
                "seen": bool(msg.get("seen")),
                "rollback": bool(msg.get("rollback")),
                "next": _next_lines(msg.get("next")),   # hook v6+
                # hook v9+: the speaker's sprite (tag, attributes, place on screen)
                "spr": msg.get("spr") if isinstance(msg.get("spr"), dict) else None,
                "game": str(msg.get("game") or self.game or ""),
                "dir": str(msg.get("dir") or ("" if "game" in msg else self.dir))}

    def send_dismiss(self, cmd_port: int, line_id: str) -> bool:
        """Ask the game (at its command port, from the line's packet) to move on from
        this line, as if the player had clicked. False when it can't be asked (no port,
        or the hook isn't live); True only means the request was sent: the game checks the
        line is still the one on screen."""
        if not cmd_port or not self.live:
            return False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(json.dumps({"t": "dismiss", "id": line_id}).encode("utf-8"),
                         ("127.0.0.1", int(cmd_port)))
            return True
        except OSError:
            return False

    def request_sprite(self, cmd_port: int, tag: str, path: str,
                       timeout: float = 1.5) -> tuple[bool, str]:
        """Ask the game (hook v9+) to draw the image shown with `tag` into `path` (a PNG
        in VN Reader's sprite folder). Returns (drawn, error). Waits for the answer, so
        call it off the UI thread."""
        if not cmd_port or not self.live:
            return False, "the game hook isn't running"
        with self._req_lock:
            self._req += 1
            rid = self._req
            w = self._waiting[rid] = [threading.Event(), None]
        try:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.sendto(json.dumps({"t": "sprite", "req": rid, "tag": tag,
                                         "path": str(path)}).encode("utf-8"),
                             ("127.0.0.1", int(cmd_port)))
            except OSError as e:
                return False, str(e)
            if not w[0].wait(timeout):
                return False, "no answer (an older hook, or the game is busy)"
            reply = w[1] or {}
            return bool(reply.get("ok")), str(reply.get("err") or "")
        finally:
            with self._req_lock:
                self._waiting.pop(rid, None)

    def _fresh(self, msg: dict) -> bool:
        """False for a packet that is older than, or the same as, one already handled
        from the same game run (UDP can repeat and reorder). A hook before v7 sends no
        numbers: all of its packets are fresh."""
        self.version = _int(msg.get("v")) or self.version
        sid, seq = _int(msg.get("sid")), _int(msg.get("seq"))
        if not sid or not seq:
            return True
        if seq <= self._newest.get(sid, 0):
            self.stale_dropped += 1
            return False
        if len(self._newest) > 16 and sid not in self._newest:
            self._newest.pop(next(iter(self._newest)))     # forget the oldest game run
        self._newest[sid] = seq
        return True

    def _check_live(self) -> None:
        live = self.live
        if live != self._was_live:
            self._was_live = live
            try:
                self.on_live(live)
            except Exception:
                pass
