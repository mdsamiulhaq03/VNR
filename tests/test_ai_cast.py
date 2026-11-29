"""AI casting (app/ai_cast.py, app/llm.py): never touches the network here, every
request is faked."""
import json
from pathlib import Path

import pytest

from app import ai_cast, llm, presets, profiles
from app.config import NARRATOR, Config, Settings
from app.game_scripts.renpy_script import CharDef, Script, ScriptLine


# ---------------------------------------------------------------- helpers
def make_script(cast: dict[str, tuple[str, list[str]]]) -> Script:
    s = Script()
    n = 0
    for tag, (name, lines) in cast.items():
        if tag:
            s.chars[tag] = CharDef(tag, name)
        for t in lines:
            n += 1
            s.lines.append(ScriptLine(tag, t, "a.rpy", n))
    return s


CAST = {
    "m": ("Mira", [f"Hmph, idiot number {i}." for i in range(12)] +
          ["Queen Seraphine is scary.", "I want your cock inside me."]),
    "q": ("Queen Seraphine", [f"Kneel before the throne, {i}." for i in range(8)]),
    "x": ("Extra", ["Hi.", "Bye."]),                       # too few lines
    "": ("", [f"Narration line {i}." for i in range(6)]),
}


def tag(n):
    return (n, "")


@pytest.fixture()
def cfg(tmp_path):
    c = Config(tmp_path / "s.json")
    c.settings.ai_cast = True
    return c


def female_ids(c, n=3):
    return [p["id"] for p in c.settings.presets if p["gender"] == "female"
            and "narration" not in (p.get("best_for") or [])][:n]


def male_id(c):
    return next(p["id"] for p in c.settings.presets if p["gender"] == "male"
                and "narration" not in (p.get("best_for") or []))


def reply_for(cast_items):
    return {"characters": cast_items}


# ---------------------------------------------------------------- collecting
def test_collect_counts_samples_and_mentions():
    chars = ai_cast.collect(make_script(CAST), tag, read_narrator=True)
    names = [c.name for c in chars]
    assert names[0] == "Mira" and "Queen Seraphine" in names and NARRATOR in names
    assert "Extra" not in names                            # fewer than MIN_LINES
    q = next(c for c in chars if c.name == "Queen Seraphine")
    assert q.lines == 8
    assert any("Mira:" in m for m in q.mentions)           # who talks about her


def test_explicit_lines_stay_off_the_online_service():
    mira = next(c for c in ai_cast.collect(make_script(CAST), tag, True) if c.name == "Mira")
    online, _ = ai_cast.sample_for(mira, online=True)
    local, _ = ai_cast.sample_for(mira, online=False)
    assert not any("cock" in t for t in online)
    assert any("cock" in t for t in local)                 # Ollama is on this PC


def test_request_carries_profile_and_user_preferences(cfg):
    rec = cfg.character("G", "Mira")
    profiles.set_user(rec, "personality", "Tsundere")
    rec["profile"]["description"] = {"value": "Childhood friend", "source": "ai"}
    chars = ai_cast.collect(make_script(CAST), tag, True)
    user = json.loads(ai_cast.build_request(chars[:1], ai_cast.catalogue(cfg.settings.presets),
                                            {"Mira": rec}, online=True))
    who = user["characters"][0]
    assert who["profile"]["fields"]["personality"] == "Tsundere"
    assert who["profile"]["set_by_user"] == ["personality"]
    assert who["profile"]["fields"]["description"] == "Childhood friend"


# ---------------------------------------------------------------- validation
def test_validate_drops_unknown_ids_roles_and_child_ages(cfg):
    ids = {p["id"] for p in cfg.settings.presets}
    good = female_ids(cfg, 1)[0]
    out = ai_cast.validate(reply_for([
        {"name": "mira", "gender": "Female", "age": "child", "role": "not a role",
         "voices": ["nope", good], "why": "x" * 500,
         "profile": {"personality": "Tsundere", "hacker": "no"}},
        {"name": "Somebody else", "gender": "male"},
    ]), ["Mira"], ids)
    r = out["Mira"]
    assert r["gender"] == "female" and r["age"] == "" and r["role"] == ""
    assert r["voices"] == [good] and len(r["why"]) <= 120
    assert r["profile"] == {"personality": "Tsundere"}
    assert "Somebody else" not in out


