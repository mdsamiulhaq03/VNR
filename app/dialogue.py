"""One shape for a line of dialogue, whatever found it.

The game hook, OCR, the game's script files and (later) other readers such as the
clipboard all produce a DialogueEvent; what happens after (speaker rules, voices, History)
doesn't depend on where the line came from. No Qt in here: it can be tested and replayed
without a window.

DialogueSource is what a reader has to offer: start, stop, and "are you live?".
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Callable, Protocol

HOOK, OCR, SCRIPT, CLIPBOARD = "hook", "ocr", "script", "clipboard"


@dataclass(frozen=True)
class Upcoming:
    """A line the game is expected to show next (the hook reads it from the script)."""
    who: str
    text: str
    id: str = ""


@dataclass(frozen=True)
class DialogueEvent:
    text: str
    who: str = ""                  # speaker as the source saw it ("" = narration / unknown)
    source: str = HOOK             # HOOK / OCR / SCRIPT / CLIPBOARD
    id: str = ""                   # the source's own id of the line (script "file:line")
    game: str = ""                 # game name as the game reports it
    dir: str = ""                  # game folder as the game reports it
    ident: str = ""                # the game's own identity (save folder | build name)
    # hook-only facts (False/0 for the other sources)
    how: str = ""                  # where the speaker name came from ("screen", "renpy")
    odd: bool = False              # the game gave no usable name
    dyn: bool = False              # a dynamic character name
    seen: bool = False             # the player has seen this line before
    rollback: bool = False         # the player went back to this line
    ital: bool = False             # the whole line is in italics (an inner thought)
    seq: int = 0
    sid: int = 0
    cmd: int = 0                   # the game's command port (to move it on)
    upcoming: tuple[Upcoming, ...] = ()
    spr: dict | None = None        # hook v9+: the speaker's sprite (tag, attrs, bounds)
    # OCR-only facts
    confidence: float | None = None
    fixed: bool = False            # a misread was corrected by the script

    # ---- builders ----
    @classmethod
    def from_hook(cls, who: str, text: str, line_id: str, extra: dict | None = None
                  ) -> "DialogueEvent":
        """From HookSource's on_line(who, text, id, extra)."""
        e = extra or {}
        up = tuple(Upcoming(str(d.get("who") or ""), str(d.get("what") or ""),
                            str(d.get("id") or ""))
                   for d in e.get("next") or [] if isinstance(d, dict))
        return cls(text=text, who=who or "", source=HOOK, id=line_id or "",
                   game=str(e.get("game") or ""), dir=str(e.get("dir") or ""),
                   ident=str(e.get("ident") or ""), how=str(e.get("how") or ""),
                   odd=bool(e.get("odd")), dyn=bool(e.get("dyn")), seen=bool(e.get("seen")),
                   rollback=bool(e.get("rollback")), ital=bool(e.get("ital")),
                   seq=int(e.get("seq") or 0), sid=int(e.get("sid") or 0),
                   cmd=int(e.get("cmd") or 0), upcoming=up,
                   spr=e.get("spr") if isinstance(e.get("spr"), dict) else None)

    @classmethod
    def from_ocr(cls, who: str, text: str, confidence: float | None = None,
                 fixed: bool = False) -> "DialogueEvent":
        """A read of the screen, after names and misreads have been sorted out."""
        return cls(text=text, who=who or "", source=OCR, confidence=confidence, fixed=fixed)

    @classmethod
    def from_script(cls, line_id: str, who: str, text: str) -> "DialogueEvent":
        """A line known from the game's script files."""
        return cls(text=text, who=who or "", source=SCRIPT, id=line_id)

    @classmethod
    def from_clipboard(cls, text: str) -> "DialogueEvent":
        """Text copied by a reader program (Textractor and the like): no speaker, and an
        id made from the text so the same line twice is the same line."""
        t = " ".join(text.split())
        return cls(text=t, source=CLIPBOARD, id="clip:" + hashlib.sha1(
            t.encode("utf-8")).hexdigest()[:12])

    # ---- the old callback shape ----
    def as_extra(self) -> dict:
        """The `extra` dict the window's hook handler has always taken."""
        d = {"odd": self.odd, "how": self.how, "dyn": self.dyn, "game": self.game,
             "dir": self.dir, "ident": self.ident, "seen": self.seen,
             "rollback": self.rollback, "ital": self.ital, "seq": self.seq,
             "sid": self.sid, "cmd": self.cmd, "spr": self.spr,
             "next": [{"who": u.who, "what": u.text, "id": u.id} for u in self.upcoming]}
        return d


class DialogueSource(Protocol):
    """What a reader of dialogue offers the app."""
    name: str

    def start(self) -> bool: ...

    def stop(self) -> None: ...

    @property
    def live(self) -> bool: ...


EventHandler = Callable[[DialogueEvent], None]


@dataclass
class Dedupe:
    """Drops a line that is the same as the last one (a reader sending it twice)."""
    last: str = field(default="")

    def fresh(self, event: DialogueEvent) -> bool:
        key = event.id or event.text
        if key == self.last:
            return False
        self.last = key
        return True
