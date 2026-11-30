"""Voices page: the "My VoiceStudio" tab shows only the voices you made in VoiceStudio.
No network."""
from app.voice_bank import is_own_vs
from app.ui.presets_view import VS_EMPTY_KEY, VS_KEY

PROFILES = [{"id": "p1", "name": "Hero Voice", "kind": "clone"},
            {"id": "p2", "name": "Aunt Mae", "kind": "design"},
            {"id": "x9", "name": "VNR - f-aiko", "kind": "clone"}]     # the app's own


def _shown(view):
    md = view.md
    return {md.list.item(i).data(256) for i in range(md.list.count())
            if md.list.item(i).data(256) is not None and not md.list.item(i).isHidden()}


def _setup(win, monkeypatch, profiles=PROFILES):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    monkeypatch.setattr(win, "_preview", lambda *a, **k: None)
    win._reload_presets()
    win._on_voices(list(profiles), [])
    return win.presets_view


def test_is_own_vs():
    assert is_own_vs({"id": "a", "name": "Mine"})
    assert not is_own_vs({"id": "a", "name": "VNR - f-aiko"})
    assert not is_own_vs({"name": "no id"})


def test_tab_shows_only_your_voicestudio_voices(win, monkeypatch):
    v = _setup(win, monkeypatch)
    assert "mine" in v.filter_chips
    shown = _shown(v)
    assert not any(str(k).startswith(VS_KEY) for k in shown)     # All: presets only
    v.set_filter("mine")
    assert _shown(v) == {VS_KEY + "p1", VS_KEY + "p2"}           # no "VNR - " clones
    assert v.lbl_count.text() == "2 voices"
    assert v.md.current() in {VS_KEY + "p1", VS_KEY + "p2"}      # the drawer follows
    v.md.search.setText("aunt")
    assert _shown(v) == {VS_KEY + "p2"}
    v.md.search.clear()
    v.set_filter("fav")
    assert not any(str(k).startswith(VS_KEY) for k in _shown(v))


def test_empty_tab_says_how(win, monkeypatch):
    v = _setup(win, monkeypatch, profiles=[PROFILES[2]])
    v.set_filter("mine")
    assert _shown(v) == {VS_EMPTY_KEY}
    assert v.md.current() == VS_EMPTY_KEY            # the drawer explains, not a preset
    v.load(v._all, v._status)                         # a reload keeps that
    assert v.md.current() == VS_EMPTY_KEY
    win._on_voices(PROFILES, [])                      # voices arrive: only their tiles swap
    assert _shown(v) == {VS_KEY + "p1", VS_KEY + "p2"}
    assert v.md.current() in {VS_KEY + "p1", VS_KEY + "p2"}
    assert VS_EMPTY_KEY not in v.md._items
    win._on_voices([PROFILES[2]], [])
    assert _shown(v) == {VS_EMPTY_KEY}
    got = []
    v.vs_refresh.connect(lambda: got.append(1))
    v.md.detail(VS_EMPTY_KEY).action.click()
    assert got == [1]
    v.set_filter("all")
    assert VS_EMPTY_KEY not in _shown(v)


def test_use_for_gives_the_voice_and_shows_who(win, monkeypatch):
    v = _setup(win, monkeypatch)
    g = win.game
    win.cfg.character(g, "Mira").update(gender="female", lines=5)
    win._char_voice("Mira", "vs:p1")
    assert win.cfg.character(g, "Mira")["voice_override"] == "vs:p1"
    assert v.vs_used == {"p1": ["Mira"]}
    v.set_filter("mine")
    tile = v.md.list.itemWidget(v.md._items[VS_KEY + "p1"])
    from PySide6.QtWidgets import QLabel
    assert any(w.toolTip() == "Used by Mira" for w in tile.findChildren(QLabel))
    card = v.md.detail(VS_KEY + "p1")
    assert card.lbl_users.text() == "Mira"


def test_preview_speaks_with_the_profile(win, monkeypatch):
    v = _setup(win, monkeypatch)
    said = []
    monkeypatch.setattr(win.queue, "say", lambda line: said.append(line))
    v.vs_preview.emit("p2")
    assert said and said[0].char == {"voice_override": "vs:p2"}
    assert "Aunt Mae" in said[0].text
