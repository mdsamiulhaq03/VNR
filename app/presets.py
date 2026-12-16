"""Built-in voices: 47 adult character voices for adult visual novels (35 female, 12 male)
in six groups by how big a part they are made for:

    Leading Ladies     10  main love interests   (extra effort)
    Leading Men         2  protagonist / leads    (extra effort)
    Supporting Women   15  side characters        (medium effort)
    Supporting Men      5  side characters        (medium effort)
    Background Women   10  NPCs and minor parts   (generic)
    Background Men      5  NPCs and minor parts   (generic)

What makes the voices really differ (OmniVoice only knows these):
  * the design: gender, age, pitch, accent and style. No two voices of a gender share
    age + pitch + accent + style;
  * the bundled reference clip (assets/voices/<id>.flac): one passage of the voice's own
    script (app/ref_scripts.py) read with its design, picked by tools/voice_lab from many
    takes (transcript accuracy, pitch, voicing, how well a clone of it holds up across a
    dialogue test suite, distance from the other voices). The clone copies that take's
    timbre and delivery into every line;
  * its speed.
Personality words ("warm", "teasing", "breathy") are the delivery the script and the take
aim for, kept in "identity"; they are not engine parameters. Every voice is an adult.
Users can edit, add and delete voices.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import uuid

from .ref_scripts import REF_SCRIPTS, SAMPLES, STANDARD_LINE  # noqa: F401 (re-exported)

# Version of the built-in set. Settings from an older version are moved over
# (Config._load: v4 -> v5 maps every old voice to a new one; older ones are re-cast).
PRESETS_VERSION = 5

# key, title, gender, tier, kind of voice, best for (roles)
CREATED = "created"            # voices made from the user's own recordings (either gender)
CATEGORIES: list[dict] = [
    {"key": CREATED, "title": "Created Voices By VN", "gender": "any", "tier": "side",
     "kind": "Voices you made from your own recordings", "best_for": []},
    {"key": "lead-f", "title": "Leading Ladies", "gender": "female", "tier": "main",
     "kind": "Main love interests, full emotional range",
     "best_for": ["heroine", "girlfriend", "lover", "love interest", "wife", "onee-san",
                  "older woman", "femme fatale", "temptress", "flirt", "tsundere",
                  "kuudere", "dandere", "childhood friend", "shy girl"]},
    {"key": "support-f", "title": "Supporting Women", "gender": "female", "tier": "side",
     "kind": "Side characters with their own personality",
     "best_for": ["best friend", "rival", "boss", "teacher", "mother figure", "mistress",
                  "noblewoman", "queen", "succubus", "elf", "dark elf", "witch", "vampire",
                  "demon", "angel", "goddess", "mage", "monster girl", "genki", "tomboy",
                  "yandere", "mysterious woman", "party girl", "maid", "colleague"]},
    {"key": "extra-f", "title": "Background Women", "gender": "female", "tier": "background",
     "kind": "NPCs and minor parts",
     "best_for": ["shopkeeper", "receptionist", "merchant", "innkeeper", "barmaid", "nurse",
                  "waitress", "villager", "neighbour", "clerk", "narration"]},
    {"key": "lead-m", "title": "Leading Men", "gender": "male", "tier": "main",
     "kind": "Protagonist and male leads",
     "best_for": ["protagonist", "love interest", "boyfriend", "husband", "gentleman",
                  "prince", "rogue"]},
    {"key": "support-m", "title": "Supporting Men", "gender": "male", "tier": "side",
     "kind": "Side characters with their own personality",
     "best_for": ["best friend", "brother", "rival", "father figure", "mentor", "villain",
                  "boss", "warrior", "noble", "demon lord", "butler"]},
    {"key": "extra-m", "title": "Background Men", "gender": "male", "tier": "background",
     "kind": "NPCs and minor parts",
     "best_for": ["shopkeeper", "bartender", "guard", "clerk", "innkeeper", "villager",
                  "old man", "soldier", "narration"]},
]
CATEGORY = {c["key"]: c for c in CATEGORIES}
TIERS = {"main": "Extra effort", "side": "Medium effort", "background": "Generic"}
# Group keys from older versions -> now. Kept so saved settings and user voices with an
# old key still land in a group.
LEGACY_CATEGORY = {
    # v4 groups
    "seductive": "lead-f", "mature": "lead-f", "fantasy": "support-f",
    "personality": "support-f", "npc": "extra-f", "male": "support-m",
    # v1-v3 groups
    "sweet": "lead-f", "shy": "lead-f", "flirty": "lead-f", "romantic": "lead-f",
    "cool": "support-f", "mysterious": "support-f", "energetic": "support-f",
    "playful": "support-f", "narrator": "extra-f",
    "lead": "lead-m", "charming": "lead-m", "commanding": "support-m", "rough": "support-m"}
# Every role, in group order (the Cast page's Role list). A role listed under both a
# female and a male group ("best friend") maps to the first one; voices.pick_preset only
# uses the role's group when it has the character's gender.
ROLES: list[str] = list(dict.fromkeys(r for c in CATEGORIES for r in c["best_for"]))
ROLE_CATEGORY: dict[str, str] = {}
ROLE_CATEGORIES: dict[str, list[str]] = {}
for _c in CATEGORIES:
    for _r in _c["best_for"]:
        ROLE_CATEGORY.setdefault(_r, _c["key"])
        ROLE_CATEGORIES.setdefault(_r, []).append(_c["key"])

YA, MA, OLD = "young adult", "middle-aged", "elderly"
VL, LO, MO, HI, VH = "very low pitch", "low pitch", "moderate pitch", "high pitch", \
    "very high pitch"
# OmniVoice's accent list (omnivoice/utils/voice_design.py); anything else is refused.
ACCENTS = ("american", "british", "australian", "canadian", "indian", "chinese", "korean",
           "japanese", "portuguese", "russian")
# Generation settings sent on /v1/audio/speech when a reference is made. The other model
# settings (t_shift, temperatures, layer penalty) are not reachable there and stay at
# OmniVoice's defaults.
GEN_DEFAULT = {"num_step": 32, "guidance_scale": 2.0}
IDENTITY_KEYS = ("texture", "resonance", "weight", "brightness", "breathiness",
                 "articulation", "pacing", "rhythm", "emotion", "personality", "signature")


def _id(texture, resonance, weight, brightness, breathiness, articulation, pacing, rhythm,
        emotion, personality, signature, scenes=None) -> dict:
    """A voice's full vocal identity (what the take aims for; not engine settings)."""
    d = dict(zip(IDENTITY_KEYS, (texture, resonance, weight, brightness, breathiness,
                                 articulation, pacing, rhythm, emotion, personality,
                                 signature)))
    if scenes:
        d["scenes"] = scenes
    return d


