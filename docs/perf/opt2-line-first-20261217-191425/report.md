# Voice pipeline baseline — 2026-12-17 19:14

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm | 2·warm first | 2·warm warm | 3·warm first | 3·warm warm |
|---|---|---|---|---|---|---|
| hook packet → queue.say (UI thread) | 1.5 | 0.5 / 3.3 | 1.1 | 0.5 / 2.8 | 1.2 | 0.5 / 2.8 |
| queue.say → speech thread takes it | 1.2 | 0.6 / 1.9 | 0.2 | 0.6 / 1.9 | 0.2 | 0.6 / 1.5 |
| clean, shape, split, voice lookup | 94 | 0.1 / 3.2 | 93 | 0.1 / 0.2 | 93 | 0.1 / 2.6 |
| first request's audio ready (any source) | 1,510 | 0.9 / 1.7 | 2,033 | 0.8 / 1.1 | 1,620 | 0.8 / 2.0 |
| …waiting for the request slot | 0.0 | – / – | 0.0 | – / – | 0.0 | – / – |
| …HTTP round trip | 1,500 | – / – | 1,889 | – / – | 1,610 | – / – |
| …VoiceStudio's own time | 1,500 | – / – | 1,875 | – / – | 1,609 | – / – |
| …HTTP minus server | 0.3 | – / – | 14 | – / – | 1.0 | – / – |
| decode, effects, split, enqueue | 13 | 1.4 / 11 | 40 | 1.2 / 3.6 | 12 | 1.1 / 3.7 |
| enqueued → first frame played | 34 | 9.3 / 19 | 33 | 8.9 / 16 | 44 | 8.3 / 14 |
| **hook packet → audio** | 1,656 | 15 / 23 | 2,201 | 13 / 24 | 1,773 | 13 / 25 |
| queue.say → UI work done (prefetch starts) | 28 | 13 / 57 | 28 | 12 / 17 | 28 | 11 / 18 |

## Per run

| | 1·warm | 2·warm | 3·warm |
|---|---|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 | 30 / 0 / 0 | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% | 100% | 97% |
| …joined a prefetch still running | 0% | 0% | 3% |
| …made when needed | 0% | 0% | 0% |
| silence between lines beyond the pause (median / p95) | 75 / 120 | 50 / 140 | 57 / 120 |
| requests: line / next-line / quiet-time | 1 / 2 / 27 | 1 / 2 / 27 | 1 / 2 / 27 |
| requests dropped before sending | 3 | 1 | 3 |
| request round trip (median / p95) | 1,576 / 2,672 | 1,546 / 2,531 | 1,605 / 2,647 |
| VoiceStudio time (median / p95, matched) | 1,578 / 2,672 (30) | 1,547 / 2,531 (30) | 1,602 / 2,640 (30) |
| ms per character | 47 / 143 | 43 / 137 | 48 / 131 |
| health checks (count, median, max ms) | 11, 3.2, 121 | 11, 3.7, 129 | 11, 3.1, 144 |
| queue stats | hit 33, joined 12, made 1, prefetch_hit 108, prefetch_made 32 | hit 33, joined 8, made 1, prefetch_hit 111, prefetch_made 30 | hit 33, joined 9, made 1, prefetch_hit 110, prefetch_made 32 |
| saved-clip hits / misses | 0 / 33 | 0 / 31 | 0 / 33 |
| model loads seen in VoiceStudio's log | 1 | 0 | 0 |
| VN Reader start (window built) | 2,807 | 2,471 | 2,478 |
| VN Reader CPU % (median / p95 / max) | 0.8 / 13 / 21 | 0.6 / 1.9 / 8.3 | 0.5 / 2.1 / 8.2 |
| VN Reader RAM MB (median / p95 / max) | 312 / 318 / 334 | 231 / 232 / 232 | 230 / 231 / 231 |
| GPU util % (median / p95 / max) | 28 / 72 / 100 | 22 / 63 / 99 | 23 / 60 / 100 |
| VRAM used MB (median / p95 / max) | 5,856 / 6,065 / 6,092 | 5,857 / 6,019 / 6,025 | 5,816 / 5,909 / 5,958 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 30 / 60 / 88 | 24 / 47 / 54 | 17 / 41 / 48 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 19 / 19 | 19 / 19 / 19 | 19 / 19 / 19 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **2·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **3·warm**: M R W R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
