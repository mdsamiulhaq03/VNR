"""Previews say the character's own last line (else the voice's sample line)."""


def test_preview_uses_the_last_history_line(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line.text))
    win.cfg.character(win.game, "Mila")
    win._preview("Mila")
    assert said[-1].startswith("Hi, I'm Mila.")           # nothing heard yet: the sample
    win.history.add("Mila", "Took you long enough.")
    win.history.add("Orion", "Sorry.")
    assert win._sample_for("Mila") == "Took you long enough."
    win._preview("Mila")
    assert said[-1] == "Took you long enough."


def test_picker_preview_says_the_characters_line(win, monkeypatch):
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line.text))
    win.history.add("Mila", "Again?")
    pid = win.cfg.settings.presets[0]["id"]
    win._preset_preview(pid, win._sample_for("Mila", pid))
    assert said[-1] == "Again?"
