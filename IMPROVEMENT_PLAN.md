# VN Reader improvement plan and progress

Living document for the performance, reliability, architecture and UI work on
`ui-redesign`. Every change here is measured with `tools/log_stats.py` (spoken-line
timings and UI stalls from the app's own logs) and covered by tests.

Decisions: no CosyVoice/`model` routing (only a model-name setting), no LICENSE yet
(only third-party notices), Phase 5 features are limited to seen-line skip/speed-up and
cast export/import.

## Baseline (before any change, commit `3b90e94`)

Source: `%APPDATA%\VNReader` logs, 16–21 Nov 2026 sessions, `python tools/log_stats.py`.

| Metric | Baseline |
|---|---|
| Tests | 341 passed (10 min 9 s) |
| Spoken lines timed | 7,505 (7,492 game hook, 13 OCR) |
| Hook path: voice ready instantly (made ahead) | 43.6 % |
| Hook path: waited for a prefetch | 7.9 % |
| Hook path: **made on the spot** | **48.5 %** |
| Hook path: voice delay p50 / p90 / p99 | 0.64 s / 1.98 s / 9.78 s |
| Hook path: lines waiting >= 1 s | 48 % |
| OCR path: delay p50 / p90 (13 lines, small sample) | 1.33 s / 12.2 s |
| UI stalls (> 250 ms) | 94; p50 359 ms, p90 1,453 ms, max 4,159 ms; 15 over 1 s |
| Voice QA retries | whispery 76, unnatural pitch 14, too short 4 |
| Voices that failed QA (fell back to a drifting design) | 13 |
| Per-line UI time | avg 10 ms, max 159 ms (fine) |
| settings.json / playlog.json serialize | 1 ms / 4 ms (fine, not a bottleneck) |

## The five biggest bottlenecks

1. **Look-ahead never prepares lines of characters whose name is a variable** (often
   the protagonist). `_ahead_line` drops a script line when `script.speaker(tag)` is
   empty, so all their lines are made on the spot: about half of all hook lines.
2. **~300 ms UI stall each time a voice finishes**: `_refresh_ready` rebuilds the
   preset lookup once per preset (111 × 111) and updates every card.
3. **Reference-voice QA rejects most takes as "whispery"**: up to 5 × ~2 s of GPU time
   per voice, and 13 voices gave up and used the drifting design voice.
4. **UI thread blocked at startup and when starting VoiceStudio**: `tasklist` runs on
   the UI thread; the other blockers are now named by the stall sampler.
5. **OCR path**: about 0.55 s from a change to a confirmed read before the voice is
   requested (fixed 80 ms polling, two reads). Few OCR lines in the logs, so this comes
   after 1–4.

## Architectural risks

- `MainWindow` is 4,130 lines and holds every pipeline.
- A corrupt `settings.json` loads as defaults and the next save would overwrite the
  real data.
- 16 test files import fixtures from `tests/test_v9_ui.py`.
- A background thread emits `bridge.tags` after the window closed without catching
  `RuntimeError` (seen in the test run).

## Tasks

| # | Task | Status |
|---|---|---|
| 0.1 | Baseline tests + commit game-versions work | done (`3b90e94`) |
| 0.2 | `tools/log_stats.py` | done |
| 0.3 | Stall sampler: stall warnings name the code that blocked | done |
| 2.1 | Look-ahead for variable-named speakers | done |
| 2.2 | Coalesce voice-ready card refreshes | done |
| 2.3 | Blocking work off the UI thread | first pass done |
| 2.4 | Reference QA calibration | done (estimator + limits); UI reasons in Phase 4 |
| 2.5 | OCR loop: adaptive polling | measured, not changed (see below) |
| 2.6 | Cache/dedupe counters and key audit | done (key bug fixed) |
| 2.7 | `vs_model` setting (default `tts-1`) | done |
| 2.8 | RAM/VRAM in diagnostics | done (in 3.6) |
| 3.x | Fixtures to conftest, MainWindow split, worker shutdown, data safety, diagnostics export, notices | done |
| 4.x | UI refinement (stat cards, mini player, cover-art library, Read page focus) | mini player + stat cards done |
| 5.1 | Already-seen lines: skip / speed up | skipped (your call) |
| 5.2 | Cast export/import | skipped (your call) |

## Completed changes

### 0.3 Stall sampler
`perf.StallSampler`: a daemon thread watches the UI heartbeat (the existing 100 ms
watchdog) and samples the UI thread's stack while it is stuck. A stall is now logged as
`UI stall 812ms (the window didn't respond) in ui.main_window._refresh_ready:3364 < …`.
The last 50 stalls are kept in `perf.recent_stalls` for diagnostics.
Tests: `tests/test_perf.py` (sampler names the blocking function; message format).

### 2.1 Look-ahead for characters whose name is a variable
`renpy_script.Learned` remembers, from the game hook's exact lines only, the name the
game showed for a `Character("[player]")`-style tag and the values of `[variables]`
in dialogue (only when the filled script line equals the shown text exactly). A tag or
variable seen with two values is no longer trusted. It is saved per game
(`games[g]["script_learned"]`), so it survives restarts. `_ahead_line` uses it, and a
line it can't predict is skipped instead of ending the look-ahead.

| Measure (Eden, 194 logged hook transitions replayed against the real script) | Before | After |
|---|---|---|
| Next line in the look-ahead set | 55.7 % | **95.9 %** |
| Learned | - | mc → Orion, gi → Gianna, rav → Ravena, yu → Yuki |

The live "made now" share still has to be confirmed in a real session with
`tools/log_stats.py --since <time>`.
Tests: `tests/test_hook_prefetch.py` (learning, untrusted tags, the hero case end to end).

### 2.2 Voice-ready refresh no longer freezes the window
`_refresh_ready` rebuilt every Voices card (111 row widgets) each time one voice was
made, failed or started. It now updates only the cards whose state changed (plus a
forced card after a re-roll). Bursts of `voice_ready` signals are coalesced by a 150 ms
single-shot timer, and the preset lookup is built once instead of once per preset.

| `_refresh_ready` on the real 111-preset settings (offscreen window) | Before | After |
|---|---|---|
| Time per call | 271–460 ms | 2–9 ms (33 ms when one card changes) |

Tests: `tests/test_perf.py` (only changed cards rebuilt, forced card, signals coalesced).

### 2.3 Blocking work off the UI thread (first pass)
- **Cast cards built lazily.** The Cast page built a full editor card (~100 ms each,
  with combo boxes listing every voice) for every character, twice at startup and again
  on every voice-list refresh. `CharactersView.cards` is now a `LazyCards` mapping: a
  card is built the first time it's shown or asked for, from the newest record.
- **Starting VoiceStudio** (`tasklist` + launch) runs in a `vs-start` worker; the
  result comes back through `Bridge.vs_started`. A second click while busy is ignored.
- `_refresh_voices` no longer raises `RuntimeError` when the window closed meanwhile
  (the traceback seen in the test run).

Startup bench: offscreen `MainWindow` on a copy of the real settings (Eden, 40
characters, 111 presets), VoiceStudio pointed at a dead port, 6 s of event loop.

| Measure | Before | After |
|---|---|---|
| `MainWindow()` construction | 5.23 s | 2.23 s |
| First show | 0.99 s | 0.23 s |
| Stalls in the first 6 s | 853 ms, 1,607 ms (Cast load), 552 ms | one 295 ms |

Tests: `tests/test_vs_launcher.py` (start never blocks, busy guard),
`tests/test_cast_games_v10.py` (cards built only when shown, newest record used).
Note: running two Qt test processes at once crashed once; never run them in parallel.

### 2.4 Reference-voice QA no longer rejects deep voices as "whispery"
Ground truth without touching VoiceStudio: the Windows SAPI voices (always clearly
voiced) at pitch -6/0/+6, plus "whisper" versions of the same clips made by
randomising the STFT phase (same spectrum, no periodicity).

Estimator fixes in `audio_qa.analyse`:
- anti-aliased decimation to 8 kHz (plain sample-dropping folded hiss into the pitch
  band)
- 45 ms frames (at least 3 periods of a 70 Hz voice)
- pitch search down to 60 Hz
- the first strong correlation peak is taken as the period (argmax often picked two
  periods, giving half the pitch)

Accept and stop limits are now per gender (`voiced_min`, `clear_enough`).

| Clip (voiced share) | Old estimator | New estimator | Limit |
|---|---|---|---|
| David (male) pitch -6 / 0 / +6 | **47 %** / 69 % / 72 % (47 % rejected) | 51 % / 60 % / 67 % | male 35 % |
| Zira, Hazel (female) | 85–96 % | 91–98 % | female 50 % |
| Phase-randomised whispers (all) | 0–20 % | 0–15 % | rejected everywhere |

Male takes can now stop at 60 % voiced instead of always making 3 takes (0.85 was
unreachable for deep voices). `VNR_QA_DUMP=1` keeps rejected takes in
`%APPDATA%\VNReader\qa\` so the limits can be checked on real VoiceStudio takes.
Tests: new `tests/test_audio_qa.py` (clean voices pass at 80–280 Hz with the right
pitch, whispers fail for every gender, squeaky male rejected, dump opt-in).
Still to confirm in a real session: QA retries and failures in `log_stats`.

### 2.5 OCR loop: measured, deliberately not changed
The loop already skips OCR for identical frames. Measured idle cost per 80 ms poll
(1300×260 area, screen capture):

| Step | CPU per poll |
|---|---|
| `mss` grab (wall 8 ms is DWM sync, on the OCR thread only) | 0.9 ms |
| BGRX decode (already in C) | ~0.5 ms |
| crop + `tobytes` + compare | ~1.1 ms |
| Whole idle iteration | 3.75 ms, about 4.7 % of one core |

Adaptive back-off to 200 ms would save about 2–3 % of one core but delay noticing the
next line by up to 120 ms. Speech delay is the priority, so it isn't done. Comparing
raw bytes before decoding could save about 1.5 ms per poll; that's deferred, since it's
not a bottleneck. An OCR accuracy fixture set (`tests/data/ocr/`) still needs real
dialogue crops from your games.

### 2.6 / 2.7 Cache key fix, cache counters, model setting
- **Bug fixed:** the speech cache key didn't include VoiceStudio's engine-wide
  diffusion steps (the Quality setting), so after changing Quality a repeated line
  could play audio made at the old quality. `VoiceStudioEngine.cache_tag()` (model +
  steps) is now part of every key.
- `SpeechQueue.stats` counts lines found ready (`hit`), made on the spot (`made`),
  prefetches made and found, joined in-flight requests, and evictions, for the
  diagnostics report.
- New setting **Voice model** (Settings → Voices, default `tts-1`), sent as `model`.
  There is no routing between engines.

Tests: `tests/test_perf.py` (Quality/model change never reuses audio, model sent,
counters).

### 3.3 / 3.4 Data safety and clean shutdown
- **A damaged `settings.json` or `playlog.json` is never written over.** It used to
  load as empty settings/history, and the next save replaced the user's real data.
  Now (`app/jsonfile.py`) a copy is kept as `*.corrupt-<time>.json`, an interrupted
  save (`*.tmp`) is recovered when possible, and a warning toast says what happened.
  This also covers readable JSON of the wrong shape.
- **Backups are atomic.** They are written to `*.zip.part` and renamed when complete,
  so an interrupted backup can't push a good one out of the 5 kept; leftover `.part`
  files are cleaned up. Restore checks every file in the zip (playlog too) before
  writing anything. A failed automatic backup before a relink is now reported instead
  of ignored.
- **Shutdown.** VoicePrep is stopped on close. OCR and speech threads get a bounded
  0.5 s join (closing never hangs on VoiceStudio), so they no longer touch a closed
  window or audio stream.

Tests: new `tests/test_data_safety.py` (damaged/partial/wrong-shape files, recovery from
`.tmp`, interrupted backup, damaged restore, shutdown during TTS never plays late
audio, OCR stop waits).

### 3.1 Shared fixtures
`app` and `win` moved to `tests/conftest.py` unchanged; 18 files no longer import from
`tests/test_v9_ui.py`.

### 3.6 Troubleshooting report (with 2.8 resources)
Settings → Data & performance → **Save a report…** writes a text file, built in a
`report` worker thread. It contains:
- versions (build, Python, PySide6, Qt, Windows)
- the settings that matter (OCR engine/mode, voice quality, prepare ahead, cache)
- VoiceStudio status, engine and model
- VN Reader's RAM (`GetProcessMemoryInfo`), GPU memory and load (`nvidia-smi`, when
  present), and the thread list
- this run's voice-cache counters and dropped requests
- voice delay and stall statistics from the logs
- recent stalls with where they happened
- recent warnings and errors

`diagnostics.redact` removes quoted text (dialogue), every character, alias and game
name, folders (only the last part stays) and the API key. The log statistics moved
from `tools/log_stats.py` into `app/diagnostics.py` (the tool is now a thin wrapper),
so the packaged exe can use them.
Tests: `tests/test_diagnostics.py` (redaction cases, log statistics, resources never
raise, a report saved from a real window contains no names, dialogue, key or user
folder).

### 4.6 Mini-player redesign (the music-player reference)
A compact card (430×148) with:
- a grip and a close button
- the speaker's avatar as "artwork"
- name, mood pill, and a two-line excerpt with the current sentence highlighted
- a control row that is always visible (it used to appear only on hover): reading
  toggle (lit while reading), auto-advance, replay, a **round primary pause/resume
  button** (inverted `TEXT`/`PANEL` tokens), stop, mute (lit when muted), open
  VN Reader
- a thin progress bar

The interface is unchanged (`update_state`, `set_line`, `set_progress`, `place`,
`set_shown`), and it is still capture-excluded. Checked by rendering in both themes.
Tests: `tests/test_phase_c.py` (states, primary disabled when not reading, every
button fires its action).

### 4.x Bento stat cards (the system-monitor reference)
New shared components: `StatCard` (an icon with a tracked uppercase label, an optional
status chip, a big value with its unit, a sparkline or bar, a footnote), `Sparkline`
and `ValueBar`. They are painted from tokens, with new QSS roles `statLabel`,
`statValue`, `statUnit` and `statFoot`. The Games page shows four cards instead of six
plain tiles:
- Play time, with a 14-day sparkline and the session count
- Lines read, with lines per hour
- Streak, with a "Today" chip and the best streak
- Story, as % with a progress bar

Tests: `tests/test_games_ui.py` (card parts, clamping, chip, accessible name, paints).

### Licence: gender-guesser (GPLv3) removed
Character gender guessing no longer uses the GPLv3 `gender-guesser` package:
- `app/name_data.py`: about 6,600 given names built from the US Social Security
  baby-name records (public domain), listed only when at least 80 % of uses are one
  sex.
- `app/voices.py`: VN Reader's own list of common European, Slavic, Arabic, South
  Asian and East Asian names; a Western "-a/-ah is female" ending rule with male
  exceptions (Luca, Nikita, Noah…); role words that carry no gender are skipped
  ("Bishop Mara" → Mara); "man/guy" and "woman" words.
- Removed from `requirements.txt`, and excluded in `vn_reader.spec` so it is never
  bundled even while still installed in `.venv`.

Measured on your 127 cast members with a known gender: 113 right, 6 wrong, 8 unknown
(old library: 116 right, 6 wrong, 5 unknown). Same number of wrong guesses; the extra
"unknowns" are honest cases (Morgan, Ain, Captain Kozlov), where the existing
heuristics and your own choice decide. Some "wrong" ones are noise in the stored data
("Some guy" and "Young man" are stored as female).

### Cover-art library (the game-launcher reference)
- Games in the library are **cover cards**: the game's own menu art (Ren'Py
  `game/gui/main_menu.png` or `game_menu.png`, read only), a dark scrim, the title and
  status in `ON_ACCENT`, "Game hook" / "Folder missing" badges, and an accent ring on
  the selected game. Games without art get a gradient made from the accent colour,
  turned by the name.
- `app/covers.py` keeps a 480×270 JPEG in `covers\` next to `settings.json`, made in a
  worker thread once per run. It **survives the game folder being deleted** for a new
  version, and follows renames and merges.
- The selected game's page shows the art as a 170 px banner.

Tests: `tests/test_covers.py`.

### Read page: the line card
The current-line card has a subtle diagonal glow: `theme.mix(CARD, ACCENT, 6–11 %)` →
`CARD`, so it follows the accent and both themes. There is deliberately no drop shadow:
a Qt graphics effect re-renders the card on every sentence highlight.

## UI round 2 (November 2026)

### Search fields: the magnifier is centred
Before: the magnifier was a Qt leading action. Qt places it from the contents rect,
so the field's QSS padding pushed it about 3 px below the text's centre line (visible
in every search box). After: `SearchField` draws its own `IconLabel` and re-centres it
in `resizeEvent`, with text margins keeping the text clear of it. It is centred to
within 1 px at 24, 30 and 40 px field heights (`tests/test_playtime_history.py`).

### Games: play time history for any month
Before: one fixed "Play time, last 14 days" chart, with no way to see older days, even
though `playlog.json` keeps every day ever played (`Session.days`). After:
`PlayTimeHistory` has a month picker (every month from the first one played to now,
with no gaps) and ‹ › buttons that step 10 days at a time (1–10, 11–20, 21–end). The
arrows carry on into the previous or next month. The chart opens on the 10 days around
today and shows the month's total. All of a month's windows share the month's best day
as their scale, so bars compare across windows. Bars grow in over 220 ms (none with
reduced motion). Keys: Left/Right step through the windows, PageUp/PageDown change the
month. New `PlayLog.history_months` / `month_days`; no data or format change.

### Read inspector built around the game hook
Before: Live area, a row of status dots and two separate area rule rows were always
shown, even though 7,492 of 7,505 timed lines came through the hook, where the areas
are unused. "Setup guide" stayed visible when everything was ready, and the Live area
was a blank box until reading started. After:
- While the hook delivers (`text_source` auto or hook), one row reads "Text: game
  (live) ✓" and Live area + Areas fold away. "Show areas" opens them.
- Areas is one list: a status dot, the item, its rule, and edit/show buttons for
  VoiceStudio, Game window, Dialogue and Name.
- "Setup guide" hides once all four are ready.
- With reading off, the Live area keeps the last frame under a `BG` veil. A single
  background capture (`PrintWindow` mode only) fills it when the areas are set.

Tests: `tests/test_read_inspector.py`.

### Less on the Read page
Before: the header held Start, Auto-advance, Speak names and four unlabelled icons. The
transport bar held a speed slider, its value and three chips. The subtitle was cut
mid-way ("39 characters, 196…"), and so was the game picker ("Eden · 39 charac").
After:
- The header has Start reading and Speak names, then a 20 px divider, then the icons.
  Their tooltips name the hotkey (areas key from Settings, Ctrl+Shift+S, Ctrl+I).
- A "Playback" section in the side panel has Auto-advance and the speed: 1×, 1.25×,
  1.5× and "Custom…". "Custom…" opens a `Popover` with the 0.5–2× slider and shows the
  custom value once one is set.
- The subtitle is short ("39 chars · 196 lines · 18 m played") with the long form as
  its tooltip (`ElidedLabel.set_tip`).
- The game picker shows the name only; characters, last played and exe are its tooltip.
- The Games page already had the stats and the per-character line shares (top 10), so
  nothing needed moving there.

Tests: `tests/test_read_layout.py`.

### Fewer pages: Screenshot in Read, Fix-ups in Cast
Before: there were 8 sidebar pages, two of them for occasional jobs (reading a
screenshot, word fixes). After: 5 pages (Read, Cast, Voices, History, Games) plus
Settings.
- **Screenshot** is a tab of the Read page: the "Screenshot" button beside the
  Transcript title, or "Back to reading". An image dropped anywhere on the Read page
  is read, and so is Ctrl+V on the reading side (text fields keep their own paste).
  `_read_screenshot` and `Bridge.shot` are unchanged.
- **Fix-ups** is a tab of Cast ("Characters | Fix-ups" in the header). Each tab's
  toolbar sits in a `ToolRow` above it.
- **Shortcuts keep their old numbers**: Ctrl+2 opens the Screenshot tab, Ctrl+5 the
  Fix-ups tab, and Ctrl+1/3/4/6/7 the same pages as before, so nothing needs
  relearning.
- `TabsAdapter.register` takes `reveal` / `shown` for tabs inside a page, so
  `setCurrentWidget(win.fixups)` / `currentWidget() is win.shots` keep working.
- Every index-based page switch now goes by content widget. Palette "Go to
  Screenshot / Fix-ups" still work.

Tests: `tests/test_fewer_pages.py` (+ page-index tests updated).

### Voice creation is visible
Before: the 10–20 s first-time voice preparation showed only as a status-bar message,
so the reader just looked stuck. Quiet-time preparation of the main cast reported only
text ("Preparing 12 voices…"). After:
- While a character's voice is being made (`bank.status == "making"`), an accent arc
  turns around their avatar: on the line card, the mini-player, the bubble, the Read
  side panel's cast rows and the Cast cards. It's a still arc with reduced motion, and
  the timer stops while hidden.
- `bank.on_ready` already fires when making starts and ends, so it rides the
  coalesced `_refresh_ready`: no polling. Each new line checks only its own speaker.
- `VoicePrep` reports `on_progress(done, total)` through `Bridge.prep_progress`. It
  shows as "Preparing main cast: 4/12" beside the Read panel's Cast title and as the
  Games page subtitle, and clears when the run ends.

Tests: `tests/test_voice_progress.py`.

### Setup guide: the game hook first for Ren'Py games
Before: step 2 always asked to mark the name and dialogue areas, even for Ren'Py games,
where the hook gives the exact text without OCR. After: when the game folder is Ren'Py
(`detect() == "renpy"`), step 2 becomes "Connect the game":
- "Install game hook" (`_toggle_hook`), then "Restart the game now: waiting for it…
  (N s)", then "Hook connected" once the heartbeat makes the hook live. That completes
  the step with no areas marked.
- "Mark the areas instead" is always there.
- After 60 s with no heartbeat, the area buttons appear on their own.
- Other games keep the areas step unchanged.

Tests: `tests/test_setup_hook.py`.

### Games covers: act on the card (tasks 6, 18, 19)
- **Missing folder.** Before: a grey "Folder missing" badge, and the fix was in the ⋯
  menu. After: an accent "Point to new version…" pill that opens the folder dialog
  (`_game_folder_dialog` → `_version_of`), since a deleted old folder is the normal
  case.
- **Continue.** Double-click a card, press Enter on it, or use the "▶ Continue" pill
  shown on hover: all switch to the game and start reading (`continue_requested`).
- **Bright art.** The average luminance of the art's bottom third is measured once per
  cover (32 px copy). Above 0.6, the scrim is darker (150/215/240 alpha instead of
  40/190). The status line's background is then under 0.18 luminance, which is 4.5:1
  for the `ON_ACCENT` text.

Tests: `tests/test_cover_actions.py`.

### "Wrong mood…" on a line
Before: when the emotion guess was wrong (a *whispers* line read as angry, a shouted
joke read as rage), nothing could be done about that line. After: "Wrong mood…" in
the line menu (transcript and History) lists Neutral plus every mood, and "Back to
automatic" once one is set.
- The choice is stored per game (`games[g]["mood_fixes"]`, keyed by a hash of speaker
  and text) and the line is replayed in it at once, with a toast and Undo.
- `_make_line` turns the choice into a `"!mood"` hint, and `emotion.parse` lets a `!`
  hint beat stage directions and the wording. Every later replay or reread of that
  line uses it.
- Transcript rows show the mood as a small pill after the name (it used to be plain
  grey text).

Tests: `tests/test_wrong_mood.py`.

### Quality options name their speed
Before: "Instant: about 1 s, rougher voice…" / "Balanced: about 1.5 s…" / "Best: about
3 s…", where "about 1 s" didn't say of what. After: "Fast · ~1 s per sentence ·
rougher, may crackle a little", "Balanced · ~1.5 s per sentence · good voice", "Best ·
~3 s per sentence · cleanest, most natural". The same list is used in Settings and the
setup guide, and the status tooltip says "Fast". The times are the ones measured on the
RTX 3060 Ti.

Tests: `tests/test_quality_labels.py`.

### VoiceStudio offline: a banner with two ways out
Before: when VoiceStudio was down, only the status light turned grey. Lines still tried
VoiceStudio first and then fell back. After: a warning `Banner` above the line card
says the character voices can't be made, with two buttons:
- **Start VoiceStudio** runs `_start_vs_async` (a worker; the banner then says
  "Starting VoiceStudio…").
- **Use Windows voices for now** sets `SpeechQueue.prefer_sapi` for this session.
  `attempts()` then returns only the SAPI voice and the clone/profile step is skipped,
  so nothing waits on the offline server.

It follows the 5 s health check (a worker; the UI never blocks). When VoiceStudio
answers again the banner goes and `prefer_sapi` is cleared, with a toast.

Tests: `tests/test_vs_banner.py`.

### "Re-assign voices" has Undo
Before: re-assigning replaced every character's voice, including ones picked by hand,
with only a status-bar message after. After: each record's voice fields (`preset`,
`voice_override`, the custom-design fields, age/pitch overrides) are copied first. A
toast "Every character got a fresh voice" offers Undo, which puts every record back as
it was. The confirmation before stays.

Tests: `tests/test_reassign_undo.py`.

### Cast editor in three sections
Before: one long form (Role, Gender, Accent, Age, Sound, Speed, Pitch, Volume, Colour,
Mute, Emotion, Custom voice) under the voice card. After: three folding sections, with
the same controls:
- **Voice:** voice card, accent, age, pitch, custom voice.
- **Sound:** effect (the old "Sound" row), speed, volume, mute, emotion.
- **Identity:** role, gender, colour, and a "Rename, merge or delete…" button (the ⋯
  menu stays too).

`LazyCards` is unchanged: cards are still built when first shown.

Tests: `tests/test_cast_sections.py`.

### Previews say the character's own line
Before: a character's Preview said "Hi, I'm Mila. This is what my voice sounds like."
In the voice picker, each voice said its own sample, so you never heard the line you'd
actually get. After: the Cast Preview, the picker's ▶ on every voice, and the preview
after a voice change all say the character's most recent line this session (History,
else the transcript). With nothing heard yet, they say the voice's sample line with
the character's name.

Tests: `tests/test_preview_lines.py`.

### Cast cards show the voice's state
Before: only the Voices page showed whether a voice was made, being made or had failed.
The Cast card, where you look at one character, didn't. After: the voice card on the
Cast page carries the same badge as the Voices page ("Ready", "Generating…", "Failed",
"Not made"), with a Retry button when it failed (`bank.retry`). Characters on a Windows
voice or your own VoiceStudio voice have no badge. Lazily built cards get their state
through a `card_built` signal (no stored callback, so no reference cycle).

Tests: `tests/test_card_status.py`.

### Floating controls: fewer buttons, and why reading is held
- **Mini-player** (before: seven buttons always shown). After: pause/resume (the round
  primary), replay, auto-advance and open are always there. Stop, mute and the reading
  switch appear on hover, keeping their space so nothing jumps. The reading switch
  stays shown while not reading. The right-click menu now has every control.
- **Paused and skipping** (before: only the status dot changed colour). After: the
  mini-player shows "Paused: the game isn't in front" or "Skipping…" in place of the
  line, and the bubble's pill opens with the same note. Both have **Resume**:
  - After an away pause, it reads on until the game is in front again
    (`_away_override`; `_check_away` doesn't pause again meanwhile).
  - While skipping, it stops skipping and reads the line on screen.

Tests: `tests/test_floating_v11.py`.

### Settings search: across sections, palette matching
Before: "Search settings" matched row labels and accessible names, then opened the
first section with a hit. After:
- It matches like the command palette (`command_palette.score`): every word must
  appear, and a word start in the row's own label ranks first. The section with the
  best match opens.
- It also finds rows by their tooltips and drop-down options ("balanced" finds Speed /
  quality).
- Each section in the nav shows how many rows match ("Voice   3"); sections with none
  are hidden.
- "No setting matches. Try fewer or other words." shows when nothing does.

Tests: `tests/test_settings_v10.py`.

### Hotkeys: warnings on the row, fixed in place
Before: the editor only caught two actions on the same key. A key Windows refused
(`RegisterHotKey` failed) showed once in the status bar and never in Settings. After:
- A refused key's row says "Used by another app" (red, field marked invalid), so it can
  be rebound right there. The warning clears once a working key is saved.
- A key that games use themselves (Space, Enter, Ctrl, Tab, Esc, PgUp/PgDn, arrows,
  Del, H/S/F/A/Q/L/M/R/C) gets a softer amber "Games use this key".
- The section notes that F6–F11 are free in most games.

The F6–F11 defaults aren't flagged themselves: that would put a warning on every row by
default.

Tests: `tests/test_hotkey_warnings.py`.

### One reading state, not two
Before: "Stopped" / "Reading" showed twice, as a pill at the bottom of the sidebar (a
dot when compact) and as the first status-bar segment. After: only the status-bar
segment remains. It's clickable (start / stop reading), with the same tooltip and
colours. Ctrl+Enter and the toggle hotkey are unchanged. This is item 2 of the 15-item
list.

### Contrast: the faintest text now passes WCAG AA
Before: `TEXT_3` (placeholders, faint labels, captions) reached only 2.4–2.8:1 in light
mode and 2.9–3.7:1 in dark mode, which fails AA (4.5:1). After: `TEXT_3` is light
`#656B7A` / dark `#8B8B96`, at least 4.5:1 on every surface (BG, PANEL, CARD, ELEVATED,
HOVER) in both themes. These are the dimmest greys that pass, so the TEXT > TEXT_2 >
TEXT_3 order is kept. Qt's placeholder colour is `TEXT_3`, so search and input
placeholders follow. This is item 4 of the 15-item list.

