# Voice pipeline baseline — 2026-12-17 18:51

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 0.2 s, heard-before policy `read`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 2.0 | 0.4 / 3.1 |
| queue.say → speech thread takes it | 1.5 | 0.5 / 1.5 |
| clean, shape, split, voice lookup | 82 | 0.1 / 4.3 |
| first request's audio ready (any source) | 3,848 | 0.8 / 1.2 |
| …waiting for the request slot | 1,309 | – / – |
| …HTTP round trip | 1,606 | – / – |
| …VoiceStudio's own time | 1,422 | – / – |
| …HTTP minus server | 184 | – / – |
| decode, effects, split, enqueue | 97 | 1.5 / 15 |
| enqueued → first frame played | 92 | 8.1 / 15 |
| **hook packet → audio** | 4,125 | 13 / 27 |
| queue.say → UI work done (prefetch starts) | 24 | 12 / 52 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% |
| …joined a prefetch still running | 0% |
| …made when needed | 0% |
| silence between lines beyond the pause (median / p95) | 80 / 136 |
| requests: line / next-line / quiet-time | 1 / 1 / 28 |
| requests dropped before sending | 3 |
| request round trip (median / p95) | 1,355 / 2,617 |
| VoiceStudio time (median / p95, matched) | 1,360 / 2,609 (30) |
| ms per character | 40 / 172 |
| health checks (count, median, max ms) | 10, 5.2, 119 |
| queue stats | hit 33, joined 16, made 1, prefetch_hit 108, prefetch_made 32 |
| saved-clip hits / misses | 0 / 33 |
| model loads seen in VoiceStudio's log | 0 |
| VN Reader start (window built) | 2,271 |
| VN Reader CPU % (median / p95 / max) | 0.9 / 15 / 19 |
| VN Reader RAM MB (median / p95 / max) | 316 / 324 / 441 |
| GPU util % (median / p95 / max) | 16 / 79 / 100 |
| VRAM used MB (median / p95 / max) | 4,898 / 4,943 / 4,962 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 32 / 54 / 59 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 18 / 18 / 18 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
