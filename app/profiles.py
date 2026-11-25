"""Character profiles: who a character is, so AI casting can pick a fitting voice.

Stored in the character record, per game: settings.voices[game][name]["profile"] =
{field: {"value": str, "source": "ai" | "user"}}. A field the user typed is "user" and is
never overwritten by automatic analysis; "Regenerate" only replaces "ai" fields.
Records without a profile (older settings) simply have an empty one.
"""
from __future__ import annotations

# (key, label, placeholder / examples)
FIELDS: list[tuple[str, str, str]] = [
    ("personality", "Personality", "Shy, Confident, Aggressive, Playful, Calm, Tsundere, "
                                   "Kuudere…"),
    ("description", "Description", "A short description of the character"),
    ("story_role", "Story role", "Protagonist, Antagonist, Supporting, Narrator…"),
    ("speaking_style", "Speaking style", "Soft, Deep, Energetic, Sarcastic, Formal, "
                                         "Casual…"),
    ("voice_direction", "Voice direction", "How they should sound when they speak"),
    ("accent", "Accent", "Optional preferred accent"),
    ("pitch", "Pitch", "Optional pitch preference"),
    ("notes", "Notes", "Anything else for AI casting"),
]
KEYS = [k for k, _l, _h in FIELDS]
LABELS = {k: l for k, l, _h in FIELDS}
HINTS = {k: h for k, _l, h in FIELDS}

PERSONALITIES = ["Shy", "Confident", "Aggressive", "Playful", "Calm", "Cheerful", "Cold",
                 "Tsundere", "Kuudere", "Yandere", "Dandere", "Seductive", "Serious",
                 "Mysterious", "Sarcastic", "Gentle", "Arrogant"]
STORY_ROLES = ["Protagonist", "Love interest", "Antagonist", "Supporting", "Side character",
               "Narrator", "Mentor", "Rival", "Family"]
SPEAKING_STYLES = ["Soft", "Deep", "Energetic", "Sarcastic", "Formal", "Casual", "Sultry",
                   "Bubbly", "Cold", "Gruff", "Whispery"]

# Fields the model may fill for a character with only a few lines (no inventing).
FEW_LINES = 5
FEW_LINE_FIELDS = ("description", "story_role", "speaking_style")
MAX_LEN = 300


def get(rec: dict) -> dict[str, dict]:
    """The record's profile, cleaned ({} for older records)."""
    raw = rec.get("profile") if isinstance(rec, dict) else None
    out: dict[str, dict] = {}
    if not isinstance(raw, dict):
        return out
    for k in KEYS:
        f = raw.get(k)
        if isinstance(f, str):                       # tolerate a bare string
            f = {"value": f, "source": "user"}
        if isinstance(f, dict) and str(f.get("value") or "").strip():
            out[k] = {"value": str(f["value"]).strip()[:MAX_LEN],
                      "source": "ai" if f.get("source") == "ai" else "user"}
    return out


def value(rec: dict, key: str) -> str:
    return (get(rec).get(key) or {}).get("value", "")


def values(rec: dict) -> dict[str, str]:
    return {k: f["value"] for k, f in get(rec).items()}


def basic(name: str, narrator: bool = False) -> dict[str, dict]:
    """The profile a new character starts with: facts only, nothing invented."""
    return {"story_role": {"value": "Narrator", "source": "ai"}} if narrator else {}


def set_user(rec: dict, key: str, text: str) -> None:
    """The user typed a field ('' clears it)."""
    if key not in KEYS:
        return
    prof = get(rec)
    text = (text or "").strip()[:MAX_LEN]
    if text:
        prof[key] = {"value": text, "source": "user"}
    else:
        prof.pop(key, None)
    rec["profile"] = prof


def merge_ai(rec: dict, suggested: dict, lines: int | None = None,
             replace_ai: bool = True) -> list[str]:
    """Put the model's suggestions into the profile. User fields are never touched;
    existing AI fields are replaced only when replace_ai. With few lines only the
    basic fields are filled. Returns the keys changed."""
    if not isinstance(suggested, dict):
        return []
    prof = get(rec)
    allowed = FEW_LINE_FIELDS if lines is not None and lines < FEW_LINES else KEYS
    changed = []
    for k in allowed:
        v = suggested.get(k)
        v = str(v).strip()[:MAX_LEN] if isinstance(v, (str, int, float)) else ""
        cur = prof.get(k)
        if cur and cur["source"] == "user":
            continue
        if cur and not replace_ai:
            continue
        if not v or v.lower() in ("unknown", "n/a", "none", "-"):
            continue
        if cur and cur["value"] == v:
            continue
        prof[k] = {"value": v, "source": "ai"}
        changed.append(k)
    rec["profile"] = prof
    return changed


def clear_ai(rec: dict) -> None:
    """Drop the AI-filled fields (before regenerating); user fields stay."""
    rec["profile"] = {k: f for k, f in get(rec).items() if f["source"] == "user"}


def user_preferences(rec: dict) -> dict[str, str]:
    """What the user asked for themselves (hard constraints for casting)."""
    return {k: f["value"] for k, f in get(rec).items() if f["source"] == "user"}


def search_text(rec: dict) -> str:
    return " ".join(f["value"] for f in get(rec).values()).lower()


def for_prompt(rec: dict) -> dict:
    """The profile as sent to the model: values, and which ones the user set."""
    prof = get(rec)
    return {"fields": {k: f["value"] for k, f in prof.items()},
            "set_by_user": sorted(k for k, f in prof.items() if f["source"] == "user")}
