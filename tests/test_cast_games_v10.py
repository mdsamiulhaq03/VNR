"""Cast filter chips, colours, volume; Games status/tags, heatmap, streak, milestones."""
from datetime import date

from app.config import NARRATOR
from app.playtime import current_streak, lines_per_hour
from app.ui import theme
from app.ui.characters_view import matches_filter
from app.ui.games_view import Heatmap


def test_filter_predicates():
    assert matches_filter("female", "A", {"gender": "female"})
    assert not matches_filter("male", "A", {"gender": "female"})
    assert matches_filter("unassigned", "A", {"gender": "unknown", "preset": "x"})
    assert not matches_filter("unassigned", "A", {"gender": "male", "preset": "x"})
    assert not matches_filter("unassigned", "A", {"gender": "male"})   # no voice: still male
    # Main is manual only: lines never put a character there
    assert not matches_filter("main", "A", {"lines": 25})
    assert not matches_filter("main", NARRATOR, {"lines": 999})
    assert matches_filter("main", "A", {"main_cast": True})
    assert not matches_filter("main", "A", {"main_cast": False, "main_auto": True})


def test_cast_chips_filter_the_list(win):
    for n, g, lines in (("Ann", "female", 30), ("Bob", "male", 2)):
        win.cfg.character(win.game, n)
        win.cfg.update_character(win.game, n, gender=g, lines=lines)
    win.cfg.update_character(win.game, "Ann", main_cast=True)
    win._reload_characters()
    md = win.chars.md
    shown = lambda: {md.list.item(i).data(0x0100) for i in range(md.list.count())  # noqa
                     if not md.list.item(i).isHidden() and md.list.item(i).data(0x0100)}
    win.chars.set_filter("female")
    assert "Ann" in shown() and "Bob" not in shown()
    win.chars.set_filter("main")
    assert shown() == {"Ann"}
    win.chars.set_filter("all")
    assert {"Ann", "Bob"} <= shown()


def test_custom_colour_wins():
    assert theme.char_colour({"colour": "#12ab34", "gender": "male"}) == "#12AB34"
    assert theme.char_colour({"colour": "nope", "gender": "male"}) == theme.gender_color("male")


def test_character_volume_scales_audio():
    import numpy as np

    from app.speech_queue import Line, _char_volume, _with_volume
    line = Line("g", "A", "x", char={"volume": 0.5})
    fx = _with_volume(None, _char_volume(line))
    out = fx(np.full(4, 0.8, dtype=np.float32), 24000)
    assert np.allclose(out, 0.4)
    assert _with_volume(None, 1.0) is None


def test_streak_and_speed():
    today = date(2026, 11, 18)
    per = {"2026-11-16": 60, "2026-11-17": 30, "2026-11-14": 99}
    assert current_streak(per, today) == 2           # today not played yet: still counts
    per["2026-11-18"] = 10
    assert current_streak(per, today) == 3
    assert lines_per_hour(600, 3600) == 600
    assert lines_per_hour(5, 60) is None


def test_heatmap_levels():
    assert [Heatmap.level(s) for s in (0, 60, 1800, 5000, 9000)] == [0, 1, 2, 3, 4]


def test_game_status_tags_and_filter(win):
    gv = win.games_view
    win.cfg.settings.games.setdefault("Alpha", {"lines": 3})
    win.cfg.settings.games.setdefault("Beta", {"lines": 1})
    gv.set_status("Alpha", "finished")
    gv.set_tags("Alpha", "romance, #favourite, romance")
    assert win.cfg.settings.games["Alpha"]["tags"] == ["romance", "favourite"]
    gv.refresh()
    gv.cb_status.setCurrentIndex(gv.cb_status.findData("finished"))
    names = [gv.list.item(i).data(0x0100) for i in range(gv.list.count())]
    assert names == ["Alpha"]
    gv.cb_status.setCurrentIndex(0)
    gv.cb_tag.setCurrentIndex(gv.cb_tag.findData("favourite"))
    assert [gv.list.item(i).data(0x0100) for i in range(gv.list.count())] == ["Alpha"]
    gv.cb_tag.setCurrentIndex(0)


def test_milestone_toast_once(win):
    """The every-25-lines check now unlocks achievements: once each."""
    import time
    from app.playtime import Session
    win._ach_check()                                     # (what's known: nothing yet)
    t = time.time()
    win.playlog.put_session(win.game, Session(start=t - 600, end=t, seconds=600, lines=120,
                                              words=600))
    got = win._check_milestones()
    assert "First Words" in got and "Opening Scene" in got
    assert win._check_milestones() == []                 # only once


def test_cast_cards_are_built_only_when_shown(win, app):
    """Building every character's editor up front took seconds with a big cast."""
    from app.ui.characters_view import CharactersView
    v = CharactersView()
    chars = {f"Char{i}": {"gender": "female", "preset": "", "lines": i} for i in range(12)}
    v.load(chars, {n: {} for n in chars})
    assert len(v.cards) == 12 and "Char3" in v.cards
    built = v.cards.values()
    assert len(built) <= 1                       # at most the selected one
    card = v.cards["Char3"]                      # asking for one builds it
    assert card is v.cards["Char3"] and card in v.cards.values()
    # A record changed before its card was built: the card shows the new one.
    v.ensure("Char5", {"gender": "male", "preset": "", "voice_override": "vs:abc123",
                       "lines": 99}, {})
    assert v.cards.built("Char5") is None
    assert v.cards["Char5"].lbl_voice.text() == "Your VoiceStudio voice"
    v.ensure("New", {"gender": "male", "preset": ""}, {})
    assert "New" in v.cards and v.cards.get("Nope") is None
    v.deleteLater()


def test_voice_list_refresh_does_not_rebuild_the_cast(win, app, monkeypatch):
    from app.ui.characters_view import CharactersView
    v = CharactersView()
    presets = win.cfg.settings.presets
    v.set_sources(presets, [], [])
    v.load({"A": {"gender": "female", "preset": presets[0]["id"]}}, {"A": {}})
    loads = []
    real = v.load
    monkeypatch.setattr(v, "load", lambda c, d: (loads.append(1), real(c, d)))
    v.set_sources(presets, [{"id": "x", "name": "Mine"}], ["sapi:Zira"])
    assert loads == []                           # only the voice list changed
    edited = [dict(p) for p in presets]
    edited[0]["name"] = "Renamed"
    v.set_sources(edited, [], [])
    assert loads == [1]                          # a preset changed: groups/labels follow
    v.deleteLater()
