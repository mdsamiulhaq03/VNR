"""The installer and smoke-test pieces that can be checked without building."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import smoke_test  # noqa: E402


def test_the_installer_waits_for_the_same_mutex_the_app_holds():
    from app import single_instance
    iss = (ROOT / "installer" / "vn_reader.iss").read_text("utf-8")
    m = re.search(r"^AppMutex=(.+)$", iss, re.M)
    assert m and m.group(1).strip() == single_instance.MUTEX.replace("\\\\", "\\")


def test_the_installer_wraps_the_folder_build_and_never_touches_user_data():
    iss = (ROOT / "installer" / "vn_reader.iss").read_text("utf-8")
    assert r"dist-new\onedir\VN Reader" in iss
    assert "PrivilegesRequired=lowest" in iss
    assert "[UninstallDelete]" not in iss and "AppData" not in iss.split("[Run]")[0]
    for needed in (r"assets\vnr.ico", "THIRD_PARTY_NOTICES.md"):
        assert needed in iss and (ROOT / needed.replace("\\", "/")).exists()


def test_the_spec_builds_a_folder_only_when_asked():
    spec = (ROOT / "vn_reader.spec").read_text("utf-8")
    assert 'VNR_ONEDIR' in spec and "COLLECT(" in spec
    compile(spec.replace("from PyInstaller.utils.hooks import collect_all, collect_submodules",
                         ""), "vn_reader.spec", "exec")          # still valid Python


def test_the_build_script_never_writes_to_dist():
    bat = (ROOT / "build_installer.bat").read_text("utf-8")
    assert "--distpath dist-new" in bat and r"tools\smoke_test.py" in bat
    assert not re.search(r"--distpath\s+dist\b(?!-)", bat)


# ---- the smoke test tells good from bad ---------------------------------------------------
def _fake_exe(tmp_path, report: str, code: int = 0) -> str:
    bat = tmp_path / "fake.bat"
    body = report.replace("\n", "\r\n")
    (tmp_path / "report.txt").write_text(body, "utf-8")
    bat.write_text(f'@echo off\r\ncopy /y "{tmp_path / "report.txt"}" %2 >nul\r\nexit /b {code}\r\n',
                   "utf-8")
    return str(bat)


GOOD = "ocr: hi\nui: ok\nsapi: 1.2s\naudio devices: 3\nvoicestudio: offline\n"


def test_a_good_report_passes_even_with_voicestudio_offline(tmp_path):
    ok, text = smoke_test.smoke(_fake_exe(tmp_path, GOOD))
    assert ok, text


@pytest.mark.parametrize("report, code, why", [
    ("ocr: hi\nui: ok\naudio devices: 3\n", 0, "sapi:"),            # no Windows voice
    (GOOD + "Traceback (most recent call last):\n", 0, "failed"),
    (GOOD, 1, "exit code 1"),
])
def test_a_broken_build_fails_with_the_reason(tmp_path, report, code, why):
    ok, text = smoke_test.smoke(_fake_exe(tmp_path, report, code))
    assert not ok and why in text


def test_missing_exe_and_no_report_are_failures(tmp_path):
    ok, text = smoke_test.smoke(str(tmp_path / "nope.exe"))
    assert not ok and "not found" in text
    bat = tmp_path / "silent.bat"
    bat.write_text("@echo off\r\nexit /b 0\r\n", "utf-8")
    ok, text = smoke_test.smoke(str(bat))
    assert not ok and "wrote no report" in text
