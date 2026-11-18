"""Fix-ups page: word replacements applied before speaking (and to speaker names), plus
this game's word memory.

Rules sit in a table (Whole word / Match case are switches, each row has its own
delete); new rules are typed straight into the row under the table. A Test box shows any
sentence with the rules applied, live. Game words (never auto-corrected) are removable
chips; the ones learned automatically are dimmed and tagged "learned".
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QRadioButton, QScrollArea, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .. import text_fixes
from . import theme
from .components import (EmptyState, FlowLayout, SearchField, SegmentedControl, button,
                         chip, confirm_destructive, icon_button, label, section, toggle_switch)

COLS = ["Find", "Replace with", "Whole word", "Match case", ""]


class FixupsView(QWidget):
    changed = Signal()

    def __init__(self, cfg, game_getter, selection_getter):
        super().__init__()
        self.setObjectName("page")
        self.cfg = cfg
        self.game_getter = game_getter
        self.selection_getter = selection_getter
        self._loading = False

        # Scope (kept as radio buttons for the rest of the code; shown as a segmented control)
        self.rb_game = QRadioButton("This game")
        self.rb_global = QRadioButton("All games")
        self.rb_game.setChecked(True)
        g = QButtonGroup(self)
        g.addButton(self.rb_game)
        g.addButton(self.rb_global)
        self.rb_game.toggled.connect(lambda _: self.reload())
        self.scope = SegmentedControl([("game", "This game"), ("all", "All games")], "game")
        self.scope.changed.connect(lambda k: (self.rb_game if k == "game"
                                              else self.rb_global).setChecked(True))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Vertical)
        split.setHandleWidth(1)
        split.setChildrenCollapsible(False)
        lay.addWidget(split)

        # ---- rules
        top = QWidget()
        top.setObjectName("page")
        tl = QVBoxLayout(top)
        tl.setContentsMargins(24, 16, 24, 12)
        tl.setSpacing(10)
        tl.addWidget(label("Replace words before they're spoken: names the voice says wrong, "
                           "or recurring OCR mistakes. Rules also apply to character names.",
                           "muted", wrap=True))
        self.stack = QStackedWidget()
        self.empty = EmptyState("replace", "No rules yet",
                                "For example, Eldoria → El-dor-ia makes the voice say a "
                                "made-up name right.", "Add rule", self._focus_new)
        self.stack.addWidget(self.empty)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (2, 3, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.itemChanged.connect(self._save)
        self.stack.addWidget(self.table)
        tl.addWidget(self.stack, 1)

        # New rule: typed straight into the row under the table.
        new = QFrame()
        new.setObjectName("card")
        nl = QHBoxLayout(new)
        nl.setContentsMargins(10, 8, 10, 8)
        nl.setSpacing(8)
        self.ed_find = QLineEdit()
        self.ed_find.setPlaceholderText("Find, e.g. Eldoria")
        self.ed_find.setAccessibleName("Find")
        self.ed_repl = QLineEdit()
        self.ed_repl.setPlaceholderText("Say it as, e.g. El-dor-ia")
        self.ed_repl.setAccessibleName("Replace with")
        for ed in (self.ed_find, self.ed_repl):
            ed.returnPressed.connect(self._add_new)
        self.sw_whole = toggle_switch("Whole word", True, "Only whole words, not inside others")
        self.sw_case = toggle_switch("Match case", False, "Only this exact capitalisation")
        nl.addWidget(self.ed_find, 1)
        nl.addWidget(self.ed_repl, 1)
        nl.addWidget(self.sw_whole)
        nl.addWidget(self.sw_case)
        nl.addWidget(button("Add", "plus", "primary", tip="Add this rule (Enter)",
                            slot=self._add_new))
        tl.addWidget(new)

        # Test: any sentence with the rules applied, live.
        test = QHBoxLayout()
        test.setSpacing(10)
        self.ed_test = QLineEdit()
        self.ed_test.setPlaceholderText("Test: type a sentence to see it with the rules applied")
        self.ed_test.setAccessibleName("Test sentence")
        self.ed_test.textChanged.connect(lambda _t: self._update_test())
        test.addWidget(self.ed_test, 1)
        self.lbl_test = label("", "body", wrap=True)
        self.lbl_test.setTextInteractionFlags(Qt.TextSelectableByMouse)
        test.addWidget(self.lbl_test, 1)
        tl.addLayout(test)
        split.addWidget(top)

        # ---- game words: never auto-corrected (made-up names, places, slang)
        bottom = QWidget()
        bottom.setObjectName("page")
        wl = QVBoxLayout(bottom)
        wl.setContentsMargins(24, 12, 24, 16)
        wl.setSpacing(8)
        wh = QHBoxLayout()
        wh.setSpacing(10)
        wh.addWidget(section("Game words"))
        wh.addWidget(label("never auto-corrected; dimmed ones were learned (after 3 lines)",
                           "footnote"), 1)
        self.word_search = SearchField("Search words")
        self.word_search.setMaximumWidth(220)
        self.word_search.textChanged.connect(lambda _t: self._reload_words())
        wh.addWidget(self.word_search)
        wl.addLayout(wh)
        box = QFrame()
        box.setObjectName("card")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(12, 12, 12, 12)
        bl.setSpacing(10)
        sc = QScrollArea()
        sc.setObjectName("clear")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.words_box = QWidget()
        self.words_box.setObjectName("transparent")
        self.words_flow = FlowLayout(self.words_box, spacing=6)
        sc.setWidget(self.words_box)
        self.lbl_no_words = label("No game words yet. Add the names and places of this game "
                                  "so OCR never “corrects” them.", "muted", wrap=True)
        bl.addWidget(self.lbl_no_words)
        bl.addWidget(sc, 1)
        self.words_scroll = sc
        wr = QHBoxLayout()
        self.ed_word = QLineEdit()
        self.ed_word.setPlaceholderText("Add a word, e.g. Eldoria")
        self.ed_word.setAccessibleName("New game word")
        self.ed_word.returnPressed.connect(self._add_word)
        wr.addWidget(self.ed_word, 1)
        wr.addWidget(button("Add word", "plus", slot=self._add_word))
        bl.addLayout(wr)
        wl.addWidget(box, 1)
        split.addWidget(bottom)
        split.setSizes([440, 240])
        self.reload()

    def install_toolbar(self, header):
        header.add(button("Add rule", "plus", "primary", "Type a new rule in the row under "
                          "the table", slot=self._focus_new),
                   self.scope,
                   button("From selection", "text-cursor-input", "ghost",
                          "Select a word in the line on the Read page, then click this: a "
                          "rule for that word is added, ready to edit",
                          slot=self._add_from_selection),
                   icon_button("trash-2", "Clear all rules", self._clear_all, danger=True))

    # ---- game words ----
    def _reload_words(self):
        self.words_flow.clear()
        q = self.word_search.text().strip().lower() if hasattr(self, "word_search") else ""
        n = 0
        for w, learned in self.cfg.word_entries(self.game_getter()):
            if q and q not in w.lower():
                continue
            c = chip(w + ("  · learned" if learned else ""), removable=True,
                     tip=(f"Learned automatically. Remove: it's not learned again"
                          if learned else f"Remove {w}"),
                     slot=lambda _=False, w=w: self._remove_word(w))
            c.setAccessibleName(f"Remove {w}")
            if learned:
                c.setProperty("dim", True)         # dimmed by the theme
            self.words_flow.addWidget(c)
            n += 1
        self.lbl_no_words.setVisible(n == 0 and not q)
        self.words_scroll.setVisible(n > 0 or bool(q))
        self.words_box.updateGeometry()

    def _add_word(self):
        for w in self.ed_word.text().replace(",", " ").split():
            self.cfg.add_game_word(self.game_getter(), w)
        self.ed_word.clear()
        self._reload_words()

    def _remove_word(self, word: str):
        self.cfg.remove_game_word(self.game_getter(), word)
        self._reload_words()

    def _remove_words(self):
        """(Older callers.)"""
        self._reload_words()

    # ---- rules ----
    def _rules(self) -> list[dict]:
        if self.rb_global.isChecked():
            return self.cfg.settings.fixups_global
        return self.cfg.game_fixups(self.game_getter())

    def reload(self):
        if hasattr(self, "words_flow"):
            self._reload_words()
        self._loading = True
        self.table.setRowCount(0)
        for r in self._rules():
            self._add_row(r, save=False)
        self._loading = False
        self._update_empty()
        self._update_test()

    def _update_empty(self):
        self.stack.setCurrentWidget(self.table if self.table.rowCount() else self.empty)

    def _focus_new(self):
        self.ed_find.setFocus()
        self.ed_find.selectAll()

    def _add_new(self):
        find = self.ed_find.text().strip()
        if not find:
            self.ed_find.setFocus()
            return
        self._add_row({"find": find, "replace": self.ed_repl.text().strip(),
                       "whole_word": self.sw_whole.isChecked(),
                       "case_sensitive": self.sw_case.isChecked()}, edit=False)
        self.ed_find.clear()
        self.ed_repl.clear()
        self.ed_find.setFocus()

    def _add_row(self, rule: dict | None = None, save: bool = True, edit: bool = True):
        rule = rule or {"find": "", "replace": "", "whole_word": True, "case_sensitive": False}
        was = self._loading
        self._loading = True
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(rule.get("find", "")))
        self.table.setItem(row, 1, QTableWidgetItem(rule.get("replace", "")))
        for col, key, tip in ((2, "whole_word", "Only whole words"),
                              (3, "case_sensitive", "Only this exact capitalisation")):
            sw = toggle_switch("", bool(rule.get(key)), tip, lambda _on: self._save())
            sw.setAccessibleName(COLS[col])
            self.table.setCellWidget(row, col, _centered(sw))
        rm = icon_button("trash-2", "Delete this rule", size=14, danger=True)
        rm.clicked.connect(lambda _=False, b=rm: self._remove_row_of(b))
        self.table.setCellWidget(row, 4, _centered(rm))
        self._loading = was
        if save:
            self._save()
            if edit:
                self.table.editItem(self.table.item(row, 0))
        self._update_empty()

    def _switch(self, row: int, col: int):
        w = self.table.cellWidget(row, col)
        return w.findChild(type(self.sw_whole)) if w is not None else None

    def add_rule_for(self, word: str):
        """A new rule for this word (from the Screenshot page), ready to edit."""
        word = (word or "").strip()
        self._add_row({"find": word, "replace": word, "whole_word": True,
                       "case_sensitive": False})

    def _add_from_selection(self):
        word = (self.selection_getter() or "").strip()
        self._add_row({"find": word, "replace": word, "whole_word": True,
                       "case_sensitive": False})

    def _remove_row_of(self, btn):
        for r in range(self.table.rowCount()):
            w = self.table.cellWidget(r, 4)
            if w is not None and btn in w.findChildren(type(btn)):
                find = self.table.item(r, 0).text() if self.table.item(r, 0) else ""
                if confirm_destructive(self, "Delete this rule?",
                                       f"“{find}” is spoken as written again.",
                                       ok="Delete rule"):
                    self.table.removeRow(r)
                    self._save()
                    self._update_empty()
                return

    def _remove(self):
        """Remove the selected rows (Delete key)."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
        self._save()
        self._update_empty()

    def _clear_all(self):
        n = self.table.rowCount()
        if not n:
            return
        where = "every game" if self.rb_global.isChecked() else self.game_getter()
        if not confirm_destructive(self, f"Clear all {n} rules?",
                                   f"Every fix-up rule for {where} is removed.",
                                   ok="Clear all rules"):
            return
        self.table.setRowCount(0)
        self._save()
        self._update_empty()

    def _save(self, *_):
        if self._loading:
            return
        rules = []
        for r in range(self.table.rowCount()):
            get = lambda c: self.table.item(r, c)   # noqa: E731
            whole, case = self._switch(r, 2), self._switch(r, 3)
            rules.append({
                "find": get(0).text() if get(0) else "",
                "replace": get(1).text() if get(1) else "",
                "whole_word": bool(whole and whole.isChecked()),
                "case_sensitive": bool(case and case.isChecked()),
            })
        target = self._rules()
        target[:] = rules
        self.cfg.save()
        self.changed.emit()
        self._update_test()

    def _update_test(self):
        if not hasattr(self, "ed_test"):
            return
        text = self.ed_test.text()
        if not text.strip():
            self.lbl_test.setText("")
            return
        out = text_fixes.apply(text, self.cfg.all_fixups(self.game_getter()))
        self.lbl_test.setText(f"→  {out}")
        self.lbl_test.setToolTip("How it's spoken" if out != text else "No rule changes it")


def _centered(w: QWidget) -> QWidget:
    box = QWidget()
    box.setObjectName("transparent")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(6, 0, 6, 0)
    lay.addWidget(w, 0, Qt.AlignCenter)
    return box
