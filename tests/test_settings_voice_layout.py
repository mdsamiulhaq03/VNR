"""Settings → Voice as on the design board: four cards, the rest folded."""
from PySide6.QtWidgets import QLabel


def test_voice_switch_card_and_more(win):
    sv = win.settings_view
    assert not hasattr(sv, "sw_emotion") and not hasattr(sv, "cb_emotion")
    assert not sv.voice_more.is_open()
    sv.search("accent for all")                     # a folded setting opens the fold
    assert sv.voice_more.is_open()
    sv.search("")


def test_voice_headings_once(win):
    heads = [l.text() for l in win.settings_view.voice_more.body.findChildren(QLabel)
             if l.objectName() == "statLabel"]
    assert len(heads) == len(set(heads)) and "SPEECH" in heads and "EMOTION" not in heads


def test_test_line_names_the_speaker(win):
    sv = win.settings_view
    sv.set_test_example("Mila", "#F472B6", "phone")
    assert "Mila" in sv.lbl_test.text() and "on the phone" in sv.lbl_test.text()
