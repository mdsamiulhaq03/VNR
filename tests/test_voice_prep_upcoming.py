"""Voice prep follows the story: whoever speaks in the next lines is made first."""
from app import emotion, voice_prep
from app.config import NARRATOR
from app.game_scripts.renpy_script import Matcher, parse
from app.voice_prep import Plan, Upcoming

SCRIPT = '''\
define m = Character("Mila")
define y = Character("Yuki")
define z = Character("Zed")
define q = Character("Quill")
label start:
    m "Line one."
    m "Line two."
    "Narration here."
    y "Yuki speaks."
    m "Mila again."
    z "Zed shows up late."
    q "And Quill after him."
'''


def _script():
    return parse({"script.rpy": SCRIPT})


def _tag(raw):
    return raw, ""


def test_upcoming_lists_who_speaks_how_soon_and_leaves_the_narrator_out():
    sc = _script()
    first = sc.lines[0].id
    up = voice_prep.upcoming(sc, first, _tag, True)
    assert list(up) == ["Mila", "Yuki", "Zed", "Quill"]          # in order of appearance
    assert up["Mila"].first_at == 0 and up["Yuki"].first_at == 2
    assert up["Mila"].count == 2 and NARRATOR not in up
    assert up["Zed"].tag == "z"


def test_upcoming_is_limited_to_the_window_and_unknown_position_is_empty():
    sc = _script()
    assert list(voice_prep.upcoming(sc, sc.lines[0].id, _tag, True, n=2)) == ["Mila"]
    assert voice_prep.upcoming(sc, "nope.rpy:1", _tag, True) == {}


def test_upcoming_counts_the_moods_the_lines_use():
    texts = ["Shh… keep your voice down. Stay right here.", "I hate you! Get out of here!",
             "Oh wow, this is amazing! I'm so happy!"]
    variants = [emotion.parse(t).variant for t in texts]
    moody = next((t for t, v in zip(texts, variants) if v), None)
    if moody is None:
        return                                    # no rule gives a variant: nothing to check
    v = emotion.parse(moody).variant
    sc = parse({"script.rpy": f'define m = Character("Mila")\nlabel s:\n    m "Hi."\n'
                              f'    m "{moody}"\n'})
    up = voice_prep.upcoming(sc, sc.lines[0].id, _tag, True)
    assert up["Mila"].moods[v] == 1


def test_a_speaker_about_to_talk_comes_before_the_main_cast():
    found = [Plan("Mila", 100), Plan("Yuki", 50)]
    ahead = {"Zed": Upcoming("Zed", 1, 1)}               # a side character, speaks next
    jobs = voice_prep.order(found, ahead)
    names = [n for n, m, _ in jobs if not m]
    assert names == ["Zed", "Mila", "Yuki"]


def test_without_a_look_ahead_the_order_is_the_old_one():
    found = [Plan("Mila", 100, ["whisper"]), Plan("Yuki", 50, ["sad"])]
    jobs = voice_prep.order(found, {})
    assert [(n, m) for n, m, _ in jobs] == [("Mila", ""), ("Yuki", ""), ("Mila", "whisper"),
                                            ("Yuki", "sad")]


def test_next_lines_moods_come_before_the_common_four_and_the_extras_are_capped():
    found = [Plan("Mila", 100)]
    ahead = {"Mila": Upcoming("Mila", 0, 3, moods=__import__("collections").Counter(
        {"sad": 2}))}
    jobs = voice_prep.order(found, ahead, max_moods=3)
    moods = [(n, m) for n, m, _ in jobs if m]
    assert moods[0] == ("Mila", "sad")                   # the next lines use it
    assert len(moods) == 3                               # capped (the rest are guesses)
    assert set(m for _, m in moods) <= {"sad", *voice_prep.COMMON_MOODS}


def test_the_main_casts_own_moods_are_never_capped():
    found = [Plan("A", 30, ["whisper", "sad", "angry", "happy"]),
             Plan("B", 20, ["whisper", "sad", "angry", "happy"]),
             Plan("C", 20, ["whisper", "sad", "angry", "happy"])]
    jobs = voice_prep.order(found, {}, max_moods=1)
    assert len([1 for _, m, _ in jobs if m]) == 12


# ---- the window --------------------------------------------------------------------
def test_reading_restarts_prep_with_the_speaker_who_is_coming(win, monkeypatch):
    sc = _script()
    win._matcher, win._matcher_game = Matcher(sc), win.game
    win._vs_ok = True
    win.cfg.settings.prepare_ahead = True
    win.bank.enabled = lambda: True
    win.bank.cached = lambda design: ""              # no voice made yet
    started = []
    monkeypatch.setattr(win.prep, "start", lambda jobs, what="": started.append(
        [(j[0], j[2]) for j in jobs]))
    monkeypatch.setattr(win, "_meet_ahead", lambda name, tag: win.cfg.character(
        win.game, name) is not None)
    win._prep_found = (win.game, [Plan("Mila", 100)])
    win.cfg.character(win.game, "Mila")
    win.PREP_EVERY = 1
    win._prep_n = 0
    win._prep_upcoming(sc.lines[0].id)
    assert started, "prep was not restarted"
    names = [n for n, m in started[-1] if not m]
    assert names[0] == "Mila" and "Yuki" in names       # Yuki speaks within the window