def _scenes(relaxed, embarrassed, teased, flirting, vulnerable, arguing, intimate) -> dict:
    """How a main character's voice moves between scenes."""
    return {"relaxed": relaxed, "embarrassed": embarrassed, "teased": teased,
            "flirting": flirting, "vulnerable": vulnerable, "arguing": arguing,
            "intimate": intimate}


def _p(pid, name, cat, gender, age, pitch, accent, seed, note, texture, speed, best,
       identity, style=""):
    """One built-in voice. Its vibe is its own id: the reference script it is recorded
    with (app/ref_scripts.py)."""
    c = CATEGORY[cat]
    return {"id": pid, "name": name, "gender": gender, "age": age, "pitch": pitch,
            "accent": f"{accent} accent", "style": style, "vibe": pid, "seed": seed,
            "note": note, "texture": texture, "speed": speed, "category": cat,
            "tier": c["tier"], "effort": TIERS[c["tier"]], "gen": dict(GEN_DEFAULT),
            "identity": identity, "best_for": list(best)}


F, M = "female", "male"
DEFAULT_PRESETS: list[dict] = [
    # ================================================= leading ladies
    _p("f-mara", "Mara", "lead-f", F, YA, MO, "american", 50101,
       "Warm and emotionally open; says what she feels", "warm, open, smiling", 1.0,
       ["heroine", "girlfriend", "childhood friend", "wife"],
       _id("smooth with a light natural grain", "chest-and-mouth balance, forward",
           "medium", "warm-bright", "a little, on soft lines only", "relaxed, clear",
           "conversational, moves faster when excited", "rises and falls a lot, tells stories",
           "wears every feeling openly, quick to laugh and quick to tear up",
           "affectionate, honest, a little scatterbrained",
           "a smile you can hear, even when she is sad",
           _scenes("chatty and easy", "laughs it off, talks faster", "teases right back",
                   "soft and direct, no games", "voice wobbles, words come in a rush",
                   "hurt more than angry, louder then quiet",
                   "slower, lower, close and gentle"))),
    _p("f-celeste", "Celeste", "lead-f", F, MA, LO, "american", 50113,
       "Sophisticated, unhurried, dry wit", "low, smooth, dry", 0.93,
       ["older woman", "boss", "femme fatale", "lover"],
       _id("velvety, slightly smoky", "chest-heavy, dark", "heavy", "dark",
           "low, only at phrase ends", "precise but lazy-cool",
           "unhurried, never rushes", "long phrases, pauses before the punchline",
           "keeps feelings under a dry surface, lets them out sparingly",
           "worldly, amused, quietly guarded", "a dry pause before every compliment",
           _scenes("amused, drawling", "deflects with a joke", "unbothered, wins the exchange",
                   "slow and certain, never giggly", "drops the irony, voice goes small",
                   "cold and very calm", "low, close, almost lazy"))),
    _p("f-jess", "Jess", "lead-f", F, YA, HI, "australian", 50127,
       "Playful natural flirt; quick and bright", "bright, quick, cheeky", 1.06,
       ["flirt", "girlfriend", "party girl", "heroine"],
       _id("clean with a little rasp when she laughs", "head-and-mouth, bright",
           "light", "bright", "little; giggles carry air", "quick and casual",
           "fast, bubbly", "bouncy, runs sentences together", "everything shows at once",
           "cheeky, sociable, secretly insecure", "a laugh close behind every line",
           _scenes("chatty and fast", "giggles, rambles", "loves it, teases harder",
                   "playful, sing-song", "slows right down, honest and small",
                   "sharp, hurt, quick bursts", "giggly then suddenly soft"))),
    _p("f-valentina", "Valentina", "lead-f", F, YA, LO, "portuguese", 50131,
       "Confident and assertive; firm and direct", "firm, low, direct", 0.97,
       ["femme fatale", "lover", "rival", "temptress"],
       _id("rich, a little grainy", "chest, full", "heavy", "warm-dark",
           "low", "firm attack, clipped consonants", "measured, deliberate",
           "short sentences, strong stresses", "passionate under control, flares when pushed",
           "proud, decisive, loyal", "every sentence lands like a decision",
           _scenes("relaxed but in charge", "annoyed at herself, short answers",
                   "fires straight back", "direct, slow, a little dangerous",
                   "quiet and reluctant, still proud", "loud, fast and precise",
                   "slow, low and certain"))),
    _p("f-hana", "Hana", "lead-f", F, YA, MO, "japanese", 50137,
       "Gentle and affectionate; soft and caring", "soft, gentle, caring", 0.95,
       ["wife", "girlfriend", "heroine", "onee-san"],
       _id("soft and smooth", "mouth, light chest", "light-medium", "warm",
           "gentle air on soft words", "careful, rounded", "calm, unhurried",
           "even, soothing", "tender; worry shows as softness, not volume",
           "caring, patient, quietly brave", "soft onsets, as if she never wants to startle",
           _scenes("soft and homely", "trails off, apologises", "flustered, then smiles",
                   "shy but sincere", "steady comfort, then her own tears",
                   "hurt and quiet, rarely raised", "very soft, close and slow"))),
    _p("f-iris", "Iris", "lead-f", F, YA, HI, "canadian", 50141,
       "Reserved and shy; short hesitant phrases", "light, hesitant, quiet", 0.95,
       ["shy girl", "dandere", "bookworm", "childhood friend"],
       _id("light and clean", "head, thin chest", "light", "bright-soft",
           "noticeable when nervous", "careful, small", "slow starts, rushed endings",
           "short phrases, fillers, restarts", "feelings leak out before she can hide them",
           "reserved, kind, braver than she thinks", "the little um before anything personal",
           _scenes("quiet, polite", "stammers, apologises", "goes silent, then a small laugh",
                   "barely above a murmur, very sincere", "steady for once, honest",
                   "rare, trembling but firm", "hushed, careful, close"))),
    _p("f-nadia", "Nadia", "lead-f", F, YA, MO, "russian", 50147,
       "Witty and teasing; deadpan, crisp", "crisp, dry, teasing", 1.0,
       ["tsundere", "kuudere", "rival", "girlfriend"],
       _id("clean, cool", "mouth-forward", "medium", "neutral-cool", "very little",
           "crisp, clipped consonants", "even, deadpan", "flat delivery, sudden stresses",
           "hides warmth behind jokes, slips when she cares", "sharp, loyal, proud",
           "the deadpan beat before the tease",
           _scenes("dry commentary", "denies everything, too fast", "teases harder, never loses",
                   "flirts by insulting, warmth leaks through", "quiet, plain, no jokes",
                   "cold, precise, cutting", "the jokes stop, low and plain"))),
    _p("f-eleanor", "Eleanor", "lead-f", F, MA, MO, "british", 50153,
       "Elegant and composed; precise and poised", "polished, poised, warm", 0.94,
       ["noblewoman", "older woman", "boss", "onee-san"],
       _id("polished, fine-grained", "balanced, rounded", "medium", "warm-neutral",
           "very little", "precise, every consonant placed", "measured",
           "long graceful sentences", "restrained; feeling shows in what she chooses to say",
           "composed, kind, proper, secretly romantic", "measured grace, even when hurt",
           _scenes("gracious hostess", "a small polite laugh, a change of subject",
                   "amused, answers with wit", "understated, a lowered voice",
                   "the composure cracks, a quieter tone", "icy politeness",
                   "soft, slow, still precise"))),
    _p("f-ava", "Ava", "lead-f", F, YA, MO, "indian", 50159,
       "Passionate and intense; wide dynamic range", "vivid, intense, warm", 1.03,
       ["heroine", "lover", "girlfriend", "temptress"],
       _id("warm with a bright edge", "chest-and-mask, ringing", "medium-heavy", "bright-warm",
           "on soft lines", "energetic, lively", "fast when moved, slow when serious",
           "big swings in pitch and volume", "feels everything at full volume",
           "passionate, loyal, impulsive", "the swing from a whisper to a cry",
           _scenes("animated, enthusiastic", "laughs loudly at herself", "argues back playfully",
                   "warm, intense, wholehearted", "breathless, honest",
                   "loud and fast, then remorseful", "intense but soft, slow"))),
    _p("f-seoyeon", "Seo-yeon", "lead-f", F, MA, LO, "korean", 50161,
       "Calm and quietly seductive; slow and close", "low, calm, close", 0.9,
       ["femme fatale", "older woman", "lover", "mysterious woman"],
       _id("soft, velvety", "chest, dark", "medium-heavy", "dark-warm",
           "natural, light", "soft, unhurried consonants", "slow",
           "pauses, short sentences", "very still on the surface, deep underneath",
           "calm, patient, perceptive", "the long pause before she answers",
           _scenes("slow and calm", "a quiet hum, a glance away", "unmoved, a small smile",
                   "lower and slower, never giggly", "quieter still, plain words",
                   "very quiet and very cold", "near, slow, almost a murmur"))),
    # ================================================= leading men
    _p("m-daniel", "Daniel", "lead-m", M, YA, MO, "american", 50201,
       "Grounded protagonist; warm and easily vulnerable", "warm, natural, earnest", 1.0,
       ["protagonist", "boyfriend", "love interest", "best friend"],
       _id("natural, light grain", "chest-and-mouth balance", "medium", "warm",
           "a little when nervous", "relaxed, natural", "conversational",
           "everyday rhythm, self-deprecating asides", "honest, shows hurt and joy plainly",
           "kind, awkward, steady when it counts", "a nervous laugh before saying something real",
           _scenes("easy and friendly", "laughs, rubs it off", "plays along, a bit flustered",
                   "sincere, a little shy", "slow, quiet, open", "raised but controlled",
                   "low, warm, unhurried"))),
    _p("m-adrian", "Adrian", "lead-m", M, MA, LO, "british", 50211,
       "Confident and velvety; measured, wry", "velvety, low, wry", 0.94,
       ["gentleman", "love interest", "rogue", "husband"],
       _id("velvety, smooth", "chest, deep and round", "heavy", "dark-warm",
           "very little", "precise, unhurried", "measured, deliberate",
           "long phrases, dry pauses", "controlled; anger and love both go quieter",
           "assured, wry, protective", "the dry pause before the point",
           _scenes("amused, at ease", "a dry laugh at himself", "unflappable, teases back",
                   "slow, low and direct", "quieter, the wit drops away",
                   "very calm, very cold", "low, close, slow"))),
    # ================================================= supporting women
    _p("f-diane", "Diane", "support-f", F, MA, MO, "american", 50301,
       "Mature and professional; efficient and dry", "clear, brisk, assured", 1.02,
       ["boss", "colleague", "secretary", "mother figure"],
       _id("clean, firm", "balanced", "medium", "neutral", "none", "crisp",
           "brisk", "efficient, list-like", "keeps it businesslike, warmth shows late",
           "competent, tired, kind underneath", "efficient even when she is being kind")),
    _p("f-sunny", "Sunny", "support-f", F, YA, HI, "american", 50307,
       "Cheerful and outgoing; bubbly", "bright, bubbly, warm", 1.08,
       ["best friend", "genki", "party girl", "colleague"],
       _id("bright and clean", "head-and-mouth", "light", "bright", "giggly air",
           "quick", "fast", "bouncy, exclamations", "sunny, honest when it matters",
           "outgoing, generous, loud", "every sentence goes up at the end")),
    _p("f-raven", "Raven", "support-f", F, YA, LO, "american", 50311,
       "Sarcastic and dry; low energy on purpose", "dry, flat, smoky", 0.97,
       ["rival", "best friend", "mysterious woman", "colleague"],
       _id("slightly smoky", "chest", "medium", "dark", "a little", "lazy, clipped",
           "slow, unimpressed", "flat with sudden stresses", "hides it all under sarcasm",
           "cynical, loyal, secretly sweet", "the flat 'wow'")),
    _p("f-kat", "Kat", "support-f", F, YA, LO, "australian", 50313,
       "Confident and independent; casual", "casual, punchy, warm", 1.04,
       ["tomboy", "best friend", "rival", "warrior"],
       _id("a bit husky", "chest-and-mouth", "medium", "warm", "little",
           "casual, clipped", "easy", "relaxed, short sentences", "steady, soft underneath",
           "independent, practical, adventurous", "a shrug in the voice")),
    _p("f-mei", "Mei", "support-f", F, YA, HI, "chinese", 50317,
       "Shy and reserved; polite and soft", "soft, light, polite", 0.94,
       ["shy girl", "maid", "colleague", "elf"],
       _id("light, smooth", "head", "light", "bright-soft", "some, when nervous",
           "careful", "slow, hesitant", "short, apologetic phrases", "quiet warmth",
           "shy, thoughtful, polite", "apologises before she asks")),
    _p("f-ingrid", "Ingrid", "support-f", F, MA, MO, "canadian", 50323,
       "Calm and thoughtful; reflective", "calm, even, warm", 0.95,
       ["mentor", "teacher", "mage", "mother figure"],
       _id("smooth, even", "balanced, rounded", "medium", "warm-neutral", "a little",
           "clear", "slow, reflective", "even, thoughtful pauses", "calm and accepting",
           "thoughtful, wise, gentle", "thinks out loud")),
    _p("f-genevieve", "Genevieve", "support-f", F, MA, HI, "british", 50329,
       "Elegant and sophisticated; airy grandeur", "airy, refined, bright", 1.0,
       ["noblewoman", "queen", "mistress", "socialite"],
       _id("refined, light", "head-and-mask", "light-medium", "bright", "airy on long vowels",
           "precise, plummy", "flowing", "long elegant sentences, drawn vowels",
           "theatrical warmth, real feeling beneath", "elegant, worldly, a little vain",
           "the drawn-out 'darling'")),
    _p("f-zoe", "Zoe", "support-f", F, YA, VH, "australian", 50331,
       "Energetic and expressive; never still", "bright, fast, excited", 1.1,
       ["genki", "party girl", "best friend", "idol"],
       _id("bright, ringing", "head", "light", "very bright", "breathless when excited",
           "quick, loose", "very fast", "rushes, exclamations", "everything is big",
           "energetic, warm, impulsive", "out of breath from excitement")),
    _p("f-helena", "Helena", "support-f", F, MA, VL, "russian", 50337,
       "Serious and authoritative; cold command", "deep, firm, cold", 0.9,
       ["boss", "queen", "villainess", "vampire"],
       _id("dense, smooth", "chest, very dark", "very heavy", "dark", "none",
           "precise, hard consonants", "slow", "short, final sentences",
           "controlled; rare warmth is real", "stern, proud, fair", "every full stop is final")),
    _p("f-rosa", "Rosa", "support-f", F, MA, MO, "portuguese", 50341,
       "Warm and nurturing; motherly", "warm, round, homely", 0.98,
       ["mother figure", "innkeeper", "maid", "angel"],
       _id("round, warm", "chest-and-mouth", "medium-heavy", "warm", "a little",
           "relaxed", "comfortable, bustling", "fussing, repeats words",
           "big-hearted, worries out loud", "nurturing, bossy in a loving way",
           "'come in, come in'")),
    _p("f-luna", "Luna", "support-f", F, YA, MO, "british", 50343,
       "Witty and mischievous; up to something", "light, sly, amused", 1.04,
       ["rival", "best friend", "witch", "succubus"],
       _id("light, clean", "mouth-forward", "light-medium", "bright", "little",
           "crisp, quick", "quick", "playful timing, comic pauses", "amused by everything",
           "mischievous, clever, kind", "a grin in every line")),
    _p("f-roxy", "Roxy", "support-f", F, YA, MO, "portuguese", 50347,
       "Naturally flirtatious; warm and easy", "warm, easy, inviting", 0.98,
       ["temptress", "party girl", "succubus", "flirt"],
       _id("warm, slightly husky", "chest-and-mouth", "medium", "warm", "light, natural",
           "relaxed", "easy, unhurried", "lingering phrase ends", "warm, playful, sincere late",
           "sociable, flirtatious, generous", "lingers on the last word")),
    _p("f-aiko", "Aiko", "support-f", F, MA, MO, "japanese", 50349,
       "Composed and formal; quiet dignity", "even, formal, calm", 0.93,
       ["innkeeper", "maid", "noblewoman", "goddess"],
       _id("smooth, fine", "balanced", "medium", "neutral", "none", "formal, careful",
           "slow, even", "complete, formal sentences", "reserved, warm only rarely",
           "composed, observant, dignified", "never uses a contraction")),
    _p("f-anya", "Anya", "support-f", F, YA, LO, "russian", 50353,
       "Tomboyish and casual; blunt", "blunt, casual, low", 1.04,
       ["tomboy", "warrior", "rival", "monster girl"],
       _id("a bit rough", "chest", "medium", "neutral-dark", "little", "blunt, clipped",
           "quick", "short, punchy", "embarrassed by feelings, shows them anyway",
           "competitive, blunt, loyal", "'huh' when something touches her")),
    _p("f-meera", "Meera", "support-f", F, MA, LO, "indian", 50359,
       "Mysterious and knowing; enigmatic", "low, soft, knowing", 0.92,
       ["mysterious woman", "witch", "dark elf", "demon"],
       _id("soft, velvety", "chest, dark", "medium", "dark", "some, natural",
           "deliberate", "slow", "riddling, pauses", "keeps her feelings to herself",
           "mysterious, perceptive, playful", "answers a question with a question")),
    # ================================================= supporting men
    _p("m-victor", "Victor", "support-m", M, MA, LO, "russian", 50401,
       "Mature and composed; quiet power", "low, calm, controlled", 0.92,
       ["father figure", "boss", "villain", "noble"],
       _id("smooth, dense", "chest, deep", "heavy", "dark", "none", "precise",
           "slow", "measured, formal", "never raises his voice", "composed, patient, dangerous",
           "politeness with weight behind it")),
    _p("m-leo", "Leo", "support-m", M, YA, MO, "australian", 50407,
       "Youthful adult and energetic; friendly", "bright, friendly, quick", 1.08,
       ["best friend", "brother", "rival"],
       _id("clean, a little raspy", "mouth-forward", "light-medium", "bright", "a little",
           "casual", "fast", "excited bursts", "everything is great or a disaster",
           "energetic, loyal, goofy", "'mate'")),
    _p("m-marcus", "Marcus", "support-m", M, YA, LO, "american", 50409,
       "Confident and assertive; commanding", "firm, low, punchy", 1.0,
       ["warrior", "rival", "boss", "soldier"],
       _id("solid, a little gravel", "chest", "heavy", "neutral-dark", "none",
           "firm, clipped", "steady", "commands, short sentences", "a temper kept in check",
           "assertive, protective, blunt", "every sentence is an order")),
    _p("m-ethan", "Ethan", "support-m", M, YA, MO, "canadian", 50413,
       "Calm and warm; easy-going", "soft, warm, gentle", 0.96,
       ["best friend", "love interest", "brother", "mentor"],
       _id("soft, smooth", "chest-and-mouth", "medium", "warm", "a little",
           "relaxed", "slow, easy", "gentle, reassuring", "kind, steady, shy about feelings",
           "calm, patient, warm", "a reassuring 'hey'")),
    _p("m-gregory", "Gregory", "support-m", M, MA, VL, "british", 50417,
       "Serious and authoritative; stern", "deep, stern, formal", 0.9,
       ["mentor", "father figure", "demon lord", "butler"],
       _id("dense, dry", "chest, very deep", "very heavy", "dark", "none",
           "formal, precise", "slow", "short, final sentences", "rare, grudging praise",
           "stern, principled, fair", "the full stop after every sentence")),
    # ================================================= background women
    _p("f-bg-clerk", "Front Desk Clerk", "extra-f", F, YA, MO, "canadian", 50501,
       "Polite, helpful service voice", "clear, polite, friendly", 1.02,
       ["receptionist", "clerk", "secretary"],
       _id("clean", "balanced", "medium", "neutral", "none", "clear", "even",
           "service script", "friendly", "helpful", "customer-service smile")),
    _p("f-bg-barista", "Barista", "extra-f", F, YA, HI, "indian", 50503,
       "Upbeat, chatty café worker", "bright, upbeat, quick", 1.05,
       ["waitress", "shopkeeper", "villager"],
       _id("bright", "mouth", "light", "bright", "little", "quick", "quick",
           "chatty", "cheerful", "upbeat", "calls out orders")),
    _p("f-bg-nurse", "Nurse", "extra-f", F, MA, MO, "chinese", 50507,
       "Calm, kind professional", "calm, kind, clear", 0.97,
       ["nurse", "healer", "receptionist"],
       _id("smooth", "balanced", "medium", "warm-neutral", "none", "clear", "steady",
           "reassuring", "kind", "professional", "gentle instructions")),
    _p("f-bg-landlady", "Landlady", "extra-f", F, OLD, LO, "american", 50509,
       "Older, stern but fair", "gravelly, firm, dry", 0.95,
       ["landlady", "innkeeper", "villager"],
       _id("a little gravelly", "chest", "medium-heavy", "dark", "none", "firm",
           "deliberate", "rules and repeats", "stern, a soft spot", "no-nonsense", "the repeated rule")),
    _p("f-bg-office", "Office Worker", "extra-f", F, YA, MO, "korean", 50511,
       "Ordinary colleague, tired and friendly", "plain, friendly, tired", 1.0,
       ["colleague", "clerk", "villager"],
       _id("plain", "mouth", "medium", "neutral", "a little", "casual", "even",
           "small talk", "mild humour", "friendly", "a tired sigh in the voice")),
    _p("f-bg-waitress", "Waitress", "extra-f", F, YA, HI, "british", 50513,
       "Cheerful, quick service voice", "bright, brisk, friendly", 1.05,
       ["waitress", "barmaid", "maid"],
       _id("bright", "head-and-mouth", "light", "bright", "none", "brisk", "quick",
           "service patter", "cheerful", "friendly", "'lovely' and 'brilliant'")),
    _p("f-bg-neighbour", "Neighbour", "extra-f", F, MA, HI, "american", 50517,
       "Chatty, friendly neighbour", "warm, chatty, bright", 1.02,
       ["neighbour", "villager", "mother figure"],
       _id("warm", "mouth", "medium", "bright-warm", "a little", "relaxed", "chatty",
           "gossip rhythm", "friendly", "sociable", "'dear'")),
    _p("f-bg-shopowner", "Old Shop Owner", "extra-f", F, OLD, MO, "british", 50519,
       "Elderly, homely shopkeeper", "homely, warm, slow", 0.94,
       ["shopkeeper", "merchant", "villager"],
       _id("soft, aged", "chest-and-mouth", "medium", "warm", "a little", "relaxed",
           "slow", "chatty, reminiscing", "warm", "homely", "'love'")),
    _p("f-bg-teacher", "Teacher", "extra-f", F, MA, LO, "canadian", 50521,
       "Clear, patient classroom voice", "clear, steady, firm", 0.98,
       ["teacher", "mentor", "librarian"],
       _id("clean", "chest", "medium", "neutral", "none", "very clear", "steady",
           "explains in steps", "patient", "firm, encouraging", "projects to the back row")),
    _p("f-bg-narrator", "Female Narrator", "extra-f", F, MA, MO, "australian", 50523,
       "Clear, even storytelling", "clear, even, well paced", 0.97,
       ["narration", "inner thoughts", "storyteller"],
       _id("smooth", "balanced", "medium", "warm-neutral", "none", "clear", "even",
           "storytelling", "measured", "neutral narrator", "steady pace")),
    # ================================================= background men
    _p("m-bg-bartender", "Bartender", "extra-m", M, MA, LO, "australian", 50601,
       "Easy-going, friendly barman", "relaxed, warm, gruff", 1.0,
       ["bartender", "innkeeper", "villager"],
       _id("a bit gruff", "chest", "medium-heavy", "warm-dark", "none", "casual",
           "easy", "chatty", "friendly", "easy-going", "a gruff 'eh?' after every question")),
    _p("m-bg-guard", "Guard", "extra-m", M, YA, LO, "british", 50603,
       "Firm, procedural guard", "firm, flat, official", 0.98,
       ["guard", "soldier", "clerk"],
       _id("plain, firm", "chest", "medium", "neutral", "none", "clear", "even",
           "official", "neutral", "procedural", "polite but immovable")),
    _p("m-bg-clerk", "Shop Clerk", "extra-m", M, YA, MO, "indian", 50607,
       "Polite, quick shop clerk", "polite, quick, clear", 1.04,
       ["clerk", "shopkeeper", "merchant"],
       _id("clean", "mouth", "light-medium", "neutral-bright", "none", "quick",
           "quick", "service patter", "polite", "helpful", "apologetic 'I'm afraid'")),
    _p("m-bg-oldman", "Old Man", "extra-m", M, OLD, LO, "american", 50609,
       "Elderly storyteller, gravelly", "gravelly, slow, kindly", 0.92,
       ["old man", "villager", "innkeeper"],
       _id("gravelly, aged", "chest", "medium-heavy", "dark-warm", "a little",
           "loose", "slow", "rambling stories", "kindly", "nostalgic", "'back in my day'")),
    _p("m-bg-narrator", "Male Narrator", "extra-m", M, MA, MO, "american", 50611,
       "Natural, cinematic storytelling", "even, warm, cinematic", 0.96,
       ["narration", "inner thoughts", "storyteller"],
       _id("smooth", "chest-and-mouth", "medium", "warm-neutral", "none", "clear",
           "even", "storytelling", "measured", "neutral narrator", "steady, cinematic")),
]

