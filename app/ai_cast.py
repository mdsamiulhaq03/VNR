"""AI casting: a language model reads each character's lines (and their profile) and picks
the voice that fits them, or describes a new voice when none does.

Flow (Ren'Py games, the script is known):
  collect()  -> who speaks, how much, sample lines, lines that mention them
  ask_cast() -> the model's picks (app/llm.py: online, falling back to Ollama)
  resolve()  -> unique voices: the characters with the most lines choose first
  apply()    -> writes the records, only where that's safe (see eligible())

Safety: automatic casting never changes a voice the user picked (voice_override, or a
preset picked by hand: preset_auto False) or a character already heard (their voice is
familiar); those get a suggestion (rec["ai_suggest"]) instead. Recasting one character
(recast_one / apply_one) only ever changes that character, and only when the user applies.
Ages are always adult. Nothing here runs unless settings.ai_cast is on.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import applog, llm, profiles
from . import presets as presets_mod
from . import voices
from .config import NARRATOR, config_dir

MIN_LINES = 5            # characters with fewer script lines aren't worth a request
SAMPLES = 25             # sample lines per character
MENTIONS = 4             # lines by others that mention them ("Mom", "Your Majesty")
MAX_LINE = 220           # characters per sample line
BATCH_ONLINE = 5        # Gemini's free tier refuses big requests (503 / 429), measured
BATCH_OLLAMA = 6

# Explicit lines are left out of what goes to an online service (Ollama gets them all).
_EXPLICIT = re.compile(
    r"\b(?:fuck\w*|cock\w*|dick\w*|puss(?:y|ies)|cunt\w*|cum\w*|cumming|orgasm\w*|"
    r"clit\w*|nipple\w*|tits?|titties|boob\w*|breasts?|naked|nude|sex\w*|horny|aroused|"
    r"moan\w*|thrust\w*|lick\w*|suck\w*|spank\w*|wet|hard(?:er)?\s+for|inside\s+me|"
    r"panties|bra|strip\w*|blowjob|handjob|anal|slut\w*|whore\w*|bitch\w*|rape\w*)\b",
    re.I)


def is_explicit(text: str) -> bool:
    if _EXPLICIT.search(text or ""):
        return True
    try:
        from . import emotion
        d = emotion.parse(text)
        return d.variant in ("aroused", "seductive") or d.mood in ("climax", "aroused")
    except Exception:
        return False


@dataclass
class CharInfo:
    name: str
    lines: int
    samples: list[str] = field(default_factory=list)
    mentions: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    t = re.sub(r"\{[^}]*\}", "", text or "")              # Ren'Py text tags
    t = re.sub(r"\s+", " ", t).strip()
    return t[:MAX_LINE]


def _spread(items: list[str], n: int) -> list[str]:
    """n items spread over the whole list (beginning, middle and end of the story)."""
    if len(items) <= n:
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def collect(script, speaker_tag, read_narrator: bool, min_lines: int = MIN_LINES,
            only: set[str] | None = None) -> list[CharInfo]:
    """The characters worth casting, most lines first."""
    from .voice_prep import lines_by_speaker
    texts, _ids = lines_by_speaker(script, speaker_tag, read_narrator)
    out = []
    for name, items in texts.items():
        if only is not None and name not in only:
            continue
        if len(items) < min_lines and not (only and name in only):
            continue
        lines = [t for t in (_clean(x) for x, _h in items) if len(t) > 1]
        out.append(CharInfo(name, len(items), lines))
    out.sort(key=lambda c: (-c.lines, c.name))
    # Lines by others that mention a character: clues like "Mom" or "Your Majesty".
    names = [c.name for c in out if c.name != NARRATOR and len(c.name) >= 2]
    if names:
        rx = re.compile(r"\b(" + "|".join(re.escape(n) for n in
                                          sorted(names, key=len, reverse=True)) + r")\b")
        by = {c.name: c for c in out}
        for speaker, items in texts.items():
            for text, _h in items:
                for m in set(rx.findall(text)):
                    c = by.get(m)
                    if c and m != speaker and len(c.mentions) < MENTIONS * 6:
                        c.mentions.append(f"{'Narration' if speaker == NARRATOR else speaker}:"
                                          f" {_clean(text)}")
        for c in out:
            c.mentions = _spread(c.mentions, MENTIONS)
    return out


def sample_for(c: CharInfo, online: bool, n: int = SAMPLES) -> tuple[list[str], list[str]]:
    """(samples, mentions) as sent: explicit lines left out for an online service."""
    lines, mentions = c.samples, c.mentions
    if online:
        lines = [t for t in lines if not is_explicit(t)]
        mentions = [t for t in mentions if not is_explicit(t)]
    return _spread(lines, n), mentions


# ---------------------------------------------------------------- the request
SYSTEM = (
    "You are the casting director for an adult visual novel voice-over. All characters "
    "are adults. For each character you get their lines, lines that mention them and "
    "their profile. Choose the voices from the catalogue that fit them best (g: f = "
    "female, m = male), judging by "
    "gender, age, personality, role and how they talk. Profile fields listed in "
    "'set_by_user' are the user's own instructions: they always win. Voices marked "
    "\"taken\" already belong to another character: avoid them. If no voice in the "
    "catalogue fits a character well, describe a new voice for them in 'new_voice'. "
    "Only state profile traits the dialogue shows; leave a field empty when unsure. "
    "Answer with JSON only.")

FORMAT = {
    "characters": [{
        "name": "exactly as given",
        "gender": "female | male | unknown",
        "age": "young adult | middle-aged | elderly",
        "role": "one of the allowed roles, or empty",
        "voices": ["best voice id", "second", "third"],
        "why": "at most 12 words",
        "profile": {"personality": "", "description": "", "story_role": "",
                    "speaking_style": "", "voice_direction": ""},
        "new_voice": None,
    }],
    "new_voice_format": {
        "gender": "female | male", "age": "young adult | middle-aged | elderly",
        "pitch": "|".join(voices.PITCHES), "accent": "one of the accents or empty",
        "style": "empty or whisper", "note": "personality in a few words",
        "category": "|".join(c["key"] for c in presets_mod.CATEGORIES),
        "script": ["three takes of 25-45 words each, written as this character speaking, "
                   "in their own way of talking"],
    },
}


def catalogue(presets: list[dict], names: dict[str, str] | None = None,
              taken: set[str] = frozenset()) -> list[dict]:
    names = names or {}
    out = []
    for p in presets:
        # Compact (the free online tiers refuse long requests): short keys, no lists.
        e = {"id": p["id"], "name": names.get(p["id"]) or p.get("name", ""),
             "g": (p.get("gender") or "")[:1],
             "voice": ", ".join(x for x in (p.get("age", ""),
                                            (p.get("pitch") or "").replace(" pitch", ""),
                                            (p.get("accent") or "").replace(" accent", ""))
                                if x),
             "note": (p.get("note") or "")[:70], "group": presets_mod.category_of(p)}
        if p.get("style"):
            e["style"] = p["style"]
        if voices.is_narrator_voice(p):
            e["narrator_only"] = True
        if p["id"] in taken:
            e["taken"] = True
        out.append(e)
    return out


def build_request(chars: list[CharInfo], cat: list[dict], recs: dict[str, dict],
                  online: bool, exclude: dict[str, list[str]] | None = None) -> str:
    people = []
    for c in chars:
        samples, mentions = sample_for(c, online)
        rec = recs.get(c.name) or {}
        e = {"name": c.name, "lines_in_script": c.lines, "lines": samples,
             "mentioned_by_others": mentions, "profile": profiles.for_prompt(rec)}
        if c.name == NARRATOR:
            e["note"] = "This is the narrator: use a narrator_only voice."
        if rec.get("gender_auto") is False and rec.get("gender") in ("female", "male"):
            e["gender_set_by_user"] = rec["gender"]
        if exclude and exclude.get(c.name):
            e["do_not_suggest"] = exclude[c.name]
        people.append(e)
    return json.dumps({"voices": cat, "allowed_roles": presets_mod.ROLES,
                       "accents": voices.ACCENTS, "characters": people,
                       "reply_format": FORMAT}, ensure_ascii=False)


# ---------------------------------------------------------------- validation
def _one_of(v, allowed: list[str], default: str = "") -> str:
    s = str(v or "").strip().lower()
    for a in allowed:
        if s == a.lower():
            return a
    return default


def _accent(v) -> str:
    s = str(v or "").strip().lower()
    if not s:
        return ""
    if not s.endswith(" accent"):
        s += " accent"
    return _one_of(s, voices.ACCENTS)


def _pitch(v) -> str:
    s = str(v or "").strip().lower()
    if s and not s.endswith(" pitch"):
        s += " pitch"
    return _one_of(s, voices.PITCHES)


def validate_new_voice(v, gender: str) -> dict | None:
    if not isinstance(v, dict):
        return None
    g = _one_of(v.get("gender"), ["female", "male"], gender if gender in ("female", "male")
                else "")
    if not g:
        return None
    takes = v.get("script")
    if isinstance(takes, str):
        takes = [takes]
    takes = [re.sub(r"\s+", " ", str(t)).strip()[:400] for t in (takes or [])
             if isinstance(t, str) and len(str(t).split()) >= 8]
    while takes and len(takes) < 3:
        takes.append(takes[-1])
    cat = _one_of(v.get("category"), [c["key"] for c in presets_mod.CATEGORIES])
    if g == "male":
        cat = "male"
    elif cat in ("", "male"):
        cat = "personality"
    return {"gender": g,
            "age": _one_of(v.get("age"), voices.ADULT_AGES, "young adult"),   # adults only
            "pitch": _pitch(v.get("pitch")) or "moderate pitch",
            "accent": _accent(v.get("accent")),
            "style": "whisper" if str(v.get("style") or "").strip().lower() == "whisper"
            else "",
            "note": str(v.get("note") or "").strip()[:120],
            "category": cat,
            "script": takes[:3] if len(takes) >= 3 else None}


def validate(reply: dict, asked: list[str], preset_ids: set[str]) -> dict[str, dict]:
    """{name: result} for the characters that were asked about (anything else, unknown
    ids, roles or non-adult ages are dropped)."""
    out: dict[str, dict] = {}
    items = reply.get("characters") if isinstance(reply, dict) else None
    if isinstance(items, dict):                    # {"Name": {...}} also accepted
        items = [dict(v, name=k) for k, v in items.items() if isinstance(v, dict)]
    lower = {a.lower(): a for a in asked}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        name = lower.get(str(it.get("name") or "").strip().lower())
        if not name or name in out:
            continue
        gender = _one_of(it.get("gender"), ["female", "male", "unknown"], "unknown")
        ids = it.get("voices") or it.get("presets") or []
        if isinstance(ids, str):
            ids = [ids]
        ids = [i for i in dict.fromkeys(str(x).strip() for x in ids) if i in preset_ids][:3]
        prof = it.get("profile") if isinstance(it.get("profile"), dict) else {}
        out[name] = {
            "gender": gender,
            "age": _one_of(it.get("age"), voices.ADULT_AGES, ""),
            "role": _one_of(it.get("role"), presets_mod.ROLES, ""),
            "voices": ids,
            "why": re.sub(r"\s+", " ", str(it.get("why") or "")).strip()[:120],
            "profile": {k: str(v).strip()[:profiles.MAX_LEN] for k, v in prof.items()
                        if k in profiles.KEYS and isinstance(v, (str, int, float))
                        and str(v).strip()},
            "new_voice": validate_new_voice(it.get("new_voice"), gender),
        }
    return out


# ---------------------------------------------------------------- asking
def ask_cast(settings, chars: list[CharInfo], presets: list[dict], recs: dict[str, dict],
             names: dict[str, str] | None = None, taken: set[str] = frozenset(),
             exclude: dict[str, list[str]] | None = None,
             on_progress=None) -> tuple[dict[str, dict], str]:
    """The model's picks for these characters, in batches. Returns ({name: result},
    the provider label that answered last). Batches that fail are left out (those
    characters keep the normal casting); raises LlmError only when nothing worked.
    on_progress(done, total, label) is called after every batch (answered or not)."""
    if not chars:
        return {}, ""
    cat = catalogue(presets, names, taken)
    ids = {p["id"] for p in presets}
    results: dict[str, dict] = {}
    label, last_err = "", None
    online_first = settings.ai_provider != "ollama"
    size = BATCH_ONLINE if online_first else BATCH_OLLAMA
    queue = [chars[i:i + size] for i in range(0, len(chars), size)]
    total, done = len(chars), 0

    def tell():
        if on_progress is not None:
            try:
                on_progress(done, total, label)
            except Exception:                   # (the window went away)
                pass
    while queue:
        batch = queue.pop(0)
        asked = [c.name for c in batch]
        try:
            reply, p = _ask_batch(settings, batch, cat, recs, exclude)
        except llm.LlmError as e:
            last_err = e
            if e.kind in ("bad_json", "blocked") and len(batch) > 1:   # smaller: try again
                half = len(batch) // 2
                queue[:0] = [batch[:half], batch[half:]]
            else:
                done += len(batch)                 # (given up on: they keep their voice)
                tell()
            continue
        label = p.label
        results.update(validate(reply, asked, ids))
        done += len(batch)
        tell()
    if not results and last_err is not None:
        raise last_err
    return results, label


def _ask_batch(settings, batch, cat, recs, exclude):
    """One batch: online gets the filtered sample, Ollama (first or as the fallback) the
    full one. Ollama batches stay small (a 4B model loses track of long replies)."""
    last = None
    for p in llm.chain(settings):
        parts = [batch] if p.kind == "online" or len(batch) <= BATCH_OLLAMA else \
            [batch[i:i + BATCH_OLLAMA] for i in range(0, len(batch), BATCH_OLLAMA)]
        try:
            merged: dict = {"characters": []}
            for part in parts:
                user = build_request(part, cat, recs, p.kind == "online", exclude)
                t0 = time.monotonic()
                reply = llm.chat_json(p, SYSTEM, user)
                applog.log("app", f"AI casting: {len(part)} character(s) answered by "
                                  f"{p.label} in {time.monotonic() - t0:.1f} s")
                got = reply.get("characters") if isinstance(reply, dict) else None
                if isinstance(got, dict):
                    got = [dict(v, name=k) for k, v in got.items() if isinstance(v, dict)]
                merged["characters"] += got or []
            return merged, p
        except llm.LlmError as e:
            last = e
            applog.log("app", f"AI casting: {p.label} failed ({e.kind}: {e})")
            if p.kind == "online" and e.kind not in llm.FALLBACK_KINDS:
                break
    raise last or llm.LlmError("network", "no AI provider")


# ---------------------------------------------------------------- choosing
def eligible(rec: dict | None) -> bool:
    """Automatic casting may set this character's voice: no voice of their own, no
    preset picked by hand, and not heard yet."""
    if rec is None:
        return True
    if rec.get("voice_override") or rec.get("preset_auto") is False:
        return False
    return bool(rec.get("unmet")) or int(rec.get("lines", 0) or 0) == 0


def _fits(p: dict, gender: str, narrator: bool) -> bool:
    """Narrator voices are for the narrator only (any gender); everyone else gets a
    voice of their gender."""
    if narrator:
        return voices.is_narrator_voice(p)
    if voices.is_narrator_voice(p):
        return False
    return gender not in ("female", "male") or p.get("gender") == gender


def resolve(results: dict[str, dict], lines: dict[str, int], presets: list[dict],
            chars: dict[str, dict], targets: list[str]) -> dict[str, dict]:
    """A unique voice for each target: characters with the most lines choose first.
    {name: {"preset": id or "", "new_voice": spec or None, "gender", "role", "why"}}.
    Voices held by characters that aren't targets stay theirs."""
    by_id = presets_mod.by_id(presets)
    held = {r.get("preset") for n, r in chars.items()
            if n not in targets and r.get("preset") and not r.get("voice_override")}
    out: dict[str, dict] = {}
    order = sorted(targets, key=lambda n: (-int(lines.get(n, 0)), n))
    for name in order:
        res = results.get(name)
        if not res:
            continue
        rec = chars.get(name) or {}
        gender = rec.get("gender") if rec.get("gender_auto") is False else res["gender"]
        if gender not in ("female", "male"):
            gender = res["gender"] if res["gender"] in ("female", "male") else \
                (rec.get("gender") or "unknown")
        narrator = name == NARRATOR
        pick = ""
        for pid in res["voices"]:
            p = by_id.get(pid)
            if p and pid not in held and _fits(p, gender, narrator):
                pick = pid
                break
        spec = None
        if not pick and res.get("new_voice") and res["new_voice"].get("script") \
                and not narrator:
            spec = dict(res["new_voice"])
            if gender in ("female", "male"):
                spec["gender"] = gender
                if gender == "male":
                    spec["category"] = "male"
        if not pick and not spec:
            others = {k: v for k, v in chars.items() if k != name}
            others.update({k: {"preset": v["preset"]} for k, v in out.items() if v["preset"]})
            pick = voices.pick_preset(gender if gender in ("female", "male") else "unknown",
                                      others, presets, res.get("role", ""), narrator=narrator)
        if pick:
            held.add(pick)
        out[name] = {"preset": pick, "new_voice": spec, "gender": gender,
                     "role": res.get("role", ""), "why": res.get("why", ""),
                     "profile": res.get("profile") or {}, "age": res.get("age", "")}
    return out


