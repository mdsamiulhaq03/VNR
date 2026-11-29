"""Cover art for the Games library: read from the game's folder once, kept next to
settings.json, survives the folder being deleted, follows renames and merges."""
import shutil

from PIL import Image

from app import covers
from app.config import Config


def _game(tmp_path, name="SH-0.6", art="gui/main_menu.png", size=(1920, 1080)):
    folder = tmp_path / name
    p = folder / "game" / art
    p.parent.mkdir(parents=True)
    _art(size).save(p)
    return folder


def _art(size=(1920, 1080)):
    """A picture (not a flat panel): a gradient."""
    im = Image.linear_gradient("L").resize(size).convert("RGB")
    return Image.merge("RGB", (im.getchannel(0), Image.new("L", size, 40),
                               im.getchannel(0).rotate(90, expand=False)))


def test_cover_is_made_once_and_survives_the_folder(tmp_path):
    base = tmp_path / "data"
    folder = _game(tmp_path)
    assert covers.find_art(folder).name == "main_menu.png"
    out = covers.make(base, "Studio Hearts", folder)
    assert out == covers.cached(base, "Studio Hearts")
    with Image.open(out) as im:
        assert im.size == covers.SIZE and im.format == "JPEG"
    shutil.rmtree(folder)                       # a new version replaced the old folder
    assert covers.cached(base, "Studio Hearts") is not None
    assert covers.make(base, "Other", folder) is None      # gone: nothing to read
    assert covers.make(base, "Other", "") is None


def test_game_menu_art_and_odd_names(tmp_path):
    base = tmp_path / "data"
    folder = _game(tmp_path, art="gui/game_menu.png", size=(1280, 720))
    name = 'Weird: name / with "chars"?'
    assert covers.make(base, name, folder) is not None
    assert covers.cached(base, name).parent == base / "covers"


def test_broken_art_never_raises(tmp_path):
    folder = tmp_path / "G"
    (folder / "game" / "gui").mkdir(parents=True)
    (folder / "game" / "gui" / "main_menu.png").write_bytes(b"not a png")
    assert covers.make(tmp_path / "data", "G", folder) is None


def test_cover_follows_rename_and_merge(tmp_path):
    cfg = Config(tmp_path / "settings.json")
    base = tmp_path
    covers.make(base, "Old", _game(tmp_path, "OldDir"))
    cfg.settings.games["Old"] = {"exe": "old.exe"}
    assert cfg.rename_game("Old", "New") == "New"
    assert covers.cached(base, "New") and not covers.cached(base, "Old")
    covers.make(base, "B", _game(tmp_path, "BDir"))
    cfg.settings.games["B"] = {"exe": "b.exe"}
    assert cfg.merge_game("New", "B")
    assert covers.cached(base, "B") and covers.cached(base, "New")   # B keeps its own


def test_art_inside_an_rpa_archive(tmp_path):
    """Many Ren'Py games pack gui/ images in an archive (e.g. Eden's cache.rpa)."""
    import io
    from tests.test_game_scripts import _write_rpa
    buf = io.BytesIO()
    _art((1280, 720)).save(buf, "PNG")
    folder = tmp_path / "Eden"
    (folder / "game").mkdir(parents=True)
    _write_rpa(folder / "game" / "cache.rpa", {"gui/main_menu.png": buf.getvalue()})
    art = covers.find_art(folder)
    assert isinstance(art, tuple) and art[1] == "gui/main_menu.png"
    assert covers.make(tmp_path / "data", "Eden", folder) is not None


def test_menu_folder_takes_the_biggest_image(tmp_path):
    folder = tmp_path / "DS"
    parts = folder / "game" / "gui" / "main_menu"
    parts.mkdir(parents=True)
    Image.new("RGB", (40, 40)).save(parts / "button.png")
    big = parts / "background.png"
    Image.effect_noise((1280, 720), 60).convert("RGB").save(big)
    assert covers.find_art(folder) == big


