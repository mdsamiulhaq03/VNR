"""Settings migrations run once, in order, by a schema number (older files: by flag)."""
import json

from app import config
from app.config import SCHEMA, Config, Settings

ALL_FLAGS = {"quality_v3": 1, "whisper_fix": 1, "female_regroup_v1": 1, "subtitles_v1": 1,
             "face_v1": 1, "ocr_mode_v8": True}


def _write(tmp_path, **data):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(data), "utf-8")
    return p


def test_the_default_matches_the_latest_step():
    assert Settings().schema_version == SCHEMA == max(m[0] for m in config.MIGRATIONS)
    assert [m[0] for m in config.MIGRATIONS] == sorted(m[0] for m in config.MIGRATIONS)


def test_a_new_install_starts_at_the_latest_schema(tmp_path):
    c = Config(tmp_path / "settings.json")
    assert c.settings.schema_version == SCHEMA and not c._migrated


def test_an_old_file_whose_flags_are_all_set_only_gains_the_number(tmp_path):
    p = _write(tmp_path, vs_quality="fast", **ALL_FLAGS, presets_version=config._presets_version())
    c = Config(p)
    assert c.settings.vs_quality == "fast"               # nothing was redone
    assert c.settings.schema_version == SCHEMA
    assert json.loads(p.read_text("utf-8"))["schema_version"] == SCHEMA   # and it's saved


def test_a_missing_legacy_flag_still_runs_its_step(tmp_path):
    flags = {k: v for k, v in ALL_FLAGS.items() if k != "quality_v3"}
    c = Config(_write(tmp_path, vs_quality="fast", **flags,
                      presets_version=config._presets_version()))
    assert c.settings.vs_quality == "best" and c.settings.quality_v3 == 1


def test_ocr_mode_auto_becomes_learn_once(tmp_path):
    flags = {k: v for k, v in ALL_FLAGS.items() if k != "ocr_mode_v8"}
    c = Config(_write(tmp_path, ocr_mode="auto", **flags,
                      presets_version=config._presets_version()))
    assert c.settings.ocr_mode == "learn"
    c.settings.ocr_mode = "auto"                         # the user picks auto again
    c.save()
    assert Config(c.path).settings.ocr_mode == "auto"    # never moved a second time


def test_a_file_at_the_current_schema_skips_every_step(tmp_path):
    c = Config(_write(tmp_path, schema_version=SCHEMA, vs_quality="fast",
                      presets_version=config._presets_version()))
    assert c.settings.vs_quality == "fast" and not c._migrated


def test_steps_run_in_order_and_only_those_newer_than_the_file(tmp_path, monkeypatch):
    ran = []
    steps = list(config.MIGRATIONS) + [
        (8, None, lambda s: ran.append(8)), (9, None, lambda s: ran.append(9))]
    monkeypatch.setattr(config, "MIGRATIONS", steps)
    monkeypatch.setattr(config, "SCHEMA", 9)
    Config(_write(tmp_path, schema_version=7, presets_version=config._presets_version()))
    assert ran == [8, 9]
    ran.clear()
    Config(_write(tmp_path, schema_version=8, presets_version=config._presets_version()))
    assert ran == [9]


def test_a_bad_fallback_value_is_repaired(tmp_path):
    c = Config(_write(tmp_path, vs_fallback="banana", **ALL_FLAGS,
                      presets_version=config._presets_version()))
    assert c.settings.vs_fallback == "sapi"


def test_settings_from_a_newer_version_load_and_a_copy_is_kept(tmp_path):
    p = _write(tmp_path, schema_version=SCHEMA + 5, vs_quality="fast",
               presets_version=config._presets_version())
    c = Config(p)
    assert "newer" in c.load_problem and c.settings.vs_quality == "fast"
    assert c.settings.schema_version == SCHEMA or c.settings.schema_version == SCHEMA + 5
    assert any(f.name != "settings.json" and "settings" in f.name
               for f in tmp_path.iterdir())               # a copy of the newer file


def test_a_play_log_from_a_newer_version_loads_and_keeps_a_copy(tmp_path):
    from app.playtime import FILE_VERSION, PlayLog
    f = tmp_path / "playlog.json"
    f.write_text(json.dumps({"version": FILE_VERSION + 1,
                             "games": {"G": {"seen": ["a:1"]}}}), "utf-8")
    pl = PlayLog(f)
    assert "newer" in pl.load_problem and pl.seen_count("G") == 1
    assert len(list(tmp_path.glob("playlog*"))) >= 2