def test_new_voice_is_adult_and_complete():
    nv = ai_cast.validate_new_voice({"gender": "female", "age": "teenager", "pitch": "high",
                                     "accent": "British", "style": "Whisper",
                                     "category": "fantasy",
                                     "script": ["I am the queen of the night and you will "
                                                "listen to every word."]}, "female")
    assert nv["age"] == "young adult"                      # never a child or teen
    assert nv["pitch"] == "high pitch" and nv["accent"] == "british accent"
    assert nv["style"] == "whisper" and len(nv["script"]) == 3


# ---------------------------------------------------------------- choosing
def test_resolve_gives_unique_voices_most_lines_first(cfg):
    a, b, _c = female_ids(cfg)
    results = {"Mira": {"gender": "female", "age": "", "role": "", "voices": [a, b],
                        "why": "", "profile": {}, "new_voice": None},
               "Lea": {"gender": "female", "age": "", "role": "", "voices": [a],
                       "why": "", "profile": {}, "new_voice": None}}
    plan = ai_cast.resolve(results, {"Mira": 50, "Lea": 10}, cfg.settings.presets, {},
                           ["Mira", "Lea"])
    assert plan["Mira"]["preset"] == a                     # more lines: first choice
    assert plan["Lea"]["preset"] and plan["Lea"]["preset"] != a


def test_resolve_keeps_other_characters_voices(cfg):
    a, b, _c = female_ids(cfg)
    chars = {"Old": {"preset": a, "lines": 400}}
    plan = ai_cast.resolve({"Mira": {"gender": "female", "age": "", "role": "",
                                     "voices": [a, b], "why": "", "profile": {},
                                     "new_voice": None}},
                           {"Mira": 5}, cfg.settings.presets, chars, ["Mira"])
    assert plan["Mira"]["preset"] == b


def test_make_voice_unique_named_and_reads_the_script(cfg):
    spec = ai_cast.validate_new_voice({"gender": "female", "age": "middle-aged",
                                       "pitch": "low pitch", "accent": "",
                                       "category": "mature", "note": "icy queen",
                                       "script": ["Kneel before me, for the night belongs "
                                                  "to the Ashen Court and to me alone."]},
                                      "female")
    n = len(cfg.settings.presets)
    p = ai_cast.make_voice(cfg.settings, "G", "Seraphine", spec)
    assert len(cfg.settings.presets) == n + 1
    assert p["name"] == "Seraphine's voice" and p["ai_made"] and p["made_for"] == "G"
    assert p["age"] in ("young adult", "middle-aged", "elderly")
    assert presets.script_takes(p)[0].startswith("Kneel before me")
    from app import voices
    by = presets.by_id(cfg.settings.presets)
    keys = [voices.voice_key(voices.effective({"preset": q["id"]}, by))
            for q in cfg.settings.presets]
    assert len(keys) == len(set(keys))                     # a voice of its own


# ---------------------------------------------------------------- safety
def _results(cfg, names, game="G"):
    used = {r.get("preset") for r in cfg.characters(game).values()}
    pid = next(i for i in female_ids(cfg, 40) if i not in used)
    return {n: {"gender": "female", "age": "", "role": "tsundere", "voices": [pid],
                "why": "fits", "profile": {"personality": "Shy"}, "new_voice": None}
            for n in names}, pid


