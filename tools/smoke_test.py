"""Check that a built VN Reader runs: python tools/smoke_test.py "dist-new/onedir/VN Reader/VN Reader.exe"

Runs the exe's own --selftest with an OUT FILE (never bare: without one it would start the
real app on your live settings) and checks the report. A missing optional piece (VoiceStudio
offline, a language pack) is shown but is not a failure; a crash, a missing file or an
unusable OCR or Windows voice is.
"""
import os
import subprocess
import sys
import tempfile

MUST_HAVE = ("ocr:", "ui:", "achievements:", "sapi:", "audio devices:")
TIMEOUT = 240


def smoke(exe: str) -> tuple[bool, str]:
    exe = os.path.abspath(os.path.normpath(exe))      # (CreateProcess wants backslashes)
    if not os.path.isfile(exe):
        return False, f"not found: {exe}"
    out = os.path.join(tempfile.mkdtemp(prefix="vnr_smoke_"), "selftest.txt")
    try:
        r = subprocess.run([exe, "--selftest", out], timeout=TIMEOUT, capture_output=True)
    except subprocess.TimeoutExpired:
        return False, f"no answer within {TIMEOUT} s"
    if not os.path.isfile(out):
        return False, f"the exe wrote no report (exit code {r.returncode})"
    with open(out, encoding="utf-8", errors="replace") as f:
        text = f.read()
    problems = []
    if r.returncode != 0 or "Traceback" in text:
        problems.append(f"the self-test failed (exit code {r.returncode})")
    problems += [f"missing from the report: {k}" for k in MUST_HAVE if k not in text]
    return not problems, ("\n".join(problems) + "\n\n" if problems else "") + text


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    ok, report = smoke(sys.argv[1])
    print(report)
    print("SMOKE TEST " + ("PASSED" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