def make_voice(settings, game: str, name: str, spec: dict) -> dict:
    """A new voice for one character, from the model's description. Unique (its key
    differs from every other voice), adult, named after the character; it reads the
    model's script, so the clone copies that delivery."""
    p = presets_mod.new_preset(spec["gender"])
    p.update({k: spec[k] for k in ("age", "pitch", "accent", "style", "note", "category")})
    if p["age"] not in voices.ADULT_AGES:
        p["age"] = "young adult"
    p["vibe"] = ""
    p["texture"] = spec.get("note", "")
    p["best_for"] = presets_mod.CATEGORY[presets_mod.category_of(p)]["best_for"]
    if spec.get("script"):
        p["script"] = list(spec["script"])
    shown = "the narrator" if name == NARRATOR else name
    p["name"] = f"{shown[:1].upper()}{shown[1:]}'s voice"
    p["made_for"] = game
    p["ai_made"] = True
    by_id = presets_mod.by_id(settings.presets)
    keys = {voices.voice_key(voices.effective({"preset": q["id"]}, by_id))
            for q in settings.presets}
    seeds = {q.get("seed") for q in settings.presets}
    for _ in range(50):
        p["seed"] = voices.fresh_seed(seeds)
        k = voices.voice_key(voices.effective({"preset": p["id"]}, {**by_id, p["id"]: p}))
        if k not in keys:
            break
        seeds.add(p["seed"])
    settings.presets.append(p)
    return p


