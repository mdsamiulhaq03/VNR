"""Settings → Window: the floating controls can be shown to screen sharing / screenshots."""


def test_floating_controls_capture_setting(win, monkeypatch):
    calls = []
    monkeypatch.setattr("app.winapi.set_capture_hidden",
                        lambda hwnd, hidden: calls.append(hidden) or True)
    assert win.cfg.settings.float_in_capture is False
    win._apply_chat_head()
    assert calls and all(calls)                      # default: hidden from capture
    calls.clear()
    win.settings_view.cb_float_capture.setChecked(True)
    assert win.cfg.settings.float_in_capture is True
    assert calls and not any(calls)                  # now seen by screen share
    calls.clear()
    win.settings_view.cb_float_capture.setChecked(False)
    assert calls and all(calls)
