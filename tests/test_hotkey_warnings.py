"""Hotkeys: warn on keys games use and on keys another app holds; fix it in place."""


def test_game_key_gets_a_soft_note(win):
    sv = win.settings_view
    sv.set_hotkey_problems([])       # (a running VN Reader may hold the real keys)
    sv.hk_edits["replay"].setKeySequence("Space")
    out = sv._check_hotkeys()
    assert out["replay"] == "Games use this key"
    assert sv.hk_warn["replay"].property("tone") == ""          # amber, not an error
    assert not sv.hk_edits["replay"].property("invalid")
    sv.hk_edits["replay"].setKeySequence("F10")
    assert sv._check_hotkeys()["replay"] == ""


def test_key_taken_by_another_app_shows_on_its_row(win):
    sv = win.settings_view
    sv.set_hotkey_problems(["toggle: 'F9' is already used by another app"])
    assert sv.hk_warn["toggle"].text() == "Used by another app"
    assert sv.hk_warn["replay"].text() != "Used by another app"
    assert sv.hk_warn["toggle"].property("tone") == "danger"
    assert sv.hk_edits["toggle"].property("invalid")
    sv.hk_edits["toggle"].setKeySequence("F4")          # rebinding clears it at once
    assert sv._check_hotkeys()["toggle"] == ""
    sv.hk_edits["toggle"].setKeySequence("F9")
    sv.set_hotkey_problems([])
    assert sv.hk_warn["toggle"].isHidden()
