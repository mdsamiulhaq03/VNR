r"""Turn VN Reader's own logs into numbers we can compare before and after a change.

Reads %APPDATA%\VNReader\latency.log (+ .old) and vnreader.log (+ .old), or the files
in --dir, and prints:
  - how each spoken line got its voice: ready (made ahead), waited for a prefetch, made now
    (split by text path: game hook vs OCR)
  - voice delay percentiles
  - UI stalls
  - reference-voice QA retries and voices that failed

Usage:
  python tools/log_stats.py                    # the user's logs
  python tools/log_stats.py --since 14:00      # only entries at or after 14:00 (clock text)
  python tools/log_stats.py --dir PATH         # another log folder
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.diagnostics import (app_log_stats, latency_stats, read_log_lines,  # noqa: E402
                             stats_text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=None)
    ap.add_argument("--since", default="", help="HH:MM[:SS], compared as clock text")
    a = ap.parse_args(argv)
    folder = a.dir or Path(os.environ.get("APPDATA", ".")) / "VNReader"
    since = a.since + ":00" if len(a.since) == 5 else a.since
    lat = latency_stats(read_log_lines(folder, "latency.log"), since)
    app = app_log_stats(read_log_lines(folder, "vnreader.log"), since)
    print(stats_text(lat, app))
    return 0


if __name__ == "__main__":
    sys.exit(main())
