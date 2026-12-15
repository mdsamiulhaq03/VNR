"""Try the automatic portrait finder on your own pictures, without starting VN Reader.

    python tools/portrait_harness.py shot.png [more frames...] [options]
    python tools/portrait_harness.py sprite.png --sprite         # a transparent sprite
    python tools/portrait_harness.py --game "D:/Games/MyVN" --character Eileen

Screenshots (one or more frames of the same moment):
  --text fx,fy,fw,fh     the dialogue area as fractions of the picture (as in Settings)
  --name fx,fy,fw,fh     the name area
  --hint x,y,w,h         where the speaker's sprite is, in the picture's pixels
  --no-ocr               don't look for text (faster; text is then "not checked")
  --min-score N          the score needed to save (default 85)

Writes to --out (default: portrait_harness_out next to the first picture):
  overlay.png   faces (green: the speaker, orange: others), interface regions (red),
                the exclusion mask (shaded), OCR text (blue), the chosen crop (white)
  crop.png      the chosen portrait as it would be saved (256 x 256)
and prints a JSON report: the verdict, the score and its parts, the reasons for any
rejection, and every crop that was scored.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _nums(s: str | None, n: int):
    if not s:
        return None
    v = [float(x) for x in s.split(",")]
    if len(v) != n:
        raise SystemExit(f"expected {n} numbers: {s}")
    return v


def _ocr(enabled: bool):
    if not enabled:
        return None
    from app.sources import paddle_ocr
    if not paddle_ocr.available():
        print("(OCR not available: text is not checked)", file=sys.stderr)
        return None
    from app.sources.paddle_ocr import PaddleOcr

    def ocr(img):
        eng = PaddleOcr(limit=1280 if max(img.size) > 1000 else 960)
        return [(left, top, w, h) for _t, h, top, left, w in eng.lines(img)]
    return ocr


def overlay(img, out, ocr_boxes=()):
    """Draw what the finder saw onto a copy of the first frame."""
    from PIL import Image, ImageDraw
    base = img.convert("RGBA")
    W, H = base.size
    shade = Image.new("RGBA", base.size, (0, 0, 0, 0))
    if out.mask is not None:
        import numpy as np
        bm = out.mask.bitmap(W, H, 1)
        a = np.zeros((H, W, 4), np.uint8)
        a[bm[:H, :W]] = (255, 0, 0, 70)
        shade = Image.fromarray(a, "RGBA")
    pic = Image.alpha_composite(base, shade)
    d = ImageDraw.Draw(pic)
    if out.mask is not None:
        for reg in out.mask.regions:
            x, y, w, h = reg.rect.to_px(W, H)
            d.rectangle([x, y, x + w, y + h], outline=(255, 60, 60, 255), width=2)
            d.text((x + 4, y + 2), f"{reg.kind} ({reg.source})", fill=(255, 220, 220, 255))
    for b in ocr_boxes:
        x, y, w, h = (int(v) for v in b[:4])
        d.rectangle([x, y, x + w, y + h], outline=(80, 160, 255, 255), width=1)
    found = out.faces[0] if out.faces else []
    sp = out.speaker[0] if out.speaker else None
    for f in found:
        x, y, w, h = f.box
        col = (40, 230, 90, 255) if sp is not None and f.box == sp.box else (255, 160, 40, 255)
        d.rectangle([x, y, x + w, y + h], outline=col, width=3)
        d.text((x, max(0, y - 12)), f"{f.kind} {f.score:.2f}", fill=col)
    if out.best is not None and out.best.crop is not None and \
            int(out.best.meta.get("frame", 0)) == 0:
        x, y, w, h = out.best.crop
        d.rectangle([x, y, x + w, y + h], outline=(255, 255, 255, 255), width=3)
    return pic


def run_screens(paths, args) -> dict:
    from PIL import Image
    from app.character_capture import screenshot_extractor
    from app.character_capture.models import QualityPolicy
    frames = [Image.open(p).convert("RGB") for p in paths]
    regions = {}
    if args.text:
        regions["text"] = _nums(args.text, 4)
    if args.name:
        regions["name"] = _nums(args.name, 4)
    ocr = _ocr(not args.no_ocr)
    seen_boxes = []

    def ocr_logged(img):
        boxes = ocr(img)
        if not seen_boxes:
            seen_boxes.extend(boxes)
        return boxes
    pol = QualityPolicy(save_min=args.min_score)
    hint = _nums(args.hint, 4)
    out = screenshot_extractor.extract(frames, regions=regions, hint_px=hint,
                                       ocr=ocr_logged if ocr else None, policy=pol)
    dest = Path(args.out)
    dest.mkdir(parents=True, exist_ok=True)
    overlay(frames[0], out, seen_boxes).save(dest / "overlay.png")
    return _report(out.best, pol, dest, out.reasons, [
        {"frame": r.meta.get("frame"), "crop": r.crop, "score": round(r.score, 1),
         "fails": r.report.fails} for r in out.results],
        faces=[[{"box": f.box, "score": round(f.score, 3), "kind": f.kind} for f in fs]
               for fs in out.faces],
        regions=[{"kind": r.kind, "source": r.source, "rect": r.rect.as_list()}
                 for r in (out.mask.regions if out.mask else [])])


def _report(best, pol, dest: Path, reasons, candidates, **extra) -> dict:
    from app import portraits
    rep = {"verdict": best.report.verdict(pol) if best else "nothing found",
           "source": best.source if best else None,
           "quality": best.report.as_dict() if best else None,
           "crop": best.crop if best else None,
           "reasons": list(reasons), "candidates": candidates, **extra}
    if best is not None:
        portraits.square(best.image).save(dest / "crop.png")
        rep["crop_file"] = str(dest / "crop.png")
    if (dest / "overlay.png").is_file():
        rep["overlay_file"] = str(dest / "overlay.png")
    return rep


def run_sprite(path, args) -> dict:
    from PIL import Image
    from app.character_capture import renpy_extractor
    from app.character_capture.models import QualityPolicy
    pol = QualityPolicy(save_min=args.min_score)
    img = Image.open(path)
    img.load()
    res, why = renpy_extractor.from_image(img, "renpy", pol, "harness")
    dest = Path(args.out)
    dest.mkdir(parents=True, exist_ok=True)
    return _report(res, pol, dest, [why], [])


def run_game(args) -> dict:
    from app.character_capture.asset_extractor import AssetIndex
    from app.character_capture.models import QualityPolicy, SpriteInfo
    from app.game_scripts.renpy_script import load_folder
    pol = QualityPolicy(save_min=args.min_score)
    script = load_folder(args.game)
    ix = AssetIndex(args.game, None, script)
    tags = []
    if script is not None:
        for cd in script.chars.values():
            if cd.name.lower() == args.character.lower():
                tags += [t for t in (cd.image, cd.tag if len(cd.tag) >= 3 else "") if t]
    sprite = SpriteInfo(tag=args.tag) if args.tag else None
    cands = ix.candidates(args.character, tags, sprite)
    best, reasons = ix.extract(args.character, tags, sprite, pol)
    dest = Path(args.out)
    dest.mkdir(parents=True, exist_ok=True)
    return _report(best, pol, dest, reasons,
                   [{"asset": n, "relevance": r, "why": w} for n, r, w in cands],
                   asset=best.meta.get("asset") if best else None, tags=tags)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("images", nargs="*", help="screenshot frames (or one sprite PNG)")
    ap.add_argument("--text")
    ap.add_argument("--name")
    ap.add_argument("--hint")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--sprite", action="store_true", help="the image is a sprite")
    ap.add_argument("--game", help="a Ren'Py game's folder (portrait from its files)")
    ap.add_argument("--character", default="")
    ap.add_argument("--tag", default="", help="the image on screen, e.g. 'eileen happy'")
    ap.add_argument("--min-score", type=float, default=85.0)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if args.game:
        if not args.character:
            ap.error("--game needs --character")
        args.out = args.out or str(Path.cwd() / "portrait_harness_out")   # never the game's
        rep = run_game(args)
    elif args.images:
        args.out = args.out or str(Path(args.images[0]).resolve().parent /
                                   "portrait_harness_out")
        rep = run_sprite(args.images[0], args) if args.sprite else \
            run_screens(args.images, args)
    else:
        ap.error("give screenshot frames, a --sprite image, or --game and --character")
    print(json.dumps(rep, indent=1, default=str))
    return 0 if rep["verdict"] == "save" else 1


if __name__ == "__main__":
    sys.exit(main())