def _apply_preferences(rec: dict) -> None:
    """The user's own profile accent / pitch win over any voice's."""
    prefs = profiles.user_preferences(rec)
    acc = _accent(prefs.get("accent"))
    if acc:
        rec["accent"] = acc
    pitch = _pitch(prefs.get("pitch"))
    if pitch:
        rec["pitch_override"] = pitch


def assign(cfg, game: str, name: str, a: dict, replace_ai_profile: bool = False) -> dict:
    """Write one resolved pick into the record (a new voice is made here)."""
    rec = cfg.character(game, name)
    pid = a.get("preset") or ""
    if not pid and a.get("new_voice"):
        pid = make_voice(cfg.settings, game, name, a["new_voice"])["id"]
    if not pid:
        return rec
    rec["preset"] = pid
    rec["voice_override"] = ""
    rec["preset_auto"] = True
    rec["ai_cast"] = True
    rec["ai_why"] = a.get("why", "")
    rec.pop("ai_suggest", None)
    if rec.get("gender_auto", True) and a.get("gender") in ("female", "male"):
        rec["gender"] = a["gender"]
    if a.get("role"):
        rec["role"] = a["role"]
    for k in ("accent", "pitch_override", "age_override"):
        rec.pop(k, None)                    # the new voice as designed…
    _apply_preferences(rec)                 # …plus what the user asked for
    profiles.merge_ai(rec, a.get("profile") or {}, int(rec.get("lines", 0) or 0) or None,
                      replace_ai=replace_ai_profile)
    return rec


