"""One colour per speaker: the name tag and the dialogue box's border (the stage), the
avatar ring, and the cast bar."""
from app.config import NARRATOR
from app.ui import theme


def test_line_card_edge_and_ring_use_the_speakers_colour(win):
    rec = win.cfg.character(win.game, "Mila")
    win._show_line("Mila", "Hi.", rec, win.cfg.design(win.game, "Mila"))
    want = theme.char_colour(rec)
    assert win.lbl_speaker._colour == want and win.now_card._colour == want
    assert win.stage_portrait._colour == want
    assert win.av._ring == (theme.role_of(want) or want)
    nar = win.cfg.character(win.game, NARRATOR)
    win._show_line(NARRATOR, "It rained.", nar, win.cfg.design(win.game, NARRATOR))
    assert win.lbl_speaker._colour == ""               # narration: the accent, no speaker colour
    assert win.speaker_edge.isHidden()                 # (the old left edge stays off)
