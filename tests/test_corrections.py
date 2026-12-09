from app.corrections import MOOD_AFTER, SPEAKER_AFTER, Corrections


def C(info=None, t=100.0):
    return Corrections(info if info is not None else {}, now=lambda: t)


def test_two_identical_speaker_fixes_make_a_rule():
    c = C()
    assert c.record_speaker("Mlia", "Mila") is None            # once: just a count
    r = c.record_speaker("Mlia", "Mila")
    assert r and (r["kind"], r["a"], r["b"], r["n"]) == ("speaker", "Mlia", "Mila", 2)
    assert r["at"] == 100.0 and c.rules("speaker") == [r]
    assert c.record_speaker("Mlia", "Mila") is None            # already learned


def test_an_inconsistent_habit_is_not_learned():
    c = C()
    c.record_speaker("Kai", "Mila")
    c.record_speaker("Kai", "Yuki")
    c.record_speaker("Kai", "Yuki")                            # Yuki 2, Mila 1: not 2x
    assert c.rules() == []
    c.record_speaker("Kai", "Yuki")                            # Yuki 3 vs 1: clear habit
    c.record_speaker("Kai", "Yuki")
    assert [r["b"] for r in c.rules()] == ["Yuki"]


def test_the_narrator_is_never_aliased_and_noops_are_ignored():
    c = C()
    from app.config import NARRATOR
    for _ in range(5):
        assert c.record_speaker(NARRATOR, "Mila") is None
        assert c.record_speaker("Mila", NARRATOR) is None
        assert c.record_speaker("Mila", "Mila") is None
        assert c.record_speaker("", "Mila") is None
    assert c.rules() == []


def test_mood_needs_three_and_applies_to_that_speaker_only():
    c = C()
    for _ in range(MOOD_AFTER - 1):
        assert c.record_mood("Yuki", "angry", "") is None
    r = c.record_mood("Yuki", "angry", "")
    assert r and c.mood_for("Yuki", "angry") == ""             # neutral is a valid choice
    assert c.mood_for("Mila", "angry") is None
    assert c.mood_for("Yuki", "sad") is None
    assert c.mood_rules("Yuki") == {"angry": ""}


def test_mood_fixes_that_change_nothing_or_have_no_guess_are_ignored():
    c = C()
    for _ in range(6):
        assert c.record_mood("Yuki", "angry", "angry") is None
        assert c.record_mood("Yuki", "", "sad") is None         # nothing was guessed
    assert c.rules() == []


def test_undo_removes_the_rule_and_it_is_never_learned_again():
    c = C()
    c.record_speaker("Mlia", "Mila"), c.record_speaker("Mlia", "Mila")
    rid = c.rules()[0]["id"]
    assert c.remove(rid)["b"] == "Mila" and c.rules() == []
    for _ in range(5):
        assert c.record_speaker("Mlia", "Mila") is None
    assert c.rules() == []
    assert c.remove("nope") is None


def test_state_lives_in_the_games_record_and_survives_a_reload():
    info = {}
    c = C(info)
    c.record_speaker("Mlia", "Mila"), c.record_speaker("Mlia", "Mila")
    import json
    again = C(json.loads(json.dumps(info)))
    assert again.rules("speaker")[0]["a"] == "Mlia"


def test_describe():
    c = C()
    c.record_speaker("Mlia", "Mila"), c.record_speaker("Mlia", "Mila")
    for _ in range(3):
        c.record_mood("Yuki", "angry", "")
    assert [c.describe(r) for r in c.rules()] == ["“Mlia” is Mila",
                                                    "Yuki: “angry” lines are neutral"]
    assert SPEAKER_AFTER == 2


# ---- the window --------------------------------------------------------------------
def _quiet(win, monkeypatch):
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda msg, *a, **k: toasts.append(msg))
    return toasts


def test_two_history_fixes_make_the_misread_name_an_alias(win, monkeypatch):
    toasts = _quiet(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Mlia")                  # the stray the misread made
    win._reassign_line("Mlia", "Hi there.", "Mila")
    assert toasts[-1].startswith("Now ") and win.cfg.alias_map(win.game) == {}
    win._reassign_line("Mlia", "Another line.", "Mila")
    assert toasts[-1].startswith("Learned:") and "Mlia" in toasts[-1]
    assert win.cfg.alias_map(win.game).get("mlia") == "Mila"
    assert [r["a"] for r in win._corrections().rules("speaker")] == ["Mlia"]


def test_undoing_a_fix_in_the_toast_is_not_counted_as_a_correction(win, monkeypatch):
    _quiet(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Mlia")
    win._reassign_line("Mlia", "One.", "Mila")
    win._reassign_line("Mila", "One.", "Mlia", learn=False)       # its Undo
    win._reassign_line("Mila", "One.", "Mlia", learn=False)
    assert win._corrections().rules() == []
    assert win._corrections().state["counts"].get("speaker|Mila|Mlia") is None


def test_undo_removes_the_alias_and_is_not_learned_again(win, monkeypatch):
    _quiet(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Mlia")
    for t in ("A.", "B."):
        win._reassign_line("Mlia", t, "Mila")
    rid = win._corrections().rules()[0]["id"]
    win._unlearn(rid)
    assert win.cfg.alias_map(win.game) == {} and win._corrections().rules() == []
    for t in ("C.", "D.", "E."):
        win._reassign_line("Mlia", t, "Mila")
    assert win._corrections().rules() == []


def test_the_fixups_page_lists_learned_rules_with_undo(win, app, monkeypatch):
    _quiet(win, monkeypatch)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Mlia")
    for t in ("A.", "B."):
        win._reassign_line("Mlia", t, "Mila")
    fx = win.fixups
    fx.reload()
    assert not fx.learn_row.isHidden()
    assert fx.learn_flow.count() == 1
    win._unlearn(win._corrections().rules()[0]["id"])
    assert fx.learn_row.isHidden()


def test_a_mood_set_by_hand_three_times_becomes_the_speakers_habit(win, monkeypatch):
    from app import emotion
    toasts = _quiet(win, monkeypatch)
    texts = ["*moans softly* Oh.", "*moans* Please.", "*moans loudly* Yes.",
             "*moans* Never again."]
    detected = {emotion.parse(t).mood for t in texts}
    assert len(detected) == 1 and detected != {""}, detected      # all read the same way
    mood = detected.pop()
    win.cfg.character(win.game, "Yuki")
    for t in texts[:2]:
        win._set_mood_fix("Yuki", t, "")                       # "neutral", by hand
    assert not toasts[-1].startswith("Learned")
    win._set_mood_fix("Yuki", texts[2], "")
    assert toasts[-1].startswith("Learned") and "Yuki" in toasts[-1]
    assert win._mood_fix("Yuki", texts[3]) == ""              # a line never corrected
    assert win._mood_fix("Mila", texts[3]) is None            # another speaker: untouched
    win._unlearn(win._corrections().rules("mood")[0]["id"])
    assert win._mood_fix("Yuki", texts[3]) is None
    assert mood
