"""Settings → Voice (design "Grouped Cards"): status card, quality cards, test line."""


def test_quality_cards_set_the_quality(win):
    sv = win.settings_view
    qc = sv.quality_cards
    qc.cards["best"].click()
    assert sv.cb_quality.currentData() == "best" and win.cfg.settings.vs_quality == "best"
    assert qc.cards["best"].isChecked() and not qc.cards["fast"].isChecked()
    qc.cards["balanced"].click()
    assert win.cfg.settings.vs_quality == "balanced"


def test_status_card_and_test_line(win, monkeypatch):
    sv = win.settings_view
    sv.set_vs_status("VoiceStudio offline", "DANGER", "Windows voices are used", offline=True)
    assert not sv.vs_card.b_start.isHidden() and "offline" in sv.vs_card.title.text()
    sv.set_vs_status("VoiceStudio", "OK", "127.0.0.1:3900", offline=False)
    assert sv.vs_card.b_start.isHidden() and sv.vs_card.title.text() == "VoiceStudio connected"
    heard = []
    monkeypatch.setattr(win, "_preview", lambda n: heard.append(n))
    sv.test_line_requested.emit()
    assert heard


def test_hotkey_rows_have_no_clear_button_tip_as_description(win):
    from PySide6.QtWidgets import QLabel
    sv = win.settings_view
    texts = [w.text() for w in sv.findChildren(QLabel)]
    assert not any(t.startswith("No hotkey for") for t in texts)
