"""Cast page: search, filters, counts, AI markers, profiles and per-character AI recast;
Voices page: per-game rename / remove, Used filter, New voice. No network."""
import time

import pytest

from app import ai_cast, llm, profiles
from app.config import NARRATOR, Config
from app.ui import characters_view as cv


def _shown(win):
    md = win.chars.md
    return {md.list.item(i).data(256) for i in range(md.list.count())
            if md.list.item(i).data(256) is not None and not md.list.item(i).isHidden()}


@pytest.fixture()
def cast(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    monkeypatch.setattr(win, "_preview", lambda *a, **k: None)
    monkeypatch.setattr(win, "_preset_preview", lambda *a, **k: None)
    g = win.game
    c = win.cfg
    c.character(g, "Mira").update(gender="female", lines=40, role="tsundere")
    profiles.set_user(c.character(g, "Mira"), "personality", "Shy but sharp")
    c.character(g, "Orion").update(gender="male", lines=12, preset_auto=False)
    c.character(g, "Lea").update(gender="female", lines=0, ai_cast=True, ai_why="soft")
    c.character(g, "Ghost").update(gender="unknown", lines=3, voice_override="sapi:x")
    win._reload_presets()
    win._reload_characters()
    return win


# ---------------------------------------------------------------- pure helpers
def test_facets_and_matching():
    presets = {"f-a": {"id": "f-a"}, "u-1": {"id": "u-1"}, "u-2": {"id": "u-2", "ai_made": 1}}
    ai = {"preset": "u-2", "ai_cast": True, "gender": "female", "lines": 0}
    mine = {"preset": "f-a", "preset_auto": False, "gender": "male", "lines": 5}
    own = {"voice_override": "vs:x", "lines": 1}
    assert cv.facets("A", ai, presets)["type"] == {"ai_made"}
    assert cv.facets("A", ai, presets)["status"] == {"assigned", "ai"}
    assert cv.facets("B", mine, presets)["status"] == {"assigned", "manual"}
    assert cv.facets("B", mine, presets)["type"] == {"builtin"}
    assert cv.facets("C", own, presets)["type"] == {"custom"}
    assert cv.facets("D", {"preset": ""}, presets)["status"] == {"unassigned"}
    both = {"gender": {"female", "male"}, "heard": {"heard"}}
    assert not cv.char_matches("A", ai, both, presets)          # not heard
    assert cv.char_matches("B", mine, both, presets)
    assert cv.char_matches("A", ai, {"gender": set()}, presets)  # nothing chosen


def test_search_text_covers_voice_profile_and_roles():
    rec = {"preset": "f-a", "gender": "female", "role": "tsundere", "aliases": ["M1ra"],
           "profile": {"speaking_style": {"value": "Sarcastic", "source": "ai"}}}
    t = cv.search_text("Mira", rec, {"f-a": {"name": "Aunt Mae", "_own_name": "Sakura"}})
    for word in ("mira", "m1ra", "aunt mae", "sakura", "female", "tsundere", "sarcastic"):
        assert word in t


# ---------------------------------------------------------------- the Cast page
def test_search_by_name_voice_and_profile_partial_case_insensitive(cast):
    win = cast
    md = win.chars.md
    md.search.setText("mIr")
    assert _shown(win) == {"Mira"}
    md.search.setText("sharp")                                  # profile text
    assert _shown(win) == {"Mira"}
    voice = win.cfg.voice_name(win.game, win.cfg.characters(win.game)["Orion"]["preset"])
    md.search.setText(voice.split()[0].lower())
    assert "Orion" in _shown(win)
    md.search.setText("zzz nobody")
    assert _shown(win) == set()
    assert win.chars.no_match.isVisibleTo(win.chars)            # a helpful empty state
    assert "zzz nobody" in win.chars.lbl_no_match.text()
    win.chars.clear_filters()
    assert {"Mira", "Orion", "Lea", "Ghost"} <= _shown(win)
    assert not win.chars.no_match.isVisibleTo(win.chars)


def test_filters_combine_count_and_clear(cast):
    win = cast
    v = win.chars
    total = len(_shown(win))
    v.set_chosen("gender", "female", True)
    assert _shown(win) == {"Mira", "Lea"}
    v.set_chosen("heard", "heard", True)                        # AND across groups
    assert _shown(win) == {"Mira"}
    assert v.lbl_count.text() == f"1 of {total} shown"
    assert "Filters · 2" in v.b_filters.text()
    v.set_chosen("gender", "male", True)                        # OR within a group
    assert _shown(win) == {"Mira", "Orion"}
    v.set_filter("female")                                      # + the group chips
    assert _shown(win) == {"Mira"}
    v.clear_filters()
    assert len(_shown(win)) == total and v.filter_key == "all"
    v.set_chosen("status", "manual", True)
    assert _shown(win) == {"Orion", "Ghost"}
    v.set_chosen("status", "manual", False)
    v.set_chosen("status", "ai", True)
    assert _shown(win) == {"Lea"}
    v.clear_filters()


def test_filters_never_change_records_and_survive_a_reload(cast):
    win = cast
    import copy
    before = copy.deepcopy(win.cfg.characters(win.game))
    win.chars.set_chosen("type", "builtin", True)
    win._reload_characters()                                   # e.g. back from another page
    assert win.chars.chosen["type"] == {"builtin"}
    assert "Ghost" not in _shown(win)
    assert win.cfg.characters(win.game) == before
    opts = dict((g, o) for g, _t, o in win.chars.filter_options())
    assert ("tsundere", "Tsundere") in opts["role"]
    win.chars.clear_filters()


def test_card_marks_ai_and_hand_picked_and_shows_profile(cast):
    win = cast
    lea = win.chars.cards["Lea"]
    assert lea.lbl_source.text() == "AI cast" and "soft" in lea.lbl_ai_why.text()
    assert win.chars.cards["Orion"].lbl_source.text() == "Picked by you"
    assert win.chars.cards["Mira"].lbl_source.text() == ""
    assert "Shy but sharp" in win.chars.cards["Mira"].lbl_profile.text()


def test_picking_a_voice_by_hand_marks_it_yours(cast):
    win = cast
    pid = next(p["id"] for p in win.cfg.game_presets(win.game) if p["gender"] == "female")
    win._char_voice("Mira", f"preset:{pid}")
    rec = win.cfg.characters(win.game)["Mira"]
    assert rec["preset_auto"] is False and not rec.get("ai_cast")
    assert not ai_cast.eligible(rec)


def test_suggestion_use_and_dismiss(cast):
    win = cast
    g = win.game
    used = {r.get("preset") for r in win.cfg.characters(g).values()}
    pid = next(p["id"] for p in win.cfg.game_presets(g) if p["gender"] == "male"
               and p["id"] not in used and "narration" not in (p.get("best_for") or []))
    win.cfg.character(g, "Orion")["ai_suggest"] = {"preset": pid, "why": "deeper"}
    win._char_refresh("Orion", prewarm=False)
    card = win.chars.cards["Orion"]
    assert card.suggest_box.isVisibleTo(card) and "deeper" in card.lbl_suggest.text()
    win._ai_dismiss_suggestion("Orion")
    assert not win.cfg.characters(g)["Orion"].get("ai_suggest")
    win.cfg.character(g, "Orion")["ai_suggest"] = {"preset": pid, "why": "deeper"}
    win._ai_use_suggestion("Orion")
    rec = win.cfg.characters(g)["Orion"]
    assert rec["preset"] == pid and rec["ai_cast"] and not rec.get("ai_suggest")


def test_profile_dialog_saves_user_fields(cast, monkeypatch):
    win = cast
    from app.ui.ai_dialogs import ProfileDialog

    def fake_exec(self):
        self.edits["story_role"].setCurrentText("Rival")
        self.edits["notes"].setPlainText("Speaks fast")
        return 1
    monkeypatch.setattr(ProfileDialog, "exec", fake_exec)
    win._edit_profile("Mira")
    rec = win.cfg.characters(win.game)["Mira"]
    assert profiles.get(rec)["story_role"] == {"value": "Rival", "source": "user"}
    assert profiles.value(rec, "notes") == "Speaks fast"
    assert profiles.value(rec, "personality") == "Shy but sharp"     # untouched
    assert profiles.value(Config(win.cfg.path).character(win.game, "Mira"),
                          "story_role") == "Rival"                    # saved
    win.chars.md.search.setText("rival")
    assert _shown(win) == {"Mira"}                                    # found by it
    win.chars.clear_filters()


def _run_dialog(app, dlg, timeout=5.0):
    dlg.start()
    end = time.monotonic() + timeout
    while dlg.proposal is None and dlg.b_regen.isEnabled() is False \
            and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def test_recast_one_character_preview_then_apply(cast, app, monkeypatch):
    win = cast
    g = win.game
    win.cfg.settings.ai_cast = True
    chars = win.cfg.characters(g)
    used = {r.get("preset") for r in chars.values()}
    free = [p["id"] for p in win.cfg.game_presets(g) if p["gender"] == "female"
            and p["id"] not in used and "narration" not in (p.get("best_for") or [])]
    others = {n: dict(r) for n, r in chars.items() if n != "Mira"}
    before = dict(chars["Mira"])
    monkeypatch.setattr(llm, "chat_json", lambda p, s, u, timeout=None: {"characters": [
        {"name": "Mira", "gender": "female", "voices": [free[0]], "why": "sharp tongue"}]})
    from app.ui.ai_dialogs import RecastDialog
    seen = {}

    def fake_exec(self):
        _run_dialog(app, self)
        seen["title"] = self.lbl_new.text()
        seen["before_apply"] = dict(win.cfg.characters(g)["Mira"])
        return 1
    monkeypatch.setattr(RecastDialog, "exec", fake_exec)
    win._ai_recast_char("Mira")
    assert seen["before_apply"] == before                       # nothing until Apply
    assert seen["title"] == win.cfg.voice_name(g, free[0])
    rec = win.cfg.characters(g)["Mira"]
    assert rec["preset"] == free[0] and rec["ai_why"] == "sharp tongue"
    assert {n: dict(r) for n, r in win.cfg.characters(g).items() if n != "Mira"} == others


def test_recast_cancel_keeps_the_voice_and_errors_are_shown(cast, app, monkeypatch):
    win = cast
    win.cfg.settings.ai_cast = True
    before = dict(win.cfg.characters(win.game)["Orion"])

    def down(p, s, u, timeout=None):
        raise llm.LlmError("not_running", "Ollama isn't running")
    monkeypatch.setattr(llm, "chat_json", down)
    from app.ui.ai_dialogs import RecastDialog
    seen = {}

    def fake_exec(self):
        _run_dialog(app, self)
        seen["details"] = self.lbl_details.text()
        seen["apply"] = self.b_apply.isEnabled()
        seen["warn"] = self.lbl_warn.isVisibleTo(self)
        return 0
    monkeypatch.setattr(RecastDialog, "exec", fake_exec)
    win._ai_recast_char("Orion")
    assert "isn't running" in seen["details"] and not seen["apply"]
    assert seen["warn"]                                         # Orion's voice is his pick
    assert dict(win.cfg.characters(win.game)["Orion"]) == before


def test_hundreds_of_characters_stay_quick(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    for i in range(300):
        win.cfg.character(g, f"Npc {i:03}").update(lines=i % 7)
    win._reload_characters()
    t0 = time.perf_counter()
    win.chars.md.search.setText("npc 1")
    win.chars.set_chosen("heard", "heard", True)
    win.chars.clear_filters()
    assert time.perf_counter() - t0 < 1.0


# ---------------------------------------------------------------- the Voices page
def test_voice_rename_only_in_this_game(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    pid = win.cfg.character(g, "Mira")["preset"]
    own = next(p for p in win.cfg.settings.presets if p["id"] == pid)["name"]
    win._reload_presets()
    win._preset_changed(pid, {"name": "Aunt Mae"})
    assert win.cfg.voice_name(g, pid) == "Aunt Mae"
    assert win.cfg.voice_name("Another game", pid) == own
    card = win.presets_view._card(pid)
    assert card.ed_name.text() == "Aunt Mae" and own in card.b_own_name.text()
    assert win.chars.presets[pid]["name"] == "Aunt Mae"         # the Cast page too
    win._preset_changed(pid, {"name": None})                    # its own name again
    assert win.cfg.voice_name(g, pid) == own


def test_voice_removed_from_this_game_only_and_restored(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    pid = win.cfg.character(g, "Mira")["preset"]
    win.cfg.character("Another game", "Lea")["preset"] = pid
    win._preset_remove(pid, confirmed=True)
    assert pid not in {p["id"] for p in win.cfg.game_presets(g)}
    assert win.cfg.characters(g)["Mira"]["preset"] != pid       # got another voice
    assert win.cfg.characters("Another game")["Lea"]["preset"] == pid
    assert pid in {p["id"] for p in win.cfg.settings.presets}
    assert pid not in win.presets_view._presets
    assert win.presets_view.b_removed.text() == "Removed (1)"
    win._preset_restore(pid)
    assert pid in win.presets_view._presets
    assert not win.presets_view.b_removed.isVisibleTo(win.presets_view)


def test_used_and_not_used_filter(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    win.cfg.character(g, "Mira")
    win.cfg.character(g, "Orion").update(gender="male")
    win._reload_presets()
    pv = win.presets_view
    used = {r["preset"] for r in win.cfg.characters(g).values() if r.get("preset")}
    pv.set_used_mode("used")
    shown = {k for k in pv._presets if pv._visible(k)}
    assert shown == used
    pv.set_used_mode("unused")
    shown = {k for k in pv._presets if pv._visible(k)}
    assert shown and not shown & used
    assert pv.b_remove_unused.isVisibleTo(pv)
    pv.set_used_mode("all")


def test_new_voice_form_creates_a_valid_selected_voice(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    n = len(win.cfg.settings.presets)
    win._preset_add("female", {"name": "Bartender", "gender": "female",
                               "age": "teenager", "pitch": "low pitch",
                               "accent": "british accent", "style": "", "category": "npc",
                               "note": "dry wit", "script": ["Another round? " * 4] * 3})
    p = win.cfg.settings.presets[-1]
    assert len(win.cfg.settings.presets) == n + 1
    assert p["name"] == "Bartender" and p["age"] == "young adult"      # adults only
    assert p["id"].startswith("u-") and p["script"]
    assert win.presets_view.md.current() == p["id"]


def test_ai_settings_card(win):
    sv = win.settings_view
    assert not win.cfg.settings.ai_cast
    sv.cb_ai.setChecked(True)
    assert win.cfg.settings.ai_cast
    sv.seg_ai.changed.emit("ollama")
    assert win.cfg.settings.ai_provider == "ollama" and sv.ai_stack.currentIndex() == 1
    assert not sv.cb_ai_fallback.isEnabled()
    sv.seg_ai.changed.emit("online")
    assert sv.ai_stack.currentIndex() == 0 and sv.cb_ai_fallback.isEnabled()
    sv.ed_ai_key.setText("abc")
    sv.ed_ai_key.editingFinished.emit()
    assert win.cfg.settings.ai_online_key == "abc"
    assert win.cfg.settings.ai_ollama_model == "qwen3:4b"        # the other side kept


def test_ai_casting_runs_before_voice_prep_and_failure_still_preps(win, monkeypatch):
    """Script read: AI casting first, then voice prep, also when the AI fails."""
    from app.game_scripts.renpy_script import CharDef, Script, ScriptLine
    sc = Script()
    sc.chars["m"] = CharDef("m", "Mira")
    sc.lines = [ScriptLine("m", f"Line {i}.", "a.rpy", i) for i in range(8)]

    class M:
        script = sc
    win._matcher, win._matcher_game = M(), win.game
    win.cfg.settings.ai_cast = True
    started = []
    monkeypatch.setattr(win, "_start_voice_prep", lambda: started.append(1))
    monkeypatch.setattr(ai_cast, "run", lambda *a, **k: (_ for _ in ()).throw(
        llm.LlmError("not_running", "Ollama isn't running")))
    monkeypatch.setattr(win, "_toast", lambda *a, **k: None)
    assert win._start_ai_cast() is True
    end = time.monotonic() + 5
    while not started and time.monotonic() < end:
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        time.sleep(0.01)
    assert started and not win._ai_busy


def test_undo_of_a_removal_gives_the_characters_their_voice_back(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    pid = win.cfg.character(g, "Mira")["preset"]
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda msg, color="", action=None:
                        toasts.append(action))
    win._preset_remove(pid, confirmed=True)
    assert win.cfg.characters(g)["Mira"]["preset"] != pid
    label, undo = toasts[-1]
    assert label == "Undo"
    undo()
    assert win.cfg.characters(g)["Mira"]["preset"] == pid
    assert pid in {p["id"] for p in win.cfg.game_presets(g)}


def test_make_a_voice_from_the_profile(cast, app, monkeypatch):
    win = cast
    g = win.game
    win.cfg.settings.ai_cast = False                          # from the profile's words
    profiles.merge_ai(win.cfg.character(g, "Mira"),
                      {"speaking_style": "Energetic and sweet"}, lines=40)
    profiles.set_user(win.cfg.character(g, "Mira"), "accent", "british accent")
    other = dict(win.cfg.characters(g)["Orion"])
    from app.ui.ai_dialogs import RecastDialog
    seen = {}

    def fake_exec(self):
        _run_dialog(app, self)
        seen["title"] = self.lbl_new.text()
        seen["details"] = self.lbl_details.text()
        return 1
    monkeypatch.setattr(RecastDialog, "exec", fake_exec)
    n = len(win.cfg.settings.presets)
    win._voice_from_profile("Mira")
    assert seen["title"].startswith("A new voice") and "british" in seen["details"]
    rec = win.cfg.characters(g)["Mira"]
    p = next(x for x in win.cfg.settings.presets if x["id"] == rec["preset"])
    assert p["name"] == "Mira's voice" and p["accent"] == "british accent"
    assert p["pitch"] == "high pitch" and len(win.cfg.settings.presets) == n + 1
    assert dict(win.cfg.characters(g)["Orion"]) == other     # only Mira
    win._voice_from_profile("Mira")                         # again: the old one goes
    assert len(win.cfg.settings.presets) == n + 1


def test_make_a_voice_needs_a_profile(cast, monkeypatch):
    win = cast
    asked = []
    monkeypatch.setattr("app.ui.components.confirm", lambda *a, **k: asked.append(1) or False)
    before = dict(win.cfg.characters(win.game)["Orion"])
    win._voice_from_profile("Orion")
    assert asked and dict(win.cfg.characters(win.game)["Orion"]) == before
