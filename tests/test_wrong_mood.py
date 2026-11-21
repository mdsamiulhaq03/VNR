"""'Wrong mood…': the player picks a line's mood; it is kept and replayed with it."""
from app import emotion


def test_forced_mood_beats_directions_and_wording():
    assert emotion.parse("*whispers* Come here.", hint="!angry").mood == "angry"
    assert emotion.parse("I HATE THIS!!", hint="!sad").mood == "sad"
    assert emotion.parse("*giggles* Hi.", hint="!").mood == ""          # neutral
    assert emotion.parse("*whispers* Come here.", hint="angry").mood == "whisper"


def test_mood_fix_is_stored_shown_and_spoken(win, monkeypatch):
    spoken = []
    monkeypatch.setattr(win.queue, "say", lambda line: spoken.append(line))
    win._log_line("Mila", "Hello there.", "", "", True)
    win._flush_rows()
    win._set_mood_fix("Mila", "Hello there.", "sad")
    assert spoken and spoken[-1].mood_hint == "!sad"
    assert win._mood_fix("Mila", "Hello there.") == "sad"
    from app.ui.dashboard import _MOOD, _SPEAKER
    rows = [win.transcript.item(i) for i in range(win.transcript.count())
            if tuple(win.transcript.item(i).data(_SPEAKER) or ()) == ("Mila", "Hello there.")]
    assert rows and rows[-1].data(_MOOD) == "sad"
    win._speak("Mila", "Hello there.")                    # every later replay too
    assert spoken[-1].mood_hint == "!sad"
    win._set_mood_fix("Mila", "Hello there.", None, replay=False)   # back to automatic
    assert win._mood_fix("Mila", "Hello there.") is None
    win._speak("Mila", "Hello there.")
    assert spoken[-1].mood_hint == ""


def test_line_menu_has_wrong_mood():
    from app.ui.dashboard import LINE_ACTIONS
    assert ("mood", "smile", "Wrong mood…") in LINE_ACTIONS
