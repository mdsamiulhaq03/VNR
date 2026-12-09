"""Dialogue from the clipboard: the way Textractor, LunaTranslator and similar readers
hand over a game's text. They hook any game (RPG Maker, Tyrano, Unity VNs, ...) and copy
each line they find; this turns each copy into a DialogueEvent.

The text has no speaker, so VN Reader reads it as narration. A reader may send a line
twice, and VN Reader's own copy buttons also use the clipboard: a repeat is dropped, and
nothing is taken while VN Reader itself is the active window.
"""
from __future__ import annotations

import re
import time
from typing import Callable

from ..dialogue import Dedupe, DialogueEvent

LIVE_FOR = 15.0           # s: the source counts as live this long after its last line
MAX_CHARS = 2000          # more than this is not a line of dialogue (a pasted page)
_WORD = re.compile(r"\w", re.UNICODE)


class ClipboardSource:
    name = "clipboard"

    def __init__(self, on_event: Callable[[DialogueEvent], None],
                 is_ours: Callable[[], bool] = lambda: False):
        self.on_event = on_event
        self.is_ours = is_ours               # True while VN Reader's own window is in front
        self.enabled = True
        self.dropped = 0
        self._dedupe = Dedupe()
        self._last_at = 0.0

    # ---- DialogueSource ----
    def start(self) -> bool:
        self.enabled = True
        return True

    def stop(self) -> None:
        self.enabled = False

    @property
    def live(self) -> bool:
        return time.monotonic() - self._last_at < LIVE_FOR if self._last_at else False

    # ---- text in ----
    def feed_text(self, text: str) -> bool:
        """One clipboard change. True when it became a line of dialogue."""
        if not self.enabled or not text:
            return False
        t = " ".join(text.split())
        if not t or len(t) > MAX_CHARS or not _WORD.search(t) or self.is_ours():
            self.dropped += 1
            return False
        ev = DialogueEvent.from_clipboard(t)
        if not self._dedupe.fresh(ev):
            return False
        self._last_at = time.monotonic()
        self.on_event(ev)
        return True


class ClipboardWatcher(ClipboardSource):
    """The same, listening to the real clipboard (Qt; UI thread)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._connected = False

    def start(self) -> bool:
        from PySide6.QtGui import QGuiApplication
        cb = QGuiApplication.clipboard()
        if cb is None:
            return False
        if not self._connected:
            cb.dataChanged.connect(self._changed)
            self._connected = True
        return super().start()

    def _changed(self) -> None:
        if not self.enabled:
            return
        from PySide6.QtGui import QGuiApplication
        try:
            text = QGuiApplication.clipboard().text()
        except RuntimeError:
            return
        self.feed_text(text)
