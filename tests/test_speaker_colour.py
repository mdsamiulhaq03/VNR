"""One colour per speaker: the card's avatar ring and left edge, and the cast bar."""
from app.config import NARRATOR
from app.ui import theme


def test_line_card_edge_and_ring_use_the_speakers_colour(win):
    rec = win.cfg.character(win.game, "Mila")
    win._show_line("Mila", "Hi.", rec, win.cfg.design(win.game, "Mila"))
    want = theme.char_colour(rec)
    assert win.speaker_edge.colour == want and not win.speaker_edge.isHidden()
    assert win.av._ring == (theme.role_of(want) or want)
    nar = win.cfg.character(win.game, NARRATOR)
    win._show_line(NARRATOR, "It rained.", nar, win.cfg.design(win.game, NARRATOR))
    assert win.speaker_edge.isHidden()                 # narration: no speaker colour