# v4 voice ids -> the v5 voice closest in gender, personality and role. Used once when
# v4 settings are loaded (config._migrate_presets_v5), so a character keeps a voice of
# the same kind instead of being re-cast at random.
LEGACY_PRESET_MAP: dict[str, str] = {
    # seductive & romantic
    "f-velvet": "f-celeste", "f-siren": "f-seoyeon", "f-temptress": "f-valentina",
    "f-sweetheart": "f-mara", "f-whisper": "f-hana", "f-enchantress": "f-meera",
    "f-passion": "f-ava", "f-flirt": "f-jess",
    # mature & elegant
    "f-onee-san": "f-aiko", "f-lady-evelyn": "f-eleanor", "f-madame": "f-celeste",
    "f-noblewoman": "f-genevieve", "f-matriarch": "f-rosa", "f-empress": "f-helena",
    "f-countess": "f-nadia", "f-socialite": "f-sunny",
    # fantasy & supernatural
    "f-elven-princess": "f-iris", "f-high-elf-mage": "f-ingrid", "f-dark-elf": "f-raven",
    "f-elf-ranger": "f-kat", "f-succubus": "f-roxy", "f-vampire-queen": "f-celeste",
    "f-witch": "f-luna", "f-demoness": "f-meera", "f-angel": "f-mei",
    "f-dragon-queen": "f-helena",
    # character personalities
    "f-tsundere": "f-nadia", "f-kuudere": "f-aiko", "f-yandere": "f-sunny",
    "f-dandere": "f-mei", "f-genki-girl": "f-zoe", "f-tomboy": "f-anya",
    "f-teasing-rival": "f-luna", "f-mysterious-beauty": "f-meera",
    # npc & professional
    "f-shopkeeper": "f-bg-barista", "f-tavern-keeper": "f-bg-neighbour",
    "f-guild-receptionist": "f-bg-clerk", "f-female-merchant": "f-bg-shopowner",
    "f-female-innkeeper": "f-bg-landlady", "f-female-narrator": "f-bg-narrator",
    # male voices
    "m-gentleman": "m-adrian", "m-young-hero": "m-daniel", "m-deep-voice": "m-gregory",
    "m-charming-rogue": "m-leo", "m-dark-lord": "m-victor", "m-elven-prince": "m-ethan",
    "m-dark-elf-warrior": "m-marcus", "m-tavern-keeper": "m-bg-bartender",
    "m-shopkeeper": "m-bg-clerk", "m-male-narrator": "m-bg-narrator",
}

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
            p["sample"] = copy.deepcopy(refs[p["id"]])   # the bundled reference take
            if isinstance(refs[p["id"]].get("seed"), int):
                p["seed"] = refs[p["id"]]["seed"]       # the design seed that made it
    return out


