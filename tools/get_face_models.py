"""Download the face finder models into assets/models (they aren't kept in git).

    python tools/get_face_models.py          # the face finders
    python tools/get_face_models.py --seg    # also the optional character cut-out

- scrfd_2.5g.onnx: InsightFace SCRFD-2.5g (realistic / 3D faces), via immich-app/buffalo_m.
  InsightFace model licence: non-commercial use.
- anime_face_s.onnx: deepghs/anime_face_detection face_detect_v1.4_s (YOLOv8), MIT.
- anime_seg_isnetis.onnx (optional, ~176 MB, only with --seg): skytnt/anime-seg ISNet,
  Apache-2.0. Cuts a character out of a screenshot for automatic portraits
  (Settings: portrait_segment).
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

DEST = Path(__file__).resolve().parent.parent / "assets" / "models"
FILES = {
    "scrfd_2.5g.onnx":
        "https://huggingface.co/immich-app/buffalo_m/resolve/main/detection/model.onnx",
    "anime_face_s.onnx":
        "https://huggingface.co/deepghs/anime_face_detection/resolve/main/"
        "face_detect_v1.4_s/model.onnx",
}
OPTIONAL = {
    "anime_seg_isnetis.onnx":
        "https://huggingface.co/skytnt/anime-seg/resolve/main/isnetis.onnx",
}


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    files = dict(FILES)
    if "--seg" in sys.argv[1:]:
        files.update(OPTIONAL)
    for name, url in files.items():
        f = DEST / name
        if f.is_file() and f.stat().st_size > 1_000_000:
            print(f"have {name}")
            continue
        print(f"downloading {name} …")
        tmp = f.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(f)
    print(f"done: {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
