"""Voice creation is visible: a turning arc on the speaker's avatar while their voice is
made, and "Preparing main cast: 4/12" while VoicePrep runs."""
import time

from app import voice_prep
from tests.test_prepare_ahead import FakeBank, _wait


def test_prep_reports_progress_then_clears():
    bank = FakeBank()
    seen = []
    prep = voice_prep.VoicePrep(bank, on_progress=lambda d, t: seen.append((d, t)))
    prep.start([(n, {"label": n, "seed": 1}, "") for n in ("A", "B", "C")])
    assert _wait(lambda: seen and seen[-1] == (0, 0))
    assert seen[0] == (0, 3) and (3, 3) in seen
    assert [d for d, t in seen if t] == sorted(d for d, t in seen if t)   # only goes up


def test_avatar_busy_arc(app):
    from app.ui.components import Avatar
    a = Avatar("Mila", 48)
    a.show()
    plain = a.grab().toImage()
    a.set_busy(True)
    assert a.busy
    busy = a.grab().toImage()
    assert plain != busy                       # the arc is drawn
    a.hide()
    assert not a._spin.isActive()              # no repaints while hidden
    a.set_busy(False)
    assert not a.busy


def test_speaker_avatar_turns_while_their_voice_is_made(win, monkeypatch):
    win._show_line("Mila", "Hello.", win.cfg.character(win.game, "Mila"),
                   win.cfg.design(win.game, "Mila"))
    monkeypatch.setattr(win.bank, "status", lambda design: "making")
    win._sync_busy()
    assert win.av.busy
    from app.ui.dashboard import CastRow
    rows = win.cast.findChildren(CastRow)
    assert rows and all(r.av.busy for r in rows if r.isVisibleTo(win.cast))
    monkeypatch.setattr(win.bank, "status", lambda design: "ready")
    win._sync_busy()
    assert not win.av.busy


def test_bubble_and_mini_player_show_it(win):
    win._update_chat_head(busy=True)
    assert getattr(win.chat_head, "busy", None) or win.chat_head.av.busy
    win._update_chat_head(busy=False)


def test_prep_progress_label(win):
    win._on_prep_progress(4, 12)
    assert win.lbl_prep.text() == "Preparing main cast: 4/12" and not win.lbl_prep.isHidden()
    assert win.games_page.header.subtitle.text() == "Preparing main cast: 4/12"
    win._on_prep_progress(0, 0)
    assert win.lbl_prep.isHidden() and win.games_page.header.subtitle.text() == ""
