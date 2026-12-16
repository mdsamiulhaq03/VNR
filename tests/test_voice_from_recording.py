"""A new voice from a recording: the 20 s limit, the cleanest part of a long file, the
"Created Voices By VN" group, the dialog, the window flow, rename, delete and Compare."""
import io
import json
import time

import numpy as np
import soundfile as sf

from app import presets, voice_refs, voices
from app.config import Config
from app.voice_bank import VoiceBank
from tests.test_voice_library import _speech


def _mp3(seconds: float) -> bytes:
    x, sr = sf.read(io.BytesIO(_speech(seconds)), dtype="float32")
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="MP3")
    return buf.getvalue()


# ---- the recording -----------------------------------------------------------------
def test_clips_up_to_twenty_seconds_are_used_whole():
    for secs in (15.0, 19.6):
        d = voice_refs.prepare_detail(_speech(secs))
        assert d["ok"], d["why"]
        assert d["total"] - d["dur"] < 1.3                   # only the silence was trimmed
    assert voice_refs.MAX_S == 20.0


def test_a_long_recording_keeps_its_cleanest_twenty_seconds():
    sr = 24000
    clean, _ = sf.read(io.BytesIO(_speech(24.0)), dtype="float32")
    noise = np.random.default_rng(3).normal(0, 0.2, sr * 20).astype(np.float32)
    x = np.concatenate([noise, clean])                       # 20 s of hiss, then speech
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV", subtype="PCM_16")
    d = voice_refs.prepare_detail(buf.getvalue())
    assert d["dur"] <= 20.0 and d["total"] > 40
    assert d["start"] >= 15.0                                # the speech, not the hiss
    a, b = voice_refs.best_window(x, sr, 20.0)
    assert (b - a) == 20 * sr and a >= 15 * sr


def test_mp3_and_wav_both_work_and_short_or_unreadable_files_say_why():
    assert voice_refs.prepare_detail(_mp3(8.0))["ok"]
    assert voice_refs.prepare_detail(_speech(8.0))["ok"]
    short = voice_refs.prepare_detail(_speech(2.0))
    assert not short["ok"] and "too short" in short["why"]
    try:
        voice_refs.prepare_detail(b"not audio at all")
        raise AssertionError("should not decode")
    except ValueError as e:
        assert "couldn't read" in str(e)


# ---- the group -----------------------------------------------------------------------
def test_the_created_group_holds_both_genders_and_comes_first():
    assert presets.CATEGORIES[0]["key"] == presets.CREATED
    assert presets.CATEGORY[presets.CREATED]["title"] == "Created Voices By VN"
    for g in ("female", "male"):
        assert presets.fit_category(presets.CREATED, g) == presets.CREATED
        assert presets.default_category(g) != presets.CREATED
    assert presets.category_for_role("heroine", "female") != presets.CREATED


def test_ai_casting_never_offers_the_created_group():
    from app import ai_cast
    import inspect
    src = inspect.getsource(ai_cast)
    assert src.count("presets_mod.CREATED") >= 2


def _created(gender: str, pid: str) -> dict:
    p = presets.new_preset(gender)
    p.update(id=pid, name=pid, category=presets.CREATED, best_for=[])
    return p


def test_automatic_casting_uses_created_voices_of_the_same_gender_only():
    ps = [_created("female", "u-her")]
    assert voices.pick_preset("female", {}, ps) == "u-her"
    assert voices.pick_preset("male", {}, ps) == ""
    built = presets.defaults()
    lead = [p for p in built if p["category"] == "lead-f"]
    pick = voices.pick_preset("female", {}, lead + ps)
    assert pick == lead[0]["id"]                              # leading ladies still first


# ---- the dialog ----------------------------------------------------------------------
def _qt():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _wait(cond, secs=10):
    from PySide6.QtWidgets import QApplication
    end = time.time() + secs
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_create_stays_off_until_clip_name_and_gender():
    app = _qt()
    from app.ui.ai_dialogs import RecordingVoiceDialog
    played = []
    dlg = RecordingVoiceDialog(None, play=played.append, stop=lambda: None)
    assert not dlg.b_create.isEnabled() and not dlg.b_play.isEnabled()
    dlg.load("aunt.mp3", _mp3(8.0))
    assert _wait(lambda: dlg.result is not None)
    assert dlg.result["ok"] and not dlg.b_create.isEnabled()          # no name / gender
    dlg.ed_name.setText("Aunt Mei")
    assert not dlg.b_create.isEnabled()
    dlg.gbtn["female"].click()
    assert dlg.b_create.isEnabled()
    dlg.toggle_play()
    assert played and played[0] == dlg.result["wav"]
    dlg.load("clip.m4a", b"whatever")                                 # can't be read
    assert not dlg.b_create.isEnabled() and "MP3 or WAV" in dlg.lbl_check.text()
    dlg.load("tiny.wav", _speech(2.0))
    assert _wait(lambda: dlg.result is not None)
    assert not dlg.b_create.isEnabled() and "at least 4 seconds" in dlg.lbl_check.text()
    dlg.clear()
    assert dlg.path == "" and not dlg.b_remove.isEnabled()
    spec = dlg.spec()
    assert spec["name"] == "Aunt Mei" and spec["gender"] == "female"
    assert spec["language"] == "Auto"
    dlg.deleteLater()
    assert app


