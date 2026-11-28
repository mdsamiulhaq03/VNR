"""Settings → Voice as on the design board: four cards, the rest folded."""
from PySide6.QtWidgets import QLabel


def test_voice_switch_card_and_more(win):
    sv = win.settings_view
    sv.sw_emotion.setChecked(False)
    assert win.cfg.settings.emotion is False and sv.cb_emotion.currentData() is False
    sv.set_emotion(True)
    assert sv.sw_emotion.isChecked()
    assert not sv.voice_more.is_open()
    sv.search("accent for all")                     # a folded setting opens the fold
    assert sv.voice_more.is_open()
    sv.search("")


def test_voice_headings_once(win):
    heads = [l.text() for l in win.settings_view.voice_more.body.findChildren(QLabel)
             if l.objectName() == "statLabel"]
    assert len(heads) == len(set(heads)) and "EMOTION" in heads


def test_test_line_names_the_speaker(win):
    sv = win.settings_view
    sv.set_test_example("Mila", "#F472B6", "whisper")
    assert "Mila" in sv.lbl_test.text() and "whisper" in sv.lbl_test.text()
