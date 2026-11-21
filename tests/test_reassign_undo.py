"""'Re-assign voices' can be undone: every character's voice comes back."""


def test_reassign_then_undo_restores_every_voice(win, monkeypatch):
    chars = win.cfg.characters(win.game)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Orion")
    chars["Orion"]["voice_override"] = "vs:my-own-voice"
    before = {n: {k: r.get(k) for k in win.VOICE_FIELDS} for n, r in chars.items()}
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda msg, *a, action=None, **k:
                        toasts.append((msg, action)))
    monkeypatch.setattr(win.bank, "prewarm", lambda design: None)
    win._reassign_all(confirmed=True)
    assert chars["Orion"]["voice_override"] == ""            # replaced by the re-assign
    msg, action = toasts[-1]
    assert action and action[0] == "Undo"
    action[1]()
    after = {n: {k: r.get(k) for k in win.VOICE_FIELDS} for n, r in chars.items()}
    assert after == before and toasts[-1][0] == "Voices restored"
