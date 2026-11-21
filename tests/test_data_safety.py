"""A damaged settings.json or playlog.json is never written over: a copy is kept,
an interrupted save is recovered when possible, and the user is told."""
import json

from app import jsonfile
from app.config import Config
from app.playtime import PlayLog


def test_missing_file_is_just_empty(tmp_path):
    assert jsonfile.read(tmp_path / "nope.json") == (None, "")
    cfg = Config(tmp_path / "s.json")
    assert cfg.load_problem == ""


def test_broken_settings_are_kept_before_starting_fresh(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text('{"volume": 0.5, "voices": {"Game": {"Mila": ', "utf-8")    # cut off
    cfg = Config(p)
    assert "damaged" in cfg.load_problem
    copies = list(tmp_path.glob("settings.corrupt-*.json"))
    assert len(copies) == 1 and copies[0].read_text("utf-8").startswith('{"volume": 0.5')
    cfg.save()                                   # the next save can't lose the original
    assert copies[0].exists()


def test_interrupted_save_is_recovered(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{garbage", "utf-8")
    (tmp_path / "settings.tmp").write_text(json.dumps({"volume": 0.42}), "utf-8")
    cfg = Config(p)
    assert cfg.settings.volume == 0.42
    assert "restored" in cfg.load_problem
    assert list(tmp_path.glob("settings.corrupt-*.json"))


def test_settings_of_the_wrong_shape(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("[1, 2, 3]", "utf-8")
    cfg = Config(p)
    assert "couldn't be used" in cfg.load_problem
    assert list(tmp_path.glob("settings.corrupt-*.json"))


def test_broken_playlog_is_kept(tmp_path):
    p = tmp_path / "playlog.json"
    p.write_text('{"version": 1, "games": {"Eden": {"sessions": [', "utf-8")
    log = PlayLog(p)
    assert log.games == {} and "damaged" in log.load_problem
    assert list(tmp_path.glob("playlog.corrupt-*.json"))
    p.write_text('{"version": 1, "games": ["not", "a", "dict"]}', "utf-8")
    log = PlayLog(p)
    assert log.games == {} and "couldn't be used" in log.load_problem


def test_good_files_load_without_a_problem(tmp_path):
    p = tmp_path / "playlog.json"
    p.write_text(json.dumps({"version": 1, "games": {"Eden": {"notes": "hi"}}}), "utf-8")
    log = PlayLog(p)
    assert log.load_problem == "" and log.games["Eden"]["notes"] == "hi"
    assert not list(tmp_path.glob("*.corrupt-*"))


# ---- backups ----
def _data(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"volume": 0.3}), "utf-8")
    (tmp_path / "playlog.json").write_text(json.dumps({"version": 1, "games": {}}), "utf-8")


def test_interrupted_backup_leaves_no_zip(tmp_path, monkeypatch):
    import zipfile
    from app import backup
    _data(tmp_path)
    real = zipfile.ZipFile.writestr

    def boom(self, *a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(zipfile.ZipFile, "writestr", boom)
    assert backup.auto_backup(tmp_path) is None
    assert not list(tmp_path.glob("*.zip")) and not list(tmp_path.glob("*.part"))
    monkeypatch.setattr(zipfile.ZipFile, "writestr", real)
    (tmp_path / "auto-backup-old.zip.part").write_bytes(b"half")     # an old crash
    good = backup.auto_backup(tmp_path)
    assert good is not None and good.exists()
    assert not list(tmp_path.glob("*.part"))
    assert sorted(zipfile.ZipFile(good).namelist()) == sorted(
        ["settings.json", "playlog.json", backup.MARK])


def test_restore_refuses_a_damaged_playlog(tmp_path):
    import zipfile
    import pytest
    from app import backup
    src = tmp_path / "b.zip"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("settings.json", json.dumps({"volume": 0.3}))
        z.writestr("playlog.json", "{broken")
        z.writestr(backup.MARK, "{}")
    out = tmp_path / "data"
    with pytest.raises(ValueError, match="playlog.json"):
        backup.restore(src, out)
    assert not (out / "settings.json").exists()          # nothing half-restored


# ---- shutting down while work is in flight ----
def test_shutdown_during_tts_is_bounded_and_nothing_plays_after():
    import time
    from app.speech_queue import Line, SpeechQueue
    from tests.test_perf import FakeVS, SplitPlayer
    vs, pl = FakeVS(delay=1.5), SplitPlayer()           # VoiceStudio is slow
    q = SpeechQueue(vs, None, pl)
    q.say(Line("G", "Aiko", "A long line that takes a while to make.", uid=1))
    end = time.time() + 2
    while not vs.calls and time.time() < end:
        time.sleep(0.01)
    assert vs.calls                                      # the request is in flight
    t = time.perf_counter()
    q.shutdown(wait=0.5)
    assert time.perf_counter() - t < 1.0                 # never waits for VoiceStudio
    time.sleep(1.6)                                      # the request finishes late...
    assert pl.got == []                                  # ...and is never played


def test_ocr_stop_waits_for_the_loop(monkeypatch):
    import threading
    import time
    from app.sources import ocr_source as m
    src = m.OcrSource.__new__(m.OcrSource)
    src._running = True
    done = threading.Event()

    def loop():
        while src._running:
            time.sleep(0.02)
        done.set()
    src._thread = threading.Thread(target=loop, daemon=True)
    src._thread.start()
    src.stop(wait=1.0)
    assert done.is_set()                                 # finished before stop returned
