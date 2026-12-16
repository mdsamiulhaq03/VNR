"""Starting VoiceStudio automatically, and the status light's busy / error state."""
import threading
import time

import pytest

from app import vs_launcher
from app.tts.base import TTSError
from app.tts.voicestudio import VoiceStudioEngine
from tests.test_voicestudio_gate import FakeSession, Resp


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    exe = tmp_path / "VoiceStudio.exe"
    exe.write_text("x")
    state = {"running": False, "launched": 0}
    monkeypatch.delenv("VNR_NO_AUTOSTART", raising=False)
    monkeypatch.setattr(vs_launcher, "default_exe", lambda: str(exe))
    monkeypatch.setattr(vs_launcher, "is_running", lambda name="": state["running"])

    def launch(path):
        state["launched"] += 1
        state["running"] = True
        return True
    monkeypatch.setattr(vs_launcher, "launch", launch)
    clock = {"t": 1000.0}
    return state, clock, vs_launcher.AutoStarter(now=lambda: clock["t"])


def test_starts_once_then_waits(fake):
    state, clock, st = fake
    url = "http://127.0.0.1:3900"
    assert st.maybe_start(url) == "started" and state["launched"] == 1
    assert st.starting
    clock["t"] += 30
    assert st.maybe_start(url) == "recent" and state["launched"] == 1   # not twice
    clock["t"] += vs_launcher.GIVE_UP_AFTER
    assert st.timed_out()


def test_already_open_is_not_started_again(fake):
    state, _clock, st = fake
    state["running"] = True
    assert st.maybe_start("http://localhost:3900") == "running" and state["launched"] == 0


def test_only_for_this_pc_and_when_wanted(fake):
    state, _clock, st = fake
    assert st.maybe_start("http://192.168.1.20:3900") == "not-local"
    assert st.maybe_start("http://127.0.0.1:3900", enabled=False) == "off"
    assert state["launched"] == 0


def test_not_installed(fake, monkeypatch):
    _state, _clock, st = fake
    monkeypatch.setattr(vs_launcher, "default_exe", lambda: "")
    assert st.maybe_start("http://127.0.0.1:3900") == "not-found"


def test_ready_clears_starting(fake):
    _state, _clock, st = fake
    st.maybe_start("http://127.0.0.1:3900")
    st.ready()
    assert not st.starting and not st.timed_out()


# ---- VoiceStudio 0.6.1: a stuck job makes it ask for a restart ----------------------
ABANDONED = ("An earlier generation ran past its time limit and could not be stopped, "
             "so it is still running on the model and nothing else can use the model "
             "until it finishes. Wait for it to finish, or restart the backend "
             "(Settings → Logs → Restart backend), then try again.")
LOAD_WEDGE = ("OpenAI TTS generate was abandoned after 300s while it was still loading "
              "the model, and that load cannot be interrupted. Restart the backend "
              "(Settings → Logs → Restart backend), then try again.")


def test_restart_advice_reads_voicestudios_messages():
    from app.tts.voicestudio import restart_advice
    assert restart_advice(ABANDONED) == "wait"
    assert restart_advice(LOAD_WEDGE) == "now"
    assert restart_advice("Generation capacity is busy. Try again shortly.") == ""


@pytest.fixture()
def restarts(fake, monkeypatch):
    state, clock, st = fake
    state["running"] = True
    state["killed"] = 0

    def kill(name=""):
        state["killed"] += 1
        state["running"] = False
        return True
    monkeypatch.setattr(vs_launcher, "kill", kill)
    return state, clock, st


def test_stuck_render_gets_time_to_end_first(restarts):
    state, _clock, st = restarts
    url = "http://127.0.0.1:3900"
    assert st.maybe_restart(url, stuck_for=10) == "wait" and state["killed"] == 0
    assert st.maybe_restart(url, stuck_for=vs_launcher.STUCK_GRACE) == "restarted"
    assert state["killed"] == 1 and state["launched"] == 1 and st.starting


