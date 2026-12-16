"""Character voices: gender guessing, presets and VoiceStudio voice design.

A character record (stored in settings.voices[game][name]):
    {
      "gender": "female" | "male" | "unknown",
      "gender_auto": True,            # False once the user picked it
      "preset": "f-mara",             # preset id, or "" for a custom design
      "accent": "",                   # character accent override ("" = preset's / global)
      "age_override": "",             # character age override ("" = the voice's own age)
      "age", "pitch", "style", "vibe", "seed" # the custom design (used when preset == "")
      "voice_override": "",           # "vs:<profile id>" or "sapi:<voice>" chosen by the user
    }
The *effective design* merges preset, character and global accent settings; its
instruct string + seed identify one voice (see app/voice_bank.py).
"""
from __future__ import annotations

import random
import re

from .config import NARRATOR

GENDERS = ["female", "male", "unknown"]
# The ages that can be picked (adult content: every voice has seductive variants).
ADULT_AGES = ["young adult", "middle-aged", "elderly"]
PITCHES = ["very low pitch", "low pitch", "moderate pitch", "high pitch", "very high pitch"]
ACCENTS = ["american accent", "british accent", "australian accent", "canadian accent",
           "indian accent", "japanese accent", "korean accent", "chinese accent",
           "russian accent", "portuguese accent"]

# Variety cycles for custom designs (used once a gender's presets run out).
_PITCH_CYCLE = {
    "female": ["high pitch", "moderate pitch", "very high pitch", "high pitch", "low pitch",
               "moderate pitch"],
    "male": ["low pitch", "moderate pitch", "very low pitch", "low pitch", "high pitch",
             "moderate pitch"],
    "unknown": ["moderate pitch", "high pitch", "low pitch"],
}
_FEMALE_VIBES = ["f-mara", "f-jess", "f-sunny"]
_ACCENT_CYCLE = ["american accent", "british accent", "american accent", "australian accent",
                 "canadian accent", "british accent"]

# Common Japanese given names (romanized), checked before the English name list.
_JP_FEMALE = set("""
ai aiko akane akari akemi aki akiko amane ami anzu aoi asuka asuna ayaka ayame ayano ayu ayumi
chiaki chie chihiro chika chinatsu chiyo chizuru emi emiko eri erika fumiko fuyumi hana hanako
haruka haruna haruhi hikari hinata hiromi hitomi honoka hotaru ichika iroha izumi kaede kana kanae
kanon kaori kasumi kazumi keiko kiyomi kokoro kotone kumiko kurumi kyoko mai maki mami
mana manami mari mariko marina masami mayu mayumi megumi mei michiko midori mika miki miku mina
minami mio misaki misato mitsuki miyu miyuki mizuki moe momo momoko nagisa nana nanami naoko
natsuki natsumi nene noriko nozomi rei reiko rena rika rin rina rio risa ritsuko riko ruka rumi
sachiko saki sakura sana sara saya sayaka sayori setsuna shiho shiori shizuka suzu suzune tomoe
tomoko tsumugi umi wakana yoko yoshiko yui yuika yuka yukari yuki yukiko yume yumi yuna
yuri yuriko yuu yuzu monika miyako kirika kotori madoka homura mikoto ruri shinobu
""".split())
_JP_MALE = set("""
akira atsushi daichi daisuke eiji goro hajime haruki haruto hayato hideo hikaru
hiroki hiroshi hiroto ichiro isamu jiro jun junichi kaito kazuki kazuo keisuke ken kenji kenta
kenichi kosuke koji kota kyo makoto masaki masaru masato minoru naoki naoto noboru osamu riku
ren ryo ryota ryuu ryuji saburo satoshi shin shinji shota shun sora sosuke subaru takashi takeshi
takumi taro tatsuya tetsuya tomoya toru tsubasa yamato yoshi yoshio yuto yuuto yusuke yuuki
yuji kirito shiro kaoru haruhiko itsuki
""".split())
_F_SUFFIX = ("ko", "mi", "ka", "na", "yo", "ri", "ne", "e", "ha")
_M_SUFFIX = ("ro", "ta", "suke", "shi", "to", "ya", "ki", "ji", "ru", "go", "o", "ma")