Tests: `tests/test_contrast.py`.

### The empty line card is a checklist
Before: until the first line, the card said "Nobody yet" next to a grey "N" avatar, with
one long sentence of instructions. After: "Get reading in three steps":
1. Pick your game.
2. Mark the name and dialogue (F6), or "Game hook connected: no areas needed".
3. Start reading (F9).

Each step ticks off from the app's own state (target window or game folder, the areas
or a live hook, reading on), the current step is highlighted, and each open step has a
button that does it. The hotkeys shown are the user's own. The card turns into the line
display on the first line. This is item 6 of the 15-item list.

Tests: `tests/test_start_steps.py`.

### One colour per speaker
`theme.char_colour` (the user's choice, else the game's name colour, else the gender
colour) already coloured the avatar ring, the transcript names and the cast share bar.
The line card now also gets a 3 px left edge in that colour (`EdgeBar`, painted, so it
follows theme switches), and narration has none. One speaker reads as one colour
everywhere. This is item 9 of the 15-item list.

Tests: `tests/test_speaker_colour.py`.

### Transcript: hover toolbar, correct in place, click a name
Before: the only quick action was clicking a line to hear it again; everything else
was in the right-click menu. After:
- A hovered line shows a small floating toolbar at its top right, like a chat app:
  ▶ hear it again, ✎ correct it, ⧉ copy.
