"""Turn VN Reader's own logs into numbers we can compare before and after a change.

Reads %APPDATA%\\VNReader\\latency.log (+ .old) and vnreader.log (+ .old), or the files
given on the command line, and prints:
  - how each spoken line got its voice: ready (made ahead), waited for a prefetch, made now
    (split by text path: game hook vs OCR)
  - voice delay percentiles
  - UI stalls
  - reference-voice QA retries and voices that failed

Usage:
  python tools/log_stats.py                    # the user's logs
  python tools/log_stats.py --since 14:00      # only entries at or after 14:00 (today's clock)
  python tools/log_stats.py --dir PATH         # another log folder
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path

LAT_RE = re.compile(r"^(\d\d:\d\d:\d\d)\s+([\d.]+)s\s+(.*)$")
VOICE_RE = re.compile(r"voice [\d.]+ \(([^)]*)\)")
STALL_RE = re.compile(r"^(\d\d:\d\d:\d\d)\.\d+\s+Performance\s+WARN\s+UI stall (\d+)ms")
QA_RETRY_RE = re.compile(r"trying again \(([a-z ]+)")
QA_FAIL_RE = re.compile(r"Couldn't make a stable voice for ([^:]+)")


def log_dir() -> Path:
    return Path(os.environ.get("APPDATA", ".")) / "VNReader"


def read_lines(folder: Path, name: str) -> list[str]:
    out: list[str] = []
    stem, ext = os.path.splitext(name)
    for f in (folder / f"{stem}.old{ext}", folder / name):        # oldest first
        try:
            out += f.read_text("utf-8", errors="replace").splitlines()
        except OSError:
            pass
    return out


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = min(len(v) - 1, max(0, round(p / 100 * (len(v) - 1))))
    return v[k]


def latency_stats(lines: list[str], since: str = "") -> dict:
    rows = []
    for ln in lines:
        m = LAT_RE.match(ln)
        if not m or (since and m.group(1) < since):
            continue
        rest = m.group(3)
        path = "hook" if " hook " in f" {rest}" else ("ocr" if "ocr " in rest else "other")
        vm = VOICE_RE.search(rest)
        how = vm.group(1) if vm else "?"
        rows.append((path, how, float(m.group(2))))
    out: dict = {"lines": len(rows), "by_path": {}}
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
    stalls: list[int] = []
    retries: Counter = Counter()
    fails: Counter = Counter()
    for ln in lines:
        t = ln[:8]
        if since and t < since:
            continue
        m = STALL_RE.match(ln)
        if m:
            stalls.append(int(m.group(2)))
            continue
        m = QA_RETRY_RE.search(ln)
        if m:
            retries[m.group(1).strip()] += 1
        m = QA_FAIL_RE.search(ln)
        if m:
            fails[m.group(1).strip()] += 1
    return {"stalls": len(stalls), "stall_p50": pct(stalls, 50), "stall_p90": pct(stalls, 90),
            "stall_max": max(stalls, default=0), "stalls_over_1s": sum(s >= 1000 for s in stalls),
            "qa_retries": dict(retries), "qa_failed_voices": sum(fails.values()),
            "qa_failed_names": dict(fails)}


def report(lat: dict, app: dict) -> str:
    out = [f"Spoken lines timed: {lat['lines']}"]
    for path, d in lat["by_path"].items():
        out.append(f"\n[{path}] {d['lines']} lines   delay p50 {d['p50']:.2f}s  p90 {d['p90']:.2f}s"
                   f"  p99 {d['p99']:.2f}s   >=1s: {d['over_1s']:.0%}")
        for k, (n, share) in d["kinds"].items():
            out.append(f"    {k:<22} {n:>6}  {share:6.1%}")
    out.append(f"\nUI stalls: {app['stalls']}  p50 {app['stall_p50']}ms  p90 {app['stall_p90']}ms"
               f"  max {app['stall_max']}ms  >=1s: {app['stalls_over_1s']}")
    out.append(f"Voice QA retries: {app['qa_retries'] or 'none'}")
    out.append(f"Voices that failed QA: {app['qa_failed_voices']}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=None)
    ap.add_argument("--since", default="", help="HH:MM[:SS], compare by clock text")
    a = ap.parse_args(argv)
    folder = a.dir or log_dir()
    since = a.since if len(a.since) != 5 else a.since + ":00"
    lat = latency_stats(read_lines(folder, "latency.log"), since)
    app = app_log_stats(read_lines(folder, "vnreader.log"), since)
    print(report(lat, app))
    return 0


if __name__ == "__main__":
    sys.exit(main())