# Common given names the US records miss (European, Slavic, Arabic, South Asian, East
# Asian). Written for VN Reader.
_INTL_FEMALE = frozenset("""
klara viktoria yulia julia zahra lyra rabiah aisha aysha fatima fatma leila layla laila
mariam maryam noor nour yasmin yasmeen amira samira zainab khadija hana hanna inga ingrid
astrid sigrid freya frida helga greta gretchen liesel annika anneliese birgit dagmar katja
katya natasha natalya nadia nadya oksana olga svetlana tatiana tatyana irina ilona ludmila
lyudmila galina darya daria anastasia anya alyona alena elena yelena ekaterina yekaterina
marina polina sofia sofiya zoya vera valentina veronika larisa kseniya ksenia agnieszka
magdalena malgorzata zofia jadwiga dorota beata elzbieta milena jana petra zuzana lucie
eszter zsofia reka timea ioana ileana anca roxana bianca chiara giulia francesca alessia
federica ginevra beatrice gaia elodie amelie chloe manon margaux oceane solene ines lucia
carmen pilar rocio esperanza consuelo ximena paloma marisol dolores mercedes priya ananya
aditi anjali deepika divya kavya lakshmi meera neha pooja radha riya sita shreya sunita
sushma tanvi zara mei ling xiu xiaoli lian jia minji seoyeon soyeon yuna jisoo hyejin rim
""".split())
_INTL_MALE = frozenset("""
igor ivan dmitri dmitry sergei sergey nikolai alexei aleksei andrei yuri boris vladimir
vladislav viktor oleg pavel anatoly anatoli mikhail fyodor gennady konstantin stanislav
vasily yaroslav kirill maxim grigori grigory ilya nikita sasha misha piotr pawel tomasz
krzysztof wojciech jakub lukasz marek jiri vaclav ondrej miklos laszlo zoltan bogdan mihai
florin klaus jurgen jorg dieter wolfgang helmut gunther lars sven bjorn anders nils olaf
erik henrik jens rami omar ahmed ahmad mohammed muhammad mustafa hassan hussein ali karim
khalid tariq yusuf youssef ibrahim ismail hamza bilal zayd zaid malik arjun rahul rohan
vikram aditya amit anil sanjay suresh rajesh ravi vijay pradeep deepak kunal nikhil
siddharth luca matteo lorenzo giovanni giuseppe alessandro francesco marco davide jean
pierre jacques francois thierry pascal mathieu luc antoine guillaume jose juan carlos
miguel alejandro javier diego pablo sergio rafael fernando joao tiago wei hao ming tao jin
minho jisung seojun hyun taeyang
""".split())
# Names ending in -a / -ah are mostly female in Western and Slavic naming, except these.
_A_MALE = frozenset("""
luca nikita ilya sasha misha joshua ezra jonah noah micah elijah isaiah jeremiah obadiah
zachariah josiah mustafa hamza andrea kuzma foma savva vova yasha pasha grisha kostya
tolya sanya
""".split())
# Roles and ranks that say nothing about gender ("Bishop Mara", "Captain Kozlov"): the
# name after them decides.
_ROLE_WORDS = frozenset("""
bishop captain capt doctor dr professor prof officer detective agent sergeant sgt general
colonel major lieutenant lt commander admiral chief guard soldier knight teacher sensei
nurse coach pilot driver slave servant student cleric shopkeeper merchant young little big
the a an
""".split())


def _gg(name: str) -> str:
    """A given name's usual sex: VN Reader's own international list, then the public-
    domain US baby-name records (app/name_data.py)."""
    from .name_data import FEMALE, MALE
    n = name.strip().lower()
    if n in _INTL_FEMALE:
        return "female"
    if n in _INTL_MALE:
        return "male"
    if n in FEMALE:
        return "female"
    if n in MALE:
        return "male"
    return "unknown"


_MALE_TITLES = {"mr", "mister", "sir", "lord", "king", "prince", "father", "dad", "daddy",
                "papa", "uncle", "brother", "bro", "grandpa", "grandfather", "old man", "boy",
                "master", "duke", "count", "baron", "emperor", "monk", "priest", "headmaster",
                "oniisan", "oniichan", "onii", "niisan", "ojisan", "ojiisan", "otousan", "senpai-kun"}
_FEMALE_TITLES = {"ms", "mrs", "miss", "madam", "madame", "lady", "queen", "princess", "mother",
                  "mom", "mommy", "mama", "aunt", "sister", "sis", "grandma", "grandmother",
                  "girl", "mistress", "duchess", "countess", "empress", "nun", "maid", "witch",
                  "oneesan", "oneechan", "onee", "neesan", "obasan", "obaasan", "okaasan",
                  "ojousama", "headmistress"}