def category_of(p: dict) -> str:
    """A voice's group (user voices without one go by gender and vibe)."""
    cat = p.get("category")
    if cat in CATEGORY:
        return cat
    if cat in LEGACY_CATEGORY:                 # saved before a regroup
        return LEGACY_CATEGORY[cat]
    vibe = p.get("vibe") or ""
    if vibe in CATEGORY_OF_VIBE and CATEGORY[CATEGORY_OF_VIBE[vibe]]["gender"] ==             (p.get("gender") or "female"):
        return CATEGORY_OF_VIBE[vibe]
    return default_category(p.get("gender") or "female")


def default_category(gender: str) -> str:
    """The group a new voice of this gender goes in (a side character's)."""
    return "support-m" if gender == "male" else "support-f"


def fit_category(cat: str | None, gender: str) -> str:
    """A group for a voice of this gender: the group itself when it fits, else the same
    tier for the other gender (lead-f <-> lead-m), else the gender's default."""
    cat = LEGACY_CATEGORY.get(cat or "", cat or "")
    if cat == CREATED:                         # holds both genders
        return cat
    if gender not in ("female", "male"):
        return cat if cat in CATEGORY else default_category("female")
    if cat in CATEGORY:
        if CATEGORY[cat]["gender"] == gender:
            return cat
        tier = CATEGORY[cat]["tier"]
        for c in CATEGORIES:
            if c["tier"] == tier and c["gender"] == gender:
                return c["key"]
    return default_category(gender)


