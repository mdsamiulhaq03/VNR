"""The wire format between the in-game hook and VN Reader. The golden packets below are
what each hook version really sends: if a change breaks one, an installed hook breaks."""
import json
import textwrap

from app.game_scripts import renpy_hook
from app.sources.hook_source import HookSource

GOLDEN_V6_SAY = {
    "t": "say", "who": "Mila", "what": "Hello there.", "id": "script.rpy:12",
    "how": "screen", "odd": False, "dyn": False, "game": "Eden", "dir": "C:/Games/Eden",
    "next": [{"who": "Yuki", "what": "Hi!", "id": "script.rpy:13"}],
}
GOLDEN_V7_SAY = dict(GOLDEN_V6_SAY, v=7, sid=1700000000000, seq=5, seen=True,
                     rollback=False)
GOLDEN_V7_HB = {"t": "hb", "v": 7, "sid": 1700000000000, "seq": 4, "game": "Eden",
                "dir": "C:/Games/Eden"}


def _source():
    got = []
    src = HookSource(lambda who, text, lid, extra: got.append((who, text, lid, extra)),
                     port=0)
    return src, got


def _feed(src, msg):
    src.feed(json.dumps(msg).encode("utf-8"))


def test_v6_packet_is_still_understood():
    src, got = _source()
    _feed(src, GOLDEN_V6_SAY)
    who, text, lid, extra = got[0]
    assert (who, text, lid) == ("Mila", "Hello there.", "script.rpy:12")
    assert extra["game"] == "Eden" and extra["dir"] == "C:/Games/Eden"
    assert extra["next"] == [{"who": "Yuki", "what": "Hi!", "id": "script.rpy:13"}]
    assert (extra["seq"], extra["sid"], extra["seen"], extra["rollback"]) == (0, 0, False, False)


def test_v7_packet_carries_seq_seen_and_rollback():
    src, got = _source()
    _feed(src, GOLDEN_V7_SAY)
    extra = got[0][3]
    assert (extra["seq"], extra["sid"], extra["seen"], extra["rollback"]) == (
        5, 1700000000000, True, False)
    assert src.version == 7


def test_repeated_and_older_packets_are_dropped():
    src, got = _source()
    _feed(src, dict(GOLDEN_V7_SAY, seq=5, id="a:1"))
    _feed(src, dict(GOLDEN_V7_SAY, seq=5, id="a:2"))      # the same packet again
    _feed(src, dict(GOLDEN_V7_SAY, seq=3, id="a:3"))      # arrived late
    _feed(src, dict(GOLDEN_V7_SAY, seq=6, id="a:4"))
    assert [g[2] for g in got] == ["a:1", "a:4"]
    assert src.stale_dropped == 2


def test_a_restarted_game_starts_numbering_again():
    src, got = _source()
    _feed(src, dict(GOLDEN_V7_SAY, seq=90, id="a:1"))
    _feed(src, dict(GOLDEN_V7_SAY, sid=1700000099999, seq=1, id="b:1"))
    assert [g[2] for g in got] == ["a:1", "b:1"]


def test_two_games_on_the_port_do_not_hide_each_other():
    src, got = _source()
    _feed(src, dict(GOLDEN_V7_SAY, sid=1, seq=50, id="a:1"))
    _feed(src, dict(GOLDEN_V7_SAY, sid=2, seq=2, id="b:1"))
    assert len(got) == 2


def test_a_late_heartbeat_does_not_change_the_game():
    src, _ = _source()
    _feed(src, dict(GOLDEN_V7_HB, seq=10, game="Eden"))
    _feed(src, dict(GOLDEN_V7_HB, seq=8, game="Other"))
    assert src.game == "Eden"


def test_garbage_is_ignored():
    src, got = _source()
    src.feed(b"\xff\xfe not json")
    src.feed(b"[1, 2]")
    src.feed(json.dumps({"t": "say", "seq": "x", "sid": None, "what": "ok"}).encode())
    assert [g[1] for g in got] == ["ok"]


def test_the_hook_script_is_valid_python_and_stamps_every_packet():
    text = renpy_hook.hook_text()
    assert text.splitlines()[0].startswith(renpy_hook.MARKER)
    assert renpy_hook.installed_version.__name__            # parses "v7" below
    body = text.split("init 999 python:\n", 1)[1]
    compile(textwrap.dedent(body), "zz_vnreader_hook", "exec")
    for needle in ('d["v"], d["sid"], d["seq"]', '"seen": line["seen"]',
                   '"rollback": line["rollback"]'):
        assert needle in text
    assert f"hook v{renpy_hook.VERSION}:" in text.splitlines()[0]


def test_old_hook_is_reported_as_needing_an_update(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / renpy_hook.FILE).write_text("# VN Reader hook v6: old\n", "utf-8")
    assert renpy_hook.installed_version(tmp_path) == 6
    assert renpy_hook.needs_update(tmp_path)
    renpy_hook.install(tmp_path)
    assert renpy_hook.installed_version(tmp_path) == renpy_hook.VERSION
    assert not renpy_hook.needs_update(tmp_path)
