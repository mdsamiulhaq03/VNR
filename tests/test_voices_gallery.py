"""Voices page (design "Casting Gallery"): voices as cards in a grid, the editor in a
drawer."""
from app.ui.presets_view import VoiceTile


def test_voice_tiles_play_star_and_say_who_uses_them(win):
    pv = win.presets_view
    assert pv.md.grid
    p = win.cfg.settings.presets[0]
    pv.set_used({p["id"]: ["Mila"]})
    tile = pv.md.list.itemWidget(pv.md._items[p["id"]])
    assert isinstance(tile, VoiceTile)
    assert any("Mila uses this" in w.text() for w in tile.findChildren(type(tile.t)))
    heard, faves = [], []
    pv.preview.connect(heard.append)
    pv.favorite.connect(lambda pid, on: faves.append((pid, on)))
    was_fav = p["id"] in pv.favorites
    tile.findChildren(type(tile.star))[0].click()          # ▶ is the first button
    tile.star.click()
    assert heard == [p["id"]] and faves == [(p["id"], not was_fav)]