- **Correct it** (or F2) opens an editor on the line. Enter saves: the line is updated
  in the transcript and History and read again. "Add to Fix-ups" also turns the first
  changed word(s) into a rule (`fixup_from_edit`, whole word, punctuation trimmed), so
  later lines come out right. Esc cancels.
- **Click a speaker's name** to show only their lines; click it again for everyone.
- The keyboard keeps Enter (replay), Ctrl+C (copy) and the Menu key, and adds F2 (edit).

This is item 10 of the 15-item list. Tests: `tests/test_transcript_actions.py`.

### Bottom bar: who, how far, how loud
Before: the transport bar had only pause / stop / replay and the volume. After: it also
shows the current speaker (a 22 px avatar in their colour, and their name), a progress
track for the line being read, and a small level meter. The bar is always on screen,
even when the line card is scrolled away. It's fed from the same 200 ms update as the
card (no new timer) and is hidden until the first line. This is item 11 of the 15-item
list.

Tests: `tests/test_bottom_bar.py`.

### Floating subtitles
New: the line being read, shown over the game like film subtitles (`SubtitleWindow`).
- It's frameless and always on top. It never takes focus from the game and is excluded
  from screen capture, so OCR never reads it (same overlay helper as the bubble).
- Drag it anywhere; double-click opens VN Reader.
- The speaker's name is in their colour, and the sentence being spoken is highlighted,
  as on the Read page.