def apply(cfg, game: str, results: dict[str, dict], lines: dict[str, int]) -> dict:
    """Automatic casting: voices for the characters it's safe to change, suggestions for
    the rest. Returns {"cast": [names], "suggested": [names], "new_voices": [ids]}."""
    chars = cfg.characters(game)
    targets = [n for n in results if eligible(chars.get(n))]
    plan = resolve(results, lines, cfg.game_presets(game), chars, targets)
    before = {p["id"] for p in cfg.settings.presets}
    cast = []
    for name, a in plan.items():
        new = name not in chars
        rec = assign(cfg, game, name, a)
        if new:
            rec["unmet"] = True             # hidden on the Cast until their first line
        cast.append(name)
    suggested = []
    by_id = presets_mod.by_id(cfg.game_presets(game))
    for name, res in results.items():
        if name in plan or name not in chars:
            continue
        rec = chars[name]
        profiles.merge_ai(rec, res.get("profile") or {}, int(rec.get("lines", 0) or 0) or None,
                          replace_ai=False)
        if rec.get("voice_override") and rec.get("preset_auto") is False:
            continue
        best = next((pid for pid in res["voices"] if pid in by_id), "")
        if best and best != rec.get("preset"):
            rec["ai_suggest"] = {"preset": best, "why": res.get("why", "")}
            suggested.append(name)
    cfg.save()
    return {"cast": cast, "suggested": suggested,
            "new_voices": [p["id"] for p in cfg.settings.presets if p["id"] not in before]}


