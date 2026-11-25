"""Built-in voices: 50 adult character voices for adult visual novels (40 female, 10 male)
in six groups.

A group says what *kind* of voice it is and who it suits (femme fatale, elf, tsundere,
shopkeeper...), so the Cast page can suggest voices for a character's role.

What makes the voices really differ (VoiceStudio only knows these):
  * the design: gender, age, pitch, accent and style (normal or whisper). No two female
    voices share age + pitch + accent + style;
  * the seed (another person with the same kind of voice);
  * the voice's own reference script (app/ref_scripts.py), written in that character's
    delivery: the clone copies its rhythm and energy into every line;
  * its speed;
  * for some voices, a real recording (assets/voices, see tools/import_samples.py): the
    clone then copies that woman's voice instead of a designed one.
Words like "husky" or "ethereal" describe the delivery the script aims for; they are not
engine parameters. Users can edit, add and delete voices.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import uuid

from .ref_scripts import REF_SCRIPTS, SAMPLES, STANDARD_LINE  # noqa: F401 (re-exported)

# Version of the built-in set. Settings from an older version get the whole set replaced
# and every character re-cast (see Config._load).
PRESETS_VERSION = 4

# key, title, gender, kind of voice, best for (roles)
CATEGORIES: list[dict] = [
    {"key": "seductive", "title": "Seductive & Romantic", "gender": "female",
     "kind": "Sensual, warm or playful",
     "best_for": ["lover", "girlfriend", "heroine", "femme fatale", "temptress", "flirt",
                  "party girl"]},
    {"key": "mature", "title": "Mature & Elegant", "gender": "female",
     "kind": "Older, refined and confident",
     "best_for": ["onee-san", "older woman", "boss", "mistress", "teacher", "mother figure",
                  "noblewoman", "queen"]},
    {"key": "fantasy", "title": "Fantasy & Supernatural", "gender": "female",
     "kind": "Elves, demons and magic",
     "best_for": ["elf", "dark elf", "succubus", "vampire", "witch", "demon", "angel",
                  "goddess", "mage", "dragon", "monster girl"]},
    {"key": "personality", "title": "Character Personalities", "gender": "female",
     "kind": "Archetypes with a clear attitude",
     "best_for": ["tsundere", "kuudere", "yandere", "dandere", "genki", "tomboy", "rival",
                  "childhood friend", "shy girl", "mysterious woman"]},
    {"key": "npc", "title": "NPC & Professional", "gender": "female",
     "kind": "Everyday working women",
     "best_for": ["shopkeeper", "receptionist", "merchant", "innkeeper", "barmaid", "maid",
                  "nurse", "villager", "narration"]},
    {"key": "male", "title": "Male Voices", "gender": "male",
     "kind": "Heroes, rogues and villains",
     "best_for": ["protagonist", "best friend", "love interest", "gentleman", "villain",
                  "father figure", "rogue", "prince", "warrior"]},
]
CATEGORY = {c["key"]: c for c in CATEGORIES}
# Group keys from older versions -> now. Kept so saved settings and user voices with an
# old key still land in a group.
LEGACY_CATEGORY = {"sweet": "seductive", "shy": "personality", "flirty": "seductive",
                   "romantic": "seductive", "cool": "personality", "mysterious": "personality",
                   "energetic": "personality", "playful": "personality", "narrator": "npc",
                   "lead": "male", "charming": "male", "commanding": "male", "rough": "male"}
# Every role, in group order (the Cast page's Role list).
ROLES: list[str] = [r for c in CATEGORIES for r in c["best_for"]]
ROLE_CATEGORY = {r: c["key"] for c in CATEGORIES for r in c["best_for"]}

YA, MA, OLD = "young adult", "middle-aged", "elderly"
VL, LO, MO, HI, VH = "very low pitch", "low pitch", "moderate pitch", "high pitch", \
    "very high pitch"


def _p(pid, name, cat, gender, age, pitch, accent, seed, note, texture, speed,
       best=None, style=""):
    """One built-in voice. Its vibe is its own id: the reference script it is recorded
    with (app/ref_scripts.py)."""
    c = CATEGORY[cat]
    return {"id": pid, "name": name, "gender": gender, "age": age, "pitch": pitch,
            "accent": f"{accent} accent", "style": style, "vibe": pid, "seed": seed,
            "note": note, "texture": texture, "speed": speed, "category": cat,
            "best_for": list(best or c["best_for"])}


F, M = "female", "male"
DEFAULT_PRESETS: list[dict] = [
    # ---- seductive & romantic ----
    _p("f-velvet", "Velvet", "seductive", F, MA, LO, "american", 21011,
       "Deep, smooth and mature; slow and intimate", "deep, smooth, alluring", 0.88,
       ["lover", "older woman", "femme fatale"]),
    _p("f-siren", "Siren", "seductive", F, YA, MO, "british", 21023,
       "Hypnotic and silky, elegant flowing speech", "silky, flowing, hypnotic", 0.9,
       ["temptress", "mermaid", "femme fatale"]),
    _p("f-temptress", "Temptress", "seductive", F, YA, LO, "russian", 23044,
       "Confident and playful, deliberate emphasis", "confident, teasing, deliberate", 0.95,
       ["temptress", "femme fatale", "spy"]),
    _p("f-sweetheart", "Sweetheart", "seductive", F, YA, HI, "american", 22066,
       "Soft, affectionate and warm", "soft, warm, smiling", 1.0,
       ["girlfriend", "heroine", "wife"]),
    _p("f-whisper", "Whisper", "seductive", F, YA, MO, "japanese", 21067,
       "Delicate close-mic whisper, gentle rhythm", "airy, close, hushed", 0.9,
       ["lover", "secret", "ASMR"], style="whisper"),
    _p("f-enchantress", "Enchantress", "seductive", F, YA, LO, "british", 27096,
       "Mysterious, graceful and smooth, a little magical", "smooth, knowing, graceful", 0.92,
       ["sorceress", "femme fatale", "lover"]),
    _p("f-passion", "Passion", "seductive", F, YA, MO, "portuguese", 22108,
       "Expressive and emotionally intense", "warm, intense, expressive", 1.02,
       ["lover", "dancer", "heroine"]),
    _p("f-flirt", "Flirt", "seductive", F, YA, HI, "australian", 22120,
       "Playful, cheeky and teasing", "lively, cheeky, bright", 1.05,
       ["flirt", "party girl", "gyaru"]),
    # ---- mature & elegant ----
    _p("f-onee-san", "Onee-san", "mature", F, MA, MO, "japanese", 27138,
       "Mature, reassuring and confident", "warm, low, relaxed", 0.95,
       ["onee-san", "senpai", "older woman"]),
    _p("f-lady-evelyn", "Lady Evelyn", "mature", F, MA, MO, "british", 21149,
       "Refined aristocrat with polished pronunciation", "polished, crisp, gracious", 0.92,
       ["noblewoman", "hostess", "lady"]),
    _p("f-madame", "Madame", "mature", F, MA, LO, "british", 21157,
       "Sophisticated and mature, slightly husky", "husky, worldly, smooth", 0.9,
       ["madame", "mistress", "hostess"]),
    _p("f-noblewoman", "Noblewoman", "mature", F, MA, HI, "british", 21169,
       "Graceful, formal and composed", "formal, measured, poised", 0.92,
       ["noblewoman", "duchess", "council leader"]),
    _p("f-matriarch", "Matriarch", "mature", F, OLD, LO, "american", 22186,
       "Deep, authoritative and nurturing", "deep, firm, caring", 0.9,
       ["mother figure", "grandmother", "clan head"]),
    _p("f-empress", "Empress", "mature", F, MA, VL, "american", 21187,
       "Regal, commanding and powerful", "regal, cold, commanding", 0.88,
       ["queen", "empress", "boss"]),
    _p("f-countess", "Countess", "mature", F, MA, LO, "russian", 28200,
       "Elegant, controlled, a little mysterious", "cool, elegant, controlled", 0.9,
       ["countess", "widow", "schemer"]),
    _p("f-socialite", "Socialite", "mature", F, YA, MO, "american", 21211,
       "Charming, confident and chatty", "bright, breezy, confident", 1.03,
       ["socialite", "heiress", "friend"]),
    # ---- fantasy & supernatural ----
    _p("f-elven-princess", "Elven Princess", "fantasy", F, YA, VH, "british", 21221,
       "Ethereal, graceful and melodic", "light, melodic, delicate", 0.92,
       ["elf", "princess", "fairy"]),
    _p("f-high-elf-mage", "High Elf Mage", "fantasy", F, OLD, MO, "canadian", 21227,
       "Calm, ancient and intelligent", "calm, wise, precise", 0.9,
       ["mage", "elf", "mentor"]),
    _p("f-dark-elf", "Dark Elf", "fantasy", F, YA, VL, "british", 21247,
       "Low, smooth and confident with a mysterious edge", "low, smooth, guarded", 0.9,
       ["dark elf", "assassin", "mercenary"]),
    _p("f-elf-ranger", "Elf Ranger", "fantasy", F, YA, MO, "canadian", 21269,
       "Clear, agile and confident", "clear, brisk, outdoorsy", 1.02,
       ["elf", "ranger", "scout"]),
    _p("f-succubus", "Succubus", "fantasy", F, YA, LO, "american", 21277,
       "Sultry, playful and mischievous", "sultry, playful, amused", 1.0,
       ["succubus", "demon", "temptress"]),
    _p("f-vampire-queen", "Vampire Queen", "fantasy", F, MA, VL, "russian", 22290,
       "Deep, elegant, seductive and commanding", "deep, slow, imperious", 0.88,
       ["vampire", "queen", "villainess"]),
    _p("f-witch", "Witch", "fantasy", F, OLD, MO, "british", 21313,
       "Mysterious, husky and dramatic", "husky, wry, theatrical", 0.95,
       ["witch", "hermit", "healer"]),
    _p("f-demoness", "Demoness", "fantasy", F, OLD, VL, "american", 21317,
       "Powerful, dark and intimidating", "dark, heavy, menacing", 0.9,
       ["demon", "demon lord", "villainess"]),
    _p("f-angel", "Angel", "fantasy", F, YA, HI, "korean", 21323,
       "Soft, serene and ethereal", "soft, serene, airy", 0.92,
       ["angel", "goddess", "healer"]),
    _p("f-dragon-queen", "Dragon Queen", "fantasy", F, MA, VL, "british", 23348,
       "Powerful, mature and resonant", "resonant, proud, ancient", 0.88,
       ["dragon", "queen", "monster girl"]),
    # ---- character personalities ----
    _p("f-tsundere", "Tsundere", "personality", F, YA, HI, "japanese", 21347,
       "Sharp and defensive, soft underneath", "sharp, quick, flustered", 1.08,
       ["tsundere", "rival", "childhood friend"]),
    _p("f-kuudere", "Kuudere", "personality", F, YA, MO, "korean", 21377,
       "Cool and restrained, very little emotion", "flat, quiet, precise", 0.92,
       ["kuudere", "cool beauty", "student council"]),
    _p("f-yandere", "Yandere", "personality", F, YA, VH, "american", 21379,
       "Sweet and affectionate, then suddenly intense", "sweet, then sharp", 1.0,
       ["yandere", "jealous girlfriend", "stalker"]),
    _p("f-dandere", "Dandere", "personality", F, YA, HI, "chinese", 21383,
       "Quiet and hesitant, gentle pauses", "quiet, hesitant, gentle", 0.92,
       ["dandere", "shy girl", "bookworm"]),
    _p("f-genki-girl", "Genki Girl", "personality", F, YA, VH, "australian", 21391,
       "Bright, energetic and cheerful", "bright, fast, bubbly", 1.12,
       ["genki", "cheerful friend", "idol"]),
    _p("f-tomboy", "Tomboy", "personality", F, YA, LO, "australian", 22404,
       "Lower register, casual and confident", "casual, punchy, relaxed", 1.06,
       ["tomboy", "sporty girl", "best friend"]),
    _p("f-teasing-rival", "Teasing Rival", "personality", F, YA, MO, "australian", 21401,
       "Competitive, sarcastic and confident", "smug, quick, sarcastic", 1.05,
       ["rival", "classmate", "competitor"]),
    _p("f-mysterious-beauty", "Mysterious Beauty", "personality", F, YA, LO, "indian", 22414,
       "Soft, enigmatic and controlled", "soft, husky, secretive", 0.9,
       ["mysterious woman", "spy", "fortune teller"]),
    # ---- npc & professional ----
    _p("f-shopkeeper", "Shopkeeper", "npc", F, YA, MO, "indian", 21419,
       "Friendly, welcoming and conversational", "friendly, easy, helpful", 1.02,
       ["shopkeeper", "baker", "villager"]),
    _p("f-tavern-keeper", "Tavern Keeper", "npc", F, MA, LO, "australian", 21433,
       "Mature, warm and lively, slightly husky", "husky, hearty, relaxed", 1.0,
       ["barmaid", "tavern keeper", "landlady"]),
    _p("f-guild-receptionist", "Guild Receptionist", "npc", F, YA, HI, "canadian", 21467,
       "Polite, professional and cheerful", "clear, polite, upbeat", 1.04,
       ["receptionist", "clerk", "secretary"]),
    _p("f-female-merchant", "Female Merchant", "npc", F, MA, MO, "indian", 21481,
       "Confident, persuasive bargaining voice", "brisk, persuasive, energetic", 1.08,
       ["merchant", "trader", "smuggler"]),
    _p("f-female-innkeeper", "Female Innkeeper", "npc", F, MA, MO, "american", 21487,
       "Warm, motherly and relaxed", "warm, homely, unhurried", 0.95,
       ["innkeeper", "landlady", "mother figure"]),
    _p("f-female-narrator", "Female Narrator", "npc", F, MA, MO, "canadian", 21491,
       "Clear audiobook storytelling", "clear, even, well paced", 0.97,
       ["narration", "inner thoughts", "storyteller"]),
    # ---- male voices ----
    _p("m-gentleman", "Gentleman", "male", M, MA, LO, "british", 21499,
       "Warm, mature, calm and romantic", "warm, calm, courteous", 0.92,
       ["gentleman", "love interest", "butler"]),
    _p("m-young-hero", "Young Hero", "male", M, YA, MO, "american", 21503,
       "Natural, youthful and friendly", "friendly, earnest, natural", 1.03,
       ["protagonist", "hero", "best friend"]),
    _p("m-deep-voice", "Deep Voice", "male", M, MA, VL, "american", 28524,
       "Rich, low and resonant", "rich, low, steady", 0.9,
       ["boss", "father figure", "bodyguard"]),
    _p("m-charming-rogue", "Charming Rogue", "male", M, YA, LO, "australian", 21521,
       "Playful, confident and slightly raspy", "raspy, cocky, playful", 1.02,
       ["rogue", "thief", "love interest"]),
    _p("m-dark-lord", "Dark Lord", "male", M, OLD, VL, "british", 21523,
       "Deep, intimidating and authoritative", "deep, cold, menacing", 0.88,
       ["villain", "demon lord", "emperor"]),
    _p("m-elven-prince", "Elven Prince", "male", M, YA, MO, "british", 21529,
       "Refined, elegant, slightly ethereal", "refined, light, noble", 0.95,
       ["prince", "elf", "noble"]),
    _p("m-dark-elf-warrior", "Dark Elf Warrior", "male", M, YA, VL, "russian", 21557,
       "Low, rough, confident and mysterious", "low, rough, terse", 0.95,
       ["warrior", "dark elf", "mercenary"]),
    _p("m-tavern-keeper", "Tavern Keeper (M)", "male", M, OLD, LO, "american", 24566,
       "Mature, gravelly and friendly", "gravelly, hearty, easy", 1.0,
       ["tavern keeper", "innkeeper", "old soldier"]),
    _p("m-shopkeeper", "Shopkeeper (M)", "male", M, YA, MO, "canadian", 21563,
       "Polite, approachable and clear", "polite, clear, helpful", 1.0,
       ["shopkeeper", "blacksmith", "merchant"]),
    _p("m-male-narrator", "Male Narrator", "male", M, MA, LO, "american", 24576,
       "Deep, natural, cinematic storytelling", "deep, even, cinematic", 0.95,
       ["narration", "inner thoughts", "storyteller"]),
]

DESIGN_KEYS = ("gender", "age", "pitch", "accent", "style", "vibe", "seed")

# Sample line per vibe (each built-in voice's vibe is its own id).
VIBE_SAMPLES = dict(SAMPLES)


# ------------------------------------------------------------- real recordings
def assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    return os.path.join(base, "assets")


def sample_refs() -> dict[str, dict]:
    """Bundled real-voice references (assets/voices/refs.json, from
    tools/import_samples.py): {preset id: {"file", "text", "source", "hash"}}."""
    try:
        with open(os.path.join(assets_dir(), "voices", "refs.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for pid, r in data.items():
        if isinstance(r, dict) and r.get("file") and r.get("text"):
            out[pid] = {**r, "file": "asset:" + r["file"]}
    return out


def text_hash(*parts: str) -> str:
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:10]


def defaults() -> list[dict]:
    out = copy.deepcopy(DEFAULT_PRESETS)
    refs = sample_refs()
    for p in out:
        if p["id"] in refs:
            p["sample"] = copy.deepcopy(refs[p["id"]])   # the bundled real voice
    return out


def category_of(p: dict) -> str:
    """A voice's group (user voices without one go by gender and vibe)."""
    cat = p.get("category")
    if cat in CATEGORY:
        return cat
    if cat in LEGACY_CATEGORY:                 # saved before a regroup
        return LEGACY_CATEGORY[cat]
    if p.get("gender") == "male":
        return "male"
    vibe = p.get("vibe") or ""
    if vibe in CATEGORY_OF_VIBE:
        return CATEGORY_OF_VIBE[vibe]
    return "seductive"