- Settings → General: "Show subtitles over the game" and a background-opacity slider
  (the text stays solid). The position is remembered.
- New global hotkey "Subtitles on / off", Ctrl+Shift+T. It's not F10, which stays
  Replay. One-time flag `subtitles_v1` adds it to existing settings and keeps the
  user's other keys.
- Position saves through a Qt `moved` signal, not a stored window callback (no
  reference cycle).

This is item 12 of the 15-item list. Tests: `tests/test_subtitle_window.py`.

### Read panel cast rows: preview, voice dropdown, "No voice yet"
Before: each row's ▶ and ⋯ appeared only on hover, and changing a voice meant going to
the Cast page. After:
- ▶ preview is always shown.
- The voice name is a small dropdown: every voice grouped by category with the current
  one ticked, plus "More voices…" for the full picker. Choosing goes through
  `_char_voice`, so the character's other settings stay as they are.
- A "No voice yet" pill (or "Voice failed") marks characters whose VoiceStudio voice
  hasn't been made, meaning their first line will wait 10–20 s. Windows or user-chosen
  VoiceStudio voices have no pill.
- The sort list gains "No voice yet", which shows only those characters.

States come from `bank.status` on the coalesced voice-ready refresh and on game load,
not on each line. These are items 13 and 14 of the 15-item list.