# ---- the window ----------------------------------------------------------------------
def test_a_recorded_voice_is_saved_in_its_group_and_survives_a_restart(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    p = win._preset_add_from_recording({"name": "Aunt Mei", "gender": "female",
                                        "note": "calm, older sister", "language": "Auto",
                                        "data": _mp3(8.0), "file": "C:/x/aunt.mp3"})
    assert p and p["id"].startswith("u-") and p["category"] == presets.CREATED
    take = win.bank.refs_dir() / p["takes"]["1"]["file"]
    assert take.exists() and p["use_take"] == "1"
    again = Config(win.cfg.path)
    q = next(x for x in again.settings.presets if x["id"] == p["id"])
    assert q["name"] == "Aunt Mei" and q["category"] == presets.CREATED
    design = voices.effective({"preset": p["id"]}, presets.by_id(again.settings.presets))
    assert design["ref"]["file"].startswith("rec:") and design["ref"]["language"] == "Auto"
    assert presets.sample_line(p) == presets.STANDARD_LINE
    win._preset_delete(p["id"], confirmed=True)
    assert not take.parent.exists()


def test_an_unusable_recording_saves_nothing(win, monkeypatch):
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda msg, *a, **k: toasts.append(msg))
    n = len(win.cfg.settings.presets)
    assert win._preset_add_from_recording({"name": "X", "gender": "male",
                                           "data": _speech(2.0)}) is None
    assert len(win.cfg.settings.presets) == n and "too short" in toasts[-1]


def test_renaming_your_own_voice_renames_it_in_every_game(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    p = win._preset_add_from_recording({"name": "Aunt Mei", "gender": "female",
                                        "data": _speech(8.0)})
    win.cfg.game_info("Other game")["voice_names"] = {p["id"]: "Old name"}
    win._preset_changed(p["id"], {"name": "Mei"})
    assert p["name"] == "Mei"
    assert "voice_names" not in win.cfg.game_info("Other game")
    win._preset_delete(p["id"], confirmed=True)


def test_delete_also_removes_the_clone(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    forgot = []
    monkeypatch.setattr(win.bank, "forget", lambda d: forgot.append(voices.voice_key(d)))
    p = win._preset_add_from_recording({"name": "Gone", "gender": "female",
                                        "data": _speech(8.0)})
    key = voices.voice_key(win._preset_design(p["id"]))
    win._preset_delete(p["id"], confirmed=True)
    assert forgot == [key] and not any(x["id"] == p["id"] for x in win.cfg.settings.presets)


def test_compare_plays_the_recording_then_the_voice(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    p = win._preset_add_from_recording({"name": "Cmp", "gender": "female",
                                        "data": _speech(5.0)})
    played, said = [], []
    monkeypatch.setattr(win.player, "play_bytes", lambda b: played.append(b))
    monkeypatch.setattr(win, "_preset_preview", lambda pid, text="": said.append(pid))
    win._preset_ref_action(p["id"], "compare", 0)
    assert played and not said
    assert _wait(lambda: said == [p["id"]], 12)
    win._preset_delete(p["id"], confirmed=True)


def test_language_reaches_voicestudio(tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.settings.save_vs_profiles = True

    class VS:
        def __init__(self):
            self.langs = []

        def available(self):
            return True

        def create_clone_profile(self, name, wav, ref_text, language="English"):
            self.langs.append(language)
            return "id1"
    vs = VS()
    bank = VoiceBank(cfg, vs)
    p = _created("female", "u-jp")
    p["language"] = "Japanese"
    voice_refs.save_take(bank.refs_dir(), p, 1, _speech(8.0), "upload")
    cfg.settings.presets.append(p)
    design = voices.effective({"preset": p["id"]}, presets.by_id(cfg.settings.presets))
    assert bank.get_profile(design) == "id1" and vs.langs == ["Japanese"]
    json.dumps(cfg.settings.presets[-1])                    # stays plain data


# ---- the Merge into menu ---------------------------------------------------------------
def test_merge_into_is_alphabetical_ignoring_case_and_accents():
    app = _qt()
    from PySide6.QtWidgets import QWidget
    from app.ui.dashboard import character_menu
    names = ["Tòmas", "wynne", "Bael", "Áine", "Orion", "aife", "Mòr", "Cyril"]
    host = QWidget()
    m = character_menu(host, "Cymhen", names, on_merge=lambda a, b: None)
    sub = next(a.menu() for a in m.actions() if a.text() == "Merge into")
    assert [a.text() for a in sub.actions()] == ["aife", "Áine", "Bael", "Cyril", "Mòr",
                                                 "Orion", "Tòmas", "wynne"]
    assert app
