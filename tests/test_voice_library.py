"""The AVN voice library: 50 character voices, reference scripts, real recordings,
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
def test_old_profiles_are_gone():
    ids = {p["id"] for p in presets.defaults()}
    assert not ids & set(OLD_IDS)
    assert ids == set(REF_SCRIPTS) == set(SAMPLES)


def test_every_voice_has_its_own_reference_script():
    sentences: dict[str, str] = {}
    for pid, takes in REF_SCRIPTS.items():
        assert len(takes) == 3, pid
        total = sum(word_count(t) for t in takes)
        assert 80 <= total <= 150, (pid, total)
        for t in takes:
            assert 25 <= word_count(t) <= 45, (pid, t)      # one 10-14 s clip each
            assert "[" not in t and "…" not in t and "!!" not in t and "..." not in t
            for s in re.split(r"(?<=[.?!])\s+", t):
                if len(s.split()) > 3:
                    assert s not in sentences, (pid, sentences.get(s), s)
                    sentences[s] = pid
    assert STANDARD_LINE and len(set(SAMPLES.values())) == 50


def test_designed_voice_reads_its_take_one_and_an_edit_makes_a_new_voice():
    ps = presets.defaults()
    by = presets.by_id(ps)
    d = voices.effective({"preset": "f-succubus"}, by)
    assert d["script"] == presets.design_reference(REF_SCRIPTS["f-succubus"][0])
    assert REF_SCRIPTS["f-succubus"][0].startswith(d["script"]) and "ref" not in d
    key = voices.voice_key(d)
    by["f-succubus"]["script"] = ["New take one, spoken slowly.", "Two.", "Three."]
    d2 = voices.effective({"preset": "f-succubus"}, by)
    assert d2["script"] == "New take one, spoken slowly." and voices.voice_key(d2) != key
    assert presets.script_edited(by["f-succubus"])
    by["f-succubus"].pop("script")
    assert voices.voice_key(voices.effective({"preset": "f-succubus"}, by)) == key


def test_bundled_real_voices_are_six_distinct_speakers():
    refs = presets.sample_refs()
    assert set(refs) == {"f-female-innkeeper", "f-lady-evelyn", "f-kuudere", "f-shopkeeper",
                         "f-guild-receptionist", "f-female-narrator"}
    sources = [r["source"] for r in refs.values()]
    assert len(set(sources)) == 6                            # one real woman per voice
    for pid, r in refs.items():
        wav = (presets.assets_dir() + "/" + r["file"][6:])
        x, sr = sf.read(wav)
        ok, why = voice_refs.check(x.astype(np.float32), sr, "female")
        assert ok, (pid, why)
        assert r["text"] and r["hash"]
    by = presets.by_id(presets.defaults())
    d = voices.effective({"preset": "f-kuudere"}, by)
    assert d["ref"]["source"].startswith("LibriSpeech") and "|ref:" in voices.voice_key(d)
    assert "script" not in d                                  # cloned, not designed


def test_no_two_voices_claim_to_differ_when_they_cant():
    assert presets.distinct_problems(presets.defaults()) == []
    twin = dict(presets.by_id(presets.defaults())["f-siren"], id="u-x", name="Copy", seed=1)
    assert presets.distinct_problems(presets.defaults() + [twin]) == [
        "Copy has the same design as Siren: only the seed differs"]


def test_old_settings_are_replaced_and_everyone_recast(tmp_path):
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
    assert ids == {x["id"] for x in presets.defaults()}      # only the 50
    assert s.presets_version == presets.PRESETS_VERSION == 4
    eden = s.voices["Eden"]
    assert eden["Mila"]["preset"] in ids and eden["Mila"]["preset"].startswith("f-")
    assert eden["Bob"]["voice_override"] == "sapi:David"     # the user's own pick stays
    assert eden[NARRATOR]["preset"] == "f-female-narrator"
    assert s.favorite_presets == []
    s2 = Config(p).settings                                    # assignments persist
    assert s2.voices["Eden"]["Mila"]["preset"] == eden["Mila"]["preset"]


def test_voice_speed_is_the_voices_own_pace():
    by = presets.by_id(presets.defaults())
    d = voices.effective({"preset": "f-genki-girl"}, by)
    assert d["speed"] == 1.12
    assert voices.voice_key(d) == voices.voice_key({k: v for k, v in d.items()
                                                    if k != "speed"})   # same clone
    assert _voice_speed(Line("G", "Hana", "Hi.", {}, "en", d)) == 1.12
    assert set(VIBE_SCRIPTS) >= {p["vibe"] for p in presets.defaults()}


# ------------------------------------------------------------------ recordings
def test_recordings_are_checked_before_they_are_used(tmp_path):
    p = dict(presets.by_id(presets.defaults())["f-succubus"])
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
    p = dict(presets.by_id(presets.defaults())["f-shopkeeper"])
    assert presets.active_ref(p)["source"].startswith("LibriSpeech")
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
    # A bundled real voice: cloned straight from the recording, nothing synthesized.
    d = voices.effective({"preset": "f-female-narrator"}, by)
    assert bank.get_profile(d) == "c1"
    name, wav, text = vs.clones[0]
    assert text == d["ref"]["text"] and wav[:4] == b"RIFF" and not vs.synths
    # The user's take of their own voice.
    p = by["f-succubus"]
    voice_refs.save_take(bank.refs_dir(), p, 3, _speech(8.0), "recording")
    d = voices.effective({"preset": "f-succubus"}, by)
    assert bank.get_profile(d) == "c2" and vs.clones[1][2] == ""     # transcribed by VS
    # A designed voice reads its own take 1.
    d = voices.effective({"preset": "f-witch"}, by)
    bank.get_profile(d)
    assert vs.synths[-1] == presets.design_reference(REF_SCRIPTS["f-witch"][0])
    assert len(vs.synths[-1].split()) <= presets.DESIGN_REF_WORDS            # ~8 s


# ------------------------------------------------------------------ the page
def test_filters_gender_sort_search_and_favourites(win):
    v = win.presets_view
    win._reload_presets()
    v.set_filter("fantasy")
    shown = _shown(v)
    assert "f-succubus" in shown and "f-siren" not in shown and len(shown) == 10
    v.set_filter("all")
    v.set_gender("male")
    assert len(_shown(v)) == 10 and all(x.startswith("m-") for x in _shown(v))
    v.set_gender("female")
    v.set_filter("npc")
    assert _shown(v) == {"f-shopkeeper", "f-tavern-keeper", "f-guild-receptionist",
                         "f-female-merchant", "f-female-innkeeper", "f-female-narrator"}
    v.set_filter("all")
    v.set_gender("any")
    for q, want in (("elf", "f-dark-elf"), ("tsundere", "f-tsundere"),
                    ("shopkeeper", "m-shopkeeper"), ("husky", "f-madame")):
        v.md.search.setText(q)
        assert want in _shown(v), q
    v.md.search.setText("")
    v.set_sort("name", emit=True)
    assert win.cfg.settings.preset_sort == "name"
    from app.ui.presets_view import MAKE_KEY
    names = [v.md.list.item(i).data(0x0100) for i in range(v.md.list.count())]
    assert None not in names                                  # no group headings
    names = [x for x in names if x != MAKE_KEY]               # (the "make a voice" tile)
    order = [win._find_preset(x)["name"].lower() for x in names]
    assert order == sorted(order)
    v.set_sort("category", emit=True)
    win._preset_favorite("f-angel", True)
    v.set_filter("fav")
    assert _shown(v) == {"f-angel"}
    assert Config(win.cfg.path).settings.favorite_presets == ["f-angel"]   # persists
    v.set_filter("all")


def test_details_panel_shows_identity_script_and_source(win):
    win._reload_presets()
    v = win.presets_view
    v.md.select("f-dark-elf")
    card = v.md.detail("f-dark-elf")
    assert "Low, smooth" in card.lbl_personality.text()
    assert "designed voice" in card.lbl_backend.text() and "seed 21247" in card.lbl_backend.text()
    assert card.ref.takes[0].text.toPlainText() == REF_SCRIPTS["f-dark-elf"][0]
    assert "Designed voice reading take 1" in card.ref.lbl_source.text()
    assert not card.ref.b_reset.isVisible()
    v.md.select("f-lady-evelyn")
    card = v.md.detail("f-lady-evelyn")
    assert "real recording" in card.lbl_backend.text()
    assert "LibriSpeech speaker 1995" in card.ref.lbl_source.text()


def test_edit_copy_and_reset_script(win, app):
    win._reload_presets()
    card = win.presets_view.md.detail("f-tomboy")
    card.ref._edit()
    card.ref.takes[0].text.setPlainText("Hey, new take one for the tomboy, ready to race.")
    card.ref._save()
    p = win._find_preset("f-tomboy")
    assert p["script"][0].startswith("Hey, new take one")
    assert Config(win.cfg.path).settings.presets and any(
        x.get("script") for x in Config(win.cfg.path).settings.presets if x["id"] == "f-tomboy")
    card.ref._copy()
    assert app.clipboard().text().startswith("Take 1: Hey, new take one")
    win._preset_ref_script("f-tomboy", None)
    assert "script" not in win._find_preset("f-tomboy")


def test_previews_standard_sample_and_mood(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win._preset_preview_kind("f-tsundere", "standard")
    win._preset_preview_kind("f-tsundere", "sample", "angry")
    assert said[0].text == STANDARD_LINE and said[1].text == SAMPLES["f-tsundere"]
    assert said[1].mood_hint == "angry" and said[0].design["speed"] == 1.08
    assert said[0].design["vibe"] == "f-tsundere"


def test_voice_picker_has_favourites(win):
    from app.ui.voice_picker import VoicePicker
    rec = {"gender": "female", "preset": "f-velvet", "voice_override": ""}
    dlg = VoicePicker(win, "Mila", rec, win.cfg.settings.presets, {}, [], lambda _p: None,
                      favorites=["f-witch"])
    titles = [t for _w, t in dlg._heads]
    assert titles[0] == "Current voice" and titles[1].startswith("★ Favourites (1)")
    dlg.deleteLater()


def test_reference_section_previews_the_cloned_voice(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win._reload_presets()
    card = win.presets_view.md.detail("f-witch")
    card.ref.b_preview.click()
    assert said and said[-1].text == SAMPLES["f-witch"]
    assert said[-1].design["vibe"] == "f-witch"


def test_voices_page_marks_the_voice_of_the_character_being_cast(win, monkeypatch):
    monkeypatch.setattr(win, "_preview", lambda n: None)
    win.cfg.character(win.game, "Mila").update(gender="female", preset="f-angel",
                                               voice_override="")
    win._reload_characters()
    win._reload_presets()
    win.chars.select("Mila")
    v = win.presets_view
    assert v.current_for == ("f-angel", "Mila")
    row = v.md.list.itemWidget(v.md._items["f-angel"])
    pills = [row.trail.itemAt(i).widget() for i in range(row.trail.count())]
    assert any(getattr(w, "text", lambda: "")() == "Current" for w in pills)
    win._char_voice("Mila", "preset:f-witch")                 # her voice changes hands
    assert v.current_for == ("f-witch", "Mila")


def test_picker_play_state_follows_real_playback(win, app):
    from app.ui.voice_picker import VoicePicker
    state = {"playing": False}
    played = []
    rec = {"gender": "female", "preset": "f-velvet", "voice_override": ""}
    dlg = VoicePicker(win, "Mila", rec, win.cfg.settings.presets, {}, [], played.append,
                      is_playing=lambda: state["playing"])
    a, b = dlg.tiles()[0], dlg.tiles()[1]
    a.play()
    assert played == ["f-velvet"] and a._playing.isActive()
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
    d = voices.effective({"preset": "f-succubus", "main_cast": True},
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
    d = voices.effective({"preset": "f-succubus", "main_cast": True},
                         presets.by_id(cfg.settings.presets))
    assert bank.ensure_variant(d, "angry")
    assert vs.synths                                     # OmniVoice read the mood take
    assert f"{voices.voice_key(d)}#angry" in cfg.settings.vs_voice_bank


def test_prepare_voice_makes_only_the_voice(win, monkeypatch):
    asked = []
    monkeypatch.setattr(win.bank, "prewarm", lambda d: asked.append("voice"))
    monkeypatch.setattr(win.bank, "variant", lambda d, m: asked.append(m) or "")
    win._preset_prepare("f-vampire-queen")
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
