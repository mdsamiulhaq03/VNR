"""The character editor is split into Voice / Sound / Identity sections."""


def test_editor_sections_hold_the_right_controls(win):
    win.cfg.character(win.game, "Mila")
    win._reload_characters()
    card = win.chars.cards["Mila"]
    assert list(card.sections) == ["voice", "sound", "identity"]
    voice, sound, ident = (card.sections[k].body for k in ("voice", "sound", "identity"))
    for w in (card.voice_box, card.cb_accent, card.cb_age, card.cb_pitch_ov):
        assert voice.isAncestorOf(w)
    for w in (card.cb_effect, card.cb_speed, card.cb_volume, card.cb_mute, card.cb_emotion):
        assert sound.isAncestorOf(w)
    for w in (card.cb_role, card.bt_colour):
        assert ident.isAncestorOf(w)
    card.sections["sound"].set_open(False)           # folds away
    assert card.sections["sound"].body.isHidden()


def test_cards_are_still_built_lazily(win):
    for n in ("A1", "A2", "A3"):
        win.cfg.character(win.game, n)
    win._reload_characters()
    built = [n for n in ("A1", "A2", "A3") if win.chars.cards.built(n) is not None]
    assert len(built) <= 1
