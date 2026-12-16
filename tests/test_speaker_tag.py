"""Speaker-name tags: "Zalton (thinking)" is Zalton, heard as a thought."""
from app.directions import split_speaker_tag
from app.speech_queue import Line, SpeechQueue


def test_tags_fold_into_the_character():
    assert split_speaker_tag("Zalton (thinking)") == ("Zalton", "thought")
    assert split_speaker_tag("Zalton (Thoughts)") == ("Zalton", "thought")
    assert split_speaker_tag("Zalton (whispering)") == ("Zalton", "")
    assert split_speaker_tag("Mika [angrily]") == ("Mika", "")
    assert split_speaker_tag("Mika (quietly)") == ("Mika", "")
    assert split_speaker_tag("Dr. Askarova （whispers）") == ("Dr. Askarova", "")
    assert split_speaker_tag("Ann (off-screen)") == ("Ann", "")
    assert split_speaker_tag("Ann (on the phone)") == ("Ann", "phone")


def test_unknown_tags_and_plain_names_stay():
    for name in ("Bro (Mark)", "??? (Mika)", "(thinking)", "???", "Zalton", "", "Seo-yeon"):
        assert split_speaker_tag(name) == (name, "")


def test_queue_reads_a_tagged_line_as_it_is():
    q = SpeechQueue.__new__(SpeechQueue)
    d = q.direct(Line("g", "Zalton", "*whispers* Come closer.", effect="thought"))
    assert d.spoken == "Come closer." and not hasattr(d, "variant")
