# Voice pipeline baseline — 2026-12-17 19:02

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 1.4 | 0.5 / 2.6 |
| queue.say → speech thread takes it | 1.2 | 0.5 / 1.5 |
| clean, shape, split, voice lookup | 93 | 0.1 / 2.7 |
| first request's audio ready (any source) | 3,056 | 0.8 / 1.3 |
| …waiting for the request slot | 926 | – / – |
| …HTTP round trip | 1,256 | – / – |
| …VoiceStudio's own time | 1,141 | – / – |
| …HTTP minus server | 115 | – / – |
| decode, effects, split, enqueue | 415 | 1.1 / 8.8 |
| enqueued → first frame played | 0.7 | 8.0 / 18 |
| **hook packet → audio** | 3,570 | 13 / 26 |
| queue.say → UI work done (prefetch starts) | 30 | 11 / 47 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% |
| …joined a prefetch still running | 0% |
| …made when needed | 0% |
| silence between lines beyond the pause (median / p95) | 70 / 130 |
| requests: line / next-line / quiet-time | 1 / 1 / 28 |
| requests dropped before sending | 0 |
| request round trip (median / p95) | 1,084 / 2,418 |
| VoiceStudio time (median / p95, matched) | 1,086 / 2,407 (30) |
| ms per character | 33 / 91 |
| health checks (count, median, max ms) | 10, 2.5, 120 |
| queue stats | hit 33, joined 2, made 1, prefetch_hit 113, prefetch_made 29 |
| saved-clip hits / misses | 0 / 30 |
| model loads seen in VoiceStudio's log | 0 |
| VN Reader start (window built) | 2,343 |
| VN Reader CPU % (median / p95 / max) | 0.6 / 13 / 18 |
| VN Reader RAM MB (median / p95 / max) | 308 / 318 / 390 |
| GPU util % (median / p95 / max) | 7.5 / 74 / 100 |
| VRAM used MB (median / p95 / max) | 5,660 / 5,662 / 5,667 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 15 / 42 / 66 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 18 / 19 / 19 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
