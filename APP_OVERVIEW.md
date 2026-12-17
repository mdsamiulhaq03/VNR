# VN Reader: complete technical overview

This document describes the whole VN Reader codebase so that someone (or an AI agent)
who has never seen it can work on it. It covers what the app does, how the pieces fit,
every module, the data on disk, the threading model, the conventions and the traps.

Snapshot: branch `ui-redesign`, 21 November 2026, after the performance / reliability /
UI pass recorded in `IMPROVEMENT_PLAN.md` (latest commit `e096a1c`, "UI: mini-player
card, bento stat cards, cover-art game library, line-card glow"). Section 17 lists what
that pass changed.

---

## 1. What the app is

VN Reader is a **Windows desktop app** (Python + PySide6/Qt 6) that **reads visual novel
dialogue aloud**, with a **separate AI voice for every character**.

The loop:

1. **Get the text.** One of three ways:
   - **Screen OCR** (works with any game): the user marks a *dialogue area* and an
     optional *name area* on the game window; the app watches those areas, waits until
     the text stops changing, OCRs it twice and only uses it when both reads agree.
   - **Ren'Py script files**: for Ren'Py games, the app parses the game's `.rpy` files
     (also inside `.rpa` archives) and swaps each OCR read for the exact script line and
     speaker.
   - **Ren'Py game hook**: an optional file `game/zz_vnreader_hook.rpy` that the app
     installs into the game. It sends every line (exact text and speaker) over UDP to
     `127.0.0.1:47811` the moment it is shown. No OCR needed.
2. **Work out the speaker.** From the name area, the top line of the dialogue area, the
   script, or the hook. Name tags like `Zalton (thinking)` become a mood, not a new
   character. Misread names are matched to known ones.
3. **Give every character a voice.** New characters get a gender guess and an unused
   voice preset (47 built-in voices in 6 tier groups). Each voice is turned into a
   stable **VoiceStudio clone profile** so it sounds the same on every sentence.
4. **Work out the emotion.** Stage directions (`*whispers*`), hearts, `~`, stutters,
   capitals, moans and name tags pick a mood. The mood selects an emotional *variant*
   clone of the voice (seductive, aroused, whisper, happy, sad, angry), a speed change,
   punctuation shaping and VoiceStudio expression tags (`[laughter]`, `[sigh]`).
   Directions are never read aloud.
5. **Speak it.** Sentence by sentence through VoiceStudio (a local TTS server, HTTP API
   at `http://127.0.0.1:3900`), with Windows SAPI voices as a fallback. A newer line
   always interrupts the older one. Next lines are prepared ahead of time.
6. **Optionally advance the game** (auto-advance: press Enter/Space/Ctrl or click).

Everything runs locally. Nothing is sent to the internet, except with the opt-in
**AI casting** (Settings → AI casting, off by default) set to its online provider: then
sample lines and profiles of a game's characters go to that service (Gemini by default;
explicit lines are left out). Its local provider, Ollama, keeps everything on the PC.
See section 8.6.

The content is **adult-oriented**: the presets, mood scripts, moan detection and word
lists include sexual vocabulary on purpose (these games are commonly adult VNs). Ages are
always adult (`ADULT_AGES`); never introduce child or teen voices.

---

## 2. Tech stack

| Area | Used |
|---|---|
| Language | Python 3.11 to 3.13 (the `.venv` and build use `py -3.13`) |
| UI | PySide6 (Qt 6), Lucide SVG icons (`assets/icons/`), Inter and Geist fonts (`assets/fonts/`) |
| Voices | VoiceStudio (separate local app, AGPL, OmniVoice engine by default) over HTTP; Windows SAPI via `comtypes` as fallback |
| OCR | PaddleOCR PP-OCRv6 *small* models via `rapidocr` + `onnxruntime-directml` (GPU optional); Windows.Media.Ocr via `winocr` |
| Capture | `mss` (screen grabs), Win32/DWM via `ctypes` (`PrintWindow` background capture) |
| Audio | `sounddevice` (one low-latency output stream), `soundfile`, NumPy |
| Text | `pyspellchecker` (OCR spell-fix); name to gender from `app/name_data.py` (public-domain US baby-name records) + own lists |
| Packaging | PyInstaller single-file exe (`vn_reader.spec`, `build_exe.bat`) |
| Tests | pytest, 387 tests in `tests/`; they open real (invisible) Qt windows and need Windows |

`requirements.txt`: PySide6, requests, numpy, sounddevice, soundfile, mss, Pillow, winocr,
comtypes, pyspellchecker, rapidocr, onnxruntime-directml. (`gender-guesser` was removed:
it is GPLv3; `vn_reader.spec` excludes it so it is never bundled.)
`requirements-dev.txt`: pyinstaller, pytest.

Platform: **Windows only** (Win32 APIs, DWM, Windows OCR, SAPI, `RegisterHotKey`).

---

## 3. Running, testing, building

```bat
:: run from source (first run creates .venv and installs requirements)
"VN Reader.bat"
:: or
.venv\Scripts\python main.py

:: tests
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q

:: build dist\VN Reader.exe
build_exe.bat
"dist\VN Reader.exe" --selftest result.txt     :: checks OCR, fonts, icons, presets, SAPI, VoiceStudio
```

Environment variables (all optional; `tests/conftest.py` sets them):

| Variable | Effect |
|---|---|
| `VNR_HOOK_PORT` | UDP port for the Ren'Py hook listener (`0` = any free port; tests use this) |
| `VNR_NO_AUTOSTART` | Never launch VoiceStudio automatically |
| `VNR_NO_SETUP_GUIDE` | Don't open the first-launch setup guide |
| `QT_SCALE_FACTOR` | Set by `main.py` from `settings.ui_scale` unless already set |

`conftest.py` also sets `applog.to_file = False` so tests never write to the user's log.

### `main.py`

- `main()`: installs `applog` (crash/warning capture), loads `Config`, applies
  `ui_scale` through `QT_SCALE_FACTOR`, sets the Windows AppUserModelID
  `"VNReader.App"` (own taskbar icon), creates `QApplication`, loads the icon, calls
  `theme.set_prefs(...)` then `theme.apply(app, s.theme)` **before** any window (no flash
  of the wrong theme), then shows `MainWindow(cfg)`.
- `selftest(out_path)`: `--selftest out.txt` runs a non-UI smoke test of the packaged
  exe (Windows OCR, PaddleOCR, name split, screenshot dialogue finder, presets, OCR
  filter, emotion tags, SAPI synthesis, VoiceStudio if online, audio devices) and writes
  the results to a file. Exit code 0/1.

### PyInstaller (`vn_reader.spec`)

