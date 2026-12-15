from __future__ import annotations

import copy
import os
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu,
                               QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter,
                               QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from .. import applog, emotion, latency, perf, voices, winapi
from ..skip_gate import SkipGate
from ..game_scripts import renpy_hook
from ..game_scripts.renpy_script import Learned, Matcher
from ..playtime import PlayClock, PlayLog, fmt_duration
from ..sources.hook_source import HookSource
from ..audio.player import Player
from ..config import NARRATOR, Config
from ..hotkeys import HotkeyManager
from ..sources import ocr_filter, preprocess
from ..sources.capture import Capturer, CaptureSpec, frac_to_rect, rect_to_frac
from ..sources.ocr_source import OcrOptions, OcrSource, make_ocr
from ..speech_queue import SpeechQueue
from ..text_clean import split_sentences
from ..tts.sapi_fallback import SapiEngine
from ..tts.voicestudio import VoiceStudioEngine
from ..vs_launcher import AutoStarter
from ..voice_bank import VoiceBank
from ..voice_prep import VoicePrep
from . import theme
from .characters_view import CharactersView
from .components import (Avatar, Banner, CollapsibleSection, ColorDot, Dialog, ElidedLabel,
                         Popover, SearchField, SegmentedControl, StatusChip, button, chip,
                         icon_button, label, section, set_tone)
from .dashboard import (AreaPreview, CastList, EdgeBar, StartSteps, LevelMeter, ProgressEdge, ReadingLabel,
                        StatsLabel, Toast, Transcript, fade_in, match_sentence,
                        sentence_html, stats_chips)
from .shell import FadeStack, GameTile, Page, Sidebar, StatusSegment, TabsAdapter, ToolRow
from .stage import (ControlPill, DialogueBox, NameTag, ReadProgress, SentenceWave,
                    StageBackdrop, StagePortrait, VoiceConsole)
from .fixups_view import FixupsView
from .history_view import HistoryView
from .presets_view import PresetsView
from .region_picker import RegionPicker
from .screenshot_view import ScreenshotView, images_from_mime
from .settings_view import QUALITY_STEPS, SettingsView
from .settings_view import SECTIONS as _SETTINGS_SECTIONS
from .games_view import GamesView
from .tray import Tray


class Bridge(QObject):
    """Thread -> UI signals."""
    lines = Signal(list, list, object)       # OCR lines, their boxes, name-area read
    candidate = Signal(list, list, object)   # same, first (unconfirmed) read: prefetch
    preview = Signal(object, list, object)   # captured image, line boxes, name image
    status = Signal(str)
    vs_started = Signal(str, bool)   # what starting VoiceStudio did, by hand?
    tags = Signal(list)              # VoiceStudio expression tags
    line_done = Signal()             # a line finished playing
    voices = Signal(list, list)      # VoiceStudio profiles, SAPI voices
    health = Signal(bool)
    voice_ready = Signal(str)        # voice key
    shot = Signal(object, object, str)   # screenshot image, ShotResult, error
    detected = Signal(object, object, str, str)   # name rect, text rect, name read, error
    moods_ready = Signal(str)                     # character whose mood voices are ready
    latency = Signal(float)                       # seconds from text on screen to voice
    hook_line = Signal(str, str, str, object)     # speaker, text, line id, extra (game hook)
    hook_named = Signal(str, str, str, object)    # same, the name read from the screen (OCR)
    hook_live = Signal(bool)                      # the game hook started / stopped talking
    faces_found = Signal(str, object, object, bool)   # speaker, face crops (PIL), error, auto
    portrait_ready = Signal(str, object, object)      # speaker, pipeline outcome, request
    script_ready = Signal(str, object)            # game, its Matcher (or None)
    prep_plan = Signal(str, object)               # game, voice_prep.plan() result
    prep_progress = Signal(int, int)              # main-cast voices made, of how many
    ai_cast_done = Signal(str, object)            # game, AI casting result (see window/ai.py)
    ai_cast_progress = Signal(int, int, int, str)  # gen, done, total, provider label
    ai_profile = Signal(object, object, str, int)  # dialog, profile, error, lines


def _physical_to_logical(region: list[int]) -> QRect:
    l, t, w, h = region
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio()
        pl, pt = g.left(), g.top()
        if pl <= l < pl + g.width() * dpr and pt <= t < pt + g.height() * dpr:
            return QRect(int(pl + (l - pl) / dpr), int(pt + (t - pt) / dpr),
                         int(w / dpr), int(h / dpr))
    return QRect(l, t, w, h)


class AreaFlash(QWidget):
    """Briefly outlines the reading area on screen so you can see where it is."""

    def __init__(self, region: list[int], color: QColor):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.color = color
        self.setGeometry(_physical_to_logical(region).adjusted(-3, -3, 3, 3))
        QTimer.singleShot(1500, self.close)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setPen(QPen(self.color, 3))
        p.drawRect(self.rect().adjusted(1, 1, -2, -2))