# ---------------------------------------------------------------- one character
def recast_one(cfg, game: str, info: CharInfo, exclude: list[str] = ()) -> dict:
    """Ask for a fresh pick for one character (never cached). Returns the proposal
    {"preset", "new_voice", "gender", "age", "role", "why", "profile"}; nothing is
    changed until apply_one(). Raises LlmError."""
    chars = cfg.characters(game)
    presets = cfg.game_presets(game)
    taken = {r.get("preset") for n, r in chars.items()
             if n != info.name and r.get("preset") and not r.get("voice_override")}
    results, _label = ask_cast(cfg.settings, [info], presets, chars,
                               cfg.voice_names(game), taken,
                               {info.name: list(exclude)} if exclude else None)
    res = results.get(info.name)
    if not res:
        raise llm.LlmError("bad_json", "the model didn't answer for this character")
    res = dict(res, voices=[v for v in res["voices"] if v not in set(exclude)])
    plan = resolve({info.name: res}, {info.name: info.lines}, presets, chars, [info.name])
    out = plan.get(info.name) or {}
    if not out.get("preset") and not out.get("new_voice"):
        raise llm.LlmError("bad_json", "no voice fits and the model didn't describe one")
    return out


def apply_one(cfg, game: str, name: str, proposal: dict) -> dict:
    """The user applied a proposal: only this character changes."""
    rec = assign(cfg, game, name, proposal, replace_ai_profile=True)
    cfg.save()
    return rec


