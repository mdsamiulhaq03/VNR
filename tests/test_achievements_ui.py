"""The Achievements page, the unlock card and the Games › Achievements tab."""
import time

from app.playtime import Session
from app.ui import theme


def _play(win, lines=150, seconds=900, game=None):
    t = time.time()
    win.playlog.put_session(game or win.game, Session(start=t - seconds, end=t,
                                                      seconds=seconds, lines=lines))


def _page(win, app):
    win.tabs.setCurrentWidget(win.achievements_view)
    app.processEvents()
    v = win.achievements_view
    v.refresh(force=True)
    app.processEvents()
    return v


def test_page_is_a_rail_page_with_its_shortcut(win, app):
    names = [b.accessibleName() for b in win.sidebar.items]
    assert "Achievements" in names
    assert ("Ctrl+8", "achievements_view") in win.PAGE_KEYS
    v = _page(win, app)
    assert win.tabs.currentWidget() is v and v.items


def test_filters_search_and_hidden_ones(win, app):
    win._ach_check()
    _play(win)
    win._ach_check()
    v = _page(win, app)
    v.status.set_value("unlocked", emit=True)
    got = v.visible_items()
    assert got and all(p.earned for p in got)
    assert "lines.100" in {p.key for p in got}
    v.status.set_value("locked", emit=True)
    assert all(not p.earned for p in v.visible_items())
    v.status.set_value("all", emit=True)
    v.search.setText("night owl")                       # hidden: can't be searched for
    assert v.visible_items() == []
    v.search.setText("first words")
    assert [p.key for p in v.visible_items()] == ["lines.100"]
    v.search.clear()
    v._set_cat("voices")
    assert {p.ach.category for p in v.visible_items()} == {"voices"}
    v._set_cat("")
    v.scope.setCurrentIndex(v.scope.findData(""))       # global only
    assert all(not p.game for p in v.visible_items())
    v.scope.setCurrentIndex(0)
    v._rebuild_grid()
    assert not v.empty.isVisible() and "lines.100" in v.cards
    v.search.setText("zzzz no such thing")
    v._rebuild_grid()
    assert v.empty.isVisibleTo(v)


def test_detail_opens_from_the_card_and_by_key(win, app):
    _play(win)
    win._ach_check()
    v = _page(win, app)
    v.show_detail("lines.100")
    app.processEvents()
    assert v._pop is not None and v._pop.isVisible()
    v._pop.close()


def test_unlock_card_queue_collapses_and_follows_reduced_motion(win, app):
    theme.set_prefs(reduce_motion=True)
    win.cfg.settings.ach_notify = True               # (off unless turned on in Settings)
    try:
        win._ach_check()
        _play(win, lines=6000, seconds=4000)
        new = win._ach_check()
        assert len(new) > 4
        card = win._ach_unlock_card
        assert card.isVisible() and len(card.items) == 1 and card.windowOpacity() == 1.0
        assert win.ach_store.unlocked(card.items[0].key)["seen"]
        for _ in range(2):                              # cards 2 and 3: their own
            card.hide()
            card._next()
            assert len(card.items) == 1
        card.hide()
        card._next()
        assert card.batch and card.title().startswith("+")       # the rest in one card
        assert card.queue == []
        card.dismiss_all()
        assert not card.isVisible()
    finally:
        theme.set_prefs(reduce_motion=False)


def test_no_card_when_turned_off(win, app):
    win.cfg.settings.ach_notify = False
    win._ach_check()
    _play(win)
    assert win._ach_check()
    card = getattr(win, "_ach_unlock_card", None)
    assert card is None or not card.isVisible()
    assert all(u["seen"] for u in win.ach_store.all_unlocked().values())


def test_games_tab_shows_that_games_achievements(win, app):
    _play(win, lines=1200, seconds=4000)
    win._ach_check()
    gv = win.games_view
    win.tabs.setCurrentWidget(gv)
    app.processEvents()
    gv.select_game(win.game)
    app.processEvents()
    assert gv.tab_buttons["milestones"].accessibleName() == "Achievements"
    gv.show_tab("milestones")
    from app.ui.ach_widgets import AchCard
    cards = gv.tab_stack.currentWidget().findChildren(AchCard)
    assert cards and all(c.item.game == win.game for c in cards)
    assert any(c.item.earned and c.item.key == f"game.lines.1000@{win.game}" for c in cards)


def test_pop_ups_are_off_by_default_and_a_switch_in_settings(win, app, tmp_path):
    import json
    from app.config import Config, Settings
    assert Settings().ach_notify is False
    p = tmp_path / "s.json"                              # saved with it on by an older build
    p.write_text(json.dumps({"schema_version": 8, "ach_notify": True}), "utf-8")
    assert Config(p).settings.ach_notify is False
    sv = win.settings_view
    assert sv.cb_ach.isChecked() is False and not sv.cb_ach_game.isEnabled()
    sv.cb_ach.setChecked(True)
    assert win.cfg.settings.ach_notify is True and sv.cb_ach_game.isEnabled()
    sv.cb_ach.setChecked(False)
    win._ach_check()
    _play(win)
    assert win._ach_check()                              # still unlocked...
    card = getattr(win, "_ach_unlock_card", None)
    assert card is None or not card.isVisible()          # ...without a pop-up
