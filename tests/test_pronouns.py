from app import pronouns
from app.pronouns import Evidence, collect, guess


def L(*texts, narr=True):
    return [(t, narr) for t in texts]


def test_she_and_he_after_the_name_decide():
    lines = L("Mila smiled and she waved at us.", "Mila lost her keys.",
              "Ren said he was tired.", "Ren rubbed his eyes.", "Mila bit her lip.",
              "Ren scratched his head and he laughed.", "Mila tied her hair and she left.")
    assert guess(lines, ["Mila", "Ren"]) == {"Mila": "female", "Ren": "male"}


def test_not_enough_evidence_says_nothing():
    assert guess(L("Mila smiled and she waved."), ["Mila"]) == {}


def test_a_mixed_story_is_left_alone():
    lines = L("Sam said she was late.", "Sam said he was late.", "Sam lost her hat.",
              "Sam lost his hat.")
    assert guess(lines, ["Sam"]) == {}


def test_a_stretch_with_two_characters_is_ignored():
    lines = L("Mila told Ben she was late.", "Mila asked Ben if he knew her.") * 3
    assert guess(lines, ["Mila", "Ben"]) == {}


def test_the_next_narration_line_counts_but_dialogue_does_not():
    narr = L("Mila turned around.", "She smiled.", "Mila stepped back.", "Her hands shook.",
             "Mila sat down.", "She sighed.", "Mila looked up.", "Her eyes were wet.")
    assert guess(narr, ["Mila"]) == {"Mila": "female"}
    spoken = [("Mila turned around.", True), ("He is so annoying, she said.", False)] * 4
    assert collect(spoken, ["Mila"])["Mila"].male == 0   # a spoken "he" is not about Mila


def test_names_are_whole_words_and_case_sensitive():
    lines = L("Milan said he was fine.") * 6 + L("The mila bird flew; she sang.") * 6
    assert guess(lines, ["Mila"]) == {}


def test_regex_characters_in_a_name_are_safe():
    assert guess(L("Dr. X (the boss) sighed; he left. His coat stayed. He came back.") * 2,
                 ["Dr. X (the boss)"]) in ({"Dr. X (the boss)": "male"}, {})


def test_no_names_no_lines():
    assert guess([], ["Mila"]) == {} and guess(L("x"), []) == {}
    assert Evidence(3, 0).gender == "" and Evidence(4, 0).gender == "female"
    assert pronouns.MIN_EVIDENCE == 4


# ---- the window ---------------------------------------------------------------------------
def _setup(win, name, gender, auto=True, **extra):
    rec = win.cfg.character("PG", name)
    voice = next(p["id"] for p in win.cfg.settings.presets if p["gender"] == gender)
    rec.update(gender=gender, gender_auto=auto, preset=voice, **extra)   # a voice that fits
    return rec


def test_the_story_corrects_a_name_based_guess(win):
    win.bank.cached = lambda design: ""                    # no voice made yet
    _setup(win, "Alex", "male")                            # the name list said male
    done = win._apply_pronoun_genders("PG", {"Alex": "female"})
    rec = win.cfg.characters("PG")["Alex"]
    assert done == ["Alex"] and rec["gender"] == "female" and rec["gender_auto"] is True
    from app import presets
    p = presets.by_id(win.cfg.settings.presets).get(rec.get("preset") or "")
    assert p is None or p["gender"] == "female"            # the voice follows


def test_a_gender_you_set_or_a_voice_you_chose_is_never_overridden(win):
    win.bank.cached = lambda design: ""
    _setup(win, "Set", "male", auto=False)
    _setup(win, "Own", "male", voice_override="sapi:Zira")
    _setup(win, "Picked", "male", preset_auto=False)
    done = win._apply_pronoun_genders("PG", {"Set": "female", "Own": "female",
                                             "Picked": "female"})
    assert done == []
    assert [win.cfg.characters("PG")[n]["gender"] for n in ("Set", "Own", "Picked")] == \
        ["male"] * 3


def test_a_made_voice_is_not_swapped_behind_your_back(win):
    _setup(win, "Made", "male")
    before = dict(win.cfg.characters("PG")["Made"])
    win.bank.cached = lambda design: "clone-id"            # the clone already exists
    assert win._apply_pronoun_genders("PG", {"Made": "female"}) == []
    after = win.cfg.characters("PG")["Made"]
    assert after["gender"] == "male" and after["preset"] == before["preset"]


def test_agreeing_guesses_and_unknown_names_change_nothing(win):
    _setup(win, "Same", "female")
    assert win._apply_pronoun_genders("PG", {"Same": "female", "Nobody": "male"}) == []