def guess_gender(name: str) -> str:
    """Best guess from a character name: 'female', 'male' or 'unknown'."""
    if not name or name == NARRATOR:
        return "unknown"
    low = name.strip().lower()
    words = [re.sub(r"[^a-z]", "", w) for w in re.split(r"[\s_.]+", low)]
    words = [w for w in words if w]
    # Titles and family words ("Mr. Tanaka", "Old Man", "Onee-chan", "Mother").
    joined = re.sub(r"[^a-z ]", "", low.replace("-", ""))
    for t in _MALE_TITLES:
        if t in words or joined.startswith(t + " ") or joined == t:
            return "male"
    for t in _FEMALE_TITLES:
        if t in words or joined.startswith(t + " ") or joined == t:
            return "female"
    if re.search(r"-(?:kun)\b", low):
        return "male"
    if re.search(r"-(?:chan|tan)\b", low):
        return "female"
    if any(w in ("man", "guy", "gentleman", "dude") for w in words):
        return "male"
    if any(w in ("woman", "gal", "milf") for w in words):
        return "female"
    parts = [w for w in re.split(r"[\s\-_.&]+", name.strip()) if w]
    named = [w for w in parts if re.sub(r"[^a-z]", "", w.lower()) not in _ROLE_WORDS]
    if not named:                    # only roles ("Slave", "The Guard"): no name to go by
        return "unknown"
    first = named[0]
    key = re.sub(r"[^a-z]", "", first.lower())
    if not key:
        return "unknown"
    if key in _JP_FEMALE:
        return "female"
    if key in _JP_MALE:
        return "male"
    g = _gg(first)
    if g != "unknown":
        return g
    if len(key) >= 4 and key.endswith(("a", "ah")) and key not in _A_MALE:
        return "female"                          # Klara, Viktoria, Zahra (not Luca, Noah)
    if len(key) >= 3:
        if key.endswith(_F_SUFFIX):
            return "female"
        if key.endswith(_M_SUFFIX):
            return "male"
    return "unknown"


# ------------------------------------------------------------- designs
def effective(rec: dict, presets: dict[str, dict], accent_override: str = "",
              name: str = "") -> dict:
    """The final voice design for a character: preset + character accent + global accent."""
    p = presets.get(rec.get("preset") or "")
    base = p if p else rec
    d = {
        "gender": base.get("gender") or rec.get("gender") or "unknown",
        "age": base.get("age") or "young adult",
        "pitch": base.get("pitch") or "moderate pitch",
        "accent": base.get("accent") or "",
        "style": base.get("style") or "",
        "vibe": base.get("vibe") or "",
        "seed": int(base.get("seed") or 42),
        "label": p["name"] if p else (name or "custom"),
    }
    if p:
        from .presets import active_ref, script_edited, script_takes, text_hash
        ref = active_ref(p)
        if ref:                            # cloned from a real recording
            d["ref"] = ref
        else:
            takes = script_takes(p)
            if takes:                      # the designed voice reads its take 1's
                from .presets import design_reference          # first ~8 s
                d["script"] = design_reference(takes[0])
                if script_edited(p):       # (an edited script makes a new clone)
                    d["script_hash"] = text_hash(takes[0])
    if p and p.get("speed"):               # the voice's own pace (not part of its key:
        try:                               #  the same clone, played faster or slower)
            d["speed"] = max(0.7, min(1.3, float(p["speed"])))
        except (TypeError, ValueError):
            pass
    if p and p.get("volume"):              # the voice's own loudness (not part of its key
        try:                               #  either: the same takes, played louder)
            d["volume"] = max(0.3, min(2.0, float(p["volume"])))
        except (TypeError, ValueError):
            pass
    if rec.get("accent") and p:            # per-character accent on top of a preset
        d["accent"] = rec["accent"]
    if rec.get("age_override"):            # per-character age, preset or custom
        d["age"] = rec["age_override"]
    if rec.get("pitch_override"):          # e.g. "Younger Zalton": a step higher
        d["pitch"] = rec["pitch_override"]
    if accent_override:                    # global accent for every voice
        d["accent"] = accent_override
    if d["accent"] in ("", "Auto"):
        d["accent"] = ""
    return d


def in_main_cast(rec: dict) -> bool:
    """The user's choice (Add to / Remove from main cast), else the automatic one
    (20+ script lines, written by voice prep as "main_auto")."""
    if rec.get("main_cast") is not None:
        return bool(rec["main_cast"])
    return bool(rec.get("main_auto"))


CLASH_LINES = 20       # a character heard this often counts for voice clashes


