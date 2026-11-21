"""Cast cards show the voice's state like the Voices page (ready / making / failed)."""


def test_card_badge_follows_the_voice(win, monkeypatch):
    win.cfg.character(win.game, "Mila")
    win._reload_characters()
    card = win.chars.cards["Mila"]
    state = {"s": "making"}
    monkeypatch.setattr(win.bank, "status", lambda design: state["s"])
    win._sync_busy()
    assert not card.voice_badge.isHidden() and card.voice_badge.text() == "Generating…"
    assert card.avatar.busy and card.b_retry.isHidden()
    state["s"] = "failed"
    win._sync_busy()
    assert card.voice_badge.text() == "Failed" and not card.b_retry.isHidden()
    retried = []
    monkeypatch.setattr(win.bank, "retry", lambda design: retried.append(design))
    card.b_retry.click()
    assert retried
    state["s"] = "ready"
    win._sync_busy()
    assert card.voice_badge.text() == "Ready" and card.b_retry.isHidden()


def test_own_voices_have_no_badge(win):
    win.cfg.character(win.game, "Orion")["voice_override"] = "sapi:Microsoft David"
    win._reload_characters()
    card = win.chars.cards["Orion"]
    win._card_status("Orion")
    assert card.voice_badge.isHidden()
