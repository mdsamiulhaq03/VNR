"""Voices page (canvas "Voices · studio + match %"): voices as a grouped list, the
studio (audition, fits best, sounds close) beside it."""
from app.ui.presets_view import VoiceItem, fit_score


def test_voice_rows_play_star_and_say_who_uses_them(win):
    pv = win.presets_view
    assert not pv.md.grid
    p = win.cfg.settings.presets[0]
    pv.set_used({p["id"]: ["Mila"]})
    row = pv.md.list.itemWidget(pv.md._items[p["id"]])
    assert isinstance(row, VoiceItem)
    assert "Mila" in row.s.text()
    heard, faves = [], []
    pv.preview.connect(heard.append)
    pv.favorite.connect(lambda pid, on: faves.append((pid, on)))
    was_fav = p["id"] in pv.favorites
    row.findChildren(type(row.star))[0].click()            # ▶ is the first button
    row.star.click()
    assert heard == [p["id"]] and faves == [(p["id"], not was_fav)]


def test_fit_score_prefers_gender_and_free_voices():
    voice = {"id": "f1", "gender": "female", "category": "", "best_for": ["nurse"]}
    good, why = fit_score(voice, "Nurse", {"gender": "female", "role": "nurse"}, [])
    bad, _ = fit_score(voice, "Guard", {"gender": "male"}, ["Lora"])
    assert good > 80 > bad
    assert ("Female", True) in why
