"""Cover art and logos for the Games library.

From the game's own files first: Ren'Py games ship a main-menu background
(game/gui/main_menu.png, or an image under images/ named like it) and often a logo
(images/logo.png, gui/logo.png, else the window icon). Flat panels (gui/game_menu.png is
often a plain tinted square) are never used as a cover. A small copy of each is kept in
%APPDATA%\\VNReader\\covers, so they stay when the game's folder is deleted for a new
version.

A game with no usable art of its own can have its cover looked up on VNDB (vndb.org,
public API, no key): only the game's name is sent. A note next to each cover
(`<hash>.json`) says where it came from; a cover from VNDB is never replaced by a
remake from the folder.

Making a cover reads big images (and VNDB is on the network): call make() / vndb_*
off the UI thread.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import time
from pathlib import Path

SIZE = (480, 270)          # 16:9 thumbnail
LOGO_H = 192               # px: the cached logo's height (at most)
VERSION = 2                # covers made before this are checked once (flat = remade)
FLAT = 12.0                # luminance standard deviation below this: a plain panel
_EXT = (".png", ".jpg", ".jpeg", ".webp")
_MENU = ("gui/main_menu.png", "gui/main_menu.jpg", "gui/main_menu.webp")
_MENU2 = ("gui/game_menu.png", "gui/game_menu.jpg", "gui/game_menu.webp")
_MENU_WORDS = re.compile(r"main[ _-]?menu|mainmenu|title[ _-]?screen|menu[ _-]?bg|"
                         r"bg[ _-]?menu|key[ _-]?art|title", re.I)
_LOGO = re.compile(r"(^|/)(game[ _-]?)?logo[^/]*\.(png|webp)$", re.I)
_SKIP = re.compile(r"(^|/)(overlay|phone|button|buttons|bar|frame|slider|scrollbar|"
                   r"textbox|namebox|choice|nvl|skip|notify|quick)(/|_|\.)|"
                   r"(hover|idle|insensitive|selected|pressed|button|btn)[^/]*$", re.I)


def _hash(game: str) -> str:
    return hashlib.sha1(game.encode("utf-8")).hexdigest()[:16]


def cache_path(base: Path, game: str) -> Path:
    """Where this game's cover is kept: base is the folder holding settings.json; the
    file is named by a hash of the game's name (any name is a safe file name)."""
    return Path(base) / "covers" / (_hash(game) + ".jpg")


def logo_path(base: Path, game: str) -> Path:
    return Path(base) / "covers" / (_hash(game) + "-logo.png")


def poster_path(base: Path, game: str) -> Path:
    """The game's tall (2:3) cover for the library grid."""
    return Path(base) / "covers" / (_hash(game) + "-poster.jpg")


def backdrop_path(base: Path, game: str) -> Path:
    """A soft, blurred copy of the banner, painted behind the game's page."""
    return Path(base) / "covers" / (_hash(game) + "-backdrop.jpg")


def meta_path(base: Path, game: str) -> Path:
    return Path(base) / "covers" / (_hash(game) + ".json")


def meta(base: Path, game: str) -> dict:
    try:
        m = json.loads(meta_path(base, game).read_text("utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_meta(base: Path, game: str, **m) -> None:
    try:
        p = meta_path(base, game)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"v": VERSION, "t": time.time(), **m}), "utf-8")
    except OSError:
        pass


def _update_meta(base: Path, game: str, **m) -> None:
    _write_meta(base, game, **{**{k: v for k, v in meta(base, game).items()
                                  if k not in ("v", "t")}, **m})


def logo_checked(base: Path, game: str) -> bool:
    """The game's folder was searched for a logo (by this version)."""
    return bool(meta(base, game).get("logo_checked"))


