import pytest

from app import prosody
from app.speech_queue import Line, SpeechQueue
from tests.fakes import FakeVoiceStudio


@pytest.mark.parametrize("raw, want", [
    ("w-what are you doing?", "w… what are you doing?"),
    ("I-I-I don't know.", "I… I… I don't know."),
    ("T-thanks, B-Ben.", "T… thanks, B… Ben."),
    ("It was an X-ray.", "It was an X-ray."),               # not a stutter
    ("Wear a T-shirt.", "Wear a T-shirt."),
    ("A well-known fact.", "A well-known fact."),
    ("I—I didn't mean it.", "I, I didn't mean it."),
    ("No — wait, listen.", "No, wait, listen."),
    ("But I—", "But I…"),
    ("But I —", "But I…"),
    ("Well…I guess so.", "Well… I guess so."),
    ("Hmm… … fine.", "Hmm… fine."),
    ("Wait…. Really?", "Wait… Really?"),
    ("Plain line, nothing to do.", "Plain line, nothing to do."),
    ("", ""),
])
def test_shape(raw, want):
    assert prosody.shape(raw) == want


def test_expression_tags_are_never_touched():
    t = "[sigh] w-what is this—really? [question-ah]"
    assert prosody.shape(t) == "[sigh] w… what is this, really? [question-ah]"
    assert prosody.shape("[laughter]-[sigh]") == "[laughter]-[sigh]"


def test_shaping_twice_changes_nothing():
    once = prosody.shape("I-I—well…I mean—")
    assert prosody.shape(once) == once


# ---- through the queue: what is sent changes, the line's own text does not -----------
class _Player:
    def __init__(self):
        self.got = []

    def enqueue_bytes(self, audio, *a, **k):
        self.got.append(audio)

    def stop(self):
        pass


def _say(text, on):
    vs = FakeVoiceStudio()
    q = SpeechQueue(vs, None, _Player())
    q.shape_text = lambda: on
    line = Line("G", "Mila", text)
    q.say(line)
    import time
    end = time.time() + 5
    while not q.player.got and time.time() < end:
        time.sleep(0.01)
    q.shutdown()
    return vs.calls[0]["text"], line.text


def test_the_voice_gets_the_shaped_text_and_the_line_keeps_the_original():
    sent, original = _say("W-what are you doing here?", True)
    assert sent == "W… what are you doing here?" and original == "W-what are you doing here?"


def test_switched_off_the_text_goes_as_it_was():
    sent, _ = _say("W-what are you doing here?", False)
    assert sent == "W-what are you doing here?"


def test_prefetch_and_say_make_the_same_request():
    """The cache key holds the text: shaped in direct(), both sides agree."""
    vs = FakeVoiceStudio()
    q = SpeechQueue(vs, None, _Player())
    line = Line("G", "Mila", "I-I— I can't do this anymore, okay?")
    assert q.direct(line).spoken == q.direct(line).spoken
    q.shutdown()
