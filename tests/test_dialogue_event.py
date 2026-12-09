import json

from app.dialogue import (CLIPBOARD, HOOK, OCR, SCRIPT, Dedupe, DialogueEvent, Upcoming)
from app.sources.hook_source import HookSource

PACKET = {"t": "say", "who": "Mila", "what": "Hello  there.", "id": "game/s.rpy:7",
          "how": "screen", "odd": False, "dyn": True, "game": "Eden", "dir": "C:/G/Eden",
          "ident": "Eden-1|Eden", "seen": True, "rollback": False, "ital": True, "seq": 9,
          "sid": 77, "cmd": 5000, "v": 8,
          "next": [{"who": "Yuki", "what": "Hi!", "id": "s.rpy:8"}, "junk"]}


def _feed(packet=PACKET):
    got_event, got_line = [], []
    hs = HookSource(lambda *a: got_line.append(a), port=0)
    hs.on_event = got_event.append
    hs.feed(json.dumps(packet).encode())
    return got_event, got_line


def test_the_hook_builds_an_event_with_everything_the_packet_said():
    (ev,), (line,) = _feed()
    assert ev.source == HOOK and ev.who == "Mila" and ev.text == "Hello there."
    assert (ev.id, ev.game, ev.dir, ev.ident) == ("game/s.rpy:7", "Eden", "C:/G/Eden",
                                                  "Eden-1|Eden")
    assert (ev.seen, ev.rollback, ev.ital, ev.dyn, ev.odd) == (True, False, True, True, False)
    assert (ev.seq, ev.sid, ev.cmd) == (9, 77, 5000)
    assert ev.upcoming == (Upcoming("Yuki", "Hi!", "s.rpy:8"),)


def test_the_old_callback_still_gets_the_same_facts():
    (ev,), ((who, text, lid, extra),) = _feed()
    assert (who, text, lid) == ("Mila", "Hello there.", "game/s.rpy:7")
    assert extra == ev.as_extra() | {"next": extra["next"]}
    assert extra["next"] == [{"who": "Yuki", "what": "Hi!", "id": "s.rpy:8"}]
    assert extra["cmd"] == 5000 and extra["ital"] is True


def test_without_an_event_handler_nothing_changes():
    hs = HookSource(lambda *a: None, port=0)
    assert hs.on_event is None
    hs.feed(json.dumps(PACKET).encode())          # no error


def test_a_v6_packet_gives_an_event_with_defaults():
    (ev,), _ = _feed({"t": "say", "who": "A", "what": "Hi.", "id": "a:1", "game": "G"})
    assert (ev.seq, ev.cmd, ev.seen, ev.ital, ev.upcoming) == (0, 0, False, False, ())


def test_other_sources_build_the_same_shape():
    o = DialogueEvent.from_ocr("Mila", "Hi.", 0.93, fixed=True)
    assert (o.source, o.who, o.confidence, o.fixed, o.id) == (OCR, "Mila", 0.93, True, "")
    s = DialogueEvent.from_script("s.rpy:3", "Yuki", "Yo.")
    assert (s.source, s.id, s.who) == (SCRIPT, "s.rpy:3", "Yuki")
    c = DialogueEvent.from_clipboard("  Some   copied\ntext ")
    assert c.source == CLIPBOARD and c.text == "Some copied text" and c.who == ""
    assert c.id == DialogueEvent.from_clipboard("Some copied text").id     # same line, same id
    assert c.id != DialogueEvent.from_clipboard("Another line").id


def test_events_are_immutable():
    ev = DialogueEvent("Hi.")
    try:
        ev.text = "x"
    except Exception as e:
        assert "frozen" in type(e).__name__.lower() or "assign" in str(e).lower()
    else:
        raise AssertionError("an event must not change after it is made")


def test_dedupe_drops_only_an_immediate_repeat():
    d = Dedupe()
    a, b = DialogueEvent.from_clipboard("One."), DialogueEvent.from_clipboard("Two.")
    assert d.fresh(a) and not d.fresh(a) and d.fresh(b) and d.fresh(a)
