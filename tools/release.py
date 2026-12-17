"""Make a GitHub release of VN Reader.

    .venv\\Scripts\\python.exe tools\\release.py v4.1              # a draft release
    .venv\\Scripts\\python.exe tools\\release.py v4.1 --publish    # public at once
    .venv\\Scripts\\python.exe tools\\release.py v4.1 --skip-build # use dist-new as built

Before running: commit everything, and write the notes to
dist_release/release-notes-<version>.md (players read them: what's new, then the
Download section; see an older one).

Steps (it stops at the first problem):
  1. checks: clean working tree, the tag is new, the notes exist, `gh` is signed in
  2. builds the one-file exe into dist-new\\ (never dist\\, the exe you use)
  3. runs its self-test into a temporary file (never on your real settings) and
     checks the lines that must be there (tools/smoke_test.py)
  4. tags the current commit, pushes the branch and the tag
  5. creates the GitHub release with the exe (as VN.Reader.exe) and the notes
A draft is only visible to you until you press Publish on GitHub."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist-new" / "VN Reader.exe"
PY = sys.executable


def run(*cmd, check=True, capture=False) -> str:
    print("›", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=ROOT, text=True,
                       capture_output=capture, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        if capture:
            print(r.stdout, r.stderr)
        raise SystemExit(f"Stopped: {cmd[0]} failed (exit {r.returncode}).")
    return (r.stdout or "").strip() if capture else ""


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description="Make a GitHub release of VN Reader.")
    ap.add_argument("version", help="the tag, e.g. v4.1")
    ap.add_argument("--publish", action="store_true", help="public at once (default: draft)")
    ap.add_argument("--skip-build", action="store_true", help="use dist-new as it is")
    a = ap.parse_args()
    ver = a.version if a.version.startswith("v") else "v" + a.version
    if not re.fullmatch(r"v\d+(\.\d+){1,2}", ver):
        raise SystemExit(f"{ver}: use a version like v4.1 or v4.1.2")

    # 1. checks
    if run("git", "status", "--porcelain", capture=True):
        raise SystemExit("Stopped: commit (or stash) your changes first: the release is "
                         "made from the current commit.")
    if run("git", "tag", "-l", ver, capture=True):
        raise SystemExit(f"Stopped: the tag {ver} already exists.")
    notes = ROOT / "dist_release" / f"release-notes-{ver}.md"
    if not notes.is_file():
        raise SystemExit(f"Stopped: write the release notes first: {notes.relative_to(ROOT)}")
    run("gh", "auth", "status", capture=True)
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD", capture=True)

    # 2. build, 3. self-test
    if not a.skip_build:
        run(PY, "-m", "PyInstaller", "--noconfirm", "--distpath", "dist-new",
            "--workpath", "build-new", "vn_reader.spec")
    if not EXE.is_file():
        raise SystemExit(f"Stopped: no exe at {EXE}")
    run(PY, "tools/smoke_test.py", str(EXE))

    # 4. tag and push
    run("git", "tag", "-a", ver, "-m", f"VN Reader {ver}")
    run("git", "push", "origin", branch)
    run("git", "push", "origin", ver)

    # 5. the release
    cmd = ["gh", "release", "create", ver, f"{EXE}#VN Reader.exe",
           "--title", f"VN Reader {ver}", "--notes-file", str(notes), "--target", branch]
    if not a.publish:
        cmd.append("--draft")
    run(*cmd)
    url = run("gh", "release", "view", ver, "--json", "url", "--jq", ".url", capture=True)
    print(f"\n{'Published' if a.publish else 'Draft made'}: {url}")
    if not a.publish:
        print("Check it on GitHub, then press Publish.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
