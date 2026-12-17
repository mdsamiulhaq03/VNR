# Voice pipeline baseline — 2026-12-17 19:26

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `read`, **no next lines sent** (nothing made ahead)
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 1.5 | 0.5 / 2.8 |
| queue.say → speech thread takes it | 2.1 | 0.5 / 1.7 |
| clean, shape, split, voice lookup | 116 | 0.1 / 2.6 |
| first request's audio ready (any source) | 3,221 | 1,584 / 2,541 |
| …waiting for the request slot | 0.0 | 0.0 / 0.0 |
| …HTTP round trip | 1,747 | 1,611 / 2,524 |
| …VoiceStudio's own time | 1,734 | 1,609 / 2,515 |
| …HTTP minus server | 13 | 1.7 / 17 |
| decode, effects, split, enqueue | 340 | 0.3 / 8.4 |
| enqueued → first frame played | 33 | 7.1 / 17 |
| **hook packet → audio** | 3,715 | 1,603 / 2,548 |
| queue.say → UI work done (prefetch starts) | 35 | 11 / 35 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 14% |
| …joined a prefetch still running | 0% |
| …made when needed | 86% |
| silence between lines beyond the pause (median / p95) | 1,680 / 2,640 |
| requests: line / next-line / quiet-time | 30 / 0 / 0 |
| requests dropped before sending | 0 |
| request round trip (median / p95) | 1,602 / 2,647 |
| VoiceStudio time (median / p95, matched) | 1,601 / 2,640 (30) |
| ms per character | 49 / 137 |
| health checks (count, median, max ms) | 19, 2.5, 154 |
| queue stats | hit 4, made 30 |
| saved-clip hits / misses | 0 / 30 |
| model loads seen in VoiceStudio's log | 1 |
| VN Reader start (window built) | 3,168 |
| VN Reader CPU % (median / p95 / max) | 0.5 / 12 / 22 |
| VN Reader RAM MB (median / p95 / max) | 306 / 308 / 389 |
| GPU util % (median / p95 / max) | 12 / 57 / 100 |
| VRAM used MB (median / p95 / max) | 5,820 / 5,938 / 5,992 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 15 / 43 / 60 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 19 / 20 |

## The line after the break (line 11: model unloaded, then 45.0 s away)

| run | game line → voice | first request's audio | model re-warmed in the break |
|---|---|---|---|
| 1·warm | 7,684 | 7,678 | no |

## How each line got its voice

- **1·warm**: M M M M M M M M M M M M M M R M M M R M M M M R M M M R M M

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
