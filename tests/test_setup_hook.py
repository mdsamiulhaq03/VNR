"""Setup guide, Ren'Py game: install the hook instead of marking areas."""
import time

import pytest

from app.game_scripts import renpy_hook


@pytest.fixture
def renpy_game(win, tmp_path, monkeypatch):
    (tmp_path / "game").mkdir()
    (tmp_path / "renpy").mkdir()
    (tmp_path / "game" / "script.rpy").write_text('label start:\n    "Hi."\n', "utf-8")
    win.cfg.game_info(win.game).update(path=str(tmp_path), engine="renpy")
    monkeypatch.setattr("app.winapi.list_windows", lambda: [])
    win._open_setup_guide()
    g = win._guide
    g.go(1)
    yield g, tmp_path
    g.close()
    win._hook_live = False


def test_renpy_game_offers_the_hook_first(renpy_game):
    g, _path = renpy_game
    assert g.hook_state() == "install"
    assert not g.hook_box.isHidden() and not g.b_hook.isHidden()
    assert g.areas_box.isHidden()                       # marking areas can be skipped
    assert g.rows[1].title.text() == "Connect the game"


def test_install_then_wait_then_connected(renpy_game, win):
    g, path = renpy_game
    g._install_hook()
    assert renpy_hook.installed(str(path))
    assert g.hook_state() == "waiting" and "Restart the game now" in g.st_hook.text()
    win._hook_live = True                               # the heartbeat arrived
    g.refresh()
    assert g.hook_state() == "connected" and "Hook connected" in g.st_hook.text()
    assert g.done_steps()[1]                            # the step is done without areas
    renpy_hook.uninstall(str(path))


def test_no_heartbeat_falls_back_to_marking_areas(renpy_game):
    g, path = renpy_game
    g._install_hook()
    g._hook_wait_from = time.monotonic() - g.HOOK_WAIT - 1
    g.refresh()
    assert g.hook_state() == "timeout" and not g.areas_box.isHidden()
    renpy_hook.uninstall(str(path))


def test_user_can_mark_areas_instead(renpy_game):
    g, _path = renpy_game
    g.b_hook_areas.click()
    assert not g.areas_box.isHidden()


def test_other_games_keep_the_areas_step(win, monkeypatch):
    monkeypatch.setattr("app.winapi.list_windows", lambda: [])
    win._open_setup_guide()
    g = win._guide
    try:
        g.go(1)
        assert g.hook_state() == "" and g.hook_box.isHidden() and not g.areas_box.isHidden()
    finally:
        g.close()
