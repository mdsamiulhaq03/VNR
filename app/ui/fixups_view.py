"""Fix-ups page: word replacements applied before speaking (and to speaker names), plus
this game's word memory.

Rules sit in a table (Whole word / Match case are switches, each row has its own
delete); new rules are typed straight into the row under the table. A Test box shows any
sentence with the rules applied, live. Game words (never auto-corrected) are removable
chips; the ones learned automatically are dimmed and tagged "learned".
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QHeaderView,
                               QLineEdit, QRadioButton, QScrollArea, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .. import text_fixes
from . import theme
from .components import (EmptyState, FlowLayout, SearchField, SegmentedControl, button,
                         chip, confirm_destructive, icon_button, label, section, toggle_switch)

COLS = ["Find", "Replace with", "Whole word", "Match case", "Regex", "Used", ""]
C_REGEX, C_USED, C_DEL = 4, 5, 6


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
                                "made-up name right. Type one in the row below.")
        self.stack.addWidget(self.empty)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (2, 3, C_REGEX, C_USED, C_DEL):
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
        # Pronunciation helper: hear the test sentence as it would be spoken.
        self.bt_hear = button("Hear it", "volume-2", tip="Hear the test sentence with the "
                              "rules applied", slot=self._hear)
        test.addWidget(self.bt_hear)
        tl.addLayout(test)
        # Auto-suggestions: this game's most frequent made-up words without a rule.
        self.sug_row = QWidget()
        self.sug_row.setObjectName("transparent")
        sl = QHBoxLayout(self.sug_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(label("Often seen, no rule yet:", "footnote"))
        sbox = QWidget()
        sbox.setObjectName("transparent")
        self.sug_flow = FlowLayout(sbox, spacing=6)
        sl.addWidget(sbox, 1)
        tl.addWidget(self.sug_row)
        # Habits learned from the player's corrections (app/corrections.py), each undoable.
        self.learn_row = QWidget()
        self.learn_row.setObjectName("transparent")
        ll = QHBoxLayout(self.learn_row)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(label("Learned from your corrections:", "footnote"))
        lbox = QWidget()
        lbox.setObjectName("transparent")
        self.learn_flow = FlowLayout(lbox, spacing=6)
        ll.addWidget(lbox, 1)
        tl.addWidget(self.learn_row)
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
        self.lbl_no_words.setAlignment(Qt.AlignLeft | Qt.AlignTop)    # (not floating mid-box)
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

    # the window sets this: undo one learned rule (by its id)
    learned_undo = staticmethod(lambda rule_id: None)

    def reload_learned(self):
        from ..corrections import Corrections
        self.learn_flow.clear()
        rules = Corrections(self.cfg.game_info(self.game_getter())).rules() \
            if self.game_getter() else []
        for r in rules:
            c = chip(Corrections.describe(r), removable=True,
                     tip="Learned after you made this correction again and again. "
                         "Remove it: it is not learned again for this game.",
                     slot=lambda _=False, rid=r["id"]: self._undo_learned(rid))
            c.setAccessibleName(f"Undo learned: {Corrections.describe(r)}")
            self.learn_flow.addWidget(c)
        self.learn_row.setVisible(bool(rules))

    def _undo_learned(self, rule_id: str):
        self.learned_undo(rule_id)
        self.reload_learned()

    def install_toolbar(self, header):
        # (No "Add rule" here: the row under the table is where a rule is typed, and the
        # empty state points at it. The rarer actions, and the destructive one, are in ⋯.)
        self.bt_copy = icon_button("ellipsis", "Import, export, copy or clear rules")
        self.bt_copy.clicked.connect(lambda: self._more_menu(self.bt_copy))
        header.add(self.scope,
                   button("From selection", "text-cursor-input", "ghost",
                          "Select a word in the line on the Read page, then click this: a "
                          "rule for that word is added, ready to edit",
                          slot=self._add_from_selection),
                   self.bt_copy)

    def _more_menu(self, anchor):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.addAction(theme.icon("download", "TEXT_2"), "Import rules from a file…",
                    self._import_dialog)
        m.addAction(theme.icon("file-down", "TEXT_2"), "Export these rules to a file…",
                    self._export_dialog)
        m.addAction(theme.icon("copy", "TEXT_2"), "Copy rules from another game…",
                    lambda: self._copy_menu(anchor))
        m.addSeparator()
        m.addAction(theme.icon("trash-2", "DANGER"), "Clear all rules…", self._clear_all)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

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
        self._validate()
        self._reload_suggestions()
        self._update_test()
        self.reload_learned()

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
        rx = toggle_switch("", bool(rule.get("regex")), "Regular expression (Python syntax; "
                           "the replacement may use \\1 for a group)",
                           lambda _on: self._save())
        rx.setAccessibleName("Regex")
        self.table.setCellWidget(row, C_REGEX, _centered(rx))
        used = QTableWidgetItem(_used_text(rule))
        used.setFlags(Qt.ItemIsEnabled)
        used.setData(Qt.UserRole, {k: rule[k] for k in ("hits", "last_used") if k in rule})
        if rule.get("hits"):
            used.setToolTip("How often this rule changed a line, and when it last did")
        else:
            used.setForeground(QColor(theme.WARN))
            used.setToolTip("Never used yet: is the spelling right?")
        self.table.setItem(row, C_USED, used)
        rm = icon_button("trash-2", "Delete this rule", size=14, danger=True)
        rm.clicked.connect(lambda _=False, b=rm: self._remove_row_of(b))
        self.table.setCellWidget(row, C_DEL, _centered(rm))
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
            w = self.table.cellWidget(r, C_DEL)
            if w is not None and btn in w.findChildren(type(btn)):
                find = self.table.item(r, 0).text() if self.table.item(r, 0) else ""
                if confirm_destructive(self, "Delete this rule?",
                                       f"“{find}” is spoken as written again.",
                                       ok="Delete rule"):
                    self.table.removeRow(r)
                    self._save()
                    self._update_empty()
                return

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
            rx = self._switch(r, C_REGEX)
            rule = {
                "find": get(0).text() if get(0) else "",
                "replace": get(1).text() if get(1) else "",
                "whole_word": bool(whole and whole.isChecked()),
                "case_sensitive": bool(case and case.isChecked()),
            }
            if rx is not None and rx.isChecked():
                rule["regex"] = True
            used = self.table.item(r, C_USED)
            rule.update((used.data(Qt.UserRole) or {}) if used is not None else {})
            rules.append(rule)
        target = self._rules()
        target[:] = rules
        self.cfg.save()
        self.changed.emit()
        self._validate()
        self._update_test()

    def _validate(self) -> list[int]:
        """Regex rules: a bad pattern is shown in red with what's wrong (live).
        Returns the rows with an error."""
        bad = []
        was, self._loading = self._loading, True
        try:
            for r in range(self.table.rowCount()):
                it, rx = self.table.item(r, 0), self._switch(r, C_REGEX)
                if it is None:
                    continue
                err = text_fixes.regex_error(it.text()) \
                    if rx is not None and rx.isChecked() else ""
                it.setForeground(QColor(theme.DANGER) if err else QColor(theme.TEXT))
                it.setToolTip(f"Not a valid regular expression: {err}" if err else "")
                if err:
                    bad.append(r)
        finally:
            self._loading = was
        return bad

    speak = None          # set by the window: speak(text) in the narrator's voice

    def _hear(self):
        text = self.ed_test.text().strip()
        if text and self.speak is not None:
            self.speak(text_fixes.apply(text, self.cfg.all_fixups(self.game_getter())))

    # ---- import / export / copy from another game
    def export_rules(self, path: str) -> int:
        import json
        rules = [{k: v for k, v in r.items() if k not in ("hits", "last_used")}
                 for r in self._rules()]
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"vn_reader_fixups": 1, "rules": rules}, f, indent=2,
                      ensure_ascii=False)
        return len(rules)

    def import_rules(self, path: str) -> int:
        """Adds the file's rules (ones already here are skipped). Returns how many."""
        import json
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        rules = data.get("rules", []) if isinstance(data, dict) else data
        return self.add_rules(rules if isinstance(rules, list) else [])

    def add_rules(self, rules: list[dict]) -> int:
        have = {(r.get("find"), r.get("replace")) for r in self._rules()}
        n = 0
        for r in rules:
            if not isinstance(r, dict) or not r.get("find"):
                continue
            if (r.get("find"), r.get("replace")) in have:
                continue
            self._add_row({k: r[k] for k in ("find", "replace", "whole_word",
                                             "case_sensitive", "regex") if k in r},
                          save=False)
            have.add((r.get("find"), r.get("replace")))
            n += 1
        if n:
            self._save()
        return n

    def _import_dialog(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Import fix-up rules", "",
                                              "Fix-up rules (*.json)")
        if not path:
            return
        try:
            n = self.import_rules(path)
            self.lbl_test.setText(f"Imported {n} rule{'s' if n != 1 else ''}")
        except (OSError, ValueError) as e:
            self.lbl_test.setText(f"Couldn't import: {e}")

    def _export_dialog(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, "Export fix-up rules", "fixups.json",
                                              "Fix-up rules (*.json)")
        if path:
            n = self.export_rules(path)
            self.lbl_test.setText(f"Exported {n} rule{'s' if n != 1 else ''}")

    def _copy_menu(self, anchor):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        here = self.game_getter()
        for g, rules in sorted(self.cfg.settings.fixups.items()):
            if g != here and rules:
                m.addAction(f"{g}  ({len(rules)})", lambda r=rules: self.add_rules(r))
        if m.isEmpty():
            m.addAction("No other game has rules").setEnabled(False)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def suggestions(self, limit: int = 8) -> list[str]:
        """Words worth a rule: the made-up words this game uses most (learned words)
        that no rule covers yet."""
        g = self.cfg.settings.games.get(self.game_getter()) or {}
        learned = g.get("learned") or {}
        covered = {(r.get("find") or "").lower()
                   for r in self.cfg.all_fixups(self.game_getter())}
        return [w for w, _n in sorted(learned.items(), key=lambda kv: -kv[1])
                if w.lower() not in covered and len(w) > 3][:limit]

    def _reload_suggestions(self):
        if not hasattr(self, "sug_flow"):
            return
        self.sug_flow.clear()
        sug = self.suggestions()
        for w in sug:
            self.sug_flow.addWidget(chip(f"+ {w}", tip=f"Add a rule for {w}",
                                         slot=lambda _=False, w=w: self.add_rule_for(w)))
        self.sug_row.setVisible(bool(sug))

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


def _used_text(rule: dict) -> str:
    """The Used column: "never", or "132× · 18 Nov"."""
    n = int(rule.get("hits") or 0)
    if not n:
        return "never"
    import time
    when = rule.get("last_used")
    return f"{n}×" + (time.strftime(" · %d %b", time.localtime(when)) if when else "")
