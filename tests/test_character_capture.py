"""Automatic portraits (app/character_capture): the interface mask, crops, the quality
score, the three sources and the save rule. Plain PIL pictures and stand-in face
finders: no Qt, no models, no game."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app import faces
from app.character_capture import (asset_extractor, capture_pipeline, cropper,
                                   quality_validator, renpy_extractor,
                                   screenshot_extractor, ui_detector)
from app.character_capture.models import (CaptureRequest, CaptureResult, NormRect,
                                          QualityPolicy, QualityReport, SpriteInfo,
                                          should_replace)
from app.faces import Face

POL = QualityPolicy()
DIALOGUE = {"text": [0.12, 0.78, 0.76, 0.17]}          # fractions, as in Settings


# ------------------------------------------------------------------ pictures
def _textured(d: ImageDraw.ImageDraw, box, step=5, col=(30, 25, 30)):
    """Line art (sharp edges) inside a box: what a drawn face looks like to a
    Laplacian."""
    x, y, w, h = box
    d.ellipse([x, y, x + w, y + h], fill=(240, 205, 185), outline=col, width=3)
    for i in range(int(x) + 8, int(x + w) - 8, step):
        d.line([(i, y + h * 0.35), (i, y + h * 0.45)], fill=col, width=2)
    d.ellipse([x + w * .25, y + h * .4, x + w * .4, y + h * .55], fill=col)
    d.ellipse([x + w * .6, y + h * .4, x + w * .75, y + h * .55], fill=col)
    d.line([(x + w * .4, y + h * .75), (x + w * .6, y + h * .75)], fill=col, width=3)


def scene(size=(1280, 720), face_boxes=(), panel=True, brightness=1.0, seed=1):
    """A game screen: a soft background, characters (a face plus a body), and a dark
    dialogue box along the bottom with 'text' in it."""
    W, H = size
    rng = np.random.default_rng(seed)
    yy = np.linspace(0, 1, H)[:, None, None]
    base = (np.array([110, 140, 170]) * (0.8 + 0.2 * yy) +
            rng.normal(0, 4, (H, W, 3))).clip(0, 255).astype(np.uint8)
    img = Image.fromarray(base)
    d = ImageDraw.Draw(img)
    for x, y, w, h in face_boxes:
        d.rectangle([x - w * 0.6, y + h, x + w * 1.6, min(H, y + h * 5)], fill=(150, 60, 70))
        d.rectangle([x - w * 0.15, y - h * 0.35, x + w * 1.15, y + h * 0.3], fill=(60, 40, 30))
        _textured(d, (x, y, w, h))
    if panel:
        x0, y0 = int(0.1 * W), int(0.76 * H)
        d.rectangle([x0, y0, W - x0, int(0.97 * H)], fill=(25, 25, 45))
        for k in range(3):
            ty = y0 + 20 + k * 30
            d.rectangle([x0 + 30, ty, W - x0 - 200 - 60 * k, ty + 14], fill=(235, 235, 235))
    if brightness != 1.0:
        arr = (np.asarray(img, np.float32) * brightness).clip(0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
    return img


def finder(*faces_):
    return lambda img: [Face(tuple(f[:4]), f[4] if len(f) > 4 else 0.8,
                             f[5] if len(f) > 5 else "anime") for f in faces_]


def panel_ocr(img):
    """Stand-in OCR: text lines where scene() draws them."""
    W, H = img.size
    y0 = int(0.76 * H)
    return [(int(0.1 * W) + 30, y0 + 20 + k * 30, int(0.5 * W), 14) for k in range(3)]


def no_text(img):
    return []


def run_screen(frames, faces_, **kw):
    kw.setdefault("regions", DIALOGUE)
    kw.setdefault("ocr", panel_ocr)
    return screenshot_extractor.extract(frames, find=finder(*faces_), **kw)


# ------------------------------------------------------------------ 1-2. dialogue box
def test_face_near_the_bottom_crop_stays_above_the_dialogue_box():
    f = (600, 300, 110, 120)
    img = scene(face_boxes=[f[:4]])
    out = run_screen([img] * 4, [f], ocr=lambda im: panel_ocr(im) if im.size == img.size
                     and im is img else [])
    best = out.best
    assert best is not None and best.report.ok, out.reasons
    x, y, w, h = best.crop
    assert y + h <= int(0.76 * 720)                       # above the box
    assert best.meta["moved"] or best.meta["scale"] < faces.BUST_SCALE
    assert cropper.keeps_head(best.crop, f[:4], 1280, 720)
    assert out.mask.overlap(best.crop, 1280, 720) == 0


def test_character_standing_behind_the_dialogue_box():
    """Face just above the box, body behind it: a tighter crop, never the box."""
    f = (600, 420, 100, 110)                              # chin close to the box top
    img = scene(face_boxes=[f[:4]])
    out = run_screen([img], [f], ocr=no_text)
    best = out.best
    assert best is not None and best.report.ok, (out.reasons, best and best.report.fails)
    assert best.crop[1] + best.crop[3] <= int(0.76 * 720)
    assert best.meta["moved"] or best.meta["scale"] < faces.BUST_SCALE


def test_face_inside_the_dialogue_box_is_not_a_speaker():
    """A side image in the box (part of the interface): not taken."""
    f = (140, 560, 90, 100)
    img = scene(face_boxes=[])
    out = run_screen([img], [f])
    assert out.best is None or not out.best.eligible(POL)
    assert any("interface" in r for r in out.reasons)


def test_mask_covers_the_whole_panel_not_just_text():
    img = scene()
    m = ui_detector.build_mask(img, None, panel_ocr(img))
    x0, y0 = int(0.1 * 1280), int(0.76 * 720)
    # the empty right part of the box (no text there) is masked too
    assert m.covers_point(1280 - x0 - 20, y0 + 100, 1280, 720)
    assert not m.covers_point(640, 200, 1280, 720)        # the character's area is not


# ------------------------------------------------------------------ 3. text in the crop
def test_text_in_the_crop_rejects_it():
    f = (600, 200, 110, 120)
    img = scene(face_boxes=[f[:4]], panel=False)
    calls = []

    def ocr(im):
        calls.append(im.size)
        if im.size == img.size:
            return []                                     # the whole frame: nothing
        return [(10, 10, 80, 12)]                         # ...but the crop has a caption
    out = run_screen([img], [f], regions={}, ocr=ocr)
    assert out.best is not None and "text_in_crop" in out.best.report.fails
    assert not out.best.eligible(POL)
    assert len(calls) >= 2                                # the crop was checked itself


def test_ocr_text_on_screen_is_masked_and_avoided():
    f = (600, 150, 110, 120)
    img = scene(face_boxes=[f[:4]], panel=False)
    sign = (560, 520, 300, 30)                            # text under the character

    def ocr(im):
        return [sign] if im.size == img.size else []
    out = run_screen([img], [f], regions={}, ocr=ocr)
    best = out.best
    assert best is not None and best.report.ok, best and best.report.fails
    sx, sy, sw, sh = sign
    x, y, w, h = best.crop
    assert y + h <= sy or y >= sy + sh or x + w <= sx or x >= sx + sw


# ------------------------------------------------------------------ 4. several faces
def test_two_faces_are_ambiguous_without_a_hint():
    a, b = (300, 200, 110, 120), (850, 210, 100, 110)
    img = scene(face_boxes=[a, b])
    out = run_screen([img], [a, b], ocr=no_text)
    assert out.best is None or "ambiguous_speaker" in out.best.report.fails
    assert out.best is None or not out.best.eligible(POL)


def test_the_biggest_face_is_not_assumed_to_speak():
    small, big = (300, 200, 90, 100), (850, 150, 160, 180)
    img = scene(face_boxes=[small, big])
    out = run_screen([img], [big, small], ocr=no_text)
    assert out.best is None or not out.best.eligible(POL)


def test_the_sprite_position_picks_the_speaker():
    a, b = (300, 200, 110, 120), (850, 210, 100, 110)
    img = scene(face_boxes=[a, b])
    hint = (780, 100, 260, 520)                           # the speaker's sprite: b
    out = run_screen([img], [a, b], ocr=no_text, hint_px=hint)
    best = out.best
    assert best is not None and best.face == b
    assert "ambiguous_speaker" not in best.report.fails


def test_sprite_bounds_scale_to_the_window():
    s = SpriteInfo(tag="eileen", bounds=(960, 100, 480, 900), screen=(1920, 1080))
    assert s.bounds_px(1280, 720) == (640, 66, 320, 600)
    assert SpriteInfo(tag="x").bounds_px(1280, 720) is None


# ------------------------------------------------------------------ 5-7. image quality
def test_blurry_frame_is_not_saved():
    from PIL import ImageFilter
    f = (600, 150, 110, 120)
    img = scene(face_boxes=[f[:4]], panel=False).filter(ImageFilter.GaussianBlur(9))
    out = run_screen([img], [f], regions={}, ocr=no_text)
    assert out.best is not None
    assert out.best.report.parts["sharpness"] < 0.3
    assert not out.best.eligible(POL)


def test_sharp_frame_is_saved():
    f = (600, 150, 110, 120)
    img = scene(face_boxes=[f[:4]], panel=False)
    out = run_screen([img] * 2, [f], regions={}, ocr=no_text)
    assert out.best is not None and out.best.eligible(POL), out.best.report.as_dict()


def test_fade_frames_are_dropped_for_the_settled_one():
    f = (600, 150, 110, 120)
    bright = scene(face_boxes=[f[:4]])
    frames = [scene(face_boxes=[f[:4]], brightness=b) for b in (0.5, 0.75)] + [bright, bright]
    out = run_screen(frames, [f], ocr=no_text)
    ctx = screenshot_extractor.frame_context(frames, POL)
    assert ctx[0]["fade"] and ctx[1]["fade"] and not ctx[3]["fade"]
    assert out.best is not None and out.best.meta["frame"] in (2, 3)
    assert out.best.report.ok


def test_a_capture_still_fading_is_rejected():
    f = (600, 150, 110, 120)
    frames = [scene(face_boxes=[f[:4]], brightness=b) for b in (0.4, 0.55, 0.7, 0.85)]
    out = run_screen(frames, [f], ocr=no_text)
    assert all("transition" in r.report.fails for r in out.results if r.report.parts)
    assert out.best is None or not out.best.eligible(POL)


def test_very_dark_frame_is_rejected():
    f = (600, 150, 110, 120)
    img = scene(face_boxes=[f[:4]], brightness=0.05)
    out = run_screen([img], [f], ocr=no_text)
    assert out.best is not None and "too_dark" in out.best.report.fails


# ------------------------------------------------------------------ 8-9. edges, sizes
def test_face_near_the_edge_gets_an_off_centre_crop_with_the_whole_head():
    f = (8, 120, 110, 120)
    img = scene(face_boxes=[f[:4]])
    out = run_screen([img], [f], ocr=no_text)
    best = out.best
    assert best is not None and best.report.ok, best.report.fails
    assert best.crop[0] == 0 and cropper.keeps_head(best.crop, f[:4], 1280, 720)


def test_face_cut_by_the_screen_edge_is_rejected():
    f = (0, 100, 70, 120)                                 # half the face off screen
    img = scene(face_boxes=[f[:4]])
    out = run_screen([img], [f], ocr=no_text)
    assert out.best is not None and "face_clipped" in out.best.report.fails


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1080), (1024, 768)])
def test_regions_follow_the_window_size(size):
    W, H = size
    s = W / 1280
    f = (int(W * 0.47), int(H * 0.3), int(110 * s), int(120 * s))
    img = scene(size, face_boxes=[f])
    out = run_screen([img], [f], ocr=no_text)
    best = out.best
    assert best is not None and best.report.ok, (size, best.report.fails)
    tx, ty, tw, th = ui_detector.config_regions(DIALOGUE)[0].rect.to_px(W, H)
    assert best.crop[1] + best.crop[3] <= ty


def test_panel_cache_keeps_fractions(tmp_path):
    cache = ui_detector.PanelCache(tmp_path / "p.json")
    reg = ui_detector.Region(NormRect(0.1, 0.75, 0.8, 0.22), "panel", "auto")
    cache.remember("Game.exe", [reg])
    again = ui_detector.PanelCache(tmp_path / "p.json").get("game.exe")
    assert len(again) == 1 and again[0].rect.to_px(1920, 1080) == (192, 810, 1536, 238)
    cache.remember("Game.exe", [reg])                     # the same one: not twice
    assert len(ui_detector.PanelCache(tmp_path / "p.json").get("game.exe")) == 1


# ------------------------------------------------------------------ 10-12. sprites
def sprite(size=(400, 900), face=(140, 60, 120, 130)):
    img = Image.new("RGBA", (size[0] + 200, size[1] + 100), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ox, oy = 100, 50
    d.rectangle([ox + 60, oy + 180, ox + size[0] - 60, oy + size[1]], fill=(80, 90, 160, 255))
    d.rectangle([ox + face[0] - 20, oy + face[1] - 40, ox + face[0] + face[2] + 20,
                 oy + face[1] + 40], fill=(60, 40, 30, 255))
    _textured(d, (ox + face[0], oy + face[1], face[2], face[3]))
    return img, (ox + face[0], oy + face[1], face[2], face[3])


def test_transparent_sprite_keeps_its_transparency_and_loses_its_padding():
    img, fbox = sprite()
    trimmed, box = cropper.alpha_trim(img)
    assert box[:2] == (160, 70)                           # the body's left, the hair's top
    tf = (fbox[0] - box[0], fbox[1] - box[1], fbox[2], fbox[3])
    res, why = renpy_extractor.from_image(img, "renpy", POL, "k", finder(tf))
    assert res is not None and res.eligible(POL), (why, res.report.as_dict())
    assert res.image.mode == "RGBA"
    a = np.asarray(res.image.getchannel("A"))
    assert a.min() == 0 and a.max() == 255                # see-through around the figure


def test_matte_recovers_transparency_from_black_and_white_renders():
    img, _f = sprite()
    black = Image.alpha_composite(Image.new("RGBA", img.size, (0, 0, 0, 255)), img)
    white = Image.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), img)
    got = renpy_extractor.matte(black.convert("RGB"), white.convert("RGB"))
    a0 = np.asarray(img.getchannel("A"), np.int16)
    a1 = np.asarray(got.getchannel("A"), np.int16)
    assert np.abs(a0 - a1).max() <= 2


def test_sprite_without_a_face_uses_the_head_from_its_top():
    img, _f = sprite()
    res, why = renpy_extractor.from_image(img, "renpy", POL, "k", finder())
    assert res is not None and res.meta.get("head_from_top")
    assert res.report.ok
    # ...but an asset (not certainly the speaker's pose) needs a face
    res2, _w = renpy_extractor.from_image(img, "asset", POL, "k", finder())
    assert res2 is not None and "no_face" in res2.report.fails


def test_unsupported_displayable_falls_back_to_the_screen():
    sp = SpriteInfo(tag="eileen", bounds=(780, 100, 260, 520), screen=(1280, 720))
    calls = []

    def render(s):
        calls.append(s.tag)
        return None, "unsupported"
    res, why = renpy_extractor.extract(sp, render, POL, set())
    assert res is None and "unsupported" in why
    calls.clear()
    # the pipeline goes on to the screenshot, which the sprite's place still helps
    a, b = (300, 200, 110, 120), (850, 210, 100, 110)
    img = scene(face_boxes=[a, b])
    pipe = capture_pipeline.Pipeline(POL)
    req = CaptureRequest("G", "Eileen", regions=DIALOGUE, sprite=sp)
    deps = capture_pipeline.Deps(render_sprite=render, grab_frames=lambda: [img, img],
                                 ocr=no_text, find=finder(a, b), assets=False)
    out = pipe.run(req, deps)
    assert calls == ["eileen"]
    assert [x.source for x in out.attempts] == ["renpy", "screen"]
    assert out.result is not None and out.result.face == b


def test_sprite_info_from_a_packet_is_defensive():
    s = SpriteInfo.from_packet({"tag": "eileen", "attrs": ["happy", 3], "bounds": [1, 2],
                                "scr": [1920, 1080], "rv": [8, 5, 3], "render": 1})
    assert s.tag == "eileen" and s.attrs == ("happy",) and s.bounds is None
    assert s.name == "eileen happy" and s.render
    assert SpriteInfo.from_packet("nope") is None
    assert SpriteInfo.from_packet({"tag": None}).tag == ""


# ------------------------------------------------------------------ 13. game files
def _write_sprite(path, with_face_at=True):
    img, _f = sprite()
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def test_game_assets_are_ranked_and_the_interface_is_left_out(tmp_path):
    g = tmp_path / "game"
    for n in ("images/eileen happy.png", "images/eileen angry.png",
              "images/eileen cry.png", "images/lucy happy.png"):
        _write_sprite(g / n)
    (g / "gui").mkdir(parents=True)
    Image.new("RGBA", (1280, 300), (20, 20, 40, 230)).save(g / "gui" / "textbox.png")
    (g / "images" / "bg").mkdir(parents=True)
    Image.new("RGB", (1920, 1080), (90, 120, 150)).save(g / "images" / "bg" / "eileen room.png")

    class Script:
        images = {"eileen happy": ["eileen happy.png"]}
    ix = asset_extractor.AssetIndex(tmp_path, tmp_path / "cache", Script())
    names = [n for n, _r, _w in ix.candidates("Eileen", ("eileen",))]
    assert "gui/textbox.png" not in names and "images/bg/eileen room.png" not in names
    assert "images/lucy happy.png" not in names
    assert names.index("images/eileen happy.png") < names.index("images/eileen cry.png")
    # the exact image on screen comes first
    exact = ix.candidates("Eileen", ("eileen",), SpriteInfo(tag="eileen", attrs=("angry",)))
    assert exact[0][0] == "images/eileen angry.png"

    def find(img):                     # the face, in every sprite once trimmed
        return [Face((80, 40, 120, 130), 0.85, "anime")]
    best, reasons = ix.extract("Eileen", ("eileen",), None, POL, set(), find)
    assert best is not None and best.eligible(POL), reasons
    assert best.meta["asset"] == "images/eileen happy.png"
    # remembered: the next index of the same game knows the match
    again = asset_extractor.AssetIndex(tmp_path, tmp_path / "cache", Script())
    assert again.cached("Eileen")["best"] == "images/eileen happy.png"


def test_an_asset_with_two_people_is_ambiguous(tmp_path):
    _write_sprite(tmp_path / "game" / "images" / "eileen.png")
    ix = asset_extractor.AssetIndex(tmp_path, None, None)
    best, _r = ix.extract("Eileen", ("eileen",), None, POL, set(),
                          finder((100, 40, 100, 110), (300, 40, 100, 110)))
    assert best is None or "ambiguous_speaker" in best.report.fails


# ------------------------------------------------------------------ 14. existing portraits
def _result(score, source="screen"):
    rep = QualityReport(score=score, parts={})
    return CaptureResult(Image.new("RGB", (8, 8)), source, rep)


def test_existing_portraits_are_protected():
    good = _result(92)
    assert should_replace(False, "", 0, good, POL)                      # none yet
    assert not should_replace(True, "", 0, good, POL)                   # old: the user's
    assert not should_replace(True, "manual", 0, good, POL)             # chosen by hand
    assert not should_replace(True, "auto-screen", 90, good, POL)       # barely better
    assert should_replace(True, "auto-screen", 86, good, POL)           # clearly better
    assert should_replace(True, "auto-screen", 99, _result(90, "renpy"), POL)  # sprite
    assert not should_replace(True, "auto-renpy", 80, good, POL)        # worse source...
    assert not should_replace(False, "", 0, _result(80), POL)           # never below 85


def test_pipeline_keeps_a_manual_portrait_and_skips_tried_crops():
    f = (600, 150, 110, 120)
    img = scene(face_boxes=[f[:4]], panel=False)
    pipe = capture_pipeline.Pipeline(POL)
    deps = capture_pipeline.Deps(grab_frames=lambda: [img], ocr=no_text, find=finder(f),
                                 assets=False)
    manual = CaptureRequest("G", "Mia", has_portrait=True, existing_src="manual")
    out = pipe.run(manual, deps)
    assert out.result is None and out.best is not None and out.best.eligible(POL)
    fresh = CaptureRequest("G", "Ann")
    assert pipe.run(fresh, deps).result is not None


def test_failed_attempts_are_not_repeated():
    f = (600, 150, 110, 120)
    from PIL import ImageFilter
    blurry = scene(face_boxes=[f[:4]], panel=False).filter(ImageFilter.GaussianBlur(9))
    pipe = capture_pipeline.Pipeline(POL)
    deps = capture_pipeline.Deps(grab_frames=lambda: [blurry], ocr=no_text, find=finder(f),
                                 assets=False)
    req = CaptureRequest("G", "Mia")
    first = pipe.run(req, deps)
    assert first.result is None and first.best is not None
    second = pipe.run(req, deps)                          # the same picture again
    assert second.best is None                            # nothing left to try in it


# ------------------------------------------------------------------ score parts
def test_quality_score_weights_add_up():
    assert sum(POL.weights.values()) == 100
    img = scene(face_boxes=[(100, 100, 120, 130)], panel=False).crop((40, 30, 420, 410))
    rep = quality_validator.assess(img, source="screen", face=(60, 70, 120, 130),
                                   face_score=0.9, face_kind="anime", face_px=130,
                                   ocr_checked=True, frame={"diff": 0.0, "fade": False})
    assert rep.ok and 85 <= rep.score <= 100
    assert set(rep.parts) == set(POL.weights)
