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
    Image.new("RGB", size, (200, 40, 90)).save(p)
    return folder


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
    folder = _game(tmp_path, art="gui/game_menu.png", size=(300, 900))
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
    Image.new("RGB", (1280, 720), (10, 120, 200)).save(buf, "PNG")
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