Tests: `tests/test_cast_rows_v11.py`.

### Status bar: how it's going
New status-bar segment, shown only when it has something to say: "OCR 94% · 1.0 s · 2
waiting".
- **OCR %** is PaddleOCR's mean confidence for the confirmed line. It's read right
  after `read_dialogue`, since `read_name` resets the engine's scores. It's hidden for
  hook lines (no OCR) and with Windows OCR (no confidence).
- **Seconds** is the delay from the line appearing to the voice starting
  (`_last_latency`).
- **Waiting** counts VoiceStudio requests queued plus lines being made ahead.

The tooltip explains each figure. It's refreshed by the existing 200 ms timer and only
repainted when it changes. This is item 15 of the 15-item list.

Tests: `tests/test_status_stats.py`.

## Female voice-casting studio (finishing touch)

### 20 new adult female personalities
Before: 35 female voices in 7 groups, whose personality came from 11 reference scripts
("vibes"). After: 20 more, one per requested archetype:
- **Romantic:** Aria (sweet), Momo (shy), Clara (caring), Isabella (passionate).
- **Seductive:** Lilith (sultry), Mia (flirty tease), Morgana (dominant), Roxy
  (provocative).
- **Mature:** Kaede (onee-san), Eleanor (elegant), Miriam (motherly), Victoria
  (aristocratic).