# ---- flat panels, logos, VNDB ----
def test_flat_panel_is_never_a_cover(tmp_path):
    """The Nature of Magic: gui/game_menu.png is one plain colour."""
    folder = tmp_path / "NoM"
    gui = folder / "game" / "gui"
    gui.mkdir(parents=True)
    Image.new("RGB", (1920, 1080), (47, 56, 63)).save(gui / "game_menu.png")
    Image.new("RGBA", (1920, 1080), (0, 0, 0, 10)).save(gui / "main_menu.png")
    assert covers.find_art(folder) is None
    menu = folder / "game" / "images" / "Main Menu"
    menu.mkdir(parents=True)
    _art().save(menu / "mm cer1.png")
    Image.new("RGB", (300, 80), (1, 2, 3)).save(menu / "start_hover.png")
    assert covers.find_art(folder).name == "mm cer1.png"


def test_old_flat_cover_is_made_again(tmp_path):
    base = tmp_path / "data"
    p = covers.cache_path(base, "NoM")
    p.parent.mkdir(parents=True)
    Image.new("RGB", covers.SIZE, (47, 56, 63)).save(p, "JPEG")   # made by v1
    assert covers.cached(base, "NoM") is None
    _art(covers.SIZE).save(p, "JPEG")
    assert covers.cached(base, "NoM") == p and covers.meta(base, "NoM")["v"] >= 2


def test_logo_is_found_and_trimmed(tmp_path):
    base = tmp_path / "data"
    folder = _game(tmp_path, "NoM")
    logo = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
    logo.paste((250, 200, 90, 255), (100, 200, 700, 400))
    (folder / "game" / "images").mkdir()
    logo.save(folder / "game" / "images" / "logo.png")
    Image.new("RGBA", (64, 64), (9, 9, 9, 255)).save(folder / "game" / "gui" /
                                                     "window_icon.png")
    assert covers.find_logo(folder).name == "logo.png"
    covers.make(base, "NoM", folder)
    with Image.open(covers.cached_logo(base, "NoM")) as im:
        assert im.size == (576, covers.LOGO_H)          # margins gone, 3:1 kept


def test_window_icon_is_the_fallback_logo(tmp_path):
    folder = _game(tmp_path, "SSP")
    Image.new("RGBA", (64, 64), (9, 9, 9, 255)).save(folder / "game" / "gui" /
                                                     "window_icon.png")
    assert covers.find_logo(folder).name == "window_icon.png"


def test_names_to_search_vndb_with():
    assert covers.tidy_name("Eden-Ch6-Part1-pc") == "Eden"
    assert covers.tidy_name("TheNatureOfMagic-PartFour-pc") == "The Nature Of Magic"
    assert covers.tidy_name("Summer.Scent.v0.6.8.Part1b-Steam") == "Summer Scent"
    names = covers.search_names("Eden-Ch6-Part1-pc", {"exe": "Eden.exe"})
    assert names[:2] == ["Eden", "Eden-Ch6-Part1-pc"]       # the clean title first


NOM = {"id": "v54158", "title": "The Nature of Magic", "alttitle": None,
       "image": {"url": "https://t.vndb.org/cv/20/101520.jpg", "sexual": 0,
                 "dims": [1478, 400]},
       "screenshots": [{"url": "https://t.vndb.org/sf/54/1.jpg", "sexual": 1.6,
                        "dims": [2560, 1440]},
                       {"url": "https://t.vndb.org/sf/51/2.jpg", "sexual": 0,
                        "dims": [1920, 1079]}]}


class _Resp:
    def __init__(self, data=None, content=b""):
        self._d, self.content = data, content

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class _Session:
    """VNDB, recorded: no network in tests."""

    def __init__(self, results):
        self.results, self.posts, self.gets = results, [], []

    def post(self, url, json=None, timeout=None):
        self.posts.append(json)
        return _Resp({"results": self.results(json) if callable(self.results)
                      else self.results})

    def get(self, url, timeout=None):
        import io
        self.gets.append(url)
        buf = io.BytesIO()
        _art((1478, 400)).save(buf, "JPEG")
        return _Resp(content=buf.getvalue())