# ---------------------------------------------------------------- a voice from the profile
# Words in a profile -> the voice design (used when the model isn't asked or can't answer).
_P_VLOW = re.compile(r"\b(very deep|booming|bass)\b", re.I)
_P_LOW = re.compile(r"\b(deep|low|husky|sultry|gruff|smoky|throaty|rough|cold|stern|"
                    r"commanding|authoritative|mature|dark|menacing|calm|sensual)\b", re.I)
_P_HIGH = re.compile(r"\b(high|bright|cheerful|energetic|bubbly|sweet|playful|cute|"
                     r"genki|excitable|lively|perky|chirpy|girlish|squeaky|bouncy)\b", re.I)
_P_VHIGH = re.compile(r"\b(very high|squeaky|shrill)\b", re.I)
_P_MIDDLE = re.compile(r"\b(older|mature|middle[- ]aged|mother|mom|father|dad|queen|king|"
                       r"boss|teacher|professor|matron|veteran|in her forties|in his "
                       r"forties|milf)\b", re.I)
_P_OLD = re.compile(r"\b(elderly|old (?:woman|man|lady)|grand(?:mother|father|ma|pa)|aged|"
                    r"ancient|crone)\b", re.I)
_P_WHISPER = re.compile(r"\bwhisper", re.I)
_P_CATEGORY = [
    ("fantasy", r"\b(elf|elven|demon|succubus|vampire|witch|angel|goddess|mage|dragon|"
                r"monster|fairy|spirit|magic)\w*"),
    ("seductive", r"\b(seductive|sultry|flirt\w*|temptress|lover|love interest|girlfriend|"
                  r"sensual|romantic|alluring|femme fatale)"),
    ("mature", r"\b(mature|elegant|refined|queen|noble\w*|boss|mistress|teacher|mother|"
               r"older|onee)"),
    ("npc", r"\b(shopkeeper|receptionist|merchant|innkeeper|barmaid|maid|nurse|villager|"
            r"clerk|waitress)"),
]


def _profile_text(rec: dict) -> str:
    return " ".join(profiles.values(rec).values())