- **Strong & mysterious:** Shiori (kuudere), Akane (tsundere), Nyx (mysterious),
  Lucrezia (villainess).
- **Playful & expressive:** Hikari (energetic), Jess (tomboy), Karin (jealous), Celeste
  (dramatic).

What makes them really different: VoiceStudio's clone copies the delivery of its
reference clip. So there are **12 new reference scripts** (`romantic`, `caring`,
`teasing`, `onee`, `elegant`, `noble`, `kuudere`, `tsundere`, `mysterious`,
`villainess`, `tomboy`, `jealous`, `dramatic`), each written the way that woman
talks, plus a matching preview line. Age, pitch and accent keep every voice apart.
There is no new model and no extra VRAM: one saved clone per voice in use, made on
first use or with "Prepare voice", through the existing one-at-a-time queue.

Each profile has a personality note, a texture ("sharp, quick, flustered"), its own
speed, and roles it suits. **Speed** is a new preset field: the voice's own pace
(0.85–1.15×) multiplies the user's and the character's speed. It's not part of the
voice key, so it never makes a new clone or misses the cache.

**Honesty:** `presets.distinct_problems()` checks that no two of the 80 voices share
gender, age, pitch, accent, style and vibe, the only things the engine can vary; a test
enforces it. `close_to()` names voices one setting apart (Morgana ↔ Lena), and the
details panel says "Sounds close to Lena… listen to both".