def test_apply_never_touches_heard_overridden_or_hand_picked(cfg):
    g = "G"
    heard = cfg.character(g, "Heard")
    heard["lines"] = 30
    own = cfg.character(g, "Own")
    own["voice_override"] = "vs:abc"
    hand = cfg.character(g, "Hand")
    hand["preset_auto"] = False
    keep = {n: cfg.character(g, n)["preset"] for n in ("Heard", "Hand")}
    results, pid = _results(cfg, ["Heard", "Own", "Hand", "New"])
    out = ai_cast.apply(cfg, g, results, {"Heard": 30, "Own": 9, "Hand": 9, "New": 9})
    assert out["cast"] == ["New"]
    chars = cfg.characters(g)
    assert chars["New"]["preset"] == pid and chars["New"]["ai_cast"]
    assert chars["New"]["unmet"]                           # hidden until they speak
    assert chars["Heard"]["preset"] == keep["Heard"]
    assert chars["Hand"]["preset"] == keep["Hand"]
    assert chars["Own"]["voice_override"] == "vs:abc"
    assert chars["Heard"]["ai_suggest"]["preset"] == pid   # a suggestion instead
    assert "Heard" in out["suggested"]


def test_user_gender_and_profile_preferences_win(cfg):
    g = "G"
    rec = cfg.character(g, "Kai")
    rec.update(gender="male", gender_auto=False)
    profiles.set_user(rec, "accent", "british accent")
    profiles.set_user(rec, "pitch", "low")
    mid = male_id(cfg)
    results = {"Kai": {"gender": "female", "age": "", "role": "", "voices":
                       female_ids(cfg, 1) + [mid], "why": "", "profile": {
                           "accent": "american", "personality": "Calm"}, "new_voice": None}}
    ai_cast.apply(cfg, g, results, {"Kai": 7})
    rec = cfg.characters(g)["Kai"]
    assert rec["gender"] == "male" and rec["preset"] == mid      # a male voice
    assert rec["accent"] == "british accent" and rec["pitch_override"] == "low pitch"
    assert profiles.value(rec, "accent") == "british accent"     # the user's field kept
    assert profiles.get(rec)["accent"]["source"] == "user"


# ---------------------------------------------------------------- one character
def test_recast_one_changes_nothing_until_applied(cfg, monkeypatch):
    g = "G"
    a, b, _c = female_ids(cfg)
    cfg.character(g, "Other")["preset"] = b
    rec = cfg.character(g, "Mira")
    rec["lines"] = 40
    before = dict(rec)
    other = dict(cfg.characters(g)["Other"])
    monkeypatch.setattr(llm, "chat_json", lambda p, s, u, timeout=None: reply_for([
        {"name": "Mira", "gender": "female", "voices": [b, a], "why": "sharp tongue"}]))
    info = ai_cast.CharInfo("Mira", 40, ["Hmph."])
    prop = ai_cast.recast_one(cfg, g, info)
    assert prop["preset"] == a                             # b belongs to Other
    assert cfg.characters(g)["Mira"] == before             # nothing changed yet
    ai_cast.apply_one(cfg, g, "Mira", prop)
    assert cfg.characters(g)["Mira"]["preset"] == a
    assert cfg.characters(g)["Mira"]["ai_why"] == "sharp tongue"
    assert cfg.characters(g)["Other"] == other             # only this character


def test_recast_one_regenerate_excludes_earlier_suggestions(cfg, monkeypatch):
    a, b, _c = female_ids(cfg)
    seen = {}

    def fake(p, system, user, timeout=None):
        seen["user"] = json.loads(user)
        return reply_for([{"name": "Mira", "gender": "female", "voices": [a, b]}])
    monkeypatch.setattr(llm, "chat_json", fake)
    prop = ai_cast.recast_one(cfg, "G", ai_cast.CharInfo("Mira", 9, ["x"]), exclude=[a])
    assert prop["preset"] == b
    assert seen["user"]["characters"][0]["do_not_suggest"] == [a]


