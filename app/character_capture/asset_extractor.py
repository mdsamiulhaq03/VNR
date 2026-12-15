"""Portraits from the game's own image files (loose or in .rpa archives).

Which files show a character comes from, in order of trust:
  1. the exact image the hook says is on screen ("eileen happy"), via the script's
     `image` statements or Ren'Py's automatic names (images/eileen happy.png);
  2. other images of the character's image tag (Character(image=...), the say tag);
  3. files whose path names the character.
Interface art, backgrounds, CGs and icons are left out by path and by shape. The faces
on each candidate are checked: one face, sharp, big enough. Neutral expressions are
preferred. Results are cached per game, so archives are read once. No Qt here.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

from ..game_scripts.game_images import GameImages
from . import renpy_extractor
from .models import CaptureResult, QualityPolicy

MAX_CANDIDATES = 24
_UI = re.compile(
    r"(^|/)(gui|ui|interface|menus?|buttons?|bgs?|backgrounds?|cgs?|events?|cutscenes?|"
    r"fx|effects?|overlays?|particles?|icons?|textbox|namebox|frames?|bars?|sliders?|"
    r"choice|achievements?|gallery|thumbnails?|maps?|items?|logos?|screens?|transitions?|"
    r"title|credits|splash|phone|hud|cursors?|weather|scenes?|locations?)(/|_|-|\s|\.|$)|"
    r"(^|/)(bg|cg|ev|evt|scene)[ _-]|"
    r"(hover|idle|insensitive|selected|pressed|button|btn)[^/]*$", re.I)
_NEUTRAL = re.compile(r"(neutral|normal|default|base|smile|happy|calm|idle_face|"
                      r"regular|standard)", re.I)
_NEGATIVE = re.compile(r"(cry|crying|angry|shock|blush|naked|nude|dark|shadow|"
                       r"silhouette|\bsil\b|hurt|tears|scared|closed|sleep|"
                       r"injur|blood|back|behind|nsfw|lewd)", re.I)
# Folders of character pictures (a cast or profile screen): used even under gui/.
_CAST_DIR = re.compile(r"(^|/)(characters?|chars?|cast|portraits?|profiles?|people|"
                       r"sprites?|faces?|avatars?)/", re.I)
_BUTTONISH = re.compile(r"(hover|idle|insensitive|selected|pressed|button|btn|locked|"
                        r"thumb|icon)[^/]*$", re.I)


def _words(s: str) -> list[str]:
    """'gui/Characters/Olivia1.png' -> ['gui', 'characters', 'olivia', '1', 'png']."""
    return re.findall(r"[a-z]+|\d+", s.lower())


def _ui_path(n: str) -> bool:
    if _CAST_DIR.search(n):
        return bool(_BUTTONISH.search(n))
    return bool(_UI.search(n))


def _stem_name(path: str) -> str:
    """Ren'Py's automatic image name for a file under images/ ("eileen happy")."""
    stem = Path(path).stem.lower()
    return " ".join(stem.replace("_", " ").split())


class AssetIndex:
    """The images of one game, matched to characters."""

    def __init__(self, folder: str | Path, cache_dir: Path | None = None, script=None):
        self.folder = str(folder)
        self.images = GameImages(folder)
        self.sig = self.images.signature()
        self.script = script
        self._lock = threading.Lock()
        self.cache_file = None
        if cache_dir:
            h = hashlib.sha1(self.folder.lower().encode("utf-8")).hexdigest()[:16]
            self.cache_file = Path(cache_dir) / f"{h}.json"
        self._cache = self._load_cache()

    # ------------------------------------------------------------ cache
    def _load_cache(self) -> dict:
        if self.cache_file and self.cache_file.is_file():
            try:
                d = json.loads(self.cache_file.read_text("utf-8"))
                if isinstance(d, dict) and d.get("sig") == self.sig:
                    return d
            except (OSError, ValueError):
                pass
        return {"sig": self.sig, "chars": {}}

    def _save_cache(self) -> None:
        if not self.cache_file:
            return
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._cache), "utf-8")
            tmp.replace(self.cache_file)
        except OSError:
            pass

    def cached(self, name: str) -> dict:
        return dict(self._cache["chars"].get(name) or {})

    # ------------------------------------------------------------ candidates
    def _script_files(self, image_name: str) -> list[str]:
        sc = self.script
        files = (getattr(sc, "images", None) or {}).get(image_name) or []
        out = []
        for f in files[:1]:                    # a Composite's first file is its base
            n = self.images.resolve(f)
            if n:
                out.append(n)
        return out

    def candidates(self, name: str, tags=(), sprite=None) -> list[tuple[str, float, str]]:
        """[(asset name, relevance 0..1, why)], most relevant first."""
        names = self.images.names()
        found: dict[str, tuple[float, str]] = {}

        def add(n: str, rel: float, why: str, trusted: bool = False):
            if not n or (not trusted and _ui_path(n)):
                return
            if n not in found or found[n][0] < rel:
                found[n] = (rel, why)

        tags = [t for t in dict.fromkeys([*(tags or ()), getattr(sprite, "tag", "")]) if t]
        # 1. the exact image on screen
        if sprite is not None and sprite.tag:
            exact = sprite.name
            for n in self._script_files(exact):
                add(n, 1.0, f"the image on screen ({exact})", trusted=True)
            for n in names:
                if _stem_name(n) == exact and n.lower().startswith("images/"):
                    add(n, 1.0, f"the image on screen ({exact})", trusted=True)
        # 2. the character's image tag
        imgs = getattr(self.script, "images", None) or {}
        for t in tags:
            t = t.lower()
            for iname in imgs:
                if iname.split()[0].lower() == t:
                    for n in self._script_files(iname):
                        add(n, 0.8, f"image {iname}", trusted=True)
            for n in names:
                w = _stem_name(n).split()
                if w and w[0] == t and n.lower().startswith("images/"):
                    add(n, 0.75, f"named after the tag {t}")
        # 3. the name in the path
        nw = [w for w in _words(name) if len(w) >= 3]
        if nw:
            joined = "".join(nw)
            for n in names:
                ws = _words(n)
                if all(w in ws for w in nw):
                    add(n, 0.5 + (0.1 if _CAST_DIR.search(n) else 0.0),
                        "the name in the file's path")
                elif len(joined) >= 4 and Path(n).stem.lower().startswith(joined):
                    add(n, 0.4, "a file named after the character")
        rejected = set(self._cache["chars"].get(name, {}).get("rejected") or [])
        out = [(n, r, why) for n, (r, why) in found.items() if n not in rejected]

        def rank(item):
            n, rel, _why = item
            bonus = 0.08 if _NEUTRAL.search(n) else 0.0
            bonus -= 0.12 if _NEGATIVE.search(n) else 0.0
            return -(rel + bonus), -self.images.size(n)
        out.sort(key=rank)
        return out[:MAX_CANDIDATES]

    # ------------------------------------------------------------ extraction
    def _looks_like_character(self, img) -> str:
        """"" when the image could be a character; else why not."""
        w, h = img.size
        if min(w, h) < 128:
            return "too small (an icon)"
        alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
        if alpha:
            from .cropper import alpha_trim
            _t, box = alpha_trim(img)
            if box is None:
                return "fully transparent"
        # A full-screen picture named after the character is allowed: the face finders
        # still need exactly one person in it.
        return ""

    @staticmethod
    def _scene(img) -> bool:
        """An opaque, screen-shaped picture (a scene, not a sprite)."""
        w, h = img.size
        alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
        return not alpha and 1.2 <= w / max(1, h) <= 2.4 and w >= 960

    def extract(self, name: str, tags=(), sprite=None, policy: QualityPolicy | None = None,
                tried=frozenset(), find=None) -> tuple:
        """(best CaptureResult | None, reasons). The best eligible candidate wins;
        among good ones, the more relevant and neutral one."""
        pol = policy or QualityPolicy()
        reasons: list[str] = []
        cands = self.candidates(name, tags, sprite)
        if not cands:
            return None, ["no image of this character found in the game's files"]
        with self._lock:
            rec = self._cache["chars"].setdefault(name, {})
        best_name = rec.get("best")
        if best_name:                                  # the match found before first
            cands.sort(key=lambda c: c[0] != best_name)
        results = []
        rejected = list(rec.get("rejected") or [])
        for n, rel, why in cands:
            key = f"asset:{n}"
            if key in tried:
                continue
            try:
                with self.images.open(n) as im:
                    im.load()
                    img = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else \
                        im.convert("RGB")
            except Exception as e:
                reasons.append(f"{n}: can't be read ({e})")
                continue
            bad = self._looks_like_character(img)
            if bad:
                reasons.append(f"{n}: {bad}")
                rejected.append(n)
                continue
            res, why2 = renpy_extractor.from_image(img, "asset", pol, key, find,
                                                   {"asset": n, "why": why,
                                                    "relevance": rel,
                                                    "scene": self._scene(img)})
            if res is None or not res.report.ok:
                reasons.append(f"{n}: {why2}" + (f" ({', '.join(res.report.fails)})"
                                                 if res is not None else ""))
                rejected.append(n)
                if res is not None:
                    results.append(res)
                continue
            results.append(res)
            if res.eligible(pol) and rel >= 0.75 and not _NEGATIVE.search(n) and                     not res.meta.get("scene"):
                break                                  # good enough, and the right one
        good = [r for r in results if r.report.ok]

        def rank(r: CaptureResult):
            n = r.meta.get("asset", "")
            bonus = 3.0 if _NEUTRAL.search(n) else 0.0
            bonus -= 5.0 if _NEGATIVE.search(n) else 0.0
            bonus -= 5.0 if r.meta.get("scene") else 0.0       # a sprite is better
            return r.score + 10.0 * float(r.meta.get("relevance", 0)) + bonus
        best = max(good, key=rank) if good else (
            max(results, key=lambda r: r.score) if results else None)
        with self._lock:
            rec["rejected"] = list(dict.fromkeys(rejected))[-200:]
            if best is not None and best.eligible(pol):
                rec["best"], rec["score"] = best.meta.get("asset"), round(best.score, 1)
            self._save_cache()
        return best, reasons


_indexes: dict[str, AssetIndex] = {}
_ix_lock = threading.Lock()


def index_for(folder: str, cache_dir: Path | None = None, script=None) -> AssetIndex | None:
    """One index per game folder for the whole session (rebuilt when its files
    change)."""
    if not folder or not Path(folder).is_dir():
        return None
    key = str(Path(folder)).lower()
    with _ix_lock:
        ix = _indexes.get(key)
    if ix is not None:
        if script is not None:
            ix.script = script
        return ix
    try:
        ix = AssetIndex(folder, cache_dir, script)
    except OSError:
        return None
    with _ix_lock:
        _indexes[key] = ix
    return ix
