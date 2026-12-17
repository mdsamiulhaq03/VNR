"""Game library, folders and new versions, the Ren'Py hook and script.

Part of MainWindow (app/ui/main_window.py): methods use the window's services and widgets
through self."""
from __future__ import annotations

import os
import subprocess
import time
import threading
from pathlib import Path
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QMessageBox
from ... import applog, name_colour, winapi
from ...game_scripts import detect as game_detect
from ...game_scripts import renpy_hook
from ... import game_prefs
from ...game_scripts.renpy_script import Learned, Matcher, load_folder
from ...config import NARRATOR
from .. import theme
from ..components import info as info_dialog
from ..components import Dialog, confirm, prompt


class GamesMixin:
    def _use_game(self, name: str):
        """Switch to the game called `name` (created when new)."""
        name = name.strip() or "My game"
        self.cfg.settings.ocr_profile = name
        self.cfg.save()
        self._load_game(name)
        self._refresh_recent()
        self._update_setup_game()

    def _update_setup_game(self):
        if not hasattr(self, "lbl_setup_game"):
            return
        g = self.game
        if hasattr(self, "setup_cover"):
            from ..game_switcher import cover_pixmap
            self.setup_cover.setPixmap(cover_pixmap(self._cover_file(g), 36, 48, g, 6))
        if hasattr(self, "setup_preview"):              # where the areas are, in the window
            spec = self.ocr.spec

            def frac(a):
                if not a:
                    return None
                if spec.mode == "screen":
                    from PySide6.QtGui import QGuiApplication
                    sg = QGuiApplication.primaryScreen().geometry()
                    x, y, w, h = a
                    return (x / sg.width(), y / sg.height(), w / sg.width(), h / sg.height())
                return tuple(a)
            try:
                self.setup_preview.set_areas(frac(spec.text), frac(spec.name))
            except Exception:
                self.setup_preview.set_areas(None, None)
        n = len([k for k in self.cfg.met_characters(g) if k != NARRATOR])
        lines = int((self.cfg.settings.games.get(g) or {}).get("lines", 0))
        new = not lines and not n
        self.lbl_setup_game.setText(f"{g}  (new)" if new else
                                    f"{g}  ·  {n} character{'s' if n != 1 else ''}  ·  "
                                    f"{lines:,} lines")

    def _rename_game(self, game: str | None = None, new: str | None = None) -> str:
        """Rename a game (asks for the name unless `new` is given). Returns the name the
        game has afterwards."""
        old = game or self.game
        if new is None:
            new, ok = prompt(self, "Rename game", "The game's characters, voices, fix-ups "
                             "and stats keep working under the new name.", old, "Rename")
            if not ok:
                return old
        if not new.strip() or new.strip() == old:
            return old
        got = self.cfg.rename_game(old, new)
        if not got:
            info_dialog(self, "Name taken", f"There's already a game called “{new.strip()}”.")
            return old
        self.playlog.rename(old, got)
        self.playlog.save()
        if getattr(self, "ach_store", None) is not None:     # its achievements follow it
            self.ach_store.rename(old, got)
            self.ach_store.save()
        for mark in self.cfg.settings.bookmarks:      # saved quotes follow the game
            if mark.get("game") == old:
                mark["game"] = got
        if getattr(self, "games_view", None) is not None and self.games_view.current == old:
            self.games_view.current = got
        if old == self.game:
            self.game = got
            self._load_game(got)
        self._refresh_recent()
        self._update_setup_game()
        self._refresh_games_view()
        self._set_status(f"Renamed {old} to {got}")
        return got

    @staticmethod
    def _title_name(title: str, exe: str) -> str:
        """A game's name from its window title ("Studio Hearts - v0.5" -> "Studio Hearts"),
        else from its exe."""
        t = (title or "").strip()
        for sep in (" - ", " | ", " – "):
            if sep in t and len(t.split(sep)[0].strip()) >= 3:
                t = t.split(sep)[0].strip()
        return t if 2 <= len(t) <= 60 else (os.path.splitext(exe)[0] or "My game")

    def _match_existing_game(self, folder: str, exe: str, title: str = ""
                             ) -> tuple[str, bool] | None:
        """The known game a (new version's) folder / .exe belongs to, and whether the match
        is sure (same .exe name, or the same Ren'Py title) rather than a guess from a
        similar .exe name or the window title. None = a game VN Reader hasn't seen."""
        games = self.cfg.settings.games
        low = (exe or "").lower()
        for g, i in games.items():
            if low and (i.get("exe") or "").lower() == low:
                return g, True
        rn = game_detect.game_title(folder) if folder and os.path.isdir(folder) else ""
        if rn:
            for g, i in games.items():
                if (i.get("renpy_name") or "").lower() == rn.lower() or g.lower() == rn.lower():
                    return g, True
        stem = game_detect.exe_stem(exe) if exe else ""
        if len(stem) >= 3:
            for g, i in games.items():
                if i.get("exe") and game_detect.exe_stem(i["exe"]) == stem:
                    return g, False
        tn = self._title_name(title, exe).lower() if title else ""
        if tn:
            for g, i in games.items():
                if g.lower() == tn or (i.get("title") and
                                       self._title_name(i["title"], "").lower() == tn):
                    return g, False
        return None

    def _version_of(self, folder: str, exe: str, title: str = "") -> str:
        """The known game this running / chosen game is a version of ("" = a new game).
        Its folder and .exe are updated so its history carries on: quietly when the
        match is sure and the old copy is gone (the usual update: old version deleted),
        else after asking."""
        m = self._match_existing_game(folder, exe, title)
        if not m:
            return ""
        game, sure = m
        info = self.cfg.settings.games.get(game) or {}
        old_path = info.get("path") or ""
        same_exe = (info.get("exe") or "").lower() == (exe or "").lower()
        norm = lambda x: os.path.normcase(os.path.normpath(x))  # noqa: E731
        same_place = bool(folder) and bool(old_path) and norm(old_path) == norm(folder)
        if same_exe and (not old_path or same_place or not folder or
                         not self.game_missing(game)):
            return game                          # the same game as before
        gone = not old_path or self.game_missing(game)
        if not (sure and gone) and not confirm(
                self, "A new version?",
                f"“{exe}”" + (f" in {os.path.basename(folder)}" if folder else "") +
                f" looks like a new version of “{game}”. Keep its play time, notes, cast "
                "and voices?", ok=f"Keep {game}'s history", icon="history"):
            return ""
        if folder:
            self._move_game_to_folder(game, folder, exe)
        else:
            self.cfg.relink_exe(game, info.get("exe", ""), exe)
        self._toast(f"{game}: new version found. Play time, notes and cast kept.")
        return game

    def _choose_game_folder(self):
        """Pick a game's folder: the game is found (or created) from the .exe in it."""
        start = (self.cfg.game_info(self.game).get("path") or "")
        if not start and self.cfg.settings.target_window:
            hwnd = self._resolve_hwnd()
            exe = winapi.exe_path(hwnd) if hwnd else ""
            start = os.path.dirname(exe) if exe else ""
        path = QFileDialog.getExistingDirectory(
            self, "Choose the game's folder (where its .exe is)", start)
        if path:
            self._game_from_folder(os.path.normpath(path))

    def _game_from_folder(self, path: str) -> str:
        """The game for this folder (switched to): a known game with one of its .exe files,
        else a new game named after the game's title or folder. Returns its name."""
        exes = game_detect.find_exes(path)
        low = {e.lower() for e in exes}
        known = [g for g, i in self.cfg.settings.games.items()
                 if (i.get("exe") or "").lower() in low or
                 os.path.normcase(i.get("path") or "") == os.path.normcase(path)]
        if self.game in known:
            game = self.game
        elif known:
            game = known[0]
        else:
            # A new version of a known game (new .exe name, old folder deleted)?
            game = self._version_of(path, game_detect.best_exe(exes),
                                    game_detect.game_title(path))
            if not game:
                game = (game_detect.game_title(path)
                        or (os.path.splitext(exes[0])[0] if exes else "")
                        or os.path.basename(path) or "My game")
                if game in self.cfg.settings.games:
                    game = f"{game} ({os.path.basename(path)})"
        self._move_game_to_folder(game, path)
        info = self.cfg.game_info(game)
        exe = info.get("exe", "")
        if game != self.game:
            if exe:
                self.cfg.settings.target_window = {"exe": exe, "title": info.get("title", "")}
                self._hwnd = 0
            self._use_game(game)
            self._refresh_windows()
            self._apply_capture()
        self._after_folder_set(game)
        return game

    def _after_folder_set(self, game: str):
        info = self.cfg.game_info(game)
        path = info.get("path", "")
        if info.get("engine") == "renpy":
            if info.get("hook") and not renpy_hook.installed(path):
                if self._update_hook(game):      # had it before: put it back, no question
                    self._toast("Game hook added to the new folder. Restart the game once "
                                "if it's running.")
            elif not renpy_hook.installed(path) and confirm(
                    self, "Read the text straight from the game?",
                    f"{game} is a Ren'Py game. VN Reader can add one small file to its game "
                    "folder (zz_vnreader_hook.rpy) that sends every line to VN Reader the "
                    "moment it's shown: exact text and speaker, no OCR delay.\n\nYou can "
                    "remove it any time (game menu → Remove game hook). Without it, VN "
                    "Reader still reads the game's script files to fix OCR mistakes.",
                    ok="Install game hook", icon="zap"):
                self._toggle_hook(game)
            if game == self.game:
                self._load_script(game)
        else:
            info_dialog(self, "Script not readable",
                        "VN Reader can only read the script of Ren'Py games so far. This "
                        "game keeps using OCR.")
        self._update_setup_game()
        self._refresh_games_view()

    def _load_script(self, game: str):
        """Read the game's script in the background (Ren'Py games with a folder set)."""
        info = self.cfg.game_info(game)
        if game == self.game:
            self._matcher, self._matcher_game = None, ""
            self.prep.stop()
            self._update_source_chip()
        if info.get("path") and info.get("engine") == "renpy":
            self._update_hook(game)
        if not info.get("path") or info.get("engine") != "renpy" or \
                info.get("text_source", "auto") == "ocr":
            return
        path = info["path"]

        def job():
            try:
                sc = load_folder(path)
                payload = (Matcher(sc), sc) if sc else None
            except Exception as e:
                self.bridge.status.emit(f"Couldn't read the game's script: {e}")
                payload = None
            try:
                self.bridge.script_ready.emit(game, payload)
            except RuntimeError:                 # the window closed meanwhile
                pass
        threading.Thread(target=job, name="script", daemon=True).start()

    def _on_script_ready(self, game: str, payload):
        if payload is None:
            if game == self.game:
                self._status_msg("This game's script isn't readable (compiled only): the "
                                 "game hook or OCR will be used", 6000)
            return
        matcher, sc = payload
        self.playlog.set_total_lines(game, len(sc.lines))
        self.playlog.save()
        if game != self.game:
            return
        self._matcher, self._matcher_game = matcher, game
        self._learned = Learned(self.cfg.game_info(game).get("script_learned"))
        self._seed_script_colours()
        if not self._start_ai_cast():          # AI casting first (then voice prep)
            self._start_voice_prep()
        self._update_source_chip()
        self._status_msg(f"Read {len(sc.lines):,} lines of {game}'s script: OCR mistakes and "
                         "names are fixed from it", 6000)

    def _seed_script_colours(self, only: str | None = None):
        """Name colours written in the script (Character(..., color=...))."""
        if self._matcher is None:
            return
        chars = self.cfg.characters(self.game)
        for cd in self._matcher.script.chars.values():
            if cd.name and cd.colour and cd.name in chars and (only is None or cd.name == only):
                rgb = name_colour.hex_to_rgb(cd.colour)
                if rgb:
                    chars[cd.name]["name_colour"] = rgb
                    chars[cd.name]["name_colour_source"] = "script"

    # ------------------------------------------------------ game folder
    def game_missing(self, game: str) -> bool:
        """The game's folder (or its .exe) is gone: usually a new version replaced it."""
        info = self.cfg.settings.games.get(game) or {}
        path, exe = info.get("path", ""), info.get("exe", "")
        if not path:
            return False
        return not os.path.isdir(path) or bool(exe) and not os.path.isfile(
            os.path.join(path, exe))

    def _move_game_to_folder(self, game: str, path: str, exe_hint: str = "") -> bool:
        """Point `game` at a (new version's) folder. Its play time, notes, cast, voices,
        fix-ups and reading area all stay; a changed .exe name is followed. Returns True
        when the folder or .exe changed."""
        info = self.cfg.game_info(game)
        path = os.path.normpath(path)
        old_path, old_exe = info.get("path", ""), info.get("exe", "")
        if old_path and os.path.isdir(old_path) and renpy_hook.installed(old_path):
            info["hook"] = True
        exes = game_detect.find_exes(path)
        new_exe = exe_hint if exe_hint and os.path.isfile(os.path.join(path, exe_hint)) \
            else game_detect.best_exe(exes, old_exe)
        changed = (os.path.normcase(old_path) != os.path.normcase(path) or
                   (new_exe or "").lower() != (old_exe or "").lower())
        if changed and (old_path or old_exe):
            self._auto_backup()
        if new_exe and new_exe.lower() != (old_exe or "").lower():
            self.cfg.relink_exe(game, old_exe, new_exe)
        info.update(path=path, engine=game_detect.detect(path))
        if not old_path and not game_prefs.has_prefs(info):       # a new game: start like its kin
            kin = game_prefs.similar_games(self.cfg.settings.games, game)
            if kin and game_prefs.copy_prefs(self.cfg.settings.games, kin[0][0], game):
                self._toast(f"{game} starts with the reading settings of {kin[0][0]}.")
        title = game_detect.game_title(path)
        if title:
            info["renpy_name"] = title
        info["title"] = info.get("title") or game
        info.setdefault("text_source", "auto")
        info.setdefault("added", time.time())
        ver = game_detect.game_version(path, info.get("exe", ""))
        if ver and ver != info.get("version_auto"):
            info.setdefault("versions", []).append(
                {"v": ver, "exe": info.get("exe", ""), "at": time.time()})
            info["version_auto"] = ver
        self.cfg.save()
        applog.log("games", f"{game}: folder {old_path or '-'} -> {path}, exe "
                            f"{old_exe or '-'} -> {info.get('exe') or '-'}")
        return changed

    def _auto_backup(self):
        from ... import backup
        self.playlog.save(force=True)
        self.cfg.save()
        if backup.auto_backup(Path(self.cfg.path).parent) is None:
            applog.warn("games", "couldn't make the automatic backup before this change")
            self._toast("Couldn't make the automatic backup (is the disk full?). Your "
                        "data is still saved as usual.", theme.WARN)

    def _game_folder_dialog(self, game: str):
        info = self.cfg.game_info(game)
        old = info.get("path", "")
        # The new version usually sits next to the old one (which is often deleted).
        start = old if old and os.path.isdir(old) else os.path.dirname(old) if old else ""
        while start and not os.path.isdir(start):
            parent = os.path.dirname(start)
            start = "" if parent == start else parent
        if not start and game == self.game and self.cfg.settings.target_window:
            hwnd = self._resolve_hwnd()
            exe = winapi.exe_path(hwnd) if hwnd else ""
            start = os.path.dirname(exe) if exe else ""
        path = QFileDialog.getExistingDirectory(
            self, f"{game}: choose the game's folder (the new version's, where its .exe "
                  "is)", start)
        if not path:
            return
        changed = self._move_game_to_folder(game, path)
        if changed and old:
            self._toast(f"{game} now uses {os.path.basename(os.path.normpath(path))}: play "
                        "time, notes and cast kept.")
        self._after_folder_set(game)

    def _update_hook(self, game: str) -> bool:
        """An older game hook in the game's folder is replaced by the current one; a game
        that had the hook gets it back in a new version's folder."""
        info = self.cfg.game_info(game)
        path = info.get("path", "")
        if not path or not os.path.isdir(path):
            return False
        again = (info.get("hook") and info.get("engine") == "renpy" and
                 not renpy_hook.installed(path))
        if not again and not renpy_hook.needs_update(path):
            return False
        try:
            renpy_hook.install(path)
        except OSError:
            return False
        t = self.cfg.settings.target_window or {}
        exe = self.cfg.game_info(game).get("exe", "")
        if exe and winapi.find_window(exe, t.get("title", "")):
            self._toast("Game hook updated: restart the game once to use it.")
        return True

    def _play_game(self, game: str | None = None):
        """Play / Resume: start the game, then read it aloud."""
        game = game or self.game
        if self._launch_game(game):
            self._continue_game(game)

    def _launch_game(self, game: str | None = None) -> bool:
        """Start the game's .exe (asks for it once when VN Reader doesn't know it).
        True when it was started."""
        game = game or self.game
        info = self.cfg.game_info(game)
        exe = os.path.join(info.get("path", ""), info.get("exe", "")) \
            if info.get("path") and info.get("exe") else ""
        if not exe or not os.path.isfile(exe):
            old = info.get("path", "")
            start = old if os.path.isdir(old) else os.path.dirname(old) if old else ""
            exe, _ = QFileDialog.getOpenFileName(
                self, f"{game}: choose the game's .exe (the new version's, if it was "
                      "updated)", start, "Programs (*.exe)")
            if not exe:
                return False
            exe = os.path.normpath(exe)
            if self._move_game_to_folder(game, os.path.dirname(exe),
                                         os.path.basename(exe)) and old:
                self._toast(f"{game} now starts {os.path.basename(exe)}: play time, notes "
                            "and cast kept.")
                if game == self.game:
                    self._load_script(game)
        self._update_hook(game)
        try:
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=flags,
                             close_fds=True)
        except OSError as e:
            info_dialog(self, "Couldn't start the game", f"{exe}\n\n{e}")
            return False
        self._set_status(f"Starting {game}…")
        self._refresh_games_view()
        return True

    def _toggle_hook(self, game: str):
        path = self.cfg.game_info(game).get("path", "")
        if not path or not os.path.isdir(path):
            self._game_folder_dialog(game)
            return
        try:
            if renpy_hook.installed(path):
                renpy_hook.uninstall(path)
                self.cfg.game_info(game)["hook"] = False
                self.cfg.save()
                self._toast("Game hook removed. Restart the game to finish.")
            else:
                renpy_hook.install(path)
                self.cfg.game_info(game)["hook"] = True
                self.cfg.save()
                self._toast("Game hook installed. Restart the game once: VN Reader then "
                            "reads every line straight from it.")
        except OSError as e:
            info_dialog(self, "Couldn't change the game folder",
                        f"{e}\n\nIf the game is in Program Files, run VN Reader as "
                        "administrator once, or move the game to another folder.")
        self._refresh_games_view()

    def _set_text_source(self, game: str, source: str):
        self.cfg.game_info(game)["text_source"] = source
        self.cfg.save()
        if game == self.game:
            self._load_script(game)
            self._sync_ocr_pause()

    def _where_stopped(self, game: str):
        """Show the last line read in this game, so you can find your place again."""
        import time
        r = self.cfg.game_info(game).get("resume") or {}
        if not r.get("text"):
            info_dialog(self, "Where I stopped", f"No line has been read in {game} yet.")
            return
        when = time.strftime("%d %b %Y, %H:%M", time.localtime(r.get("at") or 0))
        who = r.get("who") or "Narrator"
        where = f"\n\nIn the script: {r['id']}" if r.get("id") else ""
        info_dialog(self, "Where I stopped",
                    f"The last line read in {game} ({when}):\n\n{who}: {r['text']}{where}")

    def _rehearse_cast(self, game: str):
        """Make every character's voice now, before a long
        session, instead of in quiet time while reading. Returns how many were queued."""
        from ... import voice_prep
        if not self.bank.enabled() or not getattr(self, "_vs_ok", False):
            self._toast("VoiceStudio isn't ready: start it first, then try again.",
                        theme.WARN)
            return 0
        chars = self.cfg.characters(game)
        found = getattr(self, "_prep_found", ("", []))
        plans = {p.name: p for p in (found[1] if found[0] == game else [])}
        for name, rec in chars.items():
            if name not in plans:
                plans[name] = voice_prep.Plan(name, int(rec.get("lines", 0) or 0))
        jobs = self._prep_jobs(game, list(plans.values()), {})
        todo = [j for j in jobs if not self.prep._done(j)]
        if not todo:
            self._toast("Every voice is already made.")
            return 0
        self.prep.start(jobs, game)
        self._toast(f"Making {len(todo)} voices now: you can start reading once they're done.")
        return len(todo)

    def _copy_prefs_from(self, game: str):
        """Pick a game and copy its reading preferences here."""
        from PySide6.QtWidgets import QInputDialog
        kin = game_prefs.similar_games(self.cfg.settings.games, game)
        if not kin:
            self._toast("No other game has reading settings to copy yet.")
            return
        name, ok = QInputDialog.getItem(
            self, "Copy settings", f"Copy the reading settings of which game into {game}?\n"
            "(text source, lines heard before, inner thoughts; most alike first)",
            [n for n, _s in kin], 0, False)
        if not ok:
            return
        copied = game_prefs.copy_prefs(self.cfg.settings.games, name, game)
        self.cfg.save()
        if game == self.game:
            self._sync_ocr_pause()
        self._toast(f"Copied from {name}: {game_prefs.describe(copied)}.")

    def _export_cast(self, game: str):
        """Save this game's cast (voices, aliases, portraits, rules) as a share file."""
        from ... import cast_share
        path, _ = QFileDialog.getSaveFileName(
            self, f"Share {game}'s cast", f"{game} cast.zip", "VN Reader cast (*.zip)")
        if not path:
            return
        try:
            self.cfg.save()
            out = cast_share.export_cast(self.cfg, game, Path(path))
        except OSError as e:
            self._toast(f"Couldn't save the cast file: {e}", theme.WARN)
            return
        self._toast(f"Saved {out['characters']} characters and {out['portraits']} "
                    "portraits. Play time and history aren't in it.")

    def _import_cast(self, game: str):
        """Add a cast share file to this game: yours stays, theirs fills the gaps."""
        from ... import cast_share
        path, _ = QFileDialog.getOpenFileName(
            self, f"Add a cast to {game}", "", "VN Reader cast (*.zip)")
        if not path:
            return
        try:
            doc, _imgs = cast_share.read_cast(Path(path))
        except (ValueError, OSError) as e:
            self._toast(f"That isn't a usable cast file: {e}", theme.WARN)
            return
        n = cast_share.summary(doc)
        ok = QMessageBox.question(
            self, "Add this cast?",
            f"Add {n['characters']} characters and {n['rules']} fix-up rules from "
            f"“{n['game'] or 'a cast file'}” to {game}?\n\n"
            "Characters you already have keep their own voice; they only gain what "
            "they lack. A backup is made first.")
        if ok != QMessageBox.Yes:
            return
        self._auto_backup()
        rep = cast_share.import_cast(self.cfg, game, Path(path))
        self._reload_cast()
        self._refresh_games_view()
        if hasattr(self, "fixups"):
            self.fixups.reload()
        self._toast(f"Added {rep['added']} new characters, updated {rep['updated']}, "
                    f"{rep['portraits']} portraits, {rep['rules']} rules.")

    def _set_inner_effect(self, game: str, on: bool):
        """Per game: inner thoughts (in brackets, "(thinking)", or all in italics) sound
        softer with a light echo."""
        info = self.cfg.game_info(game)
        if on:
            info.pop("inner_effect", None)            # the default
        else:
            info["inner_effect"] = False
        self.cfg.save()

    def _set_heard_policy(self, game: str, policy: str):
        """Per game: lines the player has heard before are read as usual ("read"), read
        faster ("fast") or passed over without a voice ("skip")."""
        info = self.cfg.game_info(game)
        if policy in ("fast", "skip"):
            info["heard_policy"] = policy
        else:
            info.pop("heard_policy", None)
        self.cfg.save()
        if game == self.game:
            self._status_msg({"fast": "Lines you've heard before are read faster",
                              "skip": "Lines you've heard before are skipped",
                              "read": "Lines you've heard before are read as usual"}[
                policy if policy in ("fast", "skip") else "read"], 4000)

    def _set_hook_name_ocr(self, game: str, on: bool):
        """Per game: take each hook line's speaker from the name area on screen (OCR);
        a blank name area = the narrator. For games whose hook gives no usable names."""
        info = self.cfg.game_info(game)
        if on:
            info["hook_name_ocr"] = True
        else:
            info.pop("hook_name_ocr", None)
        self.cfg.save()
        if on and game == self.game and not self.ocr.spec.name:
            self._status_msg("Speaker names will come from the name area: set it with F6 "
                             "first (until then every line is the narrator)", 8000)
        elif game == self.game:
            self._status_msg("Speaker names: " + ("from the name area (OCR)" if on
                                                  else "from the game"), 4000)
        self._refresh_games_view()

    def _refresh_games_view(self):
        if hasattr(self, "games_view") and self.tabs.currentWidget() is self.games_view:
            self.games_view.refresh()
            self._games_sig = self._games_signature()

    def _games_signature(self):
        """What the Games page shows changes with: the games, the open one, play time
        (to the minute), lines, and whether a game is being read now."""
        gv = self.games_view
        g = gv.current or self.game
        try:
            mins = int(self.playlog.total_seconds(g) // 60) if g else 0
        except Exception:
            mins = 0
        return (tuple(sorted(gv.game_names(True))), g, self.game, mins,
                int((self.cfg.settings.games.get(g) or {}).get("lines", 0)) if g else 0,
                bool(getattr(self, "ocr", None) and self.ocr.running))

    def _open_library(self):
        """All games: the library (not a game's page)."""
        self.tabs.setCurrentWidget(self.games_view)
        self.games_view.back()

    def _show_quotes(self):
        """A game's saved quotes -> History, Quotes."""
        self.tabs.setCurrentWidget(self.history)
        seg = getattr(self.history, "view_seg", None)
        if seg is not None:
            seg.set_value("quotes", emit=True)

    def _games_open(self, idle: bool = False):
        """Opening Games: rebuild only when something it shows changed (it's built once
        while the app is idle, so the first visit doesn't wait either)."""
        if not hasattr(self, "games_view"):
            return
        if idle and self.tabs.currentWidget() is self.games_view:
            return
        sig = self._games_signature()
        if sig != getattr(self, "_games_sig", None):
            self.games_view.refresh()
            self._games_sig = sig

    def _switch_game(self, game: str):
        if game == self.game:
            return
        i = self.cb_recent.findData(game)
        if i >= 0:
            self.cb_recent.setCurrentIndex(i)
            self._recent_chosen(i)
        else:
            self._load_game(game)

    def _continue_game(self, game: str):
        self._switch_game(game)
        self.tabs.setCurrentWidget(self.read_body)
        if not self.ocr.running:
            self._toggle_ocr()

    # ================================================== delete / merge
    def _delete_game(self, game: str | None = None):
        g = game or self.game
        n = len([k for k in self.cfg.settings.voices.get(g, {}) if k != NARRATOR])
        path = self.cfg.settings.games.get(g, {}).get("path", "")
        hook = bool(path) and renpy_hook.installed(path)
        if not confirm(self, "Delete game",
                       f"Delete “{g}” from VN Reader? This removes its {n} character"
                       f"{'s' if n != 1 else ''}, their voice choices, fix-ups, reading "
                       "areas, play time and notes." +
                       (" The game hook is removed from its folder too." if hook else "") +
                       " Your shared voice presets are kept. The game itself isn't touched."
                       "\n\nUpdating to a new version? Don't delete: use ⋯ → Change game "
                       "folder (new version) to keep all of this.",
                       "Delete game", destructive=True):
            return
        current = g == self.game
        if current and self.ocr.running:
            self._toggle_ocr()
        if hook:
            renpy_hook.uninstall(path)
        self.cfg.delete_game(g)
        self.playlog.remove(g)
        self.playlog.save()
        self.bank.prune(self.cfg.used_voice_keys())
        if current:
            self._load_game(self.cfg.settings.ocr_profile)
            self._refresh_windows()
            self._apply_capture()
        self._refresh_recent()
        self._update_setup_game()
        if hasattr(self, "games_view"):
            self.games_view.current = None
            self._refresh_games_view()
        self._set_status(f"Deleted {g}")

    def _merge_game(self, src: str, dst: str | None = None, ask: bool = True) -> bool:
        """Fold game `src` into `dst` (one game that ended up as two entries, e.g. an
        older version): play time, sessions, lines seen, notes, cast and fix-ups move
        over, and src is removed. A backup is made first."""
        others = sorted((g for g in self.games_view.game_names(include_hidden=True)
                         if g != src), key=str.lower)
        if dst is None:
            if not others:
                info_dialog(self, "Nothing to merge with", "There's no other game yet.")
                return False
            d = Dialog(self, f"Merge “{src}” into…", "Pick the game to keep. Everything "
                       f"from “{src}” (play time, sessions, notes, cast, voices, fix-ups) "
                       "is added to it, then “" + src + "” is removed.", "merge")
            cb = QComboBox()
            cb.setAccessibleName("Game to keep")
            for g in others:
                cb.addItem(g, g)
            d.content.addWidget(cb)
            d.add_button("Cancel", accept=False)
            b = d.add_button("Merge", "primary")
            b.setDefault(True)
            if d.exec() != QDialog.Accepted:
                return False
            dst = cb.currentData()
            ask = False
        if not dst or dst == src:
            return False
        if ask and not confirm(self, "Merge games", f"Add everything from “{src}” to "
                               f"“{dst}” and remove “{src}”?", "Merge", icon="merge"):
            return False
        if self.game == src:
            self._use_game(dst)              # closes src's session first
        self._auto_backup()
        self.cfg.merge_game(src, dst)
        self.playlog.merge(src, dst)
        self.playlog.save()
        if getattr(self, "ach_store", None) is not None:
            self.ach_store.merge(src, dst)
            self.ach_store.save()
        if self.game == dst:
            self._load_game(dst)
            self._update_timer()
        self._refresh_recent()
        self._update_setup_game()
        if hasattr(self, "games_view"):
            self.games_view.current = dst
            self._refresh_games_view()
        self._toast(f"Merged {src} into {dst}")
        return True
