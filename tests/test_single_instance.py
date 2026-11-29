"""Only one VN Reader runs at a time: two copies each saved their own settings over
the other's (a game's folder set in one copy was wiped by the other)."""
import os
import subprocess
import sys
import time

import pytest

from app import single_instance

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows mutex")

HOLD = ("import sys, time; sys.path.insert(0, %r); from app import single_instance as s;"
        "print(s.acquire(0), flush=True); time.sleep(float(sys.argv[1]))")


def _other_copy(seconds: float):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-c", HOLD % root, str(seconds)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "True"
    return p


def test_a_second_copy_does_not_start():
    p = _other_copy(30)
    try:
        assert single_instance.acquire(0) is False
    finally:
        p.kill()
        p.wait()
    assert single_instance.acquire(5) is True
    single_instance.release()


def test_a_restart_waits_for_the_old_copy(monkeypatch):
    p = _other_copy(1.5)
    monkeypatch.setenv(single_instance.RESTART_ENV, "1")
    t = time.monotonic()
    try:
        assert single_instance.acquire() is True        # waited for it to close
        assert time.monotonic() - t >= 0.5
        assert single_instance.RESTART_ENV not in os.environ
    finally:
        single_instance.release()
        p.wait()


def test_show_asks_the_running_copy(app):
    shown = []
    srv = single_instance.listen(lambda: shown.append(1))
    assert srv is not None
    assert single_instance.show_running()
    end = time.monotonic() + 3
    while not shown and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    srv.close()
    assert shown