CATEGORY_OF_VIBE = {p["vibe"]: p["category"] for p in DEFAULT_PRESETS}


def distinct_problems(presets: list[dict]) -> list[str]:
    """Voices that can't sound different: VoiceStudio only knows gender, age, pitch,
    accent, style and the reference (+ the seed: a different person, but the same kind
    of voice). Same design = same sound; returned as plain sentences."""
    seen: dict[tuple, str] = {}
    seeds: dict[int, str] = {}
    out = []
    for p in presets:
        key = tuple(p.get(k, "") for k in ("gender", "age", "pitch", "accent", "style",
                                           "vibe"))
        name = p.get("name") or p.get("id", "?")
        if key in seen:
            out.append(f"{name} has the same design as {seen[key]}: only the seed differs")
        else:
            seen[key] = name
        sd = p.get("seed")
        if sd in seeds:
            out.append(f"{name} has the same seed as {seeds[sd]}")
        else:
            seeds[sd] = name
    return out


# Measured with tools/check_voices.py (VoiceStudio OmniVoice, every same-gender pair):
# 22 pairs first came out alike (OmniVoice follows the pitch tags only loosely); 15 seeds
# were changed until none did. Any pair that measures alike later goes here, and the
# details panel says so.
MEASURED_ALIKE: set[frozenset] = set()


