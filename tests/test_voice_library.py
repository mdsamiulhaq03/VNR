"""The female voice-casting studio: 20 new personalities, five female groups, favourites,
filters, honest about what can and can't sound different."""
import json

from app import presets, voices
from app.config import Config
from app.speech_queue import Line, _voice_speed

NEW = ["f-aria", "f-momo", "f-clara", "f-isabella", "f-lilith", "f-mia", "f-morgana",
       "f-roxy", "f-kaede", "f-eleanor", "f-miriam", "f-victoria", "f-shiori", "f-akane",
       "f-nyx", "f-lucrezia", "f-hikari", "f-jess", "f-karin", "f-celeste"]


def test_twenty_new_profiles_with_everything_a_profile_needs():
    by = presets.by_id(presets.defaults())
    for pid in NEW:
        p = by[pid]
        assert p["gender"] == "female" and p["age"] in voices.ADULT_AGES
        assert p["note"] and p["texture"] and p["best_for"]
        assert 0.85 <= p["speed"] <= 1.15
        assert p["vibe"] in presets.VIBE_SAMPLES                   # a preview line
        assert presets.category_of(p) in ("romantic", "seductive", "mature", "mysterious",
                                          "playful")
    groups = {presets.category_of(by[pid]) for pid in NEW}
    assert len(groups) == 5 and all(sum(presets.category_of(by[p]) == g for p in NEW) == 4
                                    for g in groups)


def test_no_two_voices_claim_to_differ_when_they_cant():
    assert presets.distinct_problems(presets.defaults()) == []
    twin = dict(presets.by_id(presets.defaults())["f-aria"], id="u-x", name="Copy", seed=1)
    assert presets.distinct_problems(presets.defaults() + [twin]) == [
        "Copy has the same design as Aria: only the seed differs"]


def test_new_voices_reach_old_settings_once_and_nobody_is_recast(tmp_path):
    p = tmp_path / "s.json"
    old = [x for x in presets.defaults() if x["id"] not in NEW]
    for x in old:
        x["category"] = {"romantic": "sweet", "playful": "energetic",
                         "mysterious": "cool"}.get(x["category"], x["category"])
    p.write_text(json.dumps({
        "presets": old, "presets_version": presets.PRESETS_VERSION,
        "preset_defaults_seen": [x["id"] for x in old],
        "voices": {"Eden": {"Mila": {"gender": "female", "preset": "f-sakura"}}},
        "hooks": {}}), "utf-8")
    s = Config(p).settings
    ids = [x["id"] for x in s.presets]
    assert all(ids.count(pid) == 1 for pid in NEW)                 # added, once
    assert s.voices["Eden"]["Mila"]["preset"] == "f-sakura"         # nobody re-cast
    cats = {x["id"]: x["category"] for x in s.presets}
    assert cats["f-sakura"] == "romantic" and cats["f-zoe"] == "playful"   # regrouped
    assert cats["f-eve"] == "mysterious"


def test_voice_speed_is_the_voices_own_pace():
    by = presets.by_id(presets.defaults())
    d = voices.effective({"preset": "f-lilith"}, by)
    assert d["speed"] == 0.9
    assert voices.voice_key(d) == voices.voice_key({k: v for k, v in d.items()
                                                    if k != "speed"})   # same clone
    assert _voice_speed(Line("G", "Lilith", "Hi.", {}, "en", d)) == 0.9
    assert _voice_speed(Line("G", "X", "Hi.", {}, "en", {})) == 1.0


def test_old_voices_keep_their_delivery():
    by = presets.by_id(presets.defaults())
    assert by["f-sakura"]["vibe"] == "sweet" and by["f-lily"]["vibe"] == "shy"
    assert by["f-eve"]["vibe"] == "cool" and by["f-zoe"]["vibe"] == "energetic"
    assert presets.category_of({"category": "sweet"}) == "romantic"   # a saved old key


def test_studio_filters_search_favourites_and_use_for(win, monkeypatch):
    v = win.presets_view
    win._reload_presets()
    v.set_filter("mysterious")
    shown = {v.md.list.item(i).data(0x0100) for i in range(v.md.list.count())
             if not v.md.list.item(i).isHidden() and v.md.list.item(i).data(0x0100)}
    assert "f-akane" in shown and "f-aria" not in shown
    v.set_filter("all")
    v.md.search.setText("tsundere")
    shown = {v.md.list.item(i).data(0x0100) for i in range(v.md.list.count())
             if not v.md.list.item(i).isHidden() and v.md.list.item(i).data(0x0100)}
    assert "f-akane" in shown
    v.md.search.setText("")
    win._preset_favorite("f-nyx", True)
    assert "f-nyx" in win.cfg.settings.favorite_presets
    v.set_filter("fav")
    shown = {v.md.list.item(i).data(0x0100) for i in range(v.md.list.count())
             if not v.md.list.item(i).isHidden() and v.md.list.item(i).data(0x0100)}
    assert shown == {"f-nyx"}
    v.set_filter("all")
    win._preset_favorite("f-nyx", False)
    win.cfg.character(win.game, "Mila").update(speed=1.2, volume=0.8)
    monkeypatch.setattr(win, "_preview", lambda n: None)
    win._char_voice("Mila", "preset:f-lilith")                       # "Use for… Mila"
    rec = win.cfg.character(win.game, "Mila")
    assert rec["preset"] == "f-lilith" and rec["speed"] == 1.2 and rec["volume"] == 0.8


def test_details_panel_is_honest(win):
    win._reload_presets()
    v = win.presets_view
    v.md.select("f-morgana")
    card = v.md.detail("f-morgana")
    assert "Dominant woman" in card.lbl_personality.text()
    assert "Lena" in card.lbl_close.text()                 # one setting apart: says so
    assert "VoiceStudio" in card.lbl_backend.text()
    assert card.lbl_sample.text().startswith("Sample:")


def test_preview_is_one_request(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win._preset_preview("f-akane")
    assert len(said) == 1 and said[0].design["vibe"] == "tsundere"
    assert said[0].design["speed"] == 1.05


def test_measured_look_alikes_are_named():
    by = presets.by_id(presets.defaults())
    assert "Emily" in presets.close_to(by["f-mei"], presets.defaults())
    assert "Ruby" in presets.close_to(by["f-scarlett"], presets.defaults())
