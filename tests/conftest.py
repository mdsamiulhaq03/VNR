import atexit
import os
import shutil
import tempfile as _tempfile

# Every test process (each xdist worker too) gets its own %APPDATA%, so tests never read
# or write the real VNReader folder and parallel workers never share files.
_APPDATA = _tempfile.mkdtemp(prefix="vnr_appdata_")
os.environ["APPDATA"] = _APPDATA
atexit.register(shutil.rmtree, _APPDATA, ignore_errors=True)

# Test windows listen for the game hook on a free port of their own, so a real game
# running on this PC (sending to the normal port) can't reach them.
os.environ.setdefault("VNR_HOOK_PORT", "0")
# Test windows never start the real VoiceStudio, nor open the first-launch guide.
os.environ.setdefault("VNR_NO_AUTOSTART", "1")
os.environ.setdefault("VNR_NO_SETUP_GUIDE", "1")

# The live log stays in memory during tests (never in the user's vnreader.log).
from app import applog  # noqa: E402

applog.to_file = False


# ---- shared Qt fixtures: the application and an invisible main window ----
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import Config  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from app.ui import theme
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a


@pytest.fixture()
def win(app):
    from app.ui.main_window import MainWindow
    cfg = Config(Path(tempfile.mkdtemp()) / "s.json")
    cfg.settings.muted = True
    cfg.settings.show_tray = False
    cfg.settings.show_chat_head = False
    # Tests send lines back to back, which is "skipping" (app/skip_gate.py): keep
    # speaking each one; tests/test_skipping.py turns quiet skipping on.
    cfg.settings.quiet_skip = False
    cfg.settings.new_character_popup = False   # tests/test_cast_groups.py turns it on
    w = MainWindow(cfg)
    w.bank.enabled = lambda: False
    w.setWindowOpacity(0.0)           # a real window, but invisible during tests
    w.resize(1100, 720)
    w.show()
    app.processEvents()
    yield w
    w._quitting = True
    w.ocr.stop()
    w.hotkeys.clear()
    w.queue.shutdown()
    w.chat_head.set_shown(False)
    w.hide()
    # Delete it: windows left alive make every later theme switch restyle them all.
    w.hook.stop()
    w.audio_watch.stop()
    for top in (getattr(w, "_guide", None), w.chat_head, getattr(w.chat_head, "pill", None),
                getattr(w, "subtitles", None), getattr(w, "speed_pop", None),
                getattr(w, "_new_char_popup", None), w):
        if top is not None:
            top.deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)   # really delete now
    app.processEvents()


def pytest_collection_modifyitems(items):
    """Tests that build a Qt window are 'slow'; everything else is 'fast', unless the
    test already carries its own marker (gpu, integration)."""
    own = {"gpu", "integration", "slow", "fast"}
    for item in items:
        if own & {m.name for m in item.iter_markers()}:
            continue
        uses_qt = {"win", "app"} & set(getattr(item, "fixturenames", ()))
        item.add_marker(pytest.mark.slow if uses_qt else pytest.mark.fast)
