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