def is_flat(im) -> bool:
    """A plain panel, not art: one colour (or nearly), or mostly see-through."""
    from PIL import Image, ImageStat
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        alpha = ImageStat.Stat(rgba.getchannel("A")).mean[0]
        if alpha < 60:
            return True
        bg = Image.new("RGB", rgba.size, (0, 0, 0))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        im = bg
    small = im.convert("L").resize((96, 54), Image.NEAREST)
    return ImageStat.Stat(small).stddev[0] < FLAT


def cached(base: Path, game: str) -> Path | None:
    """The game's cover file, or None (none yet, or an old flat one to be remade)."""
    p = cache_path(base, game)
    if not p.is_file():
        return None
    if meta(base, game).get("v", 0) >= VERSION:
        return p
    try:                                    # made by an older version: check it once
        from PIL import Image
        with Image.open(p) as im:
            flat = is_flat(im)
    except Exception:
        flat = True
    if flat:
        return None
    _write_meta(base, game, source="game")
    return p


def cached_logo(base: Path, game: str) -> Path | None:
    p = logo_path(base, game)
    return p if p.is_file() else None


# ---------------------------------------------------------------- the game's files
# The index of loose and archived images lives in game_scripts.game_images.
from .game_scripts.game_images import GameImages as _Source  # noqa: E402


def _art_candidates(src: _Source) -> list[str]:
    names = src.names()
    low = {n.lower(): n for n in names}
    out = [low[c] for c in _MENU if c in low]
    sub = [n for n in names if n.lower().startswith("gui/main_menu/")]   # a folder of parts
    out += sorted(sub, key=src.size, reverse=True)[:1]
    menu = [n for n in names if _MENU_WORDS.search(n) and not _SKIP.search(n)
            and not _LOGO.search(n)]
    out += sorted(menu, key=src.size, reverse=True)[:6]
    out += [low[c] for c in _MENU2 if c in low]
    return list(dict.fromkeys(out))


def _logo_candidates(src: _Source) -> list[str]:
    names = src.names()
    logos = [n for n in names if _LOGO.search(n) and not _SKIP.search(n)]
    pref = sorted(logos, key=lambda n: (not n.lower().startswith(("images/", "gui/")),
                                        n.count("/"), -src.size(n)))
    icon = [n for n in names if n.lower() in ("gui/window_icon.png", "gui/window_icon.webp")]
    return pref[:4] + icon


def find_art(folder: str | Path):
    """The game's cover art: a file Path, or (archive Path, name inside it) for art
    packed in an .rpa archive. Flat panels are skipped. None when there's none."""
    if not folder:
        return None
    try:
        src = _Source(folder)
    except OSError:
        return None
    for n in _art_candidates(src):
        try:
            with src.open(n) as im:
                wide = im.height and 1.2 <= im.width / im.height <= 2.8
                if im.width >= 640 and im.height >= 300 and wide and not is_flat(im):
                    return src.ref(n)
        except Exception:
            continue
    return None


def find_logo(folder: str | Path):
    if not folder:
        return None
    try:
        src = _Source(folder)
    except OSError:
        return None
    for n in _logo_candidates(src):
        try:
            with src.open(n) as im:
                rgba = im.convert("RGBA")
                from PIL import ImageStat
                if ImageStat.Stat(rgba.getchannel("A")).mean[0] >= 8 and rgba.width >= 32:
                    return src.ref(n)
        except Exception:
            continue
    return None


def _open_art(art):
    from PIL import Image
    if isinstance(art, tuple):                        # inside an .rpa archive
        from .game_scripts.rpa import RpaArchive
        return Image.open(io.BytesIO(RpaArchive(art[0]).read(art[1])))
    return Image.open(art)