def test_recast_one_can_create_a_voice_when_nothing_fits(cfg, monkeypatch):
    monkeypatch.setattr(llm, "chat_json", lambda p, s, u, timeout=None: reply_for([
        {"name": "Mira", "gender": "female", "voices": [], "new_voice": {
            "gender": "female", "age": "young adult", "pitch": "high pitch",
            "category": "personality", "note": "fiery",
            "script": ["Don't you dare look away from me when I am talking to you, idiot!"]}}]))
    n = len(cfg.settings.presets)
    prop = ai_cast.recast_one(cfg, "G", ai_cast.CharInfo("Mira", 9, ["x"]))
    assert prop["preset"] == "" and prop["new_voice"]
    assert len(cfg.settings.presets) == n                  # made only on Apply
    ai_cast.apply_one(cfg, "G", "Mira", prop)
    p = presets.by_id(cfg.settings.presets)[cfg.characters("G")["Mira"]["preset"]]
    assert p["ai_made"] and p["name"] == "Mira's voice"


# ---------------------------------------------------------------- providers
class FakeResp:
    def __init__(self, code, data, headers=None):
        self.status_code, self._data, self.headers = code, data, headers or {}

    def json(self):
        return self._data


def test_request_bodies_of_both_backends(monkeypatch):
    sent = []

    def post(url, json=None, headers=None, timeout=None):
        sent.append((url, json, headers))
        if "api/chat" in url:
            return FakeResp(200, {"message": {"content": '{"ok": true}'}})
        return FakeResp(200, {"choices": [{"message": {"content": '```json\n{"ok": 1}\n```'},
                                           "finish_reason": "stop"}]})
    import requests
    monkeypatch.setattr(requests, "post", post)
    assert llm.chat_json(llm.Provider("ollama", "http://x:1", "qwen3:4b"), "s", "u") == \
        {"ok": True}
    url, body, _h = sent[-1]
    assert url == "http://x:1/api/chat"
    assert body["format"] == "json" and body["think"] is False
    assert body["keep_alive"] == "30s" and body["stream"] is False
    assert llm.chat_json(llm.Provider("online", "http://g/v1", "m", "KEY"), "s", "u") == \
        {"ok": 1}
    url, body, headers = sent[-1]
    assert url == "http://g/v1/chat/completions"
    assert body["response_format"] == {"type": "json_object"}
    assert headers["Authorization"] == "Bearer KEY"


def test_error_kinds(monkeypatch):
    import requests
    monkeypatch.setattr(llm, "RETRIES", 0)

    def refused(*a, **k):
        raise requests.exceptions.ConnectionError()
    monkeypatch.setattr(requests, "post", refused)
    with pytest.raises(llm.LlmError) as e:
        llm.chat_json(llm.Provider("ollama", "http://x", "m"), "s", "u")
    assert e.value.kind == "not_running"
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp(404, {"error": "no"}))
    with pytest.raises(llm.LlmError) as e:
        llm.chat_json(llm.Provider("ollama", "http://x", "m"), "s", "u")
    assert e.value.kind == "no_model"
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp(401, {}))
    with pytest.raises(llm.LlmError) as e:
        llm.chat_json(llm.Provider("online", "http://x", "m", "k"), "s", "u")
    assert e.value.kind == "auth"
    with pytest.raises(llm.LlmError) as e:
        llm.chat_json(llm.Provider("online", "http://x", "m", ""), "s", "u")
    assert e.value.kind == "no_key"


def test_online_failure_falls_back_to_ollama(cfg, monkeypatch):
    asked = []

    def fake(p, system, user, timeout=None):
        asked.append(p.kind)
        if p.kind == "online":
            raise llm.LlmError("rate_limit", "busy")
        return reply_for([{"name": "Mira", "gender": "female",
                           "voices": female_ids(cfg, 1)}])
    monkeypatch.setattr(llm, "chat_json", fake)
    chars = ai_cast.collect(make_script(CAST), tag, False)
    results, label = ai_cast.ask_cast(cfg.settings, chars, cfg.settings.presets, {})
    assert asked[:2] == ["online", "ollama"] and "Mira" in results
    assert label.startswith("Ollama")
    cfg.settings.ai_fallback_ollama = False
    asked.clear()
    with pytest.raises(llm.LlmError):
        ai_cast.ask_cast(cfg.settings, chars, cfg.settings.presets, {})
    assert "ollama" not in asked


