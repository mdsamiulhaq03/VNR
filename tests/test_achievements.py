"""Achievements: the definitions, the numbers worked out from the play log and settings,
unlocking exactly once, and achievements.json surviving restarts, renames and damage."""
import json
from datetime import datetime, timedelta

from app.achievements import AchievementStore, build, check, defs, evaluate, summary
from app.config import Config
from app.playtime import PlayLog, Session


def _s(start, seconds, lines, words=0, delays=None):
    return Session(start=start, end=start + seconds, seconds=seconds, lines=lines,
                   words=words, delays=list(delays or []),
                   days={datetime.fromtimestamp(start).date().isoformat(): seconds})


def _env(tmp_path):
    return (Config(tmp_path / "s.json"), PlayLog(tmp_path / "p.json"),
            AchievementStore(tmp_path / "a.json"))


def _keys(items):
    return {p.key for p in items}


def test_registry_is_sound():
    assert defs.check_registry() == []
    assert len(defs.ALL) >= 100
    assert {a.category for a in defs.ALL} == {k for k, _t, _i in defs.CATEGORIES}
    assert {a.rarity for a in defs.ALL} == set(defs.RARITIES)
    assert any(a.hidden for a in defs.ALL) and any(a.scope == "game" for a in defs.ALL)
    assert "1e+06" not in " ".join(a.id for a in defs.ALL)          # ids stay readable
    assert defs.level_for(0) == (1, 0, 50) and defs.level_for(50)[0] == 2


def test_nothing_unlocks_from_nothing(tmp_path):
    cfg, log, st = _env(tmp_path)
    new, quiet = check(build(log, cfg, st), st)
    assert new == [] and quiet == []
    assert st.counter("voiced") == 0 and st.counter("generated") == 0


def test_history_unlocks_quietly_once_with_the_session_that_reached_it(tmp_path):
    cfg, log, st = _env(tmp_path)
    t = datetime(2026, 12, 1, 20, 0).timestamp()
    ss = [_s(t, 1800, 600, 3000), _s(t + 86400, 1800, 600, 3000)]
    for s in ss:
        log.put_session("G", s)
    new, quiet = check(build(log, cfg, st), st, now=t + 10 * 86400)
    assert new == []                                     # past play: no pop-up flood
    got = {p.key: p for p in quiet}
    assert got["lines.1000"].unlock["reached"] == ss[1].end      # the crossing session
    assert got["hours.1"].unlock["reached"] == ss[1].end
    assert got["first.session"].unlock["reached"] == ss[0].start
    assert "game.lines.1000@G" in got and "lines.5000" not in got
    assert check(build(log, cfg, st), st) == ([], [])    # exactly once


def test_new_progress_is_announced_once_and_survives_a_restart(tmp_path):
    cfg, log, st = _env(tmp_path)
    check(build(log, cfg, st), st)                        # everything known, nothing met
    t = datetime(2026, 12, 2, 21, 0).timestamp()
    log.put_session("G", _s(t, 900, 150))
    new, quiet = check(build(log, cfg, st), st, now=t + 900)
    assert {"lines.100", "first.session"} <= _keys(new) and quiet == []
    assert all(not p.unlock["seen"] for p in new)          # (not shown on a card yet)
    st.save()
    st2 = AchievementStore(tmp_path / "a.json")
    assert not st2.is_new and st2.unlocked("lines.100")["at"] == t + 900
    assert check(build(log, cfg, st2), st2) == ([], [])
    st2.mark_seen(["lines.100"])
    assert st2.unlocked("lines.100")["seen"]


def test_an_unlock_is_never_taken_back(tmp_path):
    cfg, log, st = _env(tmp_path)
    check(build(log, cfg, st), st)
    t = datetime(2026, 12, 3, 20, 0).timestamp()
    log.put_session("G", _s(t, 900, 150))
    check(build(log, cfg, st), st)
    log.remove("G")                                      # history gone: still earned
    items = {p.key: p for p in evaluate(build(log, cfg, st), st)}
    assert items["lines.100"].earned and items["lines.100"].value == 0
    assert "game.lines.1000@G" not in items                # (a gone game with none earned)


def test_streaks_days_specials_and_double_feature(tmp_path):
    cfg, log, st = _env(tmp_path)
    d0 = datetime(2026, 12, 5, 2, 30)                     # a Saturday, 02:30: night owl
    for k in range(8):
        log.put_session("G", _s((d0 + timedelta(days=k)).timestamp(), 3700, 10))
    log.put_session("H", _s((d0 + timedelta(hours=12)).timestamp(), 700, 5))
    f = build(log, cfg, st)
    assert f.value("best_streak").now == 8 and f.value("days_played").now == 8
    assert f.value("hour_days").now == 8
    assert f.value("night_owl").now >= 1 and f.value("double_days").now == 1
    assert f.value("weekends").now == 1                   # Sat 5 + Sun 6
    assert f.value("best_streak").reached(7) == datetime(2026, 12, 11).timestamp()
    _new, quiet = check(f, st)
    assert {"streak.7", "night.owl", "double.feature", "days.7"} <= _keys(quiet)