def test_best_image_is_wide_and_safe():
    assert covers.best_image(NOM) == NOM["image"]["url"]          # a wide cover
    tall = {**NOM, "image": {"url": "c.jpg", "sexual": 0, "dims": [600, 900]}}
    assert covers.best_image(tall) == "https://t.vndb.org/sf/51/2.jpg"   # never the 1.6
    only = {"image": {"url": "c.jpg", "sexual": 1.8, "dims": [600, 900]},
            "screenshots": [{"url": "s.jpg", "sexual": 1.9, "dims": [1920, 1080]}]}
    assert covers.best_image(only) == "s.jpg"         # nothing safe: still a picture


def test_exact_match_is_used_automatically(tmp_path, monkeypatch):
    monkeypatch.setattr(covers, "_last_call", [0.0])
    other = {**NOM, "id": "v1", "title": "The Nature of Magic 2"}
    s = _Session([other, NOM])
    got, sure = covers.vndb_search(["The Nature of Magic"], s)
    assert sure and got[0]["id"] == "v54158"
    out = covers.vndb_auto(tmp_path, "The Nature of Magic", {}, s)
    assert out == covers.cached(tmp_path, "The Nature of Magic")
    assert covers.meta(tmp_path, "The Nature of Magic")["source"] == "vndb"


def test_unsure_match_is_not_used_automatically(tmp_path):
    s = _Session([{**NOM, "title": "Natsuiro Mikan"}, {**NOM, "title": "Summer Scent 2"}])
    assert covers.vndb_auto(tmp_path, "Summer Scent", {}, s) is None and not s.gets


def test_chosen_vndb_entry_is_looked_up_by_id(tmp_path):
    s = _Session([NOM])
    covers.vndb_auto(tmp_path, "Eden-Ch6-Part1-pc", {"vndb_id": "v54158"}, s)
    assert s.posts[0]["filters"] == ["id", "=", "v54158"]


def test_a_vndb_cover_is_not_replaced_from_the_folder(tmp_path):
    base = tmp_path / "data"
    covers.vndb_save(base, "G", NOM, _Session([NOM]))
    before = covers.cache_path(base, "G").read_bytes()
    covers.make(base, "G", _game(tmp_path, "G"))
    assert covers.cache_path(base, "G").read_bytes() == before


def test_vndb_offline_never_raises(tmp_path):
    class Down:
        def post(self, *a, **k):
            raise OSError("no network")
    assert covers.vndb_auto(tmp_path, "G", {}, Down()) is None


def test_old_flat_cover_without_new_art_is_dropped(tmp_path):
    base = tmp_path / "data"
    p = covers.cache_path(base, "NoM")
    p.parent.mkdir(parents=True)
    Image.new("RGB", covers.SIZE, (47, 56, 63)).save(p, "JPEG")   # made by v1
    folder = tmp_path / "NoM"
    (folder / "game").mkdir(parents=True)
    assert covers.make(base, "NoM", folder) is None
    assert covers.cached(base, "NoM") is None and covers.logo_checked(base, "NoM")



def test_several_games_with_the_title_are_not_sure(tmp_path):
    a = {**NOM, "id": "v1", "title": "Eden", "released": "1998-08-14",
         "developers": [{"name": "Forester"}]}
    b = {**NOM, "id": "v2", "title": "Eden", "released": "2026-05-22",
         "developers": [{"name": "FnB Productions"}]}
    got, sure = covers.vndb_search(["Eden"], _Session([a, b]))
    assert not sure and [x["id"] for x in got] == ["v1", "v2"]
    assert covers.describe(b) == "Eden  (2026, FnB Productions)"
    assert covers.vndb_auto(tmp_path, "Eden", {}, _Session([a, b])) is None


def test_a_later_name_with_an_exact_match_wins():
    def answer(body):
        q = body["filters"][2]
        return [{**NOM, "title": "Something Else"}] if q == "Eden-Ch6" else             [{**NOM, "id": "v9", "title": "Eden Ch6"}]
    got, sure = covers.vndb_search(["Eden-Ch6", "Eden Ch6"], _Session(answer))
    assert sure and got[0]["id"] == "v9"
