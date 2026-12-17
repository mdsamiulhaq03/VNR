"""Quiet time: the whole next lines made ahead, and the main cast's voices made before
they're needed, without ever holding up the line being read."""
import threading
import time

from app import voice_prep
from app.config import NARRATOR
from app.game_scripts.renpy_script import Matcher, parse
from app.speech_queue import Line, SpeechQueue
from app.tts.base import TTSCancelled
from tests.test_ocr_loop import _wait
from tests.test_voicestudio_gate import FakeSession, _engine


def _busy_engine(delay=0.3):
    """An engine already busy with one request ("first"), so others queue up."""
    s = FakeSession(delay=delay)
    e = _engine(s)
    e.available = lambda: True
    t = threading.Thread(target=lambda: e.synth("first", "v"))
    t.start()
    time.sleep(0.05)
    return s, e, t


def _in(e, tier, text, **kw):
    def run():
        try:
            if tier == "line":
                e.synth(text, "v")
            else:
                with getattr(e, {"bg": "background", "idle": "idle"}[tier])(**kw):
                    e.synth(text, "v")
        except TTSCancelled:
            pass
    t = threading.Thread(target=run)
    t.start()
    time.sleep(0.03)                   # queue in this order
    return t


# ----------------------------------------------------------------- request tiers
def test_line_then_next_line_then_quiet_time():
    s, e, first = _busy_engine()
    ts = [_in(e, "idle", "idle"), _in(e, "bg", "bg"), _in(e, "line", "line")]
    for t in [first] + ts:
        t.join(5)
    assert s.order == ["first", "line", "bg", "idle"]


def test_quiet_time_waits_for_idle_ok():
    s, e, first = _busy_engine(0.05)
    ok = {"v": False}
    e.idle_ok = lambda: ok["v"]
    t = _in(e, "idle", "idle")
    first.join(2)
    time.sleep(0.3)
    assert s.order == ["first"]                  # held back
    ok["v"] = True
    t.join(2)
    assert s.order == ["first", "idle"]


def test_urgent_quiet_time_goes_like_a_line():
    s, e, first = _busy_engine()
    need = {"v": False}
    ts = [_in(e, "bg", "bg"), _in(e, "idle", "needed", urgent=lambda: need["v"])]
    need["v"] = True                             # the line being read waits for it
    for t in [first] + ts:
        t.join(5)
    assert s.order == ["first", "needed", "bg"]


def test_stale_quiet_time_request_is_dropped():
    s, e, first = _busy_engine()
    gone = {"v": False}

    def run():
        try:
            with e.idle(), e.cancel_when(lambda: gone["v"]):
                e.synth("guess", "v")
        except TTSCancelled:
            pass
    t = threading.Thread(target=run)
    t.start()
    time.sleep(0.05)
    gone["v"] = True
    for x in (first, t):
        x.join(3)
    assert s.order == ["first"]


# ------------------------------------------------------------ whole line ahead
class Rec:
    name = "vs"

    def __init__(self, delay=0.05):
        self.delay, self.calls = delay, []

    def available(self):
        return True

    def synth(self, text, voice, speed=1.0, **o):
        self.calls.append((text, o.get("steps")))
        time.sleep(self.delay)
        return b"RIFF" + text.encode()


class P:
    paused = False

    def __init__(self):
        self.got = []

    def enqueue_bytes(self, b, tag=None, effect=None):
        self.got.append(b)

    def stop(self):
        pass

    def is_playing(self):
        return False


LINE = Line("G", "Aiko", "This is the first sentence. Second one here. And the third.")


def test_whole_line_prefetch_then_say_sends_nothing_new():
    vs, pl = Rec(), P()
    q = SpeechQueue(vs, None, pl)
    q.quick_steps = lambda: 8
    q.prefetch(LINE, whole=True, tier="bg")
    assert _wait(lambda: len(vs.calls) == 2)
    time.sleep(0.1)
    assert vs.calls == [("This is the first sentence.", 8),
                        ("Second one here. And the third.", None)]
    q.say(LINE)
    assert _wait(lambda: len(pl.got) == 2)
    q.shutdown()
    assert len(vs.calls) == 2                    # both were ready


def test_line_waiting_for_a_queued_guess_pulls_it_forward():
    """The player clicks to a line whose rest is still queued as quiet-time work behind
    another guess: it goes first instead of making the line wait."""
    s, e, first = _busy_engine(0.3)
    q = SpeechQueue(e, None, P())
    t_bg = _in(e, "bg", "someone else's next line")
    q.prefetch(Line("G", "Aiko", "Pulled forward line, now."), whole=True, tier="idle")
    time.sleep(0.05)
    q.say(Line("G", "Aiko", "Pulled forward line, now."))
    for t in (first, t_bg):
        t.join(5)
    assert _wait(lambda: len(s.order) >= 3)
    q.shutdown()
    assert s.order[:3] == ["first", "Pulled forward line, now.", "someone else's next line"]


