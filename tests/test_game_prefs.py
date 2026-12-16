from app import game_prefs as gp


def _games():
    return {
        "Old Renpy": {"engine": "renpy", "last_played": 100, "heard_policy": "skip",
                      "text_source": "hook", "inner_effect": False, "path": "C:/a",
                      "lines": 900, "words": ["Eldoria"]},
        "Newer Renpy": {"engine": "renpy", "last_played": 500, "inner_effect": True},
        "Tyrano": {"engine": "tyrano", "last_played": 900, "heard_policy": "fast"},
        "Fresh": {"engine": "renpy"},
        "Untouched": {"engine": "renpy", "last_played": 999},
    }


def test_the_same_engine_comes_first_then_the_most_recent():
    kin = gp.similar_games(_games(), "Fresh")
    assert [n for n, _ in kin] == ["Newer Renpy", "Old Renpy", "Tyrano"]
    assert "Untouched" not in [n for n, _ in kin] and "Fresh" not in [n for n, _ in kin]


def test_only_preferences_are_copied_never_files_cast_or_history():
    g = _games()
    keys = gp.copy_prefs(g, "Old Renpy", "Fresh")
    assert set(keys) == {"text_source", "heard_policy", "inner_effect"}
    f = g["Fresh"]
    assert (f["text_source"], f["heard_policy"], f["inner_effect"]) == ("hook", "skip", False)
    for k in ("path", "lines", "words", "last_played"):
        assert k not in f


def test_what_the_target_has_that_the_source_lacks_stays_and_copying_twice_is_quiet():
    g = _games()
    g["Fresh"]["path"] = "C:/fresh"
    assert gp.copy_prefs(g, "Old Renpy", "Fresh")                # copies three
    assert g["Fresh"]["path"] == "C:/fresh"
    assert gp.copy_prefs(g, "Old Renpy", "Fresh") == []


def test_has_prefs_and_describe():
    assert not gp.has_prefs({"engine": "renpy"})
    assert not gp.has_prefs({"text_source": "auto"})
    assert gp.has_prefs({"text_source": "hook"}) and gp.has_prefs({"inner_effect": False})
    assert gp.describe(["text_source", "inner_effect"]) == "text source, inner thoughts"
    assert not gp.has_prefs({"emotion": False})                  # moods are gone
    assert gp.describe([]) == "nothing new"


def test_menu_action_copies_from_the_chosen_game(win, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    win.cfg.settings.games["Source G"] = {"engine": "renpy", "heard_policy": "skip",
                                          "last_played": 5}
    monkeypatch.setattr(QInputDialog, "getItem",
                        lambda *a, **k: ("Source G", True))
    win._copy_prefs_from("Target G")
    assert win.cfg.settings.games["Target G"]["heard_policy"] == "skip"
    assert toasts[-1] == "Copied from Source G: lines heard before."
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("", False))
    win._copy_prefs_from("Target G")                               # cancelled: nothing more
    assert len(toasts) == 1


def test_a_new_games_folder_gives_it_the_settings_of_its_kin(win, tmp_path, monkeypatch):
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    monkeypatch.setattr(win, "_auto_backup", lambda: None)
    (tmp_path / "game").mkdir()
    (tmp_path / "game" / "script.rpy").write_text("label start:\n    return\n")
    win.cfg.settings.games["Kin"] = {"engine": "renpy", "heard_policy": "fast",
                                     "last_played": 9, "path": "C:/nowhere"}
    win._move_game_to_folder("Brand New", str(tmp_path))
    assert win.cfg.settings.games["Brand New"].get("heard_policy") == "fast"
    assert any("starts with the reading settings of Kin" in t for t in toasts)
    # a game that already has preferences is left alone
    win.cfg.settings.games["Opinionated"] = {"heard_policy": "skip"}
    win._move_game_to_folder("Opinionated", str(tmp_path))
    assert win.cfg.settings.games["Opinionated"]["heard_policy"] == "skip"
