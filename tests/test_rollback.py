"""Going back in the game replays the line (from the saved take) without counting it."""


def _setup(win, monkeypatch):
    spoken = []
    monkeypatch.setattr(win, "_speak", lambda n, t, h="", shown="": spoken.append(t))
    monkeypatch.setattr(win.queue, "prefetch", lambda *a, **k: None)
    win.cfg.character(win.game, "Mila")
    win.cfg.settings.read_names = False
    win.ocr._running = True
    return spoken


def _line(win, text, lid, **extra):
    win._on_hook_line("Mila", text, lid, {"how": "screen", **extra})


def _count(win):
    return int(win.cfg.settings.games.get(win.game, {}).get("lines", 0))


def test_a_rolled_back_line_is_spoken_but_not_counted_or_logged(win, monkeypatch):
    spoken = _setup(win, monkeypatch)
    rows = []
    monkeypatch.setattr(win, "_log_line", lambda *a, **k: rows.append(a[1]))
    try:
        _line(win, "First.", "game/s.rpy:1")
        _line(win, "Second.", "game/s.rpy:2")
        n, seen = _count(win), win.playlog.seen_count(win.game)
        _line(win, "First.", "game/s.rpy:1", rollback=True)       # the player went back
        assert spoken == ["First.", "Second.", "First."]          # replayed
        assert _count(win) == n                                    # not a new line
        assert win.playlog.seen_count(win.game) == seen
        assert rows == ["First.", "Second."]                       # History: once each
    finally:
        win.ocr._running = False


def test_rollback_ignores_the_heard_before_policy(win, monkeypatch):
    spoken = _setup(win, monkeypatch)
    win.cfg.game_info(win.game)["heard_policy"] = "skip"
    try:
        _line(win, "Old line.", "game/s.rpy:1", seen=True)                  # skipped
        _line(win, "Old line.", "game/s.rpy:1", seen=True, rollback=True)   # wanted again
        assert spoken == ["Old line."]
    finally:
        win.ocr._running = False


def test_play_time_lines_are_not_counted_for_a_replay(win, monkeypatch):
    spoken = _setup(win, monkeypatch)
    counted = []
    if win.clock is None:
        return
    monkeypatch.setattr(win.clock, "line", lambda *a, **k: counted.append(a[0]))
    try:
        _line(win, "New.", "game/s.rpy:1")
        _line(win, "New.", "game/s.rpy:1", rollback=True)
        assert counted == ["New."] and spoken == ["New.", "New."]
    finally:
        win.ocr._running = False
