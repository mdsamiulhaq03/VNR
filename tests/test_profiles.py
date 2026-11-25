"""Character profiles (app/profiles.py) and per-game voices (Config): no window."""
from app import profiles
from app.config import NARRATOR, Config


def test_new_characters_get_a_basic_profile_nothing_invented(tmp_path):
    c = Config(tmp_path / "s.json")
    assert profiles.get(c.character("G", "Mira")) == {}
    narr = profiles.get(c.character("G", NARRATOR))
    assert narr == {"story_role": {"value": "Narrator", "source": "ai"}}


def test_user_fields_survive_ai_analysis_and_regenerate():
    rec = {}
    profiles.set_user(rec, "personality", "Kuudere")
    changed = profiles.merge_ai(rec, {"personality": "Cheerful", "description": "A maid",
                                      "speaking_style": "Formal"}, lines=40)
    assert profiles.value(rec, "personality") == "Kuudere"        # the user's own
    assert set(changed) == {"description", "speaking_style"}
    profiles.clear_ai(rec)                                         # regenerate
    assert set(profiles.get(rec)) == {"personality"}
    profiles.merge_ai(rec, {"description": "A spy"}, lines=40)
    assert profiles.get(rec)["description"] == {"value": "A spy", "source": "ai"}


def test_automatic_analysis_keeps_existing_ai_fields_unless_regenerating():
    rec = {}
    profiles.merge_ai(rec, {"description": "First"}, lines=40)
    profiles.merge_ai(rec, {"description": "Second"}, lines=40, replace_ai=False)
    assert profiles.value(rec, "description") == "First"
    profiles.merge_ai(rec, {"description": "Second"}, lines=40, replace_ai=True)
    assert profiles.value(rec, "description") == "Second"


def test_few_lines_only_basic_fields():
    rec = {}
    profiles.merge_ai(rec, {"personality": "Yandere", "description": "A guard",
                            "notes": "invented"}, lines=2)
    assert set(profiles.get(rec)) == {"description"}


def test_editing_and_clearing_a_field():
    rec = {}
    profiles.set_user(rec, "notes", "  deep, slow  ")
    assert profiles.value(rec, "notes") == "deep, slow"
    profiles.set_user(rec, "notes", "")
    assert profiles.get(rec) == {}
    profiles.set_user(rec, "not_a_field", "x")
    assert profiles.get(rec) == {}


def test_profiles_saved_per_game_and_reloaded(tmp_path):
    c = Config(tmp_path / "s.json")
    profiles.set_user(c.character("Game A", "Mira"), "personality", "Shy")
    profiles.set_user(c.character("Game B", "Mira"), "personality", "Bold")
    c.save()
    c2 = Config(tmp_path / "s.json")
    assert profiles.value(c2.character("Game A", "Mira"), "personality") == "Shy"
    assert profiles.value(c2.character("Game B", "Mira"), "personality") == "Bold"


def test_profile_follows_rename_and_merge(tmp_path):
    c = Config(tmp_path / "s.json")
    profiles.set_user(c.character("G", "Mira"), "description", "Friend")
    c.rename_character("G", "Mira", "Mirabel")
    assert profiles.value(c.character("G", "Mirabel"), "description") == "Friend"
    c.character("G", "M1ra")
    profiles.set_user(c.characters("G")["M1ra"], "notes", "misread")
    c.merge_character("G", "M1ra", "Mirabel")           # Mirabel's own profile wins
    assert profiles.value(c.character("G", "Mirabel"), "description") == "Friend"


def test_old_records_and_odd_values_load_safely(tmp_path):
    import json
    path = tmp_path / "s.json"
    c = Config(path)
    c.character("G", "Old")
    c.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    data["voices"]["G"]["Old"]["profile"] = {"personality": "Shy", "description": 5,
                                             "junk": {"value": "x"}}
    data["voices"]["G"]["Older"] = {"gender": "female", "preset": "f-kuudere"}
    path.write_text(json.dumps(data), encoding="utf-8")
    c2 = Config(path)
    assert profiles.value(c2.character("G", "Old"), "personality") == "Shy"
    assert profiles.get(c2.character("G", "Older")) == {}
    assert "junk" not in profiles.get(c2.character("G", "Old"))


def test_search_text_and_prompt_shape():
    rec = {}
    profiles.set_user(rec, "personality", "Tsundere")
    profiles.merge_ai(rec, {"story_role": "Rival"}, lines=30)
    assert "tsundere" in profiles.search_text(rec) and "rival" in profiles.search_text(rec)
    assert profiles.for_prompt(rec) == {"fields": {"personality": "Tsundere",
                                                   "story_role": "Rival"},
                                        "set_by_user": ["personality"]}


# ---------------------------------------------------------------- per-game voices
def test_rename_a_voice_for_one_game_only(tmp_path):
    c = Config(tmp_path / "s.json")
    pid = c.settings.presets[0]["id"]
    own = c.settings.presets[0]["name"]
    c.set_voice_name("Game A", pid, "Aunt Mae")
    assert c.voice_name("Game A", pid) == "Aunt Mae"
    assert c.voice_name("Game B", pid) == own
    assert c.settings.presets[0]["name"] == own           # the voice itself unchanged
    c.set_voice_name("Game A", pid, "")                   # back to its own name
    assert c.voice_name("Game A", pid) == own
    assert "voice_names" not in c.game_info("Game A")


def test_remove_a_voice_from_one_game_only(tmp_path):
    c = Config(tmp_path / "s.json")
    a = c.character("Game A", "Mira")
    pid = a["preset"]
    b = c.character("Game B", "Lea")
    b["preset"] = pid
    users = c.remove_voice("Game A", pid)
    assert users == ["Mira"]                               # the caller re-casts her
    assert pid not in {p["id"] for p in c.game_presets("Game A")}
    assert pid in {p["id"] for p in c.game_presets("Game B")}
    assert pid in {p["id"] for p in c.settings.presets}    # still in the app
    assert c.characters("Game B")["Lea"]["preset"] == pid
    new = c.character("Game A", "Newcomer")
    assert new["preset"] != pid                            # not offered here any more
    c.restore_voice("Game A", pid)
    assert pid in {p["id"] for p in c.game_presets("Game A")}
    assert "removed_voices" not in c.game_info("Game A")
