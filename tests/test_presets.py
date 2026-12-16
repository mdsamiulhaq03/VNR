import json
import tempfile
import threading
import time
from pathlib import Path

from app import presets, voices
from app.config import NARRATOR, Config
from app.speech_queue import Line, SpeechQueue
from app.tts.base import TTSEngine
from app.voice_bank import VIBE_SCRIPTS


def test_default_set_is_47_voices_in_6_tier_groups():
    ps = presets.defaults()
    assert len(ps) == 47
    assert sum(p["gender"] == "female" for p in ps) == 35
    assert sum(p["gender"] == "male" for p in ps) == 12
    assert len({p["id"] for p in ps}) == 47 and len({p["seed"] for p in ps}) == 47
    by_cat: dict = {}
    for p in ps:
        assert p["age"] in ("young adult", "middle-aged", "elderly")   # adults only
        assert p["vibe"] in VIBE_SCRIPTS and p["vibe"] in presets.VIBE_SAMPLES
        assert voices.instruct(voices.effective({"preset": p["id"]}, presets.by_id(ps)))
        assert p["best_for"] and p["category"] in presets.CATEGORY
        assert p["note"] and p["texture"] and 0.85 <= p["speed"] <= 1.15
        assert p["tier"] == presets.CATEGORY[p["category"]]["tier"]
        assert p["effort"] == presets.TIERS[p["tier"]]
        by_cat.setdefault(p["category"], []).append(p)
    assert set(by_cat) == {c["key"] for c in presets.CATEGORIES} - {presets.CREATED}
    assert presets.distinct_problems(ps) == []         # no two can sound the same
    for cat, items in by_cat.items():
        g = presets.CATEGORY[cat]["gender"]
        assert all(p["gender"] == g for p in items), cat
    for g in ("female", "male"):                       # every design is its own
        designs = [(p["age"], p["pitch"], p["accent"], p["style"]) for p in ps
                   if p["gender"] == g]
        assert len(set(designs)) == len(designs), g
    assert {k: len(v) for k, v in by_cat.items()} == {
        "lead-f": 10, "support-f": 15, "extra-f": 10, "lead-m": 2, "support-m": 5,
        "extra-m": 5}
    assert not any(p.get("style") == "whisper" for p in ps)   # no built-in whisper voice
    main = [p for p in ps if p["tier"] == "main"]
    assert all(p["age"] != "elderly" for p in main)


def test_instruct_uses_only_omnivoice_vocabulary():
    """OmniVoice refuses any instruct word outside its list (voice_design.py)."""
    allowed = {"male", "female", "young adult", "middle-aged", "elderly", "very low pitch",
               "low pitch", "moderate pitch", "high pitch", "very high pitch", "whisper"}
    allowed |= {f"{a} accent" for a in presets.ACCENTS}
    for p in presets.defaults():
        items = [x.strip() for x in voices.instruct(p).split(",")]
        assert set(items) <= allowed, (p["id"], items)
        assert items[0] == p["gender"]
        assert p["gen"] == {"num_step": 32, "guidance_scale": 2.0}


def test_every_voice_has_a_full_identity():
    for p in presets.defaults():
        d = p["identity"]
        assert all(d.get(k) for k in presets.IDENTITY_KEYS), p["id"]
        if p["tier"] == "main":                        # how they move between scenes
            assert set(d["scenes"]) == {"relaxed", "embarrassed", "teased", "flirting",
                                        "vulnerable", "arguing", "intimate"}
            assert all(d["scenes"].values())
        assert presets.identity_summary(p).startswith("Sound: ")
    assert len({p["identity"]["signature"] for p in presets.defaults()}) == 47


