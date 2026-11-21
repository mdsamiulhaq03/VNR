"""The troubleshooting report: useful numbers, nothing private."""
import time
from pathlib import Path

from app import applog, diagnostics


def test_redact_removes_dialogue_names_paths_and_keys():
    r = diagnostics.redact
    assert r("Couldn't make a stable voice for Maya: it isn't working", {"Maya"}) == \
        "Couldn't make a stable voice for <name>: it isn't working"
    assert r("no voice for 'Rest here, Orion.': HTTP 500", {"Orion"}) == \
        "no voice for '…': HTTP 500"
    assert r('He said "hello there" and left') == "He said '…' and left"
    out = r(r"Read lines of Eden from D:\Games\Eden-0.6\game with key abc123",
            {"Eden"}, {"abc123"})
    assert "Eden" not in out and "Games" not in out and "abc123" not in out
    assert out.endswith("key <secret>") and r"\game" in out
    assert r("Evening walk", {"Eve"}) == "Evening walk"          # whole names only


def test_log_statistics():
    lat = [
        "14:07:32  0.01s  hook 0.00 | speak 0.00 | voice 0.00 (ready) | audio 0.01  'a'",
        "14:07:37  1.34s  hook 0.00 | speak 0.00 | voice 1.33 (made now) | audio 1.34  'b'",
        "00:55:15  1.24s  ocr 0.09 | read 0.30 | voice 1.24 (waited for prefetch) | audio 1.24 'c'",
    ]
    s = diagnostics.latency_stats(lat)
    assert s["lines"] == 3
    assert s["by_path"]["hook"]["kinds"]["made now"][0] == 1
    assert s["by_path"]["ocr"]["lines"] == 1
    assert diagnostics.latency_stats(lat, since="14:07:35")["lines"] == 1
    app = diagnostics.app_log_stats([
        "13:35:55.185  Performance  WARN  UI stall 735ms (the window didn't respond)",
        "13:39:01.298  App          Voice 'Jake': trying again (unnatural pitch (471 Hz))",
        "12:12:44.652  App          Couldn't make a stable voice for Maya: every take",
    ])
    assert app["stalls"] == 1 and app["stall_max"] == 735
    assert app["qa_retries"] == {"unnatural pitch": 1} and app["qa_failed_voices"] == 1


def test_resources_never_raise():
    mem = diagnostics.process_memory_mb()
    assert not mem or mem["working_set"] > 1
    assert isinstance(diagnostics.gpu_info(timeout=5), list)


def test_report_from_the_window_is_private(win, app, tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, "gpu_info", lambda timeout=3.0: [])
    win.cfg.character(win.game or "Eden", "Mila")
    win.cfg.settings.voicestudio_api_key = "sk-secret-123"
    applog.warn("speech", "no voice for 'I love you, Mila.': HTTP 500 at " + r"C:\Users\me\x")
    out = tmp_path / "report.txt"
    msgs = []
    win.bridge.status.connect(msgs.append)
    win._save_report(str(out))
    end = time.time() + 15
    while not out.exists() and time.time() < end:
        app.processEvents()
        time.sleep(0.05)
    text = Path(out).read_text("utf-8")
    assert "VN Reader troubleshooting report" in text and "Voice cache:" in text
    assert "Mila" not in text and "I love you" not in text
    assert "sk-secret-123" not in text and "Users" not in text
    win.cfg.settings.voicestudio_api_key = ""