def test_stale_guess_stops_before_sending():
    s, e, first = _busy_engine(0.3)
    q = SpeechQueue(e, None, P())
    gone = {"v": False}
    q.prefetch(LINE, whole=True, tier="idle", stale=lambda: gone["v"])
    time.sleep(0.05)
    gone["v"] = True                       # the player went somewhere else
    first.join(3)
    time.sleep(0.4)
    q.shutdown()
    assert s.order == ["first"]            # none of the guessed line was sent


# ------------------------------------------------------------ script look-ahead
AHEAD_SCRIPT = ('define m = Character("Mila")\ndefine a = Character("Aida")\n'
                'label start:\n    m "One."\n    a "Two."\n    m "Three."\n    a "Four."\n'
                '    m "Five."\n')


def _ahead_win(win, monkeypatch):
    sc = parse({"script.rpy": AHEAD_SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(
                            (line.text, kw.get("tier") or ("bg" if background else ""),
                             kw.get("whole", False), kw.get("stale"))))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Aida")
    win.cfg.settings.read_names = False
    win.ocr._running = True
    return sc, calls


def test_three_lines_ahead_in_order_of_need(win, monkeypatch):
    sc, calls = _ahead_win(win, monkeypatch)
    try:
        win._on_hook_line("Mila", "One.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert [(t, tier, whole) for t, tier, whole, _ in calls] == [
            ("Two.", "bg", True), ("Three.", "idle", True), ("Four.", "idle", True)]
        old = calls[0][3]
        assert old() is False
        win._on_hook_line("Aida", "Two.", "game/" + sc.lines[1].id, {"how": "screen"})
        assert old() is True                     # the old guesses went stale
    finally:
        win.ocr._running = False
        win._matcher = None


def test_setting_off_keeps_the_old_single_prefetch(win, monkeypatch):
    sc, calls = _ahead_win(win, monkeypatch)
    win.cfg.settings.prepare_ahead = False
    try:
        win._on_hook_line("Mila", "One.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert [(t, tier, whole) for t, tier, whole, _ in calls] == [("Two.", "bg", False)]
    finally:
        win.cfg.settings.prepare_ahead = True
        win.ocr._running = False
        win._matcher = None


MEET_SCRIPT = ('define m = Character("Mila")\nlabel start:\n    m "One."\n'
               '    "Sect Mate" "Two, from someone new."\n    m "Three."\n')


def test_unmet_speaker_is_made_ahead_and_stays_hidden(win, monkeypatch):
    sc = parse({"script.rpy": MEET_SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(
                            (line.speaker, line.text, kw.get("tier"))))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    monkeypatch.setattr(win.bank, "enabled", lambda: True)
    warmed = []
    monkeypatch.setattr(win.bank, "prewarm", lambda d: warmed.append(d))
    win.cfg.character(win.game, "Mila")
    win.cfg.settings.read_names = False
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "One.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert ("Sect Mate", "Two, from someone new.", "bg") in calls
        assert warmed == [win.cfg.design(win.game, "Sect Mate")]   # their voice first
        assert win.cfg.characters(win.game)["Sect Mate"].get("unmet")
        assert "Sect Mate" not in win.cfg.met_characters(win.game)   # hidden until met
    finally:
        win.ocr._running = False
        win._matcher = None


def test_unmet_speaker_heard_under_another_name_is_not_added(win, monkeypatch):
    sc = parse({"script.rpy": MEET_SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    calls = []
    monkeypatch.setattr(win.queue, "prefetch",
                        lambda line, background=False, **kw: calls.append(line.speaker))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    monkeypatch.setattr(win.bank, "enabled", lambda: True)
    win.playlog.mark_seen(win.game, sc.lines[1].id)       # heard before, as someone else
    win.cfg.character(win.game, "Mila")
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "One.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert "Sect Mate" not in calls
        assert "Sect Mate" not in win.cfg.characters(win.game)
    finally:
        win.ocr._running = False
        win._matcher = None


def test_unmet_speaker_not_added_with_prepare_ahead_off(win, monkeypatch):
    sc = parse({"script.rpy": MEET_SCRIPT})
    win._matcher, win._matcher_game = Matcher(sc), win.game
    monkeypatch.setattr(win.queue, "prefetch", lambda line, background=False, **kw: None)
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    monkeypatch.setattr(win.bank, "enabled", lambda: True)
    win.cfg.settings.prepare_ahead = False
    win.cfg.character(win.game, "Mila")
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "One.", "game/" + sc.lines[0].id, {"how": "screen"})
        assert "Sect Mate" not in win.cfg.characters(win.game)
    finally:
        win.cfg.settings.prepare_ahead = True
        win.ocr._running = False
        win._matcher = None


# --------------------------------------------------------------- the main cast
def _cast_script():
    rows = ['define m = Character("Mila")', 'define mt = Character("Mila (thinking)")',
            'define b = Character("Bob")', 'define p = Character("[player_name]")',
            'label start:']
    rows += ['    m "Hello there, how are you today."'] * 15
    rows += ['    mt "*whispers* I wonder what he wants."'] * 4       # folds into Mila
    rows += ['    m "*Seductively* Come closer."'] * 3
    rows += ['    m "*sadly* I miss you."'] * 2
    rows += ['    b "Yo."'] * 5                                        # too few lines
    rows += ['    p "I am the player."'] * 30                          # name set in-game
    rows += ['    "The rain kept falling."'] * 21
    return parse({"script.rpy": "\n".join(rows) + "\n"})


def _tag(name):
    if name.endswith(" (thinking)"):
        return name[:-11], "thinking"
    return name, ""


def test_plan_keeps_the_main_cast_most_lines_first():
    found = voice_prep.plan(_cast_script(), _tag, read_narrator=True)
    assert [(p.name, p.lines) for p in found] == [("Mila", 24), (NARRATOR, 21)]


def test_plan_skips_narrator_when_it_is_off():
    found = voice_prep.plan(_cast_script(), _tag, read_narrator=False)
    assert [p.name for p in found] == ["Mila"]


class FakeBank:
    def __init__(self):
        self.made = []
        self.cfg = type("C", (), {"settings": type("S", (), {"vs_voice_bank": {}})()})()
        self.vs = type("V", (), {"available": lambda self: True})()

    def enabled(self):
        return True

    def cached(self, design):
        return "id" if ("base", design["label"]) in self.made else ""

    def _background(self, key=""):
        import contextlib
        return contextlib.nullcontext()

    def get_profile(self, design):
        self.made.append(("base", design["label"]))
        return "id"


def test_prep_makes_voices_and_skips_ready_ones():
    bank = FakeBank()
    bank.made.append(("base", "Bob"))                   # already made
    prep = voice_prep.VoicePrep(bank)
    d = lambda n: {"label": n, "seed": 1}               # noqa: E731
    prep.start([("Mila", d("Mila")), ("Bob", d("Bob")), ("Ann", d("Ann"))])
    assert _wait(lambda: len(bank.made) == 3)
    time.sleep(0.1)
    assert bank.made == [("base", "Bob"), ("base", "Mila"), ("base", "Ann")]


def test_prep_stop_ends_the_run():
    bank = FakeBank()
    slow = bank.get_profile

    def get(design):
        time.sleep(0.2)
        return slow(design)
    bank.get_profile = get
    prep = voice_prep.VoicePrep(bank)
    prep.start([(n, {"label": n}) for n in ("A", "B", "C", "D")])
    time.sleep(0.05)
    prep.stop()
    time.sleep(0.6)
    assert len(bank.made) <= 1


def test_a_name_the_game_shows_differently_is_skipped():
    """The script's "MC" is shown in the game as the player's chosen name: already heard
    lines of theirs, but no "MC" in the Cast -> no stray voice for "MC"."""
    found = {p.name: p for p in voice_prep.plan(_cast_script(), _tag, read_narrator=True)}
    mila = found["Mila"]
    assert voice_prep.shown_as_someone_else(mila, known=set(), seen={mila.ids[0]})
    assert not voice_prep.shown_as_someone_else(mila, known=set(), seen=set())   # not met yet
    assert not voice_prep.shown_as_someone_else(mila, known={"Mila"}, seen={mila.ids[0]})


def test_heard_before_line_made_ahead_at_its_faster_pace_is_used():
    """A line heard before (read faster) made ahead at that pace: say() finds it."""
    vs, pl = Rec(), P()
    q = SpeechQueue(vs, None, pl)
    q.quick_steps = lambda: 8
    fast = Line("G", "Aiko", "Heard this one before. Twice now.", speed_mult=1.4)
    q.prefetch(fast, whole=True, tier="bg")
    assert _wait(lambda: len(vs.calls) == 1)
    time.sleep(0.1)
    q.say(Line("G", "Aiko", "Heard this one before. Twice now.", speed_mult=1.4))
    assert _wait(lambda: len(pl.got) == 1)
    q.shutdown()
    assert len(vs.calls) == 1                    # ready: not made again


def test_lines_ahead_get_the_heard_before_pace(win, monkeypatch):
    got = []
    monkeypatch.setattr(win.queue, "prefetch", lambda line, **kw: got.append(line))
    monkeypatch.setattr(win, "_speak", lambda n, t, h="": None)
    win.cfg.character(win.game, "Mila")
    win.cfg.character(win.game, "Aida")
    win.cfg.settings.read_names = False
    win.cfg.game_info(win.game)["heard_policy"] = "fast"
    win.playlog.mark_heard(win.game, win.playlog.line_key(win.game, "Aida", "Heard."))
    win.ocr._running = True
    try:
        win._on_hook_line("Mila", "One.", "game/s.rpy:1", {"how": "screen", "next": [
            {"who": "Aida", "what": "Heard.", "id": "s.rpy:2"},
            {"who": "Mila", "what": "New.", "id": "s.rpy:3"}]})
    finally:
        win.ocr._running = False
    pace = {ln.text: ln.speed_mult for ln in got}
    assert pace == {"Heard.": win.HEARD_FAST, "New.": 1.0}


# ------------------------------------------------- a line being prepared goes first
def test_guesses_wait_while_a_line_is_coming():
    s = FakeSession(delay=0.05)
    e = _engine(s)
    with e.line_coming():
        t = _in(e, "bg", "guess")
        time.sleep(0.3)
        assert s.order == []                     # held while the line is on its way
        e.synth("the line", "v")
    t.join(5)
    assert s.order == ["the line", "guess"]


def test_a_guess_the_line_waits_for_still_goes_during_the_hold():
    s = FakeSession(delay=0.05)
    e = _engine(s)
    want = {"v": False}
    with e.line_coming():
        t = _in(e, "bg", "guess", urgent=lambda: want["v"])
        time.sleep(0.2)
        assert s.order == []
        want["v"] = True                         # the line needs this very request
        t.join(5)
        assert s.order == ["guess"]


def test_line_being_prepared_is_not_overtaken_by_the_next_lines_guess():
    """The guess for the next line is asked for while the line is still being prepared
    (its voice looked up, its text shaped): the line's request still goes first."""
    s = FakeSession(delay=0.1)
    e = _engine(s)
    e.available = e.available_nowait = lambda: True
    q = SpeechQueue(e, None, P())
    slow = q.direct

    def direct(line):
        time.sleep(0.25)                         # (preparing the line)
        return slow(line)
    q.direct = direct
    q.say(Line("G", "Aiko", "Now the line itself."))
    time.sleep(0.05)
    q.direct = slow                              # (the guess isn't slow to prepare)
    q.prefetch(Line("G", "Aiko", "The next line, guessed."), tier="bg")
    assert _wait(lambda: len(s.order) == 2, 5)
    q.shutdown()
    assert s.order == ["Now the line itself.", "The next line, guessed."]
    assert e._line_holds == 0


# ------------------------------------------------- Up next: "making" only when it is
def test_sent_is_told_when_the_turn_comes_not_while_waiting():
    s, e, first = _busy_engine(delay=0.3)
    told = []

    def run():
        with e.background(), e.when_sent(lambda: told.append(time.monotonic())):
            e.synth("guess", "v")
    t0 = time.monotonic()
    t = threading.Thread(target=run)
    t.start()
    time.sleep(0.1)
    assert told == []                            # still waiting behind "first"
    t.join(5)
    first.join(5)
    assert len(told) == 1 and told[0] - t0 >= 0.15


def test_guesses_say_queued_then_making_then_ready_one_at_a_time():
    s = FakeSession(delay=0.3)
    e = _engine(s)
    e.available = e.available_nowait = lambda: True
    q = SpeechQueue(e, None, P())
    a, b = [], []
    q.prefetch(Line("G", "Aiko", "First guess, made now."), tier="bg", on_state=a.append)
    time.sleep(0.1)
    q.prefetch(Line("G", "Aiko", "Second guess, waits."), tier="idle", on_state=b.append)
    time.sleep(0.1)
    assert a == ["queued", "making"] and b == ["queued"]     # not both "making" at once
    assert _wait(lambda: b[-1:] == ["ready"], 5)
    q.shutdown()
    assert a == ["queued", "making", "ready"] and b == ["queued", "making", "ready"]


def test_up_next_row_says_waiting_until_its_turn(app):
    import time as _t
    from app.ui.stage import _UpRow
    r = _UpRow()
    r.set("Fiadh", "Hi.", "queued", "", None)
    assert r.state_text()[0] == "waiting"
    r.set("Fiadh", "Hi.", "making", "", _t.monotonic() - 0.5)
    assert r.state_text()[0].startswith("making 0.5")