def category_for_role(role: str, gender: str) -> str | None:
    """The group a role belongs to for this gender ("best friend" exists for both)."""
    keys = ROLE_CATEGORIES.get(role) or []
    for k in keys:
        if gender in ("female", "male") and CATEGORY[k]["gender"] == gender:
            return k
    return keys[0] if keys and gender not in ("female", "male") else None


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


def identity_summary(p: dict) -> str:
    """The voice's vocal identity in two short sentences ('' when it has none)."""
    d = p.get("identity")
    if not isinstance(d, dict) or not d:
        return ""
    sound = ", ".join(x for x in (d.get("texture"), d.get("resonance"),
                                  f"{d['weight']} weight" if d.get("weight") else "",
                                  d.get("brightness")) if x)
    talk = "; ".join(x for x in (d.get("pacing"), d.get("rhythm")) if x)
    out = []
    if sound:
        out.append(f"Sound: {sound}.")
    if talk:
        out.append(f"Delivery: {talk}.")
    if d.get("signature"):
        out.append(f"Signature: {d['signature']}.")
    return " ".join(out)


def best_for(p: dict) -> list[str]:
    return list(p.get("best_for") or CATEGORY[category_of(p)]["best_for"])


def sample_line(p: dict) -> str:
    """The voice's character sample (its own line, else its vibe's, else its note). A
    voice made from a recording has no character line: it reads the standard one."""
    if p.get("category") == CREATED and not VIBE_SAMPLES.get(p.get("vibe") or ""):
        return STANDARD_LINE
    return (VIBE_SAMPLES.get(p.get("id") or "") or VIBE_SAMPLES.get(p.get("vibe") or "")
            or (p.get("note") or "This is my voice") + ".")


