"""Voice pipeline benchmark: how long from a line arriving to its voice being heard.

    .venv\\Scripts\\python.exe tools\\voice_bench.py              # all runs, then the report
    .venv\\Scripts\\python.exe tools\\voice_bench.py --runs warm   # just one kind of run
    .venv\\Scripts\\python.exe tools\\voice_bench.py --report DIR  # re-make a report

Needs VoiceStudio running. Your settings are copied to a temporary folder: nothing of
yours is changed. Three real characters that already have VoiceStudio voices read the
fixed script in tools/bench/script.json, as Ren'Py hook packets (with the next lines,
like a real game), silent (volume 0), one after another at a reading pace: the next
line comes `--pause` seconds after the last one finished.

Runs (each a new VN Reader process, profiled with VNR_PROFILE=1):
  cold    VoiceStudio's model unloaded first, no saved voice clips
  warm    the model loaded, no saved voice clips (every line made on the GPU)
  cached  the clips saved by the run before (no GPU work for those lines)
The report goes to docs/perf/<name>-<date>.md with the raw JSONL next to it."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BENCH_GAME = "VNR Bench"
SCRIPT = ROOT / "tools" / "bench" / "script.json"
LINE_TIMEOUT = 90.0


# ============================================================ setup (no Qt)
def _real_settings() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "VNReader" / "settings.json"


def pick_cast(cfg, game: str | None) -> tuple[str, dict[str, str]]:
    """(game, {"A": name, "B": name, "C": name, "N": narrator}) from characters whose
    voice is already saved in VoiceStudio (so no voice has to be made first)."""
    from app import voices
    from app.config import NARRATOR
    bank = cfg.settings.vs_voice_bank

    def ready(g, n):
        try:
            return bool(bank.get(voices.voice_key(cfg.design(g, n)), {}).get("id"))
        except Exception:
            return False

    games = [game] if game else sorted(
        cfg.settings.voices, key=lambda g: -len(cfg.settings.voices.get(g) or {}))
    for g in games:
        chars = cfg.settings.voices.get(g) or {}
        named = sorted((n for n, r in chars.items() if n != NARRATOR and isinstance(r, dict)
                        and not r.get("unmet") and not r.get("voice_override")
                        and ready(g, n)), key=lambda n: -int(chars[n].get("lines") or 0))
        if len(named) >= 3 and ready(g, NARRATOR):
            return g, {"A": named[0], "B": named[1], "C": named[2], "N": NARRATOR}
    raise SystemExit("No game has 3 characters plus the narrator with saved VoiceStudio "
                     "voices (play a game a little first, or pass --game).")


def prepare(appdata: Path, game: str | None, heard: str) -> dict:
    """Copy the user's settings into appdata and add the bench game (a copy of the
    chosen characters: same voices, no script files, so nothing else is prepared)."""
    from app.config import Config
    d = appdata / "VNReader"
    d.mkdir(parents=True, exist_ok=True)
    src = _real_settings()
    if not src.is_file():
        raise SystemExit(f"No settings at {src}")
    shutil.copy2(src, d / "settings.json")
    cfg = Config(d / "settings.json")
    g, cast = pick_cast(cfg, game)
    s = cfg.settings
    recs = s.voices.get(g) or {}
    s.voices[BENCH_GAME] = {n: dict(recs[n]) for n in cast.values() if n in recs}
    info = dict(s.games.get(g) or {})
    s.games[BENCH_GAME] = {"title": BENCH_GAME, "lines": 0,
                           "heard_policy": heard if heard != "game" else
                           info.get("heard_policy", "read"),
                           "removed_voices": info.get("removed_voices", []),
                           "voice_names": info.get("voice_names", {})}
    s.ocr_profile = BENCH_GAME
    # never touch another window, never pop anything up
    s.auto_advance = False
    s.target_window = None
    s.muted = True
    s.show_tray = False
    s.show_chat_head = False
    s.show_subtitles = False
    s.new_character_popup = False
    s.setup_done = True
    s.ach_notify = False
    cfg.save()
    # the same voices must be found for the bench game
    from app import voices
    for n in cast.values():
        if not s.vs_voice_bank.get(voices.voice_key(cfg.design(BENCH_GAME, n))):
            raise SystemExit(f"{n}'s voice isn't found for the bench copy: pass --game")
    return {"source_game": g, "cast": cast, "heard_policy": s.games[BENCH_GAME]["heard_policy"],
            "settings": {k: getattr(s, k, None) for k in (
                "vs_quality", "quick_start", "prepare_ahead", "shape_prosody", "speed",
                "vs_fallback", "audio_cache_mb", "disk_cache_mb", "vs_model")}}


def _vs(url: str, method: str, path: str, key: str = "", timeout: float = 30.0):
    import requests
    h = {"Authorization": f"Bearer {key}"} if key else {}
    return requests.request(method, url.rstrip("/") + path, headers=h, timeout=timeout)


def unload_model(url: str, key: str) -> str:
    try:
        r = _vs(url, "GET", "/model/loaded", key, 5)
        ids = [m["id"] for m in r.json().get("models", []) if m.get("unloadable")]
        for i in ids:
            _vs(url, "POST", f"/model/unload/{i}", key, 60)
        return ",".join(ids) or "(nothing loaded)"
    except Exception as e:
        return f"failed: {e}"


# ============================================================ the worker (one run)
def worker(args) -> int:
    os.environ["APPDATA"] = args.appdata
    os.environ.update(VNR_HOOK_PORT="0", VNR_NO_AUTOSTART="1", VNR_NO_SETUP_GUIDE="1",
                      VNR_PROFILE="1")
    from app import applog, profiling
    profiling.ON = True
    profiling.start(args.out)
    t_boot = time.monotonic()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from app.ui import theme
    theme.apply(app)
    from app.config import Config
    from app.sources.hook_source import HookSource
    from app.ui.main_window import MainWindow
    applog.to_file = True
    cfg = Config(Path(args.appdata) / "VNReader" / "settings.json")
    win = MainWindow(cfg)
    win.resize(1100, 720)
    win.setWindowOpacity(0.0)                     # (built and shown, but not in the way)
    win.show()
    profiling.event("boot", ms=(time.monotonic() - t_boot) * 1000)
    script = json.loads(Path(args.script).read_text("utf-8"))["lines"]
    cast = json.loads(args.cast)
    lines = [(cast[x["who"]], x["what"]) for x in script]
    hs = HookSource(lambda who, text, lid, extra: win._on_hook_line(who, text, lid, extra),
                    port=0)
    state = {"i": -1, "done": True, "t": 0.0, "said": set()}
    sid = int(time.time() * 1000)

    orig_say = win.queue.say

    def say(line):
        state["said"].add(state["i"])
        return orig_say(line)
    win.queue.say = say

    def packet(i):
        who, what = lines[i]
        nxt = [] if args.no_next else [
            {"who": "" if w == "(narrator)" else w, "what": t, "id": f"bench.rpy:{j}"}
            for j, (w, t) in enumerate(lines[i + 1:i + 6], i + 1)]
        return {"t": "say", "v": 11, "sid": sid, "seq": i + 1,
                "who": "" if who == "(narrator)" else who, "what": what,
                "id": f"bench.rpy:{i}", "how": "screen", "seen": False, "rollback": False,
                "ital": False, "cmd": 0, "next": nxt}

    def feed():
        if (args.unload_at is not None and state["i"] + 1 == args.unload_at
                and not state.get("broke")):
            # a reading break: VoiceStudio's model goes, then the reader comes back
            state["broke"] = True
            note = unload_model(cfg.settings.voicestudio_url, cfg.settings.voicestudio_api_key)
            profiling.event("bench_break", at=args.unload_at, secs=args.break_s, unloaded=note)
            QTimer.singleShot(int(args.break_s * 1000), feed)
            return
        state["i"] += 1
        i = state["i"]
        if i >= len(lines):
            QTimer.singleShot(1500, finish)
            return
        state["done"], state["t"] = False, time.monotonic()
        profiling.event("bench_line", i=i, who=lines[i][0], chars=len(lines[i][1]))
        hs.feed(json.dumps(packet(i)).encode("utf-8"))

    def line_done():
        if state["done"]:
            return
        state["done"] = True
        profiling.event("bench_done", i=state["i"])
        QTimer.singleShot(int(args.pause * 1000), feed)

    win.bridge.line_done.connect(line_done)

    def watchdog():
        i = state["i"]
        if state["done"] or i < 0 or i >= len(lines):
            return
        waited = time.monotonic() - state["t"]
        if i not in state["said"] and waited > 3.0:          # not read (a rule): move on
            profiling.event("bench_unsaid", i=i)
            line_done()
        elif waited > LINE_TIMEOUT:
            profiling.event("bench_timeout", i=i)
            line_done()
    dog = QTimer(interval=250, timeout=watchdog)
    dog.start()

    def finish():
        q = win.queue
        disk = q.disk
        profiling.event("bench_end", stats=dict(q.stats), dropped=q.dropped,
                        disk={"hits": getattr(disk, "hits", 0),
                              "misses": getattr(disk, "misses", 0)} if disk else None,
                        latency_history=list(getattr(__import__("app.latency").latency,
                                                     "history", [])))
        dog.stop()
        win.close()
        profiling.stop()
        app.quit()

    # start once the window has settled (VoiceStudio health known, game loaded)
    def begin():
        win.ocr._running = True              # "reading on", as tests/replay.py does
        if win.game != BENCH_GAME:
            win._use_game(BENCH_GAME)
        if not win.vs.available():
            profiling.event("bench_abort", why="VoiceStudio offline")
            finish()
            return
        feed()
    QTimer.singleShot(1500, begin)
    app.exec()
    return 0


# ============================================================ server log
_LOG_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) .*POST /v1/audio/speech: "
                     r"completed \(HTTP (\d+), (\d+) ms\)")
_LOAD_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) .*(Loading VoiceStudio "
                      r"model|model loaded successfully)")


def vs_log_path() -> Path | None:
    try:
        j = json.loads((Path(os.environ["APPDATA"]) / "VoiceStudio" /
                        "runtime-location.json").read_text("utf-8"))
        p = Path(j["root"]) / "data" / "omnivoice.log"
        return p if p.is_file() else None
    except Exception:
        return None


def server_requests(log: Path | None, t0: float, t1: float) -> tuple[list, list]:
    """([(wall end, ms, status)], [(wall, 'load start' | 'loaded')]) in [t0, t1]."""
    if log is None:
        return [], []
    out, loads = [], []
    for ln in log.read_text("utf-8", errors="replace").splitlines():
        m = _LOG_RE.match(ln)
        if m:
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp() \
                + int(m.group(2)) / 1000
            if t0 <= t <= t1:
                out.append((t, int(m.group(4)), int(m.group(3))))
            continue
        m = _LOAD_RE.match(ln)
        if m:
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp() \
                + int(m.group(2)) / 1000
            if t0 <= t <= t1:
                loads.append((t, "loaded" if "success" in m.group(3) else "load start"))
    return out, loads


def match_server(reqs: list[dict], server: list) -> None:
    """Give each client /v1/audio/speech request the server's own time ("server_ms"):
    the server line that ended closest to when the answer came back (within 0.5 s)."""
    free = list(server)
    for r in sorted(reqs, key=lambda r: r["end_wall"]):
        best = None
        for k, (t, ms, _st) in enumerate(free):
            d = abs(t - r["end_wall"])
            if d <= 0.5 and (best is None or d < best[0]):
                best = (d, k)
        if best is not None:
            r["server_ms"] = free.pop(best[1])[1]


# ============================================================ analysis
def pct(vals, p):
    """The app's own percentile (app/diagnostics.pct); None when there's nothing."""
    from app.diagnostics import pct as _pct
    v = [x for x in vals if x is not None]
    return _pct(v, p) if v else None


def med(vals):
    v = [x for x in vals if x is not None]
    return statistics.median(v) if v else None


def analyse(path: Path) -> dict:
    """One run's JSONL -> per-line stages and run totals."""
    evs = [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]
    start = next((e for e in evs if e["ev"] == "start"), None)
    base_wall = start["wall"] - start["t"] if start else 0.0     # monotonic -> wall
    by_trace: dict = {}
    lines: list[dict] = []
    cur = None
    for e in evs:
        k = e["ev"]
        if k == "bench_line":
            cur = {"i": e["i"], "who": e["who"], "chars": e["chars"], "t_feed": e["t"],
                   "uid": None, "trace": None, "chunks": {}}
            lines.append(cur)
        elif cur is None:
            continue
        elif k == "line_in" and cur["trace"] is None:
            cur["trace"], cur["t_in"] = e.get("trace"), e["t"]
            by_trace[e.get("trace")] = cur
        elif k == "speak" and cur["uid"] is None:
            cur["uid"], cur["t_speak"], cur["speed_mult"] = e["uid"], e["t"], e.get("speed_mult")
        elif k == "ui_done" and "t_ui" not in cur:
            cur["t_ui"] = e["t"]
        elif k == "bench_done":
            cur["t_done"] = e["t"]
        elif k in ("bench_unsaid", "bench_timeout"):
            cur[k[6:]] = True
    by_uid = {ln["uid"]: ln for ln in lines if ln["uid"] is not None}
    reqs, health, res, end, boot, warms = [], [], [], {}, None, []
    for e in evs:
        k, ln = e["ev"], by_uid.get(e.get("uid"))
        if k == "q_take" and ln is not None:
            ln.setdefault("t_take", e["t"])
        elif k == "prep" and ln is not None:
            ln.setdefault("t_prep", e["t"])
            ln["n_chunks"] = e.get("chunks")
        elif k == "chunk_req" and ln is not None:
            ln["chunks"].setdefault(e["c"], {})["t_req"] = e["t"]
        elif k == "chunk_got" and ln is not None:
            c = ln["chunks"].setdefault(e["c"], {})
            c["t_got"], c["how"] = e["t"], e.get("how")
        elif k == "post" and ln is not None:
            ln["chunks"].setdefault(e["c"], {})["post_ms"] = e["ms"]
        elif k == "play_start" and ln is not None:
            ln.setdefault("t_play", e["t"])
        elif k == "play_end" and ln is not None:
            ln["t_end"] = e["t"]
        elif k == "req" and e.get("path") == "/v1/audio/speech":
            reqs.append({"t": e["t"], "tier": e.get("tier"), "chars": e.get("chars"),
                         "waited": e.get("waited"), "took": e.get("took"),
                         "status": e.get("status"), "kb": e.get("kb"), "steps": e.get("steps"),
                         "end_wall": base_wall + e["t"]})
        elif k == "req_dropped":
            reqs.append({"t": e["t"], "tier": e.get("tier"), "dropped": True,
                         "end_wall": base_wall + e["t"]})
        elif k == "health":
            health.append(e)
        elif k == "warm":
            warms.append(e)
        elif k == "res":
            res.append(e)
        elif k == "bench_end":
            end = e
        elif k == "boot":
            boot = e.get("ms")
    # the line's own first request: a line-tier request that ended inside chunk 0's wait
    for ln in lines:
        c0 = ln["chunks"].get(0, {})
        ln["how"] = c0.get("how")
        if "t_req" in c0 and "t_got" in c0:
            own = [r for r in reqs if not r.get("dropped") and r["tier"] == "line"
                   and c0["t_req"] <= r["t"] <= c0["t_got"] + 0.01]
            if own:
                ln["req"] = own[-1]
    return {"lines": lines, "reqs": reqs, "health": health, "res": res, "end": end,
            "warms": warms,
            "boot_ms": boot, "t0_wall": base_wall + (evs[0]["t"] if evs else 0),
            "t1_wall": base_wall + (evs[-1]["t"] if evs else 0)}