def test_provider_switch_keeps_each_providers_fields(monkeypatch):
    monkeypatch.setattr(llm, "env_key", lambda name="GEMINI_API_KEY": "")
    s = Settings()
    s.ai_online_key, s.ai_ollama_model = "K", "llama3:8b"
    s.ai_provider = "ollama"
    online, ollama = llm.providers(s)
    assert online.key == "K" and ollama.model == "llama3:8b"
    assert [p.kind for p in llm.chain(s)] == ["ollama"]
    s.ai_provider = "online"
    assert [p.kind for p in llm.chain(s)] == ["online", "ollama"]
    assert llm.providers(s)[1].model == "llama3:8b"


def test_env_file_key(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# comment\nGEMINI_API_KEY="abc123"\nOTHER=1\n', encoding="utf-8")
    assert llm.read_env_file(f)["GEMINI_API_KEY"] == "abc123"
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_env_files", lambda: [f])
    assert llm.env_key() == "abc123"
    monkeypatch.setenv("GEMINI_API_KEY", "fromenv")
    assert llm.env_key() == "fromenv"


def test_parse_json_tolerates_chatter():
    assert llm.parse_json('<think>hm</think> Sure! {"a": 1} done') == {"a": 1}
    with pytest.raises(llm.LlmError):
        llm.parse_json("no json here")


# ---------------------------------------------------------------- whole game + cache
def test_run_caches_and_force_asks_again(cfg, monkeypatch):
    calls = []

    def fake(p, system, user, timeout=None):
        calls.append(1)
        names = [c["name"] for c in json.loads(user)["characters"]]
        return reply_for([{"name": n, "gender": "female", "voices": female_ids(cfg, 1)}
                          for n in names])
    monkeypatch.setattr(llm, "chat_json", fake)
    sc = make_script(CAST)
    res, lines, label = ai_cast.run(cfg, "G", sc, tag)
    assert "Mira" in res and label and calls
    assert ai_cast.cache_path("G", Path(cfg.path).parent).exists()
    n = len(calls)
    res2, _l, label2 = ai_cast.run(cfg, "G", sc, tag)
    assert label2 == "cache" and len(calls) == n and res2 == res
    ai_cast.run(cfg, "G", sc, tag, force=True)
    assert len(calls) > n                                  # asked again


def test_failure_keeps_normal_casting(cfg, monkeypatch):
    def down(p, system, user, timeout=None):
        raise llm.LlmError("not_running", "Ollama isn't running")
    monkeypatch.setattr(llm, "chat_json", down)
    before = cfg.character("G", "Mira")["preset"]
    with pytest.raises(llm.LlmError):
        ai_cast.run(cfg, "G", make_script(CAST), tag)
    assert cfg.characters("G")["Mira"]["preset"] == before


def test_removed_voices_are_never_offered(cfg, monkeypatch):
    a = female_ids(cfg, 1)[0]
    cfg.remove_voice("G", a)
    seen = {}

    def fake(p, system, user, timeout=None):
        seen["ids"] = {v["id"] for v in json.loads(user)["voices"]}
        return reply_for([{"name": "Mira", "gender": "female", "voices": [a]}])
    monkeypatch.setattr(llm, "chat_json", fake)
    prop = ai_cast.recast_one(cfg, "G", ai_cast.CharInfo("Mira", 9, ["x"]))
    assert a not in seen["ids"] and prop["preset"] != a


def test_daily_free_tier_limit_is_not_retried_and_falls_back(monkeypatch):
    import requests
    calls = []

    class R(FakeResp):
        text = ('{"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",'
                ' "retryDelay": "58154s"}], "message": "Generate content requests per day '
                'limit exceeded"}}')

    def post(*a, **k):
        calls.append(1)
        return R(429, {"error": {"message": "quota"}})
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(llm.LlmError) as e:
        llm.chat_json(llm.Provider("online", "http://x", "m", "k"), "s", "u")
    assert e.value.kind == "rate_limit" and "daily" in str(e.value)
    assert len(calls) == 1                                  # no retry: it would only waste
    assert "rate_limit" in llm.FALLBACK_KINDS               # Ollama answers instead


# ---------------------------------------------------------------- a voice from the profile
MAY = ["Oh, you're back! I missed you so much today, you know that?",
       "Let's go to the festival together, it'll be so much fun, I promise!",
       "Hehe, you look cute when you blush like that. Don't hide it!",
       "I baked cookies this morning. They're a little burnt, but still tasty."]


def _may(cfg, g="G"):
    rec = cfg.character(g, "May")
    rec.update(gender="female")
    profiles.merge_ai(rec, {"personality": "Cheerful and affectionate",
                            "description": "A young adult, friendly and playful",
                            "story_role": "Love interest",
                            "speaking_style": "Energetic and warm",
                            "voice_direction": "Sweet and playful"}, lines=40)
    profiles.set_user(rec, "accent", "british accent")
    return rec


def test_design_from_profile_reads_the_profile_words(cfg):
    rec = _may(cfg)
    info = ai_cast.CharInfo("May", 40, MAY)
    d = ai_cast.design_from_profile(rec, "May", info)
    assert d["gender"] == "female" and d["accent"] == "british accent"
    assert d["pitch"] == "high pitch"                       # energetic, sweet, playful
    assert d["age"] == "young adult" and d["style"] == ""
    assert d["category"] == "lead-f"                        # love interest
    assert "Cheerful" in d["note"]
    takes = d["script"]
    assert len(takes) == 3 and takes[0].startswith("Oh, you're back!")    # her own lines
    assert all(len(t.split()) <= 45 for t in takes)
    older = {"profile": {"description": {"value": "A stern older queen with a deep voice",
                                         "source": "user"}}, "gender": "female"}
    d2 = ai_cast.design_from_profile(older, "Queen")
    assert d2["age"] == "middle-aged" and d2["pitch"] == "low pitch"
    assert d2["category"] == "support-f" and d2["script"] is None


def test_voice_from_profile_without_ai_makes_a_new_voice_on_apply(cfg, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("no request without AI")
    monkeypatch.setattr(llm, "chat_json", no_network)
    _may(cfg)
    n = len(cfg.settings.presets)
    prop = ai_cast.voice_from_profile(cfg, "G", ai_cast.CharInfo("May", 40, MAY), False)
    assert prop["preset"] == "" and prop["new_voice"]["accent"] == "british accent"
    assert len(cfg.settings.presets) == n                   # nothing made yet
    ai_cast.apply_one(cfg, "G", "May", prop)
    p = presets.by_id(cfg.settings.presets)[cfg.characters("G")["May"]["preset"]]
    assert p["name"] == "May's voice" and p["ai_made"] and p["accent"] == "british accent"
    assert p["pitch"] == "high pitch"
    assert presets.script_takes(p)[0].startswith("Oh, you're back!")


def test_voice_from_profile_with_ai_keeps_user_choices_and_own_lines(cfg, monkeypatch):
    rec = _may(cfg)
    profiles.set_user(rec, "pitch", "very high pitch")
    seen = {}

    def fake(p, system, user, timeout=None):
        seen["user"] = json.loads(user)
        return {"new_voice": {"gender": "female", "age": "teenager", "pitch": "low pitch",
                              "accent": "american", "category": "personality",
                              "note": "bubbly",
                              "script": ["Invented words that are long enough to count "
                                         "as a take for the voice here."]},
                "why": "bright and bubbly"}
    monkeypatch.setattr(llm, "chat_json", fake)
    prop = ai_cast.voice_from_profile(cfg, "G", ai_cast.CharInfo("May", 40, MAY), True)
    nv = prop["new_voice"]
    assert seen["user"]["profile"]["fields"]["voice_direction"] == "Sweet and playful"
    assert nv["accent"] == "british accent" and nv["pitch"] == "very high pitch"  # user's
    assert nv["age"] == "young adult"                       # never a teenager
    assert nv["script"][0].startswith("Oh, you're back!")   # her own words win
    assert prop["why"] == "bright and bubbly"
