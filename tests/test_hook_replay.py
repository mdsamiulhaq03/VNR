"""A recorded hook session, replayed through the whole app with a fake voice."""
import time

from tests.replay import load, replay

SESSION = "tests/data/hook_session.jsonl"


def _wait(cond, t=8.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _run(win, monkeypatch):
    win.cfg.settings.muted = False
    win.cfg.settings.quiet_skip = False
    win.cfg.settings.read_narrator = True
    win.cfg.settings.read_names = False
    win.cfg.settings.prepare_ahead = False
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Yuki")
    return replay(win, load(SESSION), settle=0.35)


def test_the_session_is_read_in_order_and_the_noise_is_dropped(win, monkeypatch):
    vs, handled, hs = _run(win, monkeypatch)
    try:
        assert [t for _w, t, _l in handled] == [
            "Good morning!", "Hi, Mila.", "A pause.", "I wonder what she wants.",
            "Hi, Mila.", "Bye for now."]                  # the repeat and the late one: gone
        assert hs.stale_dropped == 2
        assert _wait(lambda: len(win.queue.player.audio) >= 5)
        played = [a[4:].decode() for a in win.queue.player.audio]    # (the fake voice: RIFF+text)
        assert played == ["Good morning!", "Hi, Mila.", "A pause.",
                          "I wonder what she wants.", "Hi, Mila.", "Bye for now."][:len(played)]
        assert "LATE DUPLICATE" not in " ".join(c["text"] for c in vs.calls)
    finally:
        win.ocr._running = False


def test_the_inner_thought_and_the_rollback_are_treated_as_such(win, monkeypatch):
    vs, handled, hs = _run(win, monkeypatch)
    try:
        assert _wait(lambda: len(win.queue.player.audio) >= 6)
        info = win.cfg.game_info(win.game)
        assert info["resume"]["text"] == "Bye for now."      # the last NEW line
        assert info["lines"] == 5                            # 6 lines shown, 1 was a rollback
        thought = next(c for c in vs.calls if c["text"] == "I wonder what she wants.")
        assert thought  # spoken (as a thought: the effect is applied after the voice)
    finally:
        win.ocr._running = False


def test_the_hook_is_asked_to_move_on_with_the_ports_in_the_recording(win, monkeypatch):
    sent = []
    monkeypatch.setattr(win.hook, "send_dismiss",
                        lambda port, lid: (sent.append((port, lid)), True)[1])
    win.cfg.settings.auto_advance = True
    vs, handled, hs = _run(win, monkeypatch)
    try:
        win._advance()                                       # the last line: ask the game
        assert sent == [(5000, "game/s.rpy:5")]
    finally:
        win.ocr._running = False