def script_takes(p: dict) -> tuple[str, ...]:
    """The voice's reference script: the user's edited takes, else the built-in ones
    (its own, else its vibe's). () when it has none."""
    s = p.get("script")
    if isinstance(s, (list, tuple)) and len(s) >= 3 and all(isinstance(t, str) and t.strip()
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
    if t and t.get("ok") and t.get("file") and n.isdigit() and             (not script or 1 <= int(n) <= len(script)):     # (a recorded voice: no script)
        # The transcript is left to VoiceStudio (it transcribes the clip itself when
        # none is sent): a take may stop after a few sentences (references are <= 20 s).
        ref = {"file": "rec:" + t["file"], "text": "",
               "source": f"Your {t.get('how') or 'recording'} (take {n})",
               "hash": text_hash(t.get("audio_hash", ""), "auto")}
        lang = str(p.get("language") or "")
        if lang:                                    # the clone's language ("Auto" too)
            ref["language"] = lang
        if lang and lang.lower() != "auto":        # (a new language is a new clone)
            ref["hash"] = text_hash(t.get("audio_hash", ""), "auto", lang)
        return ref
    s = p.get("sample")
    if isinstance(s, dict) and s.get("file") and s.get("text"):
        return {"file": s["file"], "text": s["text"], "source": s.get("source", "Real voice"),
                "hash": s.get("hash") or text_hash(s["file"], s["text"])}
    return None


def new_preset(gender: str = "female", base: dict | None = None) -> dict:
    p = copy.deepcopy(base) if base else {
        "gender": gender, "age": "young adult", "pitch": "moderate pitch",
        "accent": "american accent", "style": "", "vibe": "", "seed": 1, "note": "",
        "category": default_category(gender)}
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
