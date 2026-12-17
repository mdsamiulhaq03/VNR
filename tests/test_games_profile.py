"""The Games library and a game's page: open, back, tabs, search without rebuilding,
edit and save, remove, Play = start the game then read it, and user pictures."""
import time
from datetime import date

from PySide6.QtWidgets import QLabel, QPushButton

from app import covers
from app.playtime import PlayClock


def _played(win, g, secs=3700):
    c = PlayClock(win.playlog, g, now=time.time() - secs - 300)
    c.session.seconds = secs
    c.session.days = {date.today().isoformat(): secs}
    c.line("one two three", "hook")
    c.flush()


def _games(win, app, *names):
    for n in names:
        win.cfg.game_info(n)["status"] = "playing"
    win.tabs.setCurrentWidget(win.games_view)
    gv = win.games_view
    gv.refresh()
    gv.back()
    app.processEvents()
    return gv


def test_card_opens_the_page_and_back_keeps_the_search(win, app):
    _played(win, win.game)
    gv = _games(win, app, "Hollow Lantern", "Saltwind")
    gv.search.setText("salt")
    gv._apply()
    assert [gv.list.item(i).data(0x0100) for i in range(gv.list.count())] == ["Saltwind"]
    gv._cards["Saltwind"].opened.emit("Saltwind")
    assert gv.showing_profile() and gv.current == "Saltwind"
    titles = [w.text() for w in gv.scroll.widget().findChildren(QLabel)]
    assert "Saltwind" in titles
    gv.back()
    assert not gv.showing_profile() and gv.search.text() == "salt"


def test_every_tab_builds_and_switches(win, app):
    _played(win, win.game)
    gv = _games(win, app)
    gv.select_game(win.game)
    tabs = [b.accessibleName() for b in gv.tab_buttons.values()]
    assert tabs == ["Overview", "Statistics", "Characters", "Reading", "Sessions",
                    "Achievements", "Notes"]
    for key in gv.tab_buttons:
        gv.show_tab(key)
        assert gv.tab_buttons[key].isChecked()
        assert gv.tab_stack.currentWidget().property("tab") == key
    assert gv.tab_buttons["sessions"].text().endswith("1")      # one session counted


def test_search_filters_without_rebuilding_cards(win, app):
    gv = _games(win, app, "Alpha", "Beta")
    before = dict(gv._cards)
    gv.search.setText("alp")
    gv._apply()
    assert gv._cards == before                     # same widgets: shown / hidden only
    assert gv._cards["Alpha"].isVisibleTo(gv) and not gv._cards["Beta"].isVisibleTo(gv)
    gv._clear_filters()
    assert gv._cards["Beta"].isVisibleTo(gv)


def test_sorts_and_chips(win, app):
    gv = _games(win, app, "Bravo", "Alpha")
    win.cfg.game_info("Alpha")["added"] = time.time()
    win.cfg.game_info("Bravo")["added"] = time.time() - 9999
    gv.refresh()
    gv.cb_sort.setCurrentIndex(gv.cb_sort.findData("az"))
    names = [gv.list.item(i).data(0x0100) for i in range(gv.list.count())]
    assert names.index("Alpha") < names.index("Bravo")
    gv.cb_sort.setCurrentIndex(gv.cb_sort.findData("added"))
    names = [gv.list.item(i).data(0x0100) for i in range(gv.list.count())]
    assert names.index("Alpha") < names.index("Bravo")
    gv._set_chip("not_started")
    names = [gv.list.item(i).data(0x0100) for i in range(gv.list.count())]
    assert "Alpha" in names and gv.chips["not_started"].isChecked()
    gv._set_chip("all")
    gv.cb_sort.setCurrentIndex(gv.cb_sort.findData("recent"))


def test_edit_saves_and_survives_a_reload(win, app, monkeypatch):
    from app.config import Config
    from app.ui import game_edit
    gv = _games(win, app, "Hollow Lantern")
    d = game_edit.GameEditDialog(gv, win.cfg, gv._base, "Hollow Lantern")
    d.ed_dev.setText("Ember & Ash")
    d.ed_year.setText("2025")
    d.ed_genres.setText("Mystery, #Romance, Mystery")
    d.ed_desc.setPlainText("A lamplighter returns home.")
    d._save()
    from PySide6.QtWidgets import QDialog
    assert d.result() == QDialog.Accepted
    win.cfg.save()
    again = Config(win.cfg.path)
    info = again.settings.games["Hollow Lantern"]
    assert info["developer"] == "Ember & Ash" and info["released"] == "2025"
    assert info["genres"] == ["Mystery", "Romance"]
    assert info["description"] == "A lamplighter returns home."
    gv.refresh()
    gv.select_game("Hollow Lantern")
    texts = " ".join(w.text() for w in gv.scroll.widget().findChildren(QLabel))
    assert "Ember & Ash" in texts and "A lamplighter returns home." in texts


def test_remove_and_play_buttons(win, app, monkeypatch):
    _played(win, win.game)
    gv = _games(win, app)
    gv.select_game(win.game)
    removed, played = [], []
    gv.delete_requested.disconnect()
    gv.delete_requested.connect(removed.append)
    rm = [b for b in gv.scroll.widget().findChildren(QPushButton)
          if b.text() == "Remove from library"]
    rm[0].click()
    assert removed == [win.game]
    monkeypatch.setattr(win, "_launch_game", lambda g=None: played.append(("launch", g)) or True)
    monkeypatch.setattr(win, "_continue_game", lambda g: played.append(("read", g)))
    win._play_game(win.game)
    assert played == [("launch", win.game), ("read", win.game)]
    played.clear()
    monkeypatch.setattr(win, "_launch_game", lambda g=None: False)     # not started
    win._play_game(win.game)
    assert played == []


def test_rating_and_favourites_saved(win, app):
    _played(win, win.game)
    win.cfg.character(win.game, "Mira")["lines"] = 5
    gv = _games(win, app)
    gv.select_game(win.game)
    gv.stars.btns[3].click()
    assert win.playlog.personal(win.game)["rating"] == 4
    gv.review.setPlainText("Lovely")
    gv._save_review()
    gv._toggle_fav(win.game, "Mira")
    got = win.playlog.personal(win.game)
    assert got["review"] == "Lovely" and got["favourites"] == ["Mira"]


def test_a_user_picture_is_never_replaced(tmp_path, app):
    from PySide6.QtGui import QColor, QPixmap
    pic = tmp_path / "mine.png"
    pm = QPixmap(300, 450)
    pm.fill(QColor("#336699"))
    pm.save(str(pic))
    base = tmp_path / "data"
    covers.set_image(base, "Eden", pic, "poster")
    assert covers.meta(base, "Eden")["poster_source"] == "user"
    banner = QPixmap(480, 270)
    banner.fill(QColor("#aa4400"))
    banner.save(str(tmp_path / "b.png"))
    covers.set_image(base, "Eden", tmp_path / "b.png", "banner")
    assert covers.meta(base, "Eden")["poster_source"] == "user"     # kept
    before = covers.poster_path(base, "Eden").read_bytes()
    covers.compose_poster(base, "Eden", force=True)
    assert covers.poster_path(base, "Eden").read_bytes() == before
    covers.clear_image(base, "Eden", "poster")
    got = covers.compose_poster(base, "Eden")
    assert got is not None and covers.meta(base, "Eden")["poster_source"] == "composed"
    from PIL import Image
    with Image.open(got) as im:
        assert im.size == covers.POSTER
    assert covers.make_backdrop(base, "Eden") is not None