def stages(ln: dict) -> dict:
    """Milliseconds per stage for one line (None when it didn't happen)."""
    def d(a, b):
        return (ln[b] - ln[a]) * 1000 if a in ln and b in ln else None
    c0 = ln["chunks"].get(0, {})
    out = {
        "detect→ui": d("t_in", "t_speak"),               # hook packet -> queue.say
        "handoff": d("t_speak", "t_take"),               # UI thread -> speech thread
        "prep": d("t_take", "t_prep"),                   # clean/shape/split + voice lookup
        "voice": ((c0["t_got"] - c0["t_req"]) * 1000
                  if "t_req" in c0 and "t_got" in c0 else None),
        "post": c0.get("post_ms"),
        "to_audio": None,
        "total": d("t_in", "t_play"),
        "ui_after": d("t_speak", "t_ui"),                # UI work before the prefetch starts
    }
    if "t_got" in c0 and "t_play" in ln:
        out["to_audio"] = (ln["t_play"] - c0["t_got"]) * 1000 - (out["post"] or 0)
    r = ln.get("req")
    if r:
        out["queue_wait"] = r["waited"] * 1000
        out["http"] = r["took"] * 1000
        if r.get("server_ms") is not None:
            out["server"] = r["server_ms"]
            out["transfer"] = out["http"] - r["server_ms"]
    return out


