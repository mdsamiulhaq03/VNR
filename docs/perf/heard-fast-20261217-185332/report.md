# Voice pipeline baseline — 2026-12-17 18:53

- Machine: NVIDIA GeForce RTX 3060 Ti; VoiceStudio 0.6.1 (cuda (NVIDIA GeForce RTX 3060 Ti))
- Script: script.json (30 lines), pause after each line 1.0 s, heard-before policy `fast`
- Voices: A=McNab, B=Serena, C=Davis, N=(narrator) (from Something To Write About:Unbroken)
- Settings: `{"vs_quality": "best", "quick_start": true, "prepare_ahead": true, "shape_prosody": true, "speed": 1.45, "vs_fallback": "sapi", "audio_cache_mb": 24, "disk_cache_mb": 1024, "vs_model": "tts-1"}`
- Times are ms. median / p95. 'first' = the run's first line (app cold); 'warm' = lines 2–30.

## Stages per line

| stage | 1·warm first | 1·warm warm |
|---|---|---|
| hook packet → queue.say (UI thread) | 1.9 | 0.5 / 2.8 |
| queue.say → speech thread takes it | 1.3 | 0.5 / 1.4 |
| clean, shape, split, voice lookup | 83 | 0.1 / 2.6 |
| first request's audio ready (any source) | 3,896 | 0.8 / 1,642 |
| …waiting for the request slot | 1,608 | 0.0 / 0.0 |
| …HTTP round trip | 1,634 | 1,631 / 1,779 |
| …VoiceStudio's own time | 1,609 | 1,633 / 1,781 |
| …HTTP minus server | 25 | -0.9 / 15 |
| decode, effects, split, enqueue | 104 | 0.9 / 8.3 |
| enqueued → first frame played | 49 | 6.7 / 19 |
| **hook packet → audio** | 4,138 | 13 / 1,651 |
| queue.say → UI work done (prefetch starts) | 25 | 11 / 52 |

## Per run

| | 1·warm |
|---|---|
| lines played / unsaid / timeouts | 30 / 0 / 0 |
| lines 2–30 ready before needed (cache) | 86% |
| …joined a prefetch still running | 0% |
| …made when needed | 14% |
| silence between lines beyond the pause (median / p95) | 60 / 1,740 |
| requests: line / next-line / quiet-time | 5 / 1 / 28 |
| requests dropped before sending | 0 |
| request round trip (median / p95) | 1,624 / 2,130 |
| VoiceStudio time (median / p95, matched) | 1,625 / 2,063 (34) |
| ms per character | 46 / 140 |
| health checks (count, median, max ms) | 11, 4.0, 117 |
| queue stats | hit 29, joined 7, made 5, prefetch_hit 112, prefetch_made 29 |
| saved-clip hits / misses | 0 / 34 |
| model loads seen in VoiceStudio's log | 0 |
| VN Reader start (window built) | 2,301 |
| VN Reader CPU % (median / p95 / max) | 0.6 / 14 / 19 |
| VN Reader RAM MB (median / p95 / max) | 311 / 319 / 454 |
| GPU util % (median / p95 / max) | 9.0 / 56 / 100 |
| VRAM used MB (median / p95 / max) | 4,890 / 4,894 / 4,908 |
| system CPU % (VoiceStudio /sysinfo) (median / p95 / max) | 19 / 44 / 59 |
| system RAM GB (VoiceStudio /sysinfo) (median / p95 / max) | 18 / 18 / 18 |

## How each line got its voice

- **1·warm**: M R R R R R R R R R R R R R M R R R M R R R R M R R R M R R

R = ready (cache) · W = joined a prefetch still being made · M = made when needed · · = not spoken
