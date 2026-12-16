"""The Games library's logic: badges, the primary action, search, sorting, filters and
the numbers on a game's page (all from what was recorded, nothing estimated)."""
import time
from datetime import date, datetime

from app import game_library as gl
from app.config import NARRATOR
from app.playtime import PlayLog, Session

DAY = 86400


def _log(tmp_path, sessions=(), name="Eden"):
    log = PlayLog(tmp_path / "playlog.json")
    for s in sessions:
        log.put_session(name, s)
    return log


def _s(start, seconds=600, lines=20, words=200, day=None, sources=None):
    d = day or datetime.fromtimestamp(start).date().isoformat()
    return Session(start=start, end=start + seconds, seconds=seconds, lines=lines,
                   words=words, days={d: seconds}, sources=sources or {"hook": lines})


def test_badges_in_order_and_they_expire():
    now = time.time()
    played = [_s(now - 3600)]
    info = {"added": now - DAY, "versions": [{"v": "0.8", "at": now - 90 * DAY},
                                             {"v": "0.9", "at": now - 2 * DAY}]}
    keys = [k for k, _t in gl.badges(info, played, missing=True, live=True, now=now)]
    assert keys == ["now", "missing", "updated"]
    assert dict(gl.badges(info, played, missing=False, live=False, now=now))["updated"] == \
        "Updated 0.9"
    later = now + 30 * DAY
    assert gl.badges(info, played, missing=False, live=False, now=later) == []
    fresh = {"added": now - DAY}
    assert [k for k, _ in gl.badges(fresh, [], missing=False, live=False, now=now)] == \
        ["new", "not_started"]
    old = {"added": now - 60 * DAY}
    assert [k for k, _ in gl.badges(old, [], missing=False, live=False, now=now)] == \
        ["not_started"]


def test_the_first_version_is_not_an_update():
    now = time.time()
    info = {"versions": [{"v": "1.0", "at": now}]}
    assert gl.last_update(info) is None
    assert "updated" not in dict(gl.badges(info, [], missing=False, live=False, now=now))


def test_primary_action():
    assert gl.primary_action([], missing=True) == "locate"
    assert gl.primary_action([], missing=False) == "play"
    assert gl.primary_action([_s(time.time())], missing=False) == "resume"


def test_search_matches_every_word_anywhere():
    info = {"developer": "Ember & Ash", "tags": ["favourite"], "genres": ["Mystery"],
            "version_auto": "0.9.2"}
    assert gl.matches("", "Hollow Lantern", info)
    assert gl.matches("lantern ember", "Hollow Lantern", info)
    assert gl.matches("MYSTERY", "Hollow Lantern", info)
    assert gl.matches("0.9", "Hollow Lantern", info)
    assert not gl.matches("lantern romance", "Hollow Lantern", info)


def test_filters():
    f = gl.Filters(chip="not_started")
    assert f.keep({}, [], set(), False)
    assert not f.keep({}, [_s(time.time())], set(), False)
    f = gl.Filters(developer="Lowtide")
    assert f.keep({"developer": "Lowtide"}, [], set(), False)
    assert not f.keep({"developer": "Other"}, [], set(), False)
    f = gl.Filters(tag="Mystery")
    assert f.keep({"genres": ["Mystery"]}, [], set(), False)
    assert f.keep({"tags": ["Mystery"]}, [], set(), False)
    f = gl.Filters(badges={"missing"})
    assert f.keep({}, [], {"missing"}, False) and not f.keep({}, [], {"new"}, False)
    assert not gl.Filters().keep({}, [], set(), True)          # hidden
    assert gl.Filters(hidden=True).keep({}, [], set(), True)
    assert gl.Filters(developer="x", badges={"a", "b"}).active() == 3


def test_added_falls_back_to_the_first_session():
    assert gl.added_at({"added": 5.0}, []) == 5.0
    assert gl.added_at({}, [_s(1000.0), _s(500.0)]) == 500.0
    assert gl.added_at({"last_played": 7.0}, []) == 7.0
    assert gl.added_at({}, []) == 0


def test_stats_come_from_the_play_log(tmp_path):
    t0 = datetime(2026, 12, 14, 21, 0).timestamp()          # a Monday, 21:00
    log = _log(tmp_path, [_s(t0, 1800), _s(t0 + DAY, 600), _s(t0 + 2 * DAY + 3600, 1200)])
    st = gl.stats(log, "Eden", today=date(2026, 12, 16))
    assert st["total"] == 3600 and st["sessions"] == 3 and st["days_played"] == 3
    assert st["average"] == 1200 and st["longest"] == 1800
    assert st["streak"] == 3 and st["best_streak"] == 3
    assert st["week"] == 3600 and st["week_days"] == 3
    assert sum(st["hours"]) == 3 and st["hours"][21] == 2 and st["hours"][22] == 1
    assert st["weekdays"][:3] == [1, 1, 1]
    assert len(st["last30"]) == 30 and st["last30"][-1] == ("2026-12-16", 1200)
    assert len(st["heat"]) == 84 and st["heat"][-1][1] == -1    # after today: blank


def test_stats_of_a_game_never_played(tmp_path):
    st = gl.stats(_log(tmp_path), "Eden")
    assert st["average"] is None and st["longest"] is None and st["first"] is None
    assert st["total"] == 0 and st["streak"] == 0


def test_reading_numbers_and_unknown_script(tmp_path):
    log = _log(tmp_path, [_s(time.time() - 4000, 3600, lines=600, words=6000,
                             sources={"hook": 500, "ocr": 100})])
    voices = {"Mira": {"lines": 300, "first_seen": 1.0}, "Tobin": {"lines": 100},
              "Stranger": {"lines": 0, "unmet": True}, NARRATOR: {"lines": 200}}
    rd = gl.reading(voices, log, "Eden")
    assert rd["lines"] == 600 and rd["words"] == 6000
    assert rd["dialogue"] == 400 and rd["narration"] == 200
    assert [c["name"] for c in rd["cast"]] == ["Mira", "Tobin"]
    assert rd["sources"] == {"hook": 500, "ocr": 100}
    assert rd["script"] is None and rd["progress"] is None and rd["left_hours"] is None
    log.set_total_lines("Eden", 1200)
    for i in range(600):
        log.mark_seen("Eden", f"l{i}")
    rd = gl.reading(voices, log, "Eden")
    assert rd["script"] == 1200 and rd["progress"] == 0.5
    assert abs(rd["left_hours"] - 1.0) < 1e-6                  # 600 lines left at 600/h
    log.set_total_lines("Eden", 100)                            # seen > script: unknown
    assert gl.reading(voices, log, "Eden")["script"] is None


def test_monthly_totals():
    per = {"2026-11-03": 60.0, "2026-12-01": 30.0, "2026-12-10": 30.0, "2025-01-01": 9.0}
    out = gl.monthly_totals(per, 3, today=date(2026, 12, 16))
    assert out == [("2026-10", 0.0), ("2026-11", 60.0), ("2026-12", 60.0)]
