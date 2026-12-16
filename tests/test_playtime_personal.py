"""The player's own rating, review and favourite characters for a game; and the game
facts kept when two entries are merged or a new version is found."""
from app.config import Config
from app.game_scripts.detect import game_version, version_from_name
from app.playtime import PlayLog


def test_personal_fields_persist_and_are_clamped(tmp_path):
    log = PlayLog(tmp_path / "playlog.json")
    assert log.personal("Eden") == {"rating": 0, "review": "", "favourites": []}
    log.set_personal("Eden", rating=9, review="Lovely", favourites=["Mira", "Mira", "Wren"],
                     other="ignored")
    log.save()
    again = PlayLog(tmp_path / "playlog.json")
    assert again.personal("Eden") == {"rating": 5, "review": "Lovely",
                                      "favourites": ["Mira", "Wren"]}
    assert "other" not in again.game("Eden")


def test_personal_fields_follow_rename_and_merge(tmp_path):
    log = PlayLog(tmp_path / "playlog.json")
    log.set_personal("Old", rating=4, review="Good", favourites=["Mira"])
    log.rename("Old", "New")
    assert log.personal("New")["rating"] == 4
    log.set_personal("Main", review="Great", favourites=["Wren"])
    assert log.merge("New", "Main")
    got = log.personal("Main")
    assert got["rating"] == 4 and got["favourites"] == ["Wren", "Mira"]
    assert "Great" in got["review"] and "Good" in got["review"]


def test_merge_game_keeps_the_earliest_added_and_both_versions(tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.settings.games["A"] = {"added": 200.0, "developer": "Lowtide",
                               "versions": [{"v": "0.5", "exe": "a.exe", "at": 200.0}]}
    cfg.settings.games["B"] = {"added": 900.0, "genres": ["Mystery"],
                               "versions": [{"v": "0.6", "exe": "b.exe", "at": 900.0}]}
    assert cfg.merge_game("A", "B")
    b = cfg.settings.games["B"]
    assert b["added"] == 200.0 and b["developer"] == "Lowtide"
    assert [v["v"] for v in b["versions"]] == ["0.5", "0.6"]


def test_touch_game_records_when_it_was_added(tmp_path):
    cfg = Config(tmp_path / "s.json")
    cfg.touch_game("Eden", "eden.exe", "Eden")
    first = cfg.settings.games["Eden"]["added"]
    cfg.touch_game("Eden")
    assert cfg.settings.games["Eden"]["added"] == first


def test_versions_from_names_and_options(tmp_path):
    assert version_from_name("Being_a_DIK-0.12.1-pc") == "0.12.1"
    assert version_from_name("HollowLantern-0.9.2.exe") == "0.9.2"
    assert version_from_name("Eden v3") == "3"
    assert version_from_name("Game") == ""
    game = tmp_path / "Eden-1.0-pc"
    (game / "game").mkdir(parents=True)
    (game / "game" / "options.rpy").write_text('define config.version = "2.5.1"\n', "utf-8")
    assert game_version(game, "Eden-1.0.exe") == "2.5.1"         # the game's own word wins
    (game / "game" / "options.rpy").write_text('define config.name = "Eden"\n', "utf-8")
    assert game_version(game, "Eden-1.0.exe") == "1.0"