def sound_key(rec: dict) -> str:
    """What a character sounds like, for spotting two who sound the same: their own /
    Windows voice, else their preset ("" for a custom design: those never repeat)."""
    if rec.get("voice_override"):
        return rec["voice_override"]
    return ("preset:" + rec["preset"]) if rec.get("preset") else ""


def clashes(chars: dict[str, dict]) -> dict[str, list[str]]:
    """Important characters (in Main, or CLASH_LINES+ lines; not the narrator) that share
    a voice with another important one: {name: [the others, most lines first]}."""
    def important(n: str, r: dict) -> bool:
        return n != NARRATOR and isinstance(r, dict) and (
            r.get("main_cast") is True or int(r.get("lines", 0) or 0) >= CLASH_LINES)
    by_voice: dict[str, list[str]] = {}
    for n, r in chars.items():
        if important(n, r):
            k = sound_key(r)
            if k:
                by_voice.setdefault(k, []).append(n)
    out: dict[str, list[str]] = {}
    for names in by_voice.values():
        if len(names) < 2:
            continue
        names = sorted(names, key=lambda n: -int(chars[n].get("lines", 0) or 0))
        for n in names:
            out[n] = [o for o in names if o != n]
    return out


def instruct(design: dict) -> str:
    """VoiceStudio voice-design tag string."""
    parts = []
    if design.get("gender") in ("female", "male"):
        parts.append(design["gender"])
    for k in ("age", "pitch", "style", "accent"):
        v = design.get(k)
        if v and v != "Auto":
            parts.append(v)
    return ", ".join(parts)


def voice_key(design: dict) -> str:
    """Identifies one voice: same key -> same VoiceStudio clone. The vibe is part of it
    (it changes the reference clip), but only when set, so older keys stay valid."""
    key = f"{instruct(design)}|{design.get('seed')}"
    if design.get("vibe"):
        key += f"|{design['vibe']}"
    ref = design.get("ref")
    if isinstance(ref, dict) and ref.get("hash"):
        key += f"|ref:{ref['hash']}"           # cloned from a real recording
    elif design.get("script_hash"):
        key += f"|s:{design['script_hash']}"   # the user's own script
    return key


def fresh_seed(used: set) -> int:
    while True:
        s = random.randint(1, 99999)
        if s not in used:
            return s


