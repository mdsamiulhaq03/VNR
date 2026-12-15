"""Share one game's cast as a single .zip, or keep it as a backup of just that game.

The file holds the game's characters (their voice designs, gender, aliases, volume, mood
settings, profile), their portraits, the game's fix-up rules, word list, hand-picked
moods and mood habits. It does NOT hold play time, line counts or history, and nothing
that only works on one PC: a voice clone made in VoiceStudio ("vs:<id>") is an id on
that PC's server. The voice design (preset and seed) is kept instead, and the other
PC makes the same designed voice itself.

Importing never overwrites what you already have unless asked: a character that exists
keeps its own voice and only gains what it lacks (extra aliases, a portrait, a profile).
Nothing from the file is trusted: it is size-limited, names are checked, images are
re-encoded.
"""
from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path

MARK = "vn_reader_cast.json"
FORMAT = "vn-reader-cast"
VERSION = 1

MAX_JSON = 5 * 1024 * 1024
MAX_IMAGE = 2 * 1024 * 1024
MAX_FILES = 600
_PORTRAIT = re.compile(r"^portraits/([0-9a-f]{16})\.png$")

# Per-character fields that belong to this PC or to history, not to the cast itself.
_LOCAL = ("lines", "first_seen", "unmet", "main_auto", "vs_profile_id", "legacy")
# The voice design: dropped when the other PC doesn't have the preset it names.
_DESIGN = ("preset", "preset_auto", "accent", "age", "age_override", "pitch", "style",
           "vibe", "seed", "variant_of")
# Game settings that travel with the cast.
_GAME_KEYS = ("heard_policy", "inner_effect", "emotion", "mood_fixes", "words")


def _clean_record(rec: dict) -> dict:
    out = {k: v for k, v in rec.items() if k not in _LOCAL}
    if str(out.get("voice_override") or "").startswith("vs:"):
        out["voice_override"] = ""                 # a clone id of this PC's VoiceStudio
    return out


def export_cast(cfg, game: str, dest: Path) -> dict:
    """Write the cast of `game` to dest (a .zip). Returns {"characters": n, "portraits": n}.
    The file is written to `<dest>.part` and renamed when complete."""
    from . import portraits
    dest = Path(dest)
    chars = {n: _clean_record(r) for n, r in cfg.characters(game).items()
             if isinstance(r, dict) and not r.get("unmet")}
    info = cfg.game_info(game)
    learn = (info.get("learn") or {}).get("rules") or []
    doc = {
        "format": FORMAT, "version": VERSION, "game": game, "made": time.time(),
        "presets_version": cfg.settings.presets_version,
        "characters": chars,
        "game_settings": {k: info[k] for k in _GAME_KEYS if k in info},
        "fixups": list(cfg.game_fixups(game)),
        "mood_rules": [r for r in learn if r.get("kind") == "mood"],
    }
    part = dest.with_name(dest.name + ".part")
    n_img = 0
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for rec in chars.values():
                pid = rec.get("portrait")
                f = portraits.path(cfg.path.parent, pid) if pid else None
                if f is not None:
                    z.write(f, f"portraits/{pid}.png")
                    n_img += 1
                elif pid:
                    rec.pop("portrait", None)      # the picture is gone: don't point at it
            z.writestr(MARK, json.dumps(doc, ensure_ascii=False, indent=1))
        from .jsonfile import _fsync_file
        _fsync_file(part)
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return {"characters": len(chars), "portraits": n_img}