**Measured on VoiceStudio (OmniVoice, RTX 3060 Ti)** with `tools/check_voices.py`, which
compares pitch, timbre and pace for every pair in a group:
- **First pass:** 11 pairs too alike. Eight involved new voices (Isabella, Morgana,
  Roxy, Victoria, Hikari).
- **Fix:** those five got new seeds, searched against their whole group with the same
  measure. They have never been made anywhere, so nothing changes for anyone.
- **After:** 3 pairs, all original voices that used to sit in different groups (Mei ≈
  Emily, Scarlett ≈ Ruby, Elena ≈ Kiara). Their seeds stay (changing them would change
  voices characters already use). `MEASURED_ALIKE` makes the details panel say
  "Sounds close to…" for them.

### Five female groups, nothing re-cast
The seven female groups became the five requested: sweet + shy → Romantic, seductive +
flirty → Seductive, mature → Mature, cool → Strong & mysterious, energetic → Playful &
expressive. Male and narrator groups are unchanged.
- The 60 original voices keep their exact vibe, so they sound the same.
- The 20 new ones reach existing settings through `preset_defaults_seen`, added once.
  `PRESETS_VERSION` was not bumped, since a bump replaces every preset and re-casts
  every character.
- A one-time flag `female_regroup_v1` moves saved presets' old group keys, and
  `category_of` still reads old keys from anywhere.