def test_characters_voices_and_collection_from_settings(tmp_path):
    cfg, log, st = _env(tmp_path)
    s = cfg.settings
    s.voices["G"] = {
        "Mia": {"first_seen": 100.0, "lines": 600, "preset": "p1", "preset_auto": False,
                "portrait": "abc"},
        "Leo": {"first_seen": 200.0, "lines": 3, "ai_cast": True},
        "Ghost": {"first_seen": 300.0, "unmet": True, "preset_auto": True},
        "(narrator)": {"lines": 900},
    }
    s.games["G"] = {"status": "finished"}
    log.put_session("G", _s(1000.0, 60, 5))
    g = log.game("G")
    g["script_lines"], g["seen"] = 100, [str(i) for i in range(100)]
    log.set_personal("G", rating=4, review="Lovely", favourites=["Mia"])
    s.favorite_presets = ["p1", "p2"]
    s.presets = [{"id": "u-1", "category": "created", "takes": {"1": {}}}, {"id": "b"}]
    f = build(log, cfg, st)
    v = lambda m, game="": f.value(m, game).now        # noqa: E731
    assert v("met") == 2 and v("met", "G") == 2            # unmet + narrator: not met
    assert v("char_lines_max") == 600 and v("hand_voices") == 1 and v("portraits") == 1
    assert v("ai_cast") == 1 and v("fav_chars") == 1 and v("fav_voices") == 2
    assert v("presets_created") == 1 and v("recorded_voices") == 1
    assert v("games_finished") == 1 and v("stories_done") == 1 and v("story_pct", "G") == 100
    assert v("rated") == 1 and v("reviews") == 1 and v("complete", "G") == 0  # (2 met, not 20)


def test_story_percent_from_another_version_is_unknown(tmp_path):
    cfg, log, st = _env(tmp_path)
    log.put_session("G", _s(1000.0, 60, 5))
    g = log.game("G")
    g["script_lines"], g["seen"] = 10, [str(i) for i in range(50)]
    assert build(log, cfg, st).value("story_pct", "G").now == 0


def test_tracked_counters_start_at_zero_and_count(tmp_path):
    cfg, log, st = _env(tmp_path)
    st.bump("voiced", "G", 3)
    st.add_item("presets_heard", "G", "p1")
    st.add_item("presets_heard", "G", "p1")
    st.add_item("presets_heard", "H", "p2")
    assert st.counter("voiced") == 3 and st.counter("voiced", "G") == 3
    assert st.counter("presets_heard") == 2 and st.counter("presets_heard", "H") == 1
    st.save()
    st2 = AchievementStore(tmp_path / "a.json")
    assert st2.counter("voiced") == 3 and st2.tracked_since == st.tracked_since
    assert build(log, cfg, st2).value("voiced").now == 3


def test_rename_and_merge_move_unlocks_and_counters(tmp_path):
    st = AchievementStore(tmp_path / "a.json")
    st.unlock("game.lines.1000@Old", 50.0, 40.0)
    st.unlock("game.lines.1000@B", 30.0, 20.0)
    st.unlock("lines.100", 10.0, None)
    st.bump("voiced", "Old", 4)
    st.rename("Old", "New")
    assert st.unlocked("game.lines.1000@New") and not st.unlocked("game.lines.1000@Old")
    assert st.counter("voiced", "New") == 4 and st.counter("voiced", "Old") == 0
    st.bump("voiced", "B", 1)
    st.merge("New", "B")                                 # the earlier unlock wins
    assert st.unlocked("game.lines.1000@B")["at"] == 30.0
    assert st.counter("voiced", "B") == 5 and st.unlocked("lines.100")


def test_hidden_ones_are_masked_until_unlocked(tmp_path):
    cfg, log, st = _env(tmp_path)
    items = {p.key: p for p in evaluate(build(log, cfg, st), st)}
    assert items["night.owl"].masked and not items["lines.100"].masked
    st.unlock("night.owl", 1.0, 1.0)
    items = {p.key: p for p in evaluate(build(log, cfg, st), st)}
    assert not items["night.owl"].masked and items["night.owl"].earned


def test_new_definitions_met_by_past_play_unlock_quietly(tmp_path):
    cfg, log, st = _env(tmp_path)
    t = datetime(2026, 12, 1, 20, 0).timestamp()
    log.put_session("G", _s(t, 900, 150))
    check(build(log, cfg, st), st)
    st.data["unlocked"].pop("lines.100")                 # as if lines.100 were new in an update
    st.data["known"].remove("lines.100")
    new, quiet = check(build(log, cfg, st), st)
    assert new == [] and _keys(quiet) == {"lines.100"}


def test_damaged_or_newer_file_is_kept(tmp_path):
    p = tmp_path / "a.json"
    p.write_text("{not json", encoding="utf-8")
    st = AchievementStore(p)
    assert st.untrusted and st.all_unlocked() == {}
    assert list(tmp_path.glob("a.corrupt-*.json"))
    p.write_text(json.dumps({"version": 99, "unlocked": {"lines.100": {"at": 5}},
                             "known": ["lines.100"]}), encoding="utf-8")
    st = AchievementStore(p)
    assert st.unlocked("lines.100")["at"] == 5.0 and "newer" in st.load_problem


def test_summary_and_progress_text(tmp_path):
    cfg, log, st = _env(tmp_path)
    log.put_session("G", _s(1000.0, 1800, 400))
    check(build(log, cfg, st), st)
    items = evaluate(build(log, cfg, st), st)
    s = summary(items)
    assert s.unlocked == sum(p.earned for p in items) and s.total == len(items)
    assert s.xp == sum(p.ach.xp for p in items if p.earned)
    nxt = next(p for p in items if p.key == "lines.1000")
    assert nxt.text() == "400 / 1,000 lines" and abs(nxt.fraction - 0.4) < 1e-9
    hours = next(p for p in items if p.key == "hours.1")
    assert hours.text() == "30 m / 1 h 00 m"
