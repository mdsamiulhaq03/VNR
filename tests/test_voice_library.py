"""The AVN voice library: 47 character voices, reference scripts, real recordings,
filters, favourites, previews, and honesty about what really differs."""
import io
import json
import re

import numpy as np
import soundfile as sf

from app import presets, voice_refs, voices
from app.config import NARRATOR, Config
from app.ref_scripts import REF_SCRIPTS, SAMPLES, STANDARD_LINE, word_count
from app.speech_queue import Line, _voice_speed
from app.voice_bank import VIBE_SCRIPTS, VoiceBank

OLD_IDS = ["f-scarlett", "f-natasha", "f-akane", "f-lilith", "m-ryan", "n-claire", "f-yumi"]


def _shown(v) -> set:
    lst = v.md.list
    from app.ui.presets_view import MAKE_KEY                   # (the "make a voice" tile)
    return {lst.item(i).data(0x0100) for i in range(lst.count())
            if not lst.item(i).isHidden() and lst.item(i).data(0x0100)
            and lst.item(i).data(0x0100) != MAKE_KEY}


def _speech(seconds: float, sr: int = 24000, f0: float = 210.0, amp: float = 0.3) -> bytes:
    """A voiced test tone with a little vibrato and pauses (passes the voice checks)."""
    t = np.arange(int(seconds * sr)) / sr
    x = amp * np.sin(2 * np.pi * (f0 * t + 3 * np.sin(2 * np.pi * 5 * t)))
    x *= (np.sin(2 * np.pi * 0.7 * t) > -0.6)               # syllable-ish gaps
    x = np.concatenate([np.zeros(sr // 2), x, np.zeros(sr // 2)]).astype(np.float32)
    x += np.random.default_rng(1).normal(0, 0.0005, len(x)).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


# ------------------------------------------------------------------ the set
V4_IDS = ["f-velvet", "f-siren", "f-sweetheart", "f-succubus", "f-tsundere", "f-witch",
          "f-female-narrator", "m-young-hero", "m-male-narrator"]
TIER_WORDS = {"main": (150, 250), "side": (95, 140), "background": (45, 80)}
TIER_PASSAGES = {"main": (8, 10), "side": (5, 7), "background": (3, 3)}


def test_old_profiles_are_gone():
    ids = {p["id"] for p in presets.defaults()}
    assert not ids & set(OLD_IDS) and not ids & set(V4_IDS)
    assert ids == set(REF_SCRIPTS) == set(SAMPLES)
    assert set(presets.LEGACY_PRESET_MAP.values()) <= ids     # every old voice has a home
    assert len(presets.LEGACY_PRESET_MAP) == 50


def test_every_voice_has_its_own_reference_script():
    sentences: dict[str, str] = {}
    by = presets.by_id(presets.defaults())
    for pid, takes in REF_SCRIPTS.items():
        tier = by[pid]["tier"]
        lo, hi = TIER_PASSAGES[tier]
        assert lo <= len(takes) <= hi, (pid, len(takes))
        total = sum(word_count(t) for t in takes)
        wlo, whi = TIER_WORDS[tier]
        assert wlo <= total <= whi, (pid, total)
        for t in takes:
            assert 11 <= word_count(t) <= 26, (pid, t)      # one 4-10 s clip each
            assert "[" not in t and "…" not in t and "!!" not in t and "..." not in t
            for s in re.split(r"(?<=[.?!])\s+", t):
                if len(s.split()) > 3:
                    assert s not in sentences, (pid, sentences.get(s), s)
                    sentences[s] = pid
    assert STANDARD_LINE and len(set(SAMPLES.values())) == 47


def test_dialogue_test_suite_covers_every_scene():
    from app.ref_scripts import TEST_LINES, TEST_SETS, test_lines
    keys = [k for k, _ in TEST_LINES]
    assert len(keys) == len(set(keys)) == 12
    assert set(TEST_SETS["main"]) == set(keys)
    assert {"flirt", "intimate", "angry", "sad"} <= set(TEST_SETS["side"])
    tags = re.compile(r"\[([a-z-]+)\]")
    for _k, line in TEST_LINES:                    # only tags OmniVoice itself reads
        assert set(tags.findall(line)) <= {"laughter", "sigh"}
        assert "[pause" not in line and "[slow" not in line
    assert len(test_lines("background")) == 3


def test_designed_voice_reads_its_take_one_and_an_edit_makes_a_new_voice():
    ps = presets.defaults()
    by = presets.by_id(ps)
    mine = presets.new_preset("female", by["f-roxy"])       # a copy: designed, no take
    by[mine["id"]] = mine
    d = voices.effective({"preset": mine["id"]}, by)
    assert d["script"] == presets.design_reference(REF_SCRIPTS["f-roxy"][0])
    assert REF_SCRIPTS["f-roxy"][0].startswith(d["script"]) and "ref" not in d
    key = voices.voice_key(d)
    mine["script"] = ["New take one, spoken slowly.", "Two.", "Three."]
    d2 = voices.effective({"preset": mine["id"]}, by)
    assert d2["script"] == "New take one, spoken slowly." and voices.voice_key(d2) != key
    assert presets.script_edited(mine)
    mine.pop("script")
    assert voices.voice_key(voices.effective({"preset": mine["id"]}, by)) == key


def test_every_built_in_voice_has_a_bundled_reference_take():
    refs = presets.sample_refs()
    ps = presets.defaults()
    assert set(refs) == {p["id"] for p in ps}
    for p in ps:
        r = refs[p["id"]]
        assert r["file"] == f"asset:voices/{p['id']}.flac"
        x, sr = sf.read(presets.assets_dir() + "/" + r["file"][6:])
        ok, why = voice_refs.check(x.astype(np.float32), sr, p["gender"])
        assert ok, (p["id"], why)
        assert r["text"] in REF_SCRIPTS[p["id"]]            # its exact transcript
        assert r["instruct"] == voices.instruct(p) and r["steps"] == 32
        assert p["seed"] == r["seed"] and r["hash"]
        d = voices.effective({"preset": p["id"]}, presets.by_id(ps))
        assert "|ref:" in voices.voice_key(d) and "script" not in d   # cloned, not designed
    assert len({r["hash"] for r in refs.values()}) == len(refs)


def test_no_two_voices_claim_to_differ_when_they_cant():
    assert presets.distinct_problems(presets.defaults()) == []
    twin = dict(presets.by_id(presets.defaults())["f-eleanor"], id="u-x", name="Copy", seed=1)
    assert presets.distinct_problems(presets.defaults() + [twin]) == [
        "Copy has the same design as Eleanor: only the seed differs"]


def test_very_old_settings_are_replaced_and_everyone_recast(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({
        "presets": [{"id": "f-scarlett", "name": "Scarlett", "gender": "female"},
                    {"id": "u-mine", "name": "Mine", "gender": "female"}],
        "presets_version": 3, "favorite_presets": ["f-scarlett"],
        "voices": {"Eden": {"Mila": {"gender": "female", "preset": "f-scarlett"},
                            "Bob": {"gender": "male", "preset": "m-ryan",
                                    "voice_override": "sapi:David"},
                            NARRATOR: {"gender": "unknown", "preset": "n-claire"}}},
        "hooks": {}}), "utf-8")
    s = Config(p).settings
    ids = {x["id"] for x in s.presets}
    assert ids == {x["id"] for x in presets.defaults()}      # only the 47
    assert s.presets_version == presets.PRESETS_VERSION == 5
    eden = s.voices["Eden"]
    assert eden["Mila"]["preset"] in ids and eden["Mila"]["preset"].startswith("f-")
    assert eden["Bob"]["voice_override"] == "sapi:David"     # the user's own pick stays
    assert eden[NARRATOR]["preset"] == "f-bg-narrator"
    assert s.favorite_presets == []
    s2 = Config(p).settings                                    # assignments persist
    assert s2.voices["Eden"]["Mila"]["preset"] == eden["Mila"]["preset"]


def _v4_settings(tmp_path):
    """v4 settings: auto, hand-picked and overridden characters, a user voice, stars,
    per-game names and a removed voice, a clone of an old built-in in the bank."""
    old_key = "female, young adult, high pitch, american accent|22066|f-sweetheart"
    p = tmp_path / "s.json"
    p.write_text(json.dumps({
        "presets_version": 4,
        "presets": [{"id": "f-sweetheart", "name": "Sweetheart", "gender": "female"},
                    {"id": "f-velvet", "name": "Velvet", "gender": "female"},
                    {"id": "u-mine", "name": "Mine", "gender": "female", "age": "young adult",
                     "pitch": "low pitch", "accent": "british accent", "style": "",
                     "vibe": "f-velvet", "seed": 77, "category": "seductive"}],
        "favorite_presets": ["f-velvet", "u-mine", "f-gone"],
        "vs_voice_bank": {old_key: {"id": "clone-sweet", "label": "Sweetheart"}},
        "games": {"Eden": {"voice_names": {"f-velvet": "Mom's voice"},
                           "removed_voices": ["f-flirt"]}},
        "voices": {"Eden": {
            "Mila": {"gender": "female", "preset": "f-sweetheart", "preset_auto": True,
                     "lines": 40, "aliases": ["Mlia"]},
            "Ruby": {"gender": "female", "preset": "f-sweetheart", "preset_auto": True},
            "Mom": {"gender": "female", "preset": "f-velvet", "preset_auto": False},
            "Aunt": {"gender": "female", "preset": "f-madame", "preset_auto": False},
            "Zoe": {"gender": "female", "preset": "f-flirt",
                    "voice_override": "vs:clone-sweet"},
            "Bob": {"gender": "male", "preset": "m-young-hero", "voice_override": "sapi:David"},
            "Kai": {"gender": "male", "preset": "m-gentleman",
                    "voice_override": "vs:my-own-voicestudio-voice"},
            "Lia": {"gender": "female", "preset": "u-mine", "preset_auto": False},
            NARRATOR: {"gender": "unknown", "preset": "f-female-narrator"}}},
        "hooks": {}}), "utf-8")
    return p


def test_v4_settings_move_to_the_new_library_without_losing_choices(tmp_path):
    cfg = Config(_v4_settings(tmp_path))
    s = cfg.settings
    ids = {x["id"] for x in s.presets}
    assert ids == {x["id"] for x in presets.defaults()} | {"u-mine"}   # the user's voice stays
    mine = presets.by_id(s.presets)["u-mine"]
    assert mine["vibe"] == "f-celeste" and mine["category"] == "lead-f"
    assert s.presets_version == 5
    eden = s.voices["Eden"]
    assert eden["Mila"]["preset"] == "f-mara"                 # same kind of voice
    assert eden["Mila"]["lines"] == 40 and eden["Mila"]["aliases"] == ["Mlia"]
    assert eden["Ruby"]["preset"] not in ("f-mara", "")       # automatic: no clash
    assert eden["Ruby"]["preset"].startswith("f-")
    assert eden["Mom"]["preset"] == "f-celeste"               # hand-picked: mapped, kept
    assert eden["Aunt"]["preset"] == "f-celeste"              # hand-picked: may share
    assert eden["Zoe"]["voice_override"] == ""                # it pointed at an old clone
    # (its clone was Sweetheart's -> Mara, already Mila's: an automatic pick moves on)
    assert eden["Zoe"]["preset"].startswith("f-") and eden["Zoe"]["preset"] != "f-mara"
    assert eden["Bob"]["voice_override"] == "sapi:David" and eden["Bob"]["preset"] == "m-daniel"
    assert eden["Kai"]["voice_override"] == "vs:my-own-voicestudio-voice"   # never touched
    assert eden["Lia"]["preset"] == "u-mine"
    assert eden[NARRATOR]["preset"] == "f-bg-narrator"
    assert s.favorite_presets == ["f-celeste", "u-mine"]
    assert s.games["Eden"]["voice_names"] == {"f-celeste": "Mom's voice"}
    assert s.games["Eden"]["removed_voices"] == ["f-jess"]
    assert any("clone" in n for n in cfg.migration_notes)
    s2 = Config(cfg.path).settings                             # saved, and not redone
    assert s2.voices["Eden"]["Ruby"]["preset"] == eden["Ruby"]["preset"]
    assert s2.presets_version == 5


def test_voice_speed_is_the_voices_own_pace():
    by = presets.by_id(presets.defaults())
    d = voices.effective({"preset": "f-zoe"}, by)
    assert d["speed"] == 1.1
    assert voices.voice_key(d) == voices.voice_key({k: v for k, v in d.items()
                                                    if k != "speed"})   # same clone
    assert _voice_speed(Line("G", "Hana", "Hi.", {}, "en", d)) == 1.1
    assert set(VIBE_SCRIPTS) >= {p["vibe"] for p in presets.defaults()}


# ------------------------------------------------------------------ recordings
def test_recordings_are_checked_before_they_are_used(tmp_path):
    p = presets.new_preset("female", presets.by_id(presets.defaults())["f-roxy"])  # no take
    short = voice_refs.save_take(tmp_path, p, 1, _speech(2.0), "upload")
    assert not short["ok"] and "too short" in short["why"] and "use_take" not in p
    long = voice_refs.save_take(tmp_path, p, 1, _speech(12.0), "upload")   # > 10 s
    assert not long["ok"] and "too long" in long["why"]
    loud = voice_refs.save_take(tmp_path, p, 1, _speech(8.0, amp=1.4), "upload")
    assert not loud["ok"] and "clipped" in loud["why"]
    assert presets.active_ref(p) is None                     # nothing usable: designed
    good = voice_refs.save_take(tmp_path, p, 2, _speech(8.0), "recording")
    assert good["ok"], good["why"]
    assert p["use_take"] == "2" and (tmp_path / good["file"]).exists()
    ref = presets.active_ref(p)
    assert ref["text"] == ""                  # VoiceStudio transcribes what was said
    assert ref["file"] == "rec:" + good["file"] and "take 2" in ref["source"]
    key = voices.voice_key(voices.effective({"preset": p["id"]}, {p["id"]: p}))
    voice_refs.save_take(tmp_path, p, 2, _speech(9.0, f0=230), "recording")   # replaced
    assert voices.voice_key(voices.effective({"preset": p["id"]}, {p["id"]: p})) != key
    voice_refs.remove_take(tmp_path, p, 2)
    assert presets.active_ref(p) is None and not (tmp_path / good["file"]).exists()


def test_a_users_recording_beats_the_bundled_sample(tmp_path):
    p = dict(presets.by_id(presets.defaults())["f-bg-barista"])
    assert presets.active_ref(p)["source"].startswith("Designed reference (OmniVoice")
    voice_refs.save_take(tmp_path, p, 1, _speech(8.0), "upload")
    assert presets.active_ref(p)["source"] == "Your upload (take 1)"


class FakeVS:
    def __init__(self):
        self.clones = []
        self.synths = []

    def available(self):
        return True

    def delete_profile(self, pid):
        return True

    def create_clone_profile(self, name, wav, ref_text, language="English"):
        self.clones.append((name, wav, ref_text))
        return f"c{len(self.clones)}"

    def synth(self, text, voice, speed=1.0, **o):
        self.synths.append(text)
        return _speech(7.0)


def test_bank_clones_a_recording_with_its_transcript(tmp_path):
    cfg = Config(tmp_path / "s.json")
    vs = FakeVS()
    bank = VoiceBank(cfg, vs)
    by = presets.by_id(cfg.settings.presets)
    # A bundled reference take: cloned straight from it (FLAC sent as WAV), nothing made.
    d = voices.effective({"preset": "f-bg-narrator"}, by)
    assert bank.get_profile(d) == "c1"
    name, wav, text = vs.clones[0]
    assert text == d["ref"]["text"] and wav[:4] == b"RIFF" and not vs.synths
    # The user's take of their own voice.
    p = by["f-roxy"]
    voice_refs.save_take(bank.refs_dir(), p, 3, _speech(8.0), "recording")
    d = voices.effective({"preset": "f-roxy"}, by)
    assert bank.get_profile(d) == "c2" and vs.clones[1][2] == ""     # transcribed by VS
    # A designed voice (a user's copy, no take) reads its own take 1.
    mine = presets.new_preset("female", by["f-luna"])
    by[mine["id"]] = mine
    d = voices.effective({"preset": mine["id"]}, by)
    bank.get_profile(d)
    assert vs.synths[-1] == presets.design_reference(REF_SCRIPTS["f-luna"][0])
    assert len(vs.synths[-1].split()) <= presets.DESIGN_REF_WORDS            # ~8 s


# ------------------------------------------------------------------ the page
def test_filters_gender_sort_search_and_favourites(win):
    v = win.presets_view
    win._reload_presets()
    v.set_filter("support-f")
    shown = _shown(v)
    assert "f-roxy" in shown and "f-seoyeon" not in shown and len(shown) == 15
    v.set_filter("all")
    v.set_gender("male")
    assert len(_shown(v)) == 12 and all(x.startswith("m-") for x in _shown(v))
    v.set_gender("female")
    v.set_filter("extra-f")
    assert _shown(v) == {p["id"] for p in presets.DEFAULT_PRESETS
                         if p["category"] == "extra-f"} and len(_shown(v)) == 10
    v.set_filter("all")
    v.set_gender("any")
    for q, want in (("elf", "f-mei"), ("tsundere", "f-nadia"),
                    ("shopkeeper", "m-bg-clerk"), ("smoky", "f-raven")):
        v.md.search.setText(q)
        assert want in _shown(v), q
    v.md.search.setText("")
    v.set_sort("name", emit=True)
    assert win.cfg.settings.preset_sort == "name"
    from app.ui.presets_view import MAKE_KEY, VS_EMPTY_KEY, VS_KEY
    names = [v.md.list.item(i).data(0x0100) for i in range(v.md.list.count())]
    assert None not in names                                  # no group headings
    names = [x for x in names if x not in (MAKE_KEY, VS_EMPTY_KEY)   # (the extra tiles,
             and not x.startswith(VS_KEY)]                    # your VoiceStudio voices)
    order = [win._find_preset(x)["name"].lower() for x in names]
    assert order == sorted(order)
    v.set_sort("category", emit=True)
    win._preset_favorite("f-mei", True)
    v.set_filter("fav")
    assert _shown(v) == {"f-mei"}
    assert Config(win.cfg.path).settings.favorite_presets == ["f-mei"]   # persists
    v.set_filter("all")


def test_details_panel_shows_identity_script_and_source(win):
    win._reload_presets()
    v = win.presets_view
    v.md.select("f-raven")
    card = v.md.detail("f-raven")
    text = card.lbl_personality.text()
    assert "Sarcastic and dry" in text and "Signature: the flat 'wow'." in text
    assert "bundled reference take" in card.lbl_backend.text()
    assert card.ref.takes[0].text.toPlainText() == REF_SCRIPTS["f-raven"][0]
    n = len(REF_SCRIPTS["f-raven"])
    assert [t.isVisibleTo(card.ref) for t in card.ref.takes] == [t.n <= n for t in card.ref.takes]
    assert "bundled reference take" in card.ref.lbl_source.text()
    assert not card.ref.b_reset.isVisible()
    v.md.select("f-eleanor")                          # a main voice: all 9 passages shown
    card = v.md.detail("f-eleanor")
    assert sum(t.isVisibleTo(card.ref) for t in card.ref.takes) == len(REF_SCRIPTS["f-eleanor"])
    assert card.ref.takes[8 - 1].text.toPlainText() == REF_SCRIPTS["f-eleanor"][7]


def test_edit_copy_and_reset_script(win, app):
    win._reload_presets()
    card = win.presets_view.md.detail("f-anya")
    card.ref._edit()
    card.ref.takes[0].text.setPlainText("Hey, new take one for the tomboy, ready to race.")
    card.ref._save()
    p = win._find_preset("f-anya")
    assert p["script"][0].startswith("Hey, new take one")
    assert len(p["script"]) == len(REF_SCRIPTS["f-anya"])     # every passage kept
    assert Config(win.cfg.path).settings.presets and any(
        x.get("script") for x in Config(win.cfg.path).settings.presets if x["id"] == "f-anya")
    card.ref._copy()
    assert app.clipboard().text().startswith("Take 1: Hey, new take one")
    win._preset_ref_script("f-anya", None)
    assert "script" not in win._find_preset("f-anya")


def test_previews_standard_sample_and_mood(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win._preset_preview_kind("f-nadia", "standard")
    win._preset_preview_kind("f-nadia", "sample", "angry")
    assert said[0].text == STANDARD_LINE and said[1].text == SAMPLES["f-nadia"]
    assert said[1].mood_hint == "angry" and said[0].design["speed"] == 1.0
    assert said[0].design["vibe"] == "f-nadia"


def test_voice_picker_has_favourites(win):
    from app.ui.voice_picker import VoicePicker
    rec = {"gender": "female", "preset": "f-celeste", "voice_override": ""}
    dlg = VoicePicker(win, "Mila", rec, win.cfg.settings.presets, {}, [], lambda _p: None,
                      favorites=["f-luna"])
    titles = [t for _w, t in dlg._heads]
    assert titles[0] == "Current voice" and titles[1].startswith("★ Favourites (1)")
    dlg.deleteLater()


def test_reference_section_previews_the_cloned_voice(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win._reload_presets()
    card = win.presets_view.md.detail("f-luna")
    card.ref.b_preview.click()
    assert said and said[-1].text == SAMPLES["f-luna"]
    assert said[-1].design["vibe"] == "f-luna"


def test_voices_page_marks_the_voice_of_the_character_being_cast(win, monkeypatch):
    monkeypatch.setattr(win, "_preview", lambda n: None)
    win.cfg.character(win.game, "Mila").update(gender="female", preset="f-mei",
                                               voice_override="")
    win._reload_characters()
    win._reload_presets()
    win.chars.select("Mila")
    v = win.presets_view
    assert v.current_for == ("f-mei", "Mila")
    row = v.md.list.itemWidget(v.md._items["f-mei"])
    pills = [row.trail.itemAt(i).widget() for i in range(row.trail.count())]
    assert any(getattr(w, "text", lambda: "")() == "Current" for w in pills)
    win._char_voice("Mila", "preset:f-luna")                 # her voice changes hands
    assert v.current_for == ("f-luna", "Mila")


def test_picker_play_state_follows_real_playback(win, app):
    from app.ui.voice_picker import VoicePicker
    state = {"playing": False}
    played = []
    rec = {"gender": "female", "preset": "f-celeste", "voice_override": ""}
    dlg = VoicePicker(win, "Mila", rec, win.cfg.settings.presets, {}, [], played.append,
                      is_playing=lambda: state["playing"])
    a, b = dlg.tiles()[0], dlg.tiles()[1]
    a.play()
    assert played == ["f-celeste"] and a._playing.isActive()
    a._poll()                                  # still being made: keeps showing ▶ playing
    assert a._playing.isActive()
    state["playing"] = True
    a._poll()
    assert a._heard and a._playing.isActive()
    state["playing"] = False
    a._poll()                                  # finished: back to ▶
    assert not a._playing.isActive()
    a.play()
    dlg._play(b.pid)                           # another voice: the first one stops showing
    assert not a._playing.isActive()
    dlg.deleteLater()


def test_add_and_remove_characters_from_the_main_cast(win, monkeypatch):
    from app import voice_prep
    started = []
    monkeypatch.setattr(win.prep, "start", lambda jobs, game: started.append(
        [n for n, _d, m in jobs if not m]))
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    g = win.game
    win.cfg.character(g, "Ravena").update(gender="female")
    win.cfg.character(g, "Shopgirl").update(gender="female")
    found = [voice_prep.Plan("Ravena", 300), voice_prep.Plan("Orion", 250)]
    win._on_prep_plan(g, list(found))
    assert win._in_main_cast("Ravena") and not win._in_main_cast("Shopgirl")
    assert started[-1] == ["Ravena", "Orion"]
    from app.ui.characters_view import in_main
    chars = win.cfg.characters(g)
    # Lines alone never put anyone in the Main characters group (voice prep still runs)
    assert not in_main(chars["Ravena"])
    win._toggle_main_cast("Shopgirl")                  # put in by hand (only 3 lines)
    assert in_main(chars["Shopgirl"]) and win._in_main_cast("Shopgirl")
    win._on_prep_plan(g, list(found))
    assert started[-1] == ["Ravena", "Orion", "Shopgirl"]
    assert Config(win.cfg.path).characters(g)["Shopgirl"]["main_cast"] is True   # kept
    from app.ui.dashboard import character_menu
    m = character_menu(win, "Shopgirl", [], on_main_cast=win._toggle_main_cast,
                       in_main_cast=in_main(chars["Shopgirl"]))
    assert "Remove from Main" in [a.text() for a in m.actions()]
    win._toggle_main_cast("Shopgirl")                  # taken out: automatic again
    assert chars["Shopgirl"]["main_cast"] is None and not in_main(chars["Shopgirl"])
    win._on_prep_plan(g, list(found))
    assert started[-1] == ["Ravena", "Orion"]          # big characters still made ahead
    assert "Shopgirl" in win.cfg.characters(g)         # never deleted


def test_old_cosyvoice_mood_clones_are_pruned(tmp_path):
    cfg = Config(tmp_path / "s.json")
    vs = FakeVS()
    bank = VoiceBank(cfg, vs)
    d = voices.effective({"preset": "f-roxy", "main_cast": True},
                         presets.by_id(cfg.settings.presets))
    assert "mood_engine" not in d and "cosy_all" not in d
    key = voices.voice_key(d)
    cfg.settings.vs_voice_bank[key] = {"id": "base"}
    cfg.settings.vs_voice_bank[f"{key}#angry"] = {"id": "omni-angry"}
    cfg.settings.vs_voice_bank[f"{key}#angry-cv"] = {"id": "cosy-angry"}
    gone = bank.prune({key})
    assert gone == ["cosy-angry"]                       # the CosyVoice take is deleted
    assert f"{key}#angry" in cfg.settings.vs_voice_bank  # OmniVoice's mood is kept


def test_main_cast_moods_are_made_by_omnivoice(tmp_path):
    cfg = Config(tmp_path / "s.json")
    vs = FakeVS()
    bank = VoiceBank(cfg, vs)
    d = voices.effective({"preset": "f-roxy", "main_cast": True},
                         presets.by_id(cfg.settings.presets))
    assert bank.ensure_variant(d, "angry")
    assert vs.synths                                     # OmniVoice read the mood take
    assert f"{voices.voice_key(d)}#angry" in cfg.settings.vs_voice_bank


def test_prepare_voice_makes_only_the_voice(win, monkeypatch):
    asked = []
    monkeypatch.setattr(win.bank, "prewarm", lambda d: asked.append("voice"))
    monkeypatch.setattr(win.bank, "variant", lambda d, m: asked.append(m) or "")
    win._preset_prepare("f-celeste")
    assert asked == ["voice"]


def test_status_says_which_engine_makes_the_voice(win):
    vs = win.vs
    win._vs_ok = True
    vs._busy, vs.working_engine = True, "OmniVoice"
    try:
        win._vs_state = None
        win._update_vs_light()
        assert "(OmniVoice)" in win._vs_state[0]
    finally:
        vs._busy, vs.working_engine = False, ""
        win._vs_ok = False


def test_engine_of_a_request_is_recorded():
    from app.tts.voicestudio import VoiceStudioEngine, engine_label
    assert engine_label("") == "OmniVoice" and engine_label("omnivoice") == "OmniVoice"
    vs = VoiceStudioEngine("http://127.0.0.1:9")            # nothing listens there
    assert not hasattr(vs, "generate_with")
    seen = []

    class S:
        def post(self, *a, **k):
            seen.append(vs.working_engine)
            raise __import__("requests").ConnectionError("no")
    vs._session = S()
    try:
        vs._post("/tts", 1, json={"input": "Hi."})
    except Exception:
        pass
    assert seen == ["OmniVoice"] and vs.working_engine == "" and vs.last_engine == "OmniVoice"


def test_grid_does_not_shake_when_it_just_fits(win):
    """A filter whose tiles are about as tall as the page (Supporting / Background Men:
    5 tiles, 3 rows) made the scroll bar come and go for ever: tiles widened without it,
    narrowed with it, and each change re-laid out the grid (the page shook)."""
    import time
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication
    v = win.presets_view
    win.tabs.setCurrentWidget(v)
    lst = v.md.list
    n = {"resize": 0}

    class Spy(QObject):
        def eventFilter(self, _o, e):
            if e.type() == QEvent.Resize:
                n["resize"] += 1
            return False
    spy = Spy()
    lst.viewport().installEventFilter(spy)
    worst = (0, None)
    for w in (1190, 1000):
        for h in range(700, 850, 20):
            win.resize(w, h)
            for key in ("support-m", "extra-m"):
                v.set_filter(key)
                QApplication.processEvents()
                n["resize"] = 0
                t = time.perf_counter()
                while time.perf_counter() - t < 0.3:
                    QApplication.processEvents()
                    time.sleep(0.005)
                worst = max(worst, (n["resize"], (w, h, key)), key=lambda x: x[0])
    v.set_filter("all")
    lst.viewport().removeEventFilter(spy)
    assert worst[0] <= 3, f"the grid kept re-laying out at {worst[1]}: {worst[0]} resizes"
