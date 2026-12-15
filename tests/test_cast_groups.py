"""Cast groups (All / Male / Female / Unassigned / Main), moving characters, portraits,
voice clashes and the new-character popup."""
import io

from app import portraits, voices
from app.config import NARRATOR, Config
from app.ui.characters_view import filter_counts, gender_group, in_main, matches_filter


def _png(w=40, h=20, colour=(200, 30, 30)) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(b, "PNG")
    return b.getvalue()


def _shown(win):
    md = win.chars.md
    return {md.list.item(i).data(0x0100) for i in range(md.list.count())
            if not md.list.item(i).isHidden() and md.list.item(i).data(0x0100)}


# ---------------------------------------------------------------- groups
def test_exactly_five_groups_and_one_gender_group_each():
    from app.ui.characters_view import FILTERS
    assert [k for k, _t in FILTERS] == ["all", "main", "female", "male", "unassigned",
                                        "attention"]               # (the Cast board's chips)
    for rec in ({"gender": "male"}, {"gender": "female"}, {"gender": "unknown"}, {}):
        hits = [k for k in ("male", "female", "unassigned") if matches_filter(k, "A", rec)]
        assert hits == [gender_group(rec)]


def test_main_is_only_by_hand_and_independent_of_gender():
    rec = {"gender": "male", "lines": 900, "main_auto": True}
    assert not in_main(rec)                              # never automatic
    rec["main_cast"] = True
    assert matches_filter("main", "A", rec) and matches_filter("male", "A", rec)
    counts = filter_counts({"A": rec, "B": {"gender": "female"}, NARRATOR: {}})
    assert {k: v for k, v in counts.items() if k != "attention"} ==         {"all": 3, "male": 1, "female": 1, "unassigned": 1, "main": 1}


def test_move_between_groups_keeps_the_character_and_persists(win, monkeypatch):
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    monkeypatch.setattr(win, "_preview", lambda n: None)
    g = win.game
    win.cfg.character(g, "Orion").update(gender="male", gender_auto=True)
    win._reload_characters()
    before = win.cfg.character(g, "Orion")["preset"]
    by_id = {p["id"]: p for p in win.cfg.settings.presets}
    assert by_id[before]["gender"] == "male"

    assert win._move_character("Orion", "female") is True    # a fitting new voice
    rec = win.cfg.character(g, "Orion")
    assert rec["gender"] == "female" and rec["gender_auto"] is False
    assert not rec["preset"] or by_id[rec["preset"]]["gender"] == "female"
    win.chars.set_filter("male")
    assert "Orion" not in _shown(win)
    win.chars.set_filter("female")
    assert "Orion" in _shown(win)
    assert "Female: " in win.chars.chips._btns["female"].toolTip()    # counted (tooltip)

    voice = rec["preset"]
    assert win._move_character("Orion", "unassigned") is False     # voice kept
    rec = win.cfg.character(g, "Orion")
    assert rec["gender"] == "unknown" and rec["preset"] == voice
    win.chars.set_filter("unassigned")
    assert "Orion" in _shown(win)
    assert "Orion" in win.cfg.characters(g)                         # never deleted

    win._toggle_main_cast("Orion")
    saved = Config(win.cfg.path).characters(g)["Orion"]
    assert saved["main_cast"] is True and saved["gender"] == "unknown"
    win.chars.set_filter("main")
    assert _shown(win) == {"Orion"}


def test_moving_keeps_your_own_voice(win, monkeypatch):
    monkeypatch.setattr(win, "_preview", lambda n: None)
    g = win.game
    win.cfg.character(g, "Ravena").update(gender="male", voice_override="vs:abc")
    assert win._move_character("Ravena", "female") is False
    assert win.cfg.character(g, "Ravena")["voice_override"] == "vs:abc"
    win._char_gender("Ravena", "male")                    # the card's toggle: same rules
    assert win.cfg.character(g, "Ravena")["voice_override"] == "vs:abc"


def test_menu_offers_moves_and_remove_from_shown_group(win):
    from app.ui.dashboard import character_menu
    m = character_menu(win, "Orion", [], group="male", on_move=lambda *a: None,
                       current_filter="male", on_main_cast=lambda n: None)
    texts = [a.text() for a in m.actions()]
    assert "Move to" in texts and "Remove from Male" in texts and "Add to Main" in texts
    sub = next(a.menu() for a in m.actions() if a.text() == "Move to")
    male = next(a for a in sub.actions() if a.text() == "Male")
    assert male.isChecked() and not male.isEnabled()


