"""A game updated to a new version (new folder, new .exe name, old one deleted) keeps
its play time, notes, cast, reading area and hook; two entries for one game merge."""
import shutil
import time
from pathlib import Path

from app import backup
from app.config import Config
from app.game_scripts import renpy_hook
from app.game_scripts.detect import best_exe, exe_stem
from app.playtime import PlayClock, PlayLog
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def _renpy_game(folder: Path, exe: str, title: str = "Studio Hearts") -> Path:
    (folder / "game").mkdir(parents=True)
    (folder / "renpy").mkdir()
    (folder / "game" / "options.rpy").write_text(f'define config.name = _("{title}")\n',
                                                 "utf-8")
    (folder / exe).write_bytes(b"MZ")
    return folder


def test_exe_stem_and_best_exe():
    assert exe_stem("StudioHearts-0.5.exe") == exe_stem("StudioHearts-0.6.1.exe")
    assert exe_stem("Studio_Hearts-v0.7-pc.exe") == "studiohearts"
    assert exe_stem("Game 2.exe") == "game"
    assert best_exe(["Other.exe", "StudioHearts-0.6.exe"], "StudioHearts-0.5.exe") \
        == "StudioHearts-0.6.exe"
    assert best_exe(["A.exe", "Same.exe"], "same.exe") == "Same.exe"
    assert best_exe(["Main.exe"], "Gone.exe") == "Main.exe"
    assert best_exe([], "x.exe") == ""


