"""VoiceStudio offline: a banner on the Read page with 'Start VoiceStudio' and
'Use Windows voices for now'."""


def test_offline_banner_and_windows_voices(win, monkeypatch):
    toasts = []
    monkeypatch.setattr(win, "_toast", lambda msg, *a, **k: toasts.append(msg))
    win._on_health(False)
    assert not win.vs_banner.isHidden()
    assert win.b_vs_banner_start.text() == "Start VoiceStudio"
    win._use_windows_voices()
    assert win.queue.prefer_sapi and win.vs_banner.isHidden()
    line = win._make_line("Mila", "Hello.")
    plan = win.queue.attempts(line, "some-clone-id")
    if win.queue.fallback is not None:                 # straight to the Windows voice
        assert plan and all(eng is win.queue.fallback for eng, _v, _o in plan)
    win._on_health(True)                               # VoiceStudio is back
    assert not win.queue.prefer_sapi and win.vs_banner.isHidden()
    assert any("back" in t for t in toasts)


def test_start_button_starts_voicestudio(win, monkeypatch):
    started = []
    monkeypatch.setattr(win, "_start_vs_async", lambda manual: started.append(manual))
    win._on_health(False)
    win.b_vs_banner_start.click()
    assert started and started[-1] is True           # (auto-start may run first)
    win._on_health(True)