def close_to(p: dict, presets: list[dict]) -> list[str]:
    """Other voices one step away (same accent and gender, age and pitch differ by at most
    one setting), or measured alike: worth hearing side by side before choosing."""
    out = [q.get("name", "") for q in presets
           if frozenset((p.get("id"), q.get("id"))) in MEASURED_ALIKE]
    if p.get("sample"):                       # a real voice: nothing designed is close
        return out
    for q in presets:
        if q.get("id") == p.get("id") or q.get("gender") != p.get("gender") or q.get("sample"):
            continue
        if q.get("accent") != p.get("accent"):
            continue
        diff = sum(q.get(k) != p.get(k) for k in ("age", "pitch", "style"))
        if diff <= 1 and q.get("name") not in out:
            out.append(q.get("name", q.get("id", "")))
    return out


def best_for(p: dict) -> list[str]:
    return list(p.get("best_for") or CATEGORY[category_of(p)]["best_for"])


def sample_line(p: dict) -> str:
    """The voice's character sample (its own line, else its vibe's, else its note)."""
    return (VIBE_SAMPLES.get(p.get("id") or "") or VIBE_SAMPLES.get(p.get("vibe") or "")
            or (p.get("note") or "This is my voice") + ".")


def script_takes(p: dict) -> tuple[str, ...]:
    """The voice's reference script: the user's edited takes, else the built-in ones
    (its own, else its vibe's). () when it has none."""
    s = p.get("script")
    if isinstance(s, (list, tuple)) and len(s) == 3 and all(isinstance(t, str) and t.strip()
                                                             for t in s):
        return tuple(s)
    return REF_SCRIPTS.get(p.get("id") or "") or REF_SCRIPTS.get(p.get("vibe") or "", ())


