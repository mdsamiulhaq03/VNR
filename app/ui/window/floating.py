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

    def _update_chat_head(self, speaker: str | None = None, ring: str | None = None,
                          busy: bool | None = None):
        if not hasattr(self, "chat_head"):
            return
        s = self.cfg.settings
        self.chat_head.update_state(self.ocr.running, self.player.paused, s.auto_advance,
                                    s.muted, speaker, ring, busy)

    def _apply_chat_head(self):
        if hasattr(self, "chat_head"):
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
