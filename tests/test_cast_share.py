import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import cast_share, portraits
from app.config import NARRATOR, Config


def _cfg(tmp_path, name="a"):
    d = tmp_path / name
    d.mkdir()
    return Config(d / "settings.json")


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 30, 30)).save(b, "PNG")
    return b.getvalue()


def _source(tmp_path):
    """A game with a cast: a portrait, an alias, a clone id, a counter, rules, words."""
    c = _cfg(tmp_path, "src")
    c.character("G", "Mila")
    c.character("G", "Yuki")
    c.character("G", NARRATOR)
    pid = portraits.save_bytes(c.path.parent, _png())
    rec = c.characters("G")["Mila"]
    rec.update(portrait=pid, aliases=["Mlia"], lines=500, volume=1.3, voice_override="vs:abc",
               main_cast=True)
    c.characters("G")["Yuki"].update(unmet=True)
    c.game_fixups("G").append({"find": "Eldoria", "replace": "El-dor-ia", "whole_word": True})
    c.add_game_word("G", "Eldoria")
    info = c.game_info("G")
    info["heard_policy"] = "skip"
    info["mood_fixes"] = {"abc123": "sad"}
    info["learn"] = {"counts": {}, "vetoed": [], "rules": [
        {"id": "mood|Mila|angry|", "kind": "mood", "who": "Mila", "a": "angry", "b": ""},
        {"id": "speaker|Mlia|Mila", "kind": "speaker", "a": "Mlia", "b": "Mila"}]}
    c.save()
    return c, pid


def test_export_then_import_into_a_fresh_pc(tmp_path):
    src, pid = _source(tmp_path)
    f = tmp_path / "cast.zip"
    out = cast_share.export_cast(src, "G", f)
    assert out == {"characters": 2, "portraits": 1}           # Yuki was "unmet": left out
    dst = _cfg(tmp_path, "dst")
    rep = cast_share.import_cast(dst, "Other name", f)
    assert (rep["added"], rep["portraits"], rep["rules"], rep["words"]) == (2, 1, 1, 1)
    mila = dst.characters("Other name")["Mila"]
    assert mila["aliases"] == ["Mlia"] and mila["volume"] == 1.3
    assert "lines" not in mila and "first_seen" not in mila   # history stays behind
    assert mila["voice_override"] == ""                       # a clone id of the other PC
    assert mila["preset"]                                     # it got a designed voice
    assert portraits.path(dst.path.parent, mila["portrait"])  # a new file on this PC
    assert mila["portrait"] != pid
    assert dst.game_fixups("Other name")[0]["find"] == "Eldoria"
    info = dst.game_info("Other name")
    assert info["heard_policy"] == "skip" and info["mood_fixes"] == {"abc123": "sad"}
    assert [r["id"] for r in info["learn"]["rules"]] == ["mood|Mila|angry|"]   # mood only
    assert dst.alias_map("Other name") == {"mlia": "Mila"}


def test_nothing_of_the_export_is_machine_local(tmp_path):
    src, _ = _source(tmp_path)
    f = tmp_path / "cast.zip"
    cast_share.export_cast(src, "G", f)
    doc, _imgs = cast_share.read_cast(f)
    text = json.dumps(doc)
    assert "vs:abc" not in text and '"lines"' not in text
    assert str(tmp_path) not in text                          # no folder paths either


def test_import_keeps_what_you_already_have(tmp_path):
    src, _ = _source(tmp_path)
    f = tmp_path / "cast.zip"
    cast_share.export_cast(src, "G", f)
    dst = _cfg(tmp_path, "dst")
    mine = dst.character("G", "Mila")
    mine.update(volume=0.8, aliases=["Mi"], voice_override="sapi:Zira", lines=7)
    before_preset = mine["preset"]
    rep = cast_share.import_cast(dst, "G", f)
    m = dst.characters("G")["Mila"]
    assert rep["added"] == 1 and rep["updated"] == 1          # Narrator added, Mila gained
    assert m["volume"] == 0.8 and m["voice_override"] == "sapi:Zira"   # yours wins
    assert m["preset"] == before_preset and m["lines"] == 7
    assert sorted(m["aliases"]) == ["Mi", "Mlia"]             # extras are added
    assert m["portrait"]                                      # she had none: gains it
    rep2 = cast_share.import_cast(dst, "G", f)
    assert rep2["added"] == 0 and rep2["rules"] == 0 and rep2["words"] == 0   # idempotent
    assert len(dst.game_fixups("G")) == 1


