"""Five pages: Screenshot is a tab of Read, Fix-ups a tab of Cast; old shortcuts still work."""
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def test_sidebar_has_five_pages(win):
    titles = [b.accessibleName() for b in win.sidebar.items]      # icon rail: names

    assert [t for t in titles if t][:6] == ["Read", "Cast", "Voices", "History", "Games",
                                            "Achievements"]
    assert "Screenshot" not in titles and "Fix-ups" not in titles


def test_old_shortcuts_open_the_tabs(win, app):
    QTest.keySequence(win, "Ctrl+2")
    app.processEvents()
    assert win.tabs.currentIndex() == 0 and win.read_stack.currentIndex() == 1
    assert win.tabs.currentWidget() is win.shots
    QTest.keySequence(win, "Ctrl+1")
    app.processEvents()
    assert win.read_stack.currentIndex() == 0 and win.tabs.currentWidget() is win.read_body
    QTest.keySequence(win, "Ctrl+5")
    app.processEvents()
    assert win.tabs.currentWidget() is win.fixups and win.cast_tabs.value() == "fixups"
    QTest.keySequence(win, "Ctrl+3")
    app.processEvents()
    assert win.tabs.currentWidget() is win.chars and win.cast_tabs.value() == "chars"


def test_palette_reaches_moved_features(win):
    titles = {c.title: c for c in win._commands()}
    titles["Go to Fix-ups"].run()
    assert win.tabs.currentWidget() is win.fixups
    titles["Go to Screenshot"].run()
    assert win.tabs.currentWidget() is win.shots


def test_add_fixup_opens_the_fixups_tab(win):
    win.tabs.setCurrentWidget(win.read_body)
    win.tabs.setCurrentWidget(win.fixups)
    assert win.cast_stack.currentIndex() == 1


def test_screenshot_button_and_back(win):
    win.btn_shot_tab.click()
    assert win.read_stack.currentIndex() == 1
    win._read_tab("live")
    assert win.read_stack.currentIndex() == 0


def test_paste_without_an_image_says_so(win, monkeypatch):
    QApplication.clipboard().setText("just text")
    shown = []
    monkeypatch.setattr(win, "_toast", lambda msg, *a, **k: shown.append(msg))
    win._paste_screenshot()
    assert shown and "no image" in shown[0] and win.read_stack.currentIndex() == 0


def test_image_dropped_on_the_read_page_is_read(win, monkeypatch):
    got = []
    monkeypatch.setattr(win.shots, "add_images", lambda imgs: got.extend(imgs))
    md = QMimeData()
    md.setImageData(QImage(40, 20, QImage.Format_RGB32))
    ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    assert win.eventFilter(win.read_page, ev)
    assert got and isinstance(got[0], Image.Image)
    assert win.tabs.currentWidget() is win.shots
    win._read_tab("live")
