"""Detailed timing of the voice pipeline, for benchmarks (tools/voice_bench.py).

Off unless VNR_PROFILE=1 (or VN_PROFILE=1) is set when VN Reader starts. Every call
site is written `if profiling.ON: profiling.event(...)`, so with it off a line costs
one module attribute check per site: nothing is built, locked or written.

With it on, each event is a JSON object {"t": monotonic seconds, "ev": kind, ...}
appended (by a background thread) to %APPDATA%/VNReader/profile/profile-<stamp>.jsonl,
plus a resource sample once a second ("ev": "res"): this process's CPU and memory,
the GPU, and VoiceStudio's own numbers from its /sysinfo."""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from pathlib import Path

ON = (os.environ.get("VNR_PROFILE") or os.environ.get("VN_PROFILE") or "") in ("1", "true",
                                                                            "yes", "on")

_q: "queue.SimpleQueue[dict | None]" = queue.SimpleQueue()
_writer: threading.Thread | None = None
_sampler: threading.Thread | None = None
_stop = threading.Event()
path: Path | None = None
vs_url = "http://127.0.0.1:3900"         # set by the main window (Settings URL)


def _dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "VNReader" / "profile"


def event(ev: str, **fields) -> None:
    """Record one event (call only under `if profiling.ON:`)."""
    fields["t"] = time.monotonic()
    fields["ev"] = ev
    fields.setdefault("th", threading.current_thread().name)
    _q.put(fields)
    if _writer is None:
        start()


def start(out: str | Path | None = None) -> Path:
    """Open the output file and start the writer and the resource sampler."""
    global _writer, _sampler, path
    if _writer is not None and path is not None:
        return path
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    path = Path(out) if out else d / f"profile-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    _stop.clear()
    _writer = threading.Thread(target=_write_loop, args=(path,), name="profile-write",
                               daemon=True)
    _writer.start()
    _q.put({"t": time.monotonic(), "ev": "start", "wall": time.time(), "pid": os.getpid()})
    _sampler = threading.Thread(target=_sample_loop, name="profile-sample", daemon=True)
    _sampler.start()
    return path


def stop(timeout: float = 3.0) -> None:
    """Flush and stop (the benchmark calls this before reading the file)."""
    global _writer, _sampler
    if _writer is None:
        return
    _stop.set()
    _q.put(None)
    _writer.join(timeout)
    if _sampler is not None:
        _sampler.join(timeout)
    _writer = _sampler = None


def _write_loop(p: Path) -> None:
    with open(p, "a", encoding="utf-8") as f:
        while True:
            item = _q.get()
            if item is None:
                f.flush()
                return
            try:
                f.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
            except (TypeError, ValueError):
                continue
            if _q.empty():
                f.flush()


# ---- resources, once a second
def _cpu_seconds() -> float | None:
    """This process's CPU time (user + kernel), via GetProcessTimes."""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k.GetProcessTimes.restype = wintypes.BOOL
        ft = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(k.GetCurrentProcess(), *[ctypes.byref(x) for x in ft]):
            return None
        tot = 0
        for x in ft[2:]:
            tot += (x.dwHighDateTime << 32) | x.dwLowDateTime
        return tot / 1e7
    except Exception:
        return None


def _sample_loop() -> None:
    from . import diagnostics
    try:
        import requests
        sess = requests.Session()
    except Exception:
        sess = None
    last_cpu, last_t = _cpu_seconds(), time.monotonic()
    ncpu = os.cpu_count() or 1
    while not _stop.wait(1.0):
        now = time.monotonic()
        cpu = _cpu_seconds()
        rec = {"t": now, "ev": "res"}
        if cpu is not None and last_cpu is not None and now > last_t:
            rec["cpu_pct"] = round(100 * (cpu - last_cpu) / (now - last_t) / ncpu, 1)
        last_cpu, last_t = cpu, now
        mem = diagnostics.process_memory_mb() or {}
        rec["ram_mb"] = mem.get("working_set")
        gpus = diagnostics.gpu_info(timeout=2.0)
        if gpus:
            rec["gpu_util"] = gpus[0].get("util")
            rec["vram_mb"] = gpus[0].get("used_mb")
        if sess is not None:
            try:
                r = sess.get(vs_url.rstrip("/") + "/sysinfo", timeout=1.5)
                if r.ok:
                    j = r.json()
                    rec["vs"] = {k: j.get(k) for k in ("cpu", "ram", "gpu_utilization",
                                                       "vram", "total_vram") if k in j}
            except Exception:
                pass
        _q.put(rec)
