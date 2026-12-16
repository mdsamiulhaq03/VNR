"""Games page as on the "Dashboard + Bento" board."""


def test_cast_two_rows_show_all_and_not_met(win, app):
    g = win.game
    for i in range(30):
        win.cfg.character(g, f"C{i}")["lines"] = 30 - i
    win.cfg.character(g, "Stranger")["unmet"] = True
    v = win.games_view
    win.tabs.setCurrentWidget(v)
    v._cast_state.clear()
    win.cfg.settings.games_cast_view = "grid"
    v.show_game(g)
    app.processEvents()
    cast = v.cast
    assert "Stranger" in cast.unmet and "Stranger" not in cast.shown()
    assert "to meet" in cast.lbl_met.text()
    cast.grid.resize(800, 400)
    cast._sync_all()
    shown = [c for c in cast.grid.cards if not c.isHidden()]
    assert len(shown) == cast.grid.columns() * cast.ROWS < len(cast.grid.cards)
    assert cast.b_all.text().startswith("Show all")
    cast.b_all.click()
    cast.grid.resize(800, 400)
    assert all(not c.isHidden() for c in cast.grid.cards)


def test_session_and_list_text(win):
    from app.ui.games_view import _when
    import time
    assert _when(time.time()) == "today" and _when(0) == "not played yet"
    v = win.games_view
    win.tabs.setCurrentWidget(v)
    v.show_game(win.game)
    v.back()                                       # the library: sort and filter controls
    assert v.b_sort.isVisibleTo(v) and v.b_filters.isVisibleTo(v) and v.search.isVisibleTo(v)
    assert v.sessions_table.horizontalHeaderItem(0).text() == "STARTED"