STAGES = ["detect→ui", "handoff", "prep", "voice", "queue_wait", "http", "server", "transfer",
          "post", "to_audio", "total", "ui_after"]


def summarise(run: dict) -> dict:
    ls = [ln for ln in run["lines"] if "t_play" in ln]
    st = [stages(ln) for ln in ls]
    first, warm = st[:1], st[1:]

    def agg(rows):
        return {k: (med([r.get(k) for r in rows]), pct([r.get(k) for r in rows], 95))
                for k in STAGES}
    made = [r for r in run["reqs"] if not r.get("dropped") and r.get("status") == 200]
    per_char = [r["took"] * 1000 / r["chars"] for r in made if r.get("chars")]
    srv = [r["server_ms"] for r in made if r.get("server_ms") is not None]
    ready = sum(1 for ln in ls[1:] if ln.get("how") == "ready")
    waited = sum(1 for ln in ls[1:] if ln.get("how") == "waited for prefetch")
    gaps = []
    for a, b in zip(run["lines"], run["lines"][1:]):
        if "t_end" in a and "t_play" in b:
            gaps.append((b["t_play"] - a["t_end"]) * 1000)
    res = run["res"]

    def rs(key, sub=None):
        vals = [(e.get(sub) or {}).get(key) if sub else e.get(key) for e in res]
        vals = [v for v in vals if isinstance(v, (int, float))]
        return (med(vals), pct(vals, 95), max(vals) if vals else None)
    end = run.get("end") or {}
    return {
        "n_lines": len(run["lines"]), "n_played": len(ls),
        "unsaid": sum(1 for ln in run["lines"] if ln.get("unsaid")),
        "timeouts": sum(1 for ln in run["lines"] if ln.get("timeout")),
        "first": agg(first), "warm": agg(warm),
        "ready_pct": 100 * ready / max(1, len(ls) - 1),
        "waited_pct": 100 * waited / max(1, len(ls) - 1),
        "made_now_pct": 100 * sum(1 for ln in ls[1:] if ln.get("how") == "made now")
        / max(1, len(ls) - 1),
        "gap_ms": (med(gaps), pct(gaps, 95)),
        "requests": {t: sum(1 for r in made if r["tier"] == t) for t in ("line", "bg", "idle")},
        "dropped": sum(1 for r in run["reqs"] if r.get("dropped")),
        "req_ms": (med([r["took"] * 1000 for r in made]), pct([r["took"] * 1000 for r in made], 95)),
        "server_ms": (med(srv), pct(srv, 95)), "matched": len(srv),
        "ms_per_char": (med(per_char), pct(per_char, 95)),
        "health": (len(run["health"]), med([h["ms"] for h in run["health"]]),
                   max([h["ms"] for h in run["health"]], default=None)),
        "stats": end.get("stats") or {}, "disk": end.get("disk"),
        "res": {"app_cpu": rs("cpu_pct"), "app_ram": rs("ram_mb"), "gpu_util": rs("gpu_util"),
                "vram": rs("vram_mb"), "sys_cpu": rs("cpu", "vs"), "sys_ram": rs("ram", "vs")},
        "boot_ms": run.get("boot_ms"), "loads": run.get("loads", []),
        "hows": [ln.get("how") for ln in run["lines"]],
    }


