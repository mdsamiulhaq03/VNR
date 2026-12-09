"""The Ren'Py script parser, pinned by a snapshot: any change in what it finds is seen.

To accept an intended change:  UPDATE_SNAPSHOTS=1 pytest tests/test_script_snapshot.py
"""
import json
import os
from pathlib import Path

from app.game_scripts.renpy_script import Learned, parse

DATA = Path(__file__).parent / "data"


def _snapshot() -> dict:
    sc = parse({"script.rpy": (DATA / "snapshot_script.rpy").read_text("utf-8")})
    return {
        "chars": {t: {"name": c.name, "colour": c.colour} for t, c in sorted(sc.chars.items())},
        "lines": [{"id": ln.id, "tag": ln.tag, "speaker": sc.speaker(ln.tag), "text": ln.text}
                  for ln in sc.lines],
        "next": {ln.id: (sc.next_line(ln.id).id if sc.next_line(ln.id) else None)
                 for ln in sc.lines},
    }


def test_the_parser_still_finds_exactly_what_it_found():
    snap = DATA / "snapshot_script.json"
    now = _snapshot()
    if os.environ.get("UPDATE_SNAPSHOTS") or not snap.exists():
        snap.write_text(json.dumps(now, indent=1, ensure_ascii=False), "utf-8")
    assert now == json.loads(snap.read_text("utf-8"))


def test_the_snapshot_holds_what_the_script_says():
    """The snapshot is reviewed once, by reading it: this pins the parts that matter."""
    s = _snapshot()
    texts = [ln["text"] for ln in s["lines"]]
    assert "not dialogue" not in " ".join(texts) and "scene" not in " ".join(texts)
    assert s["chars"]["m"]["name"] == "Mila" and s["chars"]["m"]["colour"] == "#26d55c"
    assert s["chars"]["mc"]["name"] == ""                 # named by a variable: set later
    assert [ln["speaker"] for ln in s["lines"][:4]] == ["", "Mila", "", "Yuki"]
    assert any(ln["text"] == "Happy birthday!" and ln["speaker"] == "Everybody"
               for ln in s["lines"])
    assert any(ln["speaker"] == "" and ln["text"] == "The end." for ln in s["lines"])


def test_variables_learned_from_the_game_fill_in_later_lines():
    sc = parse({"script.rpy": (DATA / "snapshot_script.rpy").read_text("utf-8")})
    learned = Learned()
    first = sc.lines[0]
    assert learned.fill(first.text) is None                   # [player] not known yet
    learned.learn(sc, sc.lines[2].id, "Alex", "Five more minutes.")   # the hero's name
    assert learned.speaker(sc, "mc") == "Alex"
