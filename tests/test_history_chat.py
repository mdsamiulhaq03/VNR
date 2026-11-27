"""History page (design "Chat Log"): bubbles, speaker chips, a hover toolbar."""
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def _click(view, pos):
    vp = view.list.viewport()
    ev = QMouseEvent(QEvent.MouseButtonPress, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(vp, ev)


def test_chips_and_toolbar(win, app):
    h = win.history
    h.add("Mila", "Hi there.", "", "#F472B6")
    h.add("Aida", "Hello.", "", "")
    h.add("Mila", "Again.", "", "#F472B6")
    win.tabs.setCurrentWidget(h)
    app.processEvents()
    assert set(h._chips) == {"", "Mila", "Aida"}
    h._chips["Mila"].click()
    assert h.who.currentData() == "Mila" and h._chips["Mila"].isChecked()
    assert all(it.isHidden() for it in h.line_items() if it.data(Qt.UserRole)[0] == "Aida")
    h._chips[""].click()
    it = h.line_items()[0]
    rect = h.list.visualItemRect(it)
    got = []
    h.replay_requested.connect(lambda sp, t: got.append(("replay", sp, t)))
    h.line_action.connect(lambda a, sp, t: got.append((a, sp, t)))
    rects = h.delegate.tool_rects(rect, h.delegate._fit_w(h.list.indexFromItem(it), _opt(h)))
    for key in ("replay", "bookmark"):
        _click(h, rects[key].center())
    assert got[0] == ("replay", "Mila", "Hi there.") and got[1][0] == "bookmark"


def _opt(h):
    from PySide6.QtWidgets import QStyleOptionViewItem
    o = QStyleOptionViewItem()
    o.initFrom(h.list)
    o.font = h.list.font()
    return o