def _f(v, unit=""):
    if v is None:
        return "–"
    return f"{v:,.0f}{unit}" if abs(v) >= 10 else f"{v:.1f}{unit}"


def report(runs: list[tuple[str, dict, dict]], meta: dict) -> str:
    out = [f"# Voice pipeline baseline — {meta['date']}", "",
           f"- Machine: {meta.get('gpu', '?')}; VoiceStudio {meta.get('vs_version', '?')} "
           f"({meta.get('vs_device', '?')})",
           f"- Script: {meta['script']} ({meta['n_lines']} lines), pause after each line "
           f"{meta['pause']} s, heard-before policy `{meta['heard_policy']}`"
           + (", **no next lines sent** (nothing made ahead)" if meta.get("no_next") else ""),
           f"- Voices: {', '.join(f'{k}={v}' for k, v in meta['cast'].items())} "
           f"(from {meta['source_game']})",
           f"- Settings: `{json.dumps(meta['settings'])}`",
           "- Times are ms. median / p95. 'first' = the run's first line (app cold); "
           "'warm' = lines 2–30.", ""]
    hdr = "| stage | " + " | ".join(f"{n} first | {n} warm" for n, _r, _s in runs) + " |"
    out += ["## Stages per line", "", hdr,
            "|---|" + "---|---|" * len(runs)]
    names = {"detect→ui": "hook packet → queue.say (UI thread)",
             "handoff": "queue.say → speech thread takes it",
             "prep": "clean, shape, split, voice lookup",
             "voice": "first request's audio ready (any source)",
             "queue_wait": "…waiting for the request slot",
             "http": "…HTTP round trip", "server": "…VoiceStudio's own time",
             "transfer": "…HTTP minus server", "post": "decode, effects, split, enqueue",
             "to_audio": "enqueued → first frame played", "total": "**hook packet → audio**",
             "ui_after": "queue.say → UI work done (prefetch starts)"}
    for k in STAGES:
        cells = []
        for _n, _r, s in runs:
            for part in ("first", "warm"):
                m, p = s[part][k]
                cells.append(f"{_f(m)} / {_f(p)}" if part == "warm" else _f(m))
        out.append(f"| {names[k]} | " + " | ".join(cells) + " |")
    out += ["", "## Per run", "",
            "| | " + " | ".join(n for n, _r, _s in runs) + " |",
            "|---|" + "---|" * len(runs)]

    def row(label, fn):
        out.append(f"| {label} | " + " | ".join(fn(s) for _n, _r, s in runs) + " |")
    row("lines played / unsaid / timeouts",
        lambda s: f"{s['n_played']} / {s['unsaid']} / {s['timeouts']}")
    row("lines 2–30 ready before needed (cache)", lambda s: f"{s['ready_pct']:.0f}%")
    row("…joined a prefetch still running", lambda s: f"{s['waited_pct']:.0f}%")
    row("…made when needed", lambda s: f"{s['made_now_pct']:.0f}%")
    row("silence between lines beyond the pause (median / p95)",
        lambda s: f"{_f(s['gap_ms'][0] and s['gap_ms'][0] - meta['pause'] * 1000)} / "
                  f"{_f(s['gap_ms'][1] and s['gap_ms'][1] - meta['pause'] * 1000)}")
    row("requests: line / next-line / quiet-time", lambda s: "{line} / {bg} / {idle}"
        .format(**s["requests"]))
    row("requests dropped before sending", lambda s: str(s["dropped"]))
    row("request round trip (median / p95)", lambda s: f"{_f(s['req_ms'][0])} / {_f(s['req_ms'][1])}")
    row("VoiceStudio time (median / p95, matched)",
        lambda s: f"{_f(s['server_ms'][0])} / {_f(s['server_ms'][1])} ({s['matched']})")
    row("ms per character", lambda s: f"{_f(s['ms_per_char'][0])} / {_f(s['ms_per_char'][1])}")
    row("health checks (count, median, max ms)",
        lambda s: f"{s['health'][0]}, {_f(s['health'][1])}, {_f(s['health'][2])}")
    row("queue stats", lambda s: ", ".join(f"{k} {v}" for k, v in sorted(s["stats"].items())))
    row("saved-clip hits / misses",
        lambda s: f"{(s['disk'] or {}).get('hits', '–')} / {(s['disk'] or {}).get('misses', '–')}")
    row("model loads seen in VoiceStudio's log", lambda s: str(len(s["loads"]) // 2 or
                                                            len(s["loads"])))
    row("VN Reader start (window built)", lambda s: _f(s["boot_ms"]))
    for k, label in (("app_cpu", "VN Reader CPU %"), ("app_ram", "VN Reader RAM MB"),
                     ("gpu_util", "GPU util %"), ("vram", "VRAM used MB"),
                     ("sys_cpu", "system CPU % (VoiceStudio /sysinfo)"),
                     ("sys_ram", "system RAM GB (VoiceStudio /sysinfo)")):
        row(f"{label} (median / p95 / max)",
            lambda s, k=k: " / ".join(_f(v) for v in s["res"][k]))
    if meta.get("unload_at") is not None:
        k = meta["unload_at"]
        out += ["", f"## The line after the break (line {k + 1}: model unloaded, "
                    f"then {meta.get('break_s')} s away)", "",
                "| run | game line → voice | first request's audio | model re-warmed in the break |",
                "|---|---|---|---|"]
        for n, r, _s in runs:
            ln = next((x for x in r["lines"] if x["i"] == k), None)
            st = stages(ln) if ln else {}
            w = r.get("warms") or []
            out.append(f"| {n} | {_f(st.get('total'))} | {_f(st.get('voice'))} | "
                       + (", ".join(f"{e.get('took', 0):.1f} s" for e in w) or "no") + " |")
    out += ["", "## How each line got its voice", ""]
    for n, _r, s in runs:
        out.append(f"- **{n}**: " + " ".join({"ready": "R", "waited for prefetch": "W",
                                              "made now": "M"}.get(h or "", "·")
                                             for h in s["hows"]))
    out += ["", "R = ready (cache) · W = joined a prefetch still being made · "
                "M = made when needed · · = not spoken", ""]
    return "\n".join(out)


