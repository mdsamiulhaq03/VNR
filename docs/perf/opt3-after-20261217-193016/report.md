# Voice pipeline baseline — 2026-12-17 19:30

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`, **no next lines sent** (nothing made ahead)
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 1.5 | 0.4 / 2.8 |
| queue.say → speech thread takes it | 1.2 | 0.6 / 1.5 |
| clean, shape, split, voice lookup | 118 | 0.1 / 2.7 |
| first request's audio ready (any source) | 2,944 | 1,564 / 2,007 |
| …waiting for the request slot | 0.0 | 0.0 / 0.0 |
| …HTTP round trip | 1,530 | 1,569 / 1,979 |
| …VoiceStudio's own time | 1,500 | 1,563 / 1,969 |
| …HTTP minus server | 30 | 2.6 / 10 |
| decode, effects, split, enqueue | 159 | 0.3 / 5.4 |
| enqueued → first frame played | 24 | 6.4 / 18 |
| **hook packet → audio** | 3,249 | 1,578 / 2,022 |
| queue.say → UI work done (prefetch starts) | 33 | 11 / 46 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 14% |
| …joined a prefetch still running | 0% |
| …made when needed | 86% |
| silence between lines beyond the pause (median / p95) | 1,640 / 2,660 |
| requests: line / next-line / quiet-time | 30 / 0 / 1 |
| requests dropped before sending | 0 |
| request round trip (median / p95) | 1,560 / 2,433 |
| VoiceStudio time (median / p95, matched) | 1,562 / 2,437 (31) |
| ms per character | 46 / 130 |
| health checks (count, median, max ms) | 18, 2.4, 173 |
| queue stats | hit 4, made 30 |
| saved-clip hits / misses | 0 / 30 |
| model loads seen in VoiceStudio's log | 1 |
| VN Reader start (window built) | 2,977 |
| VN Reader CPU % (median / p95 / max) | 0.5 / 12 / 22 |
| VN Reader RAM MB (median / p95 / max) | 311 / 311 / 326 |
| GPU util % (median / p95 / max) | 10 / 82 / 100 |
| VRAM used MB (median / p95 / max) | 5,788 / 5,960 / 5,993 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 11 / 41 / 64 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 19 / 20 |

## The line after the break (line 11: model unloaded, then 45.0 s away)

| run | game line → voice | first request's audio | model re-warmed in the break |
|---|---|---|---|
| 1·warm | 1,797 | 1,789 | 6.2 s |

## How each line got its voice

- **1·warm**: M M M M M M M M M M M M M M R M M M R M M M M R M M M R M M

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