def test_relink_exe_moves_reading_area_and_window(tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.game_info("G")["exe"] = "G-0.5.exe"
    cfg.window_regions("G-0.5.exe")["text"] = [0.1, 0.7, 0.8, 0.2]
    cfg.settings.target_window = {"exe": "G-0.5.exe", "title": "G"}
    cfg.relink_exe("G", "G-0.5.exe", "G-0.6.exe")
    assert cfg.game_info("G")["exe"] == "G-0.6.exe"
    assert cfg.window_regions("G-0.6.exe")["text"] == [0.1, 0.7, 0.8, 0.2]
    assert cfg.settings.target_window["exe"] == "G-0.6.exe"


def test_merge_game_and_playlog(tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.game_info("Old").update(exe="old.exe", lines=10, last_played=5, tags=["a"])
    cfg.game_info("New").update(exe="new.exe", lines=3, path="C:/new", tags=["b"])
    cfg.character("Old", "Mila")["lines"] = 7
    cfg.character("Old", "Only")["lines"] = 2
    cfg.character("New", "Mila")["lines"] = 1
    cfg.game_fixups("Old").append({"find": "Ml", "replace": "Mila"})
    cfg.game_fixups("New").append({"find": "ml", "replace": "mila"})
    cfg.settings.ocr_profile = "Old"
    assert cfg.merge_game("Old", "New")
    g = cfg.settings.games
    assert "Old" not in g and g["New"]["lines"] == 13 and g["New"]["exe"] == "new.exe"
    assert g["New"]["path"] == "C:/new" and g["New"]["tags"] == ["b", "a"]
    chars = cfg.characters("New")
    assert chars["Mila"]["lines"] == 8 and chars["Only"]["lines"] == 2
    assert len(cfg.game_fixups("New")) == 1            # same rule, not added twice
    assert cfg.settings.ocr_profile == "New" and "Old" not in cfg.settings.voices

    log = PlayLog(tmp_path / "p.json")
    for name, start in (("Old", 100.0), ("New", 50.0)):
        c = PlayClock(log, name, now=start)
        c.session.seconds = 60
        c.flush()
    log.mark_seen("Old", "a:1")
    log.mark_seen("New", "a:2")
    log.set_notes("Old", "Day 3")
    assert log.merge("Old", "New")
    assert "Old" not in log.games
    assert [s.start for s in log.sessions("New")] == [50.0, 100.0]
    assert log.total_seconds("New") == 120 and log.seen_count("New") == 2
    assert log.game("New")["notes"] == "Day 3"
    assert not log.merge("Old", "New")


def test_auto_backup_keeps_the_newest(tmp_path):
    (tmp_path / "settings.json").write_text("{}", "utf-8")
    for _ in range(7):
        assert backup.auto_backup(tmp_path, keep=3)
    assert len(list(tmp_path.glob("auto-backup-*.zip"))) == 3


def test_new_version_folder_keeps_everything(win, app, tmp_path, monkeypatch):
    g = win.game
    old = _renpy_game(tmp_path / "StudioHearts-0.5-pc", "StudioHearts-0.5.exe")
    renpy_hook.install(old)
    win.cfg.game_info(g).update(path=str(old), exe="StudioHearts-0.5.exe", engine="renpy")
    win.cfg.window_regions("StudioHearts-0.5.exe")["text"] = [0.1, 0.7, 0.8, 0.2]
    win.cfg.character(g, "Mila")["lines"] = 40
    win.playlog.set_notes(g, "Aida route")
    c = PlayClock(win.playlog, g, now=time.time() - 100)
    c.session.seconds = 90
    c.flush()
    win.cfg.game_info(g)["hook"] = True
    shutil.rmtree(old)                                 # the old version is deleted
    assert win.game_missing(g)

    win.tabs.setCurrentWidget(win.games_view)
    app.processEvents()
    win.games_view.show_game(g)
    assert win.games_view.missing_banner is not None   # "Locate new version…"

    new = _renpy_game(tmp_path / "StudioHearts-0.6-pc", "StudioHearts-0.6.exe")
    monkeypatch.setattr("app.ui.main_window.QFileDialog.getExistingDirectory",
                        lambda *a, **k: str(new))
    monkeypatch.setattr("app.ui.main_window.confirm", lambda *a, **k: False)
    win._game_folder_dialog(g)

    info = win.cfg.game_info(g)
    assert info["path"] == str(new) and info["exe"] == "StudioHearts-0.6.exe"
    assert win.cfg.window_regions("StudioHearts-0.6.exe")["text"] == [0.1, 0.7, 0.8, 0.2]
    assert renpy_hook.installed(new)                   # hook put back without asking
    assert win.cfg.characters(g)["Mila"]["lines"] == 40
    assert win.playlog.game(g)["notes"] == "Aida route"
    assert win.playlog.total_seconds(g) >= 90
    assert not win.game_missing(g)
    data = Path(win.cfg.path).parent
    assert list(data.glob("auto-backup-*.zip"))
    win.games_view.show_game(g)
    assert win.games_view.missing_banner is None


def test_running_new_version_is_recognised(win, tmp_path, monkeypatch):
    g = win.game
    old = _renpy_game(tmp_path / "v1", "Hearts-1.0.exe", title="Hearts")
    win.cfg.game_info(g).update(path=str(old), exe="Hearts-1.0.exe", engine="renpy",
                                renpy_name="Hearts")
    win.playlog.set_notes(g, "keep me")
    shutil.rmtree(old)
    new = _renpy_game(tmp_path / "v2", "Hearts-2.0.exe", title="Hearts")
    asked = []
    monkeypatch.setattr("app.ui.main_window.confirm",
                        lambda *a, **k: asked.append(a) or True)
    # Same Ren'Py title, old copy gone: moved over without a question.
    assert win._version_of(str(new), "Hearts-2.0.exe", "Hearts") == g
    assert not asked
    assert win.cfg.game_info(g)["exe"] == "Hearts-2.0.exe"
    assert win.cfg.game_info(g)["path"] == str(new)


def test_a_guess_asks_first(win, tmp_path, monkeypatch):
    g = win.game
    old = tmp_path / "v1"
    old.mkdir()
    (old / "Moon-1.0.exe").write_bytes(b"MZ")
    win.cfg.game_info(g).update(path=str(old), exe="Moon-1.0.exe")
    new = tmp_path / "v2"
    new.mkdir()
    (new / "Moon-2.0.exe").write_bytes(b"MZ")
    monkeypatch.setattr("app.ui.main_window.confirm", lambda *a, **k: False)
    assert win._version_of(str(new), "Moon-2.0.exe", "") == ""     # said no: a new game
    assert win.cfg.game_info(g)["exe"] == "Moon-1.0.exe"
    monkeypatch.setattr("app.ui.main_window.confirm", lambda *a, **k: True)
    assert win._version_of(str(new), "Moon-2.0.exe", "") == g
    assert win.cfg.game_info(g)["exe"] == "Moon-2.0.exe"


def test_merge_two_entries_in_the_app(win, app):
    g = win.game
    win.cfg.game_info("Old copy").update(exe="old.exe", lines=5)
    win.cfg.character("Old copy", "Aida")["lines"] = 5
    win.playlog.set_notes("Old copy", "old notes")
    win.playlog.save()
    win._use_game("Old copy")
    assert win._merge_game("Old copy", g, ask=False)
    assert win.game == g
    assert "Old copy" not in win.cfg.settings.games and "Old copy" not in win.playlog.games
    assert win.cfg.characters(g)["Aida"]["lines"] == 5
    assert "old notes" in win.playlog.game(g)["notes"]
