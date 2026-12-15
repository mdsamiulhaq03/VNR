"""Portrait from the speaker's face: the face finder, the bust crop, the hotkey and
floating button, the picker, and auto-fill."""
import threading

import pytest
from PIL import Image

from app import faces
from app.config import DEFAULT_HOTKEYS, NARRATOR
from app.faces import Face


# ------------------------------------------------------------------ finder / crop
def test_crop_is_a_square_bust_inside_the_image():
    img = Image.new("RGB", (1920, 1080))
    c = faces.crop(img, Face((900, 300, 100, 120), 0.9, "scrfd"))
    assert c.size[0] == c.size[1] == int(120 * faces.BUST_SCALE)
    # face near the top-left corner: shifted inside, never cut smaller than needed
    c = faces.crop(img, Face((5, 5, 100, 100), 0.9, "scrfd"))
    assert c.size == (320, 320)
    # a huge face: capped at the image height
    c = faces.crop(img, Face((600, 100, 700, 800), 0.9, "anime"))
    assert c.size == (1080, 1080)


def test_find_merges_both_detectors(monkeypatch):
    a = Face((100, 100, 80, 80), 0.9, "scrfd")
    same = Face((104, 98, 84, 86), 0.6, "anime")            # the same face, other model
    other = Face((900, 200, 120, 120), 0.7, "anime")         # a second, bigger face
    tiny = Face((10, 10, 20, 20), 0.9, "scrfd")              # too small: dropped
    monkeypatch.setattr(faces, "_scrfd", lambda rgb: [a, tiny])
    monkeypatch.setattr(faces, "_anime", lambda rgb: [same, other])
    got = faces.find(Image.new("RGB", (1280, 720)))
    assert len(got) == 2
    assert {f.kind for f in got} == {"scrfd", "anime"}


def test_find_never_raises(monkeypatch):
    monkeypatch.setattr(faces, "_scrfd", lambda rgb: 1 / 0)
    monkeypatch.setattr(faces, "_anime", lambda rgb: [Face((10, 10, 90, 90), 0.8, "anime")])
    assert len(faces.find(Image.new("RGB", (640, 360)))) == 1     # one model is enough


def test_missing_models_give_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(faces, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(faces, "_sessions", {})
    monkeypatch.setattr(faces, "_failed", set())
    assert faces.find(Image.new("RGB", (640, 360))) == []


@pytest.mark.skipif(not (faces.model_dir() / faces.MODELS["scrfd"]).is_file(),
                     reason="face models not downloaded")
def test_real_models_run():
    img = Image.new("RGB", (1280, 720), (90, 120, 160))
    assert faces.find(img) == []                             # a plain image: no face


# ------------------------------------------------------------------ settings
def test_face_hotkey_default_and_migration(tmp_path):
    import json
    from app.config import Config
    from app.ui.settings_view import HOTKEY_LABELS
    assert DEFAULT_HOTKEYS["face"] == "Ctrl+Shift+F" and "face" in HOTKEY_LABELS
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"hotkeys": {"toggle": "F9"}, "subtitles_v1": 1}))
    cfg = Config(f)
    assert cfg.settings.hotkeys["face"] == "Ctrl+Shift+F"
    assert cfg.settings.hotkeys["toggle"] == "F9"
    assert cfg.settings.auto_portrait is False


# ------------------------------------------------------------------ the window
def _face_run(win, app, monkeypatch, found):
    """Patch the screen grab and the finder; returns a function that waits for the
    background job and the UI handler."""
    done = threading.Event()
    img = Image.new("RGB", (1280, 720), (200, 180, 160))
    monkeypatch.setattr(win, "_resolve_hwnd", lambda: 1)
    monkeypatch.setattr("app.ui.window.voices.winapi.client_rect_screen",
                        lambda hwnd: (0, 0, 1280, 720))

    class FakeCap:
        def _grab_screen(self, rect):
            return img

        def close(self):
            pass

    monkeypatch.setattr("app.sources.capture.Capturer", FakeCap)
    monkeypatch.setattr(faces, "find", lambda im: list(found))
    orig = win._on_faces_found
    monkeypatch.setattr(win, "_on_faces_found", lambda *a: (orig(*a), done.set()))
    win.bridge.faces_found.disconnect()
    win.bridge.faces_found.connect(win._on_faces_found)

    def wait():
        for _ in range(150):
            app.processEvents()
            if done.wait(0.02):
                break
        app.processEvents()
    return wait


F1 = Face((500, 150, 120, 140), 0.9, "scrfd")
F2 = Face((900, 200, 100, 110), 0.8, "anime")


def test_one_face_becomes_the_speakers_portrait(win, app, monkeypatch):
    win.cfg.character(win.game, "Amelia")
    win._cur_speaker = "Amelia"
    wait = _face_run(win, app, monkeypatch, [F1])
    win._grab_speaker_face()
    wait()
    pid = win.cfg.character(win.game, "Amelia").get("portrait")
    assert pid
    from app import portraits
    p = portraits.path(win.cfg.path.parent, pid)
    assert p is not None and Image.open(p).size == (portraits.SIZE, portraits.SIZE)


def test_no_face_opens_the_drag_box(win, app, monkeypatch):
    win.cfg.character(win.game, "Amelia")
    win._cur_speaker = "Amelia"
    dragged = []
    monkeypatch.setattr(win, "_grab_portrait", lambda n: dragged.append(n))
    wait = _face_run(win, app, monkeypatch, [])
    win._grab_speaker_face()
    wait()
    assert dragged == ["Amelia"]
    assert not win.cfg.character(win.game, "Amelia").get("portrait")