def test_overwrite_replaces_the_design_fields(tmp_path):
    src, _ = _source(tmp_path)
    f = tmp_path / "cast.zip"
    cast_share.export_cast(src, "G", f)
    dst = _cfg(tmp_path, "dst")
    dst.character("G", "Mila")["volume"] = 0.8
    cast_share.import_cast(dst, "G", f, overwrite=True)
    assert dst.characters("G")["Mila"]["volume"] == 1.3


def test_a_voice_set_from_another_version_is_designed_afresh(tmp_path):
    src, _ = _source(tmp_path)
    f = tmp_path / "cast.zip"
    cast_share.export_cast(src, "G", f)
    dst = _cfg(tmp_path, "dst")
    doc, imgs = cast_share.read_cast(f)
    doc["presets_version"] = 999
    doc["characters"]["Mila"]["preset"] = "gone-voice"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr(cast_share.MARK, json.dumps(doc))
    cast_share.import_cast(dst, "G", f)
    assert dst.characters("G")["Mila"]["preset"] not in ("", "gone-voice", None)


# ---- a hostile or damaged file ------------------------------------------------------
def _zip(tmp_path, files: dict, name="x.zip") -> Path:
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return p


@pytest.mark.parametrize("files, why", [
    ({"a.txt": "x"}, "not a VN Reader"),
    ({cast_share.MARK: "{not json"}, "damaged"),
    ({cast_share.MARK: json.dumps({"format": "other", "characters": {}})}, "not a VN Reader"),
    ({cast_share.MARK: json.dumps({"format": cast_share.FORMAT, "version": 99,
                                   "characters": {}})}, "newer"),
    ({cast_share.MARK: json.dumps({"format": cast_share.FORMAT, "version": 1})}, "no characters"),
])
def test_unusable_files_are_refused_with_a_reason(tmp_path, files, why):
    with pytest.raises(ValueError, match=why):
        cast_share.read_cast(_zip(tmp_path, files))


def test_not_a_zip_and_too_many_files(tmp_path):
    bad = tmp_path / "x.zip"
    bad.write_bytes(b"hello")
    with pytest.raises(ValueError, match="not a cast file"):
        cast_share.read_cast(bad)
    many = {f"f{i}.txt": "x" for i in range(cast_share.MAX_FILES + 1)}
    many[cast_share.MARK] = "{}"
    with pytest.raises(ValueError, match="too many"):
        cast_share.read_cast(_zip(tmp_path, many, "many.zip"))


def test_odd_entries_cannot_escape_or_bring_bad_images(tmp_path):
    doc = {"format": cast_share.FORMAT, "version": 1, "game": "G",
           "characters": {"Mila": {"portrait": "0123456789abcdef", "gender": "female"},
                          "": {"x": 1}, "Bad": "not a dict"}}
    f = _zip(tmp_path, {cast_share.MARK: json.dumps(doc),
                        "portraits/0123456789abcdef.png": b"this is not an image",
                        "../evil.png": _png(), "portraits/../../evil.png": _png(),
                        "portraits/notanid.png": _png()})
    d = _cfg(tmp_path, "dst")
    rep = cast_share.import_cast(d, "G", f)
    assert rep["added"] == 1 and rep["portraits"] == 0       # the bad image was refused
    assert "portrait" not in d.characters("G")["Mila"]
    assert not (tmp_path / "evil.png").exists()
    assert list(d.characters("G")) == ["Mila"]
    _doc, imgs = cast_share.read_cast(f)
    assert list(imgs) == ["0123456789abcdef"]                # only well-formed names


def test_a_failed_export_leaves_no_half_file(tmp_path, monkeypatch):
    src, _ = _source(tmp_path)
    f = tmp_path / "cast.zip"
    monkeypatch.setattr("zipfile.ZipFile.writestr", lambda *a, **k: (_ for _ in ()).throw(
        OSError("disk full")))
    with pytest.raises(OSError):
        cast_share.export_cast(src, "G", f)
    assert not f.exists() and not Path(str(f) + ".part").exists()


# ---- the window ---------------------------------------------------------------------
def test_window_export_then_add_a_cast_file(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    win.cfg.character("Share Test", "Mila")["volume"] = 1.4
    f = tmp_path / "share.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(f), ""))
    win._export_cast("Share Test")
    assert f.is_file() and "Saved 1 characters" in toasts[-1]

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(win, "_auto_backup", lambda: None)
    win._import_cast("Brand New")
    assert win.cfg.characters("Brand New")["Mila"]["volume"] == 1.4
    assert toasts[-1].startswith("Added 1 new")


def test_window_refuses_a_bad_file_without_changing_anything(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"nope")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    before = dict(win.cfg.characters(win.game))
    win._import_cast(win.game)
    assert "isn't a usable cast file" in toasts[-1]
    assert win.cfg.characters(win.game) == before
