"""The floating bubble / mini-player over the game, and the tray.

Part of MainWindow (app/ui/main_window.py): methods use the window's services and widgets
through self."""
from __future__ import annotations

from ..chat_head import ChatHead
from .common import asset_path


class FloatingMixin:
    def _toggle_mini_player(self):
        """The always-on-top mini player (Ctrl+Shift+M)."""
        if self.cfg.settings.float_style != "mini":
            self.cfg.settings.float_style = "mini"
            self.cfg.save()
            self._build_chat_head()
            self._set_chat_head(True)
        else:
            self._set_chat_head(not self.cfg.settings.show_chat_head)

    # ================================================================ tray
    def _to_tray(self) -> bool:
        s = self.cfg.settings
        return (hasattr(self, "tray") and s.show_tray and s.close_to_tray
                and not self._quitting)

    def _apply_tray(self):
        """Show or hide the tray icon (Settings → Window & tray)."""
        if not hasattr(self, "tray"):
            return
        if self.cfg.settings.show_tray:
            self.tray.icon.show()
        else:
            self.tray.hide()
            if not self.isVisible():          # never leave the app invisible
                self.tray.show_window()

    # ========================================================= chat head
    def _build_chat_head(self):
        """The floating control bubble (Settings → Window & tray)."""
        actions = {
            "toggle": lambda: self._toggle_ocr(),
            "pause": lambda: self._toggle_pause(),
            "replay": lambda: self.queue.replay(),
            "stop": lambda: self._stop_voice(),
            "auto": lambda: self._toggle_auto(),
            "mute": lambda: self.btn_mute.setChecked(not self.btn_mute.isChecked()),
            "open": lambda: self._show_window(),
            "hide": lambda: self._set_chat_head(False),
            "quit": lambda: self.quit_app(),
            "resume": lambda: self._resume_held(),
            "face": lambda: self._grab_speaker_face(),
            "skip": lambda: self._skip_line(),
            "fix": lambda: (self._show_window(), self._line_quick("fix")),
        }
        self._float_actions = actions
        old = getattr(self, "chat_head", None)
        key_for = lambda a: self.cfg.settings.hotkeys.get(a, "")       # noqa: E731
        if self.cfg.settings.float_style == "mini":
            from ..mini_player import MiniPlayer
            self.chat_head = MiniPlayer(actions, key_for, on_moved=self._mini_moved)
            self.chat_head.place(self.cfg.settings.mini_player_pos)
        else:
            self.chat_head = ChatHead(actions, asset_path("vnr.png"), key_for=key_for,
                                      on_moved=self._chat_head_moved)
            self.chat_head.place(self.cfg.settings.chat_head_pos)
        if old is not None:                      # switched style: replace the old one
            old.set_shown(False)
            old.deleteLater()
        self._update_chat_head()
        self._apply_chat_head()

    def _mini_moved(self, pos: list[int]):
        self.cfg.settings.mini_player_pos = pos
        self.cfg.save()

    def _set_float_style(self, style: str):
        if style not in ("bubble", "mini") or style == self.cfg.settings.float_style:
            return
        self.cfg.settings.float_style = style
        self.cfg.save()
        self._build_chat_head()

    # ========================================================= subtitles
    def _build_subtitles(self):
        from ..subtitle_window import SubtitleWindow
        s = self.cfg.settings
        self.subtitles = SubtitleWindow(s.subtitle_opacity)
        self.subtitles.place(s.subtitle_pos)
        self.subtitles.moved.connect(self._subtitles_moved)
        self.subtitles.double_clicked.connect(self._show_window)
        self._apply_subtitles()

    def _apply_subtitles(self):
        if not hasattr(self, "subtitles"):
            return
        s = self.cfg.settings
        self.subtitles.set_opacity(s.subtitle_opacity)
        self.subtitles.set_shown(s.show_subtitles)

    def _toggle_subtitles(self):
        s = self.cfg.settings
        s.show_subtitles = not s.show_subtitles
        self.cfg.save()
        if hasattr(self, "settings_view"):
            self.settings_view.set_subtitles_checked(s.show_subtitles)
        self._apply_subtitles()
        self._status_msg("Subtitles on" if s.show_subtitles else "Subtitles off", 1500)

    def _subtitles_moved(self, pos: list):
        self.cfg.settings.subtitle_pos = pos
        self.cfg.save()

    def _subtitle_line(self, html_text: str | None = None):
        """The line on the subtitles (with the sentence being read highlighted)."""
        sub = getattr(self, "subtitles", None)
        last = getattr(self, "_last_shown", None)
        if sub is None or last is None:
            return
        import html as _h
        from ...config import NARRATOR
        from .. import theme
        name, text, rec = last[0], last[1], last[2]
        label = last[5] if len(last) > 5 else ""       # a group ("Everybody")
        sub.set_line(label or ("" if name == NARRATOR else name),
                     html_text if html_text is not None else _h.escape(text),
                     "" if name == NARRATOR else theme.char_colour(rec))

    def _float_note(self) -> str:
        """Why reading is held, for the bubble and the mini-player ("" = it isn't)."""
        if not self.ocr.running:
            return ""
        if getattr(self, "_auto_paused", False):
            return "Paused: the game isn't in front"
        pill = getattr(self, "skip_pill", None)
        if pill is not None and not pill.isHidden():
            return "Skipping…"
        return ""

    def _update_chat_head(self, speaker: str | None = None, ring: str | None = None,
                          busy: bool | None = None, image=None):
        if not hasattr(self, "chat_head"):
            return
        s = self.cfg.settings
        self.chat_head.update_state(self.ocr.running, self.player.paused, s.auto_advance,
                                    s.muted, speaker, ring, busy)
        if speaker is not None and hasattr(self.chat_head, "set_face"):
            self.chat_head.set_face(image)              # their portrait (None: initials)
        self.chat_head.set_note(self._float_note())

    def _resume_held(self):
        """Resume from the bubble / mini-player: read on although the game isn't in front
        (until it is again), or stop skipping and read the line on screen."""
        if getattr(self, "_auto_paused", False):
            self._away_override = True
            self._auto_paused = False
            self._sync_ocr_pause()
            if self.player.paused:
                self._toggle_pause()
        elif self._float_note() == "Skipping…":
            self._stop_skip()
            self._set_skipping(False)
            last = getattr(self, "_last_shown", None)
            if last:
                self._speak(last[0], last[1], last[4])
        self._update_chat_head()

    def _apply_chat_head(self):
        if hasattr(self, "chat_head"):
            self.chat_head.set_capture_hidden(
                not getattr(self.cfg.settings, "float_in_capture", False))
            self.chat_head.set_shown(self.cfg.settings.show_chat_head)
        if hasattr(self, "tray"):
            self.tray.update_state()

    def _set_chat_head(self, on: bool):
        self.cfg.settings.show_chat_head = on
        self.cfg.save()
        self.settings_view.set_chat_head_checked(on)
        self._apply_chat_head()
        if not on:
            self._toast("Bubble hidden. Bring it back from the tray menu or Settings → "
                        "Window & tray")

    def _chat_head_moved(self, pos: list[int]):
        self.cfg.settings.chat_head_pos = pos
        self.cfg.save()

    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _hide_to_tray(self):
        self.hide()
        if not self.cfg.settings.tray_hint_shown:
            self.cfg.settings.tray_hint_shown = True
            self.cfg.save()
            self.tray.notify("VN Reader is still running in the tray. Your hotkeys keep "
                             "working; right-click the icon to quit.")
