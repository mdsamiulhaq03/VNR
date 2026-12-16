"""Stage directions (never read aloud), and the cleanup after moods were removed."""
import json
import tempfile
import threading
import time
from pathlib import Path

from app import directions, presets, voices
from app.config import Config
from app.speech_queue import Line, SpeechQueue
from app.tts.base import TTSEngine
from app.voice_bank import VoiceBank


def c(text):
    return directions.clean(text)


# ------------------------------------------------------------------ cleaning
def test_the_natasha_line():
    assert c("*Seductively* And this might end up being very fun.").spoken == \
        "And this might end up being very fun."


def test_ocr_lost_an_asterisk():
    assert "Seductively" not in c("Seductively* And this might be fun.").spoken
    assert c("That was fun. *winks").spoken == "That was fun."


def test_direction_only_line_says_nothing():
    assert c("*walks over*").spoken == ""
    assert c("*sighs*").spoken == ""
    assert c("*kisses you*").spoken == ""                # no sound is made up for it


def test_directions_leave_no_tag_or_sound():
    assert c("Hi! *giggles* You're cute.").spoken == "Hi! You're cute."
    assert c("(sighs) Fine.").spoken == "Fine."
    assert c("*moans softly* Don't stop, please.").spoken == "Don't stop, please."
    assert c("*takes off her pants* There.").spoken == "There."


def test_parentheses_and_emphasis_are_kept():
    assert c("I think (I think) so.").spoken == "I think (I think) so."
    assert c("I *really* like you.").spoken == "I really like you."


def test_fullwidth_asterisks():
    assert c("＊blushes＊ Th-thanks…").spoken == "Th-thanks…"


def test_dialogue_cues_are_removed_not_acted():
    d = c("Hey there~ ♥")
    assert d.spoken == "Hey there"
    assert c("*Angrily* Get out.").spoken == "Get out."          # no "!" added
    d = c("(She's so beautiful…)")
    assert d.spoken == "She's so beautiful…" and d.thought
    assert c("WHAT ARE YOU DOING?!").spoken == "What are you doing?!"


def test_plain_lines_untouched():
    for s in ("Good morning to you.", "first line here", "The heater was on."):
        d = c(s)
        assert d.spoken == s and not d.thought and d.directions == ()


def test_sounds_in_the_dialogue_are_still_tagged():
    tags = {"[laughter]", "[confirmation-en]"}
    assert directions.add_tags("Ahaha, you're funny.", tags).startswith("[laughter] Ahaha")
    assert directions.add_tags("Mm-hm.", tags) == "[confirmation-en]"
    assert directions.add_tags("Ahaha.", None) == "Ahaha."


# ------------------------------------------------------------ speech queue
class RecVS(TTSEngine):
    name = "voicestudio"

    def __init__(self):
        self.calls = []

    def synth(self, text, voice, speed=1.0, **o):
        self.calls.append((voice, text, speed))
        return text.encode()


class Player:
    def __init__(self):
        self.ev = threading.Event()

    def enqueue_bytes(self, b):
        self.ev.set()

    def stop(self):
        pass


class FakeBank:
    def cached(self, design):
        return "neutral"

    def enabled(self):
        return True


def _say(text):
    vs, pl = RecVS(), Player()
    q = SpeechQueue(vs, None, pl, bank=FakeBank())
    design = voices.effective({"preset": "f-seoyeon"}, presets.by_id(presets.defaults()))
    q.say(Line("g", "Natasha", text, {}, "en", design))
    assert pl.ev.wait(3)
    q.shutdown()
    return vs.calls


def test_queue_reads_directed_lines_in_the_normal_voice():
    voice, text, speed = _say("*Seductively* And this might end up being very fun.")[0]
    assert voice == "neutral" and text == "And this might end up being very fun."
    plain = _say("And this might end up being very fun.")[0]
    assert speed == plain[2]                                  # the voice's own speed only


# ---------------------------------------------------------------- old mood voices
class BankVS:
    def __init__(self):
        self.made = []
        self.deleted = []

    def available(self):
        return True

    def create_clone_profile(self, name, wav, ref_text, language="English"):
        self.made.append((name, ref_text))
        return f"id{len(self.made)}"

    def delete_profile(self, pid):
        self.deleted.append(pid)
        return True


