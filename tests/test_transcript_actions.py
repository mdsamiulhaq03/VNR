"""Transcript: hover toolbar (hear again, correct, copy), click a name to filter,
correct a line in place (+ Add to Fix-ups)."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from app.ui.dashboard import _SPEAKER, fixup_from_edit


def _rows(win, *lines):
    for name, text in lines:
        win._log_line(name, text, "", "", True)
    win._flush_rows()
    win.transcript.resize(600, 400)
    win.transcript.doItemsLayout()


def _item(win, text):
    tr = win.transcript
    return next(tr.item(i) for i in range(tr.count())
                if tuple(tr.item(i).data(_SPEAKER) or ("", ""))[1] == text)


def test_fixup_rule_from_a_corrected_line():
    assert fixup_from_edit("I love Eldorla too.", "I love Eldoria too.") == {
        "find": "Eldorla", "replace": "Eldoria", "whole_word": True, "case_sensitive": False}
    assert fixup_from_edit("Hi there.", "Hi there.") is None
    assert fixup_from_edit("Hi.", "Hi, you.")["find"] == "Hi"


def test_toolbar_buttons(win, monkeypatch):
    _rows(win, ("Mila", "Took you long enough."))
    tr = win.transcript
    it = _item(win, "Took you long enough.")
    tools = tr.delegate.tool_rects(tr.visualItemRect(it))
    heard, acts = [], []
    tr.replay.connect(lambda s, t: heard.append((s, t)))
    tr.line_action.connect(lambda a, s, t: acts.append(a))
    QTest.mouseClick(tr.viewport(), Qt.LeftButton, pos=tools["replay"].center())
    QTest.mouseClick(tr.viewport(), Qt.LeftButton, pos=tools["copy"].center())
    assert heard == [("Mila", "Took you long enough.")] and acts == ["copy"]
    QTest.mouseClick(tr.viewport(), Qt.LeftButton, pos=tools["edit"].center())
    assert tr._editor is not None and tr._editor.field.text() == "Took you long enough."
    QTest.keyClick(tr._editor.field, Qt.Key_Escape)


def test_click_a_name_filters_to_them(win):
    _rows(win, ("Mila", "One."), ("Orion", "Two."))
    tr = win.transcript
    it = _item(win, "One.")
    r = tr.visualItemRect(it)
    pos = QPoint(r.left() + tr.delegate.PAD_X + 4, r.top() + tr.delegate.PAD_Y + 4)
    QTest.mouseClick(tr.viewport(), Qt.LeftButton, pos=pos)
    assert win.tr_who.currentData() == "Mila"
    QTest.mouseClick(tr.viewport(), Qt.LeftButton, pos=pos)       # again: everyone
    assert win.tr_who.currentIndex() == 0


def test_correct_a_line_in_place_and_add_a_fixup(win, monkeypatch):
    said, rules = [], []
    monkeypatch.setattr(win, "_speak", lambda s, t, *a: said.append((s, t)))
    monkeypatch.setattr(win.fixups, "add_rules", lambda rs: rules.extend(rs) or len(rs))
    win.history.add("Mila", "I love Eldorla.")
    _rows(win, ("Mila", "I love Eldorla."))
    tr = win.transcript
    tr.setCurrentItem(_item(win, "I love Eldorla."))
    QTest.keyClick(tr, Qt.Key_F2)
    ed = tr._editor
    ed.field.setText("I love Eldoria.")
    ed._finish(True)                                  # "Add to Fix-ups"
    assert _item(win, "I love Eldoria.") is not None
    assert said == [("Mila", "I love Eldoria.")]
    assert rules and rules[0]["find"] == "Eldorla" and rules[0]["replace"] == "Eldoria"
    hist = [tuple(win.history.list.item(i).data(_SPEAKER) or ())
            for i in range(win.history.list.count())]
    assert ("Mila", "I love Eldoria.") in hist