# ============================================================ orchestration
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", default="cold,warm,cached,warm,cached")
    ap.add_argument("--game", default=None)
    ap.add_argument("--pause", type=float, default=1.0)
    ap.add_argument("--heard", default="read", choices=["read", "fast", "skip", "game"])
    ap.add_argument("--script", default=str(SCRIPT))
    ap.add_argument("--name", default="baseline")
    ap.add_argument("--outdir", default=str(ROOT / "docs" / "perf"))
    ap.add_argument("--report", default=None, help="re-make the report from a folder")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--appdata", help=argparse.SUPPRESS)
    ap.add_argument("--cast", help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    ap.add_argument("--no-next", action="store_true",
                    help="send no next lines (like OCR: nothing can be made ahead)")
    ap.add_argument("--unload-at", type=int, default=None,
                    help="before this line: unload VoiceStudio's model, then a break")
    ap.add_argument("--break-s", type=float, default=45.0, help="the break's length (s)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.worker:
        return worker(args)
    if args.report:
        return remake(Path(args.report))

    from app.config import Config
    real = Config(_real_settings()) if _real_settings().is_file() else None
    url = real.settings.voicestudio_url if real else "http://127.0.0.1:3900"
    key = real.settings.voicestudio_api_key if real else ""
    try:
        health = _vs(url, "GET", "/health", key, 3).json()
    except Exception as e:
        print(f"VoiceStudio isn't answering at {url}: {e}")
        return 2
    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = Path(args.outdir) / f"{args.name}-{stamp}"
    outdir.mkdir(parents=True, exist_ok=True)
    appdata = Path(tempfile.mkdtemp(prefix="vnr-bench-"))
    meta = prepare(appdata, args.game, args.heard)
    from app.diagnostics import gpu_info
    g = gpu_info()
    script = json.loads(Path(args.script).read_text("utf-8"))
    meta.update(date=time.strftime("%Y-%m-%d %H:%M"), pause=args.pause,
                no_next=args.no_next, unload_at=args.unload_at, break_s=args.break_s,
                script=Path(args.script).name, n_lines=len(script["lines"]),
                vs_version=health.get("version"), vs_device=health.get("device"),
                gpu=g[0]["name"] if g else "?", runs=[])
    cache = appdata / "VNReader" / "audiocache"
    log = vs_log_path()
    for n, kind in enumerate(args.runs.split(","), 1):
        kind = kind.strip()
        if kind in ("cold", "warm") and cache.exists():
            shutil.rmtree(cache, ignore_errors=True)       # every clip made again
        note = unload_model(url, key) if kind == "cold" else ""
        out = outdir / f"run{n}-{kind}.jsonl"
        print(f"run {n}: {kind}{f' (unloaded {note})' if note else ''} …", flush=True)
        t0 = time.time()
        env = dict(os.environ, APPDATA=str(appdata), VNR_PROFILE="1")
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker",
                        "--appdata", str(appdata), "--cast", json.dumps(meta["cast"]),
                        "--script", args.script, "--pause", str(args.pause),
                        "--out", str(out)]
                       + (["--no-next"] if args.no_next else [])
                       + (["--unload-at", str(args.unload_at), "--break-s", str(args.break_s)]
                          if args.unload_at is not None else []),
                       env=env, cwd=str(ROOT), timeout=1800)
        t1 = time.time()
        server, loads = server_requests(log, t0 - 1, t1 + 1)
        (outdir / f"run{n}-{kind}.server.json").write_text(
            json.dumps({"requests": server, "loads": loads}), "utf-8")
        meta["runs"].append({"n": n, "kind": kind, "file": out.name, "unloaded": note,
                             "t0": t0, "t1": t1})
        time.sleep(2)
    (outdir / "meta.json").write_text(json.dumps(meta, indent=1), "utf-8")
    shutil.rmtree(appdata, ignore_errors=True)
    return remake(outdir)


def remake(outdir: Path) -> int:
    meta = json.loads((outdir / "meta.json").read_text("utf-8"))
    runs = []
    for r in meta["runs"]:
        run = analyse(outdir / r["file"])
        sj = outdir / r["file"].replace(".jsonl", ".server.json")
        srv = json.loads(sj.read_text("utf-8")) if sj.exists() else {"requests": [],
                                                                      "loads": []}
        match_server([x for x in run["reqs"] if not x.get("dropped")], srv["requests"])
        run["loads"] = srv["loads"]
        runs.append((f"{r['n']}·{r['kind']}", run, summarise(run)))
    md = report(runs, meta)
    p = outdir / "report.md"
    p.write_text(md, "utf-8")
    print(md)
    print(f"\nReport: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