def _save_cover(base: Path, game: str, im, **source) -> Path:
    from PIL import Image, ImageOps
    from .jsonfile import write_bytes_atomic
    im = ImageOps.fit(im.convert("RGB"), SIZE, Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    dst = cache_path(base, game)
    dst.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(dst, buf.getvalue())
    kept = meta(base, game).get("poster_source")
    if kept and "poster_source" not in source:      # the poster's own source stays
        source["poster_source"] = kept
    _write_meta(base, game, **source)
    return dst


def _save_logo(base: Path, game: str, im) -> Path:
    from PIL import Image
    from .jsonfile import write_bytes_atomic
    im = im.convert("RGBA")
    box = im.getchannel("A").getbbox()
    if box:
        im = im.crop(box)                         # no empty margins around the logo
    if im.height > LOGO_H:
        im = im.resize((max(1, round(im.width * LOGO_H / im.height)), LOGO_H),
                       Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    dst = logo_path(base, game)
    dst.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(dst, buf.getvalue())
    return dst


def make(base: Path, game: str, folder: str | Path) -> Path | None:
    """Make (or remake) the cached cover and logo from the game folder. Returns the
    cover, or None when the game has no usable art (or the folder is gone). A cover
    from VNDB is kept (only the logo is made then). Never raises."""
    old = meta(base, game)
    try:
        logo = find_logo(folder)
        if logo is not None:
            with _open_art(logo) as im:
                _save_logo(base, game, im)
    except Exception:
        pass
    if meta(base, game).get("source") in ("vndb", "user") and cache_path(base, game).is_file():
        if folder and Path(folder).is_dir():
            _update_meta(base, game, logo_checked=True)
        return cache_path(base, game)
    art = find_art(folder)
    out = None
    if art is not None:
        try:
            with _open_art(art) as im:
                out = _save_cover(base, game, im, source="game")
        except Exception:
            out = None
    if out is None and old.get("v", 0) < VERSION and cached(base, game) is None:
        try:
            cache_path(base, game).unlink(missing_ok=True)   # an old flat one
        except OSError:
            pass
    if folder and Path(folder).is_dir():
        _update_meta(base, game, logo_checked=True)
    return out


# ---------------------------------------------------------------- poster, backdrop
POSTER = (400, 600)        # 2:3
BACKDROP = (960, 540)


def cached_poster(base: Path, game: str) -> Path | None:
    p = poster_path(base, game)
    return p if p.is_file() else None


def cached_backdrop(base: Path, game: str) -> Path | None:
    p = backdrop_path(base, game)
    return p if p.is_file() else None


def _older(a: Path, b: Path) -> bool:
    """a is missing, or older than b."""
    try:
        return not a.is_file() or (b.is_file() and a.stat().st_mtime < b.stat().st_mtime)
    except OSError:
        return True


def _save_jpeg(dst: Path, im, quality: int = 86) -> Path:
    from .jsonfile import write_bytes_atomic
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=quality)
    dst.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(dst, buf.getvalue())
    return dst


POSTER_V = 2               # composed posters made before this are made again


def compose_poster(base: Path, game: str, force: bool = False) -> Path | None:
    """A tall cover made from the wide one: the banner cropped to fill it (a little
    above the middle, where faces usually are), darker towards the bottom, with the
    game's logo there when it has a see-through background (a logo on a plain box
    would look pasted on). Only made when the game has no poster of its own (VNDB box
    art or the user's file), and remade when the banner changes. None when there's no
    banner. Never raises."""
    p = poster_path(base, game)
    m = meta(base, game)
    src = m.get("poster_source", "")
    banner = cached(base, game)
    if banner is None or (src in ("user", "vndb") and p.is_file()):
        return p if p.is_file() else None
    if not force and p.is_file() and not _older(p, banner) and             m.get("poster_v", 0) >= POSTER_V:
        return p
    try:
        from PIL import Image, ImageOps, ImageStat
        with Image.open(banner) as im:
            bg = ImageOps.fit(im.convert("RGB"), POSTER, Image.LANCZOS, centering=(0.5, 0.4))
        shade = Image.linear_gradient("L").resize(POSTER)          # 0 top -> 255 bottom
        shade = shade.point(lambda v: 0 if v < 130 else int((v - 130) * 0.9))
        dark = Image.new("RGB", POSTER, (11, 10, 18))
        bg = Image.composite(dark, bg, shade)
        logo = cached_logo(base, game)
        if logo is not None:
            with Image.open(logo) as lg:
                lg = lg.convert("RGBA")
                alpha = ImageStat.Stat(lg.getchannel("A")).mean[0]
                if alpha < 235:                   # a real cut-out logo, not a box
                    k = min(330 / lg.width, 150 / lg.height, 1.8)
                    lg = lg.resize((max(1, round(lg.width * k)), max(1, round(lg.height * k))),
                                   Image.LANCZOS)
                    x = (POSTER[0] - lg.width) // 2
                    y = round(POSTER[1] * 0.80 - lg.height / 2)
                    bg.paste(lg, (x, y), lg)
        _save_jpeg(p, bg)
        _update_meta(base, game, poster_source="composed", poster_v=POSTER_V)
        return p
    except Exception:
        return p if p.is_file() else None


def make_backdrop(base: Path, game: str) -> Path | None:
    """The blurred banner behind the game's page (made again when the banner
    changes). None without a banner. Never raises."""
    p = backdrop_path(base, game)
    banner = cached(base, game)
    if banner is None:
        return p if p.is_file() else None
    if not _older(p, banner):
        return p
    try:
        from PIL import Image, ImageFilter, ImageOps
        with Image.open(banner) as im:
            bg = ImageOps.fit(im.convert("RGB"), BACKDROP, Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(14))
        return _save_jpeg(p, bg, 80)
    except Exception:
        return p if p.is_file() else None


def set_image(base: Path, game: str, file: str | Path, kind: str = "poster") -> Path:
    """Use the user's own picture as the game's poster ("poster") or wide cover
    ("banner"). It is never replaced by art from the game's folder or from VNDB.
    Raises OSError / PIL errors for a file that isn't a picture."""
    from PIL import Image, ImageOps
    with Image.open(file) as im:
        im.load()
        if kind == "banner":
            out = _save_cover(base, game, im, source="user",
                              **{k: v for k, v in meta(base, game).items()
                                 if k in ("poster_source", "logo_checked")})
            backdrop_path(base, game).unlink(missing_ok=True)
            if meta(base, game).get("poster_source") == "composed":
                compose_poster(base, game, force=True)
            return out
        dst = _save_jpeg(poster_path(base, game), ImageOps.fit(im.convert("RGB"), POSTER,
                                                               Image.LANCZOS))
    _update_meta(base, game, poster_source="user")
    return dst


def clear_image(base: Path, game: str, kind: str = "poster") -> None:
    """Forget the user's (or VNDB's) picture: the poster is composed again from the
    banner; the banner is made again from the game's folder."""
    try:
        if kind == "banner":
            cache_path(base, game).unlink(missing_ok=True)
            backdrop_path(base, game).unlink(missing_ok=True)
            m = {k: v for k, v in meta(base, game).items() if k not in ("v", "t", "source")}
            _write_meta(base, game, **m)
        else:
            poster_path(base, game).unlink(missing_ok=True)
            _update_meta(base, game, poster_source="")
    except OSError:
        pass


def rename(base: Path, old: str, new: str) -> None:
    """A game was renamed or merged: its cover goes with it (if the new name has none)."""
    for f in (cache_path, logo_path, meta_path, poster_path, backdrop_path):
        src, dst = f(base, old), f(base, new)
        try:
            if src.is_file() and not dst.exists():
                src.replace(dst)
        except OSError:
            pass


# ---------------------------------------------------------------- VNDB
VNDB_API = "https://api.vndb.org/kana/vn"
SAFE = 0.5                 # VNDB's "sexual" vote (0-2): below this counts as safe
_FIELDS = ("id, title, alttitle, released, description, developers.name, image.url, "
           "image.sexual, "
           "image.dims, screenshots.url, screenshots.sexual, screenshots.dims, "
           "screenshots.thumbnail")
MAX_TRIES = 4              # names searched at most (VNDB: one request a second)
_last_call = [0.0]


def search_names(game: str, info: dict) -> list[str]:
    """Names to search VNDB with, best first: the game's own name, its Ren'Py name,
    then its window title, .exe and folder names with versions and platforms removed
    ("Eden-Ch6-Part1-pc" -> "Eden")."""
    out = [game, info.get("renpy_name") or "", info.get("title") or ""]
    exe = info.get("exe") or ""
    if exe:
        out.append(Path(exe).stem)
    if info.get("path"):
        p = Path(info["path"])
        out += [p.name, p.parent.name]
    clean = []
    for n in out:
        for v in (tidy_name(n), n):            # the cleaned-up title first
            v = v.strip()
            if len(v) >= 2 and v.lower() not in {c.lower() for c in clean}:
                clean.append(v)
    return clean


def tidy_name(name: str) -> str:
    """A folder / exe name as a title: "TheNatureOfMagic-PartFour-pc" -> "The Nature
    Of Magic", "Eden-Ch6-Part1-pc" -> "Eden", "SSP-0.11R.SP-pc" -> "SSP"."""
    n = re.sub(r"[_.]+", " ", name or "")
    n = re.split(r"[-_ ](?=(?:v?\d|ch(?:apter)?\s*\d|ep(?:isode)?\s*\d|part\s*\w|pc\b|win\b|"
                 r"mac\b|linux\b|android\b|steam\b|final\b|demo\b|public\b|patreon\b))",
                 n, maxsplit=1, flags=re.I)[0]
    n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)          # CamelCase -> words
    return re.sub(r"\s+", " ", n).strip(" -")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def vndb_query(filters: list, results: int = 8, session=None) -> list[dict]:
    """One VNDB request (at most one a second). Raises on network trouble."""
    import requests
    wait = 1.0 - (time.monotonic() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.monotonic()
    body = {"filters": filters, "fields": _FIELDS, "results": results}
    if filters and filters[0] == "search":
        body["sort"] = "searchrank"
    r = (session or requests).post(VNDB_API, json=body, timeout=15)
    r.raise_for_status()
    got = r.json().get("results") or []
    return [x for x in got if isinstance(x, dict)]


def vndb_search(names: list[str], session=None) -> tuple[list[dict], bool]:
    """(results, sure): VNDB's entries for the first name with an exact title match
    (those first), else for the first name that found anything. `sure` = exactly one
    entry has that title (several games called "Eden": the user picks)."""
    first: list[dict] = []
    for n in names[:MAX_TRIES]:
        got = vndb_query(["search", "=", n], session=session)
        if not got:
            continue
        want = _norm(n)
        exact = [x for x in got if want in (_norm(x.get("title")), _norm(x.get("alttitle")))]
        if exact:
            rest = [x for x in got if x not in exact]
            return exact + rest, len(exact) == 1
        first = first or got
    return first, False


def describe(entry: dict) -> str:
    """"Eden  (2026, FnB Productions)" for the picker."""
    year = (entry.get("released") or "")[:4]
    devs = ", ".join(d.get("name", "") for d in (entry.get("developers") or [])[:2]
                     if isinstance(d, dict) and d.get("name"))
    extra = ", ".join(x for x in (year if year.isdigit() else "", devs) if x)
    alt = entry.get("alttitle") or ""
    return (entry.get("title") or "?") + (f"  ({extra})" if extra else "") + \
        (f"  ·  {alt}" if alt and alt != entry.get("title") else "")


def best_image(entry: dict, allow_explicit: bool = False) -> str:
    """The URL to use as the banner: the cover when it's wide (VNDB has many 1478×400
    banners), else the widest safe screenshot, else the cover."""
    img = entry.get("image") or {}
    shots = entry.get("screenshots") or []

    def safe(x):
        return allow_explicit or float(x.get("sexual") or 0) < SAFE

    dims = img.get("dims") or [0, 0]
    if img.get("url") and safe(img) and dims[1] and dims[0] / dims[1] >= 1.5:
        return img["url"]
    good = [s for s in shots if s.get("url") and safe(s)]
    if good:
        return max(good, key=lambda s: (s.get("dims") or [0])[0])["url"]
    if img.get("url") and safe(img):
        return img["url"]
    if not allow_explicit:
        return best_image(entry, True)
    return ""


def box_art(entry: dict) -> str:
    """The entry's cover as a poster (tall, and safe), or ""."""
    img = entry.get("image") or {}
    dims = img.get("dims") or [0, 0]
    if img.get("url") and float(img.get("sexual") or 0) < SAFE and dims[0] and \
            dims[1] / dims[0] >= 1.15:
        return img["url"]
    return ""


def vndb_save(base: Path, game: str, entry: dict, session=None) -> Path | None:
    """Download the entry's banner and keep it as the game's cover; its box art becomes
    the poster (unless the user chose one). A cover the user chose is kept. None on
    failure."""
    import requests
    from PIL import Image, ImageOps
    out = None
    url = best_image(entry)
    if url and meta(base, game).get("source") != "user":
        r = (session or requests).get(url, timeout=20)
        r.raise_for_status()
        with Image.open(io.BytesIO(r.content)) as im:
            keep = {k: v for k, v in meta(base, game).items() if k in ("poster_source",
                                                                        "logo_checked")}
            out = _save_cover(base, game, im, source="vndb", id=entry.get("id", ""),
                              title=entry.get("title", ""), **keep)
    box = box_art(entry)
    if box and meta(base, game).get("poster_source") != "user":
        try:
            r = (session or requests).get(box, timeout=20)
            r.raise_for_status()
            with Image.open(io.BytesIO(r.content)) as im:
                _save_jpeg(poster_path(base, game),
                           ImageOps.fit(im.convert("RGB"), POSTER, Image.LANCZOS))
            _update_meta(base, game, poster_source="vndb")
            out = out or poster_path(base, game)
        except Exception:
            pass
    return out


_BB_URL = re.compile(r"\[url=[^\]]*\](.*?)\[/url\]", re.I | re.S)
_BB_SPOILER = re.compile(r"\[spoiler\].*?\[/spoiler\]", re.I | re.S)
_BB_TAG = re.compile(r"\[/?[a-z]+(=[^\]]*)?\]", re.I)


def clean_description(text: str) -> str:
    """VNDB's description without its markup: links keep their words, spoilers go."""
    t = _BB_SPOILER.sub("", text or "")
    t = _BB_URL.sub(r"\1", t)
    t = _BB_TAG.sub("", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def vndb_metadata(entry: dict) -> dict:
    """The game facts VNDB has: developer, description, release year (only the ones
    it has; empty ones are left out)."""
    devs = ", ".join(d.get("name", "") for d in (entry.get("developers") or [])[:2]
                     if isinstance(d, dict) and d.get("name"))
    year = (entry.get("released") or "")[:4]
    out = {"developer": devs, "description": clean_description(entry.get("description") or ""),
           "released": year if year.isdigit() else "", "vndb_id": entry.get("id", "")}
    return {k: v for k, v in out.items() if v}


def vndb_auto(base: Path, game: str, info: dict, session=None) -> Path | None:
    """The automatic lookup for a game with no art of its own: only a sure match (an
    exact title, or the VNDB entry chosen before) is used. Never raises."""
    from . import applog
    try:
        vid = info.get("vndb_id") or ""
        if vid:
            got = vndb_query(["id", "=", vid], 1, session)
            entry = got[0] if got else None
        else:
            got, sure = vndb_search(search_names(game, info), session)
            entry = got[0] if got and sure else None
        if entry is None:
            return None
        return vndb_save(base, game, entry, session)
    except Exception as e:
        applog.log("games", f"{game}: couldn't get a cover from VNDB ({e})")
        return None
