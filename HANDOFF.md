# Handoff: achievements and voice speed (2026-12-17)

Branch `roadmap-v6`. Nothing is pushed. The exe was rebuilt from these commits and swapped into `dist\`; the old one is kept as `dist\VN Reader.prev-1216.exe`. Restart VN Reader to use the new one.

## What was done

### 1. Achievements (`0253197`, `6bbd2cf`)
- **Achievements page** (sidebar, trophy icon, Ctrl+8): your level and XP, unlocked / locked / points / completion, "Almost there", rarity counts, recently unlocked, and every achievement with search, filters (status, global or a single game, category) and sort. Click a card to see its details: dates, exact progress and its tiers.
- **130 achievements** in 7 categories (Playtime, Reading, Characters, Voices, Consistency, Collection, Special). They have Common to Legendary rarity and XP. The Special ones are hidden until unlocked. 23 of them repeat for each game.
- **Games › Achievements tab**: that game's achievements (this replaces the old Milestones tab).
- **Unlocking** is automatic, from what VN Reader records: every 25 lines, once a minute, at session end and when the page opens. Each achievement unlocks once and is never taken back.
  - On first launch, past play is unlocked silently, dated from history: 117 on your data, level 11.
  - Lines read aloud, clips generated and different voices heard were never recorded before, so they count from the day achievements were added.
- **Pop-ups are off.** Turn them on with Settings › "Pop up when an achievement unlocks". "Show it over the game" only works when that is on.
- **Saved in** `%APPDATA%\VNReader\achievements.json` and included in backups. A game's achievements follow it when it is renamed or merged.

### 2. Voice speed (`f3fdfd6` … `97c7b7e`)
Measured with a repeatable benchmark (below) on your PC and voices. Times in ms.

| What | Before | After |
|---|---|---|
| First line of a session: game line → voice | 2,502 – 4,785 | **1,497 – 2,080** |
| …waiting behind a guessed next line | 926 – 1,531 | **0** |
| …preparing the first line | 82 – 103 | **~1** |
| Line after a break, when VoiceStudio had dropped its model | 7,684 | **1,797** |
| Lines 2–30 ready in time, normal reading | 100% | 97 – 100% |
| Lines 2–30 ready in time, "heard before → faster" | **86%** | **100%** |
| Lines 2–30: game line → voice (median / p95) | 12 / 22–29 | 10–13 / 18–28 |

The 97% runs: once in a while a line joins a guess that is still being made. That is still above the 90% target.

The changes, one per commit (details and evidence in `docs/perf/CHANGES.md`):
1. `975604c`: voices made ahead use the "heard before → faster" pace, so they are actually used.
2. `3ed9c00`: the line being read goes before the guesses about the next lines.
3. `0d50395`: while reading is on, VN Reader loads VoiceStudio's model back as soon as VoiceStudio drops it. **This is a VoiceStudio bug:** it unloads the model every ~15 minutes even while in use, and reloading takes ~6 s. **Cost:** about 2 GB of VRAM stays in use while reading is on.
4. `a9ca196`: the Windows voices' list is read at start (it cost the first line ~150 ms).
5. `97c7b7e`: Up next shows "making X s" only for the line VoiceStudio is making now; the others say "waiting". It only ever makes one at a time.

## What to check when you test the app
- [ ] Achievements page opens (Ctrl+8), the numbers look right, and search and filters work.
- [ ] Games › pick a game › Achievements tab shows that game's achievements.
- [ ] No achievement pop-up while reading. In Settings, turning the switch on brings the card back.
- [ ] First line after starting to read speaks in ~1.5–2 s (VoiceStudio already running).
- [ ] Up next: one line says "making…", the others say "waiting", then "ready".
- [ ] A long break (15+ minutes with reading on), then carry on: the next line isn't ~7 s late.
- [ ] Anything that felt slower or different. Write it under "Your test results" below.

## Your test results
(write here)

## What's left
1. **Menus and choices.** The game hook stops looking ahead at a menu, so the line after a choice is always generated on demand (~1.5–2 s). Measure, then fix.
2. **Skipping and rollback.** Prove that stale audio never plays (a hard rule). Needs a benchmark mode and tests.
3. **One-hour session.** Memory and VRAM stay stable.
4. **Rest of the app.** Startup (~2.3 s to build the window), screen changes, game and character library loading, large transcript and history, background refreshes. Profile first, then fix only measured problems.
5. **Your decision.** The first or unpredicted line is now almost all VoiceStudio's own GPU time (~1.1–1.9 s). Cutting it means fewer steps for the first sentence (a quality risk, checked by measurement) or sentence-by-sentence streaming. VoiceStudio's engine has no true streaming.

## How to measure (for the next session)
- Profiling: start VN Reader with `VNR_PROFILE=1`. Detailed timings go to `%APPDATA%\VNReader\profile\*.jsonl`. With it off, the cost is one flag check per stage.
- Benchmark (VoiceStudio running; copies your settings, so nothing of yours changes, and runs silent):
  ```
  .venv\Scripts\python.exe tools\voice_bench.py                         # cold, warm, cached x2 (~10 min)
  .venv\Scripts\python.exe tools\voice_bench.py --runs warm,warm,warm   # first-line focus
  .venv\Scripts\python.exe tools\voice_bench.py --runs warm --heard fast
  .venv\Scripts\python.exe tools\voice_bench.py --runs warm --no-next --unload-at 10 --break-s 45
  ```
  Reports go to `docs/perf/<name>-<date>/report.md`. The baseline is in `docs/perf/BASELINE.md`.
- Tests: run only the related ones, with `.venv\Scripts\python.exe -m pytest <files> -q`. The full suite takes ~36 min.

## Where things are
- Achievements:
  - `app/achievements/` (`defs.py` defines them; add new ones there)
  - `app/ui/achievements_view.py`, `app/ui/ach_widgets.py`, `app/ui/achievement_toast.py`
  - `app/ui/window/achievements.py`
- Voice speed:
  - `app/speech_queue.py`, `app/tts/voicestudio.py`, `app/ui/window/reading.py`
  - `app/ui/main_window.py` (`_keep_voice_warm`), `app/profiling.py`
  - `tools/voice_bench.py`
- Docs: `APP_OVERVIEW.md` (section 12.5, Achievements), `docs/perf/BASELINE.md`, `docs/perf/CHANGES.md`.