Collects `winrt`, `winocr`, `sounddevice`, `soundfile`, `spellchecker`,
`comtypes`, `rapidocr`, `onnxruntime`, `omegaconf`, `pyclipper`, `shapely`. Only the two
ONNX models the app uses are bundled: `PP-OCRv6_det_small.onnx` and
`PP-OCRv6_rec_small.onnx`. Bundles `assets/vnr.ico`, `assets/vnr.png`, `assets/fonts`,
`assets/icons`. `console=False`, `upx=False`. At run time, assets are found through
`sys._MEIPASS` (see `theme.asset_dir`, `ui/window/common.asset_path`,
`paddle_ocr._models_dir`). `excludes` has `gender_guesser` (GPLv3). To try a build
without touching `dist\`, pass `--distpath dist-new --workpath build-new` to PyInstaller.

---

## 4. Repository map

```text
main.py                     entry point + --selftest
VN Reader.bat               run from source (creates .venv on first run)
build_exe.bat, vn_reader.spec   PyInstaller build
requirements*.txt
README.md                   user-facing readme (features, hotkeys, troubleshooting)
app/
  config.py                 Settings dataclass, Config (load/migrate/save), per-game records
  presets.py                47 built-in voices in 6 tier groups, roles, identities, v4 map
  ref_scripts.py            each voice's reference script, preview lines, dialogue test suite
  voices.py                 gender guessing, effective design, instruct string, voice key,
                            preset picking, "Younger X" age variants
  name_data.py              given names by sex (public-domain US baby-name records)
  voice_bank.py             one VoiceStudio clone per design (+ emotional variants)
  voice_prep.py             makes the main cast's voices ahead, in quiet time
  llm.py                    AI casting's model: online (Gemini, OpenAI-compatible) or
                            local Ollama, one JSON call, fallback, .env key
  ai_cast.py                AI casting: collect lines, ask, validate, unique voices,
                            new voices, safety rules, cache, recast one character
  profiles.py               character profiles (per game; AI vs user fields)
  emotion.py                stage directions, moods, speaker-name tags, expression tags
  speech_queue.py           the speech worker: Line, chunking, prefetch, cache, fallback
  skip_gate.py              detects the player skipping (lines arriving too fast)
  text_clean.py             cleaning text for TTS, sentence splitting, looks_wrong(name)
  text_fixes.py             user fix-up rules (plain/regex), fuzzy speaker matching
  name_split.py             splitting the speaker name off the top OCR line
  name_colour.py            identifying speakers by the colour of their name
  audio_qa.py               pitch/voicing analysis to reject bad reference clips
  playtime.py               PlayClock, PlayLog (playlog.json), stats, streaks, milestones
  achievements/             achievement definitions, facts, unlocking, achievements.json
  latency.py                per-line timing trace -> latency.log
  perf.py                   per-line performance entries -> applog "perf", UI stall sampler
  diagnostics.py            troubleshooting report, RAM/GPU info, log statistics, redaction
  jsonfile.py               safe reading of settings/playlog (damaged files are kept aside)
  covers.py                 game cover art (menu background -> cached JPEG next to settings)
  portraits.py              optional character portraits (256 px PNG, random id in rec["portrait"])
  faces.py                  face finder for portraits: SCRFD-2.5g + anime YOLO (onnxruntime, CPU), bust crop
  character_capture/        automatic portraits (no Qt): sprite / game files / screenshots, UI mask, quality score
  applog.py                 in-memory ring buffer + vnreader.log writer
  backup.py                 zip backup/restore of settings.json, playlog.json, achievements.json; auto-backups
  export.py                 History export as txt / md / srt
  hotkeys.py                global hotkeys via RegisterHotKey
  winapi.py                 Win32/DWM helpers: windows, capture, input, overlays
  vs_launcher.py            starts VoiceStudio.exe when it isn't running
  audio/
    player.py               gapless chunk player (one sounddevice stream), sentence tags
    effects.py              phone / radio sound effects (numpy FFT band-pass)
    split.py                cut one audio clip back into sentences at pauses
    devices.py              follows Windows' default output (speakers <-> headphones)
  tts/
    base.py                 TTSEngine ABC, TTSError, TTSCancelled
    voicestudio.py          VoiceStudio HTTP client, one-request-at-a-time tiered queue
    sapi_fallback.py        Windows SAPI voices with pitch per character
  sources/
    capture.py              CaptureSpec, Capturer (screen or window-relative), fractions
    ocr_source.py           OcrSource (polling loop), WindowsOcr, OcrOptions, Reading, helpers
    paddle_ocr.py           PaddleOcr (RapidOCR + ONNX Runtime, DirectML GPU)
    preprocess.py           Otsu / colour masks, upscaling, change signature
    ocr_filter.py           drop menu/junk lines, repair OCR misreads, spell-fix, word scores
    screenshot_reader.py    find name + dialogue in a whole screenshot
    hook_source.py          UDP listener for the Ren'Py hook
  game_scripts/
    detect.py               engine detection, exe discovery, exe_stem/best_exe, Ren'Py title
    renpy_script.py         .rpy parser, Script, Matcher (OCR read -> script line)
    rpa.py                  safe .rpa archive reader (restricted unpickler)
    renpy_hook.py           the hook template, install/uninstall/version
  ui/
    main_window.py          MainWindow: services, Read page, shell wiring, status bar (~2,700 lines)
    window/                 MainWindow's parts (mixins, see section 5)
      reading.py            ReadingMixin: OCR/hook line pipeline, look-ahead, skipping, speaking
      games.py              GamesMixin: library, folders/new versions, hook, script loading
      voices.py             VoicesMixin: Cast and Voices page handlers, previews, mood demo
      floating.py           FloatingMixin: bubble / mini-player, tray
      ai.py                 AiMixin: AI casting runs, recast one character, profiles
      common.py             asset_path, iso_lang
    shell.py                Sidebar, Page, FadeStack, StatusSegment, TabsAdapter
    theme.py                design tokens, light/dark palettes, QSS, icons, fonts
    components.py           buttons, dialogs/sheets, avatars, banners, layouts, switches
    dashboard.py            Read-page widgets: transcript, preview, cast list, toast, meter
    characters_view.py      Cast page (search, Filters popover, AI markers, profile)
    presets_view.py         Voices page (per-game names, Used / Not used, Removed)
    ai_dialogs.py           New voice form, profile editor, Recast with AI dialog
    voice_picker.py         grouped voice picker dialog
    fixups_view.py          Fix-ups page (rules + game word memory)
    history_view.py         History page (sessions, Quotes/bookmarks, export, play all)
    games_view.py           Games page (library, play time charts, records, notes)
    screenshot_view.py      Screenshot page (drop/paste an image, it's read aloud)
    settings_view.py        Settings page (10 sections, incl. AI casting)
    logs_view.py            Settings -> Logs live viewer
    setup_wizard.py         first-launch 4-step guide
    region_picker.py        full-screen overlay to drag a rectangle
    face_picker.py          "Whose face is X?" card when several faces are found
    chat_head.py            floating "bubble" control over the game
    mini_player.py          floating mini-player strip over the game
    subtitle_window.py      floating subtitles over the game (Ctrl+Shift+T)
    command_palette.py      Ctrl+K command palette
    shortcuts.py            F1 shortcuts sheet
    tray.py                 system tray icon
assets/                     icons (Lucide SVG), fonts, vnr.ico/png
docs/screenshots/           README images
tests/                      pytest suite (see section 15)
tools/                      log_stats.py (voice delays/stalls from the logs), check_voices.py,
                            emotion_demo.py, make_icon.py, ai_cast_check.py (a live
                            casting request to Gemini and Ollama)
IMPROVEMENT_PLAN.md         audit, baseline numbers, every change with before/after
THIRD_PARTY_NOTICES.md      licences of bundled assets and packages
```

---

## 5. Architecture and threading

`MainWindow` (in `app/ui/main_window.py`) is the composition root and the glue. It
creates and owns every service. Its behaviour is split by responsibility into mixins it
inherits: `class MainWindow(ReadingMixin, GamesMixin, VoicesMixin, FloatingMixin,
QMainWindow)` (`app/ui/window/`). The mixins are plain classes whose methods use the
window's services through `self`; a method keeps its name wherever it lives
(`win._on_hook_line`, `win._version_of`...). **Tests that patch a module-level name
(`confirm`, `prompt`, `Capturer`...) must patch the module that owns the method**, e.g.
`app.ui.window.games.confirm`; patching `app.ui.main_window.confirm` no longer reaches
`_version_of` and leaves a real modal dialog waiting (the suite hangs). Run the suite
with `-o faulthandler_timeout=120` to get every thread's stack when a test hangs.

```text
MainWindow
 ├─ cfg: Config                    settings.json, per-game records (thread-safe RLock)
 ├─ player: Player                 audio output (sounddevice callback thread)
 ├─ vs: VoiceStudioEngine          HTTP client, tiered one-at-a-time queue
 ├─ sapi: SapiEngine               Windows voices
 ├─ vs_starter: AutoStarter        launches VoiceStudio.exe
 ├─ bank: VoiceBank                design -> clone profile id (+ mood variants)
 ├─ prep: VoicePrep                quiet-time voice making for the main cast
 ├─ queue: SpeechQueue             "speech" worker thread
 ├─ ocr: OcrSource                 "ocr" polling thread
 ├─ hook: HookSource               "hook" UDP thread
 ├─ playlog: PlayLog, clock: PlayClock
 ├─ skip: SkipGate
 ├─ hotkeys: HotkeyManager
 ├─ tray, chat_head / mini player
 └─ pages: Read, Screenshot, Cast, Voices, Fix-ups, History, Games, Settings
```

**Threads.** The UI thread runs Qt. Background threads: `ocr` (capture + OCR loop),
`speech` (SpeechQueue worker), per-request helper threads (`_abandonable`), `prefetch`
threads, `hook` (UDP), `cfg-save` (debounced settings writer), `latency-log` and the
applog writer, `vs-health` refresh, `vs-voices` (voice list), `vs-start` (checking and
launching VoiceStudio), `script` (parse a game's scripts), `voice-plan`, `screenshot`,
`hook-name`, `warm-ocr`, `cover` (Games cover art), `report` (troubleshooting report),
`stall-sampler` (one per process), and VoiceBank/VoicePrep workers.

On close, `closeEvent` stops OCR (`ocr.stop(wait=0.5)`), the hook and VoicePrep, ends the
session, saves the play log, then `queue.shutdown(wait=0.5)` and closes the player. The
joins are bounded: closing never waits for VoiceStudio.

**Thread to UI** always goes through `Bridge(QObject)` signals (queued connections):
`lines`, `candidate`, `preview`, `status`, `tags`, `line_done`, `voices`, `health`,
`voice_ready`, `shot`, `detected`, `moods_ready`, `latency`, `hook_line`, `hook_named`, `faces_found`,
`hook_live`, `script_ready`, `prep_plan`, `vs_started`, `portrait_ready`. Background code must never touch widgets
directly. Emitting after the window closed raises `RuntimeError`; callers catch it.

**The UI thread must never block on the network.** Use
`VoiceStudioEngine.available_nowait()` from UI code (it refreshes in the background);
`available()` can do a 2 s `/health` request.

**Timers in MainWindow:** health check every 5 s, `_update_speaking` every 200 ms
(now-playing highlight), `_check_away` every 250 ms (pause when the game isn't in front,
ticks the play clock), the UI-stall watchdog every 100 ms (logs stalls > 250 ms; it is
also the heartbeat of `perf.StallSampler`), plus single-shot timers for skip settling,
batched transcript rows (500 ms), UI refresh while skipping (1 s) and `_ready_timer`
(150 ms: coalesces `voice_ready` signals into one Voices-card refresh that rebuilds only
the cards whose state changed).

**Startup.** The Cast page's editor cards are built lazily (`characters_view.LazyCards`):
a card is built the first time it's shown or asked for. Building all of them up front
took ~100 ms per character, twice at startup and on every voice-list refresh
(`MainWindow()` 5.2 s -> 2.1 s with a 40-character game).

---

## 6. End-to-end line pipelines

### 6.1 Screen OCR path

```text
OcrSource._run (ocr thread, every 80 ms)
  Capturer.grab_pair(spec)           one frame -> (dialogue img, name img)
  preprocess.signature(...)          96x24 fingerprint; identical pixels skip the work
  wait one still frame (max SETTLE=0.3 s if the area keeps moving)
  ocr.read_dialogue(img, opts)       -> Reading (lines, boxes, top_styled)
  ocr.read_name(name_img, opts)      if a name area is set
  first read  -> candidate  -> on_candidate  (Bridge.candidate -> prefetch the voice)
  second read agrees (or same pixels) and >= DEBOUNCE 0.15 s later
              -> on_lines(first read's lines, boxes, {name, styled, colour, name_img, ocr_ms})
MainWindow._on_lines -> _handle_reading
  _interpret()      fix-up rules, clean(), name split or name area, spell/repair, alias map,
                    fuzzy match to known speakers  -> (speaker or NARRATOR, text, fixes)
  _speaker_tag()    "X (whispering)" -> ("X", "whisper"); "(on the phone)" -> "+phone"
  _script_fix()     Matcher swaps in the exact script line (+ speaker if OCR had none)
  _colour_fix()     guess a garbled name from the name's colour / learn colours
  _learn_from()     word memory + learned dialogue text colour
  _show_and_speak() (below)
```

Important details of the OCR loop:
- Only the **dialogue area** decides "something changed" (name boxes are often
  see-through over animated scenes).
- The **first** read is passed on, not the second: the voice for the first read is
  already being made (the second read often differs by one letter).
- `_still_typing()` treats growing text (typewriter effect) as not yet confirmed.
- The same `(name, text)` as the last spoken line is ignored (`_same_line`, 0.9
  SequenceMatcher ratio, a different speaker is always a new line).
- `paused` (game not in front, or the hook is live in `auto` mode) skips capture.
- The OCR engine is rebuilt live when `engine`/`lang`/`gpu` change in Settings.
- `WindowLost` (the game closed) keeps waiting and reports when it comes back.

### 6.2 Ren'Py hook path

```text
game: zz_vnreader_hook.rpy -> UDP JSON {"t":"say","who","what","id":"file:line","how","odd","dyn"}
                              and heartbeat {"t":"hb","v":4,"game":config.name} every 1 s
  speaker: renpy.last_say().who (Ren'Py 7.5+/8), else py_eval(store._last_say_who) (7.4 and older)
HookSource.feed -> Bridge.hook_line -> MainWindow._on_hook_line
  ignored unless reading is on, not auto-paused, and text_source == "auto"
  per-game "hook_name_ocr" on -> always _hook_name_by_ocr (after NAME_OCR_DELAY; blank = narrator,
                    nothing learned); toggled from the game menu / Games page ⋯ menu
  name looks wrong (code, placeholder) or "odd" -> _hook_name_by_ocr (read the name area)
  _speak_hook_line: _speaker_tag, absorb_broken (old "<function ...>" records), mark_seen,
                    _show_and_speak, then _prefetch_next(line id)
```

The hook counts as **live** for 3 s after its last packet (`LIVE_FOR`). While live and
the game's `text_source` is `auto`, OCR pauses (`_sync_ocr_pause`). Duplicate ids (Ren'Py
`{w}` pauses resend the line) are dropped.

### 6.3 Screenshot path

Screenshot page: drop/paste an image -> `_read_screenshot` (thread) ->
`screenshot_reader.find_dialogue` (saved areas when the image has the game window's
aspect ratio within 2%, else auto-detect the biggest text block in the lower part of the
screen, with a short line just above it as the name) -> `Bridge.shot` -> `_on_shot` ->
`_handle_reading(..., auto_advance=False)`. Screenshots never skip and never advance the
game.

### 6.4 `_show_and_speak(name, text, auto_advance, mood_hint)`

The common end of every path:
1. Creates the character if new (`cfg.character`), gets the effective design.
2. `_not_read()`: narrator off, character muted, or line shorter than `skip_short`.
3. `_skip_verdict()` through `SkipGate` (game lines only).
4. If spoken: `_speak()` **first** (the voice must not wait for the UI), which builds a
   `Line` via `_make_line()` (prepends "Name." when `read_names`; splits the hint into
   mood and effect; character `effect` as fallback) and calls `queue.say(line)`.
5. Counts the line (`cfg.count_line`, `clock.line`), updates the Cast card (deferred
   while skipping), prewarms a new character's voice, refreshes the cast list and stats,
   shows the line, logs it to Transcript and History (batched while skipping), schedules
   auto-advance for unspoken lines, checks achievements every 25 lines, writes a perf
   entry.

### 6.5 Skipping (`app/skip_gate.py`)

A line arriving less than `skip_threshold_ms` (default 700 ms) after the previous one
starts "skipping". `arrive()` returns `"speak"`, `"enter"` (stop the voice, cancel
prefetches, bump `_ahead_token`, show the skip pill) or `"hold"`. While skipping, lines
are only shown and logged. A timer calls `settle()`; the first line that stays on screen
for the threshold ends skipping and is spoken (`quiet_skip`). Pure logic with an
injectable clock (fully unit-tested).

### 6.6 Auto-advance

`queue.on_done` -> `Bridge.line_done` -> `_schedule_advance()`: after `advance_delay`
seconds (default 0.8), if still the same line (`_advance_token`), `winapi.send_advance()`
presses Enter/Space/Ctrl (real `keybd_event` when the game is in front, `PostMessage`
otherwise) or posts a click in the middle of the dialogue area. Never while paused.

### 6.7 Away pause

`_check_away` (250 ms): if `pause_when_away` and the foreground app is not the game's exe
(VN Reader's own windows and "nothing" don't count, see `winapi.is_away`), pause the voice
and the OCR; resume when the game is back, keeping a pause the user made by hand. The
play clock only counts while reading is on, the game is in front and the voice isn't
paused.

---

## 7. Speech engine

### 7.1 `SpeechQueue` (`app/speech_queue.py`)

`Line` dataclass: `game, speaker, text, char (record copy), language (ISO 639-1),
design (effective design), mood_hint, effect ("phone"/"radio"/""), uid`.

- `say(line)`: newest line wins. Bumps `_gen`, replaces `_pending`, stops the player.
- `stop()`, `replay()`, `shutdown()`, `clear_cache()`, `cancel_prefetch()` (new epoch).
- Worker `_run()`:
  1. `direct(line)` -> `emotion.Directed` (or `emotion.plain` when emotion is off).
     Nothing spoken (only directions) -> just signal done.
  2. Speed = user speed x mood speed x character speed (`char["speed"]`, 0.5..2).
  3. Profile id: `bank.cached(design)`, else `bank.get_profile(design)` (blocks once,
     10-20 s, status "Preparing X's voice (first time only)"), abandonable.
  4. `_variant()`: the emotional clone for the mood if ready (else the base clone; the
     variant is built in the background for next time).
  5. `attempts()`: ordered plan. User `voice_override` `"vs:<id>"` or `"sapi:<name>"`
     wins; else `[clone profile, "default" voice with instruct+seed design, SAPI voice
     of the same gender with pitch]`.
  6. `split_sentences()` then `chunks()`: the first sentence alone (merged with the next
     while shorter than `FIRST_MIN`=25 chars), the rest in as few requests as possible
     (`CHUNK_MAX`=280 chars). Reason: OmniVoice costs about the same per request
     regardless of length (measured "Yes." 2.7 s, four sentences 3.2 s).
  7. The first chunk uses `quick_steps()` diffusion steps (quick start); the rest use the
     quality setting.
  8. Each chunk's audio goes to the player tagged `(uid, sentence index, count)`; a
     multi-sentence chunk is cut at pauses (`player.enqueue_parts` -> `audio/split.py`)
     so the UI can highlight the sentence being heard.
  9. Effect (`effects.get(line.effect)`) and character volume are applied at enqueue;
     the cache keeps clean audio.
  10. `_wait_played()` then `on_done(line)`.
- `_abandonable(fn, gen, cancel)`: runs fn in a helper thread; stops waiting as soon as
  a newer line arrives. With `cancel=True`, requests not yet sent are dropped
  (`TTSCancelled` via `vs.cancel_when`).
- **Cache**: `OrderedDict` keyed by `(engine name, engine.cache_tag(), voice, sorted opts,
  speed rounded, text)`; `cache_tag()` is VoiceStudio's `(model, num_step)`, so audio
  made before a Quality or model change is never reused after it. `SpeechQueue.stats`
  counts `hit`, `made`, `prefetch_hit`, `prefetch_made`, `joined`, `evicted`. The cache is
  LRU by count (`cache_size` 256) and bytes (`cache_budget`, default 24 MB from
  `audio_cache_mb`). `_inflight` events dedupe identical requests: a line that needs a
  request already being prefetched waits for it (`"waited for prefetch"`), and marks it
  `_wanted` so a queued prefetch is promoted to line priority.
- **Prefetch** `prefetch(line, background, whole, stale, tier)`: builds exactly the same
  requests `_run` would send (same text, tags and steps, so the cache key matches). Skips
  SAPI voices and voices not yet made. Max 6 live prefetch threads (`MAX_PREFETCH`)
  except `tier="line"`. Tiers: `""` (line priority, used for OCR candidates), `"bg"`
  (next line) and `"idle"` (quiet time). A prefetch is dropped unsent when its epoch is
  old, the queue stopped, or `stale()` is true, unless a line is waiting for it.
- Hooks set by MainWindow: `expressive`, `emotion_on(line)`, `emotion_voices`,
  `vocalize`, `strength`, `quick_steps`, `on_done`, `on_timing`, `expression_tags`
  (filled from VoiceStudio's `/engines/tts` at startup).

### 7.2 `VoiceStudioEngine` (`app/tts/voicestudio.py`)

VoiceStudio does **one request at a time** and answers HTTP 429 to anything sent
meanwhile. So the client serializes requests itself with a condition variable and three
priority tiers:

| Tier | Used for | Rank |
|---|---|---|
| `line` | the line being read (default) | 0 |
| `bg` | the next line (`with vs.background(urgent=...)`) | 1 |
| `idle` | voices and lines further ahead; only when nothing else waits and `idle_ok()` | 2 |

A bg/idle request whose `urgent()` turns true (a line now waits for it) ranks 0. The tier
is thread-local (context managers `background()`, `idle()`, `cancel_when(stale)`).
`_post()` retries 429 for 30 s (line) or 120 s (background). `model` is
`settings.vs_model` (default `"tts-1"` = VoiceStudio's active engine); there is no
routing between engines.

Endpoints used:
- `GET /health` (cached 10 s when OK, 3 s when down; fills `info` with engine/device).
- `POST /v1/audio/speech` JSON `{model, input, voice, response_format:"wav",
  speed?, instruct?, seed?, language?, num_step?}`. `voice` is a profile id or
  `"default"` (then `instruct` + `seed` design the voice).
- `GET /profiles`, `POST /profiles` (multipart clone: `name, kind:"clone", ref_text,
  language` + `ref_audio` WAV; or `kind:"design"`), `DELETE /profiles/{id}`.
- `GET /engines/tts` (expression tags of the active backend), `POST /design/describe`.

`num_step` (diffusion steps) comes from the quality setting:
`QUALITY_STEPS = {"fast": 6, "balanced": 12, "best": None}` (None = server default) and
`QUICK_STEPS = 16` for the first sentence on Best (about 1.7 s instead of 3 s). Measured
on the user's RTX 3060 Ti: Instant ~1 s, Balanced ~1.5 s, Best ~3 s per sentence.

Errors: `TTSError`; `is_temporary(err)` is true for 429, 503 and unreachable (retry
later, don't mark a voice as failed). `TTSCancelled` = dropped before sending.

### 7.3 `SapiEngine` (`app/tts/sapi_fallback.py`)

Windows voices via COM (`SAPI.SpVoice` to a temp WAV). `voice_for_gender(gender, seed)`
picks one by gender; `pitch_for(rec)` maps the pitch tag to SAPI pitch (-6..6) plus a
seed jitter so same-tag characters differ. Voice ids are `"sapi:<description>"`.
Expression tags are stripped before SAPI speaks.

### 7.4 `Player` (`app/audio/player.py`)

One `sounddevice.OutputStream` (mono float32, low latency). Chunks are queued and played
back to back without gaps; each chunk carries a tag. `current()` returns
`(tag, progress)`. `stop()` drops everything; `paused` outputs silence; `volume` is live;
`level` (RMS) drives meters; `on_start` fires when sound starts after silence (used for
latency). Audio is resampled to the stream's rate with linear interpolation.

### 7.5 Effects and splitting

`audio/effects.py`: `phone` (300-3400 Hz band-pass + tanh crunch) and `radio`
(500-3000 Hz, more crunch, a little hiss). Pure numpy FFT with cosine edges.
`audio/split.py`: `split_at_pauses(data, sr, weights)` cuts one clip into sentences at
the quietest 20 ms frame near each expected cut (by text-length share).

### 7.6 VoiceStudio auto-start (`app/vs_launcher.py`)

Only for a local URL. Finds `VoiceStudio.exe` (Settings path, else
`%LOCALAPPDATA%\Programs\VoiceStudio\VoiceStudio.exe`), checks `tasklist`, launches it
detached. At most once per 90 s; "timed out" after 120 s. Returns a status string
(`started`, `running`, `recent`, `not-local`, `not-found`, `off`, `failed`). Triggered at
launch and when reading starts. The status light in the status bar shows
ready / making a voice / starting / offline.

---

## 8. Voices

### 8.1 Character record (`settings.voices[game][name]`)

```jsonc
{
  "gender": "female" | "male" | "unknown",
  "gender_auto": true,          // false once the user picked it
  "preset": "f-sakura",         // preset id, "" = custom design below
  "accent": "",                 // per-character accent on top of the preset
  "age_override": "",           // per-character age
  "pitch_override": "",         // e.g. "Younger X" one step higher
  "age", "pitch", "style", "vibe", "seed",   // custom design (used when preset == "")
  "voice_override": "",         // "vs:<profile id>" | "sapi:<voice>" chosen by the user
  "role": "girlfriend",         // optional, steers preset choice
  "variant_of": "Zalton",       // "Younger Zalton" records
  "aliases": ["Zalt0n"],        // old names (renames/merges) still mapped to this one
  "lines": 123, "first_seen": ts, "last_seen": ts,
  "muted": false, "speed": 1.0, "volume": 1.0, "emotion": true,   // Cast page controls
  "effect": "phone" | "radio" | "",     // always sounds like a call / radio
  "name_colour": [r,g,b], "name_colour_source": "script", "colours": [...]  // name colours
}
```

`NARRATOR = "(narrator)"` is the key for narration (no name). It can't be deleted,
renamed or merged.

### 8.2 Presets (`app/presets.py`, `app/ref_scripts.py`, `app/voice_refs.py`)

`PRESETS_VERSION = 5`: the adult-VN voice library, **47 voices (35 female, 12 male) in 6
tier groups** (`CATEGORIES`, each with a `tier`; `TIERS` names the effort):

| Group key | Title | Tier | Voices |
|---|---|---|---|
| `lead-f` | Leading Ladies | main (extra effort) | 10 |
| `support-f` | Supporting Women | side (medium) | 15 |
| `extra-f` | Background Women | background (generic) | 10 |
| `lead-m` | Leading Men | main (extra effort) | 2 |
| `support-m` | Supporting Men | side (medium) | 5 |
| `extra-m` | Background Men | background (generic) | 5 |

IDs are names (`f-mara`, `m-adrian`) or `f-bg-…` / `m-bg-…` for background voices. The two
narrators are `f-bg-narrator` and `m-bg-narrator` (`"narration"` in `best_for`). There is
no whisper preset: whispering is a mood variant of every voice. User presets are `u-<hex>`.
The full list with designs, scripts and measurements is `docs/VOICE_LIBRARY.md`.

Each preset has:
- `id`, `name`, `gender`, `age` (young adult / middle-aged / elderly; elderly only for
  background voices), `pitch` (5 levels), `accent` (OmniVoice's 10, `presets.ACCENTS`),
  `style` (`""`), `vibe` (= its own id), `seed`;
- `category`, `tier`, `effort`, `best_for` (roles; `ROLE_CATEGORIES` maps a role to its
  group per gender, `category_for_role(role, gender)`, `fit_category(cat, gender)` moves a
  group to the same tier of the other gender and maps v4 keys);
- `note` (personality), `texture` (short delivery), `speed` (0.85–1.15, played, not part of
  the key);
- `identity`: texture, resonance, weight, brightness, breathiness, articulation, pacing,
  rhythm, emotion, personality, signature (+ `scenes` for main voices: relaxed,
  embarrassed, teased, flirting, vulnerable, arguing, intimate). Shown on the Voices page
  (`identity_summary`). These describe the performance; they are not engine settings;
- `gen`: `{"num_step": 32, "guidance_scale": 2.0}`, the settings its reference take was
  made with.

What really differs, and the limits (checked in the installed VoiceStudio, Nov 2026):
- OmniVoice's `instruct` is a closed list (gender, age, pitch, `whisper`, 10 accents;
  anything else is an error). No two voices of a gender share age + pitch + accent +
  style (`distinct_problems()` must stay empty).
- `/v1/audio/speech` forwards only `num_step`, `guidance_scale`, `seed`, `speed`,
  `duration`, `denoise`, `preprocess_prompt`, `language`, `instruct`; `t_shift`, the
  temperatures and the layer penalty stay at OmniVoice's defaults. Its default is 16 steps.
- Inline tags OmniVoice reads there: the 13 reaction tags (`[laughter]`, `[sigh]`,
  `[question-en]`, `[surprise-ah]`, `[dissatisfaction-hnn]`...). `[pause]`, `[slow]`,
  `[fast]`, `[emphasis]` are only parsed by VoiceStudio's `/generate` / audiobook path, so
  the app doesn't use them.
- Personality comes from the voice's own **reference script** and its **reference take**.
  `ref_scripts.REF_SCRIPTS[id]` is a run of 4-10 s passages written as that character
  speaking: 8-10 passages (150-250 words) for main voices, 5-7 (~100-120) for side voices,
  3 (~50-60) for background ones. `TEST_LINES` / `TEST_SETS` are the dialogue suite every
  voice is tested with (casual, flirt, shy, confession, intimate, jealous, angry, sad,
  excited with `[laughter]`, reconcile with `[sigh]`, a long line).

**Bundled reference takes.** Every built-in voice is cloned from its own take,
`assets/voices/<id>.flac`, listed in `assets/voices/refs.json` with its exact transcript
(one passage of its script), instruct, seed, steps and guidance. `presets.defaults()`
attaches it as `p["sample"]` and sets the preset's seed to the take's. They are made by
`tools/voice_lab/build.py` (needs VoiceStudio; see "Voice lab" in section 15): for each voice, takes of
several passages x seeds at 32 steps, each measured (`tools/voice_lab/score.py`: clip
checks, transcript accuracy through a local ASR, pitch band and movement, pauses, closeness
to voices already made); the best are cloned and read the test suite at the app's Best
quality (transcript accuracy, failed lines, pitch/timbre drift from the reference); the best
combined take is saved. Main voices: 30 takes, 4 finalists, all 12 test lines, stricter
limits (clone WER <= 3 %, no failed line, drift <= 2 semitones), up to 3 rounds of new
seeds. Nobody listened to the takes: `build/voice_lab/library_status.json` says
"technically tested". `VoiceBank.read_ref` sends a FLAC take as WAV.

`presets.active_ref(p)` picks, in order:
1. the user's chosen take (`p["takes"][n]`, `p["use_take"]`, n up to the script's length;
   files in `%APPDATA%/VNReader/voice_refs/<id>/take<n>.wav`);
2. the bundled take (`p["sample"]`);
3. otherwise the designed voice (only user voices): it reads the first ~24 words of
   passage 1 (`presets.design_reference`).

The voice key gets `|ref:<hash>` (audio + transcript), so a new take means a new clone, and
`prune()` deletes the old one. An edited script (`p["script"]`, 3+ passages) adds
`|s:<hash>` for designed voices.

`voice_refs.save_take` trims silence and checks every clip before it is used: 4-10 s, not
clipped, loud enough, at least 18 dB above the background, plus `audio_qa.reference_ok`.
User takes are sent without a transcript (VoiceStudio transcribes them).

Other helpers: `close_to(p)` lists voices one setting apart or in `MEASURED_ALIKE`.
`sample_line(p)` and `STANDARD_LINE` give the previews. Narrator voices are kept for the
narrator (`voices.is_narrator_voice`). New characters get the leading voices first, then
supporting, then background (`voices.AUTO_ORDER`), the role's group first.

On load (`Config._load`):
- **v4 settings** go through `_migrate_presets_v5` (nothing re-cast at random): every old
  built-in id maps to the new voice of the same kind (`presets.LEGACY_PRESET_MAP`, all 50).
  Hand-picked characters (`preset_auto` False) keep the mapped voice even if it is shared;
  automatic ones that would collide get the next free voice. Every `voice_override` stays,
  except one pointing at an old built-in voice's own clone, which becomes the mapped preset.
  User presets stay (a "Like X" vibe follows the map; v4 group keys become tier groups);
  favourites, per-game voice names and removed voices follow the map. Takes recorded for
  old built-ins are not carried over (files stay). Notes go to the log
  (`cfg.migration_notes`).
- Settings older than v4 get the whole set replaced and every character re-cast
  (`_replace_presets`); the user's own `voice_override`s are kept.
- New built-in presets are added once (`preset_defaults_seen`); deleted ones never return.

### 8.3 Designs and keys (`app/voices.py`)

- `guess_gender(name)`: titles/family words (Mr, Onee-chan, Mother…), `-kun`/`-chan`,
  Japanese given-name lists, then `_gg` (own international list `_INTL_FEMALE` /
  `_INTL_MALE`, then `name_data.FEMALE` / `MALE`: US baby-name records, a name listed
  when >= 80 % of uses are one sex), then a Western `-a`/`-ah` = female rule (with
  `_A_MALE` exceptions: Luca, Nikita, Noah...), then Japanese name endings. Role words
  (`_ROLE_WORDS`: bishop, captain, guard...) are skipped, so "Bishop Mara" goes by
  Mara; a name made only of roles is "unknown". "man/guy" -> male, "woman" -> female.
- `effective(rec, presets, accent_override, name)`: final design = preset (or custom
  fields) + character accent/age/pitch overrides + global `accent_override`.
- `instruct(design)`: `"female, young adult, high pitch, japanese accent"`.
- `voice_key(design)`: `"<instruct>|<seed>"` (+ `"|<vibe>"` when set). **Same key = same
  VoiceStudio clone.** Mood variants are `"<key>#<mood key>"`.
- `pick_preset(gender, others, presets, role, narrator)`: an unused preset, round robin
  over categories in `AUTO_ORDER` (female: sweet, flirty, seductive, energetic, cool,
  mature, shy; male: lead, charming, rough, commanding), role category first, whisper
  presets last. Narrator only gets narrator presets.
- `custom_design()`: when presets of that gender run out (pitch/accent/vibe cycles,
  fresh unique seed).
- `age_variant()` / `related_voice()`: "Younger Zalton", "Old Zalton",
  "Zalton (young)" -> Zalton's voice one age step younger/older and one pitch step
  higher/lower (never below young adult).
- `complete_character(name, rec, others, presets)`: fills a new/legacy record.
- `clashes(chars)`: important characters (Main, or `CLASH_LINES`=20+ lines, not the
  narrator) sharing a voice (`sound_key`: override, else preset; custom designs never
  clash). The Cast card shows "Same voice as …" with *Give a different voice* (re-roll).

### 8.3b Cast groups

Exactly five chips: All · Male · Female · Unassigned · Main (`characters_view.FILTERS`,
with counts). Male/Female/Unassigned come from `rec["gender"]` (a guessed gender
counts; `unknown` = Unassigned), so a character is always in exactly one. Main is
`rec["main_cast"] is True` only, set by hand (star on the card, right-click, ⋯ menu);
taking it out writes `None` (automatic), so voice prep still makes 20+-line characters
ahead (`voices.in_main_cast`, `main_auto`). Moves: `_move_character(name, group)` in
`ui/window/voices.py` sets `gender_auto=False`; Male<->Female re-picks a preset of the
right gender, Unassigned keeps the voice, a `voice_override` is never replaced.
Removing from a group never deletes the character.

Portraits (optional, initials otherwise): click the card's avatar (grab from the
game screen with `RegionPicker`, paste, choose a file), drop an image on the card, or
Ctrl+V on the Cast page. They follow rename/merge and are deleted with the character
or game. New speakers get `ui/new_character_popup.py`: a no-focus, capture-hidden card
over the game (swap gender, Voice…, Main); new speakers met while skipping come as one
card when skipping ends. Setting: `new_character_popup`.

**Portrait from the speaker's face** (hotkey `face`, default Ctrl+Shift+F, and a button
on the bubble / mini-player): `_grab_speaker_face` (window/voices.py) grabs the game's
client area on a `faces` thread, `faces.find` runs SCRFD-2.5g (realistic / 3D faces) and
the deepghs anime YOLO (anime / Koikatsu-style) and merges them (NMS), then
`faces.crop` makes a square bust (hair to chest, `BUST_SCALE` face-heights wide). Back
on the UI via `bridge.faces_found`: one face is saved for `_cur_speaker` (set in
`_show_and_speak`); several open `FacePicker` (close-ups, click one; pressing the hotkey
again cancels); none falls back to the drag-a-box grab. The bust is cut by
`character_capture.cropper` clear of the dialogue/name areas when it can be.

**Automatic portraits** (setting `auto_portrait`, off; `app/character_capture/`, no Qt).
400 ms after a line from a speaker with no portrait (or an automatic one their sprite
could beat), `_auto_portrait` (window/voices.py) gathers a `CaptureRequest` on the UI
thread and runs `capture_pipeline.Pipeline.run` on a `portrait` thread; the outcome comes
back via `bridge.portrait_ready` and `_on_portrait_ready` saves it. Sources, in order:
1. *Sprite* (Ren'Py hook v9+): each `say` packet carries `spr` (image tag from
   `renpy.get_say_image_tag()` / `Character(image=)`, attributes, `get_image_bounds`,
   screen size). `HookSource.request_sprite` asks the game (command port) to draw that
   tag's displayable from the master layer, at its current show/animation time, over
   black and over white into `%TEMP%\VNReader\sprites` (no other folder is accepted);
   `renpy_extractor.matte` recovers the transparency. Uses `renpy.display.render.render`
   + `draw.screenshot` (what `render_to_surface` does in 8.5), so 8.1+ work.
2. *Game files* (`asset_extractor.AssetIndex` over `game_scripts.game_images.GameImages`,
   loose + .rpa): the exact image on screen, `image` statements of the character's tag,
   `images/<tag> <attrs>.png`, then the name in the path; GUI/bg/CG/buttons left out;
   neutral expressions preferred; results cached in `portrait_cache/assets/`.
3. *Screenshots* (`screenshot_extractor`): 4 frames over 450 ms; `ui_detector.build_mask`
   joins the OCR areas from Settings, OCR text boxes grown to their bordered panel, and
   panels remembered per exe (`portrait_cache/panels.json`, fractions). The speaker is the
   only face, or the face inside the sprite's bounds; otherwise nothing (never "the
   biggest face"). `cropper.candidate_crops` moves/tightens the bust off the panels.
4. *Cut-out* (optional, `portrait_segment` + `tools/get_face_models.py --seg`).
Each candidate is scored 0-100 by `quality_validator.assess` (face 25, sharpness 20,
UI 20, visibility 15, exposure 10, stability 10); mandatory fails (text or UI in the
crop, two people, uncertain speaker, cut-off face, fade, black frame) reject it. Saved
at >= `portrait_min_score` (85). `rec["portrait_src"]` is `manual` or `auto-<source>`
(+ `portrait_score`); a portrait without it counts as manual and is never replaced; an
automatic one is replaced only by a better source or +5 points. Failed attempts are not
retried (session keys; rejected assets on disk). `tools/portrait_harness.py` shows the
faces, mask, crop and score for a screenshot without starting the app. Models live in
`assets/models` (not in git: `python tools/get_face_models.py`); the two face finders are
bundled into the exe, the cut-out model never is.

### 8.4 `VoiceBank` (`app/voice_bank.py`)

Why: a VoiceStudio *design* (instruct + seed) re-invents the voice on every request, so
it drifts between sentences. A *clone* stays identical. For each design:
1. Synthesize a ~7 s reference with the design (`REF_STEPS=16`, deterministic retry
   seeds `seed + attempt*7919`, up to `MAX_TRIES=5`), reading the vibe's script
   (`VIBE_SCRIPTS`, e.g. sultry, sweet, dominant…).
2. Check it with `audio_qa.reference_ok`: >= 3 s, voiced share at least
   `voiced_min(gender)` (male 35 %, female 50 %, unknown 40 %), median F0 in range for
   the gender. Whisper presets may be unvoiced. Keep the clearest of up to
   `GOOD_TAKES=3`; stop early once `clear_enough()` (male 60 %, female 85 %).
   The estimator low-pass filters before decimating to 8 kHz, uses 45 ms frames, finds
   pitch down to 60 Hz and takes the first strong correlation peak (no octave errors).
   Measured: clean deep male speech 51-67 % voiced, whispers at most 15 % for every
   voice. `VNR_QA_DUMP=1` saves rejected takes to `%APPDATA%\VNReader\qa\`.
3. Save as clone profile `"VNR - <label> [<instruct> #<seed>]"`; store
   `settings.vs_voice_bank[key] = {"id", "label"}`.

Emotional variants (`MOOD_SCRIPTS`: seductive, aroused, whisper, happy, sad, angry):
the base clone reads a mood script and that take becomes the variant's reference
(`"VNR - <label> ~<mood> [<key>]"`). Whisper is special: clones ignore "whisper", so the
same design is asked for a whisper instead. `MOOD_KEYS` lets one mood be remade by
bumping its suffix (`aroused` -> `aroused2`). Variants are built in the background the
first time a line needs them; the line uses the base clone meanwhile.

Other API: `cached`, `enabled` (`save_vs_profiles`), `status` (ready/making/failed/""),
`retry`, `get_profile` (marks the key urgent so quiet-time work for it goes like a line),
`prewarm`, `forget` (after a re-roll, deletes clones), `variant`, `ensure_variant`,
`prune(used_keys)` (deletes clones no character/preset uses; `Config.used_voice_keys`),
`cleanup_legacy` (old v3 design profiles). Background work runs in `vs.idle()` when
"prepare ahead" is on, else `vs.background()`.

### 8.5 `VoicePrep` (`app/voice_prep.py`)

(`lines_by_speaker()` is the shared speaker → lines grouping, also used by AI casting.)

With a game's script known and `prepare_ahead` on: `plan()` finds the "main cast"
(characters with >= `MIN_LINES`=20 script lines) and the mood variants their lines use
at least `MIN_MOOD`=3 times. `_on_prep_plan` adds them to the Cast (so the voice made is
the one they'll use), skips names the player already heard under another name
(`shown_as_someone_else`), and `VoicePrep.start(jobs)` makes them in quiet time.

### 8.6 AI casting (`app/llm.py`, `app/ai_cast.py`, `app/profiles.py`, `ui/window/ai.py`)

Off by default (`settings.ai_cast`). The language model is used for three things only:
choosing a character's voice, creating a voice when none fits, and filling the casting
fields of a character's profile.

**Providers** (`llm.py`): `Provider(kind "online"|"ollama", url, model, key)`.
- Online: OpenAI-compatible `POST {url}/chat/completions` with
  `response_format=json_object`. Default `GEMINI_URL` (Gemini's OpenAI endpoint) and
  `GEMINI_MODEL` `gemini-3.5-flash`. Measured 25 Nov 2026: `gemini-2.5-flash` was closed to
  new users (404), and `gemini-3.8-flash` / `gemini-flash-latest` often answered 503 "high
  demand".
- Ollama: native `POST {url}/api/chat` with `format:"json"`, `think:false` (Qwen3
  otherwise thinks first) and `keep_alive:"30s"` (unloads, so OmniVoice gets the 8 GB GPU
  back). Default `qwen3:4b` (2.5 GB). Measured on the RTX 3060 Ti: 0.2 s per small reply
  warm, ~5 s to load, 34 s for three characters (GPU nearly full). The first call after
  installing a model took 65 s (warm-up).
- The key: `ai_online_key`, else `GEMINI_API_KEY` from the environment or a `.env` next
  to the exe / repo, in the working folder or in `%APPDATA%\VNReader`. `.env` is
  git-ignored and never bundled; the key is masked in **Save a report…** and never logged.
- `chat_json` retries a busy service (5xx, short 429) twice. `ask` / `chain`: the chosen
  provider, then Ollama when the online one fails (`FALLBACK_KINDS`: auth, no_key,
  rate_limit, blocked, network, timeout, bad_json, no_model, server) and
  `ai_fallback_ollama` is on. `LlmError.kind` is one of those or `not_running`.
- `test()` (Settings → Test connection) and `ollama_models()` (the model dropdown).

**Casting** (`ai_cast.py`):
1. `collect(script, speaker_tag, read_narrator)`: characters with 5+ script lines, most
   first. Each gets ~25 sample lines spread over the story, plus up to 4 lines by others
   that mention them (clues like "Mom").
2. `sample_for(online=True)` leaves explicit lines out (`is_explicit`: word list +
   aroused/seductive moods); Ollama gets them all.
3. `build_request`: the voice catalogue (`cfg.game_presets(game)`, this game's names,
   `taken` voices, `narrator_only`), the allowed roles, accents and each character's
   lines, mentions and profile (`profiles.for_prompt`: values + `set_by_user`).
   Batches: 15 characters online, 6 for Ollama. A batch with bad JSON or a blocked reply
   is split in two and tried again.
4. `validate`: known ids only (max 3), roles from `presets.ROLES`, adult ages only, profile
   keys only. A `new_voice` (`validate_new_voice`) needs a gender and a script of 3 takes.
5. `resolve(results, lines, presets, chars, targets)`: unique voices, most lines choose
   first. Voices held by non-targets stay theirs. Narrator voices are for the narrator
   only. If nothing ranked is free: the new voice, else `voices.pick_preset`.
6. `assign`: preset, `preset_auto=True`, `ai_cast=True`, `ai_why`, gender (only while
   `gender_auto`), role. Then the user's profile accent / pitch preferences
   (`rec["accent"]`, `pitch_override`) and the AI's profile fields (never over user
   fields). `make_voice` creates a `u-` preset named "<Character>'s voice" with
   `ai_made`, `made_for` = game, the model's script (`p["script"]`, so the key gets
   `|s:<hash>`) and a seed that makes its voice key unique.
7. `apply` (automatic, after a script is read): only `eligible` records change, meaning
   no `voice_override`, `preset_auto` not False and not heard yet (`unmet` or 0 lines).
   New names become `unmet` records (hidden until they speak). Everyone else gets
   `rec["ai_suggest"] = {"preset", "why"}`, shown on their card with Use / dismiss.
- `run()` is the whole game, cached in `<settings folder>/ai_cast/<game>.json` by
  `script_hash` (names + line counts). Re-cast (Settings) and every per-character
  request bypass the cache.
- `recast_one` / `apply_one`: one character, a proposal first (nothing changes until
  Apply; a new voice is made on Apply). Regenerate passes `do_not_suggest`.
- `ask_profile` / `apply_profile`: regenerate the AI fields of one profile.
- **A voice from the profile** (`voice_from_profile`; Cast card → Identity → "Make a voice
  from this profile", `AiMixin._voice_from_profile`): a brand-new voice instead of the
  nearest preset. The AI designs it (`ask_design`) when AI casting is on, else
  `design_from_profile` reads the profile's words (energetic / sweet → higher pitch;
  deep / stern / mature → lower; older / queen → middle-aged; whisper → whisper;
  role words → the voice group). If the AI fails, the profile's words are used.
  - The user's accent / pitch fields and gender are used exactly, and ages stay adult.
  - The reference script is the character's **own lines** (`_own_script`: three 25-45
    word takes), so the clone copies how they talk.
  - Shown first (`RecastDialog`), made on Apply. An AI-made voice they had before is
    deleted when nothing else uses it.

**In the window** (`ui/window/ai.py`, `AiMixin`): `_on_script_ready` calls
`_start_ai_cast()` first. While it runs, `_start_voice_prep` waits (`_ai_busy`), and
`_on_ai_cast_done` applies the result, then starts voice prep, also after a failure (a
toast says the voices were picked the usual way).
- Requests run on threads. Results come back through `bridge.ai_cast_done` /
  `bridge.ai_profile` or the dialog's own `_done` signal, and are written on the UI
  thread only.
- `_ai_recast_char` opens `RecastDialog`: now vs AI suggests, Hear it, Regenerate, Apply.
  It warns when the voice was picked by hand.
- `_edit_profile` opens `ProfileDialog` (edits become `source: "user"`; Regenerate AI
  fields).
- `_ai_recast_quietly` re-asks for characters whose voice was removed from the game.
- `_char_info` builds a character's sample from the script, else from the lines heard
  this session (OCR games).

**Profiles** (`profiles.py`): `rec["profile"] = {field: {"value", "source": "ai"|"user"}}`
per game. Fields: personality, description, story_role (separate from the casting
`role`), speaking_style, voice_direction, accent, pitch, notes. A new character gets
only facts (`basic()`: the narrator's story role). `merge_ai` never touches user
fields and, with fewer than 5 lines, fills only description / story role / speaking
style. Profiles follow rename and merge (dst's own wins), and older records load with
an empty profile.

**Per-game voices** (`Config`): `game_presets(game)` (all voices minus
`games[g]["removed_voices"]`) is what this game casts from (`character()`, the voice
picker, `pick_preset` callers, AI casting). `voice_names(game)` / `voice_name(game, pid)`
/ `set_voice_name` are a voice's name in one game only (`games[g]["voice_names"]`; the
voice key ignores names, so nothing is remade). `remove_voice` / `restore_voice` act on
one game only. `preset_auto` False marks a voice picked by hand (`_char_voice`,
re-roll).

---

## 9. Emotion (`app/emotion.py`)

`parse(text, act, vocalize, tags, strength, hint) -> Directed(spoken, mood, variant,
speed, directions)`.

1. `_extract()`: `*stage directions*` (also with one lost asterisk from OCR) and
   `(sighs)`-style parentheses that are known actions become placeholders. `I *really*
   like you` (one emphasised word mid-sentence) is kept as text.
2. Each direction matches `MOODS` in priority order (regex triggers at word starts):
   climax, aroused, seductive, begging, dominant, submissive, tender, kiss, whisper, shy,
   scared, playful, laugh, happy, drunk, sleepy, sad, jealous, soft, cold, angry,
   disgust, pout, confused, surprised, sigh. Each `Mood` has a `variant` (one of
   `VARIANTS` or `""`), a `speed`, an optional expression `tag` and a `shape`
   (`trail`: `.` -> `…`; `breathy`: also `,` -> `…`; `exclaim`: -> `!`).
3. With `vocalize`, sound actions are performed instead of dropped (`_VOCAL`):
   `*moans*` -> "Mmmh…", `*kisses*` -> "Mwah.", `*giggles*` -> `[laughter]` if supported…
4. Without a direction, the hint from the speaker tag is used; else moods are inferred
   from the dialogue: `(inner thought)` -> thought, moan words -> aroused, hearts ->
   seductive, `~` -> playful, 2+ ALL-CAPS words or `!!` -> angry/excited, stutters
   (`I-I`) -> shy/scared, many ellipses -> shy.
5. Hearts, notes, `~` are removed; shouted caps are lowered (so TTS doesn't spell
   "WHAT"); text is tidied and capitalized.
6. `strength`: subtle (half the speed change, no variant voices), normal, strong (1.5x);
   speed clamped to 0.7..1.3. `loud`/`soft` adverbs tweak speed and shape.

`plain(text)` (emotion off): only strips directions/hearts, neutral voice, speed 1.0, no
tags. `add_tags(text, supported)` adds tags for sounds in the dialogue ("Ahaha" ->
`[laughter] Ahaha`, "Eh?!" -> `[question-ei]`); `strip_tags` removes them.

**Speaker-name tags:** `split_speaker_tag("Zalton (thinking)") -> ("Zalton",
"thought")`; known tags map to moods (`mood_of_tag`), neutral tags (off-screen, V.O.,
phone, radio, flashback…) map to `""`, unknown tags (`Bro (Mark)`) keep the full name as
its own character. `tag_effect()` gives `"phone"`/`"radio"`. Hints are `"mood+effect"`
strings (`split_hint`).

**Emotion switches:** `settings.emotion` (master), per-game `games[g]["emotion"]`
(overrides the master), per-character `rec["emotion"]` (only while emotion is on);
combined in `Config.emotion_on(game, speaker)`. `expressive` (act out directions),
`emotion_voices` (use variant clones), `vocalize`, `emotion_strength`.

---

## 10. OCR in detail

### 10.1 Capture (`app/sources/capture.py`, `app/winapi.py`)

`CaptureSpec(mode "screen"|"window", text, name, exe, title, hwnd, background)`. In
window mode, areas are **fractions of the game window's client area** (so they survive
moving/resizing the window), stored per exe in `settings.regions_by_exe[exe.lower()] =
{"text": [fx,fy,fw,fh], "name": [...]|None, "aspect"?}`. In screen mode they are physical
pixels (`ocr_text_region`, `ocr_name_region`). `grab_pair()` cuts both areas from **one**
frame so the name and dialogue always belong together. `background=True` uses
`PrintWindow(PW_RENDERFULLCONTENT)` so the game can be covered; some games block that
(black image) and the user is told to keep the game visible. Minimized windows return
`(None, None)`.

`winapi` also provides: `list_windows`, `find_window(exe, title)`, `window_at(x, y)`,
`foreground_window`, `foreground_kind`, `is_away`, `client_rect_screen`, `exe_path`,
`send_advance`, `capture_window`, `dark_title_bar`/`title_bar` (DWM title bar colours),
`make_overlay(hwnd)` (no-activate tool window **excluded from screen capture** with
`WDA_EXCLUDEFROMCAPTURE`, so the floating bubble/mini-player never appears in OCR),
`keep_topmost`, `ADVANCE_KEYS`.

### 10.2 Engines

- `make_ocr(opts, limit=960, gpu=None)`: PaddleOCR when `engine == "paddle"`, the
  language is English and `rapidocr`/`onnxruntime` import; else `WindowsOcr`. Whole
  screenshots use `limit=1920, gpu=True`.
- `PaddleOcr` (`paddle_ocr.py`): shared RapidOCR engines per `(gpu, limit)`, PP-OCRv6
  small det+rec, no classifier, `MIN_SCORE` 0.5, DirectML GPU with automatic CPU
  fallback (`gpu_failed`). Accents stripped (`_plain`). With a learned dialogue colour,
  a colour-masked re-read removes busy backgrounds (`_with_learned_colour`).
  Measured: 37/38 exact lines vs 30/38 for PP-OCRv4; ~57 ms per box on CPU.
- `WindowsOcr` (`ocr_source.py`): `winocr` on its own asyncio loop. `read_dialogue`
  reads the cleaned and the plain image and keeps the better (plain wins when it is a
  superset, e.g. it kept a name on a coloured box). A short top line is re-read from
  tight crops with several clean-ups that vote (`_reread_line`, `_vote`,
  `_name_variants`). CJK joins words without spaces.
- `read_name(img, opts)`: tight crop around the text, several clean-ups, vote,
  `clean_name_read` junk guard (max 30 chars / 4 words, not a menu word, mostly letters),
  lowercase names capitalized.

### 10.3 Preprocess (`preprocess.py`)

Modes (`settings.ocr_mode`): `learn` (default: auto + this game's learned text colour),
`auto` (Otsu threshold, minority class = text), `color` (pixels within `tolerance` of
`text_color`), `off`. `process()` upscales 3x (<150 px tall) or 2x and pads 12 px;
`signature()` is a 96x24 fingerprint for change detection. Boxes from OCR are converted
back to the captured area's pixels.

### 10.4 Filter and repair (`ocr_filter.py`)

- `filter_lines(lines, ignore_words, lang) -> FilterResult(lines, boxes, dropped,
  corrections, top_styled)`: drops rows that are >= 60% menu words
  (`DEFAULT_IGNORE_WORDS`: Back, History, Skip, Auto, Save, Load…), tiny text
  (< 55% of the median height), junk (`junk_reason`: no letters, mostly symbols, no
  vowels, scattered single characters; moans/hums allowed), and strips menu words glued
  to line edges.
- `repair_ocr()`: safe whole-token fixes: I'm/I'd/I'll/I've variants, apostrophe read as
  a letter (`itrs` -> `it's`), `@` for `a`, split or glued contractions, missing space
  after a comma, two words glued together. Never touches names or game words.
- `correct()`: `repair_ocr` + per-word fixes (`_CONFUSIONS` like `rn`->`m`, `0`->`o`, and
  distance-1 spell-fix for lowercase words of 4+ letters). Protected: names, game words,
  `VN_WORDS` (anime/VN and adult vocabulary), interjections, stutters, drawn-out sounds,
  cut-off words. Off with `ocr_autocorrect=False` (then only `repair_ocr`).
- `unknown_words()`: candidates for the per-game **word memory** (a word seen in 3
  different lines, `Config.LEARN_AFTER`, is trusted and never auto-corrected).
- `text_quality()`, `word_score()`: compare reads.

### 10.5 Name splitting (`name_split.py`)

`split_name(lines, known, mode, boxes, styled) -> (speaker, dialogue)`. `name_mode`:
`never`, `always`, `auto`. In auto, the top line is the name when it matches a known
character (fuzzy), or it stands apart (bigger gap / different indent, `separated_top`)
or is styled differently (colour/size, `top_line_styled`) and looks like a name, or it's
short ALL CAPS over normal text, or (no layout info) it passes strict name rules; also
inline `Name: text` / `Name「text」`. **When unsure, it's narration** (never cut
narration).

### 10.6 Name colours (`name_colour.py`)

Learns each character's name colour (8 samples). Only used when every two characters'
colours are >= 60 apart (`colour_coded`); then a garbled name within 45 of a known colour
is that character (`guess`). Ren'Py scripts seed colours from `Character(color=...)`.

### 10.7 Dialogue text colour learning

`Config.record_text_colour(game, rgb)`: after 5 agreeing lines (within 40), it becomes
`games[g]["text_color_auto"]`, used by `learn` mode and PaddleOCR's colour-masked re-read.

---

## 11. Ren'Py support (`app/game_scripts/`)

- `detect.py`: `game_root(path)` (folder or exe), `detect(path)` -> `"renpy"` (has
  `renpy/`, or `game/` with `.rpa/.rpy/.rpyc`) or `"unknown"`; `find_exes()` (skips
  uninstallers, crash handlers, python, `-32` builds…); `exe_stem()` removes versions and
  platform suffixes (`Studio_Hearts-0.6.1-pc.exe` -> `studiohearts`); `best_exe(exes,
  old)`; `game_title(path)` reads `define config.name` from `options.rpy` (loose or in an
  `.rpa`).
- `rpa.py`: reads RPA-2.0/3.0 archives. The index is a pickle and **must never be
  trusted**: `_SafeUnpickler` refuses every class except a few that build plain
  bytes/str.
- `renpy_script.py`: `parse(sources)` finds `Character(...)` definitions (display name,
  colour; names with `[variables]` are dynamic = "") and say statements (`tag "text"`,
  `extend`), skipping python blocks and `tl/` translations; text tags removed.
  `Script.next_line(id)` gives the next line in the same file. `Matcher.match(ocr_text,
  name)`: word-index candidates, `SequenceMatcher` ratio, +0.03 for lines just after the
  last match, +0.02 when the speaker matches, threshold 0.8. `speaker_sure` is false
  when the same words are said by several characters or the line is < 3 words.
  `fill_vars()` fills `[variables]` from the OCR text.
- `renpy_hook.py`: `PORT = 47811`, `VERSION = 2`, `FILE = "zz_vnreader_hook.rpy"`,
  first line starts with `# VN Reader hook`. The template works on Ren'Py 7 (Python 2)
  and 8 (Python 3) (no f-strings) and never raises in the game. It registers
  `config.all_character_callbacks` and `config.periodic_callbacks`; it sends the line on
  `show_done`/`end` so the name box is up, reading the name from the say screen's `who`
  variable, else `str(character)` + prefix/suffix. `install`, `uninstall` (only deletes
  our own file + compiled copies), `installed`, `installed_version`, `needs_update`.
  The game must be restarted after installing/removing. An older hook is updated
  automatically (`MainWindow._update_hook`); a game that had the hook gets it back in a
  new version's folder.

Per-game `text_source`: `auto` (hook when live, else script + OCR), `hook`, `files`
(script + OCR), `ocr` (OCR only). Status bar chip: "Text: game (live)" / "Text: script +
OCR" / "Text: OCR".

When the hook delivers a line, `_prefetch_next()` makes the script's next lines ahead:
with `prepare_ahead`, `AHEAD=3` lines (the next on tier `bg`, the rest `idle`); without,
the first sentence of the next line only. A new line bumps `_ahead_token`, which makes
old guesses stale.

**Learned names and variables** (`renpy_script.Learned`, saved per game as
`games[g]["script_learned"]`): from the hook's exact lines only (never OCR), the app
remembers the name the game showed for a tag defined as `Character("[player]")` (often
the hero) and the values of `[variables]` in dialogue (only when the filled script line
equals the shown text exactly). A tag or variable seen with two values is no longer
trusted. The look-ahead uses it (`_ahead_line`) and skips, rather than stops at, a line
it can't predict. Before this, every line of a variable-named character was made on
the spot: replaying Eden's log, the next line was predicted 55.7 % of the time before,
95.9 % after.

---

## 12. Data on disk

All in `%APPDATA%\VNReader\` (`config.config_dir()`):

| File | What |
|---|---|
| `settings.json` | everything in `Settings` (section 12.1), written atomically via `.tmp` + replace |
| `playlog.json` | play history `{"version": 1, "games": {name: {...}}}` |
| `achievements.json` | achievement unlocks and counters (section 12.5) |
| `vnreader.log`, `vnreader.old.log` | app log (rolls at 1 MB) |
| `latency.log`, `latency.old.log` | one line per spoken line with stage timings (rolls at 512 KB) |
| `auto-backup-*.zip` | automatic backups before relinking a game (keeps 5); written as `.zip.part`, then renamed; a failure shows a warning |
| `*.before-restore` | copies kept when a backup is restored (every file in the zip is validated first) |
| `*.corrupt-<time>.json` | a damaged `settings.json` / `playlog.json`, kept before starting fresh (`app/jsonfile.py`; a leftover `*.tmp` from an interrupted save is recovered first; a toast says what happened) |
| `covers\*.jpg` | Games library cover art (480×270), named by a hash of the game name; survives the game folder being deleted, follows renames and merges |
| `qa\*.wav` | rejected voice reference takes, only with `VNR_QA_DUMP=1` |

### 12.1 `Settings` fields (`app/config.py`)

Voice server: `voicestudio_url` (`http://127.0.0.1:3900`), `voicestudio_api_key`,
`vs_autostart`, `vs_exe`, `vs_model` (`"tts-1"`), `save_vs_profiles`, `vs_quality` (`fast`/`balanced`/`best`,
default best), `quick_start`, `prepare_ahead`, `vs_voice_bank` (voice key -> {id, label}).

Appearance: `theme` (`system`/`light`/`dark`), `accent_color`, `read_font_px` (21),
`density` (`comfortable`/`compact`), `ui_scale` (restart), `reduce_motion`.

Playback: `volume`, `speed` (0.5..2), `muted`, `read_narrator`, `read_names`,
`pause_when_away`, `audio_cache_mb` (24).

Reading/OCR: `name_mode`, `ocr_text_region`, `ocr_name_region`, `ocr_language`
(`en-US`), `ocr_profile` (= the current game's name), `target_window` (`{"title",
"exe"}` or None = whole screen), `background_capture`, `regions_by_exe`, `ocr_engine`
(`paddle`/`windows`), `ocr_gpu`, `ocr_mode` (`learn`), `text_color`, `color_tolerance`,
`ignore_words`, `ocr_autocorrect`.

Fix-ups: `fixups_global` (list of rules), `fixups` (game -> rules). A rule:
`{"find", "replace", "whole_word", "case_sensitive", "regex"?, "hits"?, "last_used"?}`.

Voices: `voices` (game -> name -> character record), `presets`, `accent_override`,
`preset_defaults_seen`, `presets_version`.

Emotion: `emotion`, `expressive`, `emotion_voices`, `vocalize`, `emotion_strength`.

AI casting (section 8.6): `ai_cast` (False), `ai_provider` (`online`/`ollama`),
`ai_online_url`, `ai_online_model` (`gemini-3.5-flash`), `ai_online_key` (""=
`GEMINI_API_KEY`), `ai_ollama_url` (`http://127.0.0.1:11434`), `ai_ollama_model`
(`qwen3:4b`), `ai_fallback_ollama` (True). Voices page: `voices_used_filter`
(`all`/`used`/`unused`).

Hands-free and skipping: `auto_advance`, `advance_key` (`enter`/`space`/`click`/`ctrl`),
`advance_delay` (0.8 s), `skip_threshold_ms` (700), `quiet_skip`, `skip_short`.

UI state: `hotkeys` (`DEFAULT_HOTKEYS`: toggle F9, replay F10, pause F11, stop F8,
advance F7, areas F6), `cast_group`, `show_tray`, `close_to_tray`, `tray_hint_shown`,
`sidebar_collapsed`, `inspector_open`, `inspector_width`, `show_chat_head`,
`chat_head_pos`, `float_style` (`bubble`/`mini`), `mini_player_pos`, `setup_done`,
`bookmarks` (Quotes: `{"game", "speaker", "text", "t", "note"}`).

Migration flags: `whisper_fix`, `quality_v3`, `ocr_mode_v8` (old settings missing them
are migrated once in `_load`).

Unknown keys in the JSON are ignored on load; a broken file gives default `Settings()`.

### 12.2 Game record (`settings.games[name]`)

```jsonc
{
  "exe": "StudioHearts-0.6.exe", "title": "window title", "path": "D:\\Games\\SH-0.6",
  "engine": "renpy" | "unknown", "renpy_name": "Studio Hearts",
  "text_source": "auto" | "hook" | "files" | "ocr", "hook": true,
  "lines": 4211, "last_played": ts, "emotion": null | true | false,
  "words": [...], "learned": {"word": count}, "blocked": [...],   // word memory
  "text_color_auto": [r,g,b], "colour_samples": [[r,g,b], ...],
  "milestones_seen": [...], "tags": [...],
  "removed_voices": ["f-kuudere"],            // voices taken out of this game only
  "voice_names": {"f-sakura": "Aunt Mae"},    // this game's own names for voices
  "script_learned": {"names": {"mc": "Orion"}, "vars": {"[player]": "Orion"}, "unsure": []}
}
```

**Games are keyed by name** in `games`, `voices` and `fixups` (settings.json) and in
`playlog.json`. Renaming a game moves all of them (`Config.rename_game`,
`PlayLog.rename`).

### 12.3 `playlog.json` per game

`{"sessions": [Session...], "seen": [line ids], "notes": "", "hidden": false,
"script_lines": N}`. `Session`: `start, end, seconds (counted play time), lines, words,
new_chars, delays (voice delays s, max 500), sources {"hook"/"script"/"ocr": n}, fixed,
days {"YYYY-MM-DD": seconds}`. Saved every 30 s by `PlayClock.tick` and on session end.
Helpers: `records()`, `per_day()`, `last_days()`, `current_streak()`, `lines_per_hour()`,
`milestones()` / `milestone_states()` (100…50,000 lines; 1…500 hours; 500…5,000 lines
with one character; 3/7/30-day streaks; kept for compatibility, the toast now comes
from achievements), `fmt_duration`.

### 12.5 Achievements (`app/achievements/`, `achievements.json`)

- `defs.py`: every achievement (`Ach`: id, category, title, desc, Lucide icon, rarity,
  metric, goal, scope "global" | "game", hidden). Most come from `tiers(...)` (one line
  per tier); ids are `<family>.<goal>` and must never change. Rarity sets the XP
  (common 10, uncommon 25, rare 50, epic 100, legendary 250); level L needs
  `25·L·(L−1)` XP. `check_registry()` is run by the tests and `--selftest`.
- `facts.py`: `build(playlog, cfg, store)` works every metric out from recorded data
  only: sessions (hours, lines, words, longest, start hour, voice delays), per-day
  seconds (days, streaks, weekends, gaps), characters (met, first_seen, lines, hand-picked
  voices, portraits, AI cast), presets, game status / rating / review / favourites,
  story % (the Games page rule). Each metric has a timeline where history allows, so
  the date a goal was reached is the session or day that crossed it.
- Counted from when achievements were added (`TRACKED`, nothing to rebuild them from):
  `voiced` (playback started: `queue.on_start`), `generated` (a fresh VoiceStudio clip:
  `SpeechQueue.on_made`) and `presets_heard`, globally and per game. The page says
  "Counted since <date>" for them.
- `engine.py`: `evaluate()` gives a `Progress` per achievement (global, then each game's);
  `check()` is the only thing that unlocks: once each, never taken back. Achievements
  not known before (first run, or added in an update) that past play already met unlock
  quietly with their reconstructed date, and one toast says how many.
- `achievements.json`: `{"version", "tracked_since", "known": [ids], "unlocked":
  {"<id>" | "<id>@<game>": {"at", "reached", "seen"}}, "counters": {"global", "games"}}`,
  read and written like playlog.json (`jsonfile`, `.bak`, snapshots, a newer or damaged
  file kept as a copy). Renames and merges move a game's unlocks and counters; a removed
  game's unlocks stay.
- Checks (`ui/window/achievements.py`): every 25 lines, once a minute, at session end and
  when the page opens; ~10-40 ms. The unlock card (`ui/achievement_toast.py`) shows over
  VN Reader when it's in front, else bottom-right of the game (hidden from capture), else
  a tray notice; settings `ach_notify`, `ach_over_game`.

### 12.4 `Config` methods worth knowing

Loading/saving: `save()` (immediate, sequence-numbered so an older snapshot never
overwrites a newer one), `save_soon()` (background writer at most every 1.5 s, for
per-line counters), `flush()`.

Characters: `characters(game)`, `character(game, speaker)` (creates with a fresh design),
`design(game, speaker)`, `update_character`, `count_line`, `delete_character`,
`rename_character` (old name kept as alias; renaming onto an existing one merges),
`merge_character(src, dst)` (also adds a fix-up rule src -> dst), `alias_map`,
`tagged_pairs` / `fold_tagged` (fold old `X (tag)` records into X), `absorb_broken`
(records named like program code from an old hook), `used_voice_keys`.

Games: `game_info`, `touch_game`, `recent_games`, `delete_game`, `rename_game`,
`relink_exe(game, old, new)` (new exe name; reading areas and target window follow),
`merge_game(src, dst)` (characters, fix-ups, counts move; dst wins), `emotion_on`.

Words/colours/fix-ups: `game_words`, `word_entries`, `learn_words`, `add_game_word`,
`remove_game_word` (also blocks re-learning), `learned_text_colour`,
`record_text_colour`, `game_fixups`, `all_fixups` (global + game), `window_regions(exe)`.

Thread safety: `cfg._lock` (RLock) guards mutations; background code (VoiceBank) takes it
when writing `vs_voice_bank`.

---

## 13. User interface

### 13.1 Shell

`shell.py`: `Sidebar` (collapsible, Ctrl+B), `Page` (header with toolbar, height
`theme.HEADER_H`=56), `FadeStack` (page switching), `StatusSegment` (status bar items),
`TabsAdapter` (lets old code call `self.tabs.setCurrentIndex(i)`). An **inspector** panel
on the right of the Read page (Ctrl+I, resizable, width saved).

Pages (stack index) and the tabs inside them. Shortcuts kept their old numbers.
`MainWindow.PAGES` lists `(title, icon, shortcut, content attribute)`; switch with
`tabs.setCurrentWidget(view)`, never an index. `TabsAdapter.register(view, page,
inner=(stack, i))` reveals a tab inside a page.

| # | Page | Shortcut | Module |
|---|---|---|---|
| 0 | Read (tab: Screenshot, Ctrl+2) | Ctrl+1 | `main_window._build_read_page` + `dashboard.py`, `screenshot_view.py` |
| 1 | Cast (tab: Fix-ups, Ctrl+5) | Ctrl+3 | `characters_view.py`, `fixups_view.py` |
| 2 | Voices | Ctrl+4 | `presets_view.py` |
| 3 | History | Ctrl+6 | `history_view.py` |
| 4 | Games | Ctrl+7 | `games_view.py` |
| 5 | Settings | Ctrl+, | `settings_view.py` |

Other window shortcuts: Ctrl+Enter start/stop reading, Ctrl+K command palette,
Ctrl+Shift+S game setup, Ctrl+Shift+M mini-player, F12 focus mode (hide sidebar and
inspector), F1 shortcuts sheet. Global hotkeys (work while the game has focus) are in
`settings.hotkeys` and registered with `RegisterHotKey` (`MOD_NOREPEAT`) on the main
window's HWND.

### 13.2 Pages

- **Read**:
  - The header has Start/Stop reading, Speak names, then the area/setup/inspector icons
    (tooltips name their hotkeys).
  - The line card:
    - Until the first line, `StartSteps`: game, areas or hook, start reading, each
      ticked off from app state.
    - Then the line in large type with the sentence highlight, the speaker's avatar
      (busy arc while their voice is made) and the speaker colour on the left edge
      (`EdgeBar`).
    - The VoiceStudio-offline `Banner` (Start VoiceStudio / Use Windows voices for now)
      appears above it when needed.
  - The transcript: a hover toolbar (hear again, correct in place with F2 + Add to
    Fix-ups, copy), click a name to filter, mood pills, `LINE_ACTIONS` incl. "Wrong
    mood…". A "Screenshot" tab sits beside it (drop or Ctrl+V an image anywhere on the
    page).
  - The bottom bar: pause/stop/replay, volume, then the speaker, line progress and a
    level meter.
  - The side panel (Ctrl+I):
    - Playback: Auto-advance, speed 1×/1.25×/1.5×/Custom… popover.
    - "Text: game (live) ✓", which folds Live area + Areas while the hook delivers.
    - Live area: the last frame, dimmed, while stopped.
    - Areas: one list of status, rule and edit buttons.
    - Cast: ▶, a voice dropdown, "No voice yet", "Preparing main cast: n/N".
- **Screenshot** (tab of Read): boxes for name and dialogue, the read speaker and line
  (editable), Read again, Copy, Add fix-up; thumbnails of this session's screenshots
  (memory only).
- **Cast** ("Characters | Fix-ups" tabs): a master-detail editor of the current game's
  characters.
  - Group by voice type, colour, name or lines; filters (All/Female/Male/Unassigned/main
    characters).
  - Per character: the voice card with its status badge (+ Retry), Change voice
    (`VoicePicker`), ✨ re-roll, Moods demo.
  - Three folding sections: **Voice** (accent, age, pitch, custom voice), **Sound**
    (effect, speed, volume, mute, emotion), **Identity** (role, gender, colour; rename,
    merge, delete).
  - "Merge mood duplicates" folds `X (tag)` records. "Re-assign voices" re-picks every
    voice, with Undo.
  - Search (`characters_view.search_text`) covers name, aliases, voice name (this
    game's), its own name, gender, role, AI / picked-by-you and profile text. Every
    word must match, in any order.
  - **Filters** popover (`FILTER_GROUPS`: voice status, gender, voice type, heard, role,
    story role). Groups combine with AND, options within a group with OR, and the
    gender chips combine too. It shows "Filters · n", a "12 of 87" count, Clear all and
    an empty state. `facets` / `char_matches` are pure. The state survives reloads;
    filtering never writes records.
  - Cast cards:
    - an "AI cast" / "Picked by you" pill with the AI's reason;
    - an "AI suggests …" bar (Use / ✕);
    - **Recast with AI**;
    - a **Profile** part in Identity (summary, AI fields marked, Edit profile…).
  - Rows: an AI pill, and ✨ when there's a suggestion.
  - Previews say the character's own last line.
- **Voices** (the casting studio):
  - Filter chips: All, the 6 groups, ★ Favourites. A gender toggle (any / female /
    male) combines with them.
  - Sort by group or by name (`preset_sort`).
  - **All voices · Used here · Not used** (this game's characters; `voices_used_filter`).
    With Not used: "Remove these N voices from this game".
  - **Per game:**
    - The name field renames a voice in this game only, with an "Original name: …" reset.
    - The trash button removes it from this game only. Its characters get another voice
      (from the AI when it's on), and Undo is offered.
    - A "Removed (N)" chip restores voices.
    - An AI-made voice removed from its own game, and used nowhere else, is deleted.
  - "Made for this game" / AI pills on AI-made voices. A count under the list.
  - **New voice** opens a form (`NewVoiceDialog`: name, gender, adult age, pitch, accent,
    whisper, group, note, optional script); the new voice is selected.
  - Search by name / personality / texture / gender / group / roles.
  - ★ per voice, also shown first in the voice picker. A ● on rows used in this game.
  - A details panel:
    - personality, texture, pace and sample line;
    - the backend identity (designed: instruct + seed; or real recording + source;
      made or not);
    - voices that sound close;
    - previews: your own text, "Standard line" (the same sentence in every voice) and
      "Character sample", in a chosen mood (the 6 real emotion variants);
    - "Use for…", "Prepare voice" and the edit fields.
  - **Reference** section (`ui/reference_panel.py`):
    - the 3 takes with word counts;
    - Copy script, Edit / Save / Cancel, Reset to default;
    - per take: Record (microphone via `audio/recorder.py`, stops at 10 s), Upload, play,
      delete, a status chip with the reason a clip can't be used, and "Clone from this
      take";
    - the reference source.
  - Status per voice (ready / generating / failed + retry) and which characters use it.
- **Fix-ups** (tab of Cast): rules table (find, replace, whole word, match case, regex, used count),
  live Test box, import/export rules, suggestions; game word memory as chips (learned
  ones dimmed).
- **History**: every line this run, grouped by reading session with pinned headings;
  multi-select, double-click to replay, Play all, search, character filter, copy, export
  (`export.py`: txt, md, srt with caption timing 1-8 s); Quotes tab (bookmarks with
  notes).
- **Games**: library list of **cover cards** (`games_view._CoverRow`: the game's menu
  art from `app/covers.py`, or an accent gradient turned by the name; dark scrim, title
  and status in `ON_ACCENT`, "Game hook" / "Folder missing" badges, accent ring on the
  selected game). Covers are made in a `cover` worker once per run and arrive through
  the view's `cover_ready` signal. The selected game's page: the art as a 170 px banner,
  four bento `StatCard`s (play time with a 14-day sparkline, lines read with lines per
  hour, streak with a "Today" chip, story % with a bar), then **Play time** history
  (`PlayTimeHistory`: any month, ‹ › 10 days at a time, keys Left/Right and
  PageUp/PageDown), heatmap, story progress (script lines seen / total), characters,
  sessions, records, achievements (that game's), notes, hide. Menu: change folder (new version), hook
  on/off, open folder, export history to CSV, rename, merge into another game, delete,
  play (start the .exe), continue (switch + start reading).
- Covers: "Point to new version…" when the folder is gone, double-click / Enter / hover
  "Continue", darker scrim over bright art.
- **Achievements** (Ctrl+8, `achievements_view.py`, painted cards from `ach_widgets.py`):
  level ring and XP, unlocked / locked / points / completion, "Almost there", rarity
  counts, recently unlocked, then every achievement grouped by category with search,
  status (all / unlocked / locked), scope (all / global / one game), category chips and
  sort. Hidden ones show as "Hidden achievement" until unlocked (and can't be searched
  for). Clicking a card opens its details: dates, exact progress, the tiers of its family.
- **Settings** (search across every section with palette matching): sections
  (`settings_view.SECTIONS`): Appearance, General (incl. subtitles), Text
  recognition (engine, GPU, mode, colour, language, Test OCR), Hotkeys, Voice
  (VoiceStudio URL/key/exe/autostart, quality, quick start, prepare ahead, emotion
  switches and strength, read narrator/names, skip rules), Auto-advance, Text clean-up
  (ignore words, autocorrect), Data & performance (backup/restore, audio cache, clear
  cache, health check `_diagnostics`), Logs (`logs_view.py`, live `applog` with source
  filters).

### 13.3 Floating controls and overlays

- `subtitle_window.py` `SubtitleWindow`: film-style subtitles over the game.
  - It shows the line with the sentence highlight and the name in the speaker's colour.
  - It's frameless and top-most, never focused, invisible to capture, and draggable.
  - Settings: `show_subtitles`, `subtitle_pos`, `subtitle_opacity`; hotkey
    Ctrl+Shift+T.
- Setting `float_in_capture` (off): the bubble, its control pill and the mini-player
  are visible to screen sharing / screenshots (`winapi.set_capture_hidden`, applied in
  `_apply_chat_head`). Subtitles and popups always stay hidden from capture.
- The bubble and mini-player show "Paused: the game isn't in front" / "Skipping…" with
  Resume. The mini-player keeps stop / mute / reading switch for hover, and has every
  control in its menu.

- `chat_head.py` `ChatHead`: a round always-on-top bubble that snaps to screen edges;
  click for a control pill (start/stop, pause, replay, auto, mute), double-click opens
  the window, right-click menu. `mini_player.py` `MiniPlayer`: a compact card like a
  music mini-player: grip and close button, the speaker's avatar as "artwork", name with
  mood pill, a two-line excerpt with the sentence highlight, a control row that is always
  visible (reading toggle lit while reading, auto-advance, replay, a round primary
  pause/resume button `_Primary` in inverted `TEXT`/`PANEL`, stop, mute lit when muted,
  open) and a progress bar. Same interface as the bubble (`update_state`, `set_line`,
  `set_progress`, `set_level`, `place`, `set_shown`). Both use `winapi.make_overlay`
  (never take focus, invisible to screen capture). Choice: `float_style`.
- `region_picker.py` `RegionPicker`: full-screen overlay to drag the name box, then the
  dialogue box (F6; Enter skips the name; Esc cancels). "Find them for me" auto-detects
  both after a countdown (`CountdownBadge`, `_auto_detect_areas` ->
  `screenshot_reader.areas_from_result`).
- `AreaFlash`: outlines the area on screen for 1.5 s (eye button).
- `setup_wizard.py`: first-launch guide (pick game window, mark areas, connect
  VoiceStudio + quality, hear a test line). Shown once (`setup_done`) unless
  `VNR_NO_SETUP_GUIDE`.
- `tray.py`: tray menu; closing the window hides to tray when `close_to_tray`.
- `command_palette.py`: commands from `MainWindow._commands()` (actions, pages,
  settings sections, characters, voices, games); every typed word must match, word
  starts rank first.

### 13.4 Design system (`app/ui/theme.py`, `components.py`)

Apple-inspired light and dark themes. **Tokens are module attributes** (`theme.BG`,
`theme.PANEL`, `theme.CARD`, `theme.TEXT`, `theme.TEXT_2`, `theme.TEXT_3`,
`theme.ACCENT`, `theme.OK`, `theme.WARN`, `theme.DANGER`, `theme.FEMALE`, `theme.MALE`…)
rewritten by `set_mode()`, which rebuilds the QSS and palette for the running app. Icons
made with `theme.icon(name, "TEXT_2")` remember their colour **role** and re-colour on a
theme switch; self-painting widgets read `theme.X` in `paintEvent`. `set_prefs(accent,
read_px, density, reduce_motion)`. `system` mode follows Windows. Fonts: Inter (sans),
Geist / Cascadia Mono (mono), loaded from `assets/fonts` (`load_fonts`). Default accent
`#3B82F6`. Lucide icons in `assets/icons/*.svg` (`theme.pixmap`, `has_icon`).

`components.py` holds the shared widgets: `button`, `icon_button`, `SegmentedControl`,
`SearchField`, `EmptyState`, `Avatar`, `Dot`, `Banner`, `Callout`, `Dialog` (a styled
sheet) with `confirm`, `confirm_destructive`, `prompt`, `info`, `ElidedLabel`,
`FlowLayout`, `GridFlow`, `chip`, `Skeleton`, `CollapsibleSection`, `SplitButton`,
`toggle_switch`, `fade_in`, `float_shadow`, and the bento pieces `StatCard` (icon +
tracked uppercase label, optional chip, big value + unit, sparkline or bar, footnote;
QSS roles `statLabel`, `statValue`, `statUnit`, `statFoot`), `Sparkline`, `ValueBar`.
`theme.mix(a, b, t)` derives a colour from two tokens (the Read page's line card glows
with `mix(CARD, ACCENT, 6-11 %)` -> `CARD`). No `QGraphicsEffect` shadows on widgets that
repaint often (the line card repaints on every sentence).

**Rule: no hard-coded colours in widgets.** `tests/test_theme.py` fails when a
`setStyleSheet(` line contains a hex colour. Use theme tokens, and check both themes.

---

## 14. Logging, timing, diagnostics

- `applog.log(source, text, level)`, `warn`, `error`: ring buffer (3,000 entries) +
  file writer thread. Sources: `app`, `voice`, `speech`, `ocr`, `hook`, `timing`,
  `perf`, `games`, `error`. `applog.install()` captures uncaught exceptions (main and
  threads) and Python warnings. `short(text, n)` for previews.
- `latency.py`: `changed()` (area changed / hook line arrived) starts a trace,
  `mark(stage)` adds stages (ocr, read, prefetch, confirmed, hook, voice…), `speak()`
  arms it, `audio_started()` (from the audio callback, no I/O there) ends it and queues
  a line for `latency.log`, e.g. `1.02s  stable 0.09 | ocr 0.27 | ... | audio 1.02 "Hello"`.
  The UI shows the last delay.
- `perf.py`: one entry per line (`how`: spoken / skipped / not read; gap, UI ms, OCR ms,
  TTS ms, queue length, prefetches, dropped requests, emotion on/off), UI stall
  warnings, counters used by the health check. `perf.StallSampler` (thread
  `stall-sampler`): when the UI heartbeat is more than 250 ms late it samples the UI
  thread's stack, so a stall is logged as `UI stall 812ms ... in
  ui.window.reading._show_and_speak:120 < ...`. A stall inside C++ code that holds the
  GIL can't be sampled (no "in ..." part). The last 50 stalls are in
  `perf.recent_stalls`.
- `diagnostics.py`: Settings -> Data & performance -> **Save a report…** (built in a
  `report` thread from `MainWindow._report_context()`, a snapshot of plain values):
  versions, key settings, VoiceStudio engine/model, RAM (`GetProcessMemoryInfo`), GPU
  memory and load (`nvidia-smi` when present), threads, voice-cache counters, voice
  delay and stall statistics from the logs, recent stalls, recent warnings/errors.
  `redact()` removes quoted text (dialogue), every character, alias and game name,
  folders (last part kept) and the API key.
- `tools/log_stats.py` (wraps `diagnostics.latency_stats` / `app_log_stats`): how each
  spoken line got its voice (ready / waited for prefetch / made now) per text path,
  delay percentiles, stalls, voice QA retries. `--since HH:MM` for one session. The
  yardstick for every speed change (see `IMPROVEMENT_PLAN.md`).

---

## 15. Tests (`tests/`)

387 tests (about 10 minutes). They create real Qt windows (invisible) and need Windows;
the shared fixtures `app` and `win` live in `tests/conftest.py`. Never run two test
processes at once (it crashed once). They never start
VoiceStudio, never open the setup guide, and use a free hook port (conftest). Config
tests use `Config(tmp_path / "s.json")`. Files are named by feature or by the version in
which the feature arrived (`test_v5.py` … `test_v9_ui.py`, `test_*_v10.py`). Notable:

| File | Covers |
|---|---|
| `test_core.py`, `test_v5..v8.py` | text cleaning, name split, fix-ups, config, OCR filters |
| `test_emotion.py`, `test_emotion_switch.py`, `test_speaker_tag.py`, `test_effects_tags.py`, `test_fold_tagged.py`, `test_age_variant.py` | emotion and speaker tags |
| `test_voices.py`, `test_presets.py`, `test_voicestudio_gate.py`, `test_vs_launcher.py` | voices, presets, tiered queue, autostart |
| `test_prepare_ahead.py`, `test_hook_prefetch.py`, `test_hook_names.py`, `test_game_scripts.py` | Ren'Py, prefetch, hook names |
| `test_skipping.py`, `test_ocr_loop.py`, `test_ocr_filter.py`, `test_latency.py`, `test_perf.py` | skipping, OCR loop, timing |
| `test_theme.py`, `test_ui_acceptance.py`, `test_v9_ui.py`, `test_games_ui.py`, `test_chat_head.py`, `test_settings_v10.py` | UI, themes, no hard-coded colours |
| `test_playtime_colour.py`, `test_away.py`, `test_cast_games_v2.py`, `test_cast_games_v10.py`, `test_features_v10.py`, `test_fixups_v10.py`, `test_phase_c.py` | play time, away pause, cast/games features |
| `test_game_versions.py` | exe_stem/best_exe, relink_exe, merge_game, playlog merge, auto-backup, folder moves |
| `test_data_safety.py` | damaged / wrong-shape settings and playlog kept, `.tmp` recovery, atomic backups, validated restore, shutdown during TTS and OCR |
| `test_audio_qa.py` | voice QA: clean voices pass at 80-280 Hz with the right pitch, whispers fail, rejected-take dump |
| `test_diagnostics.py` | report redaction, log statistics, resources never raise, a real report has no names/dialogue/key/folders |
| `test_covers.py` | cover art: loose, menu folder, inside `.rpa`, survives folder deletion, follows rename/merge |
| `test_cast_groups.py` | the five Cast groups, moves keep the character and own voices, Main by hand only, portraits (paste/drop/grab files, rename/merge/delete), voice clashes, new-character popup and skipping |
| `test_character_capture.py` | automatic portraits without Qt or models: the UI mask (whole panel, OCR text, window sizes, cached panels), crops off the dialogue box, text in a crop, several faces / the sprite hint, blur, fades, dark frames, screen edges, sprites (transparency, matting, no face), unsupported sprites falling back to the screen, game-file ranking, protected portraits, no repeated attempts |
| `test_hook_sprite.py` | hook v9 in-game code against a stand-in `renpy`: sprite info, the sprite-folder guard, unsupported / not shown, drawing over black and white; `HookSource` passing `spr` on and the sprite request over localhost UDP |

| `test_voice_library.py` | the 47-voice set, scripts per tier, dialogue suite, bundled takes (exist, pass the clip check, exact transcript), v4 -> v5 and v3 migration, Voices page filters/details/scripts |
| `test_voice_library_live.py` | needs VoiceStudio (skipped otherwise): every bundled take cloned and speaking through `/v1/audio/speech` (WAV, clip check, transcript), a character's preset and override through `SpeechQueue` |

**Voice lab** (`tools/voice_lab/`, makes the bundled reference takes; needs VoiceStudio):
- `asr_worker.py`: a local transcription server (NVIDIA Parakeet TDT 0.6b v3, int8, via
  sherpa-onnx, ~0.5 s per clip on the CPU). Run it with VoiceStudio's own Python
  (`E:\Voice Studio\VoiceStudio\project\.venv\Scripts\python.exe tools\voice_lab\asr_worker.py`),
  which has sherpa-onnx and the model already; VoiceStudio's own `/v1/audio/transcriptions`
  (WhisperX on the CPU here, ~15 s a clip) is the fallback.
- `build.py --phase 1..7` (1 leading ladies, 2 leading men, 3/4 supporting women/men,
  5/6 background women/men, 7 compare every same-gender pair) or `--ids f-mara ...`;
  `--fresh` forgets cached takes. Every take and test line stays in `build/voice_lab/<id>/`
  (reruns reuse them); results in `build/voice_lab/library_status.json` and `pairs.json`.
- `score.py`: the measurements (pitch track, timbre fingerprint, pauses, word error rate).
- `report.py`: writes `docs/VOICE_LIBRARY.md` from the presets, scripts and status file.

`tools/check_voices.py` compares the voices' pitch/timbre against a running VoiceStudio;
`tools/emotion_demo.py` prints what `emotion.parse` does to sample lines;
`tools/make_icon.py` renders the app icon.

---

## 16. Conventions and design rules

1. **User-facing text is plain, short English**, written for players, not developers
   ("Couldn't make a stable voice for Mila", "Paused: the game isn't in front"). Code
   comments follow the same plain style and explain *why*.
2. **Never block the UI thread** on network, OCR or disk-heavy work. Use threads plus
   `Bridge` signals; use `available_nowait()`.
3. **A newer line always wins.** Anything slow (voice creation, synthesis) must be
   abandonable or cancellable, and stale prefetches must be dropped unsent.
4. **The line being read has priority** over every background request (tiers).
5. **Per-line work must be cheap**: counters use `save_soon()`, not `save()`; identical
   frames skip OCR; skipping batches UI updates.
6. **Never lose user history.** Game data is keyed by game name; renames, merges and
   relinks move everything (settings.json and playlog.json). Back up before relinking.
7. **Game folders are not ours.** Only write our hook file; never delete a game file
   that isn't ours; never trust pickles from games.
8. **Narration is never cut.** When unsure whether a top line is a name, treat it as
   narration.
9. **Names and made-up words are never "corrected"** by the OCR spell-fix.
10. **Stage directions are never spoken.**
11. **UI colours come from `theme`**; check light and dark.
12. **Tests for every change**, run `pytest -q` (needs Windows).
13. Settings changes that need a data migration get a one-time flag field in `Settings`
    and a branch in `Config._load` (see `whisper_fix`, `quality_v3`, `ocr_mode_v8`,
    `presets_version`).

---

## 17. Game versions, and the November 2026 improvement pass

**Game versions** (a game updated to a new version keeps its history):
`detect.exe_stem` / `detect.best_exe` recognise `Game-0.5.exe` and `Game-0.6.exe` as the
same game; `Config.relink_exe`, `Config.merge_game`, `PlayLog.merge`;
`backup.auto_backup(folder, keep=5)` before a relink; `GamesMixin.game_missing`,
`_move_game_to_folder`, `_match_existing_game` (sure: same exe or same Ren'Py title;
guess: same exe stem or window title), `_version_of` (quietly relinks when the match is
sure and the old copy is gone, else asks "A new version?"), `_game_folder_dialog`,
`_launch_game` (asks for the new exe when the old one is gone), `_update_hook` (puts the
hook back in the new folder), `_merge_game`; Games page "Merge into another game…".

**Improvement pass** (details, measurements and before/after in `IMPROVEMENT_PLAN.md`):

| Area | Change | Measured |
|---|---|---|
| Look-ahead | learns names/[variables] the script leaves open (section 11) | next line predicted 55.7 % -> 95.9 % (Eden replay); 48.5 % of hook lines were "made now" before |
| UI stalls | Voices cards refreshed only when their state changed, coalesced | 270-460 ms -> 2-9 ms per voice made |
| Startup | Cast cards built lazily; Cast list not rebuilt when only the voice list changes; VoiceStudio checked/started in a worker | `MainWindow()` 5.2 s -> 2.1 s; 1.6 s stall on voice refresh gone |
| Voice QA | estimator fixed, per-gender limits | clean 81 Hz male voice 47 % (rejected) -> 51 % (accepted, limit 35 %) |
| Speech cache | key includes model + diffusion steps | a Quality change could replay old-quality audio |
| Data safety | damaged JSON kept, atomic backups, validated restore, bounded shutdown | |
| Diagnostics | stall sampler, Save a report…, `tools/log_stats.py` | |
| Architecture | `MainWindow` split into mixins; fixtures in conftest | 4,384 -> ~2,700 lines |
| Licence | `gender-guesser` (GPLv3) replaced by public-domain + own name lists | 113 right / 6 wrong on 127 known characters (old: 116 / 6) |
| UI | mini-player card, bento stat cards, cover-art library, line-card glow | |

Measured and deliberately not changed: OCR polling (idle loop 3.75 ms CPU per 80 ms
poll, about 4.7 % of one core; slowing it would delay noticing the next line).
Skipped by the user: seen-line skip/speed-up and cast export/import.

The user's real workflow (important for any game identity/path logic): when a VN gets a
new version, they **delete the old exe, often the whole old folder**, then point VN
Reader at the new one, whose exe name usually differs. Treat "the stored path or exe no
longer exists" as the normal case; never require the old folder to read, uninstall or
migrate anything.

---

## 18. Environment facts (the developer's PC)

- GPU: RTX 3060 Ti, 8 GB.
- OmniVoice: about 2-3 s per line at Best. It is the only engine the app uses.
- VoiceStudio accepts `model=<backend id>` per `/v1/audio/speech` request. The app
  sends `settings.vs_model` (default `"tts-1"`, the active engine); the user chose no
  automatic routing between engines.
- The user's logs: almost all reading is through the Ren'Py hook (7,492 of 7,505 timed lines),
  so hook-path latency matters most.
- Microsoft C++ Build Tools are installed.

---

## 19. Known gaps and roadmap (from README)

Not done yet: prepare every character's voice from the script in advance (partly done by
VoicePrep for the main cast), skip or speed up lines already heard (design noted in
`IMPROVEMENT_PLAN.md`: skip only by a hash of line id + exact text, since a game update
can put a new line at an old `file:line` id), read choice menus
aloud, export a session as an audiobook (MP3 with chapters), share a game's cast as a
file, translation mode (read Japanese, speak English), translucent Mica sidebar. Other
engines (Unity, RPG Maker, TyranoBuilder) only work through OCR. PaddleOCR is
English-only here; other languages use Windows OCR. No license file yet (all rights
reserved). Every bundled asset and package with its licence is in
`THIRD_PARTY_NOTICES.md` (read from the installed package metadata); VoiceStudio is a
separate AGPL app and none of its code is included. Open point before sharing the exe:
Qt for Python is LGPL v3 and the exe is single-file (a one-folder build makes swapping
the Qt libraries easy).

---

## 20. Where to look for common tasks

| Task | Start here |
|---|---|
| A line isn't read / read wrong | `OcrSource._run`, `ReadingMixin._interpret`, `ocr_filter.filter_lines`, `name_split.split_name` |
| Wrong speaker | `_interpret`, `_speaker_tag`, `_script_fix`, `_colour_fix`, `text_fixes.match_speaker`, `Config.alias_map` |
| Voice slow to start | `tools/log_stats.py`, `latency.log`, `SpeechQueue.chunks`, `_quick_steps`, `VoiceStudioEngine._turn`, prefetch in `_on_candidate` / `_prefetch_next`, `Learned` (section 11) |
| Window freezes | the "in ..." part of `UI stall` lines in Settings -> Logs (stall sampler), **Save a report…** |
| A voice keeps failing ("whispery") | `audio_qa.voiced_min` / `analyse`, `VNR_QA_DUMP=1` to keep the rejected takes |
| Game cover missing / wrong | `covers.find_art` (loose, `gui/main_menu/` folder, inside `.rpa`), `covers\` next to settings |
| Voice changes between sentences | `VoiceBank` (clone missing or failed), `attempts()` falling back to `"default"` design |
| Wrong mood / direction spoken | `emotion.parse`, `_extract`, `MOODS`, `_VOCAL` |
| New setting | `Settings` field + `settings_view.py` control + read it where used (+ migration if needed) |
| New page | `MainWindow.PAGES`, `_build_ui`, `shell.Page`, command palette entries |
| Game hook behaviour | `renpy_hook.TEMPLATE` (bump `VERSION` so installed hooks update), `HookSource.feed`, `_on_hook_line` |
| Game versions / folders | `_move_game_to_folder`, `_version_of`, `Config.relink_exe`, `Config.merge_game`, `detect.best_exe` |
| Skipping behaviour | `SkipGate`, `_skip_verdict`, `_skip_settle` |
| Theme / colours | `theme.py` palettes and tokens (`theme.mix` for derived colours); never hex in widgets |
| Where does a MainWindow method live? | `grep -n "def _name" app/ui/main_window.py app/ui/window/*.py` |