def _own_script(info: CharInfo | None) -> list[str] | None:
    """Three 25-45 word takes made of the character's own lines (the voice copies how
    they really talk), or None when they have too few words."""
    if not info or not info.samples:
        return None
    lines = [t for t in (re.sub(r"\[[^\]]*\]", "", x).strip() for x in info.samples)
             if len(t.split()) >= 3]
    takes, cur = [], []
    for t in lines:
        cur.append(t)
        n = len(" ".join(cur).split())
        if n >= 25:
            words = " ".join(cur).split()[:45]
            takes.append(" ".join(words))
            cur = []
            if len(takes) == 3:
                break
    if not takes and len(" ".join(lines).split()) >= 8:
        takes = [" ".join(" ".join(lines).split()[:45])]
    if not takes:
        return None
    while len(takes) < 3:
        takes.append(takes[len(takes) % len(takes)])
    return takes[:3]


def design_from_profile(rec: dict, name: str, info: CharInfo | None = None) -> dict:
    """A new voice design read off the profile (no model needed): accent and pitch as
    written, age / pitch / style / group from its words, the script from the
    character's own lines."""
    text = _profile_text(rec)
    gender = rec.get("gender") if rec.get("gender") in ("female", "male") else \
        voices.guess_gender(name)
    if gender not in ("female", "male"):
        gender = "female"
    vals = profiles.values(rec)
    pitch = _pitch(vals.get("pitch"))
    if not pitch:
        if _P_VHIGH.search(text):
            pitch = "very high pitch"
        elif _P_VLOW.search(text):
            pitch = "very low pitch"
        else:
            hi, lo = len(_P_HIGH.findall(text)), len(_P_LOW.findall(text))
            pitch = ("high pitch" if hi > lo else "low pitch" if lo > hi else "moderate pitch")
    age = ("elderly" if _P_OLD.search(text) else
           "middle-aged" if _P_MIDDLE.search(text) else "young adult")
    cat = "male" if gender == "male" else next(
        (k for k, rx in _P_CATEGORY if re.search(rx, text, re.I)), "personality")
    note = ", ".join(v for v in (vals.get("personality"), vals.get("speaking_style")) if v)
    return {"gender": gender, "age": age, "pitch": pitch, "accent": _accent(vals.get("accent")),
            "style": "whisper" if _P_WHISPER.search(vals.get("voice_direction", "") + " " +
                                                    vals.get("speaking_style", "")) else "",
            "note": note[:120], "category": cat, "script": _own_script(info)}


DESIGN_SYSTEM = (
    "You design one voice for a character of an adult visual novel. The character is an "
    "adult. Read the profile and the lines and describe the voice that fits them. Profile "
    "fields listed in 'set_by_user' are the user's own instructions: follow them exactly. "
    "Answer with JSON only.")


def ask_design(cfg, game: str, info: CharInfo) -> dict:
    """The model designs a new voice from the profile and lines (background thread;
    nothing is written). Raises LlmError."""
    rec = dict(cfg.characters(game).get(info.name) or {})
    online = cfg.settings.ai_provider != "ollama"
    samples, _m = sample_for(info, online, 15)
    gender = rec.get("gender") if rec.get("gender") in ("female", "male") else ""
    user = json.dumps({"character": info.name, "profile": profiles.for_prompt(rec),
                       "gender": gender or "decide from the profile", "lines": samples,
                       "accents": voices.ACCENTS,
                       "reply_format": {"new_voice": FORMAT["new_voice_format"],
                                        "why": "at most 12 words"}}, ensure_ascii=False)
    reply, _p = llm.ask(cfg.settings, DESIGN_SYSTEM, user, f"a voice for {info.name}")
    spec = validate_new_voice(reply.get("new_voice") if isinstance(reply, dict) else None,
                              gender)
    if not spec:
        raise llm.LlmError("bad_json", "the model didn't describe a voice")
    return {"spec": spec, "why": re.sub(r"\s+", " ", str(reply.get("why") or ""))[:120]}