def test_two_faces_open_the_picker(win, app, monkeypatch):
    win.cfg.character(win.game, "Amelia")
    win._cur_speaker = "Amelia"
    saved = []
    monkeypatch.setattr(win, "_save_face", lambda n, img, quiet=False: saved.append((n, img)))
    wait = _face_run(win, app, monkeypatch, [F1, F2])
    win._grab_speaker_face()
    wait()
    picker = win._face_picker
    assert picker is not None and len(picker.buttons) == 2
    picker.buttons[1].click()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)   # the closed picker
    assert win._face_picker is None
    assert saved and saved[0][0] == "Amelia"
    assert saved[0][1].size[0] == int(max(F2.box[2:]) * faces.BUST_SCALE)   # the bust


def test_narrator_or_nobody_saves_nothing(win, app, monkeypatch):
    called = []
    monkeypatch.setattr("app.ui.window.voices.threading.Thread",
                        lambda *a, **k: called.append(1))
    win._cur_speaker = NARRATOR
    win._grab_speaker_face()
    win._cur_speaker = None
    win._grab_speaker_face()
    assert not called


def test_float_buttons_and_hotkey(win):
    from app.ui.chat_head import ControlPill
    from app.ui.mini_player import MiniPlayer
    fired = []
    acts = {"face": lambda: fired.append("face")}
    pill = ControlPill(acts, lambda a: "Ctrl+Shift+F")
    pill.buttons["face"].click()
    mini = MiniPlayer(acts, lambda a: "Ctrl+Shift+F")
    mini.buttons["face"].click()
    assert fired == ["face", "face"]
    assert "face" in win._float_actions
    from shiboken6 import delete
    delete(pill)                     # now: a top-level window left for exit can crash Qt
    delete(mini)


def test_auto_fill(win, app, monkeypatch):
    """Auto portraits go through the capture pipeline (app/character_capture) off the
    UI thread; only a result good enough is saved, marked as automatic, and a portrait
    the user chose is never replaced."""
    import io
    import types
    from app.character_capture.capture_pipeline import Outcome
    from app.character_capture.models import CaptureResult, QualityReport
    win.cfg.character(win.game, "Mila")
    win._cur_speaker = "Mila"
    win.cfg.settings.auto_portrait = False
    timers = []
    monkeypatch.setattr("app.ui.window.voices.QTimer.singleShot",   # (ms, fn) only: the
                        lambda ms, *a: len(a) == 1 and timers.append(a[0]))  # status bar's
    win._auto_face_soon("Mila")                             # (ms, owner, fn) are ignored
    assert not timers                                       # setting off: never
    win.cfg.settings.auto_portrait = True
    monkeypatch.setattr(win, "_resolve_hwnd", lambda: 1)
    monkeypatch.setattr("app.ui.window.voices.winapi.client_rect_screen",
                        lambda hwnd: (0, 0, 1280, 720))
    outcomes, reqs = [], []

    class FakePipe:
        panels = types.SimpleNamespace(get=lambda exe: [])

        def run(self, req, deps):
            reqs.append((req, deps))
            return outcomes.pop(0)
    monkeypatch.setattr(win, "_portrait_pipeline", lambda: FakePipe())
    done = threading.Event()
    orig = win._on_portrait_ready
    monkeypatch.setattr(win, "_on_portrait_ready", lambda *a: (orig(*a), done.set()))
    win.bridge.portrait_ready.disconnect()
    win.bridge.portrait_ready.connect(win._on_portrait_ready)

    def wait():
        done.clear()
        for _ in range(150):
            app.processEvents()
            if done.wait(0.02):
                break
        app.processEvents()
    try:
        # nothing good enough: nothing saved
        outcomes.append(Outcome())
        win._auto_face_soon("Mila")
        assert len(timers) == 1
        timers.pop()()
        wait()
        assert not win.cfg.character(win.game, "Mila").get("portrait")
        req, deps = reqs[-1]
        assert req.name == "Mila" and not req.has_portrait and deps.grab_frames is not None
        win._auto_face_soon("Mila")
        assert not timers                                   # waits before trying again
        # later, a good one: saved, marked automatic with its score
        win._auto_face_tries[(win.game, "Mila")] = (1, 0.0)
        good = CaptureResult(Image.new("RGB", (300, 300), (200, 150, 140)), "screen",
                             QualityReport(score=92.0))
        outcomes.append(Outcome(result=good))
        win._auto_face_soon("Mila")
        timers.pop()()
        wait()
        rec = win.cfg.character(win.game, "Mila")
        assert rec.get("portrait") and rec.get("portrait_src") == "auto-screen"
        assert rec.get("portrait_score") == 92.0
        # a portrait chosen by hand: never looked for again, never replaced
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (10, 200, 10)).save(buf, "PNG")
        win._char_portrait("Mila", "bytes", buf.getvalue())
        rec = win.cfg.character(win.game, "Mila")
        assert rec.get("portrait_src") == "manual"
        win._auto_face_tries.clear()
        win._auto_face_soon("Mila")
        assert not timers
        mine = rec["portrait"]
        win._on_portrait_ready("Mila", Outcome(result=good), reqs[-1][0])
        assert win.cfg.character(win.game, "Mila")["portrait"] == mine
    finally:
        win.cfg.settings.auto_portrait = False
