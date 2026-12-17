# Voice pipeline baseline — 2026-12-17 19:37

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm | 2·warm first | 2·warm warm | 3·warm first | 3·warm warm |
|---|---|---|---|---|---|---|
| hook packet → queue.say (UI thread) | 1.3 | 0.5 / 2.8 | 1.2 | 0.5 / 2.8 | 1.1 | 0.5 / 2.7 |
| queue.say → speech thread takes it | 1.6 | 0.6 / 1.4 | 0.2 | 0.6 / 1.4 | 0.2 | 0.5 / 1.4 |
| clean, shape, split, voice lookup | 0.9 | 0.1 / 3.2 | 1.2 | 0.1 / 2.6 | 0.9 | 0.1 / 0.2 |
| first request's audio ready (any source) | 1,449 | 0.8 / 1.5 | 1,976 | 0.8 / 2.2 | 2,005 | 0.8 / 1.6 |
| …waiting for the request slot | 0.0 | – / – | 0.0 | – / – | 0.0 | – / – |
| …HTTP round trip | 1,440 | – / – | 1,908 | – / – | 1,939 | – / – |
| …VoiceStudio's own time | 1,437 | – / – | 1,859 | – / – | 1,875 | – / – |
| …HTTP minus server | 2.9 | – / – | 49 | – / – | 64 | – / – |
| decode, effects, split, enqueue | 12 | 1.2 / 8.6 | 13 | 1.1 / 4.7 | 44 | 0.9 / 3.1 |
| enqueued → first frame played | 32 | 6.5 / 13 | 40 | 7.5 / 14 | 26 | 6.1 / 13 |
| **hook packet → audio** | 1,497 | 13 / 19 | 2,034 | 12 / 28 | 2,080 | 10 / 18 |
| queue.say → UI work done (prefetch starts) | 26 | 12 / 42 | 35 | 11 / 19 | 34 | 11 / 16 |

## Per run

| | 1·warm | 2·warm | 3·warm |
|---|---|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 | 30 / 0 / 0 | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% | 97% | 97% |
| …joined a prefetch still running | 0% | 3% | 3% |
| …made when needed | 0% | 0% | 0% |
| silence between lines beyond the pause (median / p95) | 73 / 124 | 80 / 120 | 80 / 130 |
| requests: line / next-line / quiet-time | 1 / 1 / 28 | 1 / 2 / 27 | 1 / 2 / 27 |
| requests dropped before sending | 1 | 3 | 3 |
| request round trip (median / p95) | 1,558 / 2,533 | 1,593 / 2,470 | 1,579 / 2,540 |
| VoiceStudio time (median / p95, matched) | 1,554 / 2,531 (30) | 1,586 / 2,453 (30) | 1,578 / 2,531 (30) |
| ms per character | 48 / 120 | 47 / 141 | 46 / 136 |
| health checks (count, median, max ms) | 10, 3.9, 120 | 10, 3.3, 127 | 10, 3.4, 110 |
| queue stats | hit 33, joined 8, made 1, prefetch_hit 112, prefetch_made 30 | hit 33, joined 8, made 1, prefetch_hit 110, prefetch_made 32 | hit 33, joined 7, made 1, prefetch_hit 110, prefetch_made 32 |
| saved-clip hits / misses | 0 / 31 | 0 / 33 | 0 / 33 |
| model loads seen in VoiceStudio's log | 0 | 0 | 0 |
| VN Reader start (window built) | 2,321 | 2,383 | 2,316 |
| VN Reader CPU % (median / p95 / max) | 0.6 / 13 / 19 | 0.5 / 1.8 / 8.4 | 0.6 / 1.9 / 8.2 |
| VN Reader RAM MB (median / p95 / max) | 313 / 323 / 410 | 233 / 234 / 234 | 231 / 232 / 232 |
| GPU util % (median / p95 / max) | 14 / 55 / 98 | 11 / 57 / 100 | 8.0 / 69 / 100 |
| VRAM used MB (median / p95 / max) | 5,819 / 5,840 / 5,840 | 5,843 / 5,866 / 5,874 | 5,842 / 5,850 / 5,854 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 18 / 45 / 57 | 15 / 44 / 91 | 18 / 40 / 50 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 19 / 19 | 19 / 19 / 19 | 19 / 19 / 19 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **2·warm**: M R W R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **3·warm**: M R W R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
