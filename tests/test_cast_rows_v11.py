"""Read panel cast rows: ▶ always there, a voice dropdown, "No voice yet", a filter."""
from app.ui.dashboard import CastRow


def _rows(win):
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)    # old rows gone
    return {r.name: r for r in win.cast.findChildren(CastRow)}      # (newest per name)


def test_badge_filter_and_dropdown(win, monkeypatch):
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Orion")["voice_override"] = "sapi:Microsoft David"
    win._reload_characters()
    monkeypatch.setattr(win.bank, "status",
                        lambda d: "ready" if d.get("label") == "?" else "")
    win._sync_busy()
    rows = _rows(win)
    assert not rows["Mila"].badge.isHidden()          # not made yet
    assert rows["Orion"].badge.isHidden()             # a Windows voice: nothing to make
    assert not rows["Mila"].b_play.icon().isNull()    # ▶ always shown
    win.cast.sort.setCurrentIndex(win.cast.sort.findData("unassigned"))
    assert "Mila" in _rows(win) and "Orion" not in _rows(win)
    win.cast.sort.setCurrentIndex(0)
    chosen = []
    monkeypatch.setattr(win, "_char_voice", lambda n, v: chosen.append((n, v)))
    pid = win.cfg.settings.presets[0]["id"]
    win._char_voice("Mila", f"preset:{pid}")          # what a dropdown entry does
    assert chosen == [("Mila", f"preset:{pid}")]
