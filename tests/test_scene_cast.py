from app import scene_cast as sc
from app.game_scripts.renpy_script import parse

NARR = "(narrator)"


def _script(lines):
    chars = "\n".join(f'define {t} = Character("{t.title()}")' for t in "abcd")
    body = "\n".join(f'    {t} "Line {i}."' if t else f'    "Narration {i}."'
                     for i, t in enumerate(lines))
    return parse({"s.rpy": chars + "\nlabel start:\n" + body + "\n"})


def _namer(script):
    return lambda tag: (script.speaker(tag) if tag else "", "")


def test_who_talks_with_whom_within_a_window():
    s = _script(["a", "b", "a", "b", "c", "", "c"] + [""] * 20 + ["d", "d"])
    p = sc.pairs(s, _namer(s), NARR, window=4)
    assert p[frozenset(("A", "B"))] >= 3 and p[frozenset(("B", "C"))] >= 1
    assert frozenset(("A", "D")) not in p and all(len(k) == 2 for k in p)   # never alone


def test_the_narrator_is_not_a_scene_mate():
    s = _script(["a", "", "a", "", "a", ""] * 3)
    p = sc.pairs(s, lambda t: (s.speaker(t) if t else NARR, ""), NARR)
    assert p == {}


V1 = {"gender": "female", "age": "young adult", "pitch": "moderate pitch"}


def test_alike_means_same_gender_age_and_pitch():
    assert sc.alike(V1, dict(V1, accent="british accent"))
    assert not sc.alike(V1, dict(V1, pitch="high pitch"))
    assert not sc.alike(V1, dict(V1, age="teenager"))
    assert not sc.alike(V1, dict(V1, gender="male"))
    assert not sc.alike(V1, {}) and not sc.alike({}, {})


def test_conflicts_need_enough_scenes_and_alike_voices():
    from collections import Counter
    t = Counter({frozenset(("A", "B")): 5, frozenset(("A", "C")): 5, frozenset(("B", "D")): 1})
    voices = {"A": V1, "B": dict(V1), "C": dict(V1, pitch="low pitch"), "D": dict(V1)}
    assert sc.conflicts(t, voices.get) == [("A", "B")]          # A-C differ, B-D too rare


# ---- the window ---------------------------------------------------------------------------
def _fem_presets(win, n=3):
    return [p for p in win.cfg.settings.presets if p["gender"] == "female"
            and p.get("category") and not p.get("style")][:n]


def test_the_less_important_of_two_alike_neighbours_gets_another_voice(win):
    from collections import Counter

    from app import presets as pm
    win.bank.cached = lambda design: ""
    p1 = _fem_presets(win)[0]
    twin = next(p for p in win.cfg.settings.presets if p["id"] != p1["id"]
                and sc.alike(p, p1) and not p.get("style"))
    a, b = win.cfg.character("SC", "Alpha"), win.cfg.character("SC", "Beta")
    a.update(preset=p1["id"], lines=200, gender="female", preset_auto=True)
    b.update(preset=twin["id"], lines=5, gender="female", preset_auto=True)
    moved = win._separate_similar_voices("SC", Counter({frozenset(("Alpha", "Beta")): 9}))
    assert moved == ["Beta"]
    new = pm.by_id(win.cfg.settings.presets)[win.cfg.characters("SC")["Beta"]["preset"]]
    assert not sc.alike(new, p1) and win.cfg.characters("SC")["Alpha"]["preset"] == p1["id"]


def test_a_chosen_or_made_voice_stays(win):
    from collections import Counter
    win.bank.cached = lambda design: ""
    p1 = _fem_presets(win)[0]
    twin = next(p for p in win.cfg.settings.presets if p["id"] != p1["id"]
                and sc.alike(p, p1) and not p.get("style"))
    together = Counter({frozenset(("Alpha", "Beta")): 9})
    for extra in ({"preset_auto": False}, {"voice_override": "sapi:Zira"}):
        win.cfg.characters("SC2").clear()
        a, b = win.cfg.character("SC2", "Alpha"), win.cfg.character("SC2", "Beta")
        a.update(preset=p1["id"], lines=200, gender="female")
        b.update(preset=twin["id"], lines=5, gender="female", **extra)
        assert win._separate_similar_voices("SC2", together) == []
    win.cfg.characters("SC2")["Beta"].pop("voice_override", None)
    win.cfg.characters("SC2")["Beta"]["preset_auto"] = True
    win.bank.cached = lambda design: "clone-id"                  # the clone already exists
    assert win._separate_similar_voices("SC2", together) == []
    assert win.cfg.characters("SC2")["Beta"]["preset"] == twin["id"]
