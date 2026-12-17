# Voice pipeline baseline — 2026-12-17 19:00

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `fast`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 1.5 | 0.5 / 2.8 |
| queue.say → speech thread takes it | 1.2 | 0.6 / 1.9 |
| clean, shape, split, voice lookup | 86 | 0.1 / 6.9 |
| first request's audio ready (any source) | 4,618 | 0.8 / 1.9 |
| …waiting for the request slot | 1,110 | – / – |
| …HTTP round trip | 2,664 | – / – |
| …VoiceStudio's own time | 2,593 | – / – |
| …HTTP minus server | 71 | – / – |
| decode, effects, split, enqueue | 43 | 1.3 / 11 |
| enqueued → first frame played | 34 | 8.1 / 12 |
| **hook packet → audio** | 4,785 | 14 / 27 |
| queue.say → UI work done (prefetch starts) | 27 | 11 / 43 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 100% |
| …joined a prefetch still running | 0% |
| …made when needed | 0% |
| silence between lines beyond the pause (median / p95) | 65 / 120 |
| requests: line / next-line / quiet-time | 1 / 1 / 32 |
| requests dropped before sending | 4 |
| request round trip (median / p95) | 1,219 / 2,905 |
| VoiceStudio time (median / p95, matched) | 1,218 / 2,907 (34) |
| ms per character | 41 / 154 |
| health checks (count, median, max ms) | 11, 3.0, 27 |
| queue stats | hit 33, joined 8, made 1, prefetch_hit 101, prefetch_made 37 |
| saved-clip hits / misses | 0 / 38 |
| model loads seen in VoiceStudio's log | 0 |
| VN Reader start (window built) | 3,139 |
| VN Reader CPU % (median / p95 / max) | 0.6 / 14 / 18 |
| VN Reader RAM MB (median / p95 / max) | 309 / 317 / 417 |
| GPU util % (median / p95 / max) | 14 / 93 / 100 |
| VRAM used MB (median / p95 / max) | 5,653 / 5,681 / 5,686 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 27 / 50 / 57 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 19 / 19 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R R R R R R R R R R R R R R R R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