def read_cast(src: Path) -> tuple[dict, dict[str, bytes]]:
    """(the cast document, {portrait id: png bytes}) from a share file. Raises ValueError
    for anything that is not a usable cast file (the reason is the message)."""
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"not a cast file ({e})") from e
    with z:
        infos = {i.filename: i for i in z.infolist()}
        if len(infos) > MAX_FILES:
            raise ValueError("too many files in it")
        if MARK not in infos:
            raise ValueError("not a VN Reader cast file")
        if infos[MARK].file_size > MAX_JSON:
            raise ValueError("the cast data is too large")
        try:
            doc = json.loads(z.read(MARK).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise ValueError(f"the cast data is damaged ({e})") from e
        if not isinstance(doc, dict) or doc.get("format") != FORMAT:
            raise ValueError("not a VN Reader cast file")
        if int(doc.get("version") or 0) > VERSION:
            raise ValueError("made by a newer VN Reader: update to open it")
        if not isinstance(doc.get("characters"), dict):
            raise ValueError("the cast data has no characters")
        images: dict[str, bytes] = {}
        for name, info in infos.items():
            m = _PORTRAIT.match(name)
            if m and info.file_size <= MAX_IMAGE:
                images[m.group(1)] = z.read(name)
    return doc, images


def summary(doc: dict) -> dict:
    return {"game": str(doc.get("game") or ""), "characters": len(doc["characters"]),
            "rules": len(doc.get("fixups") or [])}


def import_cast(cfg, game: str, src: Path, overwrite: bool = False) -> dict:
    """Add a share file's cast to `game`. Returns counts:
    {"added", "updated", "portraits", "rules", "words"}. overwrite=False keeps every
    existing character's own voice and settings."""
    from . import portraits
    from .config import NARRATOR
    from .presets import by_id
    doc, images = read_cast(src)
    known_presets = by_id(cfg.settings.presets)
    same_presets = int(doc.get("presets_version") or 0) == cfg.settings.presets_version
    report = {"added": 0, "updated": 0, "portraits": 0, "rules": 0, "words": 0}
    base = cfg.path.parent

    def portrait_for(rec: dict) -> str:
        raw = images.get(str(rec.get("portrait") or ""))
        if raw is None:
            return ""
        try:
            return portraits.save_bytes(base, raw)    # re-encoded: a new id on this PC
        except ValueError:
            return ""

    with cfg._lock:
        chars = cfg.characters(game)
        for name, rec in doc["characters"].items():
            if not isinstance(name, str) or not name.strip() or not isinstance(rec, dict):
                continue
            rec = _clean_record(rec)
            rec.pop("portrait_file", None)
            # a portrait brought in by the user is theirs: never replaced automatically
            rec.pop("portrait_src", None)
            rec.pop("portrait_score", None)
            have = chars.get(name)
            if rec.get("preset") and (rec["preset"] not in known_presets or not same_presets):
                for k in _DESIGN:                      # another voice set: design it afresh
                    rec.pop(k, None)
            if have is None:
                pid = portrait_for(rec)
                rec.pop("portrait", None)
                if pid:
                    rec["portrait"] = pid
                    rec["portrait_src"] = "manual"
                    report["portraits"] += 1
                chars[name] = rec
                if name != NARRATOR and "preset" not in rec:
                    cfg.character(game, name)          # a voice for it (keeps the rest)
                report["added"] += 1
                continue
            changed = False
            for k, v in rec.items():
                if k == "portrait":
                    continue
                if k == "aliases":
                    merged = list(dict.fromkeys(list(have.get("aliases") or []) + list(v)))
                    if merged != have.get("aliases"):
                        have["aliases"], changed = merged, True
                elif overwrite or k not in have or have.get(k) in (None, "", [], {}):
                    if have.get(k) != v:
                        have[k], changed = v, True
            if rec.get("portrait") and (overwrite or not have.get("portrait")):
                pid = portrait_for(rec)
                if pid:
                    if have.get("portrait"):
                        portraits.delete(base, have["portrait"])
                    have["portrait"], changed = pid, True
                    have["portrait_src"] = "manual"
                    have.pop("portrait_score", None)
                    report["portraits"] += 1
            report["updated"] += changed
        info = cfg.game_info(game)
        gs = doc.get("game_settings") or {}
        for k in _GAME_KEYS:
            if k not in gs:
                continue
            if k == "mood_fixes" and isinstance(gs[k], dict):
                info.setdefault("mood_fixes", {}).update(
                    {a: b for a, b in gs[k].items() if overwrite or a not in info["mood_fixes"]})
            elif k == "words" and isinstance(gs[k], list):
                before = len(cfg.game_words(game))
                for w in gs[k]:
                    if isinstance(w, str):
                        cfg.add_game_word(game, w)
                report["words"] = len(cfg.game_words(game)) - before
            elif overwrite or k not in info:
                info[k] = gs[k]
        rules = cfg.game_fixups(game)
        have_rules = {(r.get("find", "").lower(), r.get("replace", "")) for r in rules}
        for r in doc.get("fixups") or []:
            if isinstance(r, dict) and r.get("find") and \
                    (r["find"].lower(), r.get("replace", "")) not in have_rules:
                rules.append({k: r[k] for k in ("find", "replace", "whole_word",
                                                "case_sensitive", "regex") if k in r})
                report["rules"] += 1
        learn = info.setdefault("learn", {})
        mine = learn.setdefault("rules", [])
        ids = {r.get("id") for r in mine}
        vetoed = set(learn.get("vetoed") or [])
        for r in doc.get("mood_rules") or []:
            if isinstance(r, dict) and r.get("kind") == "mood" and r.get("id") not in ids \
                    and r.get("id") not in vetoed:
                mine.append(r)
        cfg.save()
    return report
