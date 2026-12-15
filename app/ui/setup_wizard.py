"""Setup guide: four steps from nothing to hearing a voice.

1 Pick the game window, 2 mark where the name and dialogue appear (for a Ren'Py game:
install the game hook instead, which sends the exact text), 3 check VoiceStudio
(and pick speed / quality), 4 hear a test line. Shown on first launch and from "Setup
guide" on the Read page. Every step can be skipped; nothing here is required.
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import winapi
from ..game_scripts import renpy_hook
from ..game_scripts.detect import detect
from . import theme
from .components import IconLabel, button, label

STEPS = [("Pick your game", "gamepad-2"), ("Mark the text", "crosshair"),
         ("Connect VoiceStudio", "audio-lines"), ("Hear it", "play")]


class _StepRow(QWidget):
    """One step in the left rail: number (or tick) and title."""

    def __init__(self, n: int, title: str):
        super().__init__()
        self.setObjectName("transparent")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(10)
        self.num = QLabel(str(n))
        self.num.setObjectName("stepNum")
        self.num.setAlignment(Qt.AlignCenter)
        self.num.setFixedSize(24, 24)
        lay.addWidget(self.num)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel(title)
        col.addWidget(self.title)
        self.sub = QLabel("")
        self.sub.setObjectName("statusLine")
        self.sub.setProperty("tone", "ok")
        self.sub.hide()
        col.addWidget(self.sub)
        lay.addLayout(col, 1)
        self.n = n

    def set_sub(self, text: str):
        self.sub.setText(text)
        self.sub.setVisible(bool(text))

    def set_state(self, current: bool, done: bool):
        if done:
            self.num.setText("")
            self.num.setPixmap(theme.pixmap("check", "ACCENT_TEXT", 12, 2.5))
        else:
            from PySide6.QtGui import QPixmap
            self.num.setPixmap(QPixmap())
            self.num.setText(str(self.n))
        self.num.setProperty("state", "current" if current else ("done" if done else ""))
        self.title.setObjectName("strong" if current else ("" if done else "muted"))
        for w in (self.num, self.title):
            w.style().unpolish(w)
            w.style().polish(w)


class SetupWizard(QDialog):
    def __init__(self, main):
        super().__init__(main, Qt.Window)
        self.main = main
        self.setWindowTitle("Set up VN Reader")
        self.setMinimumHeight(460)
        self.setFixedWidth(860)              # the same in both themes (it followed the text)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        rail = QWidget()
        rail.setObjectName("navPane")
        rail.setAttribute(Qt.WA_StyledBackground, True)
        rail.setFixedWidth(220)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(16, 22, 12, 16)
        rl.setSpacing(4)
        rl.addWidget(label("Setup", "title"))
        rl.addWidget(label("Four steps, about a minute.", "footnote"))
        rl.addSpacing(14)
        self.rows = [_StepRow(i + 1, t) for i, (t, _ic) in enumerate(STEPS)]
        for r in self.rows:
            rl.addWidget(r)
        rl.addStretch(1)
        root.addWidget(rail)

        right = QVBoxLayout()
        right.setContentsMargins(32, 28, 28, 20)
        right.setSpacing(12)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.b_skip = button("Skip setup", kind="ghost", slot=self._finish)
        bar.addWidget(self.b_skip)
        bar.addStretch(1)
        self.segs = []                              # one bar per step: done / current / to do
        for _ in STEPS:
            sg = QFrame()
            sg.setObjectName("stepSeg")
            sg.setFixedSize(34, 4)
            bar.addWidget(sg, 0, Qt.AlignVCenter)
            sg.hide()                    # (the steps on the left and "STEP n OF 4" say it)
            self.segs.append(sg)
        bar.addSpacing(12)
        self.b_back = button("Back", slot=lambda: self.go(self.stack.currentIndex() - 1))
        self.b_next = button("Continue", kind="primary", slot=self._next)
        self.b_next.setDefault(True)
        bar.addWidget(self.b_back)
        bar.addWidget(self.b_next)
        right.addLayout(bar)
        root.addLayout(right, 1)

        self.stack.addWidget(self._step_game())
        self.stack.addWidget(self._step_areas())
        self.stack.addWidget(self._step_voices())
        self.stack.addWidget(self._step_test())
        self._timer = QTimer(self, interval=1000, timeout=self.refresh)
        self.go(0)

    # ------------------------------------------------------------ pages
    def _page(self, title: str, icon: str, text: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        w.setObjectName("transparent")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        n = getattr(self, "_pages_made", 0) + 1          # pages are built in step order
        self._pages_made = n
        lay.addWidget(label(f"STEP {n} OF {len(STEPS)}", "statLabel"))
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(IconLabel(icon, "ACCENT", 24))
        self._title_lbl = label(title, "pageTitle")     # (the page just built)
        head.addWidget(self._title_lbl, 1)
        lay.addLayout(head)
        self._intro = label(text, "muted", wrap=True)     # (the page just built)
        lay.addWidget(self._intro)
        lay.addSpacing(8)
        return w, lay

    def _status(self) -> QLabel:
        s = label("", "", wrap=True)
        s.setTextFormat(Qt.RichText)
        return s

    def _step_game(self):
        w, lay = self._page("Pick your game", "gamepad-2",
                            "Start the game, then choose its window. VN Reader follows the "
                            "window when it moves, and keeps characters and voices per game.")
        row = QHBoxLayout()
        self.cb_win = QComboBox()
        self.cb_win.setMinimumContentsLength(30)
        self.cb_win.activated.connect(self._win_chosen)
        row.addWidget(self.cb_win, 1)
        row.addWidget(button("Refresh", "refresh-cw", slot=self._fill_windows))
        lay.addLayout(row)
        lay.addWidget(button("Or pick the game's folder…", "folder-open", "ghost",
                             slot=self.main._choose_game_folder), 0, Qt.AlignLeft)
        self.st_game = self._status()
        lay.addWidget(self.st_game)
        lay.addStretch(1)
        return w

    HOOK_WAIT = 60          # s without a heartbeat before marking areas is offered

    def _step_areas(self):
        w, lay = self._page("Mark the text", "crosshair",
                            "Show a line of dialogue in the game. Then draw a box around the "
                            "speaker's name (or press Enter to skip it), and one around the "
                            "dialogue.")
        self.lbl_areas_intro = self._intro
        self.lbl_areas_title = self._title_lbl
        # Ren'Py: the game hook sends the exact text and speaker, no areas needed.
        self.hook_box = QFrame()
        self.hook_box.setObjectName("setupCard")
        hb = QVBoxLayout(self.hook_box)
        hb.setContentsMargins(18, 16, 18, 16)
        hb.setSpacing(8)
        ht = QHBoxLayout()
        ht.addWidget(label("Game hook", "title"))
        rec = label("Recommended", "pill")
        rec.setProperty("tone", "accent")
        ht.addWidget(rec)
        ht.addStretch(1)
        hb.addLayout(ht)
        hb.addWidget(label("Exact text and speaker names, no OCR mistakes; voices made ahead "
                           "from the script. Adds one small file to the game folder.",
                           "muted", wrap=True))
        hrow = QHBoxLayout()
        hrow.setSpacing(8)
        self.b_hook = button("Install game hook", "zap", "primary",
                             tip="Adds one small file (zz_vnreader_hook.rpy) to the game "
                                 "folder. Remove it any time from the game menu.",
                             slot=self._install_hook)
        hrow.addWidget(self.b_hook)
        self.b_hook_areas = button("Mark the areas instead", "crosshair", "ghost",
                                   tip="Read the screen (OCR): works with any game",
                                   slot=lambda: self._show_areas(True))
        hrow.addWidget(self.b_hook_areas)
        hrow.addStretch(1)
        hb.addLayout(hrow)
        self.st_hook = self._status()
        hb.addWidget(self.st_hook)
        from PySide6.QtWidgets import QProgressBar
        self.hook_busy = QProgressBar()              # moving while the game restarts
        self.hook_busy.setRange(0, 0)
        self.hook_busy.setTextVisible(False)
        self.hook_busy.setAccessibleName("Waiting for the game")
        self.hook_busy.hide()
        hb.addWidget(self.hook_busy)
        lay.addWidget(self.hook_box)
        self._hook_wait_from = 0.0
        self._areas_forced = False
        self.areas_box = QFrame()
        self.areas_box.setObjectName("setupCard")
        lay.addWidget(self.areas_box)
        lay = QVBoxLayout(self.areas_box)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        lay.addWidget(label("Mark the areas", "title"))
        lay.addWidget(label("For any game: a box round the name and one round the dialogue, "
                            "read from the screen.", "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(button("Mark name and dialogue", "crosshair", "primary",
                             slot=self.main._pick_areas_sequence))
        row.addWidget(button("Find them for me", "scan-text",
                             tip="This window steps aside, then the game is read after 3 s",
                             slot=self.main._auto_detect_areas))
        row.addStretch(1)
        lay.addLayout(row)
        self.st_areas = self._status()
        lay.addWidget(self.st_areas)
        w.layout().addStretch(1)
        return w

    # ---- the game hook (Ren'Py) ----
    def _game_path(self) -> str:
        info = self.main.cfg.settings.games.get(self.main.game, {})
        return info.get("path", "") or ""

    def is_renpy(self) -> bool:
        info = self.main.cfg.settings.games.get(self.main.game, {})
        if info.get("engine") == "renpy":
            return True
        path = self._game_path()
        try:
            return bool(path) and os.path.isdir(path) and detect(path) == "renpy"
        except Exception:
            return False

    def _hook_installed(self) -> bool:
        path = self._game_path()
        try:
            return bool(path) and renpy_hook.installed(path)
        except Exception:
            return False

    def _install_hook(self):
        if not self._hook_installed():
            self.main._toggle_hook(self.main.game)
        self._hook_wait_from = time.monotonic()
        self.refresh()

    def _show_areas(self, on: bool):
        self._areas_forced = on
        self.refresh()

    def hook_state(self) -> str:
        """'' (not a Ren'Py game), 'install', 'waiting', 'connected' or 'timeout'."""
        if not self.is_renpy():
            return ""
        if getattr(self.main, "_hook_live", False):
            return "connected"
        if not self._hook_installed():
            return "install"
        if not self._hook_wait_from:
            self._hook_wait_from = time.monotonic()
        if time.monotonic() - self._hook_wait_from > self.HOOK_WAIT:
            return "timeout"
        return "waiting"

    def _step_voices(self):
        w, lay = self._page("Connect VoiceStudio", "audio-lines",
                            "VoiceStudio makes the character voices on this PC. Without it "
                            "VN Reader uses the Windows voices.")
        self.st_vs = self._status()
        lay.addWidget(self.st_vs)
        self.b_start_vs = button("Start VoiceStudio", "play",
                                 slot=self.main._start_voicestudio)
        lay.addWidget(self.b_start_vs, 0, Qt.AlignLeft)
        lay.addSpacing(8)
        lay.addWidget(label("Speed and quality", "section"))
        from .settings_view import QUALITY
        self.cb_quality = QComboBox()
        for key, text in QUALITY:
            self.cb_quality.addItem(text, key)
        self.cb_quality.setCurrentIndex(max(0, self.cb_quality.findData(
            self.main.cfg.settings.vs_quality)))
        self.cb_quality.currentIndexChanged.connect(self._quality)
        lay.addWidget(self.cb_quality, 0, Qt.AlignLeft)
        lay.addWidget(label("You can change this later in Settings → Voice.", "footnote"))
        lay.addStretch(1)
        return w

    def _step_test(self):
        w, lay = self._page("Hear it", "play",
                            "Play a test line. If you hear it, you're ready: start reading "
                            "and play the game.")
        # (secondary: "Start reading" below is this page's primary)
        lay.addWidget(button("Play a test line", "play", slot=self._test), 0, Qt.AlignLeft)
        self.st_test = self._status()
        lay.addWidget(self.st_test)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------ actions
    def _fill_windows(self):
        self.cb_win.clear()
        self.cb_win.addItem("Whole screen (no game window)", None)
        t = self.main.cfg.settings.target_window or {}
        sel = 0
        for win in sorted(winapi.list_windows(), key=lambda x: x.title.lower()):
            self.cb_win.addItem(win.label, win)
            if t and win.exe.lower() == (t.get("exe") or "").lower():
                sel = self.cb_win.count() - 1
        if t and not sel:            # followed, but not running: say so (not "Whole screen")
            self.cb_win.addItem(f"{t.get('title') or t.get('exe')}  [{t.get('exe')}]  "
                                "(not running)",
                                winapi.WindowInfo(0, t.get("title", ""), t.get("exe", "")))
            sel = self.cb_win.count() - 1
        self.cb_win.setCurrentIndex(sel)

    def _win_chosen(self, _i):
        self.main._set_target_window(self.cb_win.currentData())
        self.refresh()

    def _quality(self):
        self.main.cfg.settings.vs_quality = self.cb_quality.currentData()
        self.main.cfg.save()
        self.main._vs_changed()

    def _test(self):
        from ..config import NARRATOR
        self.main._preview(NARRATOR)
        self._tested = True
        self.refresh()

    # ------------------------------------------------------------ flow
    def done_steps(self) -> list[bool]:
        s = self.main.cfg.settings
        return [bool(s.target_window),
                bool(self.main.ocr.spec.text) or bool(getattr(self.main, "_hook_live", False)),
                bool(getattr(self.main, "_vs_ok", False)), bool(getattr(self, "_tested", False))]

    def refresh(self):
        done = self.done_steps()
        cur = self.stack.currentIndex()
        for i, r in enumerate(self.rows):
            r.set_state(i == cur, done[i])
        hook = bool(getattr(self.main, "_hook_live", False))
        subs = [self.main.game or "", "game hook" if hook else "areas marked",
                "connected", "heard it"]
        for i, r in enumerate(self.rows):
            r.set_sub(subs[i] if done[i] else "")
        for i, sg in enumerate(getattr(self, "segs", [])):
            sg.setProperty("state", "done" if done[i] else ("current" if i == cur else ""))
            sg.style().unpolish(sg)
            sg.style().polish(sg)
        ok = lambda t: f"{theme.img_tag('check', 'OK')}&nbsp; {t}"      # noqa: E731
        todo = lambda t: f"<span style='color:{theme.TEXT_2}'>{t}</span>"       # noqa: E731
        t = self.main.cfg.settings.target_window or {}
        self.st_game.setText(ok(f"Following {t.get('title') or t.get('exe')}") if done[0]
                             else todo("No window picked yet: the whole screen is read."))
        self.st_areas.setText(ok("Dialogue area set") if self.main.ocr.spec.text
                              else todo("Not marked yet."))
        self._refresh_hook(ok, todo)
        st = self.main.vs_starter
        self.st_vs.setText(ok("VoiceStudio is ready") if done[2] else
                           todo("Starting VoiceStudio…") if st.starting else
                           todo("VoiceStudio isn't running."))
        self.b_start_vs.setVisible(not done[2] and not st.starting)
        self.st_test.setText(ok("Played. Didn't hear it? Check the volume and the "
                                "VoiceStudio status at the bottom of the window.")
                             if done[3] else "")
        last = cur == len(STEPS) - 1
        waiting = cur == 1 and self.hook_state() == "waiting"
        self.b_next.setText("Start reading" if last else
                            "Continue without waiting" if waiting else "Continue")
        self.b_back.setVisible(cur > 0)               # nothing to go back to on step 1

    def _refresh_hook(self, ok, todo):
        """Step 2 for a Ren'Py game: install the hook, restart the game, connected. The
        area buttons appear when the user asks, or after 60 s without the game."""
        state = self.hook_state()
        renpy = bool(state)
        self.hook_box.setVisible(renpy)
        self.rows[1].title.setText("Connect the game" if renpy else STEPS[1][0])
        self.lbl_areas_title.setText("Connect the game" if renpy else STEPS[1][0])
        self.hook_busy.setVisible(state == "waiting")
        self.lbl_areas_intro.setText(
            "This is a Ren'Py game: VN Reader can read every line straight from it, exact "
            "text and speaker, with no screen reading. One small file is added to the "
            "game folder." if renpy else
            "Show a line of dialogue in the game. Then draw a box around the speaker's "
            "name (or press Enter to skip it), and one around the dialogue.")
        self.b_hook.setVisible(state == "install")
        self.b_hook_areas.setVisible(renpy and not self._areas_forced and state != "connected")
        left = max(0, int(self.HOOK_WAIT - (time.monotonic() - self._hook_wait_from)))
        self.st_hook.setText({
            "install": todo("Not installed yet."),
            "waiting": todo(f"Installed. Restart the game now: waiting for it… ({left} s)"),
            "connected": ok("Hook connected: lines come straight from the game"),
            "timeout": todo("No answer from the game yet. Is it restarted? You can also "
                            "mark the areas below (screen reading works with any game)."),
        }.get(state, ""))
        self.areas_box.setVisible(not renpy or self._areas_forced or state == "timeout")

    def go(self, i: int):
        i = max(0, min(len(STEPS) - 1, i))
        self.stack.setCurrentIndex(i)
        if i == 0:
            self._fill_windows()
        self.refresh()

    def _next(self):
        i = self.stack.currentIndex()
        if i < len(STEPS) - 1:
            self.go(i + 1)
        else:
            self._finish()
            if not self.main.ocr.running:
                self.main._toggle_ocr()

    def _finish(self):
        self.main.cfg.settings.setup_done = True
        self.main.cfg.save()
        self.close()

    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()
        self.refresh()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)
