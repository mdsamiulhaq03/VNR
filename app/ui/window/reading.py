"""The line pipeline: OCR reads and hook lines -> speaker, text, mood -> speech, with look-ahead and skip detection.

Part of MainWindow (app/ui/main_window.py): methods use the window's services and widgets
through self."""
from __future__ import annotations

import threading
from PySide6.QtCore import QTimer
import time
from ... import applog, emotion, latency, name_colour, perf, text_fixes, winapi
from ...game_scripts.renpy_script import Learned, script_id
from ...config import NARRATOR
from ...name_split import split_name
from ...sources import ocr_filter
from ...sources.capture import Capturer
from ...sources.ocr_source import make_ocr
from ...speech_queue import Line
from ...text_clean import clean, clean_name, looks_wrong
from ... import voice_prep
from .. import theme
from ..settings_view import QUALITY_STEPS, QUICK_STEPS
from .common import iso_lang


class _Ask:
    """An Up next line that can't be made yet because it needs the player: its speaker
    is a name the game sets while you play (ask: {"kind": "name", "tag"})."""

    def __init__(self, speaker: str, text: str, ask: dict):
        self.speaker, self.text, self.ask = speaker, text, ask


class ReadingMixin:
    def _interpret(self, lines: list, boxes: list | None = None,
                   name: str | None = None, styled: bool | None = None,
                   count: bool = False) -> tuple[str, str, list]:
        """OCR lines -> (speaker, dialogue, corrections). No name -> narrator.

        name: the read of the separate name area ('' = nobody), or None when there is
        no name area and the name is split off the top line.
        styled: the top line has another colour/size than the dialogue (a name hint)."""
        if isinstance(name, dict):              # {"name", "styled"} from OcrSource
            name, styled = name.get("name"), name.get("styled")
        s = self.cfg.settings
        rules = self.cfg.all_fixups(self.game)
        pairs = [(text_fixes.apply(clean(ln), rules, count),
                  boxes[i] if boxes and i < len(boxes) else None) for i, ln in enumerate(lines)]
        pairs = [p for p in pairs if p[0]]
        if not pairs:
            return NARRATOR, "", []
        fixed = [p[0] for p in pairs]
        bxs = [p[1] for p in pairs] if boxes and all(p[1] for p in pairs) else None
        known = [k for k in self.cfg.characters(self.game) if k != NARRATOR]
        aliases = self.cfg.alias_map(self.game)          # old names of renamed characters
        if name is not None:          # name area: all of the reading area is dialogue
            speaker = text_fixes.apply(clean(name), rules, count) if name else ""
            text = " ".join(fixed)
        else:
            speaker, text = split_name(fixed, known + list(aliases), s.name_mode, bxs, styled)
        text = clean(text)
        fixes = []
        if text and iso_lang(s.ocr_language) == "en":
            names = known + [r.get("replace", "") for r in rules] + ([speaker] if speaker else [])
            if s.ocr_autocorrect:
                text, fixes = ocr_filter.correct(text, names, self.cfg.game_words(self.game))
            else:
                text, fixes = ocr_filter.repair_ocr(text, names,
                                                    self.cfg.game_words(self.game))
        speaker = clean_name(speaker)
        if speaker and not self.cfg.is_group(self.game, speaker):   # never "Evelyn" for "Everyone"
            if speaker.lower() in aliases:
                speaker = aliases[speaker.lower()]
            else:
                speaker = text_fixes.match_speaker(speaker, known + list(aliases))
                speaker = aliases.get(speaker.lower(), speaker)
        return speaker or NARRATOR, text, fixes

    def _quick_steps(self):
        """Steps for each line's first sentence: a little fewer, so the voice starts
        sooner (None: same as the rest, when the quality is already that fast)."""
        s = self.cfg.settings
        if not s.quick_start:
            return None
        full = QUALITY_STEPS.get(s.vs_quality)
        if full is not None and full <= QUICK_STEPS:
            return None
        return QUICK_STEPS

    def _on_candidate(self, lines: list, boxes: list | None = None, info=None):
        """First read of a new line (still being confirmed): start making its voice."""
        try:
            name, text, _ = self._interpret(lines, boxes, info)
        except Exception:
            return
        name, hint = self._speaker_tag(name)
        if text:
            name, text, _m = self._script_fix(name, text)
        group = self.cfg.is_group(self.game, name)
        if group:
            name = NARRATOR              # "Everybody", "Mia & Leo": the narrator reads it
        if not text or name not in self.cfg.characters(self.game):
            return                       # never create characters from an unconfirmed read
        if self._not_read(name, text, group=group):
            return
        if self.skip.skipping and self.cfg.settings.quiet_skip:
            return                       # skipping: nothing is made ahead
        self._cand_token = getattr(self, "_cand_token", 0) + 1
        tok = self._cand_token
        # A newer read (or skipping) drops this request if it wasn't sent yet.
        self.queue.prefetch(self._make_line(name, text, hint),
                            stale=lambda: tok != self._cand_token)

    def _on_lines(self, lines: list, boxes: list | None = None, info=None):
        self._advance_token += 1             # a new line cancels any pending advance
        self._handle_reading(lines, boxes, info, auto_advance=True)

    def _handle_reading(self, lines: list, boxes: list | None, info,
                        auto_advance: bool = True) -> tuple[str, str]:
        """A confirmed read (live area or Screenshot tab): learn from it, show it, count
        it, put it in History and speak it. Returns (speaker, text)."""
        name, text, _fixes = self._interpret(lines, boxes, info, count=True)
        self._last_ocr_ms = info.get("ocr_ms") if isinstance(info, dict) else None
        self._last_ocr_score = info.get("ocr_score") if isinstance(info, dict) else None
        if not text:
            return name, ""
        name, hint = self._speaker_tag(name)
        ocr_text = text
        name, text, m = self._script_fix(name, text)
        name = self._colour_fix(name, info, m)
        self._advance_cmd = None             # (an OCR line: moved on by key, not by the hook)
        self._line_source = "script" if m else "ocr"
        self._line_fixed = bool(m) and text != ocr_text
        if m:
            self.playlog.mark_seen(self.game, m.line.id)
        self._heard_ctx = {"lid": m.line.id} if m else None
        self._learn_from(name, text, info)
        self._show_and_speak(name, text, auto_advance, hint)
        return name, text

    # ------------------------------------------------- text from the game
    def _text_source(self, game: str | None = None) -> str:
        return self.cfg.game_info(game or self.game).get("text_source", "auto")

    def _script_fix(self, name: str, text: str):
        """Swap an OCR read for the game script's exact line (and its speaker, when
        the OCR couldn't read the name). Returns (name, text, match or None)."""
        if (self._matcher is None or self._matcher_game != self.game
                or self._text_source() == "ocr"):
            return name, text, None
        m = self._matcher.match(text, None if name == NARRATOR else name)
        if m is None:
            return name, text, None
        known = self.cfg.characters(self.game)
        if m.speaker_sure and (name == NARRATOR or name not in known):
            if m.line.tag == "":
                name = NARRATOR
            elif m.speaker:
                name = m.speaker
        return name, m.text, m

    def _colour_fix(self, name: str, info, m) -> str:
        """Name colours: learn each speaker's, and use them to identify a name the OCR
        garbled (only in games whose names really have different colours)."""
        img = info.get("name_img") if isinstance(info, dict) else None
        if img is None:
            return name
        chars = self.cfg.characters(self.game)
        if name != NARRATOR and name not in chars and not (m and m.speaker_sure):
            guess = name_colour.guess(chars, name_colour.measure(img))
            if guess:
                return guess
        elif name in chars and name != NARRATOR:
            name_colour.learn(chars[name], name_colour.measure(img))
        return name

    def _on_hook_line(self, who: str, text: str, line_id: str, extra=None):
        """A line straight from the game (Ren'Py hook): exact text, and the speaker as
        shown in the game's name box. A name that can't be right (the game gave none
        usable, or it looks like program code) is read from the screen instead (OCR,
        the last fallback)."""
        if not self.ocr.running or self._auto_paused or \
                self._text_source() not in ("auto", "hook"):
            applog.log("hook", f"ignored (not reading right now): {(who or '-').strip()} | "
                               f"{applog.short(text, 60)!r}")
            return
        extra = extra if isinstance(extra, dict) else {}
        name = (who or "").strip()
        if not self._hook_line_is_ours(extra, name, text):
            return
        applog.log("hook", f"{line_id}: {name or '-'} | {applog.short(text, 70)!r}")
        if self.cfg.game_info(self.game).get("hook_name_ocr"):
            # the user's choice for this game: the name box on screen decides the speaker
            # (blank = narrator); OCR names are never learned as the script's names
            self._hook_name_by_ocr(text, line_id, extra, self.NAME_OCR_DELAY)
            return
        if extra.get("odd") or looks_wrong(name):
            if self._text_source() == "hook":          # never OCR: the narrator reads it
                self._on_hook_named("", text, line_id, extra)
            else:
                self._hook_name_by_ocr(text, line_id, extra)
            return
        self._learn_script_line(name, text, line_id)
        self._speak_hook_line(name, text, line_id, extra)

    def _on_clipboard_event(self, ev):
        """A line copied by a reader program (Textractor...): only in a game whose text
        source is "Clipboard". It has no speaker, so the narrator reads it."""
        if not self.ocr.running or self._auto_paused or self._text_source() != "clipboard":
            return
        if not self.cfg.settings.read_narrator and not getattr(self, "_clip_told", False):
            self._clip_told = True
            self._status_msg("Clipboard text has no speaker: turn on “Read the narrator” "
                             "to hear it", 10000)
        applog.log("clipboard", f"{applog.short(ev.text, 70)!r}")
        latency.changed()
        latency.mark("clipboard")
        self._advance_cmd = None             # nothing in a game to ask to move on
        self._speak_hook_line("", ev.text, ev.id, ev.as_extra())
        self._update_source_chip()

    def _hook_game(self, extra: dict) -> str | None:
        """The game a hook line came from: a known game's name, "" for a game VN Reader
        doesn't know, None when the line doesn't say (a very old hook). Every hooked
        game sends to the same port, so this decides where its speakers are filed."""
        import os
        from ...game_scripts.detect import game_root
        d, gname = (extra.get("dir") or "").strip(), (extra.get("game") or "").strip()
        ident = (extra.get("ident") or "").strip()
        if ident in ("", "|"):
            ident = ""                       # a game with neither save folder nor build name
        if not d and not gname and not ident:
            return None
        games = self.cfg.settings.games
        order = [self.game] + [g for g in games if g != self.game]
        if ident:
            # The game's own identity beats its folder and name: a new version in another
            # folder is still the same game, with its history.
            for g in order:
                if (games.get(g) or {}).get("renpy_id") == ident:
                    self._follow_game_folder(g, d)
                    return g
        found = self._hook_game_by_folder_or_name(order, d, gname)
        if found and ident:
            info = games.get(found) or {}
            if info.get("renpy_id") != ident:    # learned on first contact (migration)
                info["renpy_id"] = ident
                self.cfg.save_soon()
        return found

    def _follow_game_folder(self, game: str, folder: str):
        """A game known by its identity now runs from another folder and the old one is
        gone (the usual update: old version deleted): follow it, keeping everything."""
        import os
        info = self.cfg.settings.games.get(game) or {}
        old = info.get("path") or ""
        if not folder or not os.path.isdir(folder):
            return
        same = os.path.normcase(os.path.normpath(old)) == os.path.normcase(
            os.path.normpath(folder))
        if old and same:
            return
        if old and os.path.isdir(old):
            return                           # both exist: two copies, don't guess
        try:
            self._move_game_to_folder(game, folder)
        except Exception as e:               # never break reading over a relink
            applog.warn("games", f"{game}: couldn't follow the new folder: {e}")
            return
        applog.log("games", f"{game}: the game now runs from {folder} (found by its "
                            "identity): history, cast and settings kept")
        self._toast(f"{game} now runs from {os.path.basename(os.path.normpath(folder))}: "
                    "play time, notes and cast kept.")

    def _hook_game_by_folder_or_name(self, order: list, d: str, gname: str) -> str | None:
        import os
        from ...game_scripts.detect import game_root
        games = self.cfg.settings.games
        if d:
            want = os.path.normcase(os.path.normpath(d))
            for g in order:
                path = (games.get(g) or {}).get("path") or ""
                if not path:
                    continue
                for cand in (path, str(game_root(path))):
                    if os.path.normcase(os.path.normpath(cand)) == want:
                        return g
        if gname:
            low = gname.lower()
            for g in order:
                i = games.get(g) or {}
                if (i.get("renpy_name") or "").lower() == low or g.lower() == low:
                    return g
        return ""

    def _hook_line_is_ours(self, extra: dict, name: str, text: str) -> bool:
        """True when the line belongs to the open game. A line from another known game
        switches to that game first (its cast stays its own); one from a game VN Reader
        doesn't know is never filed under the open game."""
        g = self._hook_game(extra)
        if g is None or g == self.game:
            return True
        if g == "":
            info = self.cfg.settings.games.get(self.game) or {}
            if not info.get("path") and not info.get("renpy_name"):
                return True                    # the open game has no folder to tell by
            who = (extra.get("game") or "").strip() or "another game"
            applog.log("hook", f"ignored (from {who}, not {self.game}): {name or '-'} | "
                               f"{applog.short(text, 60)!r}")
            if getattr(self, "_hook_unknown_told", "") != who:
                self._hook_unknown_told = who
                self._status_msg(f"Lines from {who} aren't read into {self.game}: add "
                                 f"{who} in Games (choose its folder) to read it", 8000)
            return False
        applog.log("hook", f"lines from {g}: switched to {g} (was {self.game})")
        self._switch_game(g)
        if self.game != g or not self.ocr.running:
            return False
        self._set_status(f"Switched to {g}: its game is the one sending lines")
        return True

    def _learn_script_line(self, who: str, text: str, line_id: str):
        """Remember what the game showed for names and [variables] its script leaves
        open (only from the hook's exact lines, never from OCR), so lines of e.g. a
        hero whose name the player typed can be prepared ahead too."""
        if self._matcher is None or self._matcher_game != self.game:
            return
        lid = script_id(line_id)
        learned = getattr(self, "_learned", None)
        if learned is None:
            learned = self._learned = Learned()
        try:
            changed = learned.learn(self._matcher.script, lid, who, text)
        except Exception as e:                       # never let a guess break reading
            applog.warn("hook", f"couldn't learn from the line: {e}")
            return
        if changed:
            gi = self.cfg.settings.games.get(self.game)
            if gi is not None:
                gi["script_learned"] = learned.to_dict()
                self.cfg.save_soon()

    def _speak_hook_line(self, name: str, text: str, line_id: str, extra: dict):
        self._last_ocr_score = None             # the game sent it: no OCR, no confidence
        name, hint = self._speaker_tag(name)          # "X (thinking)" -> X, thought
        if extra.get("ital") and not hint:             # the whole line in {i}: a thought
            hint = "thought"
        if name and extra.get("dyn") and self.cfg.absorb_broken(self.game, name):
            self._reload_characters()                 # a broken old record became `name`
        self._advance_token += 1
        self._line_source, self._line_fixed = "hook", False
        lid = script_id(line_id)
        self._depth_tuner().arrived(text)            # was the last guess for this line right?
        self._advance_cmd = (int(extra.get("cmd") or 0), line_id)   # to move the game on
        # the speaker's sprite (hook v9+): for portraits of this character
        self._hook_spr = (name or NARRATOR, extra.get("spr"), int(extra.get("cmd") or 0),
                          time.monotonic())
        rolled = bool(extra.get("rollback"))          # the player went back to this line
        self._heard_ctx = {"lid": lid, "seen": bool(extra.get("seen")), "rollback": rolled}
        if not rolled:
            self.playlog.mark_seen(self.game, lid)
        gi = self.cfg.settings.games.get(self.game)
        if gi is not None and not gi.get("hook"):
            gi["hook"] = True                 # re-installed by itself in a new version
            self.cfg.save_soon()
        self._show_and_speak(name or NARRATOR, text, True, hint)
        if not (self.skip.skipping and self.cfg.settings.quiet_skip):
            self._prefetch_next(lid, extra)  # skipping: no guesses about the next line
            self._prep_upcoming(lid)         # ...nor about who speaks soon

    AHEAD = 3              # script lines made ahead with "prepare ahead" on (the base:
    #                        see app/prefetch_depth.py for how far it goes either way)

    def _prefetch_next(self, lid: str, extra: dict | None = None):
        """Make the script's next lines while this one plays, so they're ready when the
        player clicks. Only a guess (menus and jumps go elsewhere): the next line is made
        in the background (after the line being read), the ones after it in quiet time,
        and a new line drops whatever of the old guess wasn't sent yet."""
        whole = self.cfg.settings.prepare_ahead
        tuner = self._depth_tuner()
        depth = tuner.depth()
        if depth != getattr(self, "_last_depth", depth):
            applog.log("speech", f"look-ahead depth {depth} (guesses right "
                                 f"{'?' if tuner.rate is None else f'{tuner.rate:.0%}'})")
        self._last_depth = depth
        nxt = (extra or {}).get("next") or []
        tuner.guessed(nxt[0].get("what", "") if nxt else "")   # only the hook's own guess
        self._note_no_look_ahead(bool(nxt))
        self._ahead_at = (lid, extra)          # (Up next's questions look ahead again)
        lines = self._ahead_lines(lid, extra or {}, depth if whole else 1)
        if lines is None:
            return
        self._ahead_token += 1
        tok = self._ahead_token
        self.up_next = []                    # the Voice console's "Up next" (UI reads it)
        for i, line in enumerate(lines):
            if line is None:
                continue
            if isinstance(line, _Ask):       # a speaker the game names later: ask
                self.up_next.append({"name": line.speaker, "text": line.text,
                                     "state": "ask", "ask": line.ask})
                continue
            item = {"name": line.speaker, "text": line.text, "state": "queued",
                    "t0": time.monotonic()}                        # (Up next: "making… 1.2 s")
            same = self._similar_speaker(line.speaker)
            if same:                         # a new name close to one in the Cast
                item["ask"] = {"kind": "same", "who": same}
            self.up_next.append(item)
            on_state = (lambda st, it=item, t=tok:
                        t == self._ahead_token and it.__setitem__("state", st))
            if not whole:
                self.queue.prefetch(line, background=True, on_state=on_state,
                                    stale=lambda t=tok: t != self._ahead_token)
                continue
            self.queue.prefetch(line, whole=True, tier="bg" if i == 0 else "idle",
                                on_state=on_state,
                                stale=lambda t=tok: t != self._ahead_token)
            applog.log("speech", f"ahead +{i + 1} ({'next line' if i == 0 else 'quiet time'})"
                                 f": {line.speaker} | {applog.short(line.text, 60)!r}")

    NO_AHEAD_WARN = 20     # hook lines in a row without any next line: say so (once a game)

    def _note_no_look_ahead(self, has_next: bool):
        """A game whose hook never sends the next lines gets no voices made ahead. Menus
        and branches leave a line or two without any; a long run means the hook can't
        read this game's script (a Ren'Py change), so put it in the log."""
        if has_next:
            self._no_ahead = 0
            return
        self._no_ahead = getattr(self, "_no_ahead", 0) + 1
        warned = getattr(self, "_no_ahead_warned", set())
        self._no_ahead_warned = warned
        if self._no_ahead >= self.NO_AHEAD_WARN and self.game not in warned:
            warned.add(self.game)
            applog.warn("hook", f"{self.game}: the game hook sent no next lines for "
                                f"{self._no_ahead} lines in a row, so voices aren't made "
                                "ahead for this game")

    def _depth_tuner(self):
        t = getattr(self, "_tuner", None)
        if t is None or getattr(self, "_tuner_game", None) != self.game:
            from ...prefetch_depth import DepthTuner
            t = self._tuner = DepthTuner()
            self._tuner_game = self.game
        return t

    def _ahead_lines(self, lid: str, extra: dict, n: int) -> list | None:
        """The next n lines as Lines (None for one that can't be made yet), or None when
        there's no way to know them. The game's own list (hook v6+, read from the running
        script, so it works for games shipped compiled) comes first; else the script
        read from the game's files."""
        nxt = extra.get("next")
        if nxt and not self.cfg.game_info(self.game).get("hook_name_ocr"):
            return [self._ahead_from_hook(d.get("who", ""), d.get("what", ""))
                    for d in nxt[:n]]
        if self._matcher is None or self._matcher_game != self.game:
            return None
        out, cur = [], lid
        for _ in range(n):
            try:
                ln = self._matcher.script.next_line(cur)
            except Exception:
                break
            if ln is None:
                break
            cur = ln.id
            out.append(self._ahead_line(ln))
        return out

    def _ahead_from_hook(self, who: str, text: str):
        """The Line the game's next line (name and text as the game would show them)
        would be spoken as, or None (same rules as _ahead_line)."""
        who = (who or "").strip()
        if not text or (who and looks_wrong(who)):
            return None                      # spoken lines with such names go to OCR
        name = who or NARRATOR
        if name == NARRATOR and not self.cfg.settings.read_narrator:
            return None
        name, hint = self._speaker_tag(name)
        group = self.cfg.is_group(self.game, name)
        if group:
            name = NARRATOR                  # "Everybody": the narrator's voice
        if name not in self.cfg.characters(self.game) and not self._meet_ahead(name, None):
            return None
        if self._not_read(name, text, group=group):
            return None
        return self._make_line(name, text, hint)

    def _ahead_line(self, nxt):
        """The Line a script line would be spoken as, or None (a speaker or [variable]
        the game hasn't shown yet, narration with the narrator off, a character not met
        yet)."""
        learned = getattr(self, "_learned", None) or Learned()
        script = self._matcher.script
        name = learned.speaker(script, nxt.tag) if nxt.tag else NARRATOR
        if not name:                                       # a name the game sets later
            if nxt.tag and "tag:" + nxt.tag not in learned.unsure:
                text = learned.fill(nxt.text)              # Up next asks for the name
                return _Ask(nxt.tag, text if text is not None else nxt.text,
                            {"kind": "name", "tag": nxt.tag})
            return None
        text = learned.fill(nxt.text)                      # [variables] seen before
        if text is None:
            return None
        if name == NARRATOR and not self.cfg.settings.read_narrator:
            return None
        name, hint = self._speaker_tag(name)
        group = self.cfg.is_group(self.game, name)
        if group:
            name = NARRATOR                  # "Everybody": the narrator's voice
        if name not in self.cfg.characters(self.game) and not self._meet_ahead(name, nxt.tag):
            return None
        if self._not_read(name, text, group=group):
            return None
        return self._make_line(name, text, hint)

    # ---- Up next's questions ----
    def _similar_speaker(self, name: str) -> str:
        """A character already in the Cast whose name is close to this new speaker's
        ("Lora?" / "Lora (young)" / "Young Lora" -> "Lora"), or "". Only for names not
        met yet, never for a pair the player said are two people."""
        if not name or name == NARRATOR:
            return ""
        chars = self.cfg.characters(self.game)
        rec = chars.get(name)
        if rec is not None and not rec.get("unmet"):
            return ""
        apart = {tuple(x) for x in self.cfg.game_info(self.game).get("distinct_speakers") or []
                 if isinstance(x, (list, tuple)) and len(x) == 2}
        import difflib
        import re as _re

        def norm(n: str) -> str:
            return _re.sub(r"[^a-z0-9 ]+", "", n.lower()).strip()
        a = norm(name)
        if len(a) < 3:
            return ""
        aw = set(a.split())
        best, score = "", 0.0
        for other, orec in chars.items():
            if other in (name, NARRATOR) or orec.get("unmet") or (name, other) in apart:
                continue
            if self.cfg.is_group(self.game, other):
                continue
            b = norm(other)
            if len(b) < 3:
                continue
            r = difflib.SequenceMatcher(None, a, b).ratio()
            bw = set(b.split())
            if (aw < bw or bw < aw) and min(len(w) for w in (aw & bw) or {""}) >= 3:
                r = max(r, 0.9)                  # "Lora" / "Young Lora"
            if r > score:
                best, score = other, r
        return best if score >= 0.8 else ""

    def _up_next_answer(self, kind: str, ask: dict, who: str, yes: bool):
        """A button under an Up next line: "Name it", "It's X" or "Someone else"."""
        game = self.game
        if kind == "name":
            from PySide6.QtWidgets import QInputDialog
            tag = ask.get("tag", "")
            name, ok = QInputDialog.getText(
                self, "Name this character",
                "The game sets this name while you play (often your own character's).\n"
                "What is it?")
            name = (name or "").strip()
            if not (ok and name and tag):
                return
            learned = getattr(self, "_learned", None)
            if learned is None:
                learned = self._learned = Learned()
            learned.names[tag] = name
            gi = self.cfg.settings.games.get(game)
            if gi is not None:
                gi["script_learned"] = learned.to_dict()
                self.cfg.save_soon()
            self._set_status(f"Named: {name}. Their next lines are made ahead")
        elif kind == "same":
            other = ask.get("who", "")
            if not other:
                return
            if yes:
                self.cfg.merge_character(game, who, other)
                self._reload_characters()
                self._set_status(f"{who} is {other}: same character and voice from now on")
            else:
                gi = self.cfg.settings.games.setdefault(game, {})
                pairs = list(gi.get("distinct_speakers") or [])
                pairs.append([who, other])
                gi["distinct_speakers"] = pairs[-200:]
                self.cfg.save_soon()
                self._set_status(f"{who} is a new character (not {other})")
        at = getattr(self, "_ahead_at", None)
        if at is not None:
            self._prefetch_next(*at)              # the look-ahead with the answer

    def _meet_ahead(self, name: str, tag: str | None) -> bool:
        """A script speaker not in the Cast yet (often a side character's first line):
        with "prepare ahead" on, add them now, hidden until they speak ("unmet", like
        voice prep's main cast), so their first line is made ahead instead of after the
        click. Not when lines of theirs were already heard under another name."""
        if not (self.cfg.settings.prepare_ahead and self.bank.enabled()):
            return False
        game = self.game
        skip = getattr(self, "_ahead_skip", None)
        if skip is None or skip[0] != game:
            skip = self._ahead_skip = (game, set())
        if name in skip[1]:
            return False
        try:
            seen = set(self.playlog.game(game).get("seen") or [])
        except Exception:
            seen = set()
        if tag is not None and seen and self._matcher is not None and any(
                ln.tag == tag and ln.id in seen for ln in self._matcher.script.lines):
            skip[1].add(name)                  # the game shows them differently
            return False
        rec = self.cfg.character(game, name)
        rec["unmet"] = True                    # hidden on the Cast until their first line
        self.cfg.save_soon()
        if not rec.get("voice_override"):
            # The line can only be made once the voice exists: start the voice now; the
            # next look-ahead (they stay within AHEAD lines) then makes the line.
            self.bank.prewarm(self.cfg.design(game, name))
        applog.log("speech", f"ahead: {name} not met yet, voice made ahead")
        return True

    # ---- quiet time: voices made before they're needed ----
    def _start_voice_prep(self):
        """Make the main cast's voices (and the moods their lines use) in quiet time,
        from the game's script. Characters not met yet are added to the Cast now, so
        their voice is the one they'll speak with."""
        s = self.cfg.settings
        if not (s.prepare_ahead and self.bank.enabled() and self._matcher is not None
                and self._matcher_game == self.game and getattr(self, "_vs_ok", False)):
            return
        if self.prep.running or getattr(self, "_ai_busy", False):
            return                       # (AI casting first: it starts voice prep after)
        script, game = self._matcher.script, self.game

        def work():                      # scanning the script takes a moment: not on the UI
            try:
                found = voice_prep.plan(script, self._speaker_tag, s.read_narrator,
                                        is_group=lambda n: self.cfg.is_group(game, n))
            except Exception as e:
                applog.error("app", f"voice prep: couldn't read the cast: {e}")
                return
            try:                         # who the story calls she / he (app/pronouns.py)
                from ... import pronouns
                names = set(self.cfg.characters(game)) | {
                    script.speaker(t) for t in script.chars if script.speaker(t)}
                self._pronoun_guess = (game, pronouns.guess(
                    [(ln.text, not ln.tag) for ln in script.lines], list(names)))
            except Exception as e:       # a guess never stops voice prep
                applog.warn("app", f"voice prep: pronoun scan failed: {e}")
            try:                         # who talks with whom (app/scene_cast.py)
                from ... import scene_cast
                namer = voice_prep._namer(script, self._speaker_tag, s.read_narrator,
                                          lambda n: self.cfg.is_group(game, n))
                self._scene_pairs = (game, scene_cast.pairs(script, namer, NARRATOR))
            except Exception as e:
                applog.warn("app", f"voice prep: scene scan failed: {e}")
            try:
                self.bridge.prep_plan.emit(game, found)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="voice-plan", daemon=True).start()

    def _on_prep_plan(self, game: str, found: list):
        if game != self.game or not self.cfg.settings.prepare_ahead:
            return
        pg = getattr(self, "_pronoun_guess", ("", {}))
        if pg[0] == game and pg[1]:
            self._apply_pronoun_genders(game, pg[1])
        sp = getattr(self, "_scene_pairs", ("", None))
        if sp[0] == game and sp[1]:
            self._separate_similar_voices(game, sp[1])
        known = set(self.cfg.characters(game))
        try:
            seen = set(self.playlog.game(game).get("seen") or [])
        except Exception:
            seen = set()
        # The user's choice beats the automatic main cast (20+ script lines): a character
        # can be added ("main_cast": True) or taken out (False) on the Cast page.
        chars = self.cfg.characters(game)
        self._auto_main = (game, {p.name for p in found})
        auto = {p.name for p in found}
        for n in set(auto) | {n for n, r in chars.items() if r.get("main_auto")}:
            rec = self.cfg.character(game, n)
            if bool(rec.get("main_auto")) != (n in auto):
                rec["main_auto"] = n in auto
        chars = self.cfg.characters(game)
        found = [p for p in found if chars.get(p.name, {}).get("main_cast") is not False]
        have = {p.name for p in found}
        found += [voice_prep.Plan(n, 0) for n, r in chars.items()
                  if r.get("main_cast") is True and n not in have]
        skipped = [p.name for p in found if voice_prep.shown_as_someone_else(p, known, seen)]
        found = [p for p in found if p.name not in skipped]
        if skipped:
            applog.log("app", "voice prep: skipping names the game shows differently "
                              f"(already heard under another name): {', '.join(skipped)}")
        added = [p.name for p in found if p.name not in known]
        for p in found:
            rec = self.cfg.character(game, p.name)        # creates the main cast's records
            if p.name in added:
                rec["unmet"] = True       # hidden on the Cast until their first line
        if added:
            self.cfg.save()
            self._reload_cast()
            applog.log("app", f"voice prep: added the main cast to {game}'s Cast: "
                              f"{', '.join(added)}")
        self._prep_found = (game, found)
        self._prep_started = None
        self.prep.start(self._prep_jobs(game, found, {}), game)

    def _is_main_voice(self, voice: str) -> bool:
        """Is this clone id the voice of a main-cast character (whose saved takes are
        kept longest, see app/audio_cache.py)?"""
        game, found = getattr(self, "_prep_found", ("", []))
        if not voice or game != self.game:
            return False
        try:
            return any(self.bank.cached(self.cfg.design(game, p.name)) == voice
                       for p in found)
        except Exception:
            return False

    ADVANCE_FALLBACK_MS = 1500     # the game didn't move on after a hook request: press a key

    def _advance_by_hook(self) -> bool:
        """Auto-advance from inside the game (Ren'Py hook): True when it was asked to
        move on. The key press follows if the game is still on this line a moment later
        (an older hook, a custom screen that ignores the request)."""
        cmd = getattr(self, "_advance_cmd", None)
        if not (cmd and self.cfg.settings.advance_via_hook):
            return False
        port, lid = cmd
        if not self.hook.send_dismiss(port, lid):
            return False
        token = self._advance_token
        QTimer.singleShot(self.ADVANCE_FALLBACK_MS,
                          lambda: token == self._advance_token and self._advance(hook=False))
        return True

    PREP_EVERY = 8         # lines between looks at who speaks soon (voice prep order)

    def _prep_jobs(self, game: str, found: list, ahead: dict) -> list:
        """The voices to make as (name, design, mood) jobs, in the order voice_prep.order
        gives: who speaks soonest first, then the main cast, then the moods."""
        jobs = []
        for name, mood, _score in voice_prep.order(found, ahead):
            rec = self.cfg.characters(game).get(name)
            if rec is None or rec.get("voice_override"):
                continue                                   # their own / a Windows voice
            if mood and not self.cfg.emotion_on(game, name):
                continue                                   # Emotion off: no mood voices
            jobs.append((name, self.cfg.design(game, name), mood))
        return jobs

    def _prep_upcoming(self, lid: str):
        """While reading: every few lines, look at who speaks in the next 40 script lines
        and make their voices first (a side character about to speak for the first time,
        the moods the next lines use). Only restarts the run when something new is
        missing, so it never churns."""
        s = self.cfg.settings
        if not (s.prepare_ahead and self._matcher is not None
                and self._matcher_game == self.game and getattr(self, "_vs_ok", False)
                and self.bank.enabled()):
            return
        self._prep_n = getattr(self, "_prep_n", 0) + 1
        if self._prep_n % self.PREP_EVERY:
            return
        game, found = getattr(self, "_prep_found", ("", []))
        if game != self.game or getattr(self, "_ai_busy", False):
            return
        try:
            ahead = voice_prep.upcoming(
                self._matcher.script, lid, self._speaker_tag, s.read_narrator,
                is_group=lambda n: self.cfg.is_group(game, n))
        except Exception as e:                          # a guess never breaks reading
            applog.warn("app", f"voice prep: couldn't look ahead: {e}")
            return
        chars = self.cfg.characters(game)
        for name, u in ahead.items():
            if name not in chars:                       # someone new about to speak
                self._meet_ahead(name, u.tag)
        jobs = self._prep_jobs(game, found, ahead)
        todo = tuple((j[0], j[2]) for j in jobs if not self.prep._done(j))
        if not todo or (self.prep.running and todo == self._prep_started):
            return
        self._prep_started = todo
        applog.log("app", f"voice prep: speaking soon -> "
                          f"{', '.join(n for n, _ in todo[:4])}{'…' if len(todo) > 4 else ''}")
        self.prep.start(jobs, game)

    def _apply_pronoun_genders(self, game: str, guesses: dict) -> list[str]:
        """Characters whose gender was only guessed from their name (never set by hand)
        take the gender the story gives them. Their voice follows only when it isn't made
        yet (or already fits): a made clone is never swapped behind the player's back."""
        from ... import presets as presets_mod
        from ... import voices
        chars = self.cfg.characters(game)
        done: list[str] = []
        for name, g in guesses.items():
            rec = chars.get(name)
            if (rec is None or name == NARRATOR or rec.get("gender_auto") is False
                    or rec.get("voice_override") or rec.get("gender") == g):
                continue
            changes: dict = {"gender": g}                  # still "guessed": gender_auto stays
            cur = presets_mod.by_id(self.cfg.settings.presets).get(rec.get("preset") or "")
            if (cur.get("gender") if cur else rec.get("gender")) != g:
                if rec.get("preset_auto") is False or self.bank.cached(
                        self.cfg.design(game, name)):
                    applog.log("app", f"pronouns: {name} reads as {g} but their voice is "
                                      "chosen or made: left as it is")
                    continue
                others = {k: v for k, v in chars.items() if k != name}
                pid = voices.pick_preset(g, others, self.cfg.game_presets(game),
                                         rec.get("role", ""))
                changes["preset"] = pid
                if not pid:
                    changes.update(voices.custom_design(name, g, others))
            self.cfg.update_character(game, name, **changes)
            done.append(name)
            applog.log("app", f"pronouns: {name} is {g} (the story says so)")
        if done:
            self._reload_cast()
        return done

    def _separate_similar_voices(self, game: str, together) -> list[str]:
        """Characters who share scenes but sound alike: the one with fewer lines gets a
        different automatic voice, if theirs is still the automatic pick and not made."""
        from ... import presets as presets_mod
        from ... import scene_cast, voices
        chars = self.cfg.characters(game)
        by_id = presets_mod.by_id(self.cfg.settings.presets)

        def voice_of(n):
            return by_id.get((chars.get(n) or {}).get("preset") or "")

        moved: list[str] = []
        for a, b in scene_cast.conflicts(together, voice_of):
            # the less important of the two moves (fewer lines; the later name on a tie)
            la, lb = (int(chars[n].get("lines", 0) or 0) for n in (a, b))
            mover, stay = (a, b) if (la, a) < (lb, b) else (b, a)
            rec = chars.get(mover) or {}
            if (rec.get("preset_auto") is False or rec.get("voice_override")
                    or self.bank.cached(self.cfg.design(game, mover))):
                continue                                    # chosen by hand, or already made
            g = rec.get("gender", "unknown")
            # voices that sound like the scene-mate's count as taken, so none is picked
            blocked = {f"~{p['id']}": {"preset": p["id"]} for p in self.cfg.settings.presets
                       if scene_cast.alike(p, voice_of(stay) or {})}
            others = {k: v for k, v in chars.items() if k != mover} | blocked
            pid = voices.pick_preset(g, others, self.cfg.game_presets(game),
                                     rec.get("role", ""))
            if not pid or pid == rec.get("preset"):
                continue
            self.cfg.update_character(game, mover, preset=pid)
            moved.append(mover)
            applog.log("app", f"voices: {mover} sounded like {stay} and they share scenes: "
                              f"now {by_id[pid]['name']}")
        if moved:
            self._reload_cast()
        return moved

    def _in_main_cast(self, name: str) -> bool:
        """In the main cast: added by the user, or (unless taken out) 20+ script lines."""
        from ... import voices as voices_mod
        rec = self.cfg.characters(self.game).get(name) or {}
        if voices_mod.in_main_cast(rec):
            return True
        if rec.get("main_cast") is False:
            return False
        game, auto = getattr(self, "_auto_main", ("", set()))
        return game == self.game and name in auto

    # ---- new character popup ----
    def _new_popup_wanted(self, name: str) -> bool:
        if name == NARRATOR or not getattr(self.cfg.settings, "new_character_popup", True):
            return False
        # Already looking at the Cast page: no need for a card over the game.
        return not (self.isActiveWindow() and self.tabs.currentWidget() is self.chars)

    def _announce_new(self, name: str, skipping: bool = False):
        if not self._new_popup_wanted(name):
            return
        if skipping:
            held = getattr(self, "_new_held", None)
            if held is None:
                held = self._new_held = []
            if name not in held:
                held.append(name)
            return
        self._new_popup().add(name)

    def _announce_new_many(self, names: list[str]):
        names = [n for n in names if n in self.cfg.characters(self.game)
                 and self._new_popup_wanted(n)]
        if names:
            self._new_popup().add_many(names)

    def _new_popup(self):
        pop = getattr(self, "_new_char_popup", None)
        if pop is None:
            from ..new_character_popup import NewCharacterPopup
            pop = self._new_char_popup = NewCharacterPopup(
                {"move": lambda n, g: self._move_character(n, g, preview=False),
                 "voice": self._popup_voice,
                 "main": self._toggle_main_cast, "review": self._review_new,
                 "play": self._preview},
                self._popup_info, self._game_rect_logical)
        return pop

    def _popup_info(self, name: str) -> dict:
        from ..characters_view import portrait_file
        rec = self.cfg.characters(self.game).get(name) or {}    # (a look-up: adds no one)
        return {"rec": rec, "voice": self._voice_label(name), "portrait": portrait_file(rec)}

    def _popup_voice(self, name: str):
        self.show()
        self.raise_()
        self.activateWindow()
        self._pick_voice(name)

    def _review_new(self, names: list[str]):
        """Open Cast on the new characters (Unassigned when one has no gender)."""
        self.show()
        self.raise_()
        self.activateWindow()
        self.tabs.setCurrentWidget(self.chars)
        chars = self.cfg.characters(self.game)
        unknown = any(chars.get(n, {}).get("gender", "unknown") not in ("male", "female")
                      for n in names)
        self.chars.set_filter("unassigned" if unknown else "all")
        for n in names:
            if n in self.chars.cards and (not unknown or chars.get(n, {}).get(
                    "gender", "unknown") not in ("male", "female")):
                self.chars.select(n)
                break

    def _game_rect_logical(self):
        """The game window's client area in Qt (logical) coordinates, or None."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        try:
            hwnd = self._resolve_hwnd()
            r = winapi.client_rect_screen(hwnd) if hwnd else None
        except Exception:
            r = None
        if not r or r[2] <= 0:
            return None
        scr = QGuiApplication.primaryScreen()
        for s in QGuiApplication.screens():         # the screen the game is on
            g, dpr = s.geometry(), s.devicePixelRatio()
            px = QRect(g.left(), g.top(), int(g.width() * dpr), int(g.height() * dpr))
            if px.contains(r[0] + r[2] // 2, r[1] + r[3] // 2):
                scr = s
                break
        dpr = scr.devicePixelRatio() or 1.0
        g = scr.geometry()
        return QRect(int(g.left() + (r[0] - g.left()) / dpr),
                     int(g.top() + (r[1] - g.top()) / dpr),
                     int(r[2] / dpr), int(r[3] / dpr))

    def _toggle_main_cast(self, name: str):
        """Into / out of the Main characters group (by hand only; see _set_main)."""
        rec = self.cfg.characters(self.game).get(name) or {}
        self._set_main(name, rec.get("main_cast") is not True)

    def _prepare_ahead_changed(self, on: bool):
        self._ahead_token += 1                             # drop queued guesses
        if on:
            self._start_voice_prep()
        else:
            self.prep.stop()

    def _speaker_tag(self, name: str) -> tuple[str, str]:
        """A speaker name with a mood tag ("Zalton (thinking)", "Mika [whispering]") is
        the base character, said in that mood. Names the user already has as a character
        or alias stay as they are. Returns (speaker, mood hint)."""
        if not name or name == NARRATOR:
            return name, ""
        if self.cfg.is_group(self.game, name):   # "Everyone (shouting)": a group, no match
            return emotion.split_speaker_tag(name)
        chars = self.cfg.characters(self.game)
        aliases = self.cfg.alias_map(self.game)          # old names of renamed characters
        if name in chars:
            return name, ""
        if name.lower() in aliases:
            return aliases[name.lower()], ""
        base, hint = emotion.split_speaker_tag(name)
        if base == name:
            return name, ""
        fx = emotion.tag_effect(name)                    # "(on the phone)" -> phone sound
        if fx:
            hint = f"{hint}+{fx}"
        if base.lower() in aliases:
            base = aliases[base.lower()]
        elif base not in chars:
            known = [k for k in chars if k != NARRATOR]
            base = text_fixes.match_speaker(base, known + list(aliases))
            base = aliases.get(base.lower(), base)
        return base, hint

    NAME_OCR_DELAY = 0.12  # s: the hook can be quicker than the name box is drawn

    def _hook_name_by_ocr(self, text: str, line_id: str, extra: dict, delay: float = 0.0):
        """Read the speaker's name from the name area on screen (background thread)."""
        spec, opts = self.ocr.spec, self.ocr.opts
        if not spec.name:
            if not getattr(self, "_name_area_hint", False):
                self._name_area_hint = True
                self._status_msg("The game didn't give this speaker's name: set a name area "
                                 "(F6) so VN Reader can read it from the screen", 8000)
            self._speak_hook_line("", text, line_id, extra)
            return

        def job():
            name = ""
            if delay > 0:
                time.sleep(delay)
            try:
                cap = Capturer()
                try:
                    _img, name_img = cap.grab_pair(spec)
                finally:
                    cap.close()
                if name_img is not None:
                    name = make_ocr(opts).read_name(name_img, opts) or ""
            except Exception:
                name = ""
            try:
                self.bridge.hook_named.emit(name, text, line_id, extra)
            except RuntimeError:                      # the window closed meanwhile
                pass
        threading.Thread(target=job, name="hook-name", daemon=True).start()

    def _on_hook_named(self, name: str, text: str, line_id: str, extra):
        name = (name or "").strip()
        if looks_wrong(name):
            name = ""
        if name:
            known = [k for k in self.cfg.characters(self.game) if k != NARRATOR]
            aliases = self.cfg.alias_map(self.game)
            name = text_fixes.match_speaker(name, known + list(aliases)) or name
        self._speak_hook_line(name, text, line_id, extra if isinstance(extra, dict) else {})

    def _on_hook_live(self, live: bool):
        self._hook_live = live
        self._sync_ocr_pause()
        if self.ocr.running and self._text_source() == "auto":
            self._status_msg("Reading straight from the game (game hook)" if live else
                             "The game hook stopped: reading the screen (OCR) again", 5000)
        elif self.ocr.running and self._text_source() == "hook" and not live:
            self._status_msg("Waiting for the game hook (Game hook only: the screen is "
                             "never read)", 5000)

    def _sync_ocr_pause(self):
        """OCR rests while the game isn't in front, while the game hook delivers, and
        always with "Game hook only" (the screen is never read then)."""
        src = self._text_source()
        self.ocr.paused = self._auto_paused or src in ("hook", "clipboard") or (
            getattr(self, "_hook_live", False) and src == "auto")
        self._update_source_chip()

    def _update_source_chip(self):
        if hasattr(self, "_sync_hook_layout"):
            self._sync_hook_layout()
        if hasattr(self, "_update_start_steps"):
            self._update_start_steps()
        if not hasattr(self, "st_src"):
            return
        src = self._text_source()
        live = getattr(self, "_hook_live", False)
        if src == "clipboard":
            clip = getattr(self, "clipboard", None)
            on = bool(clip and clip.live)
            self.st_src.set("Text: clipboard" + (" (live)" if on else " (waiting)"),
                            theme.OK if on else theme.WARN)
            pill = ("● Clipboard" if on else "Clipboard: waiting for text",
                    "ok" if on else "warn",
                    "Lines come from text a reader program (e.g. Textractor) copies")
        elif src == "hook":
            self.st_src.set("Text: game hook" + (" (live)" if live else " (waiting)"),
                            theme.OK if live else theme.WARN)
            pill = ("● Game hook" if live else "Game hook: waiting for the game",
                    "ok" if live else "warn",
                    "Lines come straight from the game" if live else
                    "The hook is installed: start or restart the game")
        elif live and src == "auto":
            self.st_src.set("Text: game (live)", theme.OK)
            pill = ("● Game hook", "ok", "Lines come straight from the game")
        elif self._matcher is not None and self._matcher_game == self.game and src != "ocr":
            self.st_src.set("Text: script + OCR", theme.TEXT_2)
            pill = ("Screen + script", "", "The screen is read (OCR); the game's script "
                                           "fixes OCR mistakes and names")
        else:
            self.st_src.set("Text: OCR", theme.TEXT_3)
            pill = ("Screen (OCR)", "", "The dialogue is read from the screen")
        p = getattr(self, "src_pill", None)
        if p is not None:
            text, tone, tip = pill
            if p.text() != text or p.property("tone") != tone:
                p.setText(text)
                p.setProperty("tone", tone)
                p.style().unpolish(p)
                p.style().polish(p)
            p.setToolTip(tip)

    def _learn_from(self, name: str, text: str, info):
        """Word memory (made-up words seen in 3 lines are protected) and the dialogue
        text colour (after 5 agreeing lines, used to clean up busy backgrounds)."""
        s = self.cfg.settings
        if iso_lang(s.ocr_language) == "en":
            known = [k for k in self.cfg.characters(self.game)] + [name]
            new = self.cfg.learn_words(self.game, ocr_filter.unknown_words(text, known))
            if new and hasattr(self, "fixups"):
                self.fixups.reload()
        colour = info.get("colour") if isinstance(info, dict) else None
        if colour and self.cfg.record_text_colour(self.game, colour):
            self._apply_ocr_options()
            if s.ocr_mode == "learn":
                self._set_status("Learned this game's text colour: busy backgrounds are "
                                 "now filtered out")

    def _show_and_speak(self, name: str, text: str, auto_advance: bool = True,
                        mood_hint: str = ""):
        t0 = time.perf_counter()
        latency.mark("speaker")                       # who is speaking is settled now
        # Several people at once ("Everybody", "Mia & Leo"): shown and logged under that
        # name, but voiced and counted as the narrator; never a character of their own.
        shown = name
        group = self.cfg.is_group(self.game, name)
        if group:
            name = NARRATOR
        self._line_source_was = self._line_source
        self._mood_demo.clear()                       # a game line ends a mood demo
        self.history.stop_playing()                   # ...and History's Play all
        self._cur_speaker = name                      # the portrait hotkey's character
        prev = self.cfg.characters(self.game).get(name)
        new = prev is None or bool(prev.get("unmet"))   # (made ahead: first line now)
        rec = self.cfg.character(self.game, name)
        design = self.cfg.design(self.game, name)
        self._advance_ok = auto_advance      # screenshots never move the game on
        skip = self._not_read(name, text, rec, group=group)
        ctx, self._heard_ctx = getattr(self, "_heard_ctx", None) or {}, None
        rolled = bool(ctx.get("rollback"))   # a replay: not a new line, whatever was heard
        heard_how = "" if rolled or not auto_advance else             self._heard_policy_for(shown, text, ctx)
        if heard_how == "skip":
            skip = True                      # heard before: moves on without speaking
        speed_mult = self.HEARD_FAST if heard_how == "fast" else 1.0
        gap = self._line_gap_ms()
        # Lines from the game go through skip detection (screenshots never skip).
        verdict = self._skip_verdict((name, text, mood_hint)) if auto_advance else "speak"
        uid = 0
        spoken = verdict == "speak" and not skip
        if spoken:
            # first: the voice must not wait for the UI (a group: its name in the transcript)
            self._speak_ctx = (ctx.get("lid", ""), speed_mult)    # read by _speak
            if group:
                self._speak(name, text, mood_hint, shown=shown)
            else:
                self._speak(name, text, mood_hint)
            uid = getattr(self, "_speaking_uid", 0)
        how = "spoken" if spoken else ("skipped" if verdict != "speak" else
                                       ("heard before" if heard_how == "skip"
                                        else "not read (rule)"))
        skipping = self.skip.skipping
        if not rolled and auto_advance:      # where the player has got to (game menu: "Where I stopped")
            self._note_resume(shown, text, ctx.get("lid", ""))
        if not rolled:                       # counters, play time and streaks: new lines only
            self.cfg.count_line(self.game, name)
            if self.clock is not None and auto_advance:
                self.clock.line(text, self._line_source, new, self._line_fixed)
        self._line_source, self._line_fixed = "ocr", False
        if skipping and not new:
            self._skip_seen.add(name)        # its Cast card is updated once skipping ends
        else:
            self.chars.ensure(name, rec, design)
        if new:
            self._seed_script_colours(name)
            self.bank.prewarm(design)
            self._refresh_recent()
            self._announce_new(name, skipping)
        if skipping:
            self._ui_soon()                  # cast and stats: once a second while skipping
        else:
            self._reload_cast()
            self._update_stats()
        self.preview.set_name_on_top(shown != NARRATOR)
        self._show_line(name, text, rec, design, mood_hint, label=shown if group else "")
        if auto_advance and not skipping:
            self._auto_face_soon(name)       # no portrait yet, or one the sprite can beat
        mood = ""
        if self.cfg.settings.expressive and not skipping and                 self.cfg.emotion_on(self.game, name):
            mood = emotion.parse(text, strength=self.cfg.settings.emotion_strength,
                                 hint=mood_hint).mood
        col = "" if name == NARRATOR else theme.char_colour(rec)
        if not rolled:                       # History keeps each line once
            self._log_line(shown, text, mood, theme.role_of(col) or col, skipping)
        if skip and not skipping:
            self._schedule_advance()         # not spoken: still move on
        if not skipping and auto_advance and not rolled:
            n = int(self.cfg.settings.games.get(self.game, {}).get("lines", 0))
            if n % 25 == 0:                  # milestones are round numbers: check now
                self._check_milestones()
        if not uid:
            self._perf_uid = getattr(self, "_perf_uid", 0) - 1
        fields = {"how": how, "ui": (time.perf_counter() - t0) * 1000,
                  "queue": self.vs.queued, "prefetch": self.queue.prefetching,
                  "dropped": self.queue.dropped,
                  "emotion": self.cfg.emotion_on(self.game, name), "moods": emotion.runs}
        if gap is not None:
            fields["gap"] = gap
        ocr_ms = getattr(self, "_last_ocr_ms", None)
        if ocr_ms is not None and self._line_source_was == "ocr":
            fields["ocr"] = ocr_ms
        perf.line(uid or self._perf_uid, **fields)

    def _note_resume(self, who: str, text: str, lid: str):
        """The last line read in this game: written with the other per-line counters
        (saved within a second or two, never a disk write per line)."""
        info = self.cfg.game_info(self.game)
        info["resume"] = {"who": who if who != NARRATOR else "", "text": text[:400],
                          "id": lid, "at": time.time()}
        self.cfg.save_soon()

    HEARD_FAST = 1.4       # speed multiplier for a line the player has heard before

    def _heard_policy_for(self, speaker: str, text: str, ctx: dict) -> str:
        """What to do with this line under the game's "heard before" setting: "skip",
        "fast", or "" (read it normally). A line counts as heard when the game says the
        player has seen it, or when VN Reader once started reading it aloud (its script
        id, or the hash of speaker and text)."""
        policy = self.cfg.game_info(self.game).get("heard_policy", "read")
        if policy not in ("skip", "fast"):
            return ""
        keys = (ctx.get("lid", ""), self.playlog.line_key(self.game, speaker, text))
        if ctx.get("seen") or self.playlog.is_heard(self.game, *keys):
            return policy
        return ""

    def _not_read(self, name: str, text: str, rec: dict | None = None,
                  group: bool = False) -> bool:
        """Skip rules: the narrator off, a muted character, a line too short. A group's
        line (group=True, read in the narrator's voice) is dialogue: the narrator switch
        doesn't silence it."""
        s = self.cfg.settings
        if name == NARRATOR and not s.read_narrator and not group:
            return True
        rec = rec if rec is not None else self.cfg.characters(self.game).get(name) or {}
        if rec.get("muted"):
            return True
        n = int(s.skip_short or 0)
        return bool(n and len(text.strip()) < n)

    def _line_gap_ms(self):
        now = time.perf_counter()
        last, self._last_arrival = self._last_arrival, now
        return None if last is None else (now - last) * 1000

    def _skip_verdict(self, held) -> str:
        """"speak" or "hold" for a line from the game (see SkipGate)."""
        s = self.cfg.settings
        self.skip.threshold_ms = max(100, int(s.skip_threshold_ms or 700))
        v = self.skip.arrive(held)
        if v == "enter":
            # Skipping: stop the voice, drop requests not sent yet and every guess
            # made ahead. Nothing new is made until a line stays on screen.
            self.queue.stop()
            self._ahead_token += 1
            self._set_skipping(True)
            perf.note(f"skipping started (lines < {self.skip.threshold_ms} ms apart)")
        if v == "speak":
            return "speak"
        self._skip_timer.start(int(self.skip.due() * 1000) + 15)
        return "hold" if s.quiet_skip else "speak"

    def _skip_settle(self):
        held = self.skip.settle()
        if held is None:
            if self.skip.skipping:
                self._skip_timer.start(int(self.skip.due() * 1000) + 15)
            return
        self._set_skipping(False)
        perf.note(f"skipping ended: {self.skip.skipped + 1} line(s) not spoken")
        self._ui_refresh()
        self._flush_rows()
        held_new, self._new_held = getattr(self, "_new_held", []), []
        if held_new:                             # met while skipping: one card for all
            self._announce_new_many(held_new)
        if not self.cfg.settings.quiet_skip or not self.ocr.running:
            return                               # it was spoken already / stopped
        name, text, hint = held
        if self._not_read(name, text):
            self._schedule_advance()
            return
        self._speak(name, text, hint)
        perf.line(self._speaking_uid, how="spoken", queue=self.vs.queued,
                  prefetch=self.queue.prefetching, dropped=self.queue.dropped,
                  emotion=self.cfg.emotion_on(self.game, name), moods=emotion.runs)

    def _set_skipping(self, on: bool):
        if hasattr(self, "skip_pill"):
            self.skip_pill.setVisible(on)
        if hasattr(self, "_update_chat_head"):
            self._update_chat_head()
        if on:
            self._status_msg("Skipping… (lines are logged, not read aloud)", 1500)

    def _stop_skip(self):
        self.skip.reset()
        self._skip_timer.stop()
        self._set_skipping(False)
        self._ui_refresh()
        self._flush_rows()

    @staticmethod
    def _mood_key(name: str, text: str) -> str:
        import hashlib
        return hashlib.sha1(f"{name}\n{text}".encode("utf-8")).hexdigest()[:16]

    def _mood_fix(self, name: str, text: str) -> str | None:
        """The mood the player chose for this exact line ("Wrong mood…"), or None."""
        fixes = self.cfg.settings.games.get(self.game, {}).get("mood_fixes")
        exact = fixes.get(self._mood_key(name, text)) if fixes else None
        if exact is not None:
            return exact
        learned = self._corrections().mood_rules(name)     # habits learned from corrections
        if learned:
            detected = emotion.parse(text).mood
            if detected in learned:
                return learned[detected]
        return None

    # ---- learning from the player's corrections (app/corrections.py) ----
    def _corrections(self):
        from ...corrections import Corrections
        return Corrections(self.cfg.game_info(self.game))

    def _learn_speaker(self, old: str, new: str) -> str:
        """The player moved a line from old to new. Returns a message when that was the
        correction that made a rule (the name is now an alias of the character)."""
        rule = self._corrections().record_speaker(old, new)
        if rule is None:
            return ""
        rec = self.cfg.characters(self.game).get(new)
        if rec is not None:
            aliases = rec.setdefault("aliases", [])
            if old.lower() not in (a.lower() for a in aliases):
                aliases.append(old)
        self.cfg.save()
        applog.log("app", f"learned from corrections: {self._corrections().describe(rule)}")
        self._after_learned()
        return f"Learned: {self._corrections().describe(rule)} from now on"

    def _learn_mood(self, speaker: str, text: str, chosen: str) -> str:
        detected = emotion.parse(text).mood
        rule = self._corrections().record_mood(speaker, detected, chosen)
        if rule is None:
            return ""
        self.cfg.save()
        applog.log("app", f"learned from corrections: {self._corrections().describe(rule)}")
        self._after_learned()
        return f"Learned: {self._corrections().describe(rule)} from now on"

    def _unlearn(self, rule_id: str):
        """Undo a learned rule (Fix-ups > Learned from your corrections, or the toast)."""
        rule = self._corrections().remove(rule_id)
        if rule is None:
            return
        if rule["kind"] == "speaker":
            rec = self.cfg.characters(self.game).get(rule["b"])
            if rec and rec.get("aliases"):
                rec["aliases"] = [a for a in rec["aliases"] if a.lower() != rule["a"].lower()]
        self.cfg.save()
        self._after_learned()

    def _after_learned(self):
        if hasattr(self, "fixups"):
            self.fixups.reload_learned()
        if hasattr(self, "_reload_cast"):
            self._reload_cast()

    def _make_line(self, name: str, text: str, mood_hint: str = "") -> Line:
        if self.cfg.is_group(self.game, name):    # History replay of "Everybody": narrator
            name = NARRATOR
        fix = self._mood_fix(name, text)
        if fix is not None:                       # the player's choice wins
            mood_hint = "!" + fix + "+" + emotion.split_hint(mood_hint)[1]
        rec = self.cfg.character(self.game, name)
        if self.cfg.settings.read_names and name != NARRATOR:
            text = f"{name}. {text}"
        mood, effect = emotion.split_hint(mood_hint)
        self._line_uid = getattr(self, "_line_uid", 0) + 1
        inner = bool(self.cfg.game_info(self.game).get("inner_effect", True))
        return Line(self.game, name, text, dict(rec), iso_lang(self.cfg.settings.ocr_language),
                    self.cfg.design(self.game, name), mood,
                    effect or rec.get("effect", ""), self._line_uid, inner=inner)

    def _speak(self, name: str, text: str, mood_hint: str = "", shown: str = ""):
        lid, speed_mult = getattr(self, "_speak_ctx", None) or ("", 1.0)
        self._speak_ctx = None
        if hasattr(self, "transcript"):
            self.transcript.set_playing(shown or name, text)   # the line being spoken is highlighted
        line = self._make_line(name, text, mood_hint)
        # marked heard by the queue once its audio actually starts playing
        line.heard = tuple(k for k in (lid, self.playlog.line_key(
            self.game, shown or name, text)) if k)
        line.speed_mult = speed_mult
        self._speaking_uid = line.uid             # the now-playing card follows this line
        latency.speak(line.text)
        self.queue.say(line)
