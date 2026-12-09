"""A troubleshooting report (Settings > Data & performance > Save a report) and the
numbers behind it: process memory, GPU memory, voice delays and UI stalls from the
app's own logs.

Private things never go in the report: no dialogue (quoted text is removed), no
character or game names, no API key, and paths are cut to their last part.
Everything here may be slow (nvidia-smi, reading logs): call it off the UI thread.
"""
from __future__ import annotations

import ctypes
import os
import platform
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

# ------------------------------------------------------------------ resources


def process_memory_mb() -> dict:
    """{'working_set': MB in RAM now, 'private': MB committed} for this process."""
    if sys.platform != "win32":
        return {}

    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t)]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    try:
        k32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        ok = psapi.GetProcessMemoryInfo(ctypes.c_void_p(k32.GetCurrentProcess()),
                                        ctypes.byref(pmc), pmc.cb)
    except (AttributeError, OSError):
        return {}
    if not ok:
        return {}
    return {"working_set": pmc.WorkingSetSize / 2**20, "private": pmc.PrivateUsage / 2**20,
            "peak": pmc.PeakWorkingSetSize / 2**20}


def gpu_info(timeout: float = 3.0) -> list[dict]:
    """NVIDIA GPUs: [{'name', 'used_mb', 'total_mb', 'util'}], [] when unknown. Uses
    nvidia-smi if it's installed (it comes with the driver)."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True,
            timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for row in out.strip().splitlines():
        parts = [p.strip() for p in row.split(",")]
        if len(parts) == 4:
            try:
                gpus.append({"name": parts[0], "used_mb": int(float(parts[1])),
                             "total_mb": int(float(parts[2])), "util": int(float(parts[3]))})
            except ValueError:
                pass
    return gpus


# ------------------------------------------------------------------ log statistics
LAT_RE = re.compile(r"^(\d\d:\d\d:\d\d)\s+([\d.]+)s\s+(.*)$")
VOICE_RE = re.compile(r"voice [\d.]+ \(([^)]*)\)")
STALL_RE = re.compile(r"^(\d\d:\d\d:\d\d)\.\d+\s+Performance\s+WARN\s+UI stall (\d+)ms")
QA_RETRY_RE = re.compile(r"trying again \(([a-z ]+)")
QA_FAIL_RE = re.compile(r"Couldn't make a stable voice for ([^:]+)")


def read_log_lines(folder: Path, name: str) -> list[str]:
    """A log and its rolled-over .old copy, oldest first."""
    out: list[str] = []
    stem, ext = os.path.splitext(name)
    for f in (Path(folder) / f"{stem}.old{ext}", Path(folder) / name):
        try:
            out += f.read_text("utf-8", errors="replace").splitlines()
        except OSError:
            pass
    return out


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, max(0, round(p / 100 * (len(v) - 1))))]


STAGE_RE = re.compile(r"([A-Za-z][\w-]*) (\d+\.\d\d)(?: \(([^)]*)\))?")
ID_RE = re.compile(r"^#(\d+)\s+")


def stages_of(rest: str) -> list[tuple[str, float, str]]:
    """[(stage, seconds since the text appeared, note)] from a latency.log line's body.
    The dialogue text at its end is cut off first (it is never read)."""
    body = ID_RE.sub("", rest)
    for q in ("  '", '  "'):
        body = body.split(q, 1)[0]
    return [(m.group(1), float(m.group(2)), m.group(3) or "") for m in STAGE_RE.finditer(body)]


def stage_steps(stages: list[tuple[str, float, str]]) -> list[tuple[str, float]]:
    """How long each step took: the time from the previous stage to this one."""
    out, prev = [], 0.0
    for name, t, _note in stages:
        out.append((name, max(0.0, t - prev)))
        prev = t
    return out


def latency_stats(lines: list[str], since: str = "") -> dict:
    """How each spoken line got its voice (ready / waited for prefetch / made now) and
    the delay percentiles, per text path (hook / ocr / other)."""
    rows = []
    steps: dict[str, list[float]] = {}
    slow: list[tuple[float, str]] = []
    for ln in lines:
        m = LAT_RE.match(ln)
        if not m or (since and m.group(1) < since):
            continue
        rest = m.group(3)
        st = stages_of(rest)
        for name, secs in stage_steps(st):
            steps.setdefault(name, []).append(secs)
        idm = ID_RE.match(rest)
        slow.append((float(m.group(2)), (f"#{idm.group(1)} " if idm else "") + " | ".join(
            f"{n} {secs:.2f}" for n, secs in stage_steps(st))))
        path = "hook" if " hook " in f" {rest}" else ("ocr" if "ocr " in rest else "other")
        vm = VOICE_RE.search(rest)
        rows.append((path, vm.group(1) if vm else "?", float(m.group(2))))
    out: dict = {"lines": len(rows), "by_path": {},
                 "stages": {n: {"n": len(v), "p50": pct(v, 50), "p90": pct(v, 90)}
                            for n, v in steps.items()},
                 "slowest": [(t, d) for t, d in sorted(slow, reverse=True)[:5]]}
    for path in ("hook", "ocr", "other"):
        sub = [r for r in rows if r[0] == path]
        if not sub:
            continue
        kinds = Counter(r[1] for r in sub)
        secs = [r[2] for r in sub]
        out["by_path"][path] = {
            "lines": len(sub),
            "kinds": {k: (n, n / len(sub)) for k, n in kinds.most_common()},
            "p50": pct(secs, 50), "p90": pct(secs, 90), "p99": pct(secs, 99),
            "over_1s": sum(s >= 1.0 for s in secs) / len(sub),
        }
    return out


def app_log_stats(lines: list[str], since: str = "") -> dict:
    """UI stalls and reference-voice QA retries/failures from vnreader.log."""
    stalls: list[int] = []
    retries: Counter = Counter()
    fails = 0
    for ln in lines:
        if since and ln[:8] < since:
            continue
        m = STALL_RE.match(ln)
        if m:
            stalls.append(int(m.group(2)))
            continue
        m = QA_RETRY_RE.search(ln)
        if m:
            retries[m.group(1).strip()] += 1
        if QA_FAIL_RE.search(ln):
            fails += 1
    return {"stalls": len(stalls), "stall_p50": pct(stalls, 50), "stall_p90": pct(stalls, 90),
            "stall_max": max(stalls, default=0),
            "stalls_over_1s": sum(s >= 1000 for s in stalls),
            "qa_retries": dict(retries), "qa_failed_voices": fails}


def stats_text(lat: dict, app: dict) -> str:
    out = [f"Spoken lines timed: {lat['lines']}"]
    for path, d in lat["by_path"].items():
        out.append(f"[{path}] {d['lines']} lines   delay p50 {d['p50']:.2f}s  p90 {d['p90']:.2f}s"
                   f"  p99 {d['p99']:.2f}s   >=1s: {d['over_1s']:.0%}")
        for k, (n, share) in d["kinds"].items():
            out.append(f"    {k:<22} {n:>6}  {share:6.1%}")
    if lat.get("stages"):
        out.append("Where the time goes (each step, p50 / p90):")
        for name, d in lat["stages"].items():
            out.append(f"    {name:<10} {d['p50']:.2f}s / {d['p90']:.2f}s   ({d['n']} lines)")
    if lat.get("slowest"):
        out.append("Slowest lines (step by step; the text is never included):")
        for total, steps_ in lat["slowest"]:
            out.append(f"    {total:.2f}s  {steps_}")
    out.append(f"UI stalls: {app['stalls']}  p50 {app['stall_p50']}ms  p90 {app['stall_p90']}ms"
               f"  max {app['stall_max']}ms  >=1s: {app['stalls_over_1s']}")
    out.append(f"Voice QA retries: {app['qa_retries'] or 'none'}")
    out.append(f"Voices that failed QA: {app['qa_failed_voices']}")
    return "\n".join(out)


# ------------------------------------------------------------------ privacy
# A quote opens after a non-letter and closes before one, so "couldn't ... isn't"
# isn't mistaken for a quotation.
_QUOTED = re.compile(r"""(?<!\w)(['"“‘])(?=\S)(.{1,400}?)(?<=\S)(['"”’])(?!\w)""")
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s'\"|<>]*")


def redact(text: str, names: set[str] = frozenset(), secrets: set[str] = frozenset()) -> str:
    """Remove what's private from a log line: quoted text (dialogue), the given names
    (characters, games), secrets (API key) and folders (only the last part stays)."""
    for s in secrets:
        if s:
            text = text.replace(s, "<secret>")
    text = _QUOTED.sub("'…'", text)
    text = _PATH.sub(lambda m: "…\\" + re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1],
                     text)
    for n in sorted((n for n in names if n and len(n) >= 2), key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", "<name>", text)
    return text


# ------------------------------------------------------------------ report
def _build() -> str:
    if getattr(sys, "frozen", False):
        try:
            made = time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(sys.executable)))
        except OSError:
            made = "?"
        return f"packaged exe, built {made}"
    return "running from source"


