"""Settings > Voice > Emotion: Off means no emotion processing at all."""
from app import emotion
from app.config import NARRATOR
from app.speech_queue import Line, SpeechQueue
from tests.test_skipping import NullPlayer, SlowEngine
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def test_plain_strips_directions_without_mood():
    d = emotion.plain("*Angrily* GET OUT NOW!! ♥")
    assert d.spoken == "Get out now!!"
    assert (d.mood, d.variant, d.speed) == ("", "", 1.0)
    assert emotion.plain("*moans*").spoken == ""             # no sound is made up


def test_emotion_off_runs_no_mood_detection():
    q = SpeechQueue(SlowEngine(0), None, NullPlayer())
    try:
        q.emotion_on = lambda line: False
        before = emotion.runs
        d = q.direct(Line("g", "A", "*whispers* Come closer…"))
        assert d.spoken == "Come closer…" and d.variant == "" and d.speed == 1.0
        assert emotion.runs == before                     # parse() never ran
        say, _ = q._prepared(q.primary, {}, "Haha, sure.", None, act=False)
        assert "[" not in say                             # no expression tags either
    finally:
        q.shutdown()


def test_master_game_and_character_switches(win):
    cfg, g = win.cfg, win.game
    cfg.character(g, "Mila")
    assert cfg.emotion_on(g, "Mila")
    cfg.update_character(g, "Mila", emotion=False)
    assert not cfg.emotion_on(g, "Mila") and cfg.emotion_on(g, NARRATOR)
    cfg.update_character(g, "Mila", emotion=True)
    cfg.settings.emotion = False
    assert not cfg.emotion_on(g, "Mila")
    win._set_game_emotion(g, True)                        # per-game override wins
    assert cfg.emotion_on(g, "Mila")
    win._set_game_emotion(g, None)
    assert not cfg.emotion_on(g)
    cfg.settings.emotion = True


def test_toggle_emotion_takes_effect_on_the_next_line(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    win.cfg.settings.emotion = True
    win._toggle_emotion()
    assert win.cfg.settings.emotion is False
    assert win.settings_view.cb_emotion.currentData() is False
    win._show_and_speak("Mila", "*sadly* I miss you.")
    assert not win.queue.emotion_on(said[-1])
    before = emotion.runs
    win.queue.direct(said[-1])
    assert emotion.runs == before
    card = win.chars.cards.get("Mila")
    assert card is not None and not card.cb_emotion.isEnabled()
    assert not card.emotion_note.isHidden()
    win._toggle_emotion()
    assert win.cfg.settings.emotion is True and card.cb_emotion.isEnabled()


def test_muted_character_and_short_lines_are_not_read(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line.text))
    win.cfg.character(win.game, "Zed")
    win.cfg.update_character(win.game, "Zed", muted=True)
    win._show_and_speak("Zed", "You can't hear me.")
    assert said == []
    win.cfg.settings.skip_short = 4
    win._show_and_speak("Mila", "Hm.")
    assert said == []
    win._show_and_speak("Mila", "Hello there.")
    assert said == ["Hello there."]
    win.cfg.settings.skip_short = 0
