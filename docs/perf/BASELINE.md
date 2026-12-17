# Voice pipeline: Phase 0 baseline (2026-12-17)

Measured with `tools/voice_bench.py` (`VNR_PROFILE=1`). The full tables are in:
- `baseline-20261217-184200/report.md`: 5 runs, at a normal reading pace (1.0 s pause after each line).
- `fast-reader-20261217-185154/report.md`: a fast reader (0.2 s pause).
- `heard-fast-20261217-185332/report.md`: the "heard before → faster" policy.

**Setup**
- Machine: Ryzen 5 5600X and RTX 3060 Ti (8 GB).
- VoiceStudio 0.6.1, running OmniVoice on CUDA.
- VN Reader settings: Best quality with quick start, prepare ahead on, speed 1.45.
- 30 fixed lines read by 3 characters and the narrator, with 4 repeated lines.
- Times are ms, given as median / p95.

## Results

| | cold model | warm model, empty cache | cached |
|---|---|---|---|
| **First line: game line → voice** | **8,414** | **2,502 / 2,757** (2 runs) | 154–163 |
| …of which waiting for the request slot | (part of it) | **1,252 / 1,531** | – |
| …of which VoiceStudio's own time | (includes the model load) | 1,078–1,109 | – |
| …of which prep (`/health` and voice lookup) | 82 | 88–89 | 99–103 |
| **Lines 2–30: game line → voice** | 14 / 30 | 12 / 22–29 | 11–12 / 22–23 |
| Lines 2–30 ready before they were needed | 100% | 100% | 100% |
| GPU requests per run (line / next line / quiet time) | 1 / 1 / 28 | 1 / 1 / 28 | **0** (no inference) |
| VoiceStudio time per request | 1,164 / 3,187 | 1,039–1,313 / 2,312–2,336 | – |
| ms per character | 35 / 362 | 31–38 / 118–143 | – |

**Other scenarios**
- Fast reader (0.2 s pause): lines 2–30 are still 100% ready. The first line takes 4,125 ms, of which 1,309 is waiting for the slot.
- Heard-before "faster": **86% ready**, which is below the 90% target. All 4 repeated lines are generated when needed, and lines 2–30 have a p95 of **1,651**.

**Stages that are not bottlenecks** (lines 2–30, median / p95)
- Hook packet → `queue.say`: 0.4 / 2.7
- Handover to the speech thread: 0.5 / 1.6
- Prep: 0.1 / 3
- Decode, effects, split and enqueue: 1–3 / 2–27
- Enqueue → first frame: 8 / 15–20
- HTTP overhead beyond the server's own time: ~0–3
- UI work before the prefetch starts: 11 / 14–32

**Resources**
- VN Reader: CPU median 0.3–0.7% (max 19%), RAM about 228 MB (318 MB in the cold run).
- GPU: 100% only while generating; the median is 2–6%.
- VRAM: about 4.9 of 8 GB in use.
- System CPU p95: 37–51% while generating.

## Bottlenecks, ranked by measured cost
1. **The model unloads when VoiceStudio is idle.** The first line after 15 idle minutes takes **8.4 s instead of 2.5 s** (about 6 s of model load). VoiceStudio's log shows this happening 8 times today in real use.
2. **The first line waits behind a background request: 1.25–1.53 s.** The line's own request spends ~85 ms on prep. In that time a quiet-time request for one of the following lines takes the single request slot, so the line waits for a whole generation. This hits every line that wasn't predicted: the first line, a line after a menu choice, after a rollback, or with OCR and no hook.
3. **Heard-before "faster" prefetches go unused.** `prefetch` leaves out `speed_mult` (`speech_queue.py:568` vs `:311`), so the key never matches the line's key. The line is then generated again, which costs about 1.65 s per repeated line and drops readiness to 86%.
4. **A synchronous `/health` check on the speech thread**, within the ~85–100 ms of first-line prep (the first check takes 110–124 ms).
5. **Inference itself**: about 1.1 s per short request and 2.3–3.2 s at p95 for long ones, with the GPU at 100% and one job at a time. Prefetching hides this for predicted lines, so it only costs time on unpredicted lines.

## Not covered yet
- The OCR path, with no next lines.
- Choices and menus (the hook stops looking ahead at a menu).
- Skipping and rollback.
- A one-hour session (Phase 5).
- An A/B quality check (no quality-affecting change has been made yet).
