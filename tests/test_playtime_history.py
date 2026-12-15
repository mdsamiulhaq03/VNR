"""Games page: play time history by month, 10 days at a time; search field icon."""
from datetime import date

import pytest

from app.playtime import PlayLog, Session

TODAY = date(2026, 11, 21)


def _log(tmp_path, days: dict[str, float]) -> PlayLog:
    log = PlayLog(tmp_path / "playlog.json")
    log.put_session("Eden", Session(start=1.0, seconds=sum(days.values()), days=days))
    return log


def test_month_days_cover_the_whole_month(tmp_path):
    log = _log(tmp_path, {"2026-02-03": 60.0, "2026-02-28": 30.0, "2026-03-01": 5.0})
    feb = log.month_days("Eden", 2026, 2)
    assert len(feb) == 28 and feb[0] == ("2026-02-01", 0.0)
    assert dict(feb)["2026-02-03"] == 60.0 and sum(s for _d, s in feb) == 90.0
    assert len(log.month_days("Eden", 2024, 2)) == 29
    assert len(log.month_days("Eden", 2026, 4)) == 30
    assert len(log.month_days("Eden", 2026, 12)) == 31


def test_history_months_have_no_gaps_and_end_today(tmp_path):
    log = _log(tmp_path, {"2025-12-10": 60.0, "2026-02-01": 60.0})
    months = log.history_months("Eden", TODAY)
    assert months[0] == (2026, 11) and months[-1] == (2025, 12)
    assert (2026, 1) in months and len(months) == 12          # Dec 2025 .. Nov 2026
    assert PlayLog(tmp_path / "x.json").history_months("New", TODAY) == [(2026, 11)]


@pytest.fixture
def hist(app, tmp_path):
    from app.ui.games_view import PlayTimeHistory
    log = _log(tmp_path, {"2026-10-05": 3600.0, "2026-10-30": 1800.0,
                          "2026-11-20": 600.0})
    return PlayTimeHistory(log, "Eden", today=TODAY)


def test_opens_on_the_ten_days_around_today(hist):
    shown = hist.window()
    assert shown[0][0] == "2026-11-21" and shown[-1][0] == "2026-11-30"
    assert hist.lbl_range.text() == "21–30 Nov"
    assert hist.cb_month.currentText() == "November 2026"
    assert not hist.b_next.isEnabled() and hist.b_prev.isEnabled()


def test_arrows_step_ten_days_and_cross_months(hist):
    hist.step(-1)
    assert hist.lbl_range.text() == "11–20 Nov"
    assert dict(hist.window())["2026-11-20"] == 600.0
    hist.step(-1)
    hist.step(-1)                       # past the 1st: into October's last window
    assert hist.cb_month.currentText() == "October 2026"
    assert hist.lbl_range.text() == "21–31 Oct" and len(hist.window()) == 11
    assert dict(hist.window())["2026-10-30"] == 1800.0
    assert "1 h 30 m in October" == hist.lbl_total.text()
    hist.step(1)                        # forward again into November
    assert hist.cb_month.currentText() == "November 2026" and hist.lbl_range.text() == "1–10 Nov"


def test_month_picker_and_ends(hist):
    hist.cb_month.setCurrentIndex(hist.cb_month.findData("2026-10"))
    assert hist.lbl_range.text() == "1–10 Oct"
    assert dict(hist.window())["2026-10-05"] == 3600.0
    assert not hist.b_prev.isEnabled()  # October is the first month played
    hist.step(-1)
    assert hist.lbl_range.text() == "1–10 Oct"


def test_keys_page_through(hist):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.keyClick(hist, Qt.Key_Left)
    assert hist.lbl_range.text() == "11–20 Nov"
    QTest.keyClick(hist, Qt.Key_PageUp)
    assert hist.cb_month.currentText() == "October 2026"
    QTest.keyClick(hist, Qt.Key_PageDown)
    assert hist.lbl_range.text() == "21–30 Nov"


def test_games_page_uses_the_history_chart(win, app):
    from app.ui.games_view import PlayTimeHistory
    from PySide6.QtWidgets import QPushButton
    win.tabs.setCurrentWidget(win.games_view)
    app.processEvents()
    page = win.games_view.scroll.widget()
    # the year heatmap first (the board); the chart is one click away, built on demand
    month = [b for b in page.findChildren(QPushButton) if b.text() == "Month view"]
    assert month
    month[0].click()
    app.processEvents()
    assert page.findChildren(PlayTimeHistory)


@pytest.mark.parametrize("h", [24, 30, 40])
def test_search_icon_is_centred(app, h):
    from app.ui.components import SearchField
    f = SearchField("Search lines")
    f.resize(200, h)
    f.show()
    app.processEvents()
    centre = f.icon.geometry().center().y()
    assert abs(centre - f.rect().center().y()) <= 1
    assert f.placeholderText() == "Search lines"
    f.close()


def test_month_calendar_steps_months_and_drives_the_chart(app, tmp_path):
    from app.ui.games_view import MonthCalendar, PlayTimeHistory
    log = _log(tmp_path, {"2026-10-05": 3600.0, "2026-11-20": 600.0})
    hist = PlayTimeHistory(log, "Eden", today=TODAY)
    cal = MonthCalendar(log, "Eden", today=TODAY)
    cal.month_changed.connect(hist.set_month)
    assert (cal.year, cal.month) == (2026, 11) and not cal.b_next.isEnabled()
    cal._step(1)                                  # back to October
    assert (cal.year, cal.month) == (2026, 10) and (hist.year, hist.month) == (2026, 10)
    assert not cal.b_prev.isEnabled()             # nothing before October
    cal.resize(220, 200)
    days = [d for d, _r in cal.grid._cells()]
    assert len(days) == 31 and days[0] == date(2026, 10, 1)