- Every role keeps a group, and the auto-pick order uses the new groups.

### Voices page as a casting studio
- Filter chips: All, the five female groups, Male, Narrator, ★ Favourites.
- Search covers name, personality, texture, vibe and roles ("tsundere", "breathy").
- A ★ on every row and in the details panel (`Settings.favorite_presets`).
- Rows show the personality.
- The details panel gains "Personality": who she is; texture, pitch and pace; the
  sample line; what makes her ("Made by VoiceStudio · OmniVoice… without VoiceStudio a
  Windows voice of the same gender reads instead"); close voices; a Speed field.
- **Use for…** gives the voice to a character of this game, with their other settings
  untouched. **Prepare voice** makes it now. Preview is one `queue.say`, so a newer
  line still wins.

Tests: `tests/test_voice_library.py` (+ preset tests updated to 80 voices / 10 groups).

### Fix: the voice now follows a switch from speakers to headphones
Reported: after switching Windows' sound output from the speakers to headphones, the
voice kept playing on the speakers. Cause: the player keeps one low-latency PortAudio
stream open, PortAudio picks the device when the stream opens, and it keeps its device
list from startup. After:
- `audio/devices.DeviceWatcher` (thread `audio-device`) asks Windows Core Audio for the
  default playback device every 1.5 s. The call takes under 1 ms, and the device-ID
  string is freed each time.
- On a change, `Player.reopen()` closes the stream, refreshes PortAudio's device list
  and reopens it. Queued audio carries on, on the new device.

The stream stays open between lines, so this adds no delay per line.

Tests: `tests/test_audio_device.py`.

### Fix: two reference cycles that could crash at garbage collection
Found when a test run crashed with an access violation during `Garbage-collecting` on a
worker thread. `TabsAdapter` held lambdas capturing the window (task 3), and
`VoicePrep` held a window method (task 4). Each made a Python cycle through the window,
which the GC may free on any thread, and Qt objects freed off the UI thread crash.
`TabsAdapter` now stores `(QStackedWidget, index)` for tabs inside a page, and
`VoicePrep` gets the Bridge signal's `emit`.

## Outstanding / out of scope for now

CosyVoice routing, LICENSE, audiobook export, choice-menu reading, preparing every
character's voice, translation mode, other engines, multilingual PaddleOCR, Mica.

### 3.2 MainWindow split by responsibility
Measured first: the game methods alone (435 lines) call back into 16 other window
methods (`_toast`, `_status_msg`, `_load_game`, …), so "controller objects with
injected callbacks" would have been a new layer with no real decoupling. Instead each
responsibility moved **verbatim** (an AST-driven script: exact line ranges, imports
pruned per module) into a mixin under `app/ui/window/`, and `MainWindow` inherits them.
Method names, behaviour and every test are unchanged.

| File | What | Lines |
|---|---|---|
| `app/ui/main_window.py` | window lifecycle, shell/page wiring, status bar, shortcuts, settings glue | 4,384 → 2,697 |
| `window/reading.py` (`ReadingMixin`) | OCR/hook line pipeline, look-ahead, skip detection, speaking | 584 |
| `window/games.py` (`GamesMixin`) | library, folders and new versions, hook, script loading | 519 |
| `window/voices.py` (`VoicesMixin`) | Cast and Voices page handlers, previews, mood demo | 448 |
| `window/floating.py` (`FloatingMixin`) | bubble / mini-player, tray | 118 |
| `window/common.py` | `asset_path`, `iso_lang` (re-exported by `main_window`) | 17 |

### 3.7 Third-party notices
`THIRD_PARTY_NOTICES.md` lists the bundled assets and every bundled Python package with
its licence, read from the installed package metadata (not from memory). Two points
found: **gender-guesser is GPLv3** and is bundled into the exe, and PySide6 (LGPLv3)
in a single-file exe makes library replacement hard. Both are flagged for a decision
(no code changed).

## Known limitations

- Baseline OCR numbers come from only 13 lines; an OCR session is needed for a real
  OCR baseline.