def test_old_mood_voices_are_pruned_and_forgotten():
    cfg = Config(Path(tempfile.mkdtemp()) / "settings.json")
    vs = BankVS()
    bank = VoiceBank(cfg, vs)
    design = voices.effective({"preset": "f-seoyeon"}, presets.by_id(cfg.settings.presets))
    key = voices.voice_key(design)
    cfg.settings.voices = {"G": {"Mia": {"gender": "female", "preset": "f-seoyeon",
                                         "voice_override": ""}}}
    cfg.settings.vs_voice_bank = {key: {"id": "base"}, f"{key}#sad": {"id": "sad"},
                                  f"{key}#aroused2": {"id": "aroused"}}
    assert sorted(bank.prune(cfg.used_voice_keys())) == ["aroused", "sad"]
    assert list(cfg.settings.vs_voice_bank) == [key]            # the voice itself stays
    cfg.settings.vs_voice_bank[f"{key}#happy"] = {"id": "happy"}
    bank.forget(design)
    time.sleep(0.1)
    assert cfg.settings.vs_voice_bank == {} and {"base", "happy"} <= set(vs.deleted)


def test_settings_drop_what_moods_kept():
    d = Path(tempfile.mkdtemp())
    (d / "settings.json").write_text(json.dumps({
        "schema_version": 7, "emotion": False, "emotion_strength": "strong",
        "games": {"G": {"emotion": True, "mood_fixes": {"abc": "sad"}, "inner_effect": True,
                        "learn": {"rules": [{"id": "mood|Mia|angry|", "kind": "mood"},
                                            {"id": "speaker|Mlia|Mia", "kind": "speaker"}],
                                  "counts": {"mood|Mia|angry|": 3, "speaker|Mlia|Mia": 2},
                                  "vetoed": ["mood|Bo|sad|happy"]}}},
        "voices": {"G": {"Mia": {"gender": "female", "emotion": False}}},
    }), encoding="utf-8")
    cfg = Config(d / "settings.json")
    g = cfg.settings.games["G"]
    assert "emotion" not in g and "mood_fixes" not in g and g["inner_effect"] is True
    assert [r["kind"] for r in g["learn"]["rules"]] == ["speaker"]
    assert list(g["learn"]["counts"]) == ["speaker|Mlia|Mia"] and g["learn"]["vetoed"] == []
    assert "emotion" not in cfg.characters("G")["Mia"]
    assert not hasattr(cfg.settings, "emotion") and not hasattr(cfg.settings, "emotion_strength")


# ---------------------------------------------------------------- migration
def test_old_settings_get_the_new_cast():
    d = Path(tempfile.mkdtemp())
    (d / "settings.json").write_text(json.dumps({
        "presets": [{"id": "f-s-natasha", "name": "Natasha", "gender": "female", "seed": 9},
                    {"id": "u-mine", "name": "Mine", "gender": "female", "seed": 7}],
        "vs_voice_bank": {"female, low pitch|9": {"id": "oldclone"}},
        "voices": {"G": {
            "Natasha": {"gender": "female", "gender_auto": False, "preset": "f-s-natasha",
                        "voice_override": "", "lines": 5, "aliases": ["Nat"]},
            "Bob": {"gender": "male", "preset": "m-james", "voice_override": "vs:oldclone"},
            "Amy": {"gender": "female", "preset": "u-mine", "voice_override": "sapi:Zira"},
        }}}), encoding="utf-8")
    c = Config(d / "settings.json")
    ids = {p["id"] for p in presets.defaults()}
    assert {p["id"] for p in c.settings.presets} == ids
    ch = c.characters("G")
    assert all(r["preset"] in ids for r in ch.values())
    assert ch["Natasha"]["gender_auto"] is False and ch["Natasha"]["lines"] == 5
    assert ch["Natasha"]["aliases"] == ["Nat"]
    assert ch["Bob"]["voice_override"] == ""               # pointed at a deleted old clone
    assert ch["Amy"]["voice_override"] == "sapi:Zira"      # the user's own pick stays
    assert c.settings.presets_version == presets.PRESETS_VERSION
    saved = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    assert saved["presets_version"] == presets.PRESETS_VERSION
    vs = BankVS()
    assert VoiceBank(c, vs).prune(c.used_voice_keys()) == ["oldclone"]
    time.sleep(0.1)
    assert vs.deleted == ["oldclone"]


