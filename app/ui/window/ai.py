"""AI casting in the window: whole-game casting when a script is read, recasting one
character, profiles and suggestions.

Part of MainWindow (app/ui/main_window.py). Every request runs on a thread; results come
back through Qt signals and are written to the settings on the UI thread only. Nothing
runs unless Settings → AI casting is on (a profile can always be edited by hand)."""
from __future__ import annotations

import threading
import time

from ... import ai_cast, applog, llm, profiles
from ... import presets as presets_mod
from ...config import NARRATOR
from .. import theme


class AiMixin:
    _ai_busy = False
    _ai_gen = 0
    _ai_progress = (0, 0)                       # done, total (while a run is going)

    # ------------------------------------------------------------ whole game
    def _start_ai_cast(self, force: bool = False) -> bool:
        """Cast the open game's characters from its script (cached answers when the
        script didn't change). True when it started: voice prep follows when it's done."""
        s = self.cfg.settings
        if not s.ai_cast or self._matcher is None or self._matcher_game != self.game:
            return False
        if self._ai_busy and not force:
            return True
        self._ai_busy = True
        self._ai_gen += 1
        gen, game, script = self._ai_gen, self.game, self._matcher.script
        self._ai_t0 = time.monotonic()
        self._ai_progress = (0, 0)
        self._set_status("AI casting: reading the cast…")
        self._show_ai_progress(0, 0, "")

        def progress(done, total, label):
            try:
                self.bridge.ai_cast_progress.emit(gen, done, total, label or "")
            except RuntimeError:
                pass

        def work():
            payload: dict = {"gen": gen}
            try:
                results, lines, label = ai_cast.run(self.cfg, game, script, self._speaker_tag,
                                                    force=force, on_progress=progress)
                payload.update(results=results, lines=lines, label=label)
            except llm.LlmError as e:
                payload["error"] = f"{e}"
                payload["kind"] = e.kind
            except Exception as e:                     # never take voice prep down with it
                applog.error("app", f"AI casting failed: {e}")
                payload["error"] = str(e)
            try:
                self.bridge.ai_cast_done.emit(game, payload)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="ai-cast", daemon=True).start()
        return True

    def _on_ai_cast_done(self, game: str, payload: dict):
        if payload.get("quiet") is not None:            # a recast after a removal
            self._on_ai_quiet(game, payload)
            return
        if payload.get("gen") != self._ai_gen:
            return
        self._ai_busy = False
        self._ai_progress = (0, 0)
        self._show_ai_progress(0, 0, "", running=False)
        if game != self.game:
            return
        if payload.get("error"):
            self._toast(f"AI casting didn't work: {payload['error']}. Voices were picked "
                        "the usual way.", color=theme.WARN)
        elif payload.get("results"):
            out = ai_cast.apply(self.cfg, game, payload["results"], payload["lines"])
            if out["new_voices"]:
                self._reload_presets()
            self._reload_characters()
            n, k = len(out["cast"]), len(out["suggested"])
            msg = (f"AI cast {n} character{'s' if n != 1 else ''}" if n else
                   "AI casting: no new characters to cast")
            if out["new_voices"]:
                msg += f" · {len(out['new_voices'])} new voice" + \
                       ("s" if len(out["new_voices"]) != 1 else "")
            if k:
                msg += f" · {k} suggestion{'s' if k != 1 else ''} on the Cast page"
            src = "" if payload.get("label") in ("", "cache") else f" ({payload['label']})"
            self._set_status(msg + src)
        self._start_voice_prep()

    def _on_ai_cast_progress(self, gen: int, done: int, total: int, label: str):
        """A batch answered (UI thread): the count, and about how long is left."""
        if gen != self._ai_gen or not self._ai_busy:
            return
        self._ai_progress = (done, total)
        self._show_ai_progress(done, total, label)

    def _show_ai_progress(self, done: int, total: int, label: str, running: bool = True):
        chars = getattr(self, "chars", None)
        if chars is not None and hasattr(chars, "set_ai_progress"):
            chars.set_ai_progress(done, total, running)
        console = getattr(self, "console", None)
        if not running or not total:
            if console is not None and hasattr(console, "set_ai_note"):
                console.set_ai_note("AI casting · reading the cast…" if running else "")
            return
        text = f"AI casting: {done} of {total} characters"
        if label:
            text += f" · {label}"
        left = self._ai_time_left(done, total)
        if left:
            text += f" · {left}"
        self._set_status(text)
        if console is not None and hasattr(console, "set_ai_note"):
            console.set_ai_note(text.replace("AI casting: ", "AI casting · "))

    def _ai_time_left(self, done: int, total: int) -> str:
        """"about 3 min left", from the average time per character so far."""
        t0 = getattr(self, "_ai_t0", None)
        if t0 is None or done <= 0 or done >= total:
            return ""
        secs = (time.monotonic() - t0) / done * (total - done)
        if secs < 60:
            return "under a minute left"
        return f"about {round(secs / 60)} min left"

    def _ai_recast_game(self):
        """Cast page / Settings → "Re-cast this game with AI": ask again (no cache)."""
        if self._ai_busy:                          # one run at a time (it's slow on the GPU)
            done, total = self._ai_progress
            self._toast("AI casting is already running" +
                        (f" ({done} of {total})" if total else ""))
            return
        if not self.cfg.settings.ai_cast:
            self._toast("Turn on “Choose voices with AI” first", color=theme.WARN)
            return
        if self._matcher is None or self._matcher_game != self.game:
            self._toast("AI casting reads the game's script: open a Ren'Py game whose "
                        "script VN Reader can read. You can still recast one character on "
                        "the Cast page.", color=theme.WARN)
            return
        self._start_ai_cast(force=True)
        self._toast(f"Asking the AI about {self.game}'s cast…")

    def _ai_recast_quietly(self, names: list[str]):
        """Characters whose voice was removed from this game: the AI picks again (in the
        background); until it answers they keep the voice they just got."""
        game = self.game
        infos = [self._char_info(n) for n in names]

        def work():
            try:
                chars = {n: dict(r) for n, r in self.cfg.characters(game).items()}
                taken = {r.get("preset") for n, r in chars.items()
                         if n not in names and r.get("preset")}
                results, _ = ai_cast.ask_cast(self.cfg.settings, infos,
                                              self.cfg.game_presets(game), chars,
                                              self.cfg.voice_names(game), taken)
            except Exception as e:
                applog.log("app", f"AI casting: recast after removal failed: {e}")
                return
            try:
                self.bridge.ai_cast_done.emit(game, {"gen": -1, "quiet": names,
                                                     "results": results,
                                                     "lines": {i.name: i.lines for i in infos}})
            except RuntimeError:
                pass
        threading.Thread(target=work, name="ai-recast", daemon=True).start()

    def _on_ai_quiet(self, game: str, payload: dict):
        if game != self.game:
            return
        names = payload.get("quiet") or []
        chars = self.cfg.characters(game)
        plan = ai_cast.resolve(payload.get("results") or {}, payload.get("lines") or {},
                               self.cfg.game_presets(game), chars, names)
        for name, a in plan.items():
            if chars.get(name, {}).get("preset_auto") is False:
                continue
            ai_cast.assign(self.cfg, game, name, a)
        self.cfg.save()
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_presets()
        self._reload_characters()

    # ------------------------------------------------------------ one character
    def _session_lines(self, name: str) -> list[str]:
        from ..dashboard import _SPEAKER
        out: list[str] = []
        for view in (getattr(self, "history", None), getattr(self, "transcript", None)):
            lst = getattr(view, "list", view)
            if lst is None or not hasattr(lst, "count"):
                continue
            for i in range(lst.count()):
                d = lst.item(i).data(_SPEAKER)
                if d and tuple(d)[0] == name and tuple(d)[1].strip():
                    out.append(tuple(d)[1].strip())
            if out:
                break
        return list(dict.fromkeys(out))

    def _char_info(self, name: str) -> "ai_cast.CharInfo":
        """What the AI reads about one character: their script lines when the script is
        known, else the lines heard this session."""
        if self._matcher is not None and self._matcher_game == self.game:
            try:
                got = ai_cast.collect(self._matcher.script, self._speaker_tag,
                                      self.cfg.settings.read_narrator, min_lines=1,
                                      only={name},
                                      is_group=lambda n: self.cfg.is_group(self.game, n))
                if got:
                    return got[0]
            except Exception as e:
                applog.log("app", f"AI casting: couldn't read {name}'s lines: {e}")
        lines = [ai_cast._clean(t) for t in self._session_lines(name)]
        rec = self.cfg.characters(self.game).get(name) or {}
        return ai_cast.CharInfo(name, max(len(lines), int(rec.get("lines", 0) or 0)), lines)

    def _describe_proposal(self, proposal: dict) -> tuple[str, str]:
        if proposal.get("preset"):
            pid = proposal["preset"]
            p = presets_mod.by_id(self.cfg.settings.presets).get(pid) or {}
            design = ", ".join(x for x in (p.get("gender"), p.get("age"), p.get("pitch"),
                                           (p.get("accent") or "").replace(" accent", ""))
                               if x)
            note = p.get("note") or ""
            return self.cfg.voice_name(self.game, pid), design + (f"\n{note}" if note else "")
        nv = proposal.get("new_voice") or {}
        design = ", ".join(x for x in (nv.get("gender"), nv.get("age"), nv.get("pitch"),
                                       (nv.get("accent") or "").replace(" accent", ""),
                                       nv.get("style")) if x)
        take = (nv.get("script") or [""])[0]
        reads = " ".join(take.split()[:16]) + ("…" if len(take.split()) > 16 else "")
        return ("A new voice, made for this character",
                design + (f"\n{nv['note']}" if nv.get("note") else "")
                + (f"\nIts reference reads: “{reads}”" if reads else ""))

    def _ai_recast_char(self, name: str):
        """Cast page → Recast with AI: a proposal for this character only; nothing
        changes until Apply."""
        from ..ai_dialogs import RecastDialog
        if not self.cfg.settings.ai_cast:
            self._toast("Turn on “Choose voices with AI” in Settings → AI casting first",
                        color=theme.WARN)
            return
        rec = self.cfg.character(self.game, name)
        manual = bool(rec.get("voice_override")) or rec.get("preset_auto") is False
        current = self._voice_label(name) if hasattr(self, "_voice_label") else ""
        dlg = RecastDialog(self, name, current or "—", manual, self._describe_proposal)
        game = self.game
        info = self._char_info(name)

        def ask(exclude: list):
            card = self.chars.cards.built(name)
            if card is not None:
                card.set_ai_busy(True)

            def work():
                try:
                    prop, err = ai_cast.recast_one(self.cfg, game, info, exclude), ""
                except llm.LlmError as e:
                    prop, err = None, str(e)
                except Exception as e:
                    prop, err = None, f"something went wrong ({e})"
                try:
                    dlg._done.emit(prop, err)
                except RuntimeError:
                    pass
            threading.Thread(target=work, name="ai-recast-one", daemon=True).start()

        def hear(prop: dict):
            if prop.get("preset"):
                self._preset_preview(prop["preset"], self._sample_for(name, prop["preset"]))

        dlg.ask.connect(ask)
        dlg.preview.connect(hear)
        dlg.start()
        accepted = dlg.exec()
        card = self.chars.cards.built(name)
        if card is not None:
            card.set_ai_busy(False)
        if not accepted or not dlg.proposal or game != self.game:
            return
        had = len(self.cfg.settings.presets)
        ai_cast.apply_one(self.cfg, game, name, dlg.proposal)
        self.bank.prune(self.cfg.used_voice_keys())
        if len(self.cfg.settings.presets) != had:
            self._reload_presets()
        self._char_refresh(name)
        self._refresh_char_search(name)
        self.presets_view.set_used(self._preset_users())
        title, _ = self._describe_proposal(dlg.proposal)
        shown = "The narrator" if name == NARRATOR else name
        self._set_status(f"{shown} is now voiced by "
                         f"{self.cfg.voice_name(game, self.cfg.character(game, name)['preset'])}")
        self._preview(name)

    def _voice_from_profile(self, name: str):
        """Profile → "Make a voice from this profile": a new voice designed from the
        profile (by the AI when AI casting is on, else from the profile's words), reading
        the character's own lines. Shown first; Apply makes it theirs."""
        from ..ai_dialogs import RecastDialog
        from ..components import confirm
        game = self.game
        rec = self.cfg.character(game, name)
        if not profiles.get(rec):
            if confirm(self, "No profile yet", "Fill in who this character is first "
                       "(personality, speaking style, accent…), then the voice is made "
                       "from it.", "Edit profile", icon="user"):
                self._edit_profile(name)
            return
        manual = bool(rec.get("voice_override")) or rec.get("preset_auto") is False
        current = self._voice_label(name) if hasattr(self, "_voice_label") else ""
        use_ai = bool(self.cfg.settings.ai_cast)
        shown = "the narrator" if name == NARRATOR else name
        dlg = RecastDialog(
            self, name, current or "—", manual, self._describe_proposal,
            title=f"A voice from {shown}'s profile",
            body=("The AI designs a voice from the profile" if use_ai else
                  "A voice designed from the profile's words")
            + ": your accent and pitch exactly, the rest from the personality and speaking "
              "style. Its reference reads this character's own lines. Nothing changes "
              "until you apply it.",
            heading="New voice")
        info = self._char_info(name)

        def ask(_exclude: list):
            def work():
                err = ""
                try:
                    prop = ai_cast.voice_from_profile(self.cfg, game, info, use_ai)
                except llm.LlmError as e:            # the AI is out: the profile's words
                    prop = ai_cast.voice_from_profile(self.cfg, game, info, False)
                    prop["why"] = f"made from the profile's words (the AI didn't answer: {e})"
                except Exception as e:
                    prop, err = None, f"something went wrong ({e})"
                try:
                    dlg._done.emit(prop, err)
                except RuntimeError:
                    pass
            threading.Thread(target=work, name="ai-voice-design", daemon=True).start()

        dlg.ask.connect(ask)
        dlg.start()
        if not dlg.exec() or not dlg.proposal or game != self.game:
            return
        old = rec.get("preset") or ""
        ai_cast.apply_one(self.cfg, game, name, dlg.proposal)
        rec = self.cfg.character(game, name)
        rec["profile_voice"] = True
        self._drop_unused_ai_voice(old, game)
        self.cfg.save()
        self.bank.prune(self.cfg.used_voice_keys())
        self._reload_presets()
        self._char_refresh(name)
        self._refresh_char_search(name)
        self._set_status(f"New voice for {shown}: {self.cfg.voice_name(game, rec['preset'])}")
        self._preview(name)

    def _drop_unused_ai_voice(self, pid: str, game: str):
        """A voice the AI made for this game that nobody uses any more goes."""
        s = self.cfg.settings
        p = next((x for x in s.presets if x["id"] == pid), None)
        if p and p.get("ai_made") and p.get("made_for") == game and \
                not self.cfg.voice_used_anywhere(pid):
            s.presets = [x for x in s.presets if x["id"] != pid]

    def _ai_use_suggestion(self, name: str):
        rec = self.cfg.character(self.game, name)
        sug = rec.get("ai_suggest") or {}
        pid = sug.get("preset")
        if not pid or pid not in {p["id"] for p in self.cfg.game_presets(self.game)}:
            self.cfg.update_character(self.game, name, ai_suggest=None)
            self._char_refresh(name, prewarm=False)
            return
        ai_cast.apply_one(self.cfg, self.game, name,
                          {"preset": pid, "why": sug.get("why", ""), "gender": "",
                           "role": "", "profile": {}})
        self.bank.prune(self.cfg.used_voice_keys())
        self._char_refresh(name)
        self._refresh_char_search(name)
        self._preview(name)

    def _ai_dismiss_suggestion(self, name: str):
        self.cfg.update_character(self.game, name, ai_suggest=None)
        self._char_refresh(name, prewarm=False)

    # ------------------------------------------------------------ profiles
    def _edit_profile(self, name: str):
        from ..ai_dialogs import ProfileDialog
        game = self.game
        rec = self.cfg.character(game, name)
        dlg = ProfileDialog(self, name, rec, self.cfg.settings.ai_cast)
        info_box: dict = {}

        def regen():
            info = info_box.get("info") or self._char_info(name)
            info_box["info"] = info

            def work():
                try:
                    prof, err = ai_cast.ask_profile(self.cfg, game, info), ""
                except llm.LlmError as e:
                    prof, err = None, str(e)
                except Exception as e:
                    prof, err = None, f"something went wrong ({e})"
                try:
                    self.bridge.ai_profile.emit(dlg, prof, err, info.lines)
                except RuntimeError:
                    pass
            threading.Thread(target=work, name="ai-profile", daemon=True).start()

        dlg.regenerate.connect(regen)
        if dlg.exec() and game == self.game:
            rec = self.cfg.character(game, name)
            for k, v in dlg.changes().items():
                profiles.set_user(rec, k, v)
            self.cfg.save()
            self._char_refresh(name, prewarm=False)
            self._refresh_char_search(name)

    def _on_ai_profile(self, dlg, prof, err: str, lines: int):
        """A regenerated profile arrived (UI thread): AI fields replaced, yours kept."""
        if err or prof is None:
            dlg._done.emit(None, err or "no answer")
            return
        ai_cast.apply_profile(self.cfg, self.game, dlg.name, prof, lines)
        rec = self.cfg.character(self.game, dlg.name)
        self._char_refresh(dlg.name, prewarm=False)
        self._refresh_char_search(dlg.name)
        dlg._done.emit(rec, "")

    def _refresh_char_search(self, name: str):
        if hasattr(self.chars, "refresh_search"):
            self.chars.refresh_search(name)