# ---------------------------------------------------------------- portraits
def test_portrait_files(tmp_path):
    pid = portraits.save_bytes(tmp_path, _png(300, 120))
    p = portraits.path(tmp_path, pid)
    from PIL import Image
    assert p is not None and Image.open(p).size == (portraits.SIZE, portraits.SIZE)
    assert portraits.path(tmp_path, "../../etc") is None           # ids only
    try:
        portraits.save_bytes(tmp_path, b"not an image")
        raise AssertionError("should refuse")
    except ValueError:
        pass
    portraits.delete(tmp_path, pid)
    assert portraits.path(tmp_path, pid) is None


def test_portrait_follows_rename_merge_and_delete(tmp_path):
    cfg = Config(tmp_path / "s.json")
    a = portraits.save_bytes(tmp_path, _png())
    cfg.character("G", "Rav").update(portrait=a)
    cfg.rename_character("G", "Rav", "Ravena")
    assert cfg.character("G", "Ravena")["portrait"] == a
    b = portraits.save_bytes(tmp_path, _png())
    cfg.character("G", "Dup").update(portrait=b)
    cfg.merge_character("G", "Dup", "Ravena")          # Ravena keeps hers, Dup's goes
    assert cfg.character("G", "Ravena")["portrait"] == a
    assert portraits.path(tmp_path, b) is None
    cfg.delete_character("G", "Ravena")
    assert portraits.path(tmp_path, a) is None


def test_portrait_from_paste_drop_and_clear(win):
    g = win.game
    win.cfg.character(g, "Yuki")
    win._reload_characters()
    win._char_portrait("Yuki", "bytes", _png())
    pid = win.cfg.character(g, "Yuki")["portrait"]
    base = win.cfg.path.parent
    assert portraits.path(base, pid) is not None
    win.chars.select("Yuki")
    assert win.chars.cards["Yuki"].avatar.has_image()
    f = base / "drop.png"
    f.write_bytes(_png(colour=(0, 0, 255)))
    win._char_portrait("Yuki", "file", str(f))             # replaces: old file removed
    assert portraits.path(base, pid) is None
    win._char_portrait("Yuki", "clear")
    assert not win.cfg.character(g, "Yuki")["portrait"]
    assert not win.chars.cards["Yuki"].avatar.has_image()  # optional: back to initials


def test_paste_from_clipboard(win):
    from PySide6.QtGui import QGuiApplication, QImage
    g = win.game
    win.cfg.character(g, "Millie")
    win._reload_characters()
    win.chars.select("Millie")
    card = win.chars.cards["Millie"]
    img = QImage(30, 30, QImage.Format_RGB32)
    img.fill(0x336699)
    QGuiApplication.clipboard().setImage(img)
    card.paste_portrait()
    assert win.cfg.character(g, "Millie").get("portrait")


# ---------------------------------------------------------------- voice clashes
def test_clashes():
    chars = {"Ravena": {"preset": "p1", "lines": 400},
             "Sophie": {"preset": "p1", "main_cast": True, "lines": 9},
             "Guard": {"preset": "p1", "lines": 3},                 # minor: doesn't count
             NARRATOR: {"preset": "p1", "lines": 999},
             "Orion": {"preset": "p2", "lines": 500},
             "Own": {"voice_override": "vs:x", "lines": 50},
             "Own2": {"voice_override": "vs:x", "lines": 30},
             "Custom": {"preset": "", "lines": 90}, "Custom2": {"preset": "", "lines": 90}}
    c = voices.clashes(chars)
    assert c["Ravena"] == ["Sophie"] and c["Sophie"] == ["Ravena"]
    assert c["Own"] == ["Own2"]
    assert set(c) == {"Ravena", "Sophie", "Own", "Own2"}


def test_clash_warning_on_card_and_reroll_clears_it(win, monkeypatch):
    monkeypatch.setattr(win, "_preview", lambda n: None)
    g = win.game
    for n in ("Ravena", "Sophie"):
        win.cfg.character(g, n).update(gender="female", lines=50)
    pid = win.cfg.character(g, "Ravena")["preset"]
    win.cfg.character(g, "Sophie")["preset"] = pid
    win._reload_characters()
    win.chars.select("Sophie")
    card = win.chars.cards["Sophie"]
    assert not card.clash_box.isHidden() and "Ravena" in card.lbl_clash.text()
    win._char_reroll("Sophie")
    assert win.cfg.character(g, "Sophie")["preset"] != pid
    assert card.clash_box.isHidden()
    assert win.chars.clash_count() == 0