def test_new_install_is_not_migrated_again():
    d = Path(tempfile.mkdtemp())
    c = Config(d / "settings.json")
    c.settings.presets.append(presets.new_preset("female"))
    c.save()
    assert len(Config(d / "settings.json").settings.presets) == len(presets.defaults()) + 1


# ------------------------------------------------------------ auto-detect areas
def test_auto_detected_areas_split_a_styled_name_line():
    from app.sources.screenshot_reader import ShotResult, areas_from_result
    res = ShotResult(["NATASHA", "*Seductively* And this might end up being very fun."],
                     [(51.0, 690.0, 60.0, 400.0), (47.0, 790.0, 130.0, 1450.0)],
                     {"name": None, "styled": True})
    name, text = areas_from_result(res, (1920, 1080))
    assert name and text
    assert name[1] + name[3] <= text[1]                      # no overlap
    assert name[0] <= 60 and name[0] + name[2] >= 460         # the whole name fits
    assert text[0] <= 130 and text[0] + text[2] >= 1580       # the whole line fits
    assert text[1] + text[3] <= 1080 and text[3] >= 3 * 47    # room for 3 lines
    res.info["styled"] = False                                # same style: one block
    name, text = areas_from_result(res, (1920, 1080))
    assert name is None and text[1] < 690
    assert areas_from_result(ShotResult(), (100, 100)) == (None, None)


# ------------------------------------------------------------- whisper presets
def _hush() -> dict:
    """A user's whisper voice (the built-in set has none since v5)."""
    p = presets.new_preset("female", presets.by_id(presets.defaults())["f-hana"])
    p.update(id="u-hush", name="Hush", style="whisper")
    return p


def test_whisper_presets_are_picked_last():
    ps = presets.defaults() + [_hush()]
    chars: dict = {}
    whisper = {x["id"] for x in ps if x.get("style") == "whisper"}
    n = sum(x["gender"] == "female" and not voices.is_narrator_voice(x) and x["id"] not in whisper
            for x in ps)
    for i in range(n):
        chars[f"g{i}"] = voices.complete_character(f"g{i}", {"gender": "female"}, chars, ps)
    assert not any(c["preset"] in whisper for c in chars.values())
    nxt = voices.complete_character("next", {"gender": "female"}, chars, ps)
    assert nxt["preset"] in whisper                           # only when the rest are taken


def test_characters_on_whisper_presets_get_moved_once():
    d = Path(tempfile.mkdtemp())
    c = Config(d / "settings.json")
    c.settings.presets.append(_hush())
    c.settings.voices = {"G": {"Lewd": {"gender": "female", "preset": "u-hush",
                                        "voice_override": ""}}}
    c.settings.whisper_fix = 0
    c.save()
    raw = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    raw.pop("whisper_fix")                                     # like an older settings file
    raw.pop("schema_version", None)                            # (which had no number yet)
    (d / "settings.json").write_text(json.dumps(raw), encoding="utf-8")
    c = Config(d / "settings.json")
    assert c.characters("G")["Lewd"]["preset"] not in ("u-hush",)
    c.update_character("G", "Lewd", preset="u-hush")              # the user picks it again
    assert Config(d / "settings.json").characters("G")["Lewd"]["preset"] == "u-hush"


# ---------------------------------------------------------------- UI
def _qt():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_history_has_no_mood():
    app = _qt()
    from app.ui.history_view import HistoryView
    h = HistoryView()
    h.install_toolbar(type("H", (), {"add": lambda self, *a: None})())
    h.add("Natasha", "*Seductively* Hi.")
    h.add("Ryan", "Hello.")
    assert len(h.line_items()) == 2 and h._text(0).endswith("Natasha: *Seductively* Hi.")
    assert [r[1:] for r in h.rows()] == [("Natasha", "*Seductively* Hi."), ("Ryan", "Hello.")]
    assert app
