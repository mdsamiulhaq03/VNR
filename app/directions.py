"""Stage directions in dialogue.

`clean()` takes a line as the game shows it, e.g.

    *Seductively* And this might end up being very fun.

and returns the text to speak: *stage directions*, (actions), hearts, notes and a trailing
"~" are removed, so they are never read aloud. The line is read in the character's normal
voice at the normal speed.

`add_tags()` tags sounds written into the dialogue ("Ahaha", "Eh?!") with VoiceStudio
expression tags ([laughter], [question-ei], …) the engine performs.

`split_speaker_tag()` reads a speaker-name tag ("Zalton (thinking)", "Mila (on the
phone)"): the same character, heard as a thought or through a phone or radio.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_I = re.IGNORECASE

# Words that make *…* or (…) a stage direction rather than emphasis or an aside: actions,
# manners of speaking and sounds. Matched at the start of a word.
_ACTION_WORDS = (
    r"climax|orgasm|cum(?:s|ming)?\b|scream|arch(?:es|ing)? (?:her |his )?back|trembl"
    r"|moan|pant(?:s|ing)?\b|breathless|breath(?:es|ing) heavily|heavy breath|gasp|whimper"
    r"|shiver|squirm|writh|groan|arous|lust|hungri|needily|horn(?:y|ily)|flushed"
    r"|hot and bothered|in pleasure|seduct|sultr|sensual|allur|flirt|teas|purr|coy|wink|smirk"
    r"|bit(?:es|ing)? (?:her |his |my |your )?lip|lick|traces? (?:a |her |his )?finger"
    r"|leans? (?:in )?clos|sways? (?:her )?hips|sexy|sexily|inviting|suggestiv|naught"
    r"|mischiev|bedroom eyes|husk|begs?\b|begging|plead|whin(?:e|es|ing)\b|desperate|needy"
    r"|command|stern|firmly|demand|orders?\b|authoritativ|dominant|grabs?\b|possessiv"
    r"|obedient|meek|submissiv|loving|tender|warmly|affection|gently|sweetly|caress|cuddl"
    r"|nuzzl|hugs?\b|hugging|embrac|strok|kiss|chu\b|smooch|pecks?\b|whisper|murmur"
    r"|under (?:her |his |my )?breath|into (?:your|his|her) ear|hushed|blush|shy|shily"
    r"|nervous|stammer|stutter|embarrass|fidget|timid|fluster|avoids? (?:eye|your gaze)"
    r"|hesita|bashful|sheepish|gulp|scared|afraid|fear|panic|terrif|shaking|frighten|horrif"
    r"|playful|sticks? (?:her |his )?tongue|pokes?\b|giggl|cheek(?:y|ily)|bubbly|wiggl"
    r"|laugh|chuckl|snicker|cackl|smil|grin|cheer|happ|excit|beam|squeal|delight|ecstatic"
    r"|joyful|gleeful|elated|drunk|tipsy|slur|hiccup|sleep|yawn|drows|grogg|sad|sobs?\b"
    r"|sobbing|cr(?:y|ies|ying)\b|tear|sniff|frown|sorrow|heartbroken|choked? up|depress"
    r"|miserabl|gloom|melanchol|jealous|sulk|envious|quiet|soft|faint|barely|cold|mock|smug"
    r"|sarcas|dismissiv|scoff|rolls? (?:her |his )?eyes|icily|bored|angr|shout|yell|snap"
    r"|growl|glar|furious|hiss|slam|rage|enrag|irritat|annoy|seeth|fum(?:es|ing)\b|disgust"
    r"|grimac|gags?\b|ew+\b|revolt|hmph|pout|huff|tsk|confus|puzzl|tilts? (?:her |his )?head"
    r"|blinks?\b|bewilder|surpris|shock|startl|eyes widen|jumps?\b|stunned|sigh|exhal|reliev"
)
_ACTION = re.compile(r"\b(?:" + _ACTION_WORDS + ")", _I)

_STARS = re.compile(r"[*＊∗✱⁎]")
_PAIR = re.compile(r"\*\s*([^*\n]{1,60}?)\s*\*")
_PAREN = re.compile(r"\(\s*([^()]{1,40}?)\s*\)")
_HEARTS = re.compile(r"[♥♡❤❣💕💖💗💓💞💘]")
_NOTES = re.compile(r"[♪♫☆★]")
_TILDE = re.compile(r"[~～〜]+")
_CAPS = re.compile(r"\b[A-Z]{3,}\b")
_SENT_END = re.compile(r"[.!?…\"”」』)]$")
_WORD = re.compile(r"\w", re.UNICODE)
_TAG = re.compile(r"\[[a-z]+(?:-[a-z]+)?\]")
_PH = "\x00"


@dataclass
class Cleaned:
    spoken: str                  # text to synthesize ("" = nothing to say)
    directions: tuple[str, ...] = ()
    thought: bool = False        # the whole line was in brackets: an inner thought


def is_direction(content: str) -> bool:
    return bool(_ACTION.search(content))


def _extract(text: str) -> tuple[str, list[str]]:
    """Replace stage directions by placeholders. Returns (text, directions)."""
    dirs: list[str] = []

    def keep(content: str) -> str:
        dirs.append(content.strip())
        return f" {_PH}{len(dirs) - 1}{_PH} "

    text = _STARS.sub("*", text)

    def pair(m: re.Match) -> str:
        content = m.group(1)
        before = text[:m.start()].rstrip()
        # "I *really* like you": emphasis inside a sentence, not a direction.
        mid_sentence = before and before[-1].isalnum() and m.end() < len(text.rstrip()) \
            and len(content.split()) == 1 and not is_direction(content)
        if mid_sentence:
            return content
        return keep(content)

    text = _PAIR.sub(pair, text)

    # OCR lost one of the two asterisks: "Seductively* And…" / "…fun. *winks"
    if text.count("*") == 1:
        i = text.index("*")
        before, after = text[:i].strip(), text[i + 1:].strip()
        bw, aw = before.split(), after.split()
        if before and 1 <= len(bw) <= 4 and not re.search(r"[.!?…,\"“]", before) \
                and _PH not in before:
            text = keep(before) + text[i + 1:]
        elif after and 1 <= len(aw) <= 4 and (not before or _SENT_END.search(before)
                                               or before.endswith(_PH)):
            text = text[:i] + keep(after)
    text = text.replace("*", "")

    # (sighs) / (giggles): only when the words are a known action, so "(I think)" stays.
    stripped = text.strip()
    whole = re.fullmatch(r"\(\s*(.+?)\s*\)", stripped)
    if not (whole and not is_direction(whole.group(1))):
        text = _PAREN.sub(lambda m: keep(m.group(1)) if len(m.group(1).split()) <= 5
                          and is_direction(m.group(1)) else m.group(0), text)
    return text, dirs


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.!?…])", r"\1", text)
    text = re.sub(r"^[\s,;:.]+", "", text)            # ", and then…" after a removed direction
    text = re.sub(r"([.!?…])[,;]", r"\1", text)
    return text.strip()


def _capitalize(text: str) -> str:
    m = re.search(r"[A-Za-z]", text)
    if m and text[:m.start()].strip(" \"“'") == "":
        return text[:m.start()] + text[m.start()].upper() + text[m.start() + 1:]
    return text


def clean(text: str) -> Cleaned:
    """The line without stage directions, hearts and the like."""
    if not text:
        return Cleaned("")
    raw, dirs = _extract(text)
    spoken = re.sub(_PH + r"\d+" + _PH, " ", raw)
    spoken = _TILDE.sub("", _NOTES.sub("", _HEARTS.sub("", spoken)))
    thought = re.fullmatch(r"\s*\(\s*(.+?)\s*\)\s*", spoken)   # Ren'Py inner monologue
    if thought:
        spoken = thought.group(1)
    if len(_CAPS.findall(spoken)) >= 2:               # don't spell "WHAT" out
        spoken = _capitalize(_CAPS.sub(lambda m: m.group(0).lower(), spoken))
    spoken = _tidy(spoken)
    if not _WORD.search(_TAG.sub("", spoken)):
        spoken = ""
    if dirs and spoken:                               # "*Nervously* uh, hi" -> "Uh, hi"
        spoken = _capitalize(spoken)
    return Cleaned(spoken, tuple(dirs), bool(thought))


# ------------------------------------------------------------ speaker-name tags
_THOUGHT_TAG = re.compile(r"\b(?:think|thought|inner|internal|monologue|mind"
                          r"|to (?:her|him|my|them|your)sel)", _I)
_NEUTRAL_TAG = re.compile(r"^(?:off-? ?screen|o\.?s\.?|v\.?o\.?|voice(?: only)?"
                          r"|(?:on the |over the )?(?:phone|radio|intercom|speaker|tv)"
                          r"|(?:phone|video) call|cell(?:phone)?|walkie(?:-talkie)?"
                          r"|cont'?d|continued|memory|flashback|distant"
                          r"|in the distance|announcement|broadcast)$", _I)
_NAME_TAG = re.compile(r"^(.+?)\s*[(\[（【]\s*([^()\[\]（）【】]{1,24}?)\s*[)\]）】]\s*$")
_PHONE_TAG = re.compile(r"\b(?:phone|call|cell|cellphone|mobile|video call|voicemail)\b", _I)
_RADIO_TAG = re.compile(r"\b(?:radio|intercom|walkie|walkie-talkie|speaker|loudspeaker|tv"
                        r"|television|p\.?a\.?|announcement|broadcast|earpiece|comms?)\b", _I)


def tag_effect(tag: str) -> str:
    """The sound a speaker-name tag stands for: "thought", "phone", "radio" or ""."""
    if _THOUGHT_TAG.search(tag):
        return "thought"
    if _PHONE_TAG.search(tag):
        return "phone"
    if _RADIO_TAG.search(tag):
        return "radio"
    return ""


def split_speaker_tag(name: str) -> tuple[str, str]:
    """("Zalton (thinking)") -> ("Zalton", "thought"); ("Mika [whispering]") ->
    ("Mika", ""). Unknown tags ("Bro (Mark)") and names that are only a tag are returned
    unchanged with no effect."""
    m = _NAME_TAG.match((name or "").strip())
    if not m:
        return name, ""
    base, tag = m.group(1).strip(), m.group(2).strip()
    known = _THOUGHT_TAG.search(tag) or _NEUTRAL_TAG.match(tag) or is_direction(tag)
    if not tag or not known or not base or not re.search(r"\w", base):
        return name, ""
    return base, tag_effect(tag)


# --------------------------------------------------- sounds inside the dialogue
# (pattern, tag, replace_text)  -- replace_text=True drops the matched text
_RULES: list[tuple[re.Pattern, str, bool]] = [
    (re.compile(r"\b(?:a?ha(?:ha)+|e?he(?:he)+|fufu(?:fu)*|ufufu|kuku(?:ku)*)\b[!.…~]*", _I),
     "[laughter]", False),
    # Only an actual "sigh" word; panting "Haa… haa…" is left for the voice to perform.
    (re.compile(r"(?:^|(?<=[\s\"“「]))sigh(?=[.…,!\s]|$)", _I), "[sigh]", False),
    # These tags *are* the sound: replace the word, or it's said twice ("Ah, ah!").
    (re.compile(r"\beh\s*\?!?|\beh!\?", _I), "[question-ei]", True),
    (re.compile(r"\b(?:huh|ah)\s*\?", _I), "[question-ah]", True),
    (re.compile(r"\boh\s*\?", _I), "[question-oh]", True),
    # Short surprise only ("Ah!", "Oh!"): long moans ("Ahhhh!", "Ohhh!") stay as text.
    (re.compile(r"\bahh?!", _I), "[surprise-ah]", True),
    (re.compile(r"\b(?:ohh?|whoa)!", _I), "[surprise-oh]", True),
    (re.compile(r"\bwah?!", _I), "[surprise-wa]", True),
    (re.compile(r"\b(?:hmph|hnn+)\b[.!]?", _I), "[dissatisfaction-hnn]", True),
    # A wordless "hm?". A long thoughtful "Hmmm..." stays text.
    (re.compile(r"\b(?:hm|mm)\s*\?", _I), "[question-en]", True),
]
# A wordless "yes" ("Mm-hm", "Uh-huh"): first, so its "huh"/"hm" isn't read as a question.
_RULES.insert(0, (re.compile(r"\b(?:mm-?hm+|mhm+|uh-huh)\b[.!?]?", _I),
                  "[confirmation-en]", True))


def add_tags(text: str, supported: set[str] | list[str] | None) -> str:
    if not text or not supported:
        return text
    supported = set(supported)
    out = text
    for pat, tag, replace in _RULES:
        if tag not in supported:
            continue

        def sub(m, tag=tag, replace=replace):
            # Don't tag twice (e.g. "Ahaha" right after a [laughter] already there).
            before = out_ref[0][max(0, m.start() - 14):m.start()]
            if tag in before:
                return m.group(0) if not replace else ""
            return tag if replace else f"{tag} {m.group(0)}"

        out_ref = [out]
        out = pat.sub(sub, out)
    return re.sub(r"\s{2,}", " ", out).strip()


def strip_tags(text: str) -> str:
    return re.sub(r"\s{2,}", " ", _TAG.sub("", text)).strip()