def report(ctx: dict, log_folder: Path | None = None, names: set[str] = frozenset(),
           secrets: set[str] = frozenset()) -> str:
    """The whole report as text. ctx is a snapshot the UI thread made (plain values
    only): see MainWindow._report_context."""
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion
    lines = ["VN Reader troubleshooting report",
             f"Made: {time.strftime('%Y-%m-%d %H:%M:%S')}",
             "No dialogue, character or game names, folders or keys are included.", "",
             "== Versions ==",
             f"VN Reader: {_build()}",
             f"Python {platform.python_version()}  ·  PySide6 {pyside_version}  ·  "
             f"Qt {qVersion()}",
             f"Windows {platform.version()}  ·  {platform.machine()}", ""]
    lines += ["== Settings that matter ==", *[f"{k}: {v}" for k, v in ctx.get("settings",
                                                                              {}).items()], ""]
    lines += ["== VoiceStudio ==", *[f"{k}: {v}" for k, v in ctx.get("voicestudio",
                                                                     {}).items()], ""]
    mem = process_memory_mb()
    lines.append("== Resources ==")
    if mem:
        lines.append(f"VN Reader memory: {mem['working_set']:.0f} MB in use (peak "
                     f"{mem['peak']:.0f} MB, {mem['private']:.0f} MB committed)")
    gpus = gpu_info()
    for g in gpus:
        lines.append(f"GPU {g['name']}: {g['used_mb']:,} / {g['total_mb']:,} MB used, "
                     f"{g['util']} % busy")
    if not gpus:
        lines.append("GPU: unknown (nvidia-smi not found)")
    threads = Counter(t.name.split("-")[0] if t.name.startswith("Thread-") else t.name
                      for t in threading.enumerate())
    lines.append("Threads: " + ", ".join(f"{n}×{c}" if c > 1 else n
                                         for n, c in sorted(threads.items())))
    lines.append("")
    lines += ["== This run ==", *[f"{k}: {v}" for k, v in ctx.get("run", {}).items()], ""]
    if log_folder is not None:
        lat = latency_stats(read_log_lines(log_folder, "latency.log"))
        app = app_log_stats(read_log_lines(log_folder, "vnreader.log"))
        lines += ["== Voice delays and stalls (all logged sessions) ==", stats_text(lat, app),
                  ""]
    stalls = ctx.get("stalls") or []
    if stalls:
        lines.append("== Recent UI stalls ==")
        for t, ms, where in stalls[-15:]:
            lines.append(f"{time.strftime('%H:%M:%S', time.localtime(t))}  {ms} ms"
                         + (f"  in {where}" if where else ""))
        lines.append("")
    problems = ctx.get("problems") or []
    lines.append("== Recent warnings and errors ==")
    lines += problems[-40:] or ["none"]
    text = "\n".join(lines) + "\n"
    return redact(text, names, secrets)
