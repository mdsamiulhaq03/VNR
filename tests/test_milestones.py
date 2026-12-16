"""Milestones worked out from the play log: the date each one was reached is the
session (or day) that crossed it; the next one of each kind shows its progress."""
from datetime import datetime, timedelta

from app.milestones import compute
from app.playtime import Session


def _s(start, seconds, lines):
    return Session(start=start, end=start + seconds, seconds=seconds, lines=lines,
                   days={datetime.fromtimestamp(start).date().isoformat(): seconds})


def test_lines_and_hours_reached_by_the_session_that_crossed_them():
    t = datetime(2026, 12, 1, 20, 0).timestamp()
    ss = [_s(t, 1800, 600), _s(t + 86400, 1800, 600), _s(t + 3 * 86400, 600, 100)]
    per = {datetime.fromtimestamp(s.start).date().isoformat(): s.seconds for s in ss}
    got = {m.key: m for m in compute(ss, per, [])}
    assert got["first"].earned and got["first"].when == t
    assert got["lines1000"].earned and got["lines1000"].when == ss[1].end
    assert not got["lines5000"].earned
    assert abs(got["lines5000"].progress - 1300 / 5000) < 1e-9
    assert got["lines5000"].detail == "1,300 of 5,000"
    assert got["hours1"].earned and got["hours1"].when == ss[1].end
    assert not got["hours5"].earned and "of 5 h" in got["hours5"].detail
    assert "lines10000" not in got                         # only the next one is shown


def test_streaks_characters_one_character_and_story():
    day0 = datetime(2026, 12, 1)
    per = {(day0 + timedelta(days=k)).date().isoformat(): 60.0 for k in (0, 1, 2, 5)}
    first_seen = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0]
    got = {m.key: m for m in compute([], per, first_seen, seen=600, script=1000,
                                     top_char_lines=700)}
    assert got["streak3"].earned
    assert got["streak3"].when == datetime.combine((day0 + timedelta(days=2)).date(),
                                                   datetime.min.time()).timestamp()
    assert not got["streak5"].earned
    assert got["met5"].earned and got["met5"].when == 500.0
    assert not got["met10"].earned and got["met10"].detail == "6 of 10"
    assert got["char500"].earned and got["char500"].when is None
    assert got["char1000"].title == "1,000 lines with one character"
    assert got["story50"].earned and not got["story75"].earned
    assert "first" not in got                              # no sessions: no first session


def test_no_story_milestones_without_a_known_script():
    keys = {m.key for m in compute([], {}, [], seen=50, script=0)}
    assert not any(k.startswith("story") for k in keys)
    keys = {m.key for m in compute([], {}, [], seen=500, script=100)}   # another version
    assert not any(k.startswith("story") for k in keys)