DESIGN_REF_WORDS = 24      # ~8 s read aloud: OmniVoice clones best from 3-10 s


def design_reference(take: str, max_words: int = DESIGN_REF_WORDS) -> str:
    """What a designed voice reads for its reference clip: the first whole sentences of
    take 1, up to ~8 s (at least one sentence)."""
    import re
    out: list[str] = []
    for s in re.split(r"(?<=[.?!])\s+", take.strip()):
        if out and len(" ".join(out + [s]).split()) > max_words:
            break
        out.append(s)
    return " ".join(out)


def script_edited(p: dict) -> bool:
    return tuple(script_takes(p)) != tuple(REF_SCRIPTS.get(p.get("id") or "")
                                           or REF_SCRIPTS.get(p.get("vibe") or "", ()))


def active_ref(p: dict) -> dict | None:
    """The real recording this voice is cloned from, or None (a designed voice):
    the user's chosen take if it passed the checks, else the bundled sample.
    {"file": "rec:<path under voice_refs>" | "asset:<path under assets>", "text": exact
    transcript, "source": shown to the user, "hash": identifies it in the voice key}."""
    takes = p.get("takes") or {}
    n = str(p.get("use_take") or "")
    t = takes.get(n) if n else None
    script = script_takes(p)
    if t and t.get("ok") and t.get("file") and n.isdigit() and 1 <= int(n) <= len(script):
        # The transcript is left to VoiceStudio (it transcribes the clip itself when
        # none is sent): a take may stop after a few sentences (references are <= 10 s).
        return {"file": "rec:" + t["file"], "text": "",
                "source": f"Your {t.get('how') or 'recording'} (take {n})",
                "hash": text_hash(t.get("audio_hash", ""), "auto")}
    s = p.get("sample")
    if isinstance(s, dict) and s.get("file") and s.get("text"):
        return {"file": s["file"], "text": s["text"], "source": s.get("source", "Real voice"),
                "hash": s.get("hash") or text_hash(s["file"], s["text"])}
    return None


def new_preset(gender: str = "female", base: dict | None = None) -> dict:
    p = copy.deepcopy(base) if base else {
        "gender": gender, "age": "young adult", "pitch": "moderate pitch",
        "accent": "american accent", "style": "", "vibe": "", "seed": 1, "note": "",
        "category": "seductive" if gender == "female" else "male"}
    if base:
        # A copy is its own voice: the original's recordings stay with the original.
        for k in ("takes", "use_take", "sample"):
            p.pop(k, None)
    p["id"] = "u-" + uuid.uuid4().hex[:8]
    p["name"] = (base["name"] + " copy") if base else "New voice"
    if "best_for" not in p:
        p["best_for"] = best_for(p)
    return p


def by_id(presets: list[dict]) -> dict[str, dict]:
    return {p["id"]: p for p in presets}