def voice_from_profile(cfg, game: str, info: CharInfo, use_ai: bool) -> dict:
    """A proposal for apply_one(): a brand-new voice for this character, designed from
    their profile (by the model when use_ai, else from the profile's words). The user's
    own accent / pitch always win; the script is their own lines when there are enough."""
    rec = cfg.characters(game).get(info.name) or {}
    base = design_from_profile(rec, info.name, info)
    why = "made from the profile"
    spec = base
    if use_ai:
        got = ask_design(cfg, game, info)
        spec, why = got["spec"], got["why"] or why
    prefs = profiles.user_preferences(rec)
    if _accent(prefs.get("accent")):
        spec["accent"] = _accent(prefs["accent"])
    if _pitch(prefs.get("pitch")):
        spec["pitch"] = _pitch(prefs["pitch"])
    if rec.get("gender_auto") is False and rec.get("gender") in ("female", "male"):
        spec["gender"] = rec["gender"]
        if spec["gender"] == "male":
            spec["category"] = "male"
        elif spec.get("category") == "male":
            spec["category"] = base["category"] if base["category"] != "male" \
                else "personality"
    if base.get("script"):
        spec["script"] = base["script"]          # their own words beat invented ones
    if spec["age"] not in voices.ADULT_AGES:
        spec["age"] = "young adult"
    return {"preset": "", "new_voice": spec, "gender": spec["gender"], "role": "",
            "why": why, "profile": {}}


def ask_profile(cfg, game: str, info: CharInfo) -> dict:
    """The model's profile for one character (background thread; nothing is written).
    Raises LlmError."""
    chars = {n: dict(r) for n, r in cfg.characters(game).items()}
    results, _ = ask_cast(cfg.settings, [info], cfg.game_presets(game), chars,
                          cfg.voice_names(game))
    res = results.get(info.name)
    if not res:
        raise llm.LlmError("bad_json", "the model didn't answer for this character")
    return res.get("profile") or {}


def apply_profile(cfg, game: str, name: str, suggested: dict, lines: int) -> list[str]:
    """Regenerated profile: only the AI-filled fields are replaced (the user's own
    stay). Returns the fields changed."""
    rec = cfg.character(game, name)
    profiles.clear_ai(rec)
    changed = profiles.merge_ai(rec, suggested, lines or None, replace_ai=True)
    cfg.save()
    return changed


# ---------------------------------------------------------------- cache
def _slug(game: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", game).strip("._") or "game"
    return s[:60] + "-" + presets_mod.text_hash(game)[:6]


def cache_path(game: str, base: Path | None = None) -> Path:
    """Next to the settings file (base), in an ai_cast folder."""
    return (Path(base) if base else config_dir()) / "ai_cast" / f"{_slug(game)}.json"


def script_hash(chars: list[CharInfo]) -> str:
    return presets_mod.text_hash(*(f"{c.name}={c.lines}" for c in chars))


def load_cache(game: str, h: str, base: Path | None = None) -> dict | None:
    from . import jsonfile
    data, _problem = jsonfile.read(cache_path(game, base))
    if isinstance(data, dict) and data.get("script_hash") == h and \
            isinstance(data.get("results"), dict):
        return data
    return None


def save_cache(game: str, h: str, provider: str, results: dict,
               base: Path | None = None) -> None:
    p = cache_path(game, base)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"script_hash": h, "provider": provider,
                                   "t": time.time(), "results": results},
                                  indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except OSError as e:
        applog.log("app", f"AI casting: couldn't save the cache: {e}")


def run(cfg, game: str, script, speaker_tag, force: bool = False,
        on_progress=None) -> tuple[dict, dict, str]:
    """Whole-game casting (background thread). Returns (results, line counts, provider
    label or "cache"). Raises LlmError when the model couldn't be reached at all."""
    chars = collect(script, speaker_tag, cfg.settings.read_narrator)
    lines = {c.name: c.lines for c in chars}
    if not chars:
        return {}, lines, ""
    h = script_hash(chars)
    base = Path(cfg.path).parent
    if not force:
        hit = load_cache(game, h, base)
        if hit is not None:
            return hit["results"], lines, "cache"
    recs = {n: dict(r) for n, r in cfg.characters(game).items()}
    taken = {r.get("preset") for n, r in recs.items()
             if n not in lines and r.get("preset") and not r.get("voice_override")}
    results, label = ask_cast(cfg.settings, chars, cfg.game_presets(game), recs,
                              cfg.voice_names(game), taken, on_progress=on_progress)
    if results:
        save_cache(game, h, label, results, base)
    applog.log("app", f"AI cast: {len(results)} of {len(chars)} characters ({label})")
    return results, lines, label