def custom_design(name: str, gender: str, others: dict[str, dict]) -> dict:
    """A custom design for `name` that differs from the other characters' voices."""
    used = {o.get("seed") for o in others.values()}
    if name == NARRATOR:
        return {"gender": gender if gender != "unknown" else "male", "age": "middle-aged",
                "pitch": "low pitch", "accent": "", "style": "", "seed": fresh_seed(used)}
    n = sum(1 for k, o in others.items() if k != NARRATOR and o.get("gender") == gender
            and not o.get("preset"))
    pitches = _PITCH_CYCLE.get(gender, _PITCH_CYCLE["unknown"])
    return {
        "gender": gender,
        "age": "young adult",
        "pitch": pitches[n % len(pitches)],
        "accent": _ACCENT_CYCLE[(n // len(pitches) + n) % len(_ACCENT_CYCLE)],
        "style": "",
        "vibe": _FEMALE_VIBES[n % len(_FEMALE_VIBES)] if gender == "female" else "",
        "seed": fresh_seed(used),
    }


# Order in which new characters get voices: the leading voices first (the characters met
# first are usually the main cast), then the supporting ones, then the background ones.
# A role's own group always comes first. Narrator voices are only for the narrator.
# Voices made from the user's recordings ("created", either gender) come after the
# supporting voices: matched on their own gender like any other.
AUTO_ORDER = {"female": ["lead-f", "support-f", "created", "extra-f"],
              "male": ["lead-m", "support-m", "created", "extra-m"]}


def is_narrator_voice(p: dict) -> bool:
    return "narration" in (p.get("best_for") or [])


def pick_preset(gender: str, others: dict[str, dict], presets: list[dict], role: str = "",
                narrator: bool = False) -> str:
    """An unused preset for a new character ('' if they're all taken): from the role's
    group first, else leading, then supporting, then background voices (AUTO_ORDER).
    Narrator voices are kept for the narrator."""
    from .presets import category_for_role, category_of
    used = {o.get("preset") for o in others.values() if o.get("preset")}
    free = [p for p in presets if p["id"] not in used]
    if narrator:
        pool = [p for p in free if is_narrator_voice(p)]
        return pool[0]["id"] if pool else ""
    free = [p for p in free if not is_narrator_voice(p) and
            (gender == "unknown" or p.get("gender") == gender)]
    if not free:
        return ""
    order = AUTO_ORDER.get(gender) or [c for pair in zip(AUTO_ORDER["female"],
                                                          AUTO_ORDER["male"]) for c in pair]
    want = category_for_role(role, gender) if role else None
    if want:
        order = [want] + [c for c in order if c != want]
    rank = {c: i for i, c in enumerate(order)}
    pos: dict[str, int] = {}
    keyed = []
    count: dict[str, int] = {}
    for p in presets:                       # position of each preset in its category
        if p.get("style") == "whisper":     # (whispers don't take a place)
            continue
        c = category_of(p)
        pos[p["id"]] = count.get(c, 0)
        count[c] = count.get(c, 0) + 1
    for p in free:
        c = category_of(p)
        first = 0 if want and c == want else 1           # the role's category: all first
        # Whisper voices whisper every line: only when nothing else is free.
        keyed.append((p.get("style") == "whisper", first, rank.get(c, len(rank)),
                      pos.get(p["id"], 99), p["id"]))
    keyed.sort()
    return keyed[0][-1]


# "Younger Zalton" / "Old Zalton" / "Zalton (young)": the same person at another age.
_YOUNGER = ("young", "younger", "little", "kid", "child", "teen", "teenage", "past")
_OLDER = ("old", "older", "elder", "adult", "grown-up", "future")
_AGE_PREFIX = re.compile(r"^(" + "|".join(_YOUNGER + _OLDER) + r")\s+(.+)$", re.I)
_AGE_TAG = re.compile(r"^(.+?)\s*[(\[]\s*(" + "|".join(_YOUNGER + _OLDER) + r")\s*[)\]]\s*$",
                      re.I)


def age_variant(name: str, others: dict[str, dict]) -> tuple[str, int] | None:
    """(base character, -1 younger / +1 older) when `name` is an existing character at
    another age, else None."""
    m = _AGE_PREFIX.match((name or "").strip())
    word, base = (m.group(1), m.group(2)) if m else (None, None)
    if not m:
        m = _AGE_TAG.match((name or "").strip())
        if m:
            base, word = m.group(1), m.group(2)
    if not base:
        return None
    lower = {k.lower(): k for k in others if k != NARRATOR}
    real = lower.get(base.strip().lower())
    if not real:
        return None
    return real, (-1 if word.lower() in _YOUNGER else 1)


def _shift(items: list[str], value: str, step: int) -> str:
    i = items.index(value) if value in items else 0
    return items[max(0, min(len(items) - 1, i + step))]


def related_voice(base: dict, step: int, presets: list[dict]) -> dict:
    """The base character's voice, a step younger (higher) or older (lower). Ages stay
    adult (never below young adult)."""
    out = {k: base[k] for k in ("gender", "preset", "accent", "vibe", "seed", "age", "pitch",
                                "style", "voice_override", "role") if k in base}
    out["gender_auto"] = base.get("gender_auto", True)
    p = {x["id"]: x for x in presets}.get(base.get("preset") or "")
    src = p if p else base
    age = base.get("age_override") or src.get("age") or "young adult"
    pitch = base.get("pitch_override") or src.get("pitch") or "moderate pitch"
    new_age = _shift(ADULT_AGES, age if age in ADULT_AGES else "young adult", step)
    if new_age != age:
        out["age_override"] = new_age
    elif base.get("age_override"):
        out["age_override"] = base["age_override"]
    out["pitch_override"] = _shift(PITCHES, pitch, -step)       # younger: higher
    return out


def complete_character(name: str, rec: dict, others: dict[str, dict],
                       presets: list[dict]) -> dict:
    """Fill in a new, legacy (v2) or pre-preset (v3) character record."""
    rel = age_variant(name, others) if not rec else None
    if rel is not None:                       # "Younger Zalton": Zalton's voice, younger
        base, step = rel
        out = related_voice(others[base], step, presets)
        out["variant_of"] = base
        out.setdefault("voice_override", "")
        return out
    gender = rec.get("gender") or guess_gender(name)
    out = {"gender_auto": rec.get("gender_auto", True), "voice_override": "",
           "preset_auto": True}         # False once the user picks a voice by hand
    out.update(custom_design(name, gender, others))
    out["preset"] = pick_preset(gender, others, presets, rec.get("role", ""),
                                narrator=name == NARRATOR)
    if rec.get("role"):
        out["role"] = rec["role"]
    if out["preset"]:
        out["accent"] = ""          # "" = use the preset's own accent
    if rec.get("voice_override"):
        out["voice_override"] = rec["voice_override"]
    return out
