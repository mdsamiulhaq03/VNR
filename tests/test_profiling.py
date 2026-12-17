"""VNR_PROFILE timing: off by default and silent, complete when on; and the benchmark's
arithmetic (tools/voice_bench.py) on made-up events."""
import json
import os
import subprocess
import sys
import timeit
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_off_by_default_in_a_fresh_process():
    env = {k: v for k, v in os.environ.items() if k not in ("VNR_PROFILE", "VN_PROFILE")}
    out = subprocess.run([sys.executable, "-c", "import app.profiling as p; "
                          "print(p.ON, p._writer is None)"], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["False", "True"]
    env["VNR_PROFILE"] = "1"
    out = subprocess.run([sys.executable, "-c", "import app.profiling as p; print(p.ON)"],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "True"


def test_off_means_no_events_from_the_pipeline(monkeypatch):
    from app import profiling
    from app.speech_queue import Line, SpeechQueue
    from tests.fakes import FakeVoiceStudio
    assert profiling.ON is False
    calls = []
    monkeypatch.setattr(profiling, "event", lambda *a, **k: calls.append(a))

    class P:
        paused = False

        def enqueue_bytes(self, *a, **k): pass
        def enqueue_parts(self, *a, **k): pass
        def stop(self, *a, **k): pass
        def is_playing(self): return False
        def wait_idle(self, *a, **k): return True

    q = SpeechQueue(FakeVoiceStudio(), None, P(), speed_getter=lambda: 1.0)
    q.say(Line(game="G", speaker="A", text="Hello there. How are you?"))
    import time
    time.sleep(0.5)
    q.shutdown()
    assert calls == []


def test_on_writes_jsonl_in_order(tmp_path, monkeypatch):
    from app import profiling
    monkeypatch.setattr(profiling, "_sample_loop", lambda: None)   # (no nvidia-smi here)
    monkeypatch.setattr(profiling, "ON", True)
    out = tmp_path / "p.jsonl"
    profiling.start(out)
    for i in range(5):
        profiling.event("x", i=i)
    profiling.stop()
    evs = [json.loads(ln) for ln in out.read_text("utf-8").splitlines()]
    assert evs[0]["ev"] == "start" and [e["i"] for e in evs[1:]] == list(range(5))
    assert all(e["t"] <= f["t"] for e, f in zip(evs, evs[1:]))
    assert profiling._writer is None


def test_guard_costs_nanoseconds():
    """The flag-off cost: one attribute check per call site (~20 per line)."""
    from app import profiling
    per = min(timeit.repeat("if profiling.ON: profiling.event('x')",
                            globals={"profiling": profiling}, number=200000, repeat=3))
    assert per / 200000 < 2e-6                  # well under 2 µs a check (≈ 20-50 ns)


def _bench():
    sys.path.insert(0, str(ROOT / "tools"))
    import voice_bench
    return voice_bench


def test_analysis_of_a_made_up_run(tmp_path):
    vb = _bench()
    ev = [
        {"t": 0.0, "ev": "start", "wall": 1000.0},
        {"t": 1.0, "ev": "bench_line", "i": 0, "who": "A", "chars": 10},
        {"t": 1.001, "ev": "line_in", "trace": 1},
        {"t": 1.002, "ev": "speak", "uid": 7, "trace": 1},
        {"t": 1.003, "ev": "q_take", "uid": 7},
        {"t": 1.010, "ev": "prep", "uid": 7, "chunks": 1},
        {"t": 1.010, "ev": "chunk_req", "uid": 7, "c": 0},
        {"t": 2.500, "ev": "req", "path": "/v1/audio/speech", "tier": "line", "chars": 10,
         "waited": 0.2, "took": 1.2, "status": 200, "kb": 50},
        {"t": 2.510, "ev": "chunk_got", "uid": 7, "c": 0, "how": "made now"},
        {"t": 2.520, "ev": "post", "uid": 7, "c": 0, "ms": 5.0},
        {"t": 2.540, "ev": "play_start", "uid": 7},
        {"t": 4.000, "ev": "play_end", "uid": 7},
        {"t": 5.0, "ev": "bench_line", "i": 1, "who": "B", "chars": 5},
        {"t": 5.001, "ev": "line_in", "trace": 2},
        {"t": 5.002, "ev": "speak", "uid": 8, "trace": 2},
        {"t": 5.003, "ev": "q_take", "uid": 8},
        {"t": 5.004, "ev": "prep", "uid": 8},
        {"t": 5.004, "ev": "chunk_req", "uid": 8, "c": 0},
        {"t": 5.005, "ev": "chunk_got", "uid": 8, "c": 0, "how": "ready"},
        {"t": 5.010, "ev": "play_start", "uid": 8},
    ]
    p = tmp_path / "r.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in ev), "utf-8")
    run = vb.analyse(p)
    vb.match_server(run["reqs"], [(1000.0 + 2.5 + 0.01, 1100, 200)])
    st = vb.stages(run["lines"][0])
    assert round(st["total"]) == 1539 and round(st["queue_wait"]) == 200
    assert st["server"] == 1100 and round(st["transfer"]) == 100
    s = vb.summarise(run)
    assert s["ready_pct"] == 100 and s["n_played"] == 2
    assert round(s["gap_ms"][0]) == 1010                 # play_end 4.0 -> next 5.01
    md = vb.report([("1·warm", run, s)], {"date": "d", "script": "s", "n_lines": 2,
                                          "pause": 1.0, "heard_policy": "read",
                                          "cast": {"A": "x"}, "source_game": "g",
                                          "settings": {}})
    assert "hook packet → audio" in md and "R" in md


def test_percentiles():
    vb = _bench()
    assert vb.pct(list(range(1, 101)), 95) == 95 and vb.pct([5], 95) == 5
    assert vb.pct([], 95) is None and vb.med([1, 2, 3]) == 2


def test_server_log_lines_are_read(tmp_path):
    vb = _bench()
    log = tmp_path / "omnivoice.log"
    log.write_text(
        "2026-12-17 18:31:45,460 INFO [omnivoice.api_activity] API request ab POST "
        "/v1/audio/speech: completed (HTTP 200, 1500 ms)\n"
        "2026-12-17 18:29:38,662 INFO [omnivoice.model] Loading VoiceStudio model on device\n"
        "2026-12-17 18:29:44,856 INFO [omnivoice.model] VoiceStudio model loaded successfully.\n",
        "utf-8")
    from datetime import datetime
    t = datetime(2026, 12, 17, 18, 0).timestamp()
    reqs, loads = vb.server_requests(log, t, t + 3600)
    assert [(ms, st) for _t, ms, st in reqs] == [(1500, 200)]
    assert [k for _t, k in loads] == ["load start", "loaded"]
