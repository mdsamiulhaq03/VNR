"""Settings → Logs: what VN Reader is doing, live (app/applog.py).

The view only reads new entries while it is on screen (every 300 ms), so it costs
nothing the rest of the time.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QTimer
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QSyntaxHighlighter,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QComboBox, QGroupBox, QHBoxLayout, QPlainTextEdit,
                               QVBoxLayout)

from .. import applog
from . import theme
from .components import SearchField, button, label

FILTERS = [("", "Everything"), ("app", "App"), ("voice", "VoiceStudio"),
           ("speech", "Speech"), ("ocr", "OCR"), ("hook", "Game hook"),
           ("timing", "Timing"), ("perf", "Performance (per line)"),
           ("!", "Warnings and errors")]


LEVELS = [("", "All levels"), ("warn", "Warnings and errors"), ("error", "Errors only")]


class LogsView(QGroupBox):
    POLL_MS = 300
    SHOWN = 2000                    # lines kept in the view

    def __init__(self):
        super().__init__("Logs")
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.cb_source = QComboBox()
        for key, text in FILTERS:
            self.cb_source.addItem(text, key)
        self.cb_source.currentIndexChanged.connect(self._rebuild)
        self.cb_source.setAccessibleName("Show entries from")
        bar.addWidget(self.cb_source)
        self.cb_level = QComboBox()
        for key, text in LEVELS:
            self.cb_level.addItem(text, key)
        self.cb_level.setAccessibleName("Level")
        self.cb_level.setToolTip("Show every entry, or only warnings and errors")
        self.cb_level.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.cb_level)
        self.ed_find = SearchField("Filter lines")
        self.ed_find.textChanged.connect(self._rebuild)
        bar.addWidget(self.ed_find, 1)
        self.bt_pause = button("Pause", "pause", tip="Stop the view from moving (the log "
                               "keeps recording)", checkable=True)
        self.bt_pause.toggled.connect(self._paused)
        bar.addWidget(self.bt_pause)
        self.bt_wrap = button("Wrap lines", "", tip="Wrap long lines instead of "
                              "scrolling sideways", checkable=True)
        self.bt_wrap.toggled.connect(lambda on: self.view.setLineWrapMode(
            QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap))
        bar.addWidget(self.bt_wrap)
        lay.addLayout(bar)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setMaximumBlockCount(self.SHOWN)
        self.view.setFont(theme.mono(8.5))
        # (the app stylesheet gives text boxes min-height: 18px, which beats
        # setMinimumHeight: a rule of its own wins. The same goes for its Inter
        # font-family: the log is monospace so time / source / level line up.)
        self.view.setStyleSheet(f'QPlainTextEdit {{ min-height: 440px; '
                                f'font-family: "{theme.MONO}"; font-size: {theme.FS_XS}px; }}')
        self._hl = _LevelHighlighter(self.view.document())
        self.view.setPlaceholderText("Nothing logged yet. Start reading (F9), and what "
                                     "VN Reader does appears here as it happens.")
        lay.addWidget(self.view, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.lbl_count = label("", "footnote")
        foot.addWidget(self.lbl_count)
        foot.addStretch(1)
        foot.addWidget(button("Copy", "copy", tip="Copy the lines shown", slot=self._copy))
        foot.addWidget(button("Clear", "trash-2", tip="Empty this view (the log file keeps "
                              "everything)", slot=self._clear))
        foot.addWidget(button("Open log folder", "folder-open",
                              tip=str(applog.log_path()), slot=self._open_folder))
        lay.addLayout(foot)

        self._seq = 0                 # newest entry already looked at
        self._shown = 0
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._rebuild()

    # ---- filtering ----
    def _wanted(self, e: applog.Entry) -> bool:
        lvl = self.cb_level.currentData() if hasattr(self, "cb_level") else ""
        if lvl == "warn" and e.level == "info":
            return False
        if lvl == "error" and e.level != "error":
            return False
        src = self.cb_source.currentData() or ""
        if src == "!":
            if e.level == "info":
                return False
        elif src and e.source != src:
            return False
        q = self.ed_find.text().strip().lower()
        return not q or q in e.text.lower() or q in e.source

    def _rebuild(self, *_a):
        entries = applog.since(0)
        self._seq = entries[-1].seq if entries else applog.last_seq()
        lines = [e.line() for e in entries if self._wanted(e)][-self.SHOWN:]
        self._shown = len(lines)
        self.view.setPlainText("\n".join(lines))
        self._to_end()
        self._count()

    def _poll(self):
        if not self.isVisible() or self.bt_pause.isChecked():
            return                      # off screen / paused: nothing to do
        new = applog.since(self._seq)
        if not new:
            return
        self._seq = new[-1].seq
        lines = [e.line() for e in new if self._wanted(e)]
        if not lines:
            return
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        self.view.appendPlainText("\n".join(lines))
        self._shown = min(self.SHOWN, self._shown + len(lines))
        if at_end:                       # follow the log unless the user scrolled up
            self._to_end()
        self._count()

    def _to_end(self):
        """Scroll to the newest line, keeping the start of the lines in view."""
        h = self.view.horizontalScrollBar().value()
        self.view.moveCursor(QTextCursor.End)
        self.view.moveCursor(QTextCursor.StartOfLine)
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())
        self.view.horizontalScrollBar().setValue(h)

    def _count(self):
        paused = "  ·  paused" if self.bt_pause.isChecked() else ""
        self.lbl_count.setText(f"{self._shown:,} lines{paused}  ·  also saved to "
                               f"{applog.log_path().name}")

    # ---- buttons ----
    def _paused(self, on: bool):
        self.bt_pause.setText("Resume" if on else "Pause")
        self.bt_pause.setIcon(theme.icon("play" if on else "pause", "TEXT", 16))
        if not on:
            self._rebuild()              # catch up on what came in meanwhile
        self._count()

    def _copy(self):
        QGuiApplication.clipboard().setText(self.view.toPlainText())

    def _clear(self):
        applog.clear()
        self._rebuild()

    def _open_folder(self):
        d = applog.log_path().parent
        try:
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))          # noqa: S606  (Windows only, like the app)
        except OSError:
            pass


class _LevelHighlighter(QSyntaxHighlighter):
    """WARN in the warning colour, ERROR in red (the theme's, read when painted)."""

    def highlightBlock(self, text: str):
        for word, role in ((" WARN ", "WARN"), (" ERROR ", "DANGER")):
            i = text.find(word)
            if i >= 0:
                f = QTextCharFormat()
                f.setForeground(QColor(theme.resolve(role)))
                f.setFontWeight(QFont.DemiBold)
                self.setFormat(i + 1, len(word) - 2, f)
                f2 = QTextCharFormat()
                f2.setForeground(QColor(theme.resolve(role)))
                self.setFormat(i + len(word), len(text) - i - len(word), f2)
