"""Command palette, focus mode, line quick actions, Quotes, exports, Undo."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import export
from app.config import NARRATOR
from app.ui.command_palette import Command, ranked
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def test_palette_ranking():
    cmds = [Command("Go to Cast", "Page", lambda: None), Command("Mila", "Character",
                                                                 lambda: None),
            Command("Turn emotion off", "Action", lambda: None, words="toggle emotion"),
            Command("Settings: Voice", "Setting", lambda: None)]
    assert ranked(cmds, "")[0].title == "Go to Cast"            # everything, in order
    assert [c.title for c in ranked(cmds, "toggle emo")] == ["Turn emotion off"]
    assert ranked(cmds, "mi")[0].title == "Mila"
    assert ranked(cmds, "zzz") == []


def test_palette_keyboard_only(win):
    win._open_palette()
    pal = win._palette
    QApplication.processEvents()
    titles = pal.visible_titles()
    assert "Go to Settings" in titles and "Start reading" in titles
    assert any(t.startswith("Settings: ") for t in titles)
    QTest.keyClicks(pal.search, "go to games")
    assert pal.visible_titles()[0] == "Go to Games"
    QTest.keyClick(pal.search, Qt.Key_Return)
    QApplication.processEvents()
    assert win.tabs.currentIndex() == 6 and not pal.isVisible()


def test_palette_toggle_emotion(win):
    win.cfg.settings.emotion = True
    cmd = next(c for c in win._commands() if c.title == "Turn emotion off")
    cmd.run()
    assert win.cfg.settings.emotion is False
    assert any(c.title == "Turn emotion on" for c in win._commands())
    win.settings_view.set_emotion(True)


def test_focus_mode(win):
    win.tabs.setCurrentIndex(3)
    assert win.sidebar.isVisible()
    win._toggle_focus_mode()
    assert win.tabs.currentIndex() == 0
    assert not win.sidebar.isVisible() and not win.inspector.isVisible()
    win._toggle_focus_mode()
    assert win.sidebar.isVisible()


def test_exports():
    rows = [(1000.0, "Mila", "Hello.", ""), (1003.5, NARRATOR, "The door opens.", ""),
            (1100.0, "Mila", "Bye.", "sad")]
    srt = export.as_srt(rows)
    assert srt.startswith("1\n00:00:00,000 --> 00:00:03,500\nMila: Hello.\n")
    assert "00:00:03,500 --> 00:00:11,500\nThe door opens." in srt     # capped at 8 s
    md = export.as_md(rows)
    assert "**Mila:** Hello." in md and "*The door opens.*" in md and "_(sad)_" in md
    assert "Mila: Bye.  (sad)" in export.as_txt(rows)


def test_bookmark_quote_and_undo(win, monkeypatch):
    monkeypatch.setattr(win.queue, "say", lambda line: None)
    win.cfg.settings.bookmarks = []
    win._line_action("bookmark", "Mila", "A line to keep.")
    assert win.cfg.settings.bookmarks[0]["text"] == "A line to keep."
    assert win.history.quotes.count() == 1
    win._quote_note(0, "favourite")
    assert "favourite" in win.history.quotes.item(0).text()
    win._quote_delete(0)
    assert win.cfg.settings.bookmarks == []
    win.toast._acted()                                   # the toast's Undo
    assert win.cfg.settings.bookmarks[0]["note"] == "favourite"
    win.history.bt_quotes.setChecked(True)
    assert win.history.stack.currentWidget() is win.history.quotes
    win.history.bt_quotes.setChecked(False)


def test_wrong_speaker_moves_the_line(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line.speaker))
    win._show_and_speak("Mila", "Who said this?")
    win._show_and_speak("Zed", "Not me.")
    QApplication.processEvents()
    chars = win.cfg.characters(win.game)
    before = chars["Mila"]["lines"], chars["Zed"]["lines"]
    win._reassign_line("Mila", "Who said this?", "Zed")
    assert (chars["Mila"]["lines"], chars["Zed"]["lines"]) == (before[0] - 1, before[1] + 1)
    assert said[-1] == "Zed"
    from app.ui.dashboard import _SPEAKER
    rows = [win.transcript.item(i).data(_SPEAKER) for i in range(win.transcript.count())]
    assert ("Zed", "Who said this?") in rows


def test_clear_history_has_undo(win, monkeypatch):
    monkeypatch.setattr(win.queue, "say", lambda line: None)
    win._show_and_speak("Mila", "Keep me.")
    QApplication.processEvents()
    n = win.history.count()
    assert n >= 1
    win.history._clear()                     # no confirm dialog: a toast with Undo
    assert win.history.count() == 0
    win.toast._acted()
    assert win.history.count() == n


def test_fix_pronunciation_opens_fixups_prefilled(win, monkeypatch):
    seen = []
    monkeypatch.setattr(win.fixups, "add_rule_for", lambda w: seen.append(w))
    win._line_action("fix", "Mila", "The Zxqorian fleet is here.")
    assert win.tabs.currentWidget() is win.fixups
    assert seen and seen[0] in ("Zxqorian", "")
