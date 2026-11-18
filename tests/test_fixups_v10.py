"""Fix-ups: regex rules with live validation, hit counter, import/export, copy."""
import json

from app import text_fixes
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def test_regex_rule_and_counts():
    rules = [{"find": r"Mr\.?\s+(\w+)", "replace": r"Mister \1", "regex": True},
             {"find": "lol", "replace": "laugh"}]
    out = text_fixes.apply("Hi Mr. Smith lol LOL", rules, count=True)
    assert out == "Hi Mister Smith laugh laugh"
    assert rules[0]["hits"] == 1 and rules[1]["hits"] == 2 and rules[1]["last_used"] > 0
    text_fixes.apply("lol", rules)                    # a test / candidate read: not counted
    assert rules[1]["hits"] == 2


def test_invalid_regex_is_skipped_and_reported():
    assert text_fixes.regex_error("(a")
    assert text_fixes.regex_error(r"\d+") == ""
    assert text_fixes.apply("x (a", [{"find": "(a", "regex": True}]) == "x (a"
    # As plain text, the same rule is fine.
    assert text_fixes.apply("x (a", [{"find": "(a", "replace": "b", "whole_word": False}]) \
        == "x b"


def test_table_regex_column_validation_and_used(win):
    fx = win.fixups
    fx.rb_game.setChecked(True)
    fx._rules()[:] = [{"find": "(bad", "replace": "", "regex": True},
                      {"find": "Eldoria", "replace": "El-dor-ia", "hits": 132,
                       "last_used": 1.7e9}]
    fx.reload()
    from app.ui.fixups_view import C_USED
    assert fx._validate() == [0]                      # the bad pattern is flagged
    assert fx.table.item(0, C_USED).text() == "never"
    assert fx.table.item(1, C_USED).text().startswith("132×")
    fx._save()                                        # counts survive an edit
    assert fx._rules()[1]["hits"] == 132 and fx._rules()[0]["regex"] is True


def test_import_export_and_copy(win, tmp_path):
    fx = win.fixups
    fx.rb_game.setChecked(True)
    fx._rules()[:] = [{"find": "Eldoria", "replace": "El-dor-ia", "hits": 3}]
    fx.reload()
    path = tmp_path / "rules.json"
    assert fx.export_rules(str(path)) == 1
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["rules"] == [{"find": "Eldoria", "replace": "El-dor-ia"}]   # no counts
    fx._rules()[:] = []
    fx.reload()
    assert fx.import_rules(str(path)) == 1
    assert fx.import_rules(str(path)) == 0            # already there
    win.cfg.settings.fixups["Other game"] = [{"find": "Zed", "replace": "Zee"}]
    assert fx.add_rules(win.cfg.settings.fixups["Other game"]) == 1
    assert {r["find"] for r in fx._rules()} == {"Eldoria", "Zed"}


def test_suggestions_and_hear(win):
    fx = win.fixups
    g = win.cfg.settings.games.setdefault(win.game, {})
    g["learned"] = {"Xyloth": 9, "Qarn": 5, "ab": 7}
    fx._rules()[:] = [{"find": "Qarn", "replace": "Karn"}]
    assert fx.suggestions() == ["Xyloth"]
    heard = []
    fx.speak = heard.append
    fx.ed_test.setText("Qarn waits.")
    fx._hear()
    assert heard == ["Karn waits."]
