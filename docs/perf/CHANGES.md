# Voice pipeline optimizations, one at a time

Each change is measured with `tools/voice_bench.py` against `BASELINE.md` (same script and settings, one warm run). Times are in ms, as median / p95.

## 1. Lines made ahead use the line's own pace (heard before → faster)

**Problem.** `SpeechQueue.prefetch` left out `line.speed_mult`, and the lines made ahead were always built at 1.0. A line read faster because it was heard before therefore never found its voice made ahead, and was generated again when it came up.

**Change** (no behaviour change for any other line):
- `app/speech_queue.py` (`prefetch`): the speed now includes `line.speed_mult`, the same as `_run`.
- `app/ui/window/reading.py`:
  - `_ahead_from_hook` and `_ahead_line` give each line made ahead the pace `_show_and_speak` will choose for it.
  - The new `_ahead_speed` uses `_heard_policy_for` with the same speaker name, normalised line id (`script_id`) and text hash.
- Tests: two new ones in `tests/test_prepare_ahead.py`.

**Before and after** ("heard before → faster", 30 lines, 4 of them repeated):

| | before (`heard-fast-20261217-185332`) | after (`opt1-heard-fast-20261217-190041`) |
|---|---|---|
| Lines 2–30 ready before needed | **86%** | **100%** |
| Lines 2–30, game line → voice | 13 / **1,651** | 14 / **27** |
| Generated when needed | 4 lines (~1.65 s each) | 0 |
| GPU requests (line / next / quiet) | 5 / 1 / 28 = 34 | 1 / 1 / 32 = 34 (same total) |

**Regression check** (normal policy, `opt1-read-20261217-190242`):
- Lines 2–30 are still 100% ready, at 13 / 26 (baseline: 12 / 22–29).
- Requests are the same as before: 1 / 1 / 28.

**Not changed by this step.** The first line still takes 2.5–4.8 s from run to run (3,570 here), because it waits 0.9–1.5 s behind a background request. That is step 2.

## 2. The line being read goes before the guesses about the next lines

**Problem.** A line spends ~85–100 ms being prepared on the speech thread before its request reaches the VoiceStudio client. Most of that is the first import of `app.audio.effects`, about 75 ms. Meanwhile the UI thread has already started the next lines' guesses. One of them takes the single request slot, and the line waits a whole generation for it: 1,252–1,531 ms in the baseline.

**Change**
- `app/tts/voicestudio.py`: added `line_coming()`. While a line is being prepared, next-line and quiet-time requests wait as if the line's request were already queued. A guess the line itself is waiting for still goes, because it is urgent.
- `app/speech_queue.py`: the per-line body of `_run` moved unchanged into `_say_line`. `_run` holds `line_coming()` from taking the line until its first request is made (or until there is nothing to say).
- Tests: three new ones in `tests/test_prepare_ahead.py`. The end-to-end one fails without the change; the guess overtakes the line.

**Before and after** (warm model, empty cache, first line of the session):

| | before (baseline runs) | after (`opt2-line-first-20261217-191425`, 3 runs) |
|---|---|---|
| Waiting for the request slot | 1,252 / 1,531 / 1,309 / 926 | **0 / 0 / 0** |
| First line: game line → voice | 2,502 / 2,757 / 3,570 / 4,125 / 4,785 | **1,656 / 2,201 / 1,773** |
| Lines 2–30 ready before needed | 100% | 100% / 100% / 97% (one line joined a guess still running) |
| Lines 2–30, game line → voice | 12 / 22–29 | 13–15 / 23–25 |

**Seen while measuring (not caused by this change)**
- The line's own first request now takes 1,500–1,889 ms on the server, against ~1,100 ms in the baseline for the same text. In the baseline a guess ran first after the idle gap between runs. Likely cause, not verified: GPU warm-up after idle, which the guess used to absorb.
- VoiceStudio unloaded its model **during** run 1 (19:14:39, with requests every ~2 s) and reloaded it in about 6 s. Its "idle" timeout fires during active use; earlier reloads were ~15 minutes apart. This is relevant to step 3.

## 3. VoiceStudio's model is loaded again while you read, not when a line needs it

**Problem (found while measuring step 2).** VoiceStudio refreshes its "last used" clock only in `get_model()`. Its speech route reuses the model it already has loaded and never calls that (`tts_backend.py` `_ensure_loaded`). So the model unloads **~15 minutes after it was loaded, even while in use**: its log shows reloads ~15 minutes apart all day, including one in the middle of a benchmark run. A reload takes ~6 s. Lines made ahead hide it. Lines that aren't made ahead pay for it: the first line after a break, a line after a menu choice, and every OCR line.

**Change** (VN Reader only; VoiceStudio untouched, as agreed):
- `app/tts/voicestudio.py`:
  - `model_loaded()`: `GET /model/loaded`, with no GPU work and without taking the request slot.
  - `warm()`: one tiny quiet-time request (4 steps, the audio thrown away). A line's own request still goes first.
- `app/ui/main_window.py`: `_keep_voice_warm` runs every 30 s while reading, and once when reading starts, on a background thread. It does nothing when the voices are Windows voices or VoiceStudio is offline.
- Tests: `tests/test_keep_warm.py` (3).
- Benchmark: `--no-next`, `--unload-at N` and `--break-s S` simulate a reading break during which the model is unloaded, with no lines made ahead.

**Before and after** (no next lines, model unloaded before line 11, then a 45 s break):

| | before (`opt3-before-20261217-192644`) | after (`opt3-after-20261217-193016`) |
|---|---|---|
| Line 11 (after the break): game line → voice | **7,684** | **1,797** |
| Re-warmed during the break | no | yes (6.2 s, while away) |
| Other lines: game line → voice (median) | 1,603 | 1,578 |
| Waiting for the request slot | 0 | 0 |
| Extra requests | – | 1 quiet-time request (the warm-up) |

**Cost.** While reading is on, the model stays in VoiceStudio's memory (~2 GB VRAM), because it is re-loaded each time VoiceStudio drops it. That costs one 4-step request about every 15 minutes. When reading is off, VoiceStudio unloads the model as it did before.
