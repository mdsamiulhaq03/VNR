# Voice pipeline baseline — 2026-12-17 18:42

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·cold first | 1·cold warm | 2·warm first | 2·warm warm | 3·cached first | 3·cached warm | 4·warm first | 4·warm warm | 5·cached first | 5·cached warm |
|---|---|---|---|---|---|---|---|---|---|---|
| hook packet → queue.say (UI thread) | 1.9 | 0.4 / 2.7 | 1.6 | 0.4 / 2.8 | 1.6 | 0.4 / 2.6 | 1.5 | 0.4 / 2.6 | 1.6 | 0.4 / 2.6 |
| queue.say → speech thread takes it | 1.2 | 0.5 / 1.5 | 0.2 | 0.5 / 1.6 | 0.2 | 0.5 / 1.5 | 0.2 | 0.5 / 1.5 | 0.2 | 0.5 / 1.7 |
| clean, shape, split, voice lookup | 82 | 0.1 / 0.2 | 89 | 0.1 / 2.6 | 103 | 0.1 / 0.3 | 88 | 0.1 / 2.8 | 99 | 0.1 / 3.4 |
| first request's audio ready (any source) | 8,274 | 0.7 / 1.1 | 2,361 | 0.8 / 1.1 | 9.4 | 0.8 / 1.0 | 2,622 | 0.8 / 1.1 | 6.0 | 0.7 / 1.0 |
| …waiting for the request slot | – | – / – | 1,252 | – / – | – | – / – | 1,531 | – / – | – | – / – |
| …HTTP round trip | – | – / – | 1,099 | – / – | – | – / – | 1,081 | – / – | – | – / – |
| …VoiceStudio's own time | – | – / – | 1,109 | – / – | – | – / – | 1,078 | – / – | – | – / – |
| …HTTP minus server | – | – / – | -10 | – / – | – | – / – | 2.6 | – / – | – | – / – |
| decode, effects, split, enqueue | 18 | 2.6 / 27 | 11 | 1.0 / 2.3 | 9.3 | 0.9 / 2.4 | 10 | 1.0 / 3.3 | 13 | 1.2 / 2.4 |
| enqueued → first frame played | 33 | 8.1 / 17 | 37 | 8.0 / 15 | 36 | 8.8 / 17 | 34 | 8.3 / 20 | 32 | 7.6 / 16 |
| **hook packet → audio** | 8,414 | 14 / 30 | 2,502 | 12 / 22 | 163 | 12 / 23 | 2,757 | 12 / 29 | 154 | 11 / 22 |
| queue.say → UI work done (prefetch starts) | 24 | 11 / 32 | 25 | 11 / 14 | 26 | 11 / 16 | 26 | 11 / 14 | 26 | 11 / 15 |

## Per run

| | 1·cold | 2·warm | 3·cached | 4·warm | 5·cached |
|---|---|---|---|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 | 30 / 0 / 0 | 30 / 0 / 0 | 30 / 0 / 0 | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% | 100% | 100% | 100% | 100% |
| …joined a prefetch still running | 0% | 0% | 0% | 0% | 0% |
| …made when needed | 0% | 0% | 0% | 0% | 0% |
| silence between lines beyond the pause (median / p95) | 60 / 135 | 70 / 120 | 70 / 140 | 70 / 120 | 70 / 120 |
| requests: line / next-line / quiet-time | 1 / 1 / 28 | 1 / 1 / 28 | 0 / 0 / 0 | 1 / 1 / 28 | 0 / 0 / 0 |
| requests dropped before sending | 0 | 0 | 0 | 0 | 0 |
| request round trip (median / p95) | 1,168 / 3,188 | 1,314 / 2,315 | – / – | 1,043 / 2,336 | – / – |
| VoiceStudio time (median / p95, matched) | 1,164 / 3,187 (30) | 1,313 / 2,312 (30) | – / – (0) | 1,039 / 2,328 (30) | – / – (0) |
| ms per character | 35 / 362 | 38 / 143 | – / – | 31 / 118 | – / – |
| health checks (count, median, max ms) | 12, 16, 124 | 11, 2.5, 109 | 10, 13, 115 | 11, 2.6, 112 | 12, 16, 30 |
| queue stats | hit 33, joined 4, made 2, prefetch_hit 113, prefetch_made 29 | hit 33, joined 3, made 1, prefetch_hit 113, prefetch_made 29 | disk_hit 30, hit 33, made 1, prefetch_hit 113, prefetch_made 29 | hit 33, joined 1, made 1, prefetch_hit 113, prefetch_made 29 | disk_hit 30, hit 33, made 1, prefetch_hit 113, prefetch_made 29 |
| saved-clip hits / misses | 0 / 30 | 0 / 30 | 30 / 0 | 0 / 30 | 30 / 0 |
| model loads seen in VoiceStudio's log | 1 | 0 | 0 | 0 | 0 |
| VN Reader start (window built) | 2,196 | 2,244 | 2,173 | 2,285 | 2,241 |
| VN Reader CPU % (median / p95 / max) | 0.7 / 13 / 19 | 0.3 / 1.9 / 8.0 | 0.3 / 1.3 / 7.6 | 0.3 / 1.5 / 7.8 | 0.3 / 1.4 / 7.4 |
| VN Reader RAM MB (median / p95 / max) | 318 / 327 / 369 | 227 / 228 / 228 | 226 / 226 / 226 | 228 / 229 / 229 | 228 / 229 / 229 |
| GPU util % (median / p95 / max) | 4.0 / 75 / 100 | 5.5 / 94 / 100 | 4.0 / 28 / 37 | 2.0 / 97 / 100 | 6.0 / 33 / 66 |
| VRAM used MB (median / p95 / max) | 4,915 / 4,940 / 4,986 | 4,933 / 4,943 / 4,945 | 4,943 / 4,947 / 4,954 | 4,942 / 4,942 / 4,942 | 4,939 / 4,977 / 5,077 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 15 / 51 / 57 | 12 / 37 / 49 | 4.7 / 11 / 18 | 8.3 / 38 / 50 | 8.3 / 20 / 31 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 18 / 18 / 18 | 18 / 18 / 18 | 18 / 18 / 18 | 18 / 18 / 18 | 18 / 18 / 18 |

## How each line got its voice

- **1·cold**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **2·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **3·cached**: R R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **4·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R
- **5·cached**: R R R R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