class CountdownBadge(QWidget):
    """"Auto-detect in 3…" at the top of the screen. Clicks go through to the game."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.text = ""
        g = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(g.left() + g.width() // 2 - 260, g.top() + 24, 520, 64)

    def set_text(self, text: str):
        self.text = text
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        dark = theme.PALETTES["dark"]              # over the game: dark in either theme
        bg = QColor(dark["PANEL"])
        bg.setAlpha(225)
        p.setBrush(bg)
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
        p.setPen(QColor(dark["TEXT"]))             # (theme.TEXT was dark-on-dark in light)
        f = p.font()
        f.setPointSizeF(13)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, self.text)


from .window.common import asset_path, iso_lang  # noqa: E402,F401
from .window.floating import FloatingMixin  # noqa: E402
from .window.games import GamesMixin  # noqa: E402
from .window.reading import ReadingMixin  # noqa: E402
from .window.voices import VoicesMixin  # noqa: E402
from .window.ai import AiMixin  # noqa: E402


class MainWindow(ReadingMixin, GamesMixin, VoicesMixin, AiMixin, FloatingMixin,
                 QMainWindow):
    def __init__(self, config: Config):
        super().__init__()
        self.cfg = config
        s = config.settings
        self.setWindowTitle("VN Reader")
        self.resize(1180, 760)
        self.setMinimumSize(900, 600)
        self.game = s.ocr_profile
        self._flashes: list[QWidget] = []
        self._hwnd = 0
        self._vs_profiles: list = []
        self._sapi_voices: list = []
        self._cleaned_legacy = False

        self.bridge = Bridge()
        self.bridge.lines.connect(self._on_lines)
        self.bridge.candidate.connect(self._on_candidate)
        self.bridge.preview.connect(lambda img, boxes, name_img:
                                    self.preview.set_frame(img, boxes, name_img))
        self.bridge.tags.connect(lambda t: setattr(self.queue, "expression_tags", set(t)))
        self.bridge.status.connect(self._set_status)
        self.bridge.vs_started.connect(self._on_vs_started)
        self.bridge.voices.connect(self._on_voices)
        self.bridge.health.connect(self._on_health)
        self._ready_timer = QTimer(self, singleShot=True, interval=150,
                                   timeout=self._refresh_ready)
        self.bridge.voice_ready.connect(lambda _k: self._ready_timer.start())
        self.bridge.detected.connect(self._on_detected)

        self.player = Player()
        # Follow Windows' default sound output (speakers <-> headphones) while running.
        from ..audio.devices import DeviceWatcher
        self.audio_watch = DeviceWatcher(self.player.reopen)   # (the player's method: no
        self.audio_watch.start()                                #  cycle through the window)
        self.player.volume = 0.0 if s.muted else s.volume
        self.player.on_start = latency.audio_started      # timing log (latency.log)
        latency.on_result = lambda total, _text: self.bridge.latency.emit(total)
        self.bridge.latency.connect(self._on_latency)
        self.vs = VoiceStudioEngine(s.voicestudio_url, s.voicestudio_api_key)
        self.vs.num_step = QUALITY_STEPS.get(s.vs_quality)
        self.vs.model = s.vs_model.strip() or "tts-1"
        self.vs_starter = AutoStarter()
        self._vs_autostart_armed = True        # start VoiceStudio if it's off at launch
        self.sapi = SapiEngine()
        self.bank = VoiceBank(self.cfg, self.vs, on_status=self.bridge.status.emit,
                              on_ready=self.bridge.voice_ready.emit)
        # (the Bridge's own emit, not a window method: no reference cycle)
        self.prep = VoicePrep(self.bank, on_status=self.bridge.status.emit,
                              on_progress=self.bridge.prep_progress.emit)
        self.bridge.prep_progress.connect(self._on_prep_progress)
        self._ahead_token = 0                  # bumped per game line: old guesses go stale
        self.queue = SpeechQueue(self.vs, self.sapi, self.player,
                                 speed_getter=lambda: self.cfg.settings.speed,
                                 on_status=self.bridge.status.emit, bank=self.bank)
        self.queue.expressive = lambda: self.cfg.settings.expressive
        self.queue.emotion_voices = lambda: self.cfg.settings.emotion_voices
        self.queue.emotion_on = lambda line: self.cfg.emotion_on(line.game, line.speaker)
        self.queue.vocalize = lambda: self.cfg.settings.vocalize
        self.queue.shape_text = lambda: self.cfg.settings.shape_prosody
        self.queue.strength = lambda: self.cfg.settings.emotion_strength
        self.queue.quick_steps = self._quick_steps
        self.queue.on_done = lambda _line: self.bridge.line_done.emit()
        self.queue.on_start = lambda line: self.playlog.mark_heard(line.game, *line.heard)
        self.queue.fallback_mode = lambda: self.cfg.settings.vs_fallback
        self.queue.is_pinned = self._is_main_voice
        self.queue.on_timing = lambda uid, stage, ms: perf.timing(
            uid, stage, ms, queue=self.vs.queued, dropped=self.queue.dropped)
        self.bridge.line_done.connect(self._schedule_advance)
        self._mood_demo: list = []                    # Cast → Moods: lines still to play
        self.bridge.line_done.connect(self._next_mood)
        self.bridge.moods_ready.connect(self._start_mood_demo)
        self._advance_token = 0
        self.ocr = OcrSource(self.bridge.lines.emit, on_status=self.bridge.status.emit,
                             on_preview=self.bridge.preview.emit,
                             on_candidate=self.bridge.candidate.emit)

        # Play time + per-game history (Games tab), kept next to settings.json.
        self.playlog = PlayLog(Path(self.cfg.path).parent / "playlog.json")
        problems = [m for m in (getattr(self.cfg, "load_problem", ""),
                                self.playlog.load_problem) if m]
        for m in problems:                   # a damaged file: say so (a copy was kept)
            applog.warn("app", m)
        if problems:
            QTimer.singleShot(1500, lambda: self._toast(" ".join(problems), theme.WARN))
        # Settings → "Extra daily backup": one zip a day in another folder (another drive).
        self._daily_timer = QTimer(self)
        self._daily_timer.setInterval(3600 * 1000)
        self._daily_timer.timeout.connect(self._daily_backup)
        self._daily_timer.start()
        QTimer.singleShot(90 * 1000, self._daily_backup)
        self.clock: PlayClock | None = None
        self._line_source = "ocr"          # where the line being handled came from
        self._line_fixed = False           # ...and whether the script corrected the OCR
        # Text straight from the game: the Ren'Py hook, or the script files + OCR.
        self._matcher: Matcher | None = None
        self._matcher_game = ""
        self._learned = Learned()          # names/[variables] the script leaves open
        self._hook_live = False
        self.hook = HookSource(self.bridge.hook_line.emit, self.bridge.hook_live.emit,
                               port=int(os.environ.get("VNR_HOOK_PORT") or renpy_hook.PORT))
        self.bridge.hook_line.connect(self._on_hook_line)
        from ..sources.clipboard_source import ClipboardWatcher
        self.clipboard = ClipboardWatcher(self._on_clipboard_event,
                                          is_ours=lambda: self.isActiveWindow())
        self.clipboard.start()               # (ignored unless a game's text source is Clipboard)
        self.bridge.hook_named.connect(self._on_hook_named)
        self.bridge.faces_found.connect(self._on_faces_found)
        self.bridge.portrait_ready.connect(self._on_portrait_ready)
        self.bridge.hook_live.connect(self._on_hook_live)
        self.bridge.script_ready.connect(self._on_script_ready)
        self.bridge.prep_plan.connect(self._on_prep_plan)
        self.bridge.ai_cast_done.connect(self._on_ai_cast_done)
        self.bridge.ai_cast_progress.connect(self._on_ai_cast_progress)
        self.bridge.ai_profile.connect(self._on_ai_profile)
        self.hook.start()

        self._build_ui()
        self._refresh_windows()
        self._refresh_recent()
        self._apply_capture()
        self._apply_ocr_options()
        self._refresh_voices()

        self._quitting = False
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = Tray(self, asset_path("vnr.png"))
            QApplication.instance().setQuitOnLastWindowClosed(False)
            self._apply_tray()
        self.settings_view.tray_changed.connect(self._apply_tray)
        self.settings_view.start_vs_requested.connect(self._start_voicestudio)
        self.settings_view.test_line_requested.connect(
            lambda: self._preview(getattr(self, "_test_speaker", NARRATOR)))
        self.settings_view.prepare_ahead_changed.connect(self._prepare_ahead_changed)
        self._build_chat_head()
        self._build_subtitles()
        self.settings_view.chat_head_changed.connect(self._apply_chat_head)
        self.settings_view.emotion_changed.connect(self._emotion_changed)
        self.settings_view.ai_recast.connect(self._ai_recast_game)
        self.chars.set_emotion_master(self.cfg.emotion_on(self.game))
        self.hotkeys = HotkeyManager(int(self.winId()))
        self._apply_hotkeys()

        self._health_timer = QTimer(self, interval=5000, timeout=self._check_health)
        self._health_timer.start()
        self._check_health()
        self._speak_timer = QTimer(self, interval=200, timeout=self._update_speaking)
        self._speak_timer.start()
        self._auto_paused = False        # paused by us because the game isn't in front
        self._was_paused = False         # ...and whether the voice was paused already
        self._away_timer = QTimer(self, interval=250, timeout=self._check_away)
        self._away_timer.start()
        self._init_skip_and_perf()

    # ================================================================== UI
    def _build_ui(self):
        s = self.cfg.settings
        root = QWidget()
        root.setObjectName("page")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- sidebar
        self.sidebar = Sidebar(asset_path("vnr.png"))
        outer.addWidget(self.sidebar)
        self.stack = FadeStack()
        outer.addWidget(self.stack, 1)

        # Five pages (Screenshot is a tab of Read, Fix-ups a tab of Cast). The shortcuts
        # keep their old numbers, so Ctrl+2 / Ctrl+5 still open Screenshot / Fix-ups.
        nav = [("book-open", "Read", "Ctrl+1"), ("users", "Cast", "Ctrl+3"),
               ("audio-lines", "Voices", "Ctrl+4"), ("history", "History", "Ctrl+6"),
               ("gamepad-2", "Games", "Ctrl+7")]
        for ic, text, sc in nav:
            self.sidebar.add(ic, text, sc)

        # The current game: a cover tile on top of the rail; it opens the game switcher.
        self.game_tile = GameTile()
        self.game_tile.clicked.connect(self._open_game_switcher)
        self.sidebar.top.addWidget(self.game_tile, 0, Qt.AlignHCenter)
        # The games list behind the switcher (also the Screenshot page's game menu).
        # Never shown: the switcher draws it.
        self.cb_recent = QComboBox(root)
        self.cb_recent.setAccessibleName("Current game")
        self.cb_recent.activated.connect(self._recent_chosen)
        self.cb_recent.currentIndexChanged.connect(lambda _i: self._game_tip())
        self.cb_recent.hide()
        self.sidebar.add("settings", "Settings", "Ctrl+,", bottom=True)
        # The reading state is shown once, in the status bar (click it to start / stop),
        # and as the dot on the game tile.
        self._reading_look = None
        self._update_reading_state()

        # ---- pages
        # Screenshot reading lives on the Read page (a tab beside the transcript).
        self.shots = ScreenshotView(lambda: self.game)
        self.shots.read_request.connect(self._read_screenshot)
        self.shots.replay.connect(self._speak)
        self.shots.fixup_requested.connect(self._fixup_from_screenshot)
        self.shots.game_chip_clicked.connect(self._pick_game_menu)
        self.bridge.shot.connect(self._on_shot)
        self.bridge.line_done.connect(self._shot_spoken)
        self.read_page = self._build_read_page()

        self.chars = CharactersView(s.cast_group)
        self.chars.status_of = self._voice_status
        self.chars.moods_of = lambda n: list(self._mood_states(n).values())
        self.chars.set_sources(s.presets, [], [])
        self.chars.changed.connect(self._char_changed)
        self.chars.voice_chosen.connect(self._char_voice)
        self.chars.pick_voice.connect(self._pick_voice)
        self.chars.role_changed.connect(self._char_role)
        self.chars.group_changed.connect(self._cast_group_changed)
        self.chars.gender_changed.connect(self._char_gender)
        self.chars.reroll.connect(self._char_reroll)
        self.chars.preview.connect(self._preview)
        self.chars.preview_moods.connect(self._preview_moods)
        self.chars.preview_mood.connect(self._preview_mood)
        self.chars.recast_all.connect(self._ai_recast_game)
        self.chars.reassign_all.connect(self._reassign_all)
        self.chars.refresh.connect(self._refresh_voices)
        self.chars.menu.connect(self._char_menu)
        self.chars.merge_tagged.connect(self._merge_tagged)
        self.chars.retry.connect(self._char_retry)
        self.chars.card_built.connect(self._card_status)
        self.chars.main_toggled.connect(self._toggle_main_cast)
        self.chars.portrait.connect(self._char_portrait)
        self.chars.recast_ai.connect(self._ai_recast_char)
        self.chars.edit_profile.connect(self._edit_profile)
        self.chars.use_suggestion.connect(self._ai_use_suggestion)
        self.chars.dismiss_suggestion.connect(self._ai_dismiss_suggestion)
        self.chars.voice_from_profile.connect(self._voice_from_profile)
        from . import characters_view as _cv
        _cv.PORTRAIT_BASE = self.cfg.path.parent
        chars_page = Page("Cast")
        self.chars_page = chars_page
        chars_row = ToolRow()                     # (empty: the tools sit in the header)
        chars_row.hide()
        cast_tools = QWidget()
        cast_tools.setObjectName("transparent")
        ctl = QHBoxLayout(cast_tools)
        ctl.setContentsMargins(0, 0, 0, 0)
        ctl.setSpacing(8)

        class _Row:                               # install_toolbar's header.add(...)
            @staticmethod
            def add(*ws):
                for w in ws:
                    if w is not None:
                        ctl.addWidget(w)
        self.chars.install_toolbar(_Row)
        self.cast_tools = cast_tools

        self.presets_view = PresetsView()
        self.presets_view.changed.connect(self._preset_changed)
        self.presets_view.undo.connect(self._preset_undo)
        self.presets_view.reroll.connect(self._preset_reroll)
        self.presets_view.preview.connect(self._preset_preview)
        self.presets_view.preview_text.connect(self._preset_preview)
        self.presets_view.retry.connect(self._preset_retry)
        self.presets_view.open_character.connect(
            lambda n: self._show_cast_character(self.game, n))
        self.presets_view.duplicate.connect(self._preset_duplicate)
        self.presets_view.delete.connect(self._preset_remove)       # from this game only
        self.presets_view.restore.connect(self._preset_restore)
        self.presets_view.remove_many.connect(self._presets_remove)
        self.presets_view.used_filter_changed.connect(self._preset_used_filter)
        self.presets_view.set_used_mode(s.voices_used_filter)
        self.presets_view.add.connect(self._preset_add)
        self.presets_view.make_from_character.connect(self._voice_from_profile)
        self.presets_view.reset.connect(self._preset_reset)
        self.presets_view.favorite.connect(self._preset_favorite)
        self.presets_view.use_for.connect(self._preset_use_for)
        self.presets_view.vs_preview.connect(self._vs_preview)
        self.presets_view.vs_use_for.connect(self._vs_use_for)
        self.presets_view.vs_refresh.connect(self._refresh_voices)
        self.presets_view.prepare.connect(self._preset_prepare)
        self.presets_view.preview_kind.connect(self._preset_preview_kind)
        self.presets_view.ref_script.connect(self._preset_ref_script)
        self.presets_view.ref_action.connect(self._preset_ref_action)
        self.presets_view.sort_changed.connect(self._preset_sort)
        self.presets_view.assign.connect(self._preset_assign)
        self.presets_view.hear_for.connect(self._preset_hear_for)
        self.presets_view.cast_needed.connect(self._cast_the_needed)
        self.presets_view.mood_states_of = self._preset_mood_states
        self.presets_view.set_sort(s.preset_sort)
        self.chars.md.selected.connect(self._cast_selection_changed)
        self.presets_view.set_favorites(s.favorite_presets)
        voices_page = Page("Voices")
        self.presets_view.install_toolbar(voices_page.header)
        voices_page.set_body(self.presets_view)

        self.fixups = FixupsView(self.cfg, lambda: self.game,
                                 lambda: self.lbl_text.selectedText())
        self.fixups.speak = lambda text: self._speak(NARRATOR, text)   # "Hear it"
        self.fixups.learned_undo = self._unlearn
        # Cast page: Characters | Fix-ups (word fixes are about how the cast is read)
        fix_row = ToolRow()
        self.fixups.install_toolbar(fix_row)
        self.cast_stack = QStackedWidget()
        for row, view in ((chars_row, self.chars), (fix_row, self.fixups)):
            box = QWidget()
            box.setObjectName("transparent")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(0)
            bl.addWidget(row)
            bl.addWidget(view, 1)
            self.cast_stack.addWidget(box)
        self.cast_tabs = SegmentedControl([("chars", "Characters"), ("fixups", "Fix-ups")],
                                          "chars")
        self.cast_tabs.setToolTip("Characters (Ctrl+3) or word fix-ups (Ctrl+5)")
        self.cast_tabs.changed.connect(
            lambda k: (self.cast_stack.setCurrentIndex(1 if k == "fixups" else 0),
                       self.cast_tools.setVisible(k != "fixups")))
        # The canvas: Characters | Fix-ups beside the title; the tools at the right.
        hl = chars_page.header.actions
        hl.setStretch(0, 0)
        hl.insertSpacing(1, 16)
        hl.insertWidget(2, self.cast_tabs, 0, Qt.AlignVCenter)
        hl.insertStretch(3, 1)
        chars_page.header.add(self.cast_tools)
        chars_page.set_body(self.cast_stack)

        self.history = HistoryView()
        self.history.replay_requested.connect(self._speak)
        self.history.line_action.connect(self._line_action)
        self.history.quote_note.connect(self._quote_note)
        self.history.quote_delete.connect(self._quote_delete)
        self.history.notify = lambda msg, undo: self._toast(msg, action=("Undo", undo))
        self.history.set_bookmarks(self.cfg.settings.bookmarks)
        self.bridge.line_done.connect(self.history.on_line_done)    # Play all: next line
        hist_page = Page("History")
        self.history.game_name = self.game or ""
        self.history.install_toolbar(hist_page.header)
        hist_page.set_body(self.history)

        self.settings_view = SettingsView(self.cfg, self._grab_text_now, self._run_test_ocr,
                                          self._set_status)
        sv = self.settings_view
        sv.flush_data = lambda: self.playlog.save(force=True)
        sv.cache_info = lambda: (self.queue._cache_bytes, len(self.queue._cache))
        sv.cache_clear = self.queue.clear_cache
        sv.cache_budget = lambda mb: setattr(self.queue, "cache_budget", mb * 1024 * 1024)
        sv.diagnostics = self._diagnostics
        sv.save_report = self._save_report
        sv.restart = self._restart
        self.queue.cache_budget = int(self.cfg.settings.audio_cache_mb or 24) * 1024 * 1024
        disk_root = Path(self.cfg.path).parent / "audiocache"
        self.queue.set_disk_limit(int(self.cfg.settings.disk_cache_mb), disk_root)
        sv.disk_cache_limit = lambda mb: self.queue.set_disk_limit(mb, disk_root)
        sv.disk_cache_info = lambda: self.queue.disk.info() if self.queue.disk else (0, 0)
        sv.disk_cache_clear = lambda: self.queue.disk and self.queue.disk.clear()
        sv.refresh_cache_label()
        sv.refresh_disk_label()
        self.settings_view.ocr_options_changed.connect(self._apply_ocr_options)
        self.settings_view.hotkeys_changed.connect(self._apply_hotkeys)
        self.settings_view.voicestudio_changed.connect(self._vs_changed)
        self.settings_view.accent_changed.connect(self._accent_changed)
        self.settings_view.theme_changed.connect(self._set_theme)
        self.settings_view.float_style_changed.connect(self._set_float_style)
        self.settings_view.subtitles_changed.connect(self._apply_subtitles)
        self.settings_view.appearance_changed.connect(self._apply_appearance)
        self.settings_view.names_changed.connect(
            lambda on: (self.cb_names.blockSignals(True), self.cb_names.setChecked(on),
                        self.cb_names.blockSignals(False)))
        settings_page = Page("Settings")
        settings_page.set_body(self.settings_view)
        settings_page.header.hide()            # (the section list carries the "Settings" title)

        self.games_view = GamesView(self.cfg, self.playlog,
                                    lambda g, n: self._voice_label(n, g))
        self.games_view.continue_requested.connect(self._continue_game)
        self.games_view.folder_requested.connect(self._game_folder_dialog)
        self.games_view.hook_requested.connect(self._toggle_hook)
        self.games_view.hook_names_requested.connect(self._set_hook_name_ocr)
        self.games_view.character_requested.connect(self._show_cast_character)
        self.games_view.preview_requested.connect(lambda g, n: self._preview(n, g))
        self.games_view.delete_requested.connect(self._delete_game)
        self.games_view.play_requested.connect(self._launch_game)
        self.games_view.add_requested.connect(self._choose_game_folder)
        self.games_view.rename_requested.connect(self._rename_game)
        self.games_view.merge_requested.connect(lambda g: self._merge_game(g))
        games_page = Page("Games")
        games_page.set_body(self.games_view)
        games_page.header.hide()               # (the list column carries the "Games" title)
        self.games_page = games_page

        pages = [self.read_page, chars_page, voices_page, hist_page, games_page, settings_page]
        for p in pages:
            self.stack.addWidget(p)
        self.tabs = TabsAdapter(self.stack, self.sidebar, pages, {})
        self.tabs._widgets = {}
        self.tabs.register(self.read_body, 0, inner=(self.read_stack, 0))
        self.tabs.register(self.shots, 0, inner=(self.read_stack, 1))
        self.tabs.register(self.chars, 1, inner=(self.cast_stack, 0))
        self.tabs.register(self.fixups, 1, inner=(self.cast_stack, 1))
        self.read_stack.currentChanged.connect(self._read_tab_shown)
        self.cast_stack.currentChanged.connect(
            lambda i: self.cast_tabs.set_value("fixups" if i == 1 else "chars"))
        for content, i in ((self.presets_view, 2), (self.history, 3), (self.games_view, 4),
                           (self.settings_view, 5)):
            self.tabs.register(content, i)
        self.sidebar.page_requested.connect(self.tabs.setCurrentIndex)
        self.tabs.setCurrentIndex(0)
        self.tabs.currentChanged.connect(
            lambda _i: self.tabs.currentWidget() is self.games_view
            and self._games_open())
        QTimer.singleShot(4000, lambda: self._games_open(idle=True))   # built while idle

        # Keyboard: pages (the old numbers), sidebar, inspector, start/stop, setup.
        for key, attr in self.PAGE_KEYS:
            QShortcut(QKeySequence(key), self,
                      activated=lambda a=attr: self.tabs.setCurrentWidget(getattr(self, a)))
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self.sidebar.toggle)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self._toggle_inspector)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._toggle_ocr)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self._open_setup)
        QShortcut(QKeySequence("F1"), self, activated=self._show_shortcuts)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self._open_palette)
        QShortcut(QKeySequence("F12"), self, activated=self._toggle_focus_mode)
        QShortcut(QKeySequence("Ctrl+Shift+M"), self, activated=self._toggle_mini_player)
        self.sidebar.collapse_toggled.connect(self._sidebar_toggled)
        self.sidebar.set_compact(bool(s.sidebar_collapsed))

        self.setCentralWidget(root)
        root.setFocusPolicy(Qt.ClickFocus)       # nothing shows a focus ring until Tab
        if theme.notifier is not None:
            theme.notifier.changed.connect(self._on_theme_changed)
        self._build_status_bar()
        self.lbl_keys = self.st_keys
        self.st_keys.setCursor(Qt.PointingHandCursor)
        self.st_keys.setToolTip("All keyboard shortcuts (F1)")
        self.st_keys.mousePressEvent = lambda e: self._show_shortcuts()
        self.toast = Toast(root)
        self._build_setup_dialog()
        self._load_game(self.game)
        self._reload_presets()
        self._apply_reading_size()
        # First launch (nothing set up yet): the setup guide.
        if (not s.setup_done and not s.target_window and not self.ocr.spec.text
                and not os.environ.get("VNR_NO_SETUP_GUIDE")):
            QTimer.singleShot(700, self._open_setup_guide)

    def _open_setup_guide(self):
        from .setup_wizard import SetupWizard
        if getattr(self, "_guide", None) is None:
            self._guide = SetupWizard(self)
        self._guide.go(0)
        self._guide.show()
        self._guide.raise_()
        self._guide.activateWindow()

    def _build_status_bar(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(True)
        self.st_state = StatusSegment(dot=True)
        self.st_game = StatusSegment("gamepad-2")
        self.st_ocr = StatusSegment("scan-text")
        self.st_src = StatusSegment("book-open")
        self.st_vs = StatusSegment(dot=True)
        # How it's going: OCR confidence, delay from the line appearing to the voice,
        # lines waiting for VoiceStudio (only the parts that apply right now)
        self.st_stats = StatusSegment("gauge")
        self.st_stats.hide()
        # Left: state, game, OCR engine, text source (+ VoiceStudio). Middle: one activity
        # message, elided on a word, full text in its tooltip. Right: hotkey hints, hidden
        # whole when they don't fit (never clipped).
        self.st_msg = ElidedLabel("")
        self.st_keys = QLabel("")
        for w in (self.st_state, self.st_game, self.st_ocr, self.st_src, self.st_vs,
                  self.st_stats):
            sb.addWidget(w)
        self.st_game.text.setMaximumWidth(200)
        self.st_vs.text.setMaximumWidth(170)
        sb.addWidget(self.st_msg, 1)
        sb.addPermanentWidget(self.st_keys)
        self._msg_tone = ""
        self.st_state.set_clickable(True)
        self.st_state.clicked.connect(lambda _pos: self._toggle_ocr())
        self.st_state.setAccessibleName("Reading status: click to start or stop reading")
        self._reading_look = None                  # paint the state segment now it exists
        self._update_reading_state()
        self.st_vs.set("VoiceStudio…", "TEXT_3")
        self.st_vs.set_clickable(True)
        self.st_vs.clicked.connect(self._vs_menu)
        self._vs_ok = False

    def _sidebar_toggled(self, compact: bool):
        self.cfg.settings.sidebar_collapsed = compact
        self.cfg.save()

    # ---- appearance ----
    def _set_theme(self, pref: str):
        """Light / Dark / System: saved, applied at once (cross-fade, no restart)."""
        if pref not in theme.MODES:
            return
        self.cfg.settings.theme = pref
        self.cfg.save()
        theme.set_mode(pref)
        if hasattr(self, "settings_view") and hasattr(self.settings_view, "seg_theme"):
            self.settings_view.seg_theme.set_value(pref)

    def _apply_appearance(self):
        """Accent colour, reading text size, density, reduce motion: applied at once."""
        s = self.cfg.settings
        theme.set_prefs(accent=s.accent_color, read_px=s.read_font_px, density=s.density,
                        reduce_motion=s.reduce_motion, follow_windows_motion=True)
        theme.restyle()
        self._apply_reading_size()

    def _apply_reading_size(self):
        if not hasattr(self, "lbl_text"):
            return
        self.lbl_text.ensurePolished()
        self.lbl_text.setMaximumWidth(self.lbl_text.measure())
        px = max(12, round(theme.FS_BASE * theme.FS_READ / 21))
        for v in (self.transcript, getattr(self.history, "list", None)):
            if v is not None:
                v.font_px = px
                v.doItemsLayout()

    def _on_theme_changed(self, _mode: str):
        """Things built from colour values (rich text) are rebuilt in the new theme."""
        self._update_checklist()
        self._update_timer()
        self._reading_look = None
        self._update_reading_state()
        if hasattr(self, "_last_shown"):
            self._show_line(*self._last_shown)

    # ---- reading status: sidebar pill + status bar dot ----
    def _reading_state(self) -> tuple[str, str, bool]:
        """(label, colour role, pulse): grey stopped, green reading, amber paused /
        working, red error (the last status message was an error)."""
        if not getattr(self, "ocr", None) or not self.ocr.running:
            state = ("Stopped", "TEXT_3", False)
        elif getattr(self.player, "paused", False) or getattr(self, "_auto_paused", False):
            state = ("Paused", "WARN", False)
        else:
            state = ("Reading", "OK", True)
        tone = getattr(self, "_msg_tone", "")
        if tone == "error":
            return state[0], "DANGER", False
        if tone == "working" and state[0] == "Reading":
            return state[0], "WARN", True
        return state

    def _update_reading_state(self):
        if not hasattr(self, "st_state"):
            return
        text, role, pulse = self._reading_state()
        if hasattr(self, "preview"):
            self.preview.set_idle(text == "Stopped")
        self._update_start_steps()
        look = (text, role, pulse, theme.MODE)
        if look == self._reading_look:
            return
        self._reading_look = look
        key = self.cfg.settings.hotkeys.get("toggle", "")
        tip = (f"{text}: click to {'stop' if text != 'Stopped' else 'start'} reading"
               + (f" ({key})" if key else ""))
        self.st_state.set(text, theme.resolve(role), pulse=pulse, tip=tip)
        if hasattr(self, "game_tile"):
            self.game_tile.set_dot("" if text == "Stopped" else role)

    def _daily_backup(self):
        """Today's backup zip in the extra backup folder, if one is set (off the UI
        thread). Not after a damaged start: that day's data may be incomplete."""
        dest = (self.cfg.settings.extra_backup_dir or "").strip()
        if not dest or getattr(self.cfg, "untrusted", False) or                 getattr(self.playlog, "untrusted", False):
            return
        from .. import backup
        self.playlog.save(force=True)
        self.cfg.save()
        folder = Path(self.cfg.path).parent

        def work():
            if backup.daily_copy(folder, Path(dest)) is None and                     not (Path(dest) / f"{backup.DAILY_PREFIX}"
                                       f"{time.strftime('%Y-%m-%d')}.zip").exists():
                applog.warn("app", f"couldn't write the daily backup to {dest}")
        threading.Thread(target=work, name="daily-backup", daemon=True).start()

    def _game_tip(self):
        i = self.cb_recent.currentIndex()
        details = self.cb_recent.itemData(i, Qt.ToolTipRole) if i >= 0 else ""
        self.cb_recent.setToolTip(f"{details}\nSwitch game: restores its window, reading "
                                  "areas and characters" if details else "Switch game")
        if hasattr(self, "game_tile"):
            name = self.cb_recent.itemData(i) if i >= 0 else None
            cover = self._cover_file(name) if name else None
            self.game_tile.set_game(name or "", cover)
            if hasattr(self, "stage_bg"):
                self.stage_bg.set_cover(cover)

    def _correct_mood(self):
        """The mood chip on the Read stage: the line's "Wrong mood…" menu."""
        last = getattr(self, "_last_shown", None)
        if last:
            self._line_action("mood", last[5] or last[0], last[1])   # (a group's name)

    def _line_speaker(self) -> tuple[str, str]:
        """(the voice's name, the name shown) of the line on the stage ("" when none)."""
        last = getattr(self, "_last_shown", None)
        if not last:
            return "", ""
        return last[0], (last[5] or last[0])

    def _line_chip(self, which: str):
        """The dialogue box's chips: the voice (every voice, the current one ticked) or
        the speaker's volume next to the others."""
        name, _shown = self._line_speaker()
        if not name:
            return
        btn = self.btn_line_voice if which == "voice" else self.btn_line_vol
        at = btn.mapToGlobal(QPoint(0, btn.height() + 4))
        if which == "voice":
            self._cast_voice_menu(name, at)
            return
        from .characters_view import VOLUMES
        cur = float(self.cfg.character(self.game, name).get("volume") or 1.0)
        m = QMenu(self)
        for v in VOLUMES:
            a = m.addAction("Normal (100%)" if v == 1.0 else f"{int(v * 100)}%",
                            lambda v=v: (self._char_changed(name, {"volume": v}),
                                         self._sync_line_chips()))
            a.setCheckable(True)
            a.setChecked(abs(v - cur) < 1e-6)
        m.exec(at)

    def _sync_line_chips(self):
        name, _shown = self._line_speaker()
        if not name or not hasattr(self, "btn_line_voice"):
            return
        rec = self.cfg.character(self.game, name)
        ov = rec.get("voice_override")
        design = self.cfg.design(self.game, name)
        voice = ov.split(":", 1)[-1] if ov else (
            design.get("label") if rec.get("preset") else "Custom voice")
        self.btn_line_voice.setText(voice or "Voice")
        self.btn_line_voice.setVisible(bool(voice))
        vol = int(round(float(rec.get("volume") or 1.0) * 100))
        self.btn_line_vol.setText(f"{vol}%")
        self.btn_line_vol.setAccessibleName(f"{name}'s volume, {vol} percent")
        self.btn_line_vol.show()

    def _line_quick(self, action: str):
        """The dialogue box's icons: save as a quote, copy, the speaker's face, Fix text."""
        _name, shown = self._line_speaker()
        text = getattr(self, "_shown_text", "") or ""
        if not text:
            return
        if action == "face":
            self._grab_speaker_face()
        elif action == "retake":
            n = self.queue.retake()
            self._set_status(f"Making a new take of this line (take {n + 1})" if n else
                             "Nothing to make again yet: no line has been spoken")
        else:
            self._line_action(action, shown, text)

    def _skip_line(self):
        """Stop this line's voice and send the game its "next line" key (the same key
        and click as auto-advance), whether or not auto-advance is on."""
        self.queue.stop()
        if not self.ocr.running:
            return
        if self._advance_by_hook():
            return
        s = self.cfg.settings
        hwnd = self._resolve_hwnd()
        if not hwnd:
            self._set_status("Skip: pick the game window in Setup so I know where to press")
            return
        click = None
        if s.advance_key == "click":
            rect = self._screen_rect()
            cl = winapi.client_rect_screen(hwnd)
            click = ((rect[0] + rect[2] // 2 - cl[0], rect[1] + rect[3] // 2 - cl[1])
                     if rect else (cl[2] // 2, int(cl[3] * 0.85)))
        winapi.send_advance(hwnd, s.advance_key, click)

    def _text_size_menu(self):
        """Aa on the control pill: the reading text size (Settings › Appearance too)."""
        s = self.cfg.settings
        m = QMenu(self)
        for px, name in ((18, "Small"), (21, "Medium"), (24, "Large"), (26, "Larger"),
                         (30, "Largest")):
            a = m.addAction(f"{name}  ({px} px)", lambda px=px: self._set_read_size(px))
            a.setCheckable(True)
            a.setChecked(int(s.read_font_px) == px)
        b = self.pill_size
        m.exec(b.mapToGlobal(QPoint(0, -m.sizeHint().height() - 6)))

    def _set_read_size(self, px: int):
        self.cfg.settings.read_font_px = int(px)
        self.cfg.save()
        self._apply_appearance()
        sv = getattr(self, "settings_view", None)
        if sv is not None and hasattr(sv, "sync_read_size"):
            sv.sync_read_size(px)

    def _update_read_progress(self):
        """The Read header: script lines seen of the game's script, percent, time left at
        this game's reading speed. Hidden while nothing is known."""
        w = getattr(self, "read_progress", None)
        if w is None:
            return
        from ..playtime import lines_per_hour
        from .games_view import read_percent
        g = self.game
        seen = self.playlog.seen_count(g) if g else 0
        total = int(self.playlog.game(g).get("script_lines") or 0) if g else 0
        pct = read_percent(seen, total) if total else None
        if not seen:
            w.hide()
            return
        rest, tip = "", f"{seen:,} lines seen"
        if pct is not None:
            rec = self.playlog.records(g)
            speed = lines_per_hour(rec["lines"], rec["total"])
            left = ""
            if speed:
                hours = max(0.0, (total - seen) / speed)
                left = f" · ≈ {hours:.0f} h left" if hours >= 1 else \
                    f" · ≈ {max(1, int(hours * 60))} m left"
            rest = f"{pct:.0f}%{left}"
            tip = f"{seen:,} of {total:,} script lines seen" + (
                f"; about {left[5:]} at your pace" if left else "")
        w.set(f"Line {seen:,}", (pct / 100) if pct is not None else None, rest, tip)
        w.show()

    def _update_line_meta(self):
        """The dialogue box's last row: voice delay, whose voice, how the speaker was
        found, the next line's state."""
        if not hasattr(self, "line_meta") or not getattr(self, "_last_shown", None):
            return
        lat = getattr(self, "_last_latency", None)
        self.meta_time.setText(f"{lat:.1f} s to voice" if lat else "")
        self.meta_time.setVisible(bool(lat))
        voice = self.btn_line_voice.text() if hasattr(self, "btn_line_voice") else ""
        engine = "Windows voice" if self.queue.prefer_sapi else "OmniVoice"
        self.meta_voice.setText(f"{engine} · {voice}" if voice else engine)
        live = getattr(self, "_hook_live", False)
        self.meta_who.setText("Speaker: game hook" if live else "Speaker: name area")
        items = list(getattr(self, "up_next", []) or [])
        nxt = items[0].get("state") if items else ""
        text, tone = {"ready": ("Next line ready", "ok"),
                      "queued": ("Next line making…", "warn"),
                      "no voice": ("Next line: making the voice", "warn"),
                      "failed": ("Next line failed", "danger")}.get(nxt, ("", ""))
        self.meta_next.setText(text)
        if self.meta_next.property("tone") != tone:
            set_tone(self.meta_next, tone)
        self.line_meta.show()

    def _update_console(self):
        """The Voice console (every 200 ms; it only reads, and repaints on change)."""
        self._update_line_meta()
        c = getattr(self, "console", None)
        if c is None or not c.isVisible():
            return
        if getattr(self, "_vs_ok", False):
            c.set_source("Engine ready", "ok",
                         self.st_vs.toolTip() if hasattr(self, "st_vs") else None)
        elif self.queue.prefer_sapi:
            c.set_source("Windows voices", "warn")
        elif getattr(self, "ocr", None) is not None and self.ocr.running:
            c.set_source("Engine offline", "danger")
        else:
            c.set_source("Stopped", "")
        c.set_timing(latency.last_marks, latency.history)
        chars = self.cfg.characters(self.game)
        c.set_up_next(list(getattr(self, "up_next", []) or []),
                      lambda n: theme.char_colour(chars.get(n)) if n in chars else "")
        self._update_session_tiles()

    def _update_session_tiles(self):
        c = self.console
        clock = getattr(self, "clock", None)
        sess = clock.session if clock is not None else None
        secs = float(sess.seconds) if sess is not None else 0.0
        mins = int(secs // 60)
        t = (f"{mins // 60}h {mins % 60:02d}m" if mins >= 60 else f"{mins}m") if secs else "–"
        n = int(sess.lines) if sess is not None else 0
        hist = list(sess.delays) if sess is not None else []
        ahead = (f"{100 * sum(1 for v in hist if v < 0.5) / len(hist):.0f}%"
                 if hist else "–")
        c.set_session(t, f"{n:,}" if n else "–", ahead,
                      "Lines whose voice started within half a second (made ahead)")

    def _cover_file(self, game: str) -> str | None:
        from pathlib import Path
        from .. import covers
        try:
            got = covers.cached(Path(self.cfg.path).parent, game)
        except Exception:
            got = None
        return str(got) if got else None

    def _open_game_switcher(self):
        """The game tile: the current game, the others, Game setup and All games."""
        from .game_switcher import GameItem, GameSwitcher
        tips = {self.cb_recent.itemData(i): self.cb_recent.itemData(i, Qt.ToolTipRole)
                for i in range(self.cb_recent.count())}
        items = [GameItem(n, self._cover_file(n), float(info.get("last_played") or 0),
                          tips.get(n) or "")
                 for n, info in self.cfg.recent_games()]
        cur = next((g for g in items if g.name == self.game), None)
        text, role, _pulse = self._reading_state()
        hook = bool(self.cfg.game_info(self.game).get("hook")) if self.game else False
        status = (f"{text}{' · game hook' if hook else ''}", role)

        def pick(name: str):
            i = self.cb_recent.findData(name)
            if i >= 0:
                self.cb_recent.setCurrentIndex(i)
                self._recent_chosen(i)
        sw = GameSwitcher(self, cur, status, items, pick=pick,
                          play=lambda: self._launch_game(),
                          more=lambda _p: self._game_menu(self.game_tile),
                          setup=self._open_setup,
                          all_games=lambda: self.tabs.setCurrentWidget(self.games_view))
        sw.popup_at(self.game_tile)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: self.centralWidget() and self.centralWidget().setFocus())

    def resizeEvent(self, e):
        """Narrow windows: collapse the sidebar to icons and drop secondary text, so the
        toolbar and transport never clip. The user's own sidebar choice is kept."""
        super().resizeEvent(e)
        if not hasattr(self, "sidebar"):
            return
        w = self.width()
        narrow = w < 1060
        want = bool(self.cfg.settings.sidebar_collapsed) or narrow
        if self.sidebar.compact != want:
            self.sidebar.set_compact(want)
        self._fit_console(w)
        self._fit_status_keys()
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.move(self.toast.target())

    def _fit_status_keys(self):
        """Hotkey hints show only when the whole line fits next to the message."""
        if not hasattr(self, "st_keys"):
            return
        sb = self.statusBar()
        need = self.st_keys.sizeHint().width()
        used = sum(w.sizeHint().width() for w in (self.st_state, self.st_game, self.st_ocr,
                                                   self.st_src, self.st_vs) if w.isVisible())
        fits = sb.width() - used - need - 40 >= 220      # leave the message some room
        if self.st_keys.isVisible() != fits:
            self.st_keys.setVisible(fits)

    def _game_menu(self, anchor):
        m = QMenu(self)
        m.addAction(theme.icon("play", "TEXT_2", active="ON_ACCENT"), "Play game", self._launch_game)
        m.addSeparator()
        m.addAction(theme.icon("settings", "TEXT_2", active="ON_ACCENT"), "Game setup…   Ctrl+Shift+S",
                    self._open_setup)
        m.addAction(theme.icon("scan-text", "TEXT_2", active="ON_ACCENT"), "Auto-detect name + dialogue areas",
                    self._auto_detect_areas)
        m.addAction(theme.icon("crosshair", "TEXT_2", active="ON_ACCENT"), "Pick name + dialogue areas   F6",
                    self._pick_areas_sequence)
        m.addSeparator()
        m.addAction(theme.icon("folder-open", "TEXT_2", active="ON_ACCENT"), "Game folder (read its script)…",
                    self._choose_game_folder)
        m.addAction(theme.icon("square-pen", "TEXT_2", active="ON_ACCENT"), "Rename game…", self._rename_game)
        info = self.cfg.game_info(self.game)
        if info.get("engine") == "renpy" and info.get("path"):
            on = renpy_hook.installed(info["path"])
            m.addAction(theme.icon("x" if on else "zap", "TEXT_2", active="ON_ACCENT"),
                        "Remove game hook" if on else "Install game hook (exact text, no OCR)",
                        lambda: self._toggle_hook(self.game))
        src = m.addMenu(theme.icon("book-open", "TEXT_2", active="ON_ACCENT"), "Text source")
        cur = info.get("text_source", "auto")
        for key, text in (("auto", "Automatic (game hook → script → OCR)"),
                          ("hook", "Game hook only (never OCR)"),
                          ("files", "Script files + OCR (ignore the hook)"),
                          ("clipboard", "Clipboard (Textractor and similar)"),
                          ("ocr", "OCR only")):
            a = src.addAction(text, lambda k=key: self._set_text_source(self.game, k))
            a.setCheckable(True)
            a.setChecked(cur == key)
        nm = m.addAction(theme.icon("scan-text", "TEXT_2", active="ON_ACCENT"),
                         "Speaker names from the name area (OCR)")
        nm.setCheckable(True)
        nm.setChecked(bool(info.get("hook_name_ocr")))
        nm.setToolTip("For a game whose hook shows everyone as the narrator: read each "
                      "speaker's name from the name area on screen (blank = narrator)")
        nm.toggled.connect(lambda on: self._set_hook_name_ocr(self.game, on))
        emo = m.addMenu(theme.icon("sparkles", "TEXT_2", active="ON_ACCENT"), "Emotion")
        cur_e = info.get("emotion")
        for key, text in ((None, "Use the setting (Settings > Voices)"),
                          (True, "On for this game"), (False, "Off for this game")):
            a = emo.addAction(text, lambda k=key: self._set_game_emotion(self.game, k))
            a.setCheckable(True)
            a.setChecked(cur_e is key)
        ie = m.addAction(theme.icon("sparkles", "TEXT_2", active="ON_ACCENT"),
                         "Inner thoughts: softer, with an echo")
        ie.setCheckable(True)
        ie.setChecked(info.get("inner_effect", True) is not False)
        ie.setToolTip("Thoughts (in brackets, \"(thinking)\", or all in italics) sound like "
                      "an inner voice")
        ie.toggled.connect(lambda on: self._set_inner_effect(self.game, on))
        hp = m.addMenu(theme.icon("eye", "TEXT_2", active="ON_ACCENT"), "Lines heard before")
        cur_h = info.get("heard_policy", "read")
        for key, text in (("read", "Read them like any other line"),
                          ("fast", "Read them faster"),
                          ("skip", "Skip them (move on without reading)")):
            a = hp.addAction(text, lambda k=key: self._set_heard_policy(self.game, k))
            a.setCheckable(True)
            a.setChecked(cur_h == key)
        m.addSeparator()
        m.addAction(theme.icon("copy", "TEXT_2", active="ON_ACCENT"),
                    "Copy settings from another game…",
                    lambda: self._copy_prefs_from(self.game))
        m.addAction(theme.icon("history", "TEXT_2", active="ON_ACCENT"),
                    "Where I stopped…", lambda: self._where_stopped(self.game))
        m.addAction(theme.icon("audio-lines", "TEXT_2", active="ON_ACCENT"),
                    "Prepare every voice now", lambda: self._rehearse_cast(self.game))
        m.addSeparator()
        m.addAction(theme.icon("file-down", "TEXT_2", active="ON_ACCENT"),
                    "Share this game's cast…", lambda: self._export_cast(self.game))
        m.addAction(theme.icon("download", "TEXT_2", active="ON_ACCENT"),
                    "Add a cast file…", lambda: self._import_cast(self.game))
        m.addSeparator()
        m.addAction(theme.icon("trash-2", "DANGER", active="ON_ACCENT"), "Delete this game…", self._delete_game)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _set_game_emotion(self, game: str, value):
        """Per-game Emotion override (None = Settings decides). Next line on."""
        g = self.cfg.settings.games.setdefault(game, {})
        if value is None:
            g.pop("emotion", None)
        else:
            g["emotion"] = bool(value)
        self.cfg.save()
        self._emotion_changed()

    def _toggle_emotion(self):
        """Command palette "Toggle emotion": flips what applies to this game."""
        on = not self.cfg.emotion_on(self.game)
        if "emotion" in (self.cfg.settings.games.get(self.game) or {}):
            self._set_game_emotion(self.game, on)
        else:
            self.settings_view.set_emotion(on)          # emits emotion_changed

    def _emotion_changed(self, _on=None):
        on = self.cfg.emotion_on(self.game)
        self.chars.set_emotion_master(on)
        self._toast("Emotion on: moods change the voice" if on else
                    "Emotion off: every line uses the neutral voice (from the next line)")

    # ------------------------------------------------------------ Read page
    def _build_read_page(self) -> QWidget:
        s = self.cfg.settings
        page = Page(self.game)
        # Header: "Now reading", the full game title, stats and play time under it.
        self.lbl_game = page.header.title
        page.header.head.insertWidget(1, label("NOW READING", "overline"))
        # Where you are in the story (script lines seen, percent, time left at your pace)
        hl = page.header.actions
        hl.setStretch(0, 0)
        self.read_progress = ReadProgress()
        hl.insertSpacing(1, 18)
        hl.insertWidget(2, self.read_progress, 0, Qt.AlignVCenter)
        hl.insertStretch(3, 1)
        self.read_progress.hide()
        sub = QWidget()
        sub.setObjectName("transparent")
        sl = QHBoxLayout(sub)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        self.lbl_stats = StatsLabel()
        self.lbl_timer = ElidedLabel("", "pageSubtitle")
        sl.addWidget(self.lbl_stats)
        sl.addWidget(self.lbl_timer)
        sl.addStretch(1)
        page.header.set_subtitle_widget(sub)
        sub.hide()                                 # (stats: Games page; kept for its data)
        # One toolbar: Start reading (the only primary button), the reading switches, then
        # the area / setup / inspector icons.
        self.btn_ocr = QPushButton()
        self.btn_ocr.setObjectName("primary")
        self.btn_ocr.setCursor(Qt.PointingHandCursor)
        self.btn_ocr.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)   # never squeezed
        self.btn_ocr.clicked.connect(self._toggle_ocr)
        self.cb_auto = QCheckBox("Auto-advance")
        self.cb_auto.setToolTip("When a line has been read, go to the next one automatically "
                                "(F7). Key and delay: Settings → Auto-advance.")
        self.cb_auto.setChecked(s.auto_advance)
        self.cb_auto.toggled.connect(self._auto_toggled)
        self.cb_names = QCheckBox("Speak names")
        self.cb_names.setToolTip("On: “Luna.” is said before Luna's line. "
                                 "Off: only the dialogue is spoken.")
        self.cb_names.setChecked(s.read_names)
        self.cb_names.toggled.connect(self._read_names_toggled)
        areas_key = s.hotkeys.get("areas", "") or "no hotkey"
        self.btn_areas = icon_button("crosshair", f"Mark the name and dialogue areas   "
                                     f"{areas_key}", self._pick_areas_sequence)
        self.btn_detect = icon_button("scan-text", "Find the areas for me: this window "
                                      "minimizes, then the game is read after 3 seconds "
                                      "(have a line of dialogue on screen)",
                                      self._auto_detect_areas)
        self.btn_setup = icon_button("settings", "Game setup: window, profile, language, "
                                     "areas   Ctrl+Shift+S", self._open_setup)
        self.btn_inspector = icon_button("panel-right", "Side panel: playback, areas, cast"
                                         "   Ctrl+I", self._toggle_inspector, checkable=True)
        self.btn_inspector.setChecked(s.inspector_open)
        tucked = QWidget(page)                    # (kept: their state and shortcuts)
        tucked.hide()
        tk = QHBoxLayout(tucked)
        for w in (self.cb_names, self.btn_detect, self.btn_areas, self.btn_setup,
                  self.btn_inspector):
            tk.addWidget(w)
        self.btn_transcript = button("Transcript", "list", "ghost", checkable=True,
                                     tip="The lines so far, with search   Ctrl+T",
                                     slot=lambda: self._toggle_transcript())
        self.btn_read_more = icon_button("ellipsis", "Speak names, areas, game setup, "
                                         "side panel")
        self.btn_read_more.clicked.connect(self._read_menu)
        # Where the text comes from, in view while reading (the status bar says it too):
        # game hook live / waiting, script + OCR, OCR.
        self.src_pill = StatusChip("")
        self.src_pill.setAccessibleName("Text source")
        page.header.add(self.btn_ocr, self.btn_transcript, self.btn_read_more)
        page.header._groups["primary"].insertWidget(0, self.src_pill, 0, Qt.AlignVCenter)

        # ---- body: workspace | side panel
        self.read_split = QSplitter(Qt.Horizontal)
        self.read_split.setChildrenCollapsible(False)
        self.read_split.setObjectName("plainSplit")
        self.read_split.setHandleWidth(1)
        self.read_body = self.read_split
        page.set_body(self.read_split)

        # The stage (design AB 1): the game's cover, blurred, behind everything on this
        # side; the speaker's big portrait beside the line in a VN dialogue box.
        ws = StageBackdrop()
        self.stage_bg = ws
        wl = QVBoxLayout(ws)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        live = QWidget()
        live.setObjectName("stageLayer")
        ll = QVBoxLayout(live)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        # The line being read: the name tag in the speaker's colour on the box's top
        # edge, the mood as a chip, the line in reading type (~70 characters wide) and
        # a waveform cut into the line's sentences.
        now = QWidget()
        now.setObjectName("stageLayer")
        nl = QVBoxLayout(now)
        nl.setContentsMargins(28, 20, 28, 8)
        nl.setSpacing(0)
        card = DialogueBox()
        self.now_card = card
        self.speaker_edge = EdgeBar(card)          # (the colour is on the tag and border now)
        self.speaker_edge.hide()
        card.installEventFilter(self)
        cl = QVBoxLayout(card)
        self._card_lay = cl
        cl.setContentsMargins(18, 0, 14, 16)
        cl.setSpacing(10)
        who = QHBoxLayout()
        who.setSpacing(14)
        self.av = Avatar(NARRATOR, 48)             # (kept for its state; the portrait shows)
        self.av.hide()
        who.addWidget(self.av)
        wv = QVBoxLayout()
        wv.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_speaker = NameTag("Nobody yet")
        top.addWidget(self.lbl_speaker)
        # The mood: a chip beside the name tag; a click corrects it ("Wrong mood…").
        mood_keep = QWidget(card)                 # (mood_pill keeps the plain mood text)
        mood_keep.hide()
        self.mood_pill = label("", "pill", )
        self.mood_pill.setParent(mood_keep)
        self.mood_btn = QPushButton("")
        self.mood_btn.setObjectName("moodChip")
        self.mood_btn.setCursor(Qt.PointingHandCursor)
        self.mood_btn.setToolTip("The mood this line is read in: click to correct it")
        self.mood_btn.clicked.connect(self._correct_mood)
        self.mood_btn.hide()
        top.addWidget(self.mood_btn)
        # Shown while the player skips: lines are logged, not read aloud.
        self.skip_pill = label("Skipping…", "pill")
        self.skip_pill.setProperty("tone", "warn")
        self.skip_pill.setToolTip("Lines are changing faster than you can read them: they "
                                  "go to the transcript and History but aren't read "
                                  "aloud. Reading resumes on the first line that stays.")
        self.skip_pill.hide()
        top.addWidget(self.skip_pill)
        # The speaker's voice (a dropdown: every voice) and their volume, as chips.
        self.btn_line_voice = QPushButton("")
        self.btn_line_voice.setObjectName("tagChip")
        self.btn_line_voice.setCursor(Qt.PointingHandCursor)
        self.btn_line_voice.setLayoutDirection(Qt.RightToLeft)     # the chevron after
        self.btn_line_voice.setIcon(theme.icon("chevron-down", "TEXT_SOFT", 12))
        self.btn_line_voice.setIconSize(QSize(12, 12))
        self.btn_line_voice.setToolTip("This character's voice: pick another")
        self.btn_line_voice.clicked.connect(lambda: self._line_chip("voice"))
        self.btn_line_voice.hide()
        top.addWidget(self.btn_line_voice)
        self.btn_line_vol = QPushButton("")
        self.btn_line_vol.setObjectName("tagChip")
        self.btn_line_vol.setCursor(Qt.PointingHandCursor)
        self.btn_line_vol.setIcon(theme.icon("volume-1", "TEXT_SOFT", 12))
        self.btn_line_vol.setIconSize(QSize(12, 12))
        self.btn_line_vol.setToolTip("This character's volume, next to the others")
        self.btn_line_vol.clicked.connect(lambda: self._line_chip("volume"))
        self.btn_line_vol.hide()
        top.addWidget(self.btn_line_vol)
        top.addStretch(1)
        wv.addLayout(top)
        # The voice is named under the portrait; this label keeps the full description
        # (the Voices page preview writes to it too).
        self.lbl_voice = ElidedLabel("", "pill")
        self.lbl_voice.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.lbl_voice.hide()
        wv.addWidget(self.lbl_voice)
        who.addLayout(wv, 1)
        self.meter = LevelMeter()                  # (the waveform shows the level now)
        self.meter.hide()
        who.addWidget(self.meter, 0, Qt.AlignVCenter)
        cl.addLayout(who)
        # The line before (dim) on the left, the line's quick actions on the right.
        row2 = QHBoxLayout()
        row2.setSpacing(2)
        self.lbl_prev = ElidedLabel("", "prevLine")
        self.lbl_prev.setTextFormat(Qt.RichText)
        row2.addWidget(self.lbl_prev, 1)
        self.line_actions = QWidget()
        self.line_actions.setObjectName("transparent")
        la = QHBoxLayout(self.line_actions)
        la.setContentsMargins(0, 0, 0, 0)
        la.setSpacing(2)
        for icon, tip, act in (("refresh-cw", "Make this line's voice again (a new take; "
                                              "the voice stays the same)", "retake"),
                               ("star", "Save as a quote (History → Quotes)", "bookmark"),
                               ("copy", "Copy the line", "copy"),
                               ("camera", "Take the speaker's face from the game screen",
                                "face")):
            b = icon_button(icon, tip, lambda _=False, a=act: self._line_quick(a), size=15)
            b.setObjectName("lineAction")
            la.addWidget(b)
        fix = QPushButton("Fix text")
        fix.setObjectName("lineActionText")
        fix.setCursor(Qt.PointingHandCursor)
        fix.setToolTip("A word read wrong: add a pronunciation fix-up")
        fix.clicked.connect(lambda: self._line_quick("fix"))
        la.addWidget(fix)
        self.line_actions.hide()
        row2.addWidget(self.line_actions, 0, Qt.AlignVCenter)
        cl.addLayout(row2)
        self.lbl_text = ReadingLabel("Pick your game, press F6 in the game to mark the name "
                                     "and dialogue, then start reading.")
        self.lbl_text.setMinimumHeight(64)
        self.lbl_text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.ensurePolished()
        self.lbl_text.ensurePolished()             # the reading font, then its measure
        self.lbl_text.setMaximumWidth(self.lbl_text.measure())
        line_row = QHBoxLayout()                   # keeps the measure left-aligned and lets
        line_row.setContentsMargins(0, 0, 0, 0)    # the height follow the wrapped width
        line_row.addWidget(self.lbl_text, 1)
        line_row.addStretch(0)
        cl.addLayout(line_row)
        # Before the first line: the steps to get reading, ticked off from the app's state
        # (in place of "Nobody yet" and a paragraph of instructions).
        self.start_steps = StartSteps()
        cl.addWidget(self.start_steps)
        self.wave = SentenceWave()
        self.wave.hide()                           # until the first line
        cl.addWidget(self.wave)
        # The line's facts: how fast its voice came, whose voice, how the speaker was
        # found, and whether the next line is ready.
        self.line_meta = QFrame()
        self.line_meta.setObjectName("lineMeta")
        ml = QHBoxLayout(self.line_meta)
        ml.setContentsMargins(0, 10, 0, 0)
        ml.setSpacing(14)
        self.meta_time = label("", "metaMono")
        self.meta_time.setToolTip("Time from the line appearing to its voice starting")
        self.meta_voice = ElidedLabel("", "meta")
        self.meta_who = label("", "meta")
        self.meta_who.setToolTip("How the speaker was decided")
        self.meta_next = label("", "meta")
        for w in (self.meta_time, self.meta_voice, self.meta_who):
            ml.addWidget(w)
        ml.addStretch(1)
        ml.addWidget(self.meta_next)
        self.line_meta.hide()
        cl.addWidget(self.line_meta)
        self.progress = ProgressEdge()             # (its value drives the mini player)
        self.progress.hide()
        cl.addWidget(self.progress)
        # VoiceStudio offline: say so, with the two ways out (start it / Windows voices)
        self.vs_banner = Banner("VoiceStudio isn't running, so the character voices can't "
                                "be made.", "warn", "audio-lines", "Use Windows voices for now",
                                slot=self._use_windows_voices)
        self.vs_banner.btn.setToolTip("Read with the Windows voices until VoiceStudio is "
                                      "back (this session only)")
        self.b_vs_banner_start = button("Start VoiceStudio", "play", "primary",
                                        slot=self._start_voicestudio)
        self.vs_banner.layout().insertWidget(self.vs_banner.layout().count() - 1,
                                             self.b_vs_banner_start)
        self.vs_banner.hide()
        nl.insertWidget(0, self.vs_banner)
        nl.insertSpacing(1, 12)
        stage = QHBoxLayout()
        stage.setSpacing(24)
        self.stage_portrait = StagePortrait()
        self.stage_portrait.hide()                 # until the first line
        stage.addWidget(self.stage_portrait, 0, Qt.AlignBottom)
        stage.addWidget(card, 1, Qt.AlignBottom)
        nl.addLayout(stage, 1)
        ll.addWidget(now, 3)
        # Transcript: search and a character filter (a panel that slides in).
        tr_panel = QWidget()
        tr_panel.setObjectName("inspector")
        tr_panel.setAttribute(Qt.WA_StyledBackground, True)
        tr_lay = QVBoxLayout(tr_panel)
        tr_lay.setContentsMargins(0, 0, 0, 0)
        tr_lay.setSpacing(0)
        self.transcript_panel = tr_panel
        tr_head = QHBoxLayout()
        tr_head.setContentsMargins(16, 14, 16, 6)
        tr_head.setSpacing(8)
        tr_head.addWidget(section("Transcript"))
        tr_head.addSpacing(6)
        self.btn_shot_tab = button("Screenshot", "image", "ghost",
                                   tip="Read a screenshot instead: drop an image on this page "
                                       "or press Ctrl+V   Ctrl+2",
                                   slot=lambda: self._read_tab("shot"))
        tr_head.addWidget(self.btn_shot_tab)
        tr_head.addStretch(1)
        self.tr_search = SearchField("Search lines")
        self.tr_search.setMaximumWidth(220)
        self.tr_who = QComboBox()
        self.tr_who.setAccessibleName("Show lines of")
        self.tr_who.setToolTip("Show only one character's lines")
        self.tr_who.addItem("Everyone", "")
        self.tr_who.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        tr_head.addWidget(self.tr_search)
        tr_head.addWidget(self.tr_who)
        tr_lay.addLayout(tr_head)
        self.transcript = Transcript()
        self.transcript.replay.connect(self._speak)
        self.transcript.line_action.connect(self._line_action)
        self.transcript.gender_of = lambda n: (
            self.cfg.characters(self.game).get(n) or {}).get("gender", "unknown")
        self.transcript.speaker_clicked.connect(self._filter_to_speaker)
        self.transcript.edited.connect(self._line_edited)
        self.tr_search.textChanged.connect(lambda _t: self._filter_transcript())
        self.tr_who.currentIndexChanged.connect(lambda _i: self._filter_transcript())
        tr_lay.addWidget(self.transcript, 1)
        tr_panel.hide()

        # Screenshot tab: drop / paste an image, it's read aloud (was its own page)
        shot = QWidget()
        shot.setObjectName("workspace")
        shl = QVBoxLayout(shot)
        shl.setContentsMargins(0, 0, 0, 0)
        shl.setSpacing(0)
        back = button("Back to reading", "book-open", "ghost",
                      tip="The line card and the transcript   Ctrl+1",
                      slot=lambda: self._read_tab("live"))
        shot_row = ToolRow(back)
        self.shots.install_toolbar(shot_row)
        shl.addWidget(shot_row)
        shl.addWidget(self.shots, 1)
        self.read_stack = QStackedWidget()
        self.read_stack.addWidget(live)
        self.read_stack.addWidget(shot)
        wl.addWidget(self.read_stack, 1)
        # Ctrl+V on the reading side reads a screenshot from the clipboard (text fields
        # keep their own paste), and an image dropped anywhere on the page is read too.
        paste = QShortcut(QKeySequence.Paste, live)
        paste.setContext(Qt.WidgetWithChildrenShortcut)
        paste.activated.connect(self._paste_screenshot)
        page.setAcceptDrops(True)
        page.installEventFilter(self)

        # The controls float in a pill at the bottom of the stage:
        # [replay (pause) stop] | [mute volume] | [Auto-advance] [speed]
        tb = QWidget()
        tb.setObjectName("stageLayer")
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(20, 6, 20, 14)
        tl.setSpacing(0)
        pill = ControlPill()
        self.control_pill = pill
        # The big button follows the state: ▶ starts reading while stopped, then it
        # pauses / resumes the voice (_sync_big_button keeps icon and tooltip true).
        self.btn_pause = icon_button("play", "Start reading", self._big_button)
        self.btn_pause.setObjectName("bigPlay")
        self.btn_pause.setIcon(theme.icon("play", "BG", 18))
        b_stop = icon_button("square", "Stop speaking   F8", self.queue.stop)
        b_replay = icon_button("rotate-ccw", "Replay last line   F10", self.queue.replay)
        self.btn_mute = icon_button("volume-x" if s.muted else "volume-2", "Mute",
                                    checkable=True)
        self.btn_mute.setChecked(s.muted)
        self.btn_mute.toggled.connect(self._mute)
        b_skip = icon_button("skip-forward", "Skip this line: stop its voice and go to the "
                             "next line in the game", self._skip_line)
        # [replay (pause) stop skip] | [Auto-advance speed] | [mute volume %] | [Aa mini]
        pill.add(b_replay, self.btn_pause, b_stop, b_skip)
        self.sl_vol = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=int(s.volume * 100))
        self.sl_vol.setToolTip("Voice volume")
        self.sl_vol.setAccessibleName("Voice volume")
        self.sl_vol.setFixedWidth(110)
        self.sl_vol.valueChanged.connect(self._volume)
        self.lbl_vol = label(f"{int(s.volume * 100)}%", "pillMono")
        self.lbl_vol.setFixedWidth(36)
        self.sl_vol.valueChanged.connect(lambda v: self.lbl_vol.setText(f"{v}%"))
        self.vol_pop = Popover(self)               # (kept: older callers open it)
        self.btn_mute.setToolTip("Mute")
        self.pill_auto = QPushButton("Auto-advance")
        self.pill_auto.setObjectName("pillChip")
        self.pill_auto.setCheckable(True)
        self.pill_auto.setCursor(Qt.PointingHandCursor)
        self.pill_auto.setToolTip("Go to the next line by itself once a line has been read  F7")
        self.pill_auto.setChecked(s.auto_advance)
        self.pill_auto.toggled.connect(lambda on: self.cb_auto.setChecked(on))
        self.cb_auto.toggled.connect(lambda on: (self.pill_auto.blockSignals(True),
                                                 self.pill_auto.setChecked(on),
                                                 self.pill_auto.blockSignals(False)))
        self.pill_speed = QPushButton(f"{s.speed:.2f}×")
        self.pill_speed.setObjectName("pillChip")
        self.pill_speed.setProperty("mono", True)
        self.pill_speed.setCursor(Qt.PointingHandCursor)
        self.pill_speed.setToolTip("Voice speed")
        self.pill_speed.clicked.connect(lambda: self._open_speed_pop(self.pill_speed))
        pill.divider()
        pill.add(self.pill_auto, self.pill_speed)
        pill.divider()
        pill.add(self.btn_mute, self.sl_vol, self.lbl_vol)
        pill.divider()
        self.pill_size = QPushButton("Aa")
        self.pill_size.setObjectName("pillChip")
        self.pill_size.setProperty("quiet", True)
        self.pill_size.setCursor(Qt.PointingHandCursor)
        self.pill_size.setToolTip("Reading text size")
        self.pill_size.setAccessibleName("Text size")
        self.pill_size.clicked.connect(self._text_size_menu)
        b_mini = icon_button("picture-in-picture-2", "Mini player over the game   "
                             "Ctrl+Shift+M", self._toggle_mini_player)
        pill.add(self.pill_size, b_mini)
        # Now playing in the old bar: kept (hidden) for the code that updates it.
        np = QWidget(tb)
        np.hide()
        npl = QHBoxLayout(np)
        self.bar_av = Avatar(NARRATOR, 22)
        self.bar_name = ElidedLabel("", "footnote")
        self.bar_progress = ProgressEdge(4, track=True)
        self.bar_progress.setAccessibleName("Line progress")
        self.bar_meter = LevelMeter(12, 18)
        for w in (self.bar_av, self.bar_name, self.bar_progress, self.bar_meter):
            npl.addWidget(w)
            w.hide()                           # until the first line
        tl.addStretch(1)
        tl.addWidget(pill)
        tl.addStretch(1)
        wl.addWidget(tb)
        self.read_split.addWidget(ws)

        # ---- side panel: Live area, Areas, Cast (each folds away)
        insp = QWidget()
        insp.setObjectName("consoleSide")          # the console card floats on the page
        insp.setAttribute(Qt.WA_StyledBackground, True)
        il = QVBoxLayout(insp)
        il.setContentsMargins(0, 14, 14, 14)
        il.setSpacing(14)
        # Voice console: this line's timing, the last lines' delay, the lines made ahead.
        self.console = VoiceConsole()
        self.console.on_ask = self._up_next_answer      # Up next: Name it / It's X
        self.console.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        il.addWidget(self.console, 1)
        rest = QWidget(insp)                      # playback, areas, cast: not shown here
        rest.setObjectName("transparent")
        rest.hide()
        self.inspector_rest = rest
        il_rest = QVBoxLayout(rest)
        # While the game hook delivers the text, the areas don't matter: one row says so
        # and folds Live area + Areas away (the user can still open them).
        self.hook_row = QWidget()
        self.hook_row.setObjectName("hookRow")
        self.hook_row.setAttribute(Qt.WA_StyledBackground, True)
        hr = QHBoxLayout(self.hook_row)
        hr.setContentsMargins(10, 6, 6, 6)
        hr.setSpacing(6)
        hr.addWidget(ColorDot("OK", 8))
        hr.addWidget(label("Text: game (live)", "footnote"), 1)
        self.btn_hook_areas = button("Show areas", "", "link",
                                     tip="The game hook sends the exact text, so the screen "
                                         "areas aren't used. Show them anyway.",
                                     slot=self._toggle_hook_areas)
        hr.addWidget(self.btn_hook_areas)
        self.hook_row.hide()
        self._hook_areas_open = False
        il_rest.addWidget(self.hook_row)

        # Playback: auto-advance and speed (1x 1.25x 1.5x, or Custom... with a slider)
        play = QWidget()
        play.setObjectName("transparent")
        pl = QVBoxLayout(play)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(8)
        pl.addWidget(self.cb_auto)
        sp = QHBoxLayout()
        sp.setSpacing(4)
        sp.addWidget(label("Speed", "footnote"))
        sp.addSpacing(4)
        self.speed_pop = Popover(self)
        self.speed_pop.lay.addWidget(label("Voice speed", "footnote"))
        prow = QHBoxLayout()
        self.sl_speed = QSlider(Qt.Horizontal, minimum=50, maximum=200, value=int(s.speed * 100))
        self.sl_speed.setAccessibleName("Voice speed")
        self.sl_speed.setToolTip("Double-click: back to 1.00×")
        self.sl_speed.setMinimumWidth(180)
        self.sl_speed.setPageStep(5)
        self.sl_speed.valueChanged.connect(self._speed)
        # double-click resets to normal speed (a slider has no other way back to exactly 1)
        self.sl_speed.mouseDoubleClickEvent = lambda _e: self.sl_speed.setValue(100)
        prow.addWidget(label("0.5×", "faint"))
        prow.addWidget(self.sl_speed, 1)
        prow.addWidget(label("2×", "faint"))
        prow.addSpacing(12)                       # (the current value, apart from the scale)
        self.lbl_speed = QLabel(f"{s.speed:.2f}×")
        self.lbl_speed.setObjectName("number")
        self.lbl_speed.setFixedWidth(44)
        prow.addWidget(self.lbl_speed)
        self.speed_pop.lay.addLayout(prow)
        self.speed_chips = {}
        for v in (1.0, 1.25, 1.5):
            c = chip(f"{v:g}×", checkable=True, tip=f"Speak at {v:g}× speed",
                     slot=lambda _=False, v=v: self.sl_speed.setValue(int(v * 100)))
            self.speed_chips[v] = c
            sp.addWidget(c)
        self.chip_custom = chip("Custom…", checkable=True,
                                tip="Any speed from 0.5× to 2×",
                                slot=lambda _=False: self._open_speed_pop())
        sp.addWidget(self.chip_custom)
        sp.addStretch(1)
        pl.addLayout(sp)
        self.sl_speed.valueChanged.connect(lambda _v: self._sync_speed_chips())
        self._sync_speed_chips()
        self.sec_play = CollapsibleSection("Playback", play)
        il_rest.addWidget(self.sec_play)

        self.preview = AreaPreview()
        self.preview.setMinimumHeight(72)
        self.preview.setMaximumHeight(170)         # compact: the Cast below gets the room
        self.sec_live = sec_live = CollapsibleSection("Live area", self.preview)
        for role, text in (("NAME", "Name"), ("DIALOGUE", "Dialogue")):
            sec_live.extra.addWidget(ColorDot(role, 8))
            sec_live.extra.addWidget(label(text, "footnote"))
        il_rest.addWidget(sec_live)

        # Areas: one list, each row = status dot + what + its rule (+ edit / show buttons)
        areas = QWidget()
        areas.setObjectName("transparent")
        al = QVBoxLayout(areas)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(4)
        self.lbl_name_area = ElidedLabel("", "footnote")
        self.lbl_region = ElidedLabel("", "footnote")
        self._check_rows = {}
        for key, title in (("vs", "VoiceStudio"), ("window", "Game window"),
                           ("text", "Dialogue"), ("name", "Name")):
            r = QHBoxLayout()
            r.setSpacing(6)
            dot = ColorDot("TEXT_3", 8)
            r.addWidget(dot)
            t = label(title, "footnote")
            t.setFixedWidth(92)
            r.addWidget(t)
            rule = (self.lbl_region if key == "text" else
                    self.lbl_name_area if key == "name" else ElidedLabel("", "faint"))
            r.addWidget(rule, 1)
            if key in ("text", "name"):
                which = key
                what = "name" if key == "name" else "dialogue"
                r.addWidget(icon_button("pencil", f"Draw the {what} area",
                                        lambda _=False, w=which: self._pick_region(w), size=14))
            if key == "name":
                self.btn_clear_name = icon_button("x", "Remove the name area (the name is "
                                                  "then taken from the dialogue's top line)",
                                                  self._clear_name_area, size=14)
                r.addWidget(self.btn_clear_name)
            elif key == "text":
                r.addWidget(icon_button("eye", "Show both areas on the screen",
                                        self._flash_region, size=14))
            elif key == "vs":
                r.addSpacing(2)
            al.addLayout(r)
            self._check_rows[key] = (dot, t, rule)
        self.lbl_check = QLabel()                 # (the setup dialog shows the full list)
        self.lbl_check.hide()
        al.addWidget(self.lbl_check)
        self.btn_setup_guide = button("Setup guide", "sparkles", "ghost",
                                      tip="Step by step: game window, text areas, "
                                          "VoiceStudio, a test line",
                                      slot=self._open_setup_guide)
        al.addWidget(self.btn_setup_guide, 0, Qt.AlignLeft)
        self.sec_areas = CollapsibleSection("Areas", areas)
        il_rest.addWidget(self.sec_areas)
        self.cast = CastList()
        self.cast.preview.connect(self._preview)
        self.cast.menu.connect(self._char_menu)
        self.cast.voice_menu.connect(self._cast_voice_menu)
        sec_cast = CollapsibleSection("Cast", self.cast)
        self.lbl_prep = label("", "footnote")        # "Preparing main cast: 4/12"
        self.lbl_prep.setToolTip("The main characters' voices are made ahead, in quiet "
                                 "time, so their first lines start at once")
        self.lbl_prep.hide()
        sec_cast.extra.addWidget(self.lbl_prep)
        il_rest.addWidget(sec_cast, 3)
        # The panel scrolls when it's taller than the window (never squeezes the console).
        side = QScrollArea()
        side.setObjectName("inspectorScroll")
        side.setWidgetResizable(True)
        side.setFrameShape(QFrame.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.setWidget(insp)
        self.inspector = side
        self.read_split.addWidget(side)
        self.read_split.setStretchFactor(0, 1)
        self.read_split.setStretchFactor(1, 0)
        side.setMinimumWidth(260)
        self.read_split.setSizes([700, int(s.inspector_width or 314)])
        self.read_split.splitterMoved.connect(self._inspector_moved)
        side.setVisible(bool(s.inspector_open))
        self.read_split.addWidget(tr_panel)       # the transcript, right of the console
        tr_panel.setMinimumWidth(300)
        sc_t = QShortcut(QKeySequence("Ctrl+T"), page)
        sc_t.activated.connect(self._toggle_transcript)

        return page

    def _toggle_transcript(self, on: bool | None = None):
        """Header › Transcript: the lines so far, in a panel at the side."""
        p = self.transcript_panel
        on = (not p.isVisible()) if on is None else on
        p.setVisible(on)
        self.btn_transcript.setChecked(on)
        if on:
            sizes = self.read_split.sizes()
            if len(sizes) == 3 and sizes[2] < 300:
                total = sum(sizes)
                side = sizes[1] if self.inspector.isVisible() else 0
                self.read_split.setSizes([max(300, total - side - 380), side, 380])

    def _read_menu(self):
        """Header › ⋯: speak names, the areas, game setup, the side panel."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.setToolTipsVisible(True)
        a = m.addAction(theme.icon("user", "TEXT_2"), "Speak names")
        a.setCheckable(True)
        a.setChecked(self.cb_names.isChecked())
        a.setToolTip(self.cb_names.toolTip())
        a.toggled.connect(self.cb_names.setChecked)
        m.addSeparator()
        m.addAction(theme.icon("scan-text", "TEXT_2"), "Find the areas for me",
                    self._auto_detect_areas).setToolTip(self.btn_detect.toolTip())
        m.addAction(theme.icon("crosshair", "TEXT_2"), "Mark the name and dialogue areas",
                    self._pick_areas_sequence).setToolTip(self.btn_areas.toolTip())
        m.addAction(theme.icon("settings", "TEXT_2"), "Game setup (areas, live view)…",
                    self._open_setup).setToolTip(self.btn_setup.toolTip())
        m.addSeparator()
        mu = m.addAction(theme.icon("volume-x", "TEXT_2"), "Mute")
        mu.setCheckable(True)
        mu.setChecked(self.btn_mute.isChecked())
        mu.toggled.connect(self.btn_mute.setChecked)
        m.addAction(theme.icon("volume-2", "TEXT_2"), "Volume…",
                    lambda: self.vol_pop.open_below(self.btn_read_more, self.sl_vol))
        m.addSeparator()
        p = m.addAction(theme.icon("panel-right", "TEXT_2"), "Voice console")
        p.setCheckable(True)
        p.setChecked(self.inspector.isVisible())
        p.triggered.connect(lambda: self._toggle_inspector())
        m.exec(self.btn_read_more.mapToGlobal(self.btn_read_more.rect().bottomLeft()))

    def _sync_speed_chips(self):
        v = self.sl_speed.value() / 100
        preset = False
        for k, c in self.speed_chips.items():
            c.setChecked(abs(k - v) < 0.01)
            preset = preset or c.isChecked()
        self.chip_custom.setChecked(not preset)
        self.chip_custom.setText("Custom…" if preset else f"{v:.2f}×")
        self.chip_custom.setAccessibleName("Custom speed" + ("" if preset else f": {v:.2f}×"))
        if hasattr(self, "pill_speed"):
            self.pill_speed.setText(f"{v:.2f}×")

    def _open_speed_pop(self, anchor=None):
        self._sync_speed_chips()                 # a click toggled it: show the real state
        self.speed_pop.open_below(anchor or self.chip_custom, focus=self.sl_speed)

    def _filter_to_speaker(self, name: str):
        """A name on a transcript line was clicked: only their lines (again: everyone)."""
        i = self.tr_who.findData(name)
        if i < 0:
            self.tr_who.addItem(name, name)
            i = self.tr_who.count() - 1
        self.tr_who.setCurrentIndex(0 if self.tr_who.currentIndex() == i else i)

    def _line_edited(self, speaker: str, old: str, new: str, fixup: bool):
        """A line corrected in the transcript: History follows, it's read again, and
        with "Add to Fix-ups" the change becomes a rule for later lines."""
        from .dashboard import _SPEAKER, fixup_from_edit
        lst = getattr(self.history, "list", None)
        if lst is not None and new != old:
            for i in range(lst.count()):
                it = lst.item(i)
                if tuple(it.data(_SPEAKER) or ()) == (speaker, old):
                    it.setData(_SPEAKER, (speaker, new))
        if new != old:
            self._speak(speaker, new)
        if fixup:
            rule = fixup_from_edit(old, new)
            if rule and self.fixups.add_rules([rule]):
                self._toast(f"Fix-up added: {rule['find']} → {rule['replace']} "
                            "(Cast → Fix-ups)")
            elif not rule:
                self._toast("Nothing changed to make a fix-up from")

    def _filter_transcript(self):
        self.transcript.set_filter(self.tr_search.text(), self.tr_who.currentData() or "")

    def _transcript_speakers(self):
        """Keep the character filter in step with who's in the transcript."""
        have = {self.tr_who.itemData(i) for i in range(self.tr_who.count())}
        for sp in self.transcript.speakers():
            if sp not in have:
                self.tr_who.addItem("Narrator" if sp == NARRATOR else sp, sp)

    def _toggle_inspector(self):
        on = not self.inspector.isVisible()
        self.inspector.setVisible(on)
        self.btn_inspector.setChecked(on)
        if self.width() >= self.NARROW_CONSOLE:     # a narrow window's Ctrl+I is for now
            self.cfg.settings.inspector_open = on
            self.cfg.save()
        else:
            self._console_peek = on

    NARROW_CONSOLE = 1100     # below this the stage keeps the room; Ctrl+I still shows it

    def _fit_console(self, w: int):
        """Narrow windows: the console folds away so the dialogue keeps its width (the
        saved choice is untouched, and it comes back when the window is wide again)."""
        if not hasattr(self, "inspector"):
            return
        narrow = w < self.NARROW_CONSOLE
        if narrow == getattr(self, "_console_narrow", None):
            return
        self._console_narrow = narrow
        self._console_peek = False
        on = bool(self.cfg.settings.inspector_open) and not narrow
        if self.inspector.isVisible() != on:
            self.inspector.setVisible(on)
            if hasattr(self, "btn_inspector"):
                self.btn_inspector.setChecked(on)
        self.inspector.setMaximumWidth(320 if not narrow else 300)

    def _inspector_moved(self, *_):
        if self.inspector.isVisible():
            self.cfg.settings.inspector_width = self.inspector.width()
            self.cfg.save()

    # ------------------------------------------------------------ game setup
    def _build_setup_dialog(self):
        """Game setup (design "Game setup" card layout): the game, its window, what's
        ready, and the name / dialogue areas, each in its own card."""
        s = self.cfg.settings
        d = Dialog(self, "Game setup", "Pick the game's window (or its folder): VN Reader "
                   "picks the game by itself. Then mark where the name and dialogue appear.",
                   "settings")
        d.setMinimumWidth(720)

        def card(title: str = ""):
            c = QFrame()
            c.setObjectName("setupCard")
            v = QVBoxLayout(c)
            v.setContentsMargins(16, 14, 16, 14)
            v.setSpacing(10)
            if title:
                v.addWidget(label(title, "title"))
            return c, v

        # the game: its name (rename), language
        c_game, gv = card()
        gr = QHBoxLayout()
        gr.setSpacing(10)
        self.setup_cover = QLabel()                    # the game's cover
        self.setup_cover.setFixedSize(36, 48)
        gr.addWidget(self.setup_cover)
        self.lbl_setup_game = label("", "strong")
        self.lbl_setup_game.setToolTip("Characters, voices, fix-ups and stats are kept per "
                                       "game. It's chosen from the window or folder.")
        gr.addWidget(self.lbl_setup_game, 1)
        gr.addWidget(button("Rename…", "square-pen", "ghost", tip="Rename this game",
                            slot=self._rename_game))
        gr.addWidget(label("Language", "muted"))
        self.ed_lang = QLineEdit(s.ocr_language)
        self.ed_lang.setToolTip("OCR language tag, e.g. en-US, ja, zh-Hans")
        self.ed_lang.setFixedWidth(84)
        self.ed_lang.editingFinished.connect(self._lang_changed)
        gr.addWidget(self.ed_lang)
        gv.addLayout(gr)
        d.content.addWidget(c_game)

        # the game window (or folder), and reading while it's covered
        c_win, wv = card("Game window")
        wr = QHBoxLayout()
        wr.setSpacing(8)
        self.cb_window = QComboBox()
        self.cb_window.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_window.setMinimumContentsLength(24)
        self.cb_window.setToolTip("Pick the game window so the areas follow it when it moves "
                                  "or resizes")
        self.cb_window.activated.connect(self._window_chosen)
        wr.addWidget(self.cb_window, 1)
        wr.addWidget(icon_button("refresh-cw", "Refresh the window list",
                                 self._refresh_windows, size=15))
        wr.addWidget(button("Game folder…", "folder-open",
                            tip="Pick the folder with the game's .exe: VN Reader picks the "
                                "game and, for Ren'Py games, reads its script",
                            slot=self._choose_game_folder))
        wv.addLayout(wr)
        self.cb_bg = QCheckBox("Keep reading when other windows cover the game")
        self.cb_bg.setToolTip("Off: reading holds while the game isn't in front")
        self.cb_bg.setChecked(s.background_capture)
        self.cb_bg.toggled.connect(self._bg_toggled)
        wv.addWidget(self.cb_bg)
        d.content.addWidget(c_win)

        # what's ready | the areas
        two = QHBoxLayout()
        two.setSpacing(12)
        c_ready, rv = card("Ready to read")
        self.lbl_setup_areas = QLabel()
        self.lbl_setup_areas.setObjectName("checklist")
        self.lbl_setup_areas.setWordWrap(True)
        rv.addWidget(self.lbl_setup_areas)
        rv.addStretch(1)
        two.addWidget(c_ready, 1)
        c_area, av = card("Name and dialogue areas")
        from .components import AreasPreview
        self.setup_preview = AreasPreview()
        av.addWidget(self.setup_preview)
        av.addWidget(button("Auto-detect", "scan-text", "",       # (Done is the primary)
                            "Minimizes this window, waits 3 s, then finds the name and the "
                            "dialogue in the game by itself",
                            lambda: (d.accept(), self._auto_detect_areas())))
        ar = QHBoxLayout()
        ar.setSpacing(6)
        ar.addWidget(button("Pick both", "crosshair", "",
                            "Drag the NAME box, then the DIALOGUE box (F6 in the game)",
                            lambda: (d.accept(), self._pick_areas_sequence())))
        ar.addWidget(button("Name", "pencil", tip="Draw only the name area",
                            slot=lambda: (d.accept(), self._pick_region("name"))))
        ar.addWidget(button("Dialogue", "pencil", tip="Draw only the dialogue area",
                            slot=lambda: (d.accept(), self._pick_region("text"))))
        av.addLayout(ar)
        av.addWidget(button("Show the areas", "eye", "ghost",
                            tip="Outline both areas on the screen", slot=self._flash_region),
                     0, Qt.AlignLeft)
        two.addWidget(c_area, 1)
        d.content.addLayout(two)
        d.add_button("Done", "primary")
        self.setup_dlg = d

    def _open_setup(self):
        self._refresh_windows()
        self._update_checklist()
        self._update_setup_game()
        self.setup_dlg.show()
        self.setup_dlg.raise_()
        self.setup_dlg.activateWindow()


    # ======================================================== recent games
    def _refresh_recent(self):
        self.cb_recent.blockSignals(True)
        self.cb_recent.clear()
        games = self.cfg.recent_games()
        if not games:
            self.cb_recent.addItem("No games yet: pick the game window below", None)
        for name, info in games:
            n = len([k for k in self.cfg.settings.voices.get(name, {}) if k != NARRATOR])
            exe = info.get("exe", "")
            when = time.strftime("%d %b", time.localtime(info["last_played"])) \
                if info.get("last_played") else ""
            # The box shows the name only (it never fits more); details are the tooltip.
            details = f"{name}  ·  {n} character{'s' if n != 1 else ''}"
            if when:
                details += f"  ·  last played {when}"
            details += f"\n{exe or 'no window remembered'}"
            self.cb_recent.addItem(f"🕘  {name}", name)
            self.cb_recent.setItemData(self.cb_recent.count() - 1, details, Qt.ToolTipRole)
        i = self.cb_recent.findData(self.game)
        self.cb_recent.setCurrentIndex(max(0, i))
        self.cb_recent.blockSignals(False)
        self._game_tip()

    def _recent_chosen(self, _idx: int):
        name = self.cb_recent.currentData()
        if not name:
            return
        info = self.cfg.settings.games.get(name, {})
        self.cfg.settings.ocr_profile = name
        if info.get("exe"):
            self.cfg.settings.target_window = {"exe": info["exe"],
                                               "title": info.get("title", "")}
        self.cfg.save()
        self._load_game(name)
        self._refresh_windows()
        self._apply_capture()
        running = bool(self._resolve_hwnd()) if info.get("exe") else True
        n = len([k for k in self.cfg.met_characters(name) if k != NARRATOR])
        self._set_status(f"Loaded {name}: {n} characters" +
                         ("" if running else " · start the game, then press Start reading"))

    # ========================================================= game window
    def _refresh_windows(self):
        s = self.cfg.settings
        self.cb_window.clear()
        self.cb_window.addItem("🖥  Whole screen (fixed position)", None)
        wins = sorted(winapi.list_windows(), key=lambda w: w.title.lower())
        sel = 0
        for w in wins:
            self.cb_window.addItem("🎮  " + w.label, w)
            t = s.target_window
            if t and w.exe.lower() == (t.get("exe") or "").lower():
                if not sel or w.title == t.get("title"):
                    sel = self.cb_window.count() - 1
        if s.target_window and not sel:
            t = s.target_window
            self.cb_window.addItem(f"🎮  {t.get('title')}  [{t.get('exe')}]  (not running)",
                                   winapi.WindowInfo(0, t.get("title", ""), t.get("exe", "")))
            sel = self.cb_window.count() - 1
        self.cb_window.setCurrentIndex(sel)
        w = self.cb_window.currentData()
        self._hwnd = w.hwnd if w else 0

    def _window_chosen(self, _idx: int):
        self._set_target_window(self.cb_window.currentData())

    def _set_target_window(self, w: "winapi.WindowInfo | None", refresh_list: bool = False):
        """Follow this game window (None = whole screen). Picks the game profile this exe
        was saved under before, else one named after the exe."""
        s = self.cfg.settings
        if w is None:
            s.target_window = None
            self._hwnd = 0
        else:
            same = (s.target_window or {}).get("exe", "").lower() == w.exe.lower()
            s.target_window = {"title": w.title, "exe": w.exe}
            self._hwnd = w.hwnd
            if not same:
                # Re-use the profile this exe was saved under before (also when it's a
                # new version of a game, in a new folder or with a new .exe name), else
                # a new one named after the game.
                exe_full = winapi.exe_path(w.hwnd) if w.hwnd else ""
                folder = os.path.dirname(exe_full) if exe_full else ""
                game = self._version_of(folder, w.exe, w.title)
                self._use_game(game or self._title_name(w.title, w.exe))
                if game:
                    self._update_hook(game)
            self.cfg.touch_game(self.game, w.exe, w.title)
            self._refresh_recent()
        self.cfg.save()
        if refresh_list:
            self._refresh_windows()
        self._apply_capture()

    def _resolve_hwnd(self) -> int:
        t = self.cfg.settings.target_window
        if not t:
            return 0
        if self._hwnd and winapi.is_window(self._hwnd):
            return self._hwnd
        w = winapi.find_window(t.get("exe", ""), t.get("title", ""))
        self._hwnd = w.hwnd if w else 0
        return self._hwnd

    def _bg_toggled(self, on: bool):
        self.cfg.settings.background_capture = on
        self.cfg.save()
        self._apply_capture()

    def _spec(self) -> CaptureSpec:
        s = self.cfg.settings
        t = s.target_window
        if t:
            regs = self.cfg.window_regions(t.get("exe", ""))
            return CaptureSpec("window", regs.get("text"), t.get("exe", ""), t.get("title", ""),
                               self._hwnd, s.background_capture, regs.get("name"))
        return CaptureSpec("screen", s.ocr_text_region, name=s.ocr_name_region)

    def _apply_capture(self):
        self.ocr.spec = self._spec()
        spec = self.ocr.spec
        where = "follows the game window" if spec.mode == "window" else "fixed on screen"
        self.lbl_region.setText(("follows the game window" if spec.mode == "window"
                                 else "fixed on screen") if spec.text else "not set")
        self.lbl_region.setToolTip(f"Dialogue area: {where}" if spec.text else
                                   "No dialogue area yet: press F6 in the game")
        if hasattr(self, "btn_clear_name"):
            self.btn_clear_name.setEnabled(bool(spec.name))
            self.lbl_name_area.setText("its own area" if spec.name
                                       else "top line of the dialogue")
            self.lbl_name_area.setToolTip(
                "Names are read only from the name area" if spec.name else
                "No name area: the name is taken from the top line of the dialogue area")
        self._update_checklist()
        self._snap_preview()

    # ---- inspector: the game hook makes the areas moot ----
    def _hook_delivers(self) -> bool:
        src = self._text_source()
        if src == "hook":                    # "Game hook only": the areas are never used
            return True
        return bool(getattr(self, "_hook_live", False)) and src == "auto"

    def _sync_hook_layout(self):
        if not hasattr(self, "hook_row"):
            return
        live = self._hook_delivers()
        self.hook_row.setVisible(live)
        show = not live or self._hook_areas_open
        self.sec_live.setVisible(show)
        self.sec_areas.setVisible(show)
        self.btn_hook_areas.setText("Hide areas" if self._hook_areas_open else "Show areas")

    def _toggle_hook_areas(self):
        self._hook_areas_open = not self._hook_areas_open
        self._sync_hook_layout()

    def _snap_preview(self):
        """While not reading, show one frame of the areas (dimmed) so the Live area isn't
        blank. Only with background capture of the game window: a screen grab could catch
        this window instead of the game."""
        spec = self.ocr.spec
        if (self.ocr.running or not spec.text or spec.mode != "window"
                or not spec.background):
            return

        def work():
            cap = Capturer()
            try:
                img, name_img = cap.grab_pair(spec)
                if img is not None:
                    self.bridge.preview.emit(img, [], name_img)
            except Exception:
                pass                              # game closed / minimised: stay blank
            finally:
                cap.close()
        threading.Thread(target=work, name="preview-snap", daemon=True).start()

    def _update_start_steps(self):
        """The card's three steps until the first line, then the line itself."""
        if not hasattr(self, "start_steps"):
            return
        first = getattr(self, "_last_shown", None) is None
        for w in (self.lbl_speaker, self.lbl_text, self.wave, self.stage_portrait):
            w.setVisible(not first)
        # No name tag on the box's edge yet: the steps start below the edge.
        self._card_lay.setContentsMargins(20, DialogueBox.TAG_OVERLAP + 16 if first else 0,
                                          24, 16)
        # Three short steps don't need the stage's full width.
        self.now_card.setMaximumWidth(600 if first else 16777215)
        self.start_steps.setVisible(first)
        if not first:
            return
        s = self.cfg.settings
        game = bool(s.target_window) or bool(self.cfg.settings.games.get(self.game, {})
                                             .get("path"))
        hook = self._hook_delivers() if hasattr(self, "_hook_delivers") else False
        areas = bool(self.ocr.spec.text) or hook
        areas_key = s.hotkeys.get("areas", "") or "the crosshair"
        toggle_key = s.hotkeys.get("toggle", "") or "Ctrl+Enter"
        self.start_steps.set_steps([
            (game, f"Pick your game ({self.game})" if game else "Pick your game's window",
             "Game setup…", self._open_setup),
            (areas, "Game hook connected: no areas needed" if hook else
             f"Mark the name and dialogue in the game ({areas_key})",
             "Mark areas", self._pick_areas_sequence),
            # (no button here: "Start reading" in the header is the page's one primary)
            (self.ocr.running, f"Press Start reading ({toggle_key})", "", None),
        ])

    def _update_checklist(self):
        """One line under Setup: what's ready and what's missing."""
        self._update_start_steps()
        if not hasattr(self, "lbl_check"):
            return
        spec = self.ocr.spec
        vs = getattr(self, "_vs_ok", False)
        ok = lambda b: theme.img_tag("check", "OK") if b else \
            theme.img_tag("circle", "TEXT_3")
        win = bool(self.cfg.settings.target_window)
        # chosen is not the same as there: "(not running)" in the list must not get a ✓
        live = win and bool(getattr(self, "_hwnd", 0))
        key = self.cfg.settings.hotkeys.get("areas", "F6") or "the crosshair button"
        rows = [(vs, "VoiceStudio", "" if vs else "offline, Windows voices are used"),
                (live, "Game window", "" if live else
                 "not running: start the game" if win else
                 "optional, the whole screen is read"),
                (bool(spec.text), "Dialogue area", "" if spec.text else f"press {key} in the game"),
                (bool(spec.name), "Name area", "" if spec.name else "optional")]
        html = "<br>".join(
            f"{ok(b)}&nbsp; <span style='color:{theme.TEXT}'>{t}</span>" +
            (f"<span style='color:{theme.TEXT_2}'>: {h}</span>" if h else "")
            for b, t, h in rows)
        self.lbl_check.setText(html)
        if hasattr(self, "_check_rows"):           # side panel: one row per check
            for key, (b, t, h) in zip(("vs", "window", "text", "name"), rows):
                dot, title, rule = self._check_rows[key]
                dot.set_color("OK" if b else "TEXT_3")
                title.setObjectName("footnote" if b else "faint")
                title.style().unpolish(title)
                title.style().polish(title)
                title.setToolTip(f"{t}: " + ("ready" if b else h or "not set"))
                if key in ("vs", "window"):
                    rule.setText("ready" if b else h)
                    rule.setToolTip(rule.text())
            # (the guide is for setting up: a game that's set up but closed doesn't need it)
            self.btn_setup_guide.setVisible(not all((vs, win, bool(spec.text),
                                                     bool(spec.name))))
        if hasattr(self, "lbl_setup_areas"):
            self.lbl_setup_areas.setText(html)
        if hasattr(self, "st_ocr"):
            from ..sources.ocr_source import _is_english
            s = self.cfg.settings
            paddle = s.ocr_engine == "paddle" and _is_english(s.ocr_language)
            self.st_ocr.set(("PaddleOCR" if paddle else "Windows OCR") +
                            (" · GPU" if paddle and s.ocr_gpu else ""),
                            tip="Text recognition engine (Settings → Text recognition)")
            self.st_game.set(self.game, tip="Current game profile")

    # ================================================================ area
    # ---- F6: both areas, one after the other, straight from the game ----
    def _pick_areas_sequence(self):
        """Step 1: the NAME box (Enter skips it). Step 2: the DIALOGUE box. The window
        under the dialogue box becomes the game window, and both areas are saved
        relative to it. Nothing changes if Esc is pressed at any step."""
        if getattr(self, "_picking", False):
            return
        self._picking = True
        was_visible = self.isVisible() and not self.isMinimized()
        self.hide()
        state: dict = {}

        def finish(ok: bool):
            self._picking = False
            if ok:   # find the game window *before* our own window comes back over it
                self._save_areas(state.get("name"), state["text"])
            if was_visible:                    # from the game (F6): stay out of the way
                self.show()

        def step2():
            keep = [(state["name"], "NAME", theme.NAME)] if state.get("name") else []
            self._picker = RegionPicker(
                "Drag a box around the dialogue text only.",
                title="Now the DIALOGUE area", color=theme.DIALOGUE, step=2, total=2, keep=keep,
                reader=self._area_reader())
            self._picker.picked.connect(lambda r: (state.__setitem__("text", r), finish(True)))
            self._picker.cancelled.connect(lambda: finish(False))
            self._picker.show()

        def got_name(rect):
            state["name"] = rect
            QTimer.singleShot(60, step2)

        def skip_name():
            state["name"] = None
            QTimer.singleShot(60, step2)

        self._picker = RegionPicker(
            "Drag a box around where the speaker's NAME appears (a bit wider than long "
            "names). No separate name box in this game? Press Enter.",
            title="First the NAME area", color=theme.NAME, step=1, total=2, skippable=True,
            reader=self._area_reader())
        self._picker.picked.connect(got_name)
        self._picker.skipped.connect(skip_name)
        self._picker.cancelled.connect(lambda: finish(False))
        QTimer.singleShot(150, self._picker.show)

    # ---- Auto-detect: minimize, count down, read the whole game, find both areas ----
    DETECT_DELAY = 3

    def _auto_detect_areas(self):
        if getattr(self, "_picking", False) or getattr(self, "_detecting", False):
            return
        self._detecting = True
        self._detect_restore = self.isVisible() and not self.isMinimized()
        self._warm_shot_engine()                     # loads while we count down
        if self._detect_restore:
            self.showMinimized()
        self._badge = CountdownBadge()
        self._badge.show()
        self._detect_tick(self.DETECT_DELAY)

    def _detect_tick(self, left: int):
        if left > 0:
            self._badge.set_text(f"Auto-detect in {left}…  click the game, show a line of "
                                 "dialogue")
            QTimer.singleShot(1000, lambda: self._detect_tick(left - 1))
            return
        self._badge.hide()                           # not in the screenshot
        QTimer.singleShot(150, self._detect_capture)

    def _detect_capture(self):
        """The game window if it's in front (else the screen under the mouse) is read on
        a worker thread."""
        fg = winapi.foreground_window()
        frame = winapi.client_rect_screen(fg.hwnd) if fg else None
        if not frame or frame[2] < 200 or frame[3] < 150:
            frame = None
        opts = copy.copy(self.ocr.opts)
        self._badge.set_text("Reading the game…")
        self._badge.show()

        def work():
            import mss
            from ..sources.screenshot_reader import areas_from_result, auto_detect
            try:
                f = frame
                if f is None:                        # no game window: the monitor in use
                    x, y = winapi.cursor_pos()
                    with mss.mss() as m:
                        mons = m.monitors[1:] or m.monitors
                        mon = next((mo for mo in mons if mo["left"] <= x < mo["left"] +
                                    mo["width"] and mo["top"] <= y < mo["top"] +
                                    mo["height"]), mons[0])
                    f = (mon["left"], mon["top"], mon["width"], mon["height"])
                cap = Capturer()
                try:
                    img = cap._grab_screen(list(f))
                finally:
                    cap.close()
                ocr = make_ocr(opts, limit=1920, gpu=True)
                res = auto_detect(img, ocr, opts)
                name, text = areas_from_result(res, img.size)
                if not text:
                    self.bridge.detected.emit(None, None, "", "No dialogue found")
                    return
                off = lambda r: [r[0] + f[0], r[1] + f[1], r[2], r[3]] if r else None
                self.bridge.detected.emit(off(name), off(text), res.info.get("name") or "", "")
            except Exception as e:
                self.bridge.detected.emit(None, None, "", str(e))
        threading.Thread(target=work, name="auto-detect", daemon=True).start()

    def _on_detected(self, name_rect, text_rect, name: str, error: str):
        self._detecting = False
        if getattr(self, "_badge", None):
            self._badge.close()
            self._badge = None
        if error or not text_rect:
            if self._detect_restore:
                self.showNormal()
                self.activateWindow()
            self._toast(f"Auto-detect: {error or 'nothing found'}. Show a line of dialogue "
                        "in the game and try again, or draw the areas with F6.", theme.DANGER)
            return
        self._save_areas(name_rect, text_rect)        # finds the game window + flashes them
        if name:
            self._set_status(f"Auto-detected the name area (“{name}”) and the dialogue area. "
                             "Not quite right? Press F6 to draw them.")
        else:
            self._set_status("Auto-detected the dialogue area (no separate name box: the "
                             "name is read from its top line). Press F6 to adjust.")
        if self._detect_restore:                      # after the outlines have been seen
            QTimer.singleShot(1800, lambda: (self.showNormal(), self.activateWindow()))

    def _save_areas(self, name_rect, text_rect):
        """Save both areas, following the window under the dialogue box if there is one."""
        s = self.cfg.settings
        cx, cy = text_rect[0] + text_rect[2] // 2, text_rect[1] + text_rect[3] // 2
        w = winapi.window_at(cx, cy)
        client = winapi.client_rect_screen(w.hwnd) if w else None
        if w and client and client[2] > 0 and client[3] > 0:
            self._set_target_window(w, refresh_list=True)
            regs = self.cfg.window_regions(w.exe)
            regs["aspect"] = client[2] / client[3]          # for the Screenshot tab
            regs["text"] = rect_to_frac(text_rect, client)
            regs["name"] = rect_to_frac(name_rect, client) if name_rect else None
            where = f"following “{w.title}”"
        else:
            s.ocr_text_region = text_rect
            s.ocr_name_region = name_rect
            if s.target_window:
                self._set_target_window(None, refresh_list=True)
            where = "fixed on screen"
        self.cfg.save()
        self._apply_capture()
        self._flash_region()
        self._toast(("Name + dialogue areas saved" if name_rect else "Dialogue area saved "
                     "(name from its top line)") + f" · {where}")

    def _pick_region(self, which: str = "text"):
        if self.cfg.settings.target_window and not self._resolve_hwnd():
            self._set_status("The game window isn't open: start the game or pick it again")
            return
        self.hide()
        if which == "name":
            title, color = "Draw the NAME area", theme.NAME
            hint = "Drag a box around where the speaker's name appears (a bit wider than " \
                   "long names)."
        elif self._spec().name:
            title, color = "Draw the DIALOGUE area", theme.DIALOGUE
            hint = "Drag a box around the dialogue text only (the name has its own area)."
        else:
            title, color = "Draw the DIALOGUE area", theme.DIALOGUE
            hint = "Drag one box around the dialogue box, including the name line on top."
        keep = []
        other = self._screen_rect("text" if which == "name" else "name")
        if other:
            keep = [(other, "DIALOGUE" if which == "name" else "NAME",
                     theme.DIALOGUE if which == "name" else theme.NAME)]
        self._picker = RegionPicker(hint, title=title, color=color, keep=keep,
                                    reader=self._area_reader())

        def done(rect):
            s = self.cfg.settings
            if s.target_window:
                hwnd = self._resolve_hwnd()
                client = winapi.client_rect_screen(hwnd) if hwnd else None
                if not client or client[2] <= 0:
                    self._set_status("Lost the game window: try again")
                else:
                    regs = self.cfg.window_regions(s.target_window["exe"])
                    regs[which] = rect_to_frac(rect, client)
                    regs["aspect"] = client[2] / client[3]
            elif which == "name":
                s.ocr_name_region = rect
            else:
                s.ocr_text_region = rect
            self.cfg.save()
            self._apply_capture()
            self.show()
            self._flash_region()
            if which == "name":
                self._set_status("Name area set: speaker names are now read only from there")

        self._picker.picked.connect(done)
        self._picker.cancelled.connect(self.show)
        QTimer.singleShot(200, self._picker.show)

    def _area_reader(self):
        """The region picker's live check: the text OCR reads from a box (the engine and
        options reading uses, off the UI thread)."""
        self._apply_ocr_options()
        opts = self.ocr.opts

        def read(img) -> str:
            ocr = make_ocr(opts)
            return " ".join(ocr.read_lines(img, opts)).strip()
        return read

    def _clear_name_area(self):
        s = self.cfg.settings
        if s.target_window:
            self.cfg.window_regions(s.target_window["exe"])["name"] = None
        else:
            s.ocr_name_region = None
        self.cfg.save()
        self._apply_capture()
        self._set_status("Name area removed: the name is taken from the top line again")

    def _screen_rect(self, which: str = "text"):
        spec = self.ocr.spec
        area = spec.name if which == "name" else spec.text
        if not area:
            return None
        if spec.mode == "screen":
            return area
        hwnd = self._resolve_hwnd()
        return frac_to_rect(area, winapi.client_rect_screen(hwnd)) if hwnd else None

    def _flash_region(self):
        rect = self._screen_rect()
        if not rect:
            self._set_status("No area to show (or the game window isn't open)")
            return
        self._flashes = [AreaFlash(rect, QColor(theme.DIALOGUE))]
        name = self._screen_rect("name")
        if name:
            self._flashes.append(AreaFlash(name, QColor(theme.NAME)))
        for f in self._flashes:
            f.show()

    # ================================================================= OCR
    def _update_ocr_button(self):
        if not hasattr(self, "btn_ocr"):
            return
        running = self.ocr.running
        key = self.cfg.settings.hotkeys.get("toggle", "")
        # The page's one primary button: "Start reading (F9)", a red "Stop (F9)" while
        # reading.
        self.btn_ocr.setText(("Stop" if running else "Start reading") +
                             (f"  ({key})" if key else ""))
        self.btn_ocr.setAccessibleName("Stop reading" if running else "Start reading")
        if self.btn_ocr.property("tone") != ("danger" if running else ""):
            set_tone(self.btn_ocr, "danger" if running else "")
        self.btn_ocr.setIcon(theme.icon("square" if running else "play", "ON_ACCENT", 15))
        self._sync_big_button()
        self._update_reading_state()
        if hasattr(self, "tray"):
            self.tray.update_state()
        self._update_chat_head()

    def _toggle_ocr(self):
        if self.ocr.running:
            self.ocr.stop()
            self._end_session()
            self._stop_skip()
            self._set_status("Stopped")
        else:
            if not getattr(self, "_vs_ok", False):    # reading needs voices: start VoiceStudio
                self._vs_autostart_armed = True
                self._check_health()
            self._apply_capture()
            self.ocr.start()
            if self.ocr.running:
                t = self.cfg.settings.target_window or {}
                self.cfg.touch_game(self.game, t.get("exe", ""), t.get("title", ""))
                self._refresh_recent()
                self._start_session()
                self._sync_ocr_pause()
        self._update_ocr_button()
        self._update_stats()

    def _apply_ocr_options(self):
        s = self.cfg.settings
        mode, color, learned = s.ocr_mode, s.text_color, None
        if mode == "learn":
            learned = self.cfg.learned_text_colour(self.game)
            from ..sources.ocr_source import _is_english
            paddle = s.ocr_engine == "paddle" and _is_english(s.ocr_language)
            if learned and not paddle:
                # Windows OCR: clean the image down to the learned dialogue colour.
                mode, color = "color", learned
        self.ocr.opts = OcrOptions(s.ocr_language, mode, color, s.color_tolerance,
                                   list(s.ignore_words), s.ocr_engine, s.ocr_gpu, learned)
        if hasattr(self, "settings_view"):
            self.settings_view.show_learned_colour(learned)

    def _grab_text_now(self):
        """Capture the reading area right now (hides this window if it might be in the way)."""
        spec = self._spec()
        if not spec.text:
            return None
        hide = not (spec.mode == "window" and spec.background)
        if hide:
            self.hide()
            QApplication.processEvents()
            time.sleep(0.3)
        cap = Capturer()
        self._test_name_img = None
        try:
            img, self._test_name_img = cap.grab_pair(spec)
        except Exception as e:
            self._set_status(str(e))
            img = None
        finally:
            cap.close()
            if hide:
                self.show()
        return img

    def _run_test_ocr(self, img):
        s = self.cfg.settings
        self._apply_ocr_options()
        ocr = make_ocr(self.ocr.opts)
        reading = ocr.read_dialogue(img, self.ocr.opts)
        name_img = getattr(self, "_test_name_img", None)
        name_read = ocr.read_name(name_img, self.ocr.opts) if name_img is not None else None
        processed = preprocess.process(img, s.ocr_mode, s.text_color, s.color_tolerance)
        speaker, text, fixes = self._interpret(reading.lines, reading.result.boxes, name_read,
                                               reading.result.top_styled)
        src = " (from the name area)" if name_read is not None else ""
        out = [f"Name{src}: "
               f"{speaker if speaker != NARRATOR else '(none, so this counts as narration)'}",
               f"Text: {text or '(nothing to read)'}", "",
               f"Read from the {reading.used} image. Raw OCR lines:"]
        out += [f"   {r[0]}" for r in reading.raw] or ["   (none)"]
        if reading.result.dropped:
            out += ["", "Skipped:"] + [f"   {t!r}: {why}" for t, why in reading.result.dropped]
        if fixes:
            out += ["", "Fixed:"] + [f"   {a} → {b}" for a, b in fixes]
        return processed, "\n".join(out)

    def _lang_changed(self):
        self.cfg.settings.ocr_language = self.ed_lang.text().strip() or "en-US"
        self.cfg.save()
        self._apply_ocr_options()

    # =============================================================== lines
    def _load_game(self, game: str):
        switched = game != getattr(self, "game", None)
        self.game = game
        self.cfg.character(game, NARRATOR)
        n = self.cfg.absorb_groups(game)         # "Everybody" etc. from before: the narrator's
        if n:
            applog.log("app", f"{game}: {n} group speaker(s) folded into the narrator")
        if switched and getattr(self, "clock", None) is not None:
            self._start_session()                # play time belongs to the new game
        if hasattr(self, "playlog"):
            self._load_script(game)
            self._update_timer()
        if hasattr(self, "ocr"):
            self._apply_ocr_options()            # this game's learned text colour
        if hasattr(self, "shots"):
            self.shots.refresh_game()
        if hasattr(self, "chars"):
            self.chars.set_emotion_master(self.cfg.emotion_on(game))   # per-game override
        if hasattr(self, "presets_view") and switched:
            self._reload_presets()               # this game's voices and their names here
        self._reload_characters()
        if hasattr(self, "cast") and hasattr(self, "bank"):
            self._sync_busy()                    # voice states on the cast rows
        if hasattr(self, "fixups"):
            self.fixups.reload()
        if hasattr(self, "cb_recent"):
            i = self.cb_recent.findData(game)
            if i >= 0:
                self.cb_recent.setCurrentIndex(i)
        if hasattr(self, "lbl_game"):
            self.lbl_game.setText(game)
            self._update_stats()
            # A new game without a reading area: open the setup straight away.
            if not self._spec().text:
                QTimer.singleShot(400, lambda: self._toast(
                    "New game: press F6 in the game to mark the name and dialogue "
                    "(or open Game setup)"))

    def _designs(self) -> dict[str, dict]:
        return {n: self.cfg.design(self.game, n) for n in self.cfg.met_characters(self.game)}

    def _voice_label(self, name: str, game: str | None = None) -> str:
        game = game or self.game
        rec = self.cfg.characters(game).get(name or NARRATOR) or {}   # (a look-up: adds no one)
        ov = rec.get("voice_override", "")
        if ov.startswith("sapi:"):
            return "Windows voice"
        if ov.startswith("vs:"):
            return "my VoiceStudio voice"
        d = self.cfg.design(game, name)
        return d.get("label") if rec.get("preset") else "custom voice"

    def _reload_characters(self):
        chars = self.cfg.met_characters(self.game)
        if hasattr(self, "presets_view"):          # (the gallery's "make from a character")
            self.presets_view.characters = [n for n in chars if n != NARRATOR]
            info = {}
            for n, r in chars.items():
                if n == NARRATOR:
                    continue
                rr = dict(r)
                rr["_voice_name"] = self._voice_label(n)
                info[n] = rr
            self.presets_view.set_cast(info)
            self.presets_view.set_needs(self._need_voice(chars))
        self.chars.load(chars, self._designs())
        if hasattr(self, "history"):               # "Cross Realms · 1,396 lines"
            self.history.game_name = self.game or ""
            self.history._update_subtitle()
        if hasattr(self, "chars_page"):            # "Cross Realms · 35 characters"
            n = sum(1 for k in chars if k != NARRATOR)   # (as the stats and Games count)
            sub = self.chars_page.header.subtitle
            sub.setText(f"{self.game} · {n} character{'s' if n != 1 else ''}"
                        if self.game else "")
            sub.setVisible(bool(self.game))
        if hasattr(self, "presets_view"):          # (a voice may have changed hands)
            self._cast_selection_changed(self.chars.md.current())
        if hasattr(self, "cast"):
            self.cast.set_characters(chars, {n: self._voice_label(n) for n in chars})

    def _update_stats(self):
        chars = [k for k in self.cfg.met_characters(self.game) if k != NARRATOR]
        info = self.cfg.settings.games.get(self.game, {})
        self.lbl_stats.set_chips(stats_chips(len(chars), int(info.get("lines", 0)),
                                             self.ocr.running, info.get("last_played", 0)))
        self._update_checklist()
        self._update_read_progress()

    def _cast_selection_changed(self, name):
        """The Voices page marks the voice of the character selected on the Cast page."""
        rec = self.cfg.characters(self.game).get(name) if name else None
        pid = "" if not rec or rec.get("voice_override") else (rec.get("preset") or "")
        who = "Narrator" if name == NARRATOR else (name or "")
        self.presets_view.set_current(pid, who if pid else "")

    def _show_cast_character(self, game: str, name: str):
        self._switch_game(game)
        self.tabs.setCurrentWidget(self.chars)
        self.chars.select(name)

    # ------------------------------------------------------- play time
    def _start_session(self):
        self._end_session()
        self.history.new_session()
        self.clock = PlayClock(self.playlog, self.game)
        self._update_timer()

    def _end_session(self):
        if self.clock is not None:
            self.clock.flush()
            self.clock = None
        self._update_timer()

    def _update_timer(self, counting: bool | None = None):
        """counting: the play clock is running (reading, game in front, voice not paused);
        None = work it out from the clock."""
        if not hasattr(self, "lbl_timer"):
            return
        total = self.playlog.total_seconds(self.game)
        if self.clock is None:
            self.lbl_timer.setText(f"·  {fmt_duration(total, short=True)} played"
                                   if total else "")
            self.lbl_timer.set_tip(f"Play time in {self.game}: "
                                   f"{fmt_duration(total, short=True)}" if total else "")
            return
        if counting is None:
            counting = self.clock.counting
        cur = self.clock.session.seconds
        n = self.clock.session.lines
        paused = "" if counting else (", paused (idle)" if self.clock.idle else ", paused")
        self.lbl_timer.setText(f"·  {fmt_duration(cur)}" + paused +
                               f"  ·  {n} line{'s' if n != 1 else ''} this session"
                               f"  ({fmt_duration(total, short=True)} total)")
        s = self.clock.session
        avg = f"{s.avg_delay:.2f} s" if s.avg_delay is not None else "–"
        self.lbl_timer.set_tip(
            f"This session: {s.lines} lines, {s.words:,} words, {s.new_chars} new "
            f"characters\nVoice delay: {avg} average" +
            (f", {s.p90_delay:.2f} s for 9 in 10 lines" if s.p90_delay is not None else "") +
            (f"\nOCR mistakes fixed from the script: {s.fixed}" if s.fixed else "") +
            "\nThe timer pauses while the voice is paused, the game isn't in front, or "
            "no new line has come for 2 minutes.")


    # ============================================================ screenshots
    def _read_screenshot(self, img):
        """Screenshot tab: find the name + dialogue in a background thread."""
        import copy
        opts = copy.copy(self.ocr.opts)
        s = self.cfg.settings
        areas, aspect = None, None
        t = s.target_window or {}
        exe = t.get("exe") or (s.games.get(self.game) or {}).get("exe", "")
        if exe:
            areas = dict(self.cfg.window_regions(exe))
            aspect = areas.get("aspect")
            hwnd = self._resolve_hwnd() if t else 0
            if hwnd:
                cl = winapi.client_rect_screen(hwnd)
                if cl[2] > 0 and cl[3] > 0:
                    aspect = cl[2] / cl[3]

        def work():
            from ..sources.screenshot_reader import find_dialogue
            try:
                ocr_area = make_ocr(opts)
                ocr_full = make_ocr(opts, limit=1920, gpu=True)   # GPU: faster on big images
                res = find_dialogue(img, ocr_area, ocr_full, opts, areas, aspect)
                self.bridge.shot.emit(img, res, "")
            except Exception as e:
                self.bridge.shot.emit(img, None, str(e))
        threading.Thread(target=work, name="screenshot", daemon=True).start()

    def _fixup_from_screenshot(self, word: str):
        self.tabs.setCurrentWidget(self.fixups)
        self.fixups.add_rule_for(word)

    def _pick_game_menu(self, pos):
        """A menu of the games (the Screenshot page's game chip): read as another game."""
        m = QMenu(self)
        for i in range(self.cb_recent.count()):
            name = self.cb_recent.itemData(i)
            if not name:
                continue
            a = m.addAction(self.cb_recent.itemIcon(i), self.cb_recent.itemText(i),
                            lambda n=name: self._switch_game(n))
            a.setCheckable(True)
            a.setChecked(name == self.game)
        if not m.actions():
            m.addAction("No games yet").setEnabled(False)
        m.exec(pos)
        self.shots.refresh_game()

    # ---- Read page tabs: the live line + transcript, or a screenshot ----
    def _read_tab(self, which: str):
        self.read_stack.setCurrentIndex(1 if which == "shot" else 0)

    def _read_tab_shown(self, i: int):
        if hasattr(self.stage_bg, "set_plain"):
            self.stage_bg.set_plain(i == 1)
        if i == 1:                                # the Screenshot tab opened
            self.shots.refresh_game()
            self._warm_shot_engine()

    def _paste_screenshot(self):
        imgs = images_from_mime(QApplication.clipboard().mimeData())
        if not imgs:
            self._toast("The clipboard has no image: take a screenshot first (Win+Shift+S),"
                        " then press Ctrl+V.")
            return
        self.tabs.setCurrentWidget(self.shots)
        self.shots.add_images(imgs)

    def eventFilter(self, obj, e):
        if obj is getattr(self, "now_card", None) and e.type() == QEvent.Resize:
            self.speaker_edge.place(obj.height())
            return False
        if obj is getattr(self, "read_page", None):
            t = e.type()
            if t in (QEvent.DragEnter, QEvent.DragMove):
                md = e.mimeData()
                if md.hasImage() or md.hasUrls():
                    e.acceptProposedAction()
                    return True
            elif t == QEvent.Drop:
                imgs = images_from_mime(e.mimeData())
                if imgs:
                    e.acceptProposedAction()
                    self.tabs.setCurrentWidget(self.shots)
                    self.shots.add_images(imgs)
                    return True
        return super().eventFilter(obj, e)

    def _warm_shot_engine(self):
        """Start the whole-screenshot OCR engine in the background (~3 s, once), so the
        first dropped screenshot is read straight away."""
        if getattr(self, "_shot_warm", False):
            return
        self._shot_warm = True
        opts = self.ocr.opts
        threading.Thread(target=lambda: make_ocr(opts, limit=1920, gpu=True),
                         name="warm-ocr", daemon=True).start()

    def _on_shot(self, img, result, error: str):
        if error or result is None or not result.found:
            self.shots.show_result(img, result, "", "")
            if error:
                self._set_status(f"Screenshot: {error}")
            self.shots.done()
            return
        name, text = self._handle_reading(result.lines, result.boxes, result.info,
                                          auto_advance=False)
        self.shots.show_result(img, result, name, text)
        spoken = bool(text) and not (name == NARRATOR and not self.cfg.settings.read_narrator)
        if not spoken:
            self.shots.done()
            return
        self._shot_speaking = True
        self._shot_token = getattr(self, "_shot_token", 0) + 1
        token = self._shot_token
        # Safety net: if the line never finishes (stopped, replaced), move on anyway.
        QTimer.singleShot(60000, lambda: token == self._shot_token and self._shot_spoken())

    def _shot_spoken(self):
        if getattr(self, "_shot_speaking", False):
            self._shot_speaking = False
            self.shots.done()

    def _check_milestones(self):
        """A milestone just reached (1,000 lines, 10 hours, 7 days in a row…): a toast,
        once per game and milestone."""
        from ..playtime import current_streak, milestones
        g = self.game
        info = self.cfg.settings.games.setdefault(g, {})
        chars = self.cfg.characters(g)
        top = max((int(r.get("lines", 0)) for n, r in chars.items() if n != NARRATOR),
                  default=0)
        hours = self.playlog.total_seconds(g) / 3600
        got = milestones(int(info.get("lines", 0)), hours, top,
                         current_streak(self.playlog.per_day(g)))
        seen = set(info.get("milestones_seen") or [])
        new = [m for m in got if m not in seen]
        if not new:
            return []
        info["milestones_seen"] = sorted(seen | set(new))
        self.cfg.save_soon()
        if seen or len(new) == 1:             # (not the whole backlog on first run)
            self._toast(f"🏆 Milestone: {new[-1]}")
        return new

    # ======================================================== skipping
    def _init_skip_and_perf(self):
        """Skip detection (app/skip_gate.py), the batched transcript/history rows, and
        the UI-stall watchdog for the perf log."""
        self.skip = SkipGate(self.cfg.settings.skip_threshold_ms)
        self._skip_timer = QTimer(self, singleShot=True, timeout=self._skip_settle)
        self._pending_rows: list = []
        self._skip_seen: set = set()
        self._rows_timer = QTimer(self, singleShot=True, interval=500,
                                  timeout=self._flush_rows)
        self._ui_timer = QTimer(self, singleShot=True, interval=1000,
                                timeout=self._ui_refresh)
        self._line_source_was = ""
        self._last_arrival = None
        self._wd_last = time.perf_counter()
        self._watchdog = QTimer(self, interval=100, timeout=self._watchdog_tick)
        self._watchdog.start()

    def _ui_soon(self):
        if not self._ui_timer.isActive():
            self._ui_timer.start()

    def _ui_refresh(self):
        self._ui_timer.stop()
        seen, self._skip_seen = self._skip_seen, set()
        for n in seen:
            if n in self.cfg.characters(self.game):
                self.chars.ensure(n, self.cfg.character(self.game, n),
                                  self.cfg.design(self.game, n))
        self._reload_cast()
        self._update_stats()

    def _log_line(self, name: str, text: str, mood: str, colour: str, batch: bool):
        """Transcript and History rows: added at once, or in batches while skipping."""
        self._pending_rows.append((name, text, mood, colour))
        if batch:
            if not self._rows_timer.isActive():
                self._rows_timer.start()
            return
        self._flush_rows()

    def _flush_rows(self):
        self._rows_timer.stop()
        rows, self._pending_rows = self._pending_rows, []
        if not rows:
            return
        for name, text, mood, colour in rows:
            self.history.add(name, text, mood, colour)
            self.transcript.add(name, text, colour)
        self._transcript_speakers()

    def _watchdog_tick(self):
        now = time.perf_counter()
        late = (now - self._wd_last) * 1000 - 100
        self._wd_last = now
        sampler = perf.sampler()
        sampler.beat()
        if late > 150:
            perf.stall(late + 100, sampler.take())

    # ======================================================== auto-advance
    def _auto_toggled(self, on: bool):
        self.cfg.settings.auto_advance = on
        self.cfg.save()
        self._toast("Auto-advance on: the story moves on by itself after each line"
                    if on else "Auto-advance off")
        self._update_ocr_button()

    def _toggle_auto(self):
        self.cb_auto.setChecked(not self.cb_auto.isChecked())

    def _schedule_advance(self):
        s = self.cfg.settings
        if not (s.auto_advance and self.ocr.running and getattr(self, "_advance_ok", True)):
            return
        token = self._advance_token
        QTimer.singleShot(int(max(0.0, s.advance_delay) * 1000),
                          lambda: token == self._advance_token and self._advance())

    def _advance(self, hook: bool = True):
        s = self.cfg.settings
        if not (s.auto_advance and self.ocr.running) or self.player.paused:
            return
        if hook and self._advance_by_hook():
            return
        hwnd = self._resolve_hwnd()
        if not hwnd:                         # whole-screen mode: use the active window
            fg = int(winapi.user32.GetForegroundWindow() or 0)
            hwnd = fg if fg and fg != int(self.winId()) else 0
        if not hwnd:
            self._set_status("Auto-advance: pick the game window in Setup so I know where "
                             "to press")
            return
        click = None
        if s.advance_key == "click":
            # Click the middle of the reading area (the dialogue box), in client pixels.
            rect = self._screen_rect()
            cl = winapi.client_rect_screen(hwnd)
            if rect:
                click = (rect[0] + rect[2] // 2 - cl[0], rect[1] + rect[3] // 2 - cl[1])
            else:
                click = (cl[2] // 2, int(cl[3] * 0.85))
        winapi.send_advance(hwnd, s.advance_key, click)

    def _reload_cast(self):
        chars = self.cfg.met_characters(self.game)
        self.cast.set_characters(chars, {n: self._voice_label(n) for n in chars})

    def _show_line(self, name: str, text: str, rec: dict, design: dict, mood_hint: str = "",
                   label: str = ""):
        """label: the name to show when it isn't the voice's (a group, "Everybody",
        read in the narrator's voice)."""
        first = getattr(self, "_last_shown", None) is None
        self._last_shown = (name, text, rec, design, mood_hint, label)
        if first:
            self._update_start_steps()             # the steps make way for the line
        g = rec.get("gender", "unknown")
        who = label or ("Narrator" if name == NARRATOR else name)
        ring = "" if name == NARRATOR else theme.char_colour(rec)
        if hasattr(self, "chat_head"):
            from .characters_view import portrait_file as _pf
            face_ = _pf(rec)
            self._update_chat_head(speaker=who, ring=ring,
                                   image=str(face_) if face_ else None)
        if name != NARRATOR and hasattr(self, "settings_view"):
            self._test_speaker = name                 # Settings > Voice: the test line
            self.settings_view.set_test_example(name, ring, mood_hint)
        self._sync_busy(full=False)
        self.av.set_name(name, ring=ring)
        from .characters_view import portrait_file
        face = portrait_file(rec)
        self.av.set_image(face)
        self.speaker_edge.colour = ring            # (shown on the tag and the box now)
        self.bar_av.set_name(name, 22, ring)
        self.bar_av.set_image(face)
        self.bar_name.setText(who)
        for w in (self.bar_av, self.bar_name, self.bar_progress, self.bar_meter):
            w.show()
        new_line = getattr(self, "_shown_text", None) != text
        if new_line:
            fade_in(self.lbl_text)
        self.lbl_speaker.setText(who)
        ov = rec.get("voice_override")
        if ov:
            self.lbl_voice.setText(ov.split(":", 1)[-1])
        else:
            label = design.get("label") if rec.get("preset") else "Custom voice"
            self.lbl_voice.setText(f"{label}: {voices.instruct(design)}")
        # The stage: the name tag and the box's border in their colour, their portrait.
        voice_name = ov.split(":", 1)[-1] if ov else (
            design.get("label") if rec.get("preset") else "Custom voice")
        self.lbl_speaker.set_colour(ring)
        self.now_card.set_colour(ring)
        caption = voice_name or ""
        if label:                                  # a group: said in the narrator's voice
            caption = "Group · narrator's voice" + (f" ({caption})" if caption else "")
        if not ov and design:
            try:
                from .characters_view import CARD_MOODS
                vb = self.cfg.settings.vs_voice_bank
                made = sum(1 for m in CARD_MOODS
                           if (vb.get(self.bank._variant_key(design, m)) or {}).get("id"))
                if made:
                    caption += f" · {made} mood{'s' if made != 1 else ''} ready"
            except Exception:
                pass
        detail = ""
        if name != NARRATOR and not label:
            n_lines = int(rec.get("lines", 0) or 0)
            detail = " · ".join(x for x in (
                {"male": "Male", "female": "Female"}.get(g, ""),
                f"{n_lines:,} line{'s' if n_lines != 1 else ''} in this game" if n_lines
                else "") if x)
        self.stage_portrait.set_speaker(who, ring, face, caption, detail)
        self.lbl_speaker.set_gender("" if name == NARRATOR else g)
        prev = getattr(self, "_prev_line", None)
        if new_line and getattr(self, "_shown_text", None):
            prev = (getattr(self, "_shown_who", ""), getattr(self, "_shown_text", ""),
                    getattr(self, "_shown_ring", ""))
            self._prev_line = prev
        self._shown_who, self._shown_ring = who, ring
        if prev and prev[1]:
            import html as _h
            col = prev[2] or theme.resolve("TEXT_2")
            self.lbl_prev.setText(f'<span style="color:{col}">{_h.escape(prev[0])}</span>'
                                  f' · {_h.escape(prev[1])}')
        self.line_actions.show()
        self._sync_line_chips()
        mood, sure, why = "", 0, ""
        # The mood is shown only when it is acted out: Emotion off (Settings, this game or
        # this character) means the neutral voice, and no mood label either.
        if self.cfg.settings.expressive and self.cfg.emotion_on(self.game, name):
            d = emotion.parse(text, strength=self.cfg.settings.emotion_strength,
                              hint=mood_hint)
            mood, sure, why = d.mood, d.sure, d.why
        effect = emotion.split_hint(mood_hint)[1] or rec.get("effect", "")
        pill = ", ".join(x for x in (mood, {"phone": "on the phone", "radio": "over the radio"}
                                     .get(effect, "")) if x)
        self.mood_pill.setText(pill)
        self.mood_pill.setVisible(bool(pill))
        # the chip: the mood and how sure it is ("calm 82%"), and what it was read from
        self.mood_btn.setText(pill + (f"  {sure}%" if mood and sure else ""))
        self.mood_btn.setToolTip((f"Read as {mood} ({sure}% sure) from {why}. " if mood and why
                                  else "The mood this line is read in. ")
                                 + "Click to correct it")
        self.mood_btn.setVisible(bool(pill))
        # The line, split into the sentences the highlight steps through.
        self._shown_text = text
        self._shown_parts = split_sentences(text) or [text]
        self._shown_sentence = -2
        self.lbl_text.setText(text)
        if new_line:
            self.wave.set_parts(self._shown_parts)
            self.progress.set_value(0.0)
            self.bar_progress.set_value(0.0)
        self._float_line(None)

    def _float_line(self, html_text: str | None, progress: float | None = None):
        """Mirror the line (and progress) in the mini-player and the subtitles."""
        if progress is None or html_text is not None:
            self._subtitle_line(html_text)
        mp = getattr(self, "chat_head", None)
        if mp is None or not hasattr(mp, "set_line"):
            return
        if html_text is None:
            import html as _h
            html_text = _h.escape(getattr(self, "_shown_text", "") or "")
        # isHidden: the pill's own state (isVisible is False whenever another page is shown)
        mp.set_line(html_text, self.mood_pill.text() if not self.mood_pill.isHidden() else "")
        mp.set_progress(self.progress.value() if progress is None else progress)

    def _update_now_playing(self):
        """Highlight the sentence being spoken and move the progress line (every 200 ms;
        it only reads the player's position)."""
        self._update_reading_state()          # paused / resumed (cheap: only on change)
        if not hasattr(self, "progress") or not getattr(self, "_shown_parts", None):
            return
        tag, frac = self.player.current()
        uid = getattr(self, "_speaking_uid", None)
        if not (isinstance(tag, tuple) and len(tag) == 3 and tag[0] == uid):
            if not self.player.is_playing() and self.progress.value() > 0:
                self.wave.finish()
                self.progress.set_value(1.0)          # finished: full, all text plain
                self.bar_progress.set_value(1.0)
                if self._shown_sentence != -1:
                    self._shown_sentence = -1
                    self.lbl_text.setText(self._shown_text)
                    self._float_line(None, 1.0)
            return
        _uid, i, n = tag
        self.progress.set_value((i + frac) / max(1, n))
        spoken_ = self.queue.sentences.get(uid) or []
        j_ = match_sentence(spoken_[i], self._shown_parts) if i < len(spoken_) else -1
        level = self.player.level if not self.player.paused else 0.0
        if len(self._shown_parts) > 1 and j_ >= 0:
            self.wave.set_position(j_, frac, level)
        else:                                         # one sentence: the line's progress
            self.wave.set_position(0, self.progress.value(), level)
        self.bar_progress.set_value(self.progress.value())
        mp = getattr(self, "chat_head", None)
        if mp is not None and hasattr(mp, "set_progress"):
            mp.set_progress(self.progress.value())
        spoken = self.queue.sentences.get(uid) or []
        j = match_sentence(spoken[i], self._shown_parts) if i < len(spoken) else -1
        if j < 0 or len(self._shown_parts) < 2:
            return                                    # one sentence: nothing to step
        if j != self._shown_sentence:
            self._shown_sentence = j
            html = sentence_html(self._shown_parts, j)
            self.lbl_text.setText(html)
            self._float_line(html)


    # ---- Cast → Moods: the same line in every mood ----
    MOOD_DEMO = [("", "normal"), ("*Seductively* ", "seductive"), ("*moans softly* ", "aroused"),
                 ("*whispers* ", "whisper"), ("*smiles* ", "happy"), ("*sadly* ", "sad"),
                 ("*angrily* ", "angry")]
    MOOD_SAMPLE = "I've been waiting for you all night."

    def stats_text(self) -> tuple[str, str]:
        """(short text, tooltip) for the status bar: "OCR 94% · 1.0 s · 2 waiting"."""
        parts, tips = [], []
        score = getattr(self, "_last_ocr_score", None)
        if score is not None and self._text_source() != "hook" and not getattr(
                self, "_hook_live", False):
            parts.append(f"OCR {score * 100:.0f}%")
            tips.append(f"Text recognition was {score * 100:.0f}% sure of the last line")
        lat = getattr(self, "_last_latency", None)
        if lat:
            parts.append(f"{lat:.1f} s")
            tips.append(f"The voice started {lat:.2f} s after the line appeared")
        waiting = int(getattr(self.vs, "queued", 0) or 0) + int(self.queue.prefetching or 0)
        if waiting:
            parts.append(f"{waiting} waiting")
            tips.append(f"{waiting} voice request{'s' if waiting != 1 else ''} waiting for "
                        "VoiceStudio (lines and lines made ahead)")
        return "  ·  ".join(parts), "\n".join(tips)

    def _update_stats_segment(self):
        text, tip = self.stats_text()
        if (text, tip) == getattr(self, "_stats_shown", None):
            return                                 # (200 ms timer: only on change)
        self._stats_shown = (text, tip)
        self.st_stats.set(text, tip=tip)
        self.st_stats.setVisible(bool(text))

    def _update_speaking(self):
        self._update_vs_light()                  # busy / waiting (reads flags only)
        self._update_stats_segment()
        self._update_now_playing()
        on = self.player.is_playing() and not self.player.paused
        self.meter.push(self.player.level if on else 0.0)
        self.bar_meter.push(self.player.level if on else 0.0)
        self._update_console()
        if self.tabs.currentWidget() is self.presets_view:      # Voices page preview
            m = self.presets_view.meter()
            if m is not None:
                m.push(self.player.level if on else 0.0)
        if hasattr(self, "chat_head") and self.chat_head.isVisible():
            self.chat_head.set_level(self.player.level if on else 0.0)

    def _read_names_toggled(self, on: bool):
        self.cfg.settings.read_names = on
        self.cfg.save()
        if hasattr(self, "settings_view"):
            self.settings_view.cb_names.blockSignals(True)
            self.settings_view.cb_names.setChecked(on)
            self.settings_view.cb_names.blockSignals(False)


    # ================================================== pause when away
    def _check_away(self):
        """Pause the voice and stop looking at the screen while another program is in
        front of the game; carry on when the game is back."""
        s = self.cfg.settings
        exe = (s.target_window or {}).get("exe", "")
        front = not exe or not winapi.is_away(winapi.foreground_kind(), exe)
        if self.clock is not None:      # play time: reading, game in front, voice not paused
            counting = self.ocr.running and front and not self.player.paused
            self.clock.tick(time.time(), counting,      # ... and voices being spoken
                            speaking=self.player.is_playing())
            self._timer_ticks = getattr(self, "_timer_ticks", 0) + 1
            if self._timer_ticks % 4 == 0:
                self._update_timer(self.clock.counting)     # (off when idle, too)
        if front:
            self._away_override = False             # "Resume" lasts until it's back
        away = bool(s.pause_when_away and exe and self.ocr.running and not front
                    and not getattr(self, "_away_override", False))
        if away and not self._auto_paused:
            self._auto_paused, self._was_paused = True, self.player.paused
            self._sync_ocr_pause()
            if not self.player.paused:
                self._toggle_pause()
            self._status_msg("Paused: the game isn't in front (Settings → pause when I "
                             "switch to another program)", 4000)
            self._update_chat_head()
        elif not away and self._auto_paused:
            self._auto_paused = False
            self._sync_ocr_pause()
            if self.player.paused and not self._was_paused:   # a manual pause stays
                self._toggle_pause()
            self._update_chat_head()

    # ============================================================ controls
    def _toggle_pause(self):
        if self.clock is not None:          # count play time up to the press, not after
            self.clock.tick(time.time(), self.clock.counting)
        self.player.paused = not self.player.paused
        if self.clock is not None:
            if self.player.paused:
                self.clock.tick(time.time(), False)
            self._update_timer(self.clock.counting and not self.player.paused)
        self._sync_big_button()
        if hasattr(self, "tray"):
            self.tray.update_state()
        self._update_chat_head()

    def _big_button(self):
        """The transport's big button: start reading when stopped, else pause / resume."""
        if not self.ocr.running:
            self._toggle_ocr()
        else:
            self._toggle_pause()

    def _sync_big_button(self):
        """▶ while stopped or paused, II while reading: the icon never contradicts the
        state, and the tooltip says what a click does."""
        if not hasattr(self, "btn_pause"):
            return
        keys = self.cfg.settings.hotkeys
        if not self.ocr.running:
            ic, tip = "play", "Start reading" + (f"   {keys['toggle']}" if keys.get("toggle")
                                                  else "")
        elif self.player.paused:
            ic, tip = "play", "Resume" + (f"   {keys['pause']}" if keys.get("pause") else "")
        else:
            ic, tip = "pause", "Pause" + (f"   {keys['pause']}" if keys.get("pause") else "")
        self.btn_pause.setIcon(theme.icon(ic, "BG", 18))
        self.btn_pause.setToolTip(tip)
        self.btn_pause.setAccessibleName(tip.split("   ")[0])

    def _stop_voice(self):
        self._mood_demo.clear()
        self.queue.stop()                    # audio, waiting requests and guesses
        self._ahead_token += 1
        if hasattr(self, "skip"):
            self._stop_skip()                # a held (skipped) line isn't spoken later

    def _mute(self, on: bool):
        self.cfg.settings.muted = on
        self.btn_mute.setIcon(theme.icon("volume-x" if on else "volume-2", theme.TEXT_2, 16,
                                         active=theme.TEXT))
        self.player.volume = 0.0 if on else self.cfg.settings.volume
        self.cfg.save()
        self._update_chat_head()

    def _volume(self, v: int):
        self.cfg.settings.volume = v / 100
        if not self.cfg.settings.muted:
            self.player.volume = v / 100
        self.cfg.save()

    def _speed(self, v: int):
        self.cfg.settings.speed = v / 100
        self.lbl_speed.setText(f"{v / 100:.2f}×")
        self.cfg.save()

    def _apply_hotkeys(self):
        hk = self.cfg.settings.hotkeys
        actions = {
            "toggle": (hk.get("toggle", ""), self._toggle_ocr),
            "replay": (hk.get("replay", ""), self.queue.replay),
            "pause": (hk.get("pause", ""), self._toggle_pause),
            "stop": (hk.get("stop", ""), self._stop_voice),
            "advance": (hk.get("advance", "F7"), self._toggle_auto),
            "areas": (hk.get("areas", "F6"), self._pick_areas_sequence),
            "subtitles": (hk.get("subtitles", ""), self._toggle_subtitles),
            "face": (hk.get("face", ""), lambda: self._grab_speaker_face()),
        }
        hk = {a: seq for a, (seq, _fn) in actions.items()}
        errors = self.hotkeys.set(actions)
        if hasattr(self, "settings_view"):
            self.settings_view.set_hotkey_problems(errors)
        parts = [f"{hk[a]} {label}" for a, label in
                 (("toggle", "start/stop"), ("replay", "replay"), ("pause", "pause"),
                  ("stop", "stop"), ("advance", "auto-advance"), ("areas", "areas"),
                  ("subtitles", "subtitles"), ("face", "portrait"))
                 if hk.get(a)]
        self.lbl_keys.setText("   ".join(parts) if parts else "")
        self._fit_status_keys()
        key = hk.get("areas")
        if hasattr(self, "btn_areas"):
            self.btn_areas.setToolTip("Pick name + dialogue areas from the game" +
                                      (f"   {key}" if key else ""))
        self._update_ocr_button()
        self._update_checklist()
        if hasattr(self, "tray"):
            self.tray.update_state()
        if errors:
            self._set_status("; ".join(errors))

    # ============================================================== voices
    def _vs_changed(self):
        s = self.cfg.settings
        self.vs.base_url = s.voicestudio_url.rstrip("/")
        self.vs.api_key = s.voicestudio_api_key
        self.vs.num_step = QUALITY_STEPS.get(s.vs_quality)
        self.vs.model = s.vs_model.strip() or "tts-1"
        self.vs._ok_until = 0
        self._refresh_voices()
        self._check_health()

    def _refresh_voices(self):
        def work():
            profiles = []
            if self.vs.available():
                if not self._cleaned_legacy:
                    self._cleaned_legacy = True
                    n = self.bank.cleanup_legacy()
                    # Clones no voice uses any more (e.g. the old built-in voice set).
                    n += len(self.bank.prune(self.cfg.used_voice_keys()))
                    if n:
                        try:
                            self.bridge.status.emit(f"Removed {n} old voice(s) from "
                                                    "VoiceStudio")
                        except RuntimeError:
                            return
                profiles = self.vs.profiles()
                tags = sorted(self.vs.expression_tags())
            else:
                tags = None
            sapi = self.sapi.voices()
            try:                                     # the window may have closed meanwhile
                if tags is not None:
                    self.bridge.tags.emit(tags)
                self.bridge.voices.emit(profiles, sapi)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="vs-voices", daemon=True).start()

    def _on_voices(self, profiles: list, sapi: list):
        self._vs_profiles, self._sapi_voices = profiles, sapi
        self.chars.set_sources(self.cfg.settings.presets, profiles, sapi)
        self.presets_view.set_vs_voices(profiles, self._vs_users())
        self._reload_cast()

    def _check_health(self):
        def work():
            ok = self.vs.available()
            try:
                self.bridge.health.emit(ok)
            except RuntimeError:                 # the window closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()

    def _use_windows_voices(self):
        self.queue.prefer_sapi = True
        self._sync_vs_banner()
        self._toast("Using the Windows voices until VoiceStudio is back")

    def _sync_vs_banner(self):
        if not hasattr(self, "vs_banner"):
            return
        ok = getattr(self, "_vs_ok", False)
        if ok and self.queue.prefer_sapi:          # back: its voices again
            self.queue.prefer_sapi = False
            self._toast("VoiceStudio is back: character voices again")
        starting = self.vs_starter.starting
        self.vs_banner.set_text("Starting VoiceStudio…" if starting else
                                "VoiceStudio isn't running, so the character voices can't "
                                "be made.")
        self.b_vs_banner_start.setVisible(not starting)
        self.vs_banner.setVisible(not ok and not self.queue.prefer_sapi)

    def _on_health(self, ok: bool):
        was = getattr(self, "_vs_ok", False)
        self._vs_ok = ok
        self._sync_vs_banner()
        if hasattr(self, "presets_view"):          # what makes the voices (Voices page)
            eng = str((self.vs.info or {}).get("engine") or "") if ok else ""
            base = eng.split("-")[0].lower()
            eng = {"omnivoice": "OmniVoice"}.get(base, base.capitalize()) if base else ""
            self.presets_view.backend = f"VoiceStudio · {eng}" if eng else "VoiceStudio"
        st = self.vs_starter
        if ok:
            if st.started_at:
                self._toast("VoiceStudio is ready")
            st.ready()
        else:
            if getattr(self, "_vs_autostart_armed", False):
                self._vs_autostart_armed = False
                self._start_vs_async(manual=False)
            if st.timed_out():
                st.ready()
                self._toast("VoiceStudio didn't start. Open it yourself, then VN Reader "
                            "connects by itself.", theme.WARN)
        # Check every second while it starts, else every 5 s.
        self._health_timer.setInterval(1000 if st.starting else 5000)
        self._update_vs_light()
        if ok and not was:
            self._refresh_voices()
            self._start_voice_prep()
        self._update_checklist()

    def _start_voicestudio(self):
        """Status light menu: start it now (also when auto-start is off)."""
        self.vs_starter.started_at = 0.0
        self._start_vs_async(manual=True)

    def _start_vs_async(self, manual: bool):
        """Start VoiceStudio from a worker: checking whether it already runs (tasklist)
        and launching it took up to ~2 s of frozen window on the UI thread."""
        if getattr(self, "_vs_start_busy", False):
            return
        self._vs_start_busy = True
        s = self.cfg.settings
        url, exe = s.voicestudio_url, s.vs_exe
        enabled = True if manual else s.vs_autostart

        def work():
            try:
                res = self.vs_starter.maybe_start(url, exe, enabled)
            except Exception as e:                    # never lose the busy flag
                applog.error("voice", f"couldn't start VoiceStudio: {e}")
                res = "failed"
            try:
                self.bridge.vs_started.emit(res, manual)
            except RuntimeError:                      # the window closed meanwhile
                pass
        threading.Thread(target=work, name="vs-start", daemon=True).start()

    def _on_vs_started(self, res: str, manual: bool):
        self._vs_start_busy = False
        if manual:
            msg = {"started": "Starting VoiceStudio…",
                   "running": "VoiceStudio is open and still loading",
                   "not-found": "VoiceStudio isn't installed where expected: set its "
                                "program in Settings → Voice",
                   "not-local": "VoiceStudio runs on another computer: start it there",
                   "failed": "Couldn't start VoiceStudio"}.get(res, "")
        else:
            msg = {"started": "Starting VoiceStudio…",
                   "not-found": "VoiceStudio isn't installed where expected: set its "
                                "program in Settings → Voice"}.get(res, "")
        if msg:
            self._status_msg(msg, 8000 if res == "not-found" else 6000)
        self._health_timer.setInterval(1000 if self.vs_starter.starting else 5000)
        self._update_vs_light()
        if manual:
            self._check_health()

    def _update_vs_light(self):
        """The VoiceStudio status light: ready, making a voice, starting or offline."""
        if not hasattr(self, "st_vs"):
            return
        ok = getattr(self, "_vs_ok", False)
        vs, st = self.vs, self.vs_starter
        if ok and (vs.busy or vs.queued):
            q = vs.queued
            eng = getattr(vs, "working_engine", "") or getattr(vs, "last_engine", "") \
                or "OmniVoice"
            state = (f"VoiceStudio: making voice ({eng})" + (f", {q} waiting" if q else ""),
                     "ACCENT", True)
        elif ok:
            state = ("VoiceStudio", "OK", False)
        elif st.starting:
            state = ("Starting VoiceStudio…", "WARN", True)
        else:
            state = ("VoiceStudio offline", "DANGER", False)
        if getattr(self, "_vs_state", None) == state:
            return
        self._vs_state = state
        info = vs.info or {}
        q_label = {"fast": "Instant", "balanced": "Balanced", "best": "Best"}.get(
            self.cfg.settings.vs_quality, "")
        lines = []
        if ok:
            dev = info.get("device", "")
            lines.append("Connected" + (f" on {dev}" if dev else "") +
                         (f", version {info['version']}" if info.get("version") else ""))
        elif st.starting:
            lines.append("VoiceStudio is starting. Windows voices are used until it's ready.")
        else:
            lines.append("Windows voices are used until VoiceStudio runs. Click to start it.")
        if ok:
            now = getattr(vs, "working_engine", "")
            last = getattr(vs, "last_engine", "")
            if now:
                lines.append(f"Making a voice now with: {now}")
            elif last:
                lines.append(f"Last voice made with: {last}")
            lines.append("Lines: OmniVoice")
        if q_label:
            lines.append(f"Speed / quality: {q_label}")
        last = getattr(self, "_last_latency", None)
        if last is not None:
            lines.append(f"Last line started {last:.1f} s after the text appeared")
        if vs.last_error:
            when = time.strftime("%H:%M", time.localtime(vs.last_error_at))
            lines.append(f"Last error ({when}): {vs.last_error[:160]}")
        self.st_vs.set(state[0], state[1], pulse=state[2], tip="\n".join(lines))
        if hasattr(self, "settings_view"):
            dev = info.get("device", "")
            if "(" in dev:                          # "cuda (NVIDIA GeForce RTX 3060 Ti)"
                dev = dev.split("(", 1)[1].rstrip(")")
            for junk in ("NVIDIA ", "GeForce ", "AMD ", "Radeon "):
                dev = dev.replace(junk, "")
            detail = " · ".join(x for x in (self.cfg.settings.voicestudio_url.replace(
                "http://", ""), "OmniVoice", dev.strip()) if x) if ok else (
                lines[0] if lines else "")
            self.settings_view.set_vs_status(state[0], state[1], detail,
                                             offline=not ok and not st.starting)

    def _vs_menu(self, at):
        m = QMenu(self)
        if not getattr(self, "_vs_ok", False):
            m.addAction(theme.icon("play", "TEXT_2", active="ON_ACCENT"), "Start VoiceStudio",
                        self._start_voicestudio)
        m.addAction(theme.icon("refresh-cw", "TEXT_2", active="ON_ACCENT"), "Check again",
                    lambda: (setattr(self.vs, "_ok_until", 0), self._check_health()))
        m.addAction(theme.icon("gauge" if theme.has_icon("gauge") else "settings", "TEXT_2",
                               active="ON_ACCENT"), "Speed and quality…",
                    self._open_voice_settings)
        if self.vs.last_error:
            m.addSeparator()
            m.addAction(theme.icon("copy", "TEXT_2", active="ON_ACCENT"), "Copy last error",
                        lambda: QApplication.clipboard().setText(self.vs.last_error))
        m.exec(at - QPoint(0, m.sizeHint().height() + 4))

    # ================================================= line quick actions
    def _line_action(self, action: str, speaker: str, text: str):
        """Transcript / History: replay, copy, bookmark, fix pronunciation, speaker."""
        if action == "replay":
            self._speak(speaker, text)
        elif action == "copy":
            who = "" if speaker == NARRATOR else f"{speaker}: "
            QGuiApplication.clipboard().setText(who + text)
            self._status_msg("Copied", 1500)
        elif action == "bookmark":
            marks = self.cfg.settings.bookmarks
            mark = {"game": self.game, "speaker": speaker, "text": text,
                    "t": time.time(), "note": ""}
            marks.append(mark)
            self.cfg.save()
            self.history.set_bookmarks(marks)
            self._toast("Bookmarked ⭐ (History → Quotes)",
                        action=("Undo", lambda: self._unbookmark(mark)))
        elif action == "fix":
            known = list(self.cfg.characters(self.game)) + [speaker]
            odd = ocr_filter.unknown_words(text, known)
            self.tabs.setCurrentWidget(self.fixups)
            self.fixups.add_rule_for(odd[0] if odd else "")
        elif action == "speaker":
            self._wrong_speaker(speaker, text)
        elif action == "mood":
            self._wrong_mood(speaker, text)
        elif action == "group":
            self._toggle_group(speaker)
        elif action.startswith("gender:"):
            self._move_character(speaker, action.split(":", 1)[1])
            self.transcript.viewport().update()

    def _toggle_group(self, speaker: str):
        """A group-looking name ("Tom and Jerry"): one real character (own voice, in the
        Cast), or a group again (read by the narrator, not counted)."""
        real = speaker not in self.cfg.not_groups(self.game)
        self.cfg.set_not_group(self.game, speaker, real)
        if not real:
            self.cfg.absorb_groups(self.game)
        self._reload_characters()
        self._update_stats()
        self._toast(f"“{speaker}” is one character now: their own voice from the next line"
                    if real else f"“{speaker}” is a group again: the narrator reads it",
                    action=("Undo", lambda: self._toggle_group(speaker)))

    def _wrong_mood(self, speaker: str, text: str, at=None):
        """Pick this line's mood by hand: kept for the line (this game), replayed now."""
        from PySide6.QtGui import QCursor
        m = QMenu(self)
        cur = self._mood_fix(speaker, text)
        names = [x.name for x in emotion.MOODS]
        for key, title in [("", "Neutral (no mood)")] + [(n, n.capitalize()) for n in names]:
            a = m.addAction(title, lambda k=key: self._set_mood_fix(speaker, text, k))
            a.setCheckable(True)
            a.setChecked(cur == key)
        if cur is not None:
            m.addSeparator()
            m.addAction("Back to automatic",
                        lambda: self._set_mood_fix(speaker, text, None))
        m.exec(at or QCursor.pos())

    def _set_mood_fix(self, speaker: str, text: str, mood: str | None, replay: bool = True):
        fixes = self.cfg.game_info(self.game).setdefault("mood_fixes", {})
        voice = NARRATOR if self.cfg.is_group(self.game, speaker) else speaker
        key = self._mood_key(voice, text)            # a group's line: the narrator's
        old = fixes.get(key)
        if mood is None:
            fixes.pop(key, None)
        else:
            fixes[key] = mood
        self.cfg.save()
        shown = (mood or "neutral") if mood is not None else ""
        self.transcript.set_mood(speaker, text, shown)
        if replay:
            self._speak(speaker, text)
        learned = self._learn_mood(voice, text, mood) if replay and mood is not None else ""
        self._toast(learned or f"Mood for this line: {shown or 'automatic'}",
                    action=("Undo", lambda: self._set_mood_fix(speaker, text, old, False)))

    def _unbookmark(self, mark: dict):
        marks = self.cfg.settings.bookmarks
        if mark in marks:
            marks.remove(mark)
            self.cfg.save()
            self.history.set_bookmarks(marks)

    def _quote_note(self, i: int, note: str):
        marks = self.cfg.settings.bookmarks
        if 0 <= i < len(marks):
            marks[i]["note"] = note
            self.cfg.save()
            self.history.set_bookmarks(marks)

    def _quote_delete(self, i: int):
        marks = self.cfg.settings.bookmarks
        if 0 <= i < len(marks):
            mark = marks.pop(i)
            self.cfg.save()
            self.history.set_bookmarks(marks)
            self._toast("Quote removed", action=("Undo", lambda: (
                marks.insert(min(i, len(marks)), mark), self.cfg.save(),
                self.history.set_bookmarks(marks))))

    def _wrong_speaker(self, speaker: str, text: str):
        """Pick who really said the line: the counts move over and it is spoken again
        in that voice."""
        names = [n for n in self.cfg.characters(self.game) if n != speaker]
        if not names:
            return
        m = QMenu(self)
        m.setTitle("Who said it?")
        for n in sorted(names, key=lambda n: (n != NARRATOR, n.lower())):
            m.addAction("Narrator" if n == NARRATOR else n,
                        lambda n=n: self._reassign_line(speaker, text, n))
        m.exec(self.cursor().pos())

    def _reassign_line(self, old: str, text: str, new: str, learn: bool = True):
        chars = self.cfg.characters(self.game)
        if old in chars:
            chars[old]["lines"] = max(0, int(chars[old].get("lines", 0)) - 1)
        rec = self.cfg.character(self.game, new)
        rec["lines"] = int(rec.get("lines", 0)) + 1
        self.cfg.save_soon()
        self.transcript.rename_speaker(text, old, new)
        self.history.rename_speaker(text, old, new)
        self._reload_cast()
        self._speak(new, text)
        learned = self._learn_speaker(old, new) if learn else ""
        self._toast(learned or f"Now {('the narrator' if new == NARRATOR else new)}'s line",
                    action=("Undo", lambda: self._reassign_line(new, text, old, learn=False)))

    # ===================================================== command palette
    # Pages and the tabs inside them: (title, icon, shortcut, content attribute)
    PAGES = [("Read", "book-open", "Ctrl+1", "read_body"),
             ("Screenshot", "image", "Ctrl+2", "shots"),
             ("Cast", "users", "Ctrl+3", "chars"),
             ("Voices", "audio-lines", "Ctrl+4", "presets_view"),
             ("Fix-ups", "replace", "Ctrl+5", "fixups"),
             ("History", "history", "Ctrl+6", "history"),
             ("Games", "gamepad-2", "Ctrl+7", "games_view"),
             ("Settings", "settings", "Ctrl+,", "settings_view")]
    PAGE_KEYS = [(k, a) for _t, _i, k, a in PAGES]

    def _commands(self) -> list:
        from .command_palette import Command
        out = []
        reading = self.ocr.running
        emo = self.cfg.emotion_on(self.game)
        hk = self.cfg.settings.hotkeys           # (every action shows its own key)
        acts = [
            ("Stop reading" if reading else "Start reading", self._toggle_ocr, "circle-play",
             hk.get("toggle") or "Ctrl+Enter", "ocr begin"),
            ("Replay the last line", self.queue.replay, "rotate-ccw", hk.get("replay", ""),
             "again"),
            ("Stop the voice", self._stop_voice, "square", hk.get("stop", ""), "silence"),
            ("Pause / resume the voice", self._toggle_pause, "pause", hk.get("pause", ""),
             ""),
            ("Auto-advance on / off", self._toggle_auto, "chevrons-right",
             hk.get("advance", ""), "hands-free"),
            ("Turn emotion off" if emo else "Turn emotion on", self._toggle_emotion,
             "sparkles", "", "toggle emotion mood neutral"),
            ("Re-assign voices", lambda: self._reassign_all(), "dices", "",
             "reassign cast voices"),
            ("Add fix-up", self._add_fixup, "replace", "", "rule pronunciation word"),
            ("Focus mode", self._toggle_focus_mode, "maximize-2", "F12",
             "hide sidebar inspector"),
            ("Mini player on / off", self._toggle_mini_player, "picture-in-picture-2",
             "Ctrl+Shift+M", "floating overlay"),
            ("Pick name + dialogue areas", self._pick_areas_sequence, "crosshair",
             hk.get("areas", ""), ""),
            ("Transcript", lambda: (self.tabs.setCurrentWidget(self.read_body),
                                    self._toggle_transcript()), "list", "Ctrl+T",
             "lines so far search"),
            ("Voice console", self._toggle_inspector, "panel-right", "Ctrl+I",
             "side panel inspector timing up next"),
            ("Speak names on / off", lambda: self.cb_names.toggle(), "user", "",
             "say names before lines"),
            ("Mute on / off", lambda: self.btn_mute.toggle(), "volume-x", "", "sound"),
            ("Volume…", lambda: (self.tabs.setCurrentWidget(self.read_body),
                                 self.vol_pop.open_below(self.btn_read_more, self.sl_vol)),
             "volume-2", "", "loudness sound"),
            ("Find the areas for me", self._auto_detect_areas, "scan-text", "",
             "detect name dialogue"),
            ("Game setup", self._open_setup, "settings", "Ctrl+Shift+S", ""),
            ("Setup guide", self._open_setup_guide, "circle-help", "", "wizard first run"),
            ("Keyboard shortcuts", self._show_shortcuts, "keyboard", "F1", "hotkeys"),
        ]
        for title, fn, ic, keys, words in acts:
            out.append(Command(title, "Action", fn, ic, keys, words))
        for title, ic, keys, attr in self.PAGES:
            out.append(Command(f"Go to {title}", "Page",
                               lambda a=attr: self.tabs.setCurrentWidget(getattr(self, a)),
                               ic, keys, title))
        for i, (title, ic, _d) in enumerate(_SETTINGS_SECTIONS):
            out.append(Command(f"Settings: {title}", "Setting",
                               lambda i=i: (self.tabs.setCurrentWidget(self.settings_view),
                                            self.settings_view.show_section(i)), ic))
        for name in self.cfg.characters(self.game):
            shown = "Narrator" if name == NARRATOR else name
            out.append(Command(shown, "Character",
                               lambda n=name: self._show_cast_character(self.game, n), "user"))
        for p in self.cfg.settings.presets:
            pid, lab = p.get("id"), p.get("label") or p.get("id")
            if pid:
                out.append(Command(lab, "Voice", lambda k=pid: self._show_voice(k),
                                   "audio-lines", "", p.get("category", "")))
        for g in self.cfg.settings.games:
            out.append(Command(g, "Game", lambda g=g: self._continue_game(g), "gamepad-2"))
        return out

    def _open_palette(self):
        from .command_palette import CommandPalette
        self._palette = CommandPalette(self, self._commands())
        self._palette.popup()

    def _show_voice(self, pid: str):
        self.tabs.setCurrentWidget(self.presets_view)
        try:
            if self.presets_view.filter == "mine":    # a preset isn't on that tab
                self.presets_view.set_filter("all")
            self.presets_view.md.select(pid)
        except Exception:
            pass

    def _add_fixup(self):
        self.tabs.setCurrentWidget(self.fixups)
        self.fixups.add_rule_for("")

    # ========================================================== focus mode
    def _toggle_focus_mode(self):
        """F12: only the current line and the transcript (no sidebar, no inspector)."""
        self._focus = not getattr(self, "_focus", False)
        if self._focus:
            self._focus_restore = (self.sidebar.isVisible(), self.inspector.isVisible())
            self.tabs.setCurrentWidget(self.read_body)
            self.sidebar.setVisible(False)
            self.inspector.setVisible(False)
            self._status_msg("Focus mode: F12 to leave", 3000)
        else:
            side, insp = getattr(self, "_focus_restore", (True, True))
            self.sidebar.setVisible(side)
            self.inspector.setVisible(insp)

    def _show_shortcuts(self):
        from .settings_view import HOTKEY_LABELS
        from .shortcuts import ShortcutsDialog

        def change():
            self.tabs.setCurrentWidget(self.settings_view)
            for i, (title, _ic, _d) in enumerate(_SETTINGS_SECTIONS):
                if title == "Hotkeys":
                    self.settings_view.show_section(i)
        ShortcutsDialog(self, self.cfg.settings.hotkeys, HOTKEY_LABELS, change).exec()

    def _open_voice_settings(self):
        self.tabs.setCurrentWidget(self.settings_view)
        for i, (title, _ic, _d) in enumerate(_SETTINGS_SECTIONS):
            if title == "Voice":
                self.settings_view.show_section(i)

    def _set_status(self, msg: str):
        self._status_msg(msg)
        # The OCR thread may stop itself (e.g. OCR unavailable): keep the button honest.
        self._update_ocr_button()

    def _on_latency(self, total: float):
        """Voice started: show how long after the text appeared (details: latency.log)."""
        self._last_latency = total
        self._vs_state = None                    # refresh the status light's tooltip
        if self.clock is not None:
            self.clock.delay(total)
        msg = f"Voice started {total:.1f} s after the text appeared"
        if total > 2.0 and not getattr(self, "_typing_tip", False):
            self._typing_tip = True
            msg += ". Tip: set the game's text speed to instant for a faster voice"
        self._status_msg(msg, 4000)

    def _status_msg(self, msg: str, ms: int = 8000):
        if msg and msg != getattr(self, "_last_logged_status", None):
            self._last_logged_status = msg
            low = msg.lower()
            applog.log("app", msg, "error" if "error" in low or "failed" in low else "info")
        if not hasattr(self, "st_msg"):
            return
        try:
            self.st_msg.setText(msg)
        except RuntimeError:                      # the window is closing
            return
        self._msg_tone = self._tone_of(msg)
        self._update_reading_state()
        self._msg_token = getattr(self, "_msg_token", 0) + 1
        t = self._msg_token
        # The window owns the timer: it's dropped if the window goes first.
        QTimer.singleShot(ms, self, lambda: t == self._msg_token and self._clear_status())

    def _clear_status(self):
        try:
            self.st_msg.setText("")
        except RuntimeError:
            return
        self._msg_tone = ""
        self._update_reading_state()

    @staticmethod
    def _tone_of(msg: str) -> str:
        """'error' / 'working' (retrying, preparing, starting) / '' for the status dot."""
        low = (msg or "").lower()
        if any(w in low for w in ("error", "failed", "couldn't", "unreachable", "offline")):
            return "error"
        if any(w in low for w in ("trying again", "retrying", "preparing", "starting",
                                  "making", "waiting for")):
            return "working"
        return ""

    def _toast(self, msg: str, color: str = "", action=None):
        """A short pop-up message (also in the status bar; a tray balloon when hidden).
        action: (label, callback), e.g. ("Undo", fn)."""
        self._status_msg(msg)
        if self.isVisible() and not self.isMinimized():
            self.toast.show_message(msg, color=color, action=action)
        elif hasattr(self, "tray"):
            self.tray.notify(msg)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and self.isMinimized() and self._to_tray():
            QTimer.singleShot(0, self._hide_to_tray)

    def quit_app(self):
        self._quitting = True
        self.close()
        QApplication.instance().quit()

    def _restart(self):
        """Start a fresh VN Reader, then quit this one (after restoring a backup)."""
        import sys
        args = [sys.executable] + ([] if getattr(sys, "frozen", False) else sys.argv)
        from ..single_instance import RESTART_ENV
        env = {**os.environ, RESTART_ENV: "1"}     # waits for this copy to close
        try:
            subprocess.Popen(args, close_fds=True, env=env)
        except OSError as e:
            self._toast(f"Restart VN Reader to use the restored data ({e})")
            return
        self._quitting = True
        self.close()
        QApplication.instance().quit()

    def _diagnostics(self) -> str:
        """Settings > Data & performance > Run check."""
        from .. import perf
        c = perf.counters
        vs = "online" if self.vs.available_nowait() else "offline"   # never blocks
        info = self.vs.info or {}
        lines = [
            f"VoiceStudio: {vs}" + (f" ({info.get('engine', '?')} on "
                                    f"{info.get('device', '?')})" if vs == "online" else ""),
            f"Reading: {'on' if self.ocr.running else 'off'}  ·  game hook "
            f"{'live' if getattr(self, '_hook_live', False) else 'not live'}",
            f"Lines this run: {c['lines']} ({c['spoken']} spoken, {c['skipped']} skipped "
            f"while skipping)",
            f"Requests dropped unsent: {self.queue.dropped}  ·  waiting now: "
            f"{self.vs.queued}  ·  guesses in flight: {self.queue.prefetching}",
            f"Window stalls over 250 ms: {c['stalls']}",
            f"Emotion: {'on' if self.cfg.emotion_on(self.game) else 'off'}  ·  mood "
            f"detections this run: {emotion.runs}",
            f"Audio cache: {self.queue._cache_bytes / 1e6:.1f} MB in "
            f"{len(self.queue._cache)} clips",
        ]
        return "\n".join(lines)

    def _report_context(self) -> dict:
        """A snapshot (plain values, made on the UI thread) for the troubleshooting
        report; app/diagnostics.py turns it into text in the background."""
        from .. import perf
        s = self.cfg.settings
        info = self.vs.info or {}
        st = self.queue.stats
        problems = [e.line() for e in applog.since(0) if e.level in ("warn", "error")]
        return {
            "settings": {
                "OCR engine": f"{s.ocr_engine} ({'GPU' if s.ocr_gpu else 'CPU'}), mode "
                              f"{s.ocr_mode}, language {s.ocr_language}",
                "Text source": self._text_source() if self.game else "-",
                "Voice quality": f"{s.vs_quality}, quick start {'on' if s.quick_start else 'off'}",
                "Prepare ahead": "on" if s.prepare_ahead else "off",
                "Emotion": "on" if s.emotion else "off",
                "Audio cache budget": f"{s.audio_cache_mb} MB",
                "Theme": s.theme,
            },
            "voicestudio": {
                "Status": "online" if self.vs.available_nowait() else "offline",
                "Address": "local" if "127.0.0.1" in s.voicestudio_url or "localhost" in
                           s.voicestudio_url else "another computer",
                "Engine": f"{info.get('engine', '?')} on {info.get('device', '?')}",
                "Model sent": self.vs.model,
                "Voices made (voice bank)": len(s.vs_voice_bank),
            },
            "run": {
                "Lines": f"{perf.counters['lines']} ({perf.counters['spoken']} spoken, "
                         f"{perf.counters['skipped']} skipped)",
                "Voice cache": f"{st['hit']} ready, {st['made']} made on the spot, "
                               f"{st['prefetch_made']} made ahead, {st['joined']} joined a "
                               f"request in flight, {st['evicted']} evicted",
                "Cache size": f"{self.queue._cache_bytes / 1e6:.1f} MB in "
                              f"{len(self.queue._cache)} clips",
                "Requests dropped unsent": self.queue.dropped,
                "Window stalls over 250 ms": perf.counters["stalls"],
            },
            "stalls": list(perf.recent_stalls),
            "problems": problems,
        }

    def _report_names(self) -> set[str]:
        names = set(self.cfg.settings.games) | set(self.cfg.settings.voices)
        for chars in self.cfg.settings.voices.values():
            for n, rec in chars.items():
                names.add(n)
                names.update(rec.get("aliases") or [])
        return names - {NARRATOR}

    def _save_report(self, path: str):
        from .. import diagnostics
        ctx, names = self._report_context(), self._report_names()
        from .. import llm
        secrets = {self.cfg.settings.voicestudio_api_key, self.cfg.settings.ai_online_key,
                   llm.env_key()} - {""}
        folder = Path(self.cfg.path).parent

        def work():
            try:
                text = diagnostics.report(ctx, folder, names, secrets)
                Path(path).write_text(text, "utf-8")
                msg = f"Report saved: {Path(path).name}"
            except Exception as e:
                msg = f"Couldn't save the report: {e}"
            try:
                self.bridge.status.emit(msg)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="report", daemon=True).start()

    def closeEvent(self, e):
        if self._to_tray():
            e.ignore()
            self._hide_to_tray()
            return
        if hasattr(self, "tray"):
            self.tray.hide()
        if getattr(self, "_new_char_popup", None) is not None:
            self._new_char_popup.close()
        if hasattr(self, "chat_head"):
            self.chat_head.set_shown(False)
            if hasattr(self, "subtitles"):
                self.subtitles.set_shown(False)
                self.subtitles.close()
            if hasattr(self.chat_head, "pill"):          # the bubble's control row
                self.chat_head.pill.close()
            self.chat_head.close()
        self.ocr.stop(wait=0.5)          # bounded waits: closing never hangs
        self.hook.stop()
        self.prep.stop()                 # no more quiet-time voices
        self._end_session()
        self.playlog.save(force=True)
        self.hotkeys.clear()
        self.queue.shutdown(wait=0.5)
        self.audio_watch.stop()
        self.player.close()
        self.cfg.save()
        super().closeEvent(e)
        QApplication.instance().quit()      # (the tray keeps Qt from quitting by itself)
