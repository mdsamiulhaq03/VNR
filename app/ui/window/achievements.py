"""Achievements in the main window: the store (achievements.json), checks in the
background, the counters nothing else records, and the unlock card.

Checks run every 25 lines (as milestones did), once a minute, when a session ends and
when the Achievements page is opened. Each check works everything out again from the
play log and settings (app/achievements/facts.py) and unlocks what's newly met, once."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QTimer

from ...achievements import AchievementStore, build, check, evaluate


class AchievementsMixin:
    def _init_achievements(self):
        path = Path(self.cfg.path).parent / "achievements.json"
        self.ach_store = AchievementStore(path)
        if self.ach_store.load_problem:
            from ... import applog
            applog.log("achievements", self.ach_store.load_problem)
        self._ach_items: list = []
        self._ach_debounce = QTimer(self, singleShot=True, interval=2000,
                                    timeout=self._ach_check)
        self._ach_minute = QTimer(self, interval=60000, timeout=self._ach_tick)
        self._ach_minute.start()
        QTimer.singleShot(3000, self._ach_check)        # history + the first-run summary

    # ---- counters (lines read aloud, clips made, voices heard): called off the UI thread
    def _ach_line_started(self, line) -> None:
        st = getattr(self, "ach_store", None)
        if st is None or not getattr(line, "game", ""):
            return
        st.bump("voiced", line.game)
        ch = getattr(line, "char", None) or {}
        voice = ch.get("voice_override") or ch.get("preset") or ""
        st.add_item("presets_heard", line.game, str(voice))

    def _ach_clip_made(self, engine) -> None:
        st = getattr(self, "ach_store", None)
        if st is not None and engine is getattr(self, "vs", None):
            st.bump("generated", getattr(self, "game", "") or "")

    # ---- checks
    def _ach_soon(self):
        if hasattr(self, "_ach_debounce"):
            self._ach_debounce.start()

    def _ach_tick(self):
        self._ach_check()

    def _check_milestones(self):
        """(The old name, still called every 25 lines.) Titles of what just unlocked."""
        return [p.ach.title for p in self._ach_check()]

    def _ach_facts(self):
        if getattr(self, "clock", None) is not None:      # this session so far, in memory
            self.playlog.put_session(self.clock.game, self.clock.session)
        return build(self.playlog, self.cfg, self.ach_store)

    def _ach_check(self) -> list:
        st = getattr(self, "ach_store", None)
        if st is None:
            return []
        try:
            facts = self._ach_facts()
            new, quiet = check(facts, st, time.time())
            self._ach_items = evaluate(facts, st)
        except Exception as e:                  # never break reading over a badge
            from ... import applog
            applog.log("achievements", f"check failed: {e!r}")
            return []
        st.save()                       # (only when something changed: unlocks, counters)
        if quiet and not new and getattr(self.cfg.settings, "ach_notify", False):
            n = len(quiet)
            what = "from your play history" if st.is_new else "that you'd already earned"
            self._toast(f"{n} achievement{'s' if n != 1 else ''} unlocked {what}",
                        action=("View", self._ach_open_page))
            st.is_new = False
        if new:
            self._ach_announce(new)
        view = getattr(self, "achievements_view", None)
        if view is not None and view.isVisible():
            view.refresh()
        return new

    def _ach_provider(self):
        if not self._ach_items:
            try:
                self._ach_items = evaluate(self._ach_facts(), self.ach_store)
            except Exception:
                self._ach_items = []
        return self._ach_items, self.ach_store.tracked_since

    # ---- the unlock card
    def _ach_announce(self, items: list):
        s = self.cfg.settings
        if not getattr(s, "ach_notify", False):
            self.ach_store.mark_seen(p.key for p in items)
            return
        if self.isMinimized() and not self._ach_game_rect():
            names = ", ".join(p.ach.title for p in items[:3])
            more = f" +{len(items) - 3}" if len(items) > 3 else ""
            if hasattr(self, "tray"):
                self.tray.notify(f"Achievement unlocked: {names}{more}")
            self.ach_store.mark_seen(p.key for p in items)
            return
        self._ach_card().push(items)

    def _ach_game_rect(self):
        if not getattr(self.cfg.settings, "ach_over_game", True):
            return None
        try:
            return self._game_rect_logical()
        except Exception:
            return None

    def _ach_anchor(self):
        """Where the card goes: VN Reader's window when it's in front, else the game."""
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            return self.frameGeometry()
        r = self._ach_game_rect()
        if r is not None:
            return r
        if self.isVisible() and not self.isMinimized():
            return self.frameGeometry()
        return None

    def _ach_card(self):
        card = getattr(self, "_ach_unlock_card", None)
        if card is None:
            from ..achievement_toast import UnlockCard
            card = self._ach_unlock_card = UnlockCard(
                self._ach_anchor, self._ach_open, lambda keys: self.ach_store.mark_seen(keys))
        return card

    def _ach_open_page(self):
        view = getattr(self, "achievements_view", None)
        if view is None:
            return
        if self.isMinimized() or not self.isVisible():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self.tabs.setCurrentWidget(view)

    def _ach_open(self, key: str):
        self._ach_open_page()
        view = getattr(self, "achievements_view", None)
        if view is not None:
            view.refresh()
            view.show_detail(key)

    def _ach_close(self):
        card = getattr(self, "_ach_unlock_card", None)
        if card is not None:
            card.dismiss_all()
            card.close()
        st = getattr(self, "ach_store", None)
        if st is not None:
            st.save()