def test_a_wedged_load_restarts_at_once_but_never_in_a_loop(restarts):
    state, clock, st = restarts
    url = "http://127.0.0.1:3900"
    assert st.maybe_restart(url, hard=True) == "restarted"
    clock["t"] += 60
    assert st.maybe_restart(url, hard=True) == "recent" and state["killed"] == 1
    clock["t"] += vs_launcher.RESTART_GAP
    assert st.maybe_restart(url, hard=True) == "restarted" and state["killed"] == 2


def test_restart_only_here_and_when_wanted(restarts):
    state, _clock, st = restarts
    assert st.maybe_restart("http://192.168.1.20:3900", hard=True) == "not-local"
    assert st.maybe_restart("http://127.0.0.1:3900", enabled=False, hard=True) == "off"
    assert state["killed"] == 0


def test_engine_notices_it_is_stuck_and_when_it_works_again():
    s = FakeSession()
    e = VoiceStudioEngine()
    e._session = s
    calls = []
    e.on_stuck = lambda: calls.append(1)
    s.codes = [503, 500]
    s.texts = [ABANDONED, LOAD_WEDGE]
    for _ in range(2):
        with pytest.raises(TTSError):
            e.synth("x", "v")
    assert len(calls) == 2 and e.stuck_since and e.stuck_hard and e.stuck_for() >= 0
    e.synth("x", "v")                                   # speech works again
    assert not e.stuck_since and not e.stuck_hard and e.stuck_for() == 0


def test_engine_reports_busy_queue_and_last_error():
    s = FakeSession(delay=0.15)
    e = VoiceStudioEngine()
    e._session = s
    ts = [threading.Thread(target=lambda i=i: e.synth(f"l{i}", "v")) for i in range(3)]
    for t in ts:
        t.start()
    time.sleep(0.05)
    assert e.busy and e.queued == 2
    for t in ts:
        t.join(5)
    assert not e.busy and e.queued == 0
    s.codes = [500]
    with pytest.raises(TTSError):
        e.synth("x", "v")
    assert "HTTP 500" in e.last_error and e.last_error_at > 0


def test_health_info_is_kept():
    class S:
        def get(self, *a, **k):
            r = Resp(200, b'{"status":"ok","device":"cuda (RTX)","version":"0.5.8"}',
                     "application/json")
            r.json = lambda: {"status": "ok", "device": "cuda (RTX)", "version": "0.5.8"}
            return r
    e = VoiceStudioEngine()
    e._session = S()
    assert e.available() and e.info["device"] == "cuda (RTX)"


def test_window_restarts_a_stuck_voicestudio_and_says_so(win, app, monkeypatch):
    seen = []
    monkeypatch.setattr(win.vs_starter, "maybe_restart",
                        lambda url, exe="", enabled=True, stuck_for=0.0, hard=False:
                        (seen.append(hard), "restarted")[1])
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda m, *a, **k: toasts.append(m))
    win.vs.stuck_since, win.vs.stuck_hard = time.monotonic(), True
    win.vs.on_stuck()                               # as from a request's thread
    end = time.time() + 3
    while not toasts and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert seen == [True] and "restarted" in toasts[0]
    assert not win.vs.stuck_since and not win._vs_restart_busy


def test_starting_voicestudio_never_blocks_the_window(win, app, monkeypatch):
    """tasklist + launching took up to ~2 s on the UI thread; now it's a worker."""
    import threading
    import time
    gate = threading.Event()
    monkeypatch.setattr(win.vs_starter, "maybe_start",
                        lambda url, exe="", enabled=True: (gate.wait(5), "not-found")[1])
    msgs = []
    monkeypatch.setattr(win, "_status_msg", lambda m, ms=0: msgs.append(m))
    monkeypatch.setattr(win, "_check_health", lambda: None)
    t = time.perf_counter()
    win._start_voicestudio()
    assert time.perf_counter() - t < 0.1           # returned at once
    win._start_voicestudio()                       # a second click while busy: ignored
    gate.set()
    end = time.time() + 3
    while not msgs and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert len(msgs) == 1 and "isn't installed" in msgs[0]
    assert not win._vs_start_busy