def test_new_characters_get_leading_voices_first_then_custom():
    ps = presets.defaults()
    by = presets.by_id(ps)
    chars: dict = {}
    n_female = sum(p["gender"] == "female" and not voices.is_narrator_voice(p) for p in ps)
    for i in range(n_female + 1):
        chars[f"g{i}"] = voices.complete_character(f"g{i}", {"gender": "female"}, chars, ps)
    used = [c["preset"] for c in chars.values()]
    tiers = [by[u]["tier"] for u in used[:n_female]]
    assert tiers == sorted(tiers, key=["main", "side", "background"].index)
    assert tiers[:10] == ["main"] * 10                     # the first ten: leading ladies
    assert len(set(used[:n_female])) == n_female and all(used[:n_female])
    assert used[n_female] == ""                            # all taken: custom voice
    last = chars[f"g{n_female}"]
    assert last["gender"] == "female" and last["seed"] and last["vibe"] in VIBE_SCRIPTS
    m = voices.complete_character("Kenji", {}, chars, ps)
    assert by[m["preset"]]["gender"] == "male" and m["preset"] == "m-daniel"


def test_role_and_narrator_choose_the_group():
    ps = presets.defaults()
    by = presets.by_id(ps)
    pid = voices.pick_preset("female", {}, ps, role="tomboy")
    assert by[pid]["category"] == "support-f"
    pid = voices.pick_preset("female", {}, ps, role="shopkeeper")
    assert by[pid]["category"] == "extra-f"
    pid = voices.pick_preset("male", {}, ps, role="best friend")    # a role of both genders
    assert by[pid]["category"] == "support-m"
    pid = voices.pick_preset("female", {}, ps, role="best friend")
    assert by[pid]["category"] == "support-f"
    rec = voices.complete_character("Aida", {"gender": "female", "role": "heroine"}, {}, ps)
    assert by[rec["preset"]]["category"] == "lead-f" and rec["role"] == "heroine"
    n = voices.complete_character(NARRATOR, {}, {}, ps)
    assert n["preset"] == "f-bg-narrator"
    assert voices.pick_preset("unknown", {"N": {"preset": "f-bg-narrator"}}, ps,
                              narrator=True) == "m-bg-narrator"
    assert presets.fit_category("lead-f", "male") == "lead-m"
    assert presets.fit_category("seductive", "female") == "lead-f"    # a v4 group key
    assert presets.fit_category("", "male") == "support-m"


def test_accent_precedence():
    ps = presets.by_id(presets.defaults())
    rec = {"preset": "f-eleanor"}                          # british voice
    assert voices.effective(rec, ps)["accent"] == "british accent"
    assert voices.effective(rec, ps, "australian accent")["accent"] == "australian accent"
    rec["accent"] = "indian accent"                        # character accent beats preset
    assert voices.effective(rec, ps)["accent"] == "indian accent"
    assert voices.effective(rec, ps, "korean accent")["accent"] == "korean accent"


def test_vibe_is_part_of_the_voice():
    ps = presets.by_id(presets.defaults())
    mine = presets.new_preset("female", ps["f-roxy"])         # a designed copy (no take)
    ps[mine["id"]] = mine
    d = voices.effective({"preset": mine["id"]}, ps)
    assert d["vibe"] == "f-roxy" and voices.voice_key(d).endswith("|f-roxy")
    assert d["script"] == presets.design_reference(presets.REF_SCRIPTS["f-roxy"][0])
    custom = {"preset": "", "gender": "male", "age": "young adult", "seed": 5}
    assert voices.voice_key(voices.effective(custom, ps)).count("|") == 1   # old key format


def test_voice_key_changes_with_design():
    ps = presets.by_id(presets.defaults())
    a = voices.effective({"preset": "m-daniel"}, ps)
    b = voices.effective({"preset": "m-daniel"}, ps, "british accent")
    assert voices.voice_key(a) != voices.voice_key(b)
    assert voices.voice_key(a) == voices.voice_key(dict(a))


def test_v3_records_get_presets():
    p = Path(tempfile.mkdtemp()) / "settings.json"
    p.write_text(json.dumps({"voices": {"g": {
        "Sayori": {"gender": "female", "gender_auto": False, "age": "young adult",
                   "pitch": "high pitch", "accent": "american accent", "seed": 5,
                   "vs_profile_id": "x", "voice_override": ""}}}}))
    cfg = Config(p)
    rec = cfg.character("g", "Sayori")
    assert rec["preset"].startswith("f-") and rec["gender_auto"] is False
    assert cfg.design("g", "Sayori")["label"] == presets.by_id(cfg.settings.presets)[rec["preset"]]["name"]
    narrator = cfg.character("g", NARRATOR)["preset"]
    assert voices.is_narrator_voice(presets.by_id(cfg.settings.presets)[narrator])


