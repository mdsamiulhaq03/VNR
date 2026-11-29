"""Recast with AI: progress while it runs, and one run at a time."""
import json

from app import ai_cast, llm
from app.ui.window.ai import AiMixin

from tests.test_ai_cast import cfg, female_ids, make_script, reply_for, tag  # noqa: F401


def _many(n: int) -> dict:
    return {f"c{i}": (f"Char {i}", [f"Line {k} from char {i}." for k in range(6)])
            for i in range(n)}


def test_ask_cast_reports_each_batch(cfg, monkeypatch):  # noqa: F811
    def fake(p, system, user, timeout=None):
        names = [c["name"] for c in json.loads(user)["characters"]]
        return reply_for([{"name": n, "gender": "female", "voices": female_ids(cfg, 1)}
                          for n in names])
    monkeypatch.setattr(llm, "chat_json", fake)
    chars = ai_cast.collect(make_script(_many(13)), tag, False)
    seen = []
    ai_cast.ask_cast(cfg.settings, chars, cfg.settings.presets, {},
                     on_progress=lambda d, t, label: seen.append((d, t, label)))
    assert len(seen) >= 2
    dones = [d for d, _t, _l in seen]
    assert dones == sorted(dones) and len(set(dones)) == len(dones)
    assert seen[-1][0] == seen[-1][1] == len(chars)
    assert all(label for _d, _t, label in seen)


def test_failed_batches_still_count(cfg, monkeypatch):  # noqa: F811
    def down(p, system, user, timeout=None):
        raise llm.LlmError("not_running", "Ollama isn't running")
    monkeypatch.setattr(llm, "chat_json", down)
    chars = ai_cast.collect(make_script(_many(8)), tag, False)
    seen = []
    try:
        ai_cast.ask_cast(cfg.settings, chars, cfg.settings.presets, {},
                         on_progress=lambda d, t, label: seen.append(d))
    except llm.LlmError:
        pass
    assert seen and seen[-1] == len(chars)


class _Fake(AiMixin):
    def __init__(self):
        self.toasts, self.status, self.started = [], [], []
        self.chars = type("C", (), {"set_ai_progress": lambda s, *a: self.btn.append(a)})()
        self.console = type("V", (), {"set_ai_note": lambda s, t: self.notes.append(t)})()
        self.btn, self.notes = [], []

    def _toast(self, msg, color=None):
        self.toasts.append(msg)

    def _set_status(self, msg):
        self.status.append(msg)

    def _start_ai_cast(self, force=False):
        self.started.append(force)
        return True


def test_second_recast_while_running_only_tells():
    w = _Fake()
    w._ai_busy, w._ai_progress = True, (24, 83)
    w._ai_recast_game()
    assert not w.started
    assert "already running" in w.toasts[-1] and "24 of 83" in w.toasts[-1]


def test_progress_shows_on_button_status_and_console():
    w = _Fake()
    w._ai_busy, w._ai_gen, w._ai_t0 = True, 3, None
    w._on_ai_cast_progress(2, 12, 83, "Ollama · qwen3:4b")     # a stale run: ignored
    assert not w.btn
    w._on_ai_cast_progress(3, 12, 83, "Ollama · qwen3:4b")
    assert w.btn[-1] == (12, 83, True)
    assert w.status[-1].startswith("AI casting: 12 of 83 characters · Ollama")
    assert "12 of 83" in w.notes[-1]
    w._show_ai_progress(0, 0, "", running=False)
    assert w.btn[-1] == (0, 0, False) and w.notes[-1] == ""


def test_cast_button_counts_and_comes_back(app):
    from app.ui.characters_view import CharactersView
    from types import SimpleNamespace

    from PySide6.QtWidgets import QPushButton
    v = SimpleNamespace(b_recast_all=QPushButton("Recast with AI"))
    CharactersView.set_ai_progress(v, 24, 83)
    assert v.b_recast_all.text() == "Casting… 24 / 83" and not v.b_recast_all.isEnabled()
    CharactersView.set_ai_progress(v, 0, 0, running=False)
    assert v.b_recast_all.text() == "Recast with AI" and v.b_recast_all.isEnabled()
