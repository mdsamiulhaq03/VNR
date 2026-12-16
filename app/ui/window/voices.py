"""Cast and Voices pages: characters' voices, presets, re-rolls and previews.

Part of MainWindow (app/ui/main_window.py): methods use the window's services and widgets
through self."""
from __future__ import annotations

import copy

import threading
import time
from PySide6.QtCore import QTimer
from ... import applog, winapi
from ... import presets as presets_mod
from ... import voices
from ...config import NARRATOR
from ...speech_queue import Line
from .. import theme
from ..characters_view import CUSTOM
from ..components import confirm, confirm_destructive, prompt
from ..dashboard import character_menu
from ..voice_picker import VoicePicker
from .common import iso_lang


class VoicesMixin:
    def _last_line_of(self, name: str) -> str:
        """The character's most recent line this session (History, else the transcript):
        a preview in the voice they'll really be heard saying."""
        from ..dashboard import _SPEAKER
        for view in (getattr(self, "history", None), getattr(self, "transcript", None)):
            lst = getattr(view, "list", view)
            if lst is None or not hasattr(lst, "count"):
                continue
            for i in range(lst.count() - 1, -1, -1):
                d = lst.item(i).data(_SPEAKER)
                if d and tuple(d)[0] == name and tuple(d)[1].strip():
                    return tuple(d)[1]
        return ""

    def _sample_for(self, name: str, pid: str = "", game: str | None = None) -> str:
        """Preview text: their last line (in the game being read), else the voice's
        sample line."""
        g = game or self.game
        last = self._last_line_of(name) if g == self.game else ""
        if last:
            return last
        p = self._find_preset(pid or self.cfg.character(g, name).get("preset") or "")
        if p:
            who = "the narrator" if name == NARRATOR else name
            return f"Hi, I'm {who}. " + presets_mod.sample_line(p)
        who = "the narrator" if name == NARRATOR else name
        return f"Hi, I'm {who}. This is what my voice sounds like."

    def _preview(self, name: str, game: str | None = None):
        """Say a sample line in the character's voice (game: another game's character,
        e.g. from the Games page; default the game being read)."""
        g = game or self.game
        line = self._sample_for(name, game=g)
        rec = self.cfg.character(g, name)
        self._show_line(name, line, rec, self.cfg.design(g, name))
        self.queue.say(Line(g, name, line, dict(rec),
                            iso_lang(self.cfg.settings.ocr_language),
                            self.cfg.design(g, name)))

    def _char_menu(self, name: str, pos):
        from ..characters_view import gender_group, in_main
        others = list(self.cfg.characters(self.game))
        rec = self.cfg.character(self.game, name)
        on_cast = self.tabs.currentWidget() is self.chars
        character_menu(self, name, others,
                       on_edit=None if on_cast else self._edit_character,
                       on_main_cast=self._toggle_main_cast,
                       in_main_cast=in_main(rec),
                       group=gender_group(rec), on_move=self._move_character,
                       current_filter=self.chars.filter_key if on_cast else "",
                       on_portrait=self._char_portrait,
                       has_portrait=bool(rec.get("portrait")),
                       on_merge=self._merge_character,
                       on_delete=self._delete_character,
                       on_rename=self._rename_character).exec(pos)

    def _rename_character(self, name: str):
        new, ok = prompt(self, "Rename character",
                         f"When the game shows “{name}” again, the line still goes to this "
                         "character. The voice stays the same.", name, "Rename")
        new = (new or "").strip()
        if not ok or not new or new == name:
            return
        if new in self.cfg.characters(self.game) and not confirm(
                self, "Merge characters", f"“{new}” already exists. Merge “{name}” into "
                f"“{new}”?", "Merge", icon="merge"):
            return
        result = self.cfg.rename_character(self.game, name, new)
        if not result:
            return
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_characters()
        self.fixups.reload()
        self._update_stats()
        if self.lbl_speaker.text().startswith(name):
            self.lbl_speaker.setText(self.lbl_speaker.text().replace(name, result, 1))
            self.av.set_name(result)
        self._set_status(f"Renamed {name} → {result}")

    def _edit_character(self, name: str):
        self.tabs.setCurrentWidget(self.chars)
        self.chars.select(name)

    def _delete_character(self, name: str):
        if not confirm(self, "Delete character",
                       f"Delete “{name}” from {self.game}? If they speak again they'll come "
                       "back as a new character with a fresh voice.", "Delete",
                       destructive=True):
            return
        self.cfg.delete_character(self.game, name)
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_characters()
        self._update_stats()
        self._refresh_recent()
        self._set_status(f"Deleted {name}")

    def _merge_character(self, src: str, dst: str):
        if not confirm(self, "Merge characters",
                       f"Merge “{src}” into “{dst}”? “{src}” is removed, its lines count for "
                       f"{dst}, and from now on “{src}” is read as {dst} (added to Fix-ups).",
                       "Merge", icon="merge"):
            return
        self.cfg.merge_character(self.game, src, dst)
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_characters()
        self.fixups.reload()
        self._update_stats()
        self._refresh_recent()
        self._set_status(f"Merged {src} into {dst}")

    def _merge_tagged(self):
        """One click: "Zalton (thinking)", "Zalton (whispering)"... become Zalton."""
        pairs = self.cfg.tagged_pairs(self.game)
        if not pairs:
            return
        listed = "\n".join(f"{a}  →  {b}" for a, b in pairs[:8]) + (
            f"\n…and {len(pairs) - 8} more" if len(pairs) > 8 else "")
        if not confirm(self, "Merge tagged names",
                       f"These are the same character with a tag on the name. Merge them? "
                       f"Their lines count for the main character, and later lines use its "
                       f"voice.\n\n{listed}", "Merge", icon="merge"):
            return
        done = self.cfg.fold_tagged(self.game)
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_characters()
        self._reload_cast()
        self.fixups.reload()
        self._update_stats()
        self._toast(f"Merged {len(done)} tagged name{'s' if len(done) != 1 else ''}")

    # ========================================================== characters
    def _others(self, name: str) -> dict:
        return {k: v for k, v in self.cfg.characters(self.game).items() if k != name}

    def _char_refresh(self, name: str, prewarm: bool = True):
        rec = self.cfg.character(self.game, name)
        design = self.cfg.design(self.game, name)
        self.chars.ensure(name, rec, design)
        self._reload_cast()
        if self.chars.md.current() == name:          # the Voices page's "Current" pill
            self._cast_selection_changed(name)
        if self.presets_view.vs_voices:              # "My VoiceStudio": who uses them
            self.presets_view.set_vs_used(self._vs_users())
        if prewarm and not rec.get("voice_override"):
            self.bank.prewarm(design)

    def _char_changed(self, name: str, changes: dict):
        self.cfg.update_character(self.game, name, **changes)
        self._char_refresh(name)

    def _char_voice(self, name: str, value: str):
        """The user picked a voice: it's theirs (AI casting leaves it alone)."""
        if value.startswith("preset:"):
            self.cfg.update_character(self.game, name, preset=value[7:], voice_override="",
                                      preset_auto=False, ai_cast=False, ai_suggest=None)
        elif value == CUSTOM:
            self.cfg.update_character(self.game, name, preset="", voice_override="",
                                      preset_auto=False, ai_cast=False)
        elif value:
            self.cfg.update_character(self.game, name, voice_override=value,
                                      preset_auto=False, ai_cast=False)
        self._char_refresh(name)
        self._preview(name)

    def _char_gender(self, name: str, gender: str):
        """The card's gender toggle: the same as moving to that group."""
        self._move_character(name, "unassigned" if gender not in ("male", "female")
                             else gender)

    def _move_character(self, name: str, group: str, preview: bool = True) -> bool:
        """Move a character to Male / Female / Unassigned. Male <-> Female: a voice of
        the wrong gender becomes a fitting one (your own VoiceStudio / Windows voice is
        kept). Unassigned keeps the voice. Returns True when the voice changed."""
        rec = self.cfg.character(self.game, name)
        gender = group if group in ("male", "female") else "unknown"
        changes: dict = {"gender": gender, "gender_auto": False}
        new_voice = False
        if gender != "unknown" and not rec.get("voice_override"):
            cur = presets_mod.by_id(self.cfg.settings.presets).get(rec.get("preset") or "")
            cur_g = cur.get("gender") if cur else rec.get("gender")
            if cur_g != gender:
                others = self._others(name)
                pid = voices.pick_preset(gender, others, self.cfg.game_presets(self.game),
                                         rec.get("role", ""), narrator=name == NARRATOR)
                changes["preset"] = pid
                if not pid:
                    changes.update(voices.custom_design(name, gender, others))
                new_voice = True
        self.cfg.update_character(self.game, name, **changes)
        rec = self.cfg.character(self.game, name)
        self._char_refresh(name, prewarm=new_voice)
        self.chars.md.refilter()                     # it leaves / joins the shown group
        shown = "The narrator" if name == NARRATOR else name
        title = {"male": "Male", "female": "Female"}.get(gender, "Unassigned")
        if new_voice:
            p = presets_mod.by_id(self.cfg.settings.presets).get(rec.get("preset") or "")
            self._set_status(f"{shown} moved to {title}: new voice "
                             f"{p['name'] if p else '(custom)'}")
            if preview:
                self._preview(name)
        else:
            self._set_status(f"{shown} moved to {title}")
        return new_voice

    # ---- portraits (optional) ----
    def _char_portrait(self, name: str, action: str, payload=None):
        """action: grab (from the game screen), file, bytes, clear, none (nothing to
        paste)."""
        from ... import portraits
        base = self.cfg.path.parent
        shown = "the narrator" if name == NARRATOR else name
        if action == "grab":
            self._grab_portrait(name)
            return
        if action == "none":
            self._set_status("No picture on the clipboard: copy an image (or an image "
                             "file) first")
            return
        if action == "clear":
            old = self.cfg.character(self.game, name).get("portrait")
            self.cfg.update_character(self.game, name, portrait="", portrait_src="",
                                      portrait_score=None)
            if old:
                portraits.delete(base, old)
            self._char_refresh(name, prewarm=False)
            self._set_status(f"Removed {shown}'s portrait")
            return
        try:
            pid = (portraits.save_file(base, payload) if action == "file"
                   else portraits.save_bytes(base, payload))
        except (ValueError, OSError) as e:
            self._toast(f"Couldn't use that picture: {e}", color=theme.WARN)
            return
        self._set_portrait(name, pid)

    def _set_portrait(self, name: str, pid: str, src: str = "manual",
                      score: float | None = None):
        """src: "manual" (the user chose it: never replaced automatically) or
        "auto-<source>" with its quality score."""
        from ... import portraits
        old = self.cfg.character(self.game, name).get("portrait")
        self.cfg.update_character(self.game, name, portrait=pid, portrait_src=src,
                                  portrait_score=None if score is None else round(score, 1))
        if old and old != pid:
            portraits.delete(self.cfg.path.parent, old)
        self._char_refresh(name, prewarm=False)
        self._set_status(f"New portrait for {'the narrator' if name == NARRATOR else name}")

    def _grab_portrait(self, name: str):
        """Drag a box on the screen (the game): that area becomes the portrait."""
        from ..region_picker import RegionPicker
        was_visible = self.isVisible() and not self.isMinimized()
        self.hide()
        self._picker = RegionPicker(f"Drag a box around {name}'s face. Esc cancels.",
                                    title="Portrait", color=theme.ACCENT)

        def grab(rect):
            from ... import portraits
            from ...sources.capture import Capturer
            try:
                cap = Capturer()
                try:
                    img = cap._grab_screen(rect)
                finally:
                    cap.close()
                pid = portraits.save(self.cfg.path.parent, img)
            except Exception as e:                # mss / PIL / disk
                self._toast(f"Couldn't grab the portrait: {e}", color=theme.WARN)
                pid = ""
            if was_visible:
                self.show()
            if pid:
                self._set_portrait(name, pid)

        def done(rect):
            if not rect or rect[2] < 8 or rect[3] < 8:
                if was_visible:
                    self.show()
                return
            QTimer.singleShot(150, lambda: grab(rect))   # the picker's veil is gone

        self._picker.picked.connect(done)
        self._picker.cancelled.connect(lambda: was_visible and self.show())
        QTimer.singleShot(200, self._picker.show)

    # ---- portrait from the speaker's face (hotkey / floating button / auto) ----
    AUTO_FACE_WAIT_S = 10.0       # auto: one try per character this often...
    AUTO_FACE_TRIES = 3           # ...and this many tries per session at most

    def _grab_speaker_face(self, auto: bool = False):
        """Find the face(s) on the game screen and make one the portrait of whoever is
        speaking now. One face: used straight away. More: a quick picker (not in auto
        mode). None: the drag-a-box grab (not in auto mode)."""
        name = getattr(self, "_cur_speaker", None)
        if auto:                                     # automatic: the portrait pipeline
            if self.game and name and name != NARRATOR:
                self._auto_portrait(name)
            return
        if not self.game or not name or name == NARRATOR:
            if not auto:
                self._toast("No one is speaking right now: wait for a character's line",
                            color=theme.WARN)
            return
        if getattr(self, "_face_busy", False):
            return
        picker = getattr(self, "_face_picker", None)
        if picker is not None and not auto:          # pressed again: cancel the picker
            try:
                if picker.isVisible():
                    picker.close()
                    return
            except RuntimeError:
                pass
        try:
            hwnd = self._resolve_hwnd()
            rect = winapi.client_rect_screen(hwnd) if hwnd else None
        except Exception:
            rect = None
        if not rect or rect[2] < 64 or rect[3] < 64:
            if not auto:
                self._toast("Can't see the game window: is it open (and not minimized)?",
                            color=theme.WARN)
            return
        self._face_busy = True
        if not auto:
            self._set_status(f"Looking for {name}'s face…")
        regions, cached = self._portrait_regions(rect)

        def job():
            crops, err = [], None
            try:
                from ... import faces
                from ...character_capture import cropper
                from ...character_capture.ui_detector import build_mask
                from ...sources.capture import Capturer
                cap = Capturer()
                try:
                    img = cap._grab_screen(tuple(rect))
                finally:
                    cap.close()
                found = faces.find(img)
                mask = build_mask(img, regions, None, cached, detect=False)

                def bust(f):                     # clear of the dialogue box when it can be
                    cs = cropper.candidate_crops(f.box, img.width, img.height, mask)
                    c = next((c for c in cs if c.overlap == 0), None)
                    return cropper.cut(img, c.rect) if c else faces.crop(img, f)
                # (bust portrait, face close-up)
                crops = [(bust(f), faces.crop(img, f, faces.THUMB_SCALE, 0.25))
                         for f in found[:9]]
            except Exception as e:
                err = str(e) or type(e).__name__
            try:
                self.bridge.faces_found.emit(name, crops, err, auto)
            except RuntimeError:                         # the window closed meanwhile
                pass
        threading.Thread(target=job, name="faces", daemon=True).start()

    def _on_faces_found(self, name: str, crops, err, auto: bool):
        self._face_busy = False
        crops = list(crops or [])
        if auto:                                     # (automatic ones use the pipeline)
            return
        if err:
            self._toast(f"Couldn't look for faces: {err}", color=theme.WARN)
            return
        if not crops:
            self._toast(f"No face found: drag a box around {name}'s face instead",
                        color=theme.WARN)
            self._grab_portrait(name)
            return
        if len(crops) == 1:
            self._save_face(name, crops[0][0])
            return
        from ..face_picker import FacePicker
        old = getattr(self, "_face_picker", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        self._face_picker = FacePicker(name, [thumb for _bust, thumb in crops])
        self._face_picker.picked.connect(lambda i: self._save_face(name, crops[i][0]))
        self._face_picker.destroyed.connect(lambda *_: setattr(self, "_face_picker", None))
        self._face_picker.popup(self._game_rect_logical())

    def _save_face(self, name: str, img, quiet: bool = False):
        from ... import portraits
        try:
            pid = portraits.save(self.cfg.path.parent, img)
        except Exception as e:                       # PIL / disk
            if not quiet:
                self._toast(f"Couldn't save the portrait: {e}", color=theme.WARN)
            return
        self._set_portrait(name, pid)
        self._update_chat_head()
        if not quiet:
            self._toast(f"New portrait for {name}")
        else:
            applog.log("app", f"portrait for {name} from the face on screen (auto)")

    def _auto_face_soon(self, name: str):
        """Settings → auto portraits: a character with no portrait (or an automatic one
        their sprite could beat) just spoke; try a moment later, when the scene has been
        drawn."""
        if not getattr(self.cfg.settings, "auto_portrait", False) or name == NARRATOR:
            return
        if not self._portrait_wanted(name):
            return
        tries = self.__dict__.setdefault("_auto_face_tries", {})
        key = (self.game, name)
        n, last = tries.get(key, (0, 0.0))
        now = time.monotonic()
        if n >= self.AUTO_FACE_TRIES or now - last < self.AUTO_FACE_WAIT_S:
            return
        tries[key] = (n + 1, now)
        QTimer.singleShot(400, lambda: getattr(self, "_cur_speaker", None) == name and
                          self._grab_speaker_face(auto=True))

    # ---- automatic portraits (app/character_capture does the work, off this thread) ----
    def _portrait_policy(self):
        from ...character_capture.models import QualityPolicy
        s = self.cfg.settings
        return QualityPolicy(save_min=float(getattr(s, "portrait_min_score", 85) or 85))

    def _portrait_pipeline(self):
        from ...character_capture.capture_pipeline import Pipeline
        pipe = self.__dict__.get("_portrait_pipe")
        if pipe is None:
            pipe = self._portrait_pipe = Pipeline(
                self._portrait_policy(), self.cfg.path.parent / "portrait_cache")
        pipe.policy = self._portrait_policy()          # Settings may have changed
        return pipe

    def _portrait_regions(self, rect) -> tuple[dict, list]:
        """The OCR areas as fractions of the game window, and the panels remembered for
        this game: what a portrait crop must stay out of."""
        from ...sources.capture import rect_to_frac
        s = self.cfg.settings
        t = s.target_window or {}
        exe = t.get("exe", "")
        regions: dict = {}
        if exe:
            regions = dict(self.cfg.window_regions(exe) or {})
        elif rect and rect[2] > 0 and rect[3] > 0:     # areas fixed on the screen
            for key, r in (("text", s.ocr_text_region), ("name", s.ocr_name_region)):
                if r:
                    regions[key] = rect_to_frac(list(r), tuple(rect))
        try:
            cached = self._portrait_pipeline().panels.get(exe)
        except Exception:
            cached = []
        return regions, cached

    def _sprite_now(self, name: str):
        """(SpriteInfo, command port) of the line on screen when it came from the hook
        for `name`; (None, 0) otherwise."""
        from ...character_capture.models import SpriteInfo
        got = getattr(self, "_hook_spr", None)
        if not got or getattr(self, "_line_source", "") != "hook":
            return None, 0
        who, raw, cmd, when = got
        if who != name or time.monotonic() - when > 60:
            return None, 0
        return SpriteInfo.from_packet(raw), int(cmd or 0)

    def _portrait_wanted(self, name: str) -> bool:
        """No portrait yet, or an automatic one from a screenshot or a file that the
        speaker's sprite (on screen now, hook v9+) could replace."""
        rec = self.cfg.character(self.game, name)
        if not rec.get("portrait"):
            return True
        src = str(rec.get("portrait_src") or "")
        if not src.startswith("auto-") or src == "auto-renpy":
            return False                                # the user's own, or the best kind
        sprite, cmd = self._sprite_now(name)
        return bool(sprite and sprite.tag and sprite.render and cmd)

    def _image_tags(self, name: str) -> tuple:
        """Image tags the game's script ties to this character (Character(image=...),
        and its say tag when that is a real word)."""
        m = getattr(self, "_matcher", None)
        if m is None or getattr(self, "_matcher_game", "") != self.game:
            return ()
        out = []
        for cd in m.script.chars.values():
            if cd.name and cd.name.lower() == name.lower():
                if cd.image:
                    out.append(cd.image)
                if len(cd.tag) >= 3 and cd.tag.isidentifier():
                    out.append(cd.tag)
        return tuple(dict.fromkeys(out))

    def _auto_portrait(self, name: str):
        """Look for a portrait of the speaker in the background; the result comes back
        to _on_portrait_ready. One attempt at a time."""
        if getattr(self, "_portrait_busy", False) or not self.game:
            return
        from ...character_capture.capture_pipeline import Deps
        from ...character_capture.models import CaptureRequest
        rec = self.cfg.character(self.game, name)
        try:
            hwnd = self._resolve_hwnd()
            rect = winapi.client_rect_screen(hwnd) if hwnd else None
        except Exception:
            hwnd, rect = 0, None
        if rect and (rect[2] < 64 or rect[3] < 64):
            rect = None
        regions, _cached = self._portrait_regions(rect)
        info = self.cfg.game_info(self.game)
        sprite, cmd = self._sprite_now(name)
        t = self.cfg.settings.target_window or {}
        req = CaptureRequest(
            game=self.game, name=name,
            folder=str(info.get("path") or "") if info.get("engine") == "renpy" else "",
            exe=t.get("exe", ""), regions=regions, sprite=sprite,
            tags=self._image_tags(name),
            existing_src=str(rec.get("portrait_src") or ""),
            existing_score=float(rec.get("portrait_score") or 0),
            has_portrait=bool(rec.get("portrait")))
        m = getattr(self, "_matcher", None)
        deps = Deps(script=m.script if m is not None and
                    getattr(self, "_matcher_game", "") == self.game else None,
                    segment=bool(getattr(self.cfg.settings, "portrait_segment", False)))
        if sprite is not None and sprite.tag and cmd:
            deps.render_sprite = self._sprite_renderer(cmd)
        if hwnd and rect:
            deps.grab_frames = self._frame_grabber(hwnd,
                                                   bool(self.cfg.settings.background_capture))
        deps.ocr = self._portrait_ocr()
        if deps.render_sprite is None and deps.grab_frames is None and not req.folder:
            return
        pipe = self._portrait_pipeline()
        self._portrait_busy = True

        def job():
            out = None
            try:
                out = pipe.run(req, deps)
            except Exception as e:                       # never let a portrait break reading
                applog.warn("app", f"portrait for {name} failed: {e}")
            try:
                self.bridge.portrait_ready.emit(name, out, req)
            except RuntimeError:                         # the window closed meanwhile
                pass
        threading.Thread(target=job, name="portrait", daemon=True).start()

    def _sprite_renderer(self, cmd: int):
        """sprite -> (PIL image | None, error): the game draws it into a temp PNG."""
        hook = self.hook

        def render(sprite):
            from PIL import Image
            from ...character_capture import renpy_extractor
            renpy_extractor.cleanup()
            path = renpy_extractor.new_sprite_path()
            white = renpy_extractor.white_path(path)
            ok, err = hook.request_sprite(cmd, sprite.tag, str(path))
            try:
                if not ok:
                    return None, err
                with Image.open(path) as b:
                    b.load()
                    black_img = b.copy()
                try:
                    with Image.open(white) as w:
                        w.load()
                        white_img = w.copy()
                except OSError:
                    white_img = None
                return renpy_extractor.matte(black_img, white_img), ""
            except OSError as e:
                return None, str(e)
            finally:
                for f in (path, white):
                    try:
                        f.unlink()
                    except OSError:
                        pass
        return render

    @staticmethod
    def _frame_grabber(hwnd: int, background: bool):
        """() -> [frames]: a few pictures of the game window over half a second (the
        window's size is read again each time: it may be resized or go fullscreen)."""
        def grab():
            from ...character_capture.screenshot_extractor import grab_frames
            from ...sources.capture import Capturer
            cap = Capturer()
            try:
                def one():
                    if winapi.is_minimized(hwnd):
                        return None
                    if background:
                        im = winapi.capture_window(hwnd)
                        if im is not None:
                            return im
                    r = winapi.client_rect_screen(hwnd)
                    if not r or r[2] < 64 or r[3] < 64:
                        return None
                    return cap._grab_screen(tuple(r))
                return grab_frames(one)
            finally:
                cap.close()
        return grab

    @staticmethod
    def _portrait_ocr():
        """img -> text boxes (left, top, width, height), or None without OCR."""
        try:
            from ...sources import paddle_ocr
            if not paddle_ocr.available():
                return None
        except Exception:
            return None

        def ocr(img):
            from ...sources.paddle_ocr import PaddleOcr
            eng = PaddleOcr(limit=1280 if max(img.size) > 1000 else 960)
            return [(left, top, w, h) for _t, h, top, left, w in eng.lines(img)]
        return ocr

    def _on_portrait_ready(self, name: str, out, req):
        self._portrait_busy = False
        if out is None:
            return
        applog.log("app", f"portrait for {name}: {out.summary()}")
        res = out.result
        if res is None or req is None or req.game != self.game:
            return
        from ... import portraits
        from ...character_capture.models import auto_src, should_replace
        rec = self.cfg.character(self.game, name)     # as it is now: the user may have
        if not should_replace(bool(rec.get("portrait")),  # set one meanwhile
                              str(rec.get("portrait_src") or ""),
                              float(rec.get("portrait_score") or 0), res,
                              self._portrait_policy()):
            return
        try:
            pid = portraits.save(self.cfg.path.parent, res.image)
        except Exception as e:                           # PIL / disk
            applog.warn("app", f"portrait for {name} not saved: {e}")
            return
        self._set_portrait(name, pid, auto_src(res.source), res.score)
        self._update_chat_head()
        applog.log("app", f"portrait for {name} from the {res.source} "
                          f"(quality {res.score:.0f})")

    def _set_main(self, name: str, on: bool):
        """Main characters: only ever by hand. Out of Main is "automatic" again (None),
        so the background voice prep of big characters keeps working."""
        self.cfg.update_character(self.game, name, main_cast=True if on else None)
        rec = self.cfg.character(self.game, name)
        if on and not rec.get("voice_override"):
            self.bank.prewarm(self.cfg.design(self.game, name))   # made now, quietly
        self._char_refresh(name, prewarm=False)
        self.chars.md.refilter()
        shown = "The narrator" if name == NARRATOR else name
        self._set_status(f"{shown} added to Main: their voice is made ahead" if on else
                         f"{shown} removed from Main")

    def _pick_voice(self, name: str):
        """The grouped voice picker for one character."""
        rec = self.cfg.character(self.game, name)
        used: dict[str, list[str]] = {}
        for n, r in self.cfg.characters(self.game).items():
            if r.get("preset") and not r.get("voice_override"):
                used.setdefault(r["preset"], []).append("Narrator" if n == NARRATOR else n)
        # Previews in the picker say this character's own last line (or the sample).
        dlg = VoicePicker(self, "the narrator" if name == NARRATOR else name, rec,
                          self._shown_presets(), used, self.chars.sources,
                          lambda pid, n=name: self._preset_preview(pid,
                                                                   self._sample_for(n, pid)),
                          favorites=self.cfg.settings.favorite_presets,
                          is_playing=self.player.is_playing)
        if dlg.exec() and dlg.choice:
            self._char_voice(name, dlg.choice)

    def _char_role(self, name: str, role: str):
        """A role was chosen: switch to a voice from the role's group if the current one
        isn't from it (your own and Windows voices are kept)."""
        self.cfg.update_character(self.game, name, role=role)
        rec = self.cfg.character(self.game, name)
        want = presets_mod.category_for_role(role, rec.get("gender", "unknown"))
        cur = presets_mod.by_id(self.cfg.settings.presets).get(rec.get("preset") or "")
        if want and not rec.get("voice_override") and \
                (cur is None or presets_mod.category_of(cur) != want):
            g = rec.get("gender", "unknown")
            if presets_mod.CATEGORY[want]["gender"] in ("female", "male"):
                g = presets_mod.CATEGORY[want]["gender"]
            pid = voices.pick_preset(g, self._others(name), self.cfg.game_presets(self.game),
                                     role, narrator=role in ("narration", "inner thoughts"))
            pick = presets_mod.by_id(self.cfg.settings.presets).get(pid)
            if pick and presets_mod.category_of(pick) == want:
                self.cfg.update_character(self.game, name, preset=pid, voice_override="")
                self._char_refresh(name)
                self._set_status(f"{name} is now voiced by {pick['name']} "
                                 f"({presets_mod.CATEGORY[want]['title']})")
                self._preview(name)
                return
        self._char_refresh(name)

    def _cast_group_changed(self, group: str):
        self.cfg.settings.cast_group = group
        self.cfg.save()

    def _char_reroll(self, name: str):
        rec = self.cfg.character(self.game, name)
        others = self._others(name)
        g = rec.get("gender", "unknown")
        want = presets_mod.category_for_role(rec.get("role", ""), g)
        game_presets = self.cfg.game_presets(self.game)
        pool = [p for p in game_presets
                if (g == "unknown" or p.get("gender") == g)
                and not voices.is_narrator_voice(p)]
        if want:                            # a role: stay in its group
            pool = [p for p in game_presets
                    if presets_mod.category_of(p) == want] or pool
        used = {o.get("preset") for o in others.values()}
        cur = rec.get("preset", "")
        ids = [p["id"] for p in pool]
        nxt = ""
        if cur in ids:                      # next unused preset after the current one
            k = ids.index(cur)
            for p in ids[k + 1:] + ids[:k]:
                if p not in used:
                    nxt = p
                    break
        elif ids:
            nxt = next((p for p in ids if p not in used), "")
        if nxt:
            self.cfg.update_character(self.game, name, preset=nxt, voice_override="",
                                      preset_auto=False, ai_cast=False)
        else:                               # no free preset: new custom voice
            self.cfg.update_character(self.game, name, preset="", voice_override="",
                                      preset_auto=False, ai_cast=False,
                                      **voices.custom_design(name, g, others))
        self._char_refresh(name)
        self._preview(name)

    def _reassign_all(self, confirmed: bool = False):
        chars = self.cfg.characters(self.game)
        if not confirmed and not confirm_destructive(
                self, "Re-assign every voice?",
                f"All {len(chars)} characters of {self.game} get a fresh voice that suits "
                "their gender and role. The voices you chose by hand are replaced too.",
                ok="Re-assign voices"):
            return
        before = {n: {k: copy.deepcopy(r[k]) for k in self.VOICE_FIELDS if k in r}
                  for n, r in chars.items()}      # for Undo
        for name in list(chars):
            if name == NARRATOR:
                continue
            chars[name]["preset"] = None        # free all presets first
        for name in list(chars):
            if name == NARRATOR:
                continue
            g = chars[name].get("gender", "unknown")
            pid = voices.pick_preset(g, {k: v for k, v in chars.items() if k != name},
                                     self.cfg.game_presets(self.game),
                                     chars[name].get("role", ""))
            chars[name].update(preset=pid, voice_override="", preset_auto=True,
                               ai_cast=False)
            if not pid:
                chars[name].update(voices.custom_design(name, g, chars))
        self.cfg.save()
        self._reload_characters()
        for n in chars:
            self.bank.prewarm(self.cfg.design(self.game, n))
        left = len(voices.clashes(self.cfg.characters(self.game)))
        self._toast("Every character got a fresh voice" + (
            f" · {left} still share a voice (not enough voices to go round)" if left else ""),
            action=(
            "Undo", lambda g=self.game, b=before: self._restore_voices(g, b)))

    # The fields that make a character's voice (preset or custom design, own choice).
    VOICE_FIELDS = ("preset", "voice_override", "age", "pitch", "style", "vibe", "seed",
                    "accent", "age_override", "pitch_override")

    def _restore_voices(self, game: str, before: dict):
        """Undo of "Re-assign voices": every character's voice as it was."""
        chars = self.cfg.characters(game)
        for name, fields in before.items():
            rec = chars.get(name)
            if rec is None:
                continue
            for k in self.VOICE_FIELDS:
                if k in fields:
                    rec[k] = fields[k]
                else:
                    rec.pop(k, None)
        self.cfg.save()
        if game == self.game:
            self._reload_characters()
        self._toast("Voices restored")

    def _accent_changed(self):
        self._reload_characters()
        self._reload_presets()
        for n in self.cfg.characters(self.game):
            self.bank.prewarm(self.cfg.design(self.game, n))

    # ============================================================= presets
    def _preset_design(self, pid: str, by_id: dict | None = None) -> dict:
        return voices.effective({"preset": pid},
                                by_id if by_id is not None else
                                presets_mod.by_id(self.cfg.settings.presets),
                                self.cfg.settings.accent_override)

    def _preset_status(self) -> dict[str, str]:
        """Every voice's state: 'ready' / 'making' / 'failed' / '' (made on first use)."""
        by_id = presets_mod.by_id(self.cfg.settings.presets)
        return {p["id"]: self.bank.status(self._preset_design(p["id"], by_id))
                for p in self.cfg.settings.presets}

    def _preset_users(self) -> dict[str, list[str]]:
        used: dict[str, list[str]] = {}
        for n, r in self.cfg.characters(self.game).items():
            if r.get("preset") and not r.get("voice_override"):
                used.setdefault(r["preset"], []).append("Narrator" if n == NARRATOR else n)
        return used

    def _shown_presets(self) -> list[dict]:
        """This game's voices as it shows them (its own names for renamed voices)."""
        names = self.cfg.voice_names(self.game)
        out = []
        for p in self.cfg.game_presets(self.game):
            n = names.get(p["id"])
            out.append({**p, "name": n, "_own_name": p.get("name", "")}
                       if n and n != p.get("name") else p)
        return out

    def _vs_users(self) -> dict[str, list[str]]:
        """Your VoiceStudio voices' profile ids -> this game's characters using them."""
        used: dict[str, list[str]] = {}
        for n, r in self.cfg.characters(self.game).items():
            ov = r.get("voice_override") or ""
            if ov.startswith("vs:"):
                used.setdefault(ov[3:], []).append("Narrator" if n == NARRATOR else n)
        return used

    def _vs_name(self, pid: str) -> str:
        return next((p["name"] for p in self.presets_view.vs_voices if p["id"] == pid), pid)

    def _vs_preview(self, pid: str):
        """Hear one of your VoiceStudio voices (straight from its profile)."""
        name = self._vs_name(pid)
        line = f"Hi, I'm {name}. This is what my voice sounds like."
        self.lbl_speaker.setText(name)
        self.lbl_voice.setText("Your VoiceStudio voice")
        self.lbl_text.setText(line)
        self.queue.say(Line(self.game, name, line, {"voice_override": "vs:" + pid},
                            iso_lang(self.cfg.settings.ocr_language), {}))

    def _vs_use_for(self, pid: str, pos):
        """Give one of your VoiceStudio voices to one of this game's characters."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        users = set(self._vs_users().get(pid, []))
        met = self.cfg.met_characters(self.game)
        chars = sorted(met, key=lambda n: -int(met[n].get("lines", 0)))
        for n in chars:
            shown = "Narrator" if n == NARRATOR else n
            a = m.addAction(shown, lambda n=n: self._char_voice(n, "vs:" + pid))
            a.setCheckable(True)
            a.setChecked(shown in users)
        if not chars:
            m.addAction("No characters in this game yet").setEnabled(False)
        m.exec(pos)
        self.presets_view.set_vs_used(self._vs_users())
        self.presets_view.set_used(self._preset_users())

    def _reload_presets(self):
        gone = self.cfg.removed_voices(self.game)
        self.presets_view.set_game(self.game, self.cfg.voice_names(self.game),
                                   [p for p in self.cfg.settings.presets if p["id"] in gone])
        self.presets_view.used = self._preset_users()
        self.presets_view.vs_used = self._vs_users()
        self.presets_view.load(self.cfg.game_presets(self.game), self._preset_status())
        self.chars.set_sources(self._shown_presets(), self._vs_profiles, self._sapi_voices)

    def _refresh_ready(self, force: str = ""):
        """Voice states changed (a voice was made, failed or is being made): update
        only the cards whose state changed. Rebuilding all ~100 cards took ~300 ms of
        frozen window every time a voice finished."""
        st = self._preset_status()
        shown = self.presets_view._status
        for p in self.cfg.settings.presets:
            new = st.get(p["id"], "")
            if p["id"] == force or p["id"] not in shown or shown[p["id"]] != new:
                self.presets_view.update(p, new)
        self._sync_busy()

    # ---- voices being made: a turning arc on the speaker's avatar everywhere ----
    def _making(self, name: str) -> bool:
        try:
            return self.bank.status(self.cfg.design(self.game, name)) == "making"
        except Exception:
            return False

    def _sync_busy(self, full: bool = True):
        """Called when a voice starts or finishes being made (every avatar), and for
        each new line (full=False: only the speaker's, so per-line work stays cheap)."""
        last = getattr(self, "_last_shown", None)
        cur = last[0] if last else None
        now = bool(cur) and self._making(cur)
        if hasattr(self, "av"):
            self.av.set_busy(now)
        if hasattr(self, "stage_portrait"):
            self.stage_portrait.set_busy(now)
        self._update_chat_head(busy=now)
        if not full:
            return
        names = list(self.cfg.characters(self.game))
        busy = {n for n in names if self._making(n)}
        if hasattr(self, "cast"):
            self.cast.set_busy(busy)
            self.cast.set_status({n: self._voice_status(n) for n in names})
        if hasattr(self, "chars"):
            for n in names:
                if self.chars.cards.built(n) is not None:
                    self._card_status(n, n in busy)

    def _voice_status(self, name: str) -> str | None:
        """A character's made voice: 'ready' / 'making' / 'failed' / '' (not made yet);
        None when they use a Windows voice or one of your own VoiceStudio voices."""
        rec = self.cfg.characters(self.game).get(name) or {}
        if rec.get("voice_override"):
            return None
        try:
            return self.bank.status(self.cfg.design(self.game, name))
        except Exception:
            return ""

    def _card_status(self, name: str, busy: bool | None = None):
        st = self._voice_status(name)
        self.chars.set_tile_status(name, st)     # the Cast grid's chip
        card = self.chars.cards.built(name)
        if card is None:
            return
        card.set_voice_status(st)
        card.avatar.set_busy(st == "making" if busy is None else busy)
        if hasattr(self, "history"):                  # their last line this session
            for it in reversed(self.history.line_items()):
                sp, text = it.data(0x0100)
                if sp == name:
                    card.set_last_line(text)
                    break

    def _cast_voice_menu(self, name: str, pos):
        """The Read panel's voice dropdown: every voice by category, the current one
        ticked, "More voices…" for the full picker. Other settings stay as they are."""
        from PySide6.QtWidgets import QMenu
        rec = self.cfg.character(self.game, name)
        cur = "" if rec.get("voice_override") else (rec.get("preset") or "")
        m = QMenu(self)
        groups: dict[str, list] = {}
        for p in self._shown_presets():
            groups.setdefault(presets_mod.category_of(p), []).append(p)
        for c in presets_mod.CATEGORIES:
            items = groups.get(c["key"])
            if not items:
                continue
            sub = m.addMenu(c["title"])
            for p in items:
                a = sub.addAction(p.get("name", p["id"]),
                                  lambda pid=p["id"]: self._char_voice(name, f"preset:{pid}"))
                a.setCheckable(True)
                a.setChecked(p["id"] == cur)
                if p["id"] == cur:
                    sub.setIcon(theme.icon("check", "ACCENT_TEXT"))
        m.addSeparator()
        m.addAction("More voices…", lambda: self._pick_voice(name))
        m.exec(pos)

    def _char_retry(self, name: str):
        self.bank.retry(self.cfg.design(self.game, name))
        self._refresh_ready()

    def _on_prep_progress(self, done: int, total: int):
        text = f"Preparing main cast: {done}/{total}" if total else ""
        if hasattr(self, "lbl_prep"):
            self.lbl_prep.setText(text)
            self.lbl_prep.setVisible(bool(text))
        if hasattr(self, "games_page"):
            self.games_page.header.set_subtitle(text)

    # ---- the casting studio: favourites, "Use for…", "Prepare voice" ----
    def _preset_favorite(self, pid: str, on: bool):
        favs = [f for f in self.cfg.settings.favorite_presets if f != pid]
        if on:
            favs.append(pid)
        self.cfg.settings.favorite_presets = favs
        self.cfg.save()
        self.presets_view.set_favorites(favs)

    def _preset_use_for(self, pid: str, pos):
        """Give a voice to one of this game's characters (their other settings stay)."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        users = set(self._preset_users().get(pid, []))
        met = self.cfg.met_characters(self.game)
        chars = sorted(met, key=lambda n: -int(met[n].get("lines", 0)))
        for n in chars:
            shown = "Narrator" if n == NARRATOR else n
            a = m.addAction(shown, lambda n=n: self._char_voice(n, f"preset:{pid}"))
            a.setCheckable(True)
            a.setChecked(shown in users)
        if not chars:
            m.addAction("No characters in this game yet").setEnabled(False)
        m.exec(pos)
        self.presets_view.set_used(self._preset_users())

    def _preset_assign(self, pid: str, name: str):
        """Voices › Fits best › Use for X: give the voice to that character."""
        self._char_voice(name, f"preset:{pid}")
        self.presets_view.set_used(self._preset_users())
        self._toast(f"{name} now speaks with {self.cfg.voice_name(self.game, pid)}")

    def _preset_hear_for(self, pid: str, name: str):
        """Voices › Fits best › ▶: this voice reading the character's own last line (a
        sample line when they haven't spoken in this session)."""
        line = ""
        if hasattr(self, "history"):
            for it in reversed(self.history.line_items()):
                sp, text = it.data(0x0100)
                if sp == name and text:
                    line = text
                    break
        self._preset_preview(pid, line)

    def _cast_the_needed(self):
        """"N characters need a voice › Cast them": the Cast page, showing them."""
        self.tabs.setCurrentWidget(self.chars)
        self.chars.set_chosen("status", "unassigned", True)
        need = self._need_voice(self.cfg.met_characters(self.game))
        if need:
            self.chars.select(need[0])

    def _need_voice(self, chars: dict) -> list[str]:
        """Characters without a voice of their own yet (no preset and none of your own
        voices), or whose voice failed, most lines first."""
        out = []
        for n, r in chars.items():
            if n == NARRATOR:
                continue
            if not r.get("preset") and not r.get("voice_override"):
                out.append(n)
            elif self._voice_status(n) == "failed":
                out.append(n)
        return sorted(out, key=lambda n: -int(chars[n].get("lines", 0) or 0))

    def _preset_prepare(self, pid: str):
        design = self._preset_design(pid)
        self.bank.prewarm(design)
        self._refresh_ready(force=pid)
        self._toast("Making this voice in quiet time: it's ready in about 20 s")

    def _preset_retry(self, pid: str):
        self.bank.retry(self._preset_design(pid))
        self._refresh_ready()

    def _find_preset(self, pid: str) -> dict | None:
        return presets_mod.by_id(self.cfg.settings.presets).get(pid)

    # what each setting is called in "Last change: Mira · speed 1.1×"
    _CHANGE_NAMES = {"speed": "speed", "volume": "volume", "gender": "gender", "age": "age",
                     "pitch": "pitch", "accent": "accent", "style": "style", "vibe": "vibe",
                     "category": "group", "best_for": "best for", "seed": "a new person",
                     "note": "description", "texture": "texture"}

    def _remember_change(self, pid: str, p: dict, changes: dict):
        """Keep what a change replaced, for the Voices header's Undo (the last one)."""
        old = {k: p.get(k) for k in changes}
        if all(old[k] == changes[k] for k in changes):
            return
        what = [self._CHANGE_NAMES.get(k, k) for k in changes]
        val = ""
        if list(changes) == ["speed"]:
            val = f" {float(changes['speed'] or 1.0):g}×"
        elif list(changes) == ["volume"]:
            val = f" {round(float(changes['volume'] or 1.0) * 100)}%"
        elif len(changes) == 1 and isinstance(next(iter(changes.values())), str):
            val = f" {next(iter(changes.values()))}"
        name = self.cfg.voice_name(self.game, pid) if self.game else p.get("name", "")
        self._voice_undo = (pid, old, f"{name} · {', '.join(what)}{val}")
        self.presets_view.set_last_change(self._voice_undo[2])

    def _preset_undo(self):
        """The header's Undo: the last change to a voice is put back."""
        undo = getattr(self, "_voice_undo", None)
        if not undo:
            return
        pid, old, text = undo
        self._voice_undo = None
        self.presets_view.set_last_change("")
        p = self._find_preset(pid)
        if not p:
            return
        if "seed" in old:                        # "New person": back to the old voice
            self.bank.forget(self._preset_design(pid))
            p["seed"] = old["seed"]
            self.cfg.save()
            self._refresh_ready(force=pid)
            self._reload_characters()
            self.presets_view.update(p, bool(self.bank.cached(self._preset_design(pid))))
        else:
            self._preset_changed(pid, dict(old), record=False)
        self._set_status(f"Undone: {text}")

    def _preset_changed(self, pid: str, changes: dict, record: bool = True):
        p = self._find_preset(pid)
        if not p:
            return
        if record and set(changes) - {"name"}:
            self._remember_change(pid, p, {k: v for k, v in changes.items() if k != "name"})
        if "name" in changes and pid.startswith("u-"):    # your own voice: renamed everywhere
            changes = dict(changes)
            name = (changes.pop("name") or "").strip()[:60]
            if name and name != p.get("name"):
                self._rename_own_voice(pid, name)
            if not changes:
                return
        if "name" in changes:               # a built-in voice: renamed for this game only
            changes = dict(changes)
            self._rename_voice_here(pid, changes.pop("name"))
            if not changes:
                return
        p.update(changes)
        self.cfg.save()
        if set(changes) <= {"category", "best_for"}:     # listing only: the voice is the same
            if "category" in changes:
                self._reload_presets()
            return
        self.presets_view.update(p, bool(self.bank.cached(self._preset_design(pid))))
        if "name" in changes or "gender" in changes:
            self.chars.set_sources(self.cfg.settings.presets, self._vs_profiles,
                                   self._sapi_voices)
        self._reload_characters()
        if "name" not in changes:
            self.bank.prewarm(self._preset_design(pid))

    def _rename_own_voice(self, pid: str, name: str):
        """A voice you made: its name changes in every game (any per-game name goes)."""
        p = self._find_preset(pid)
        if not p:
            return
        p["name"] = name
        for info in self.cfg.settings.games.values():
            names = info.get("voice_names") if isinstance(info, dict) else None
            if names and pid in names:
                names.pop(pid)
                if not names:
                    info.pop("voice_names")
        self.cfg.save()
        if self.game:
            gone = self.cfg.removed_voices(self.game)
            self.presets_view.set_game(self.game, self.cfg.voice_names(self.game),
                                       [q for q in self.cfg.settings.presets if q["id"] in gone])
        self.presets_view.update(p, self._preset_status().get(pid, ""))
        self.chars.set_sources(self._shown_presets(), self._vs_profiles, self._sapi_voices)
        self._reload_characters()
        self._set_status(f"Voice renamed to {name} (in every game)")

    def _rename_voice_here(self, pid: str, name):
        """The voice's name in this game (None / '' = its own name again)."""
        if not self.game:
            return
        self.cfg.set_voice_name(self.game, pid, name or "")
        p = self._find_preset(pid)
        gone = self.cfg.removed_voices(self.game)
        self.presets_view.set_game(self.game, self.cfg.voice_names(self.game),
                                   [q for q in self.cfg.settings.presets if q["id"] in gone])
        if p:
            self.presets_view.update(p, self._preset_status().get(pid, ""))
        self.chars.set_sources(self._shown_presets(), self._vs_profiles, self._sapi_voices)
        shown = self.cfg.voice_name(self.game, pid)
        self._set_status(f"Voice renamed to {shown} in {self.game}" if name else
                         f"{shown}: its own name again in {self.game}")

    def _preset_reroll(self, pid: str):
        p = self._find_preset(pid)
        if not p:
            return
        self._remember_change(pid, p, {"seed": None})
        self.bank.forget(self._preset_design(pid))
        p["seed"] = voices.fresh_seed({x.get("seed") for x in self.cfg.settings.presets})
        self.cfg.save()
        self._refresh_ready(force=pid)
        self._reload_characters()
        self._preset_preview(pid)

    def _preset_preview(self, pid: str, text: str = ""):
        p = self._find_preset(pid)
        if not p:
            return
        line = text.strip() or presets_mod.sample_line(p)
        design = self._preset_design(pid)
        self.lbl_speaker.setText(p["name"])
        self.lbl_voice.setText(voices.instruct(design))
        self.lbl_text.setText(line)
        self.queue.say(Line(self.game, p["name"], line, {}, "en", design))

    def _preset_preview_kind(self, pid: str, which: str):
        """The voice says the standard comparison line or its character sample. The
        previous preview stops (queue.say)."""
        p = self._find_preset(pid)
        if not p:
            return
        line = presets_mod.STANDARD_LINE if which == "standard" else \
            presets_mod.sample_line(p)
        design = self._preset_design(pid)
        self.lbl_speaker.setText(p["name"])
        self.lbl_voice.setText(voices.instruct(design))
        self.lbl_text.setText(line)
        self.queue.say(Line(self.game, p["name"], line, {}, "en", design))

    # ---- reference scripts and recordings ----
    def _preset_ref_script(self, pid: str, takes):
        """Save edited takes (or None: back to the built-in script). A designed voice reads
        take 1, so changing it makes a new clone (the old one is pruned)."""
        p = self._find_preset(pid)
        if not p:
            return
        if takes:
            p["script"] = [t.strip() for t in takes]
        else:
            p.pop("script", None)
        if presets_mod.script_takes(p) == tuple(presets_mod.REF_SCRIPTS.get(pid, ())):
            p.pop("script", None)
        self._preset_refs_changed(p)
        self._toast("Script saved" if takes else "Script reset to the built-in one")

    def _preset_refs_changed(self, p: dict):
        self.cfg.save()
        self.bank.prune(self.cfg.used_voice_keys())
        self.presets_view.update(p, self.bank.status(self._preset_design(p["id"])))
        self._reload_characters()

    def _preset_ref_action(self, pid: str, action: str, take: int):
        from ... import voice_refs
        p = self._find_preset(pid)
        if not p:
            return
        base = self.bank.refs_dir()
        if action == "record":
            self._toggle_recording(pid, take)
        elif action == "upload":
            from PySide6.QtWidgets import QFileDialog
            path, _f = QFileDialog.getOpenFileName(
                self, f"Recording of take {take}", "",
                "Audio (*.wav *.flac *.ogg *.mp3);;All files (*)")
            if not path:
                return
            try:
                with open(path, "rb") as f:
                    data = f.read()
                e = voice_refs.save_take(base, p, take, data, "upload")
            except (OSError, ValueError) as ex:
                self._toast(f"Couldn't use that file: {ex}", color=theme.DANGER)
                return
            self._take_saved(p, take, e)
        elif action == "play":
            e = (p.get("takes") or {}).get(str(take))
            if e:
                try:
                    wav = (base / e["file"]).read_bytes()
                except OSError:
                    self._toast("That recording is missing", color=theme.DANGER)
                    return
                self.queue.stop()
                self.player.play_bytes(wav)
        elif action == "use":
            e = (p.get("takes") or {}).get(str(take))
            if e and e.get("ok"):
                p["use_take"] = str(take)
                self._preset_refs_changed(p)
        elif action == "remove":
            voice_refs.remove_take(base, p, take)
            self._preset_refs_changed(p)
        elif action == "compare":
            self._compare_voice(p)

    def _compare_voice(self, p: dict):
        """The recording the voice is cloned from, then the voice itself saying a line."""
        ref = presets_mod.active_ref(p) or {}
        f = str(ref.get("file") or "")
        if not f.startswith("rec:"):
            return
        try:
            wav = (self.bank.refs_dir() / f[4:]).read_bytes()
        except OSError:
            self._toast("That recording is missing", color=theme.DANGER)
            return
        import io

        import soundfile as sf
        info = sf.info(io.BytesIO(wav))
        self.queue.stop()
        self.player.play_bytes(wav)
        self._compare_token = token = getattr(self, "_compare_token", 0) + 1
        pid = p["id"]
        self._set_status(f"Your recording, then {p.get('name')}'s cloned voice")
        QTimer.singleShot(int(info.frames / info.samplerate * 1000) + 600,
                          lambda: token == self._compare_token and self._preset_preview(pid))

    def _take_saved(self, p: dict, take: int, e: dict):
        self._preset_refs_changed(p)
        if e.get("ok"):
            self._toast(f"Take {take} is ready ({e.get('dur', 0):g} s). The voice is cloned "
                        "from it the next time it speaks")
            self.bank.prewarm(self._preset_design(p["id"]))
        else:
            self._toast(f"Take {take} can't be used: {e.get('why')}", color=theme.WARN)

    def _toggle_recording(self, pid: str, take: int):
        from ...audio.recorder import Recorder
        rec = getattr(self, "_recorder", None)
        if rec is not None and rec.active:
            self._finish_recording()
            return
        if rec is None:
            self._recorder = rec = Recorder()
        self.queue.stop()
        if not rec.start():
            self._toast(rec.error.capitalize(), color=theme.DANGER)
            return
        self._rec_target = (pid, take)
        if not hasattr(self, "_rec_timer"):
            self._rec_timer = QTimer(self, interval=100, timeout=self._recording_tick)
        self._rec_timer.start()
        self.presets_view.set_recording(pid, take, 0.0)

    def _recording_tick(self):
        rec = getattr(self, "_recorder", None)
        if rec is None or not rec.active:
            self._rec_timer.stop()
            return
        pid, take = self._rec_target
        self.presets_view.set_recording(pid, take, rec.elapsed())
        meter = self.presets_view.meter()
        if meter is not None:
            meter.push(rec.level)
        if rec.full():
            self._finish_recording()

    def _finish_recording(self):
        from ... import voice_refs
        rec = self._recorder
        wav = rec.stop()
        self._rec_timer.stop()
        pid, take = self._rec_target
        self.presets_view.set_recording(None, None)
        p = self._find_preset(pid)
        if not p or not wav:
            return
        try:
            e = voice_refs.save_take(self.bank.refs_dir(), p, take, wav, "recording")
        except ValueError as ex:
            self._toast(f"Couldn't save the recording: {ex}", color=theme.DANGER)
            return
        self._take_saved(p, take, e)

    def _preset_sort(self, key: str):
        self.cfg.settings.preset_sort = key
        self.cfg.save()

    def _preset_used_filter(self, key: str):
        self.cfg.settings.voices_used_filter = key
        self.cfg.save()

    def _preset_duplicate(self, pid: str):
        p = self._find_preset(pid)
        if p:
            np_ = presets_mod.new_preset(base=p)
            np_["seed"] = voices.fresh_seed({x.get("seed") for x in self.cfg.settings.presets})
            self.cfg.settings.presets.append(np_)
            self.cfg.save()
            self._reload_presets()

    def _preset_add(self, gender: str, spec: dict | None = None):
        """New voice: a form (name, design, optional script), then the voice is selected.
        spec: the form's answers (tests pass them directly)."""
        if spec is None:
            from ..ai_dialogs import NewVoiceDialog
            dlg = NewVoiceDialog(self, gender)
            if not dlg.exec():
                return
            spec = dlg.spec()
        np_ = self._new_voice(spec)
        self._reload_presets()
        self.presets_view.set_filter("all")
        self.presets_view.set_used_mode("all")
        self.presets_view.md.search.clear()
        self.presets_view.md.select(np_["id"])
        it = self.presets_view.md._items.get(np_["id"])
        if it is not None:
            self.presets_view.md.list.scrollToItem(it)
        self._set_status(f"New voice: {np_['name']}. Record or upload a clip on its card, "
                         "or use it as it is")

    def _new_voice(self, spec: dict) -> dict:
        np_ = presets_mod.new_preset(spec.get("gender", "female"))
        for k in ("age", "pitch", "accent", "style", "category", "note"):
            if k in spec:
                np_[k] = spec[k]
        if np_.get("age") not in voices.ADULT_AGES:        # adults only
            np_["age"] = "young adult"
        np_["name"] = (spec.get("name") or "New voice").strip()[:60]
        np_["vibe"] = ""
        np_["best_for"] = presets_mod.CATEGORY[presets_mod.category_of(np_)]["best_for"]
        if spec.get("script"):
            np_["script"] = list(spec["script"])
        np_["seed"] = voices.fresh_seed({x.get("seed") for x in self.cfg.settings.presets})
        self.cfg.settings.presets.append(np_)
        self.cfg.save()
        return np_

    # ---- a new voice from a recording ----
    def _play_clip(self, wav: bytes):
        self.queue.stop()
        self.player.play_bytes(wav)

    def _preset_add_from_recording(self, spec: dict | None = None):
        """New voice from an audio file: the dialog (file, name, gender, description,
        language), then the voice is made from it and selected. spec: the dialog's
        answers (tests pass them directly)."""
        if spec is None:
            from ..ai_dialogs import RecordingVoiceDialog
            dlg = RecordingVoiceDialog(self, play=self._play_clip, stop=self.player.stop)
            if not dlg.exec():
                return None
            spec = dlg.spec()
        try:
            p = self._new_voice_from_recording(spec)
        except ValueError as e:
            self._toast(f"Couldn't make a voice from that recording: {e}", color=theme.WARN)
            return None
        self._reload_presets()
        self.presets_view.set_filter("all")
        self.presets_view.set_used_mode("all")
        self.presets_view.md.search.clear()
        self.presets_view.md.select(p["id"])
        it = self.presets_view.md._items.get(p["id"])
        if it is not None:
            self.presets_view.md.list.scrollToItem(it)
        card = self.presets_view.md.detail(p["id"])
        fold = getattr(card, "ref_fold", None)
        if fold is not None:
            fold.set_open(True)                   # the recording and Compare, right there
        design = self._preset_design(p["id"])
        if self.bank.enabled() and self.vs.available_nowait():
            self._awaiting_voices[voices.voice_key(design)] = p["id"]
            self._set_status(f"Making {p['name']}'s voice from your recording…")
            self.bank.prewarm(design)
        else:
            self._set_status(f"{p['name']} is saved. Its voice is made when VoiceStudio is "
                             "back")
        return p

    def _new_voice_from_recording(self, spec: dict) -> dict:
        """Save a voice cloned from spec["data"] (the audio file's bytes) in "Created Voices
        By VN". Raises ValueError (nothing is saved) when the recording can't be used."""
        import shutil
        from ... import voice_refs
        gender = spec.get("gender") if spec.get("gender") in ("female", "male") else "female"
        p = presets_mod.new_preset(gender)
        p.update(name=(spec.get("name") or "New voice").strip()[:60] or "New voice",
                 note=(spec.get("note") or "").strip(), category=presets_mod.CREATED,
                 vibe="", best_for=[], language=spec.get("language") or "Auto")
        p["seed"] = voices.fresh_seed({x.get("seed") for x in self.cfg.settings.presets})
        base = self.bank.refs_dir()
        try:
            e = voice_refs.save_take(base, p, 1, spec.get("data") or b"", "upload")
        except ValueError:
            shutil.rmtree(base / p["id"], ignore_errors=True)
            raise
        if not e.get("ok"):
            shutil.rmtree(base / p["id"], ignore_errors=True)
            raise ValueError(e.get("why") or "the recording didn't pass the checks")
        if spec.get("file"):
            e["source_file"] = str(spec["file"]).replace("\\", "/").rsplit("/", 1)[-1]
        self.cfg.settings.presets.append(p)
        self.cfg.save()
        return p

    def _own_voice_ready(self, key: str):
        """A voice made from a recording is cloned: say so, with a button to hear it."""
        pid = self._awaiting_voices.pop(key, None)
        p = self._find_preset(pid) if pid else None
        if p:
            self._toast(f"{p['name']} is ready", action=("Hear it",
                                                          lambda: self._preset_preview(pid)))

    def _preset_remove(self, pid: str, confirmed: bool = False):
        """The trash button: take the voice out of this game only (other games keep it).
        This game's characters that used it get another voice."""
        self._presets_remove([pid], confirmed)

    def _presets_remove(self, ids: list[str], confirmed: bool = False):
        if not self.game or not ids:
            return
        users = self._preset_users()
        who = [n for pid in ids for n in users.get(pid, [])]
        if len(ids) == 1:
            title = f"Remove {self.cfg.voice_name(self.game, ids[0]) or 'this voice'} from " \
                    f"{self.game}?"
        else:
            title = f"Remove {len(ids)} voices from {self.game}?"
        if not confirmed and not confirm_destructive(
                self, title,
                ("Other games keep it. " if len(ids) == 1 else "Other games keep them. ")
                + (f"{', '.join(who[:4])}{' and others' if len(who) > 4 else ''} get another "
                   "voice." if who else "No character in this game uses "
                   + ("it." if len(ids) == 1 else "them.")) + " You can restore it later "
                "(Voices → Removed).", ok="Remove"):
            return
        recast: list[str] = []
        chars = self.cfg.characters(self.game)
        before = {n: {k: copy.deepcopy(r[k]) for k in self.VOICE_FIELDS + ("preset_auto",
                                                                             "ai_cast")
                      if k in r}
                  for n, r in chars.items() if r.get("preset") in ids}      # for Undo
        for pid in ids:
            recast += self.cfg.remove_voice(self.game, pid)
        self._recast_after_removal(recast)
        self._prune_ai_voices(ids)
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_presets()
        self._reload_characters()
        n = len(ids)
        self._toast(f"Removed {n} voice{'s' if n != 1 else ''} from {self.game}"
                    + (f" · {len(recast)} character{'s' if len(recast) != 1 else ''} got "
                       "another voice" if recast else ""),
                    action=("Undo", lambda g=self.game, i=list(ids), b=before:
                            self._presets_restore(g, i, b)))

    def _recast_after_removal(self, names: list[str]):
        """Characters whose voice was removed from this game: another voice, from the AI
        when AI casting is on (in the background), else the usual pick."""
        chars = self.cfg.characters(self.game)
        game_presets = self.cfg.game_presets(self.game)
        for name in names:
            rec = chars.get(name)
            if rec is None:
                continue
            others = {k: v for k, v in chars.items() if k != name}
            pid = voices.pick_preset(rec.get("gender", "unknown"), others, game_presets,
                                     rec.get("role", ""), narrator=name == NARRATOR)
            rec["preset"] = pid
            rec["preset_auto"] = True
            rec["ai_cast"] = False
            if not pid:
                rec.update(voices.custom_design(name, rec.get("gender", "unknown"), others))
        self.cfg.save()
        if names and self.cfg.settings.ai_cast and hasattr(self, "_ai_recast_quietly"):
            self._ai_recast_quietly(names)

    def _prune_ai_voices(self, ids: list[str]):
        """An AI-made voice removed from the game it was made for, used by no other game:
        it goes for good."""
        s = self.cfg.settings
        drop = {p["id"] for p in s.presets if p["id"] in ids and p.get("ai_made")
                and p.get("made_for") == self.game and not self.cfg.voice_used_anywhere(p["id"])}
        if not drop:
            return
        s.presets = [p for p in s.presets if p["id"] not in drop]
        for info in s.games.values():
            if info.get("removed_voices"):
                info["removed_voices"] = [x for x in info["removed_voices"] if x not in drop]
        self.cfg.save()

    def _presets_restore(self, game: str, ids: list[str], before: dict | None = None):
        """Put voices back in this game (Undo also gives their characters back their
        voices)."""
        for pid in ids:
            self.cfg.restore_voice(game, pid)
        known = {p["id"] for p in self.cfg.settings.presets}
        for name, fields in (before or {}).items():
            rec = self.cfg.characters(game).get(name)
            if rec is not None and fields.get("preset") in known:
                rec.update(fields)
        if before:
            self.cfg.save()
        if game == self.game:
            self._reload_presets()
            self._reload_characters()

    def _preset_restore(self, pid: str):
        self._presets_restore(self.game, [pid])
        self._set_status(f"{self.cfg.voice_name(self.game, pid)} is back in {self.game}")

    def _preset_delete(self, pid: str, confirmed: bool = False):
        p = self._find_preset(pid)
        users = self._preset_users().get(pid, [])
        if not confirmed and not confirm_destructive(
                self, f"Delete {p.get('name', 'this voice') if p else 'this voice'}?",
                (f"{', '.join(users[:4])}{' and others' if len(users) > 4 else ''} get another "
                 "voice of the same gender." if users else
                 "No character in this game uses it.") + " This can't be undone.",
                ok="Delete voice"):
            return
        s = self.cfg.settings
        design = self._preset_design(pid) if p else None
        s.presets = [p for p in s.presets if p["id"] != pid]
        if design:
            self.bank.forget(design)                 # its clone in VoiceStudio goes too
        import shutil
        folder = self.bank.refs_dir() / pid          # and its recordings
        if pid and folder.is_dir() and folder.parent == self.bank.refs_dir():
            shutil.rmtree(folder, ignore_errors=True)
        for game, chars in s.voices.items():
            for name, rec in chars.items():
                if rec.get("preset") == pid:
                    others = {k: v for k, v in chars.items() if k != name}
                    rec["preset"] = voices.pick_preset(rec.get("gender", "unknown"), others,
                                                       s.presets)
        self.cfg.save()
        self._reload_presets()
        self._reload_characters()

    def _preset_reset(self, confirmed: bool = False):
        if not confirmed and not confirm_destructive(
                self, "Replace every voice with the built-in set?",
                "Voices you added or edited are removed, and characters using them get a "
                "built-in voice of the same gender.", ok="Reset voices"):
            return
        s = self.cfg.settings
        s.presets = presets_mod.defaults()
        ids = {p["id"] for p in s.presets}
        for chars in s.voices.values():
            for name, rec in chars.items():
                if rec.get("preset") and rec["preset"] not in ids:
                    others = {k: v for k, v in chars.items() if k != name}
                    rec["preset"] = voices.pick_preset(rec.get("gender", "unknown"), others,
                                                       s.presets)
        self.cfg.save()
        self._reload_presets()
        self._reload_characters()
        self._set_status(f"Presets restored to the {len(s.presets)} built-in voices")