def test_recent_games():
    cfg = Config(Path(tempfile.mkdtemp()) / "settings.json")
    cfg.touch_game("Old Game", "old.exe", "Old")
    time.sleep(0.01)
    cfg.touch_game("New Game", "new.exe", "New")
    assert [g for g, _ in cfg.recent_games()] == ["New Game", "Old Game"]
    assert cfg.recent_games()[0][1]["exe"] == "new.exe"


# ------------------------------------------------- every sentence = same clone
class RecVS(TTSEngine):
    name = "voicestudio"

    def __init__(self):
        self.calls = []

    def synth(self, text, voice, speed=1.0, **o):
        self.calls.append((voice, o.get("instruct")))
        return text.encode()


class Bank:
    def __init__(self):
        self.made = 0

    def cached(self, design):
        return "clone1" if self.made else ""

    def enabled(self):
        return True

    def get_profile(self, design):
        time.sleep(0.2)
        self.made += 1
        return "clone1"


class P:
    def __init__(self):
        self.n = 0
        self.ev = threading.Event()

    def enqueue_bytes(self, b):
        self.n += 1
        if self.n == 2:                     # first sentence, then the rest in one request
            self.ev.set()

    def stop(self):
        pass


def test_all_sentences_use_the_same_clone():
    vs, bank, pl = RecVS(), Bank(), P()
    q = SpeechQueue(vs, None, pl, bank=bank)
    design = voices.effective({"preset": "f-mara"}, presets.by_id(presets.defaults()))
    q.say(Line("g", "Mia", "Good morning to you. I made you a big breakfast. Please hurry up now.",
               {}, "en", design))
    assert pl.ev.wait(3)
    q.shutdown()
    assert bank.made == 1
    assert [v for v, _ in vs.calls] == ["clone1"] * 2      # never the drifting raw design


# ------------------------------------------------------------ per-character age
def test_age_override_on_preset_and_custom():
    ps = presets.by_id(presets.defaults())
    base = voices.effective({"preset": "f-valentina"}, ps)
    older = voices.effective({"preset": "f-valentina", "age_override": "middle-aged"}, ps)
    assert base["age"] == "young adult" and older["age"] == "middle-aged"
    assert voices.voice_key(base) != voices.voice_key(older)
    custom = {"preset": "", "gender": "female", "age": "young adult", "seed": 5,
              "age_override": "elderly"}
    assert voices.effective(custom, ps)["age"] == "elderly"
    assert "child" not in voices.ADULT_AGES and "teenager" not in voices.ADULT_AGES


def test_cast_card_has_an_age_choice():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.characters_view import CharacterCard
    app = QApplication.instance() or QApplication([])
    ps = presets.by_id(presets.defaults())
    rec = {"gender": "female", "preset": "f-valentina", "voice_override": "", "lines": 1}
    card = CharacterCard("Natasha", rec, [("♀  Valentina", "preset:f-valentina")])
    card.update_rec(rec, voices.effective(rec, ps))
    items = [card.cb_age.itemData(i) for i in range(card.cb_age.count())]
    assert items == ["", "young adult", "middle-aged", "elderly"]
    assert card.cb_age.itemText(0) == "Voice's own age (young adult)"
    assert card.cb_age.isEnabled()
    got = []
    card.changed.connect(lambda name, ch: got.append((name, ch)))
    card.cb_age.setCurrentIndex(2)
    assert got == [("Natasha", {"age_override": "middle-aged"})]
    card.update_rec(dict(rec, voice_override="sapi:Zira"), {})
    assert not card.cb_age.isEnabled()                 # a fixed voice has no age to set
    assert app