# ---------------------------------------------------------------- new character popup
def test_new_character_popup(win, monkeypatch):
    win.cfg.settings.new_character_popup = True
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    monkeypatch.setattr(win, "_preview", lambda n: None)
    monkeypatch.setattr(win.skip, "arrive", lambda held: "speak")   # reading, not skipping
    win._show_and_speak(NARRATOR, "It was a dark night.")
    assert getattr(win, "_new_char_popup", None) is None or \
        not win._new_char_popup.isVisible()                       # not for the narrator
    win._show_and_speak("Lucia", "Hello there.")
    pop = win._new_char_popup
    assert pop.isVisible() and pop.names == ["Lucia"]
    win._show_and_speak("Bram", "And me.")
    assert pop.names == ["Lucia", "Bram"]                         # batched
    win._show_and_speak("Lucia", "Again.")
    assert pop.names == ["Lucia", "Bram"]                         # only the first time
    pop.hide()

    win._show_and_speak("Kenji", "Yo.")
    assert pop.names == ["Kenji"]
    g0 = win.cfg.character(win.game, "Kenji").get("gender")
    other = "female" if g0 == "male" else "male"
    pop._act("move", "Kenji", other)
    assert win.cfg.character(win.game, "Kenji")["gender"] == other
    pop._act("main", "Kenji")
    assert in_main(win.cfg.character(win.game, "Kenji"))
    pop.hide()

    win.cfg.settings.new_character_popup = False
    win._show_and_speak("Nadia", "Hi.")
    assert not pop.isVisible()


def test_new_characters_met_while_skipping_come_as_one_card(win, monkeypatch):
    """Lines back to back are skipping: new speakers wait, then show as one card when
    skipping ends."""
    win.cfg.settings.new_character_popup = True
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    win._show_and_speak("Ann", "One.")
    win._show_and_speak("Bob", "Two.")
    win._show_and_speak("Cid", "Three.")
    assert win.skip.skipping
    pop = getattr(win, "_new_char_popup", None)
    assert pop is None or not pop.isVisible() or len(pop.names) == 1   # Ann (before)
    monkeypatch.setattr(win.skip, "settle", lambda: ("Cid", "Three.", ""))
    win._skip_settle()
    assert "Bob" in win._new_char_popup.names and "Cid" in win._new_char_popup.names
    assert len(win._new_char_popup.names) >= 2
    win._new_char_popup.hide()


# ---------------------------------------------------------------- made ahead from the script
def test_script_cast_is_hidden_until_they_first_speak(win, monkeypatch):
    """Voice prep makes the main cast's voices from the script ahead of time, but their
    names only show (Cast, dashboard, counts) once they've spoken their first line."""
    from app import voice_prep
    win.cfg.settings.new_character_popup = True
    monkeypatch.setattr(win.prep, "start", lambda jobs, game: None)
    monkeypatch.setattr(win.bank, "prewarm", lambda d: None)
    monkeypatch.setattr(win, "_speak", lambda *a, **k: None)
    monkeypatch.setattr(win, "_preview", lambda n: None)
    monkeypatch.setattr(win.skip, "arrive", lambda held: "speak")
    g = win.game
    win._show_and_speak("Lucia", "Hi.")                         # met before the scan
    win._on_prep_plan(g, [voice_prep.Plan("Lucia", 300), voice_prep.Plan("Orion", 250)])
    assert win.cfg.characters(g)["Orion"].get("unmet")          # made ahead (voice ready)
    assert not win.cfg.characters(g)["Lucia"].get("unmet")
    assert "Orion" not in win.chars.cards and "Orion" not in win.cfg.met_characters(g)
    assert "Lucia" in win.chars.cards
    seed = win.cfg.characters(g)["Orion"].get("seed")
    pop = getattr(win, "_new_char_popup", None)
    if pop is not None:
        pop.hide()
    win._show_and_speak("Orion", "At last.")
    rec = win.cfg.characters(g)["Orion"]
    assert not rec.get("unmet") and rec["lines"] == 1
    assert rec.get("seed") == seed                              # the voice made ahead
    assert "Orion" in win.chars.cards and "Orion" in win.cfg.met_characters(g)
    assert "Orion" in win._new_char_popup.names                 # announced as new


def test_a_merge_stays_merged_for_hooked_games(win):
    """Merging "Anya?" into "Anya" must hold when the game sends "Anya?" again (hook
    names never pass through Fix-ups): the merged name becomes an alias. A name that
    only differs by punctuation gets no text rule, which would eat the "?" from
    "Anya? Is that you?"."""
    cfg, g = win.cfg, win.game
    cfg.count_line(g, "Anya")
    cfg.count_line(g, "Anya?")
    cfg.merge_character(g, "Anya?", "Anya")
    assert "Anya?" not in cfg.characters(g)
    assert "anya?" in cfg.alias_map(g)
    assert win._speaker_tag("Anya?") == ("Anya", "")
    assert not any(r.get("find") == "Anya?" for r in cfg.game_fixups(g))
    # merged again later (an alias of the merged one too): still one character
    cfg.count_line(g, "Anja")
    cfg.merge_character(g, "Anja", "Anya")
    assert win._speaker_tag("Anja") == ("Anya", "")
    assert any(r.get("find") == "Anja" for r in cfg.game_fixups(g))   # a misread: fixed
