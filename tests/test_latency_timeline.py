"""Each spoken line has a correlation number and a step-by-step timeline."""
import time

from app import diagnostics, latency
from app.speech_queue import Line, SpeechQueue
from tests.fakes import FakeVoiceStudio


def _fresh(monkeypatch):
    got = []
    monkeypatch.setattr(latency, "on_result", lambda total, text: got.append(text))
    monkeypatch.setattr(latency, "_ensure_writer", lambda: None)
    while not latency._out.empty():
        latency._out.get_nowait()
    return got


def test_each_trace_gets_the_next_number_and_it_is_in_the_log_line(monkeypatch):
    _fresh(monkeypatch)
    latency.changed()
    a = latency.current_id()
    latency.speak("One.")
    latency.audio_started()
    first = latency._out.get_nowait()
    latency.changed()
    assert latency.current_id() == a + 1
    latency.speak("Two.")
    latency.audio_started()
    second = latency._out.get_nowait()
    assert f"#{a} " in first and f"#{a + 1} " in second


def test_the_queue_marks_queue_and_mood_between_speak_and_voice(monkeypatch):
    _fresh(monkeypatch)

    class P:
        def enqueue_bytes(self, *a, **k):
            latency.audio_started()          # (the real player does this from its callback)

        def stop(self):
            pass
    q = SpeechQueue(FakeVoiceStudio(), None, P())
    latency.changed()
    latency.mark("speaker")
    latency.speak("Why would you do that?!")
    q.say(Line("G", "Mila", "Why would you do that?!"))
    end = time.time() + 5
    while latency._out.empty() and time.time() < end:
        time.sleep(0.01)
    q.shutdown()
    line = latency._out.get_nowait()
    order = [s for s, _t, _n in diagnostics.stages_of(line[line.index("s  ") + 3:])]
    assert order == ["speaker", "speak", "queue", "mood", "voice", "audio"], line


# ---- the report -------------------------------------------------------------------------
LOG = [
    "10:00:01  1.00s  #1  hook 0.00 | speaker 0.01 | speak 0.02 | queue 0.03 | mood 0.04 (sad) "
    "| voice 0.90 (made now) | audio 1.00  'Secret dialogue here.'",
    "10:00:09  0.30s  #2  hook 0.00 | speaker 0.01 | speak 0.02 | queue 0.03 | mood 0.04 "
    "| voice 0.20 (ready) | audio 0.30  \"It's private\"",
    "10:00:20  2.50s  #3  ocr1 0.30 | confirmed 0.60 | speaker 0.61 | speak 0.62 | queue 0.63 | "
    "mood 0.64 | voice 2.40 (made now) | audio 2.50  'More text'",
    "10:00:30  0.40s  old line without a number  | audio 0.40  'x'",
]


def test_stages_come_from_the_line_and_never_include_the_text():
    st = diagnostics.stages_of(diagnostics.LAT_RE.match(LOG[0]).group(3))
    assert [s for s, _t, _n in st] == ["hook", "speaker", "speak", "queue", "mood", "voice",
                                        "audio"]
    assert st[4][2] == "sad" and st[5][2] == "made now"
    steps = dict(diagnostics.stage_steps(st))
    assert abs(steps["voice"] - 0.86) < 1e-6 and abs(steps["audio"] - 0.10) < 1e-6


def test_the_report_shows_where_the_time_goes_and_the_slowest_lines():
    lat = diagnostics.latency_stats(LOG)
    assert lat["lines"] == 4
    assert lat["stages"]["voice"]["n"] == 3
    assert lat["stages"]["voice"]["p90"] >= 1.7
    assert [t for t, _d in lat["slowest"]][:2] == [2.5, 1.0]
    text = diagnostics.stats_text(lat, diagnostics.app_log_stats([]))
    assert "Where the time goes" in text and "voice" in text
    assert "Slowest lines" in text and "#3 " in text
    for secret in ("Secret dialogue", "private", "More text"):
        assert secret not in text


def test_old_logs_without_ids_or_stages_still_work():
    lat = diagnostics.latency_stats(["10:00:30  0.40s  hook 0.00 | voice 0.30 (ready) | "
                                     "audio 0.40  'x'"])
    assert lat["lines"] == 1 and lat["by_path"]["hook"]["kinds"]["ready"][0] == 1
    assert diagnostics.latency_stats([])["stages"] == {}
