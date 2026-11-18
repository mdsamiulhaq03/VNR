"""Settings: search, backup / restore, audio cache, diagnostics, skip settings."""
import json
import zipfile

import pytest

from app import backup
from tests.test_v9_ui import app, win  # noqa: F401  (pytest fixtures)


def test_settings_search_finds_rows_and_sections(win):
    sv = win.settings_view
    assert sv.search("skip detection") >= 1
    cur = sv.stack.currentIndex()
    assert sv._nav[cur].text() == "Auto-advance"
    assert not sv._nav[0].isVisible() or sv._nav[0].isHidden()      # Appearance hidden
    assert sv.search("emotion") >= 1
    assert sv._nav[sv.stack.currentIndex()].text() == "Voice"
    assert sv.search("zzzz nothing") == 0
    sv.search("")
    assert all(not b.isHidden() for b in sv._nav)


def test_backup_and_restore(tmp_path):
    src = tmp_path / "data"
    src.mkdir()
    (src / "settings.json").write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    (src / "playlog.json").write_text("{}", encoding="utf-8")
    z = tmp_path / "b.zip"
    assert backup.backup(src, z) == ["settings.json", "playlog.json"]
    (src / "settings.json").write_text(json.dumps({"theme": "light"}), encoding="utf-8")
    assert backup.restore(z, src) == ["playlog.json", "settings.json"]
    assert json.loads((src / "settings.json").read_text(encoding="utf-8"))["theme"] == "dark"
    assert json.loads((src / "settings.json.before-restore").read_text(
        encoding="utf-8"))["theme"] == "light"
    bad = tmp_path / "other.zip"
    with zipfile.ZipFile(bad, "w") as zz:
        zz.writestr("settings.json", "{}")
    with pytest.raises(ValueError):
        backup.restore(bad, src)


def test_audio_cache_size_and_clear(win):
    sv = win.settings_view
    win.queue._cache[("k",)] = b"x" * 1000
    win.queue._cache_bytes = 1000
    sv.refresh_cache_label()
    assert "1 clip" in sv.lbl_cache.text()
    sv.sp_cache.setValue(64)
    assert win.queue.cache_budget == 64 * 1024 * 1024
    assert win.cfg.settings.audio_cache_mb == 64
    sv._cache_clear()
    assert win.queue._cache_bytes == 0 and not win.queue._cache


def test_diagnostics_report(win):
    win.settings_view._diagnose()
    text = win.settings_view.lbl_diag.text()
    assert "VoiceStudio:" in text and "Emotion:" in text and "dropped" in text


def test_skip_settings_controls(win):
    sv = win.settings_view
    sv.sp_skip.setValue(900)
    assert win.cfg.settings.skip_threshold_ms == 900
    sv.cb_quiet_skip.setChecked(False)
    assert win.cfg.settings.quiet_skip is False
    sv.sp_short.setValue(3)
    assert win.cfg.settings.skip_short == 3
    sv.sp_short.setValue(0)
