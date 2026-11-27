"""Download the face finder models into assets/models (they aren't kept in git).

    python tools/get_face_models.py

- scrfd_2.5g.onnx: InsightFace SCRFD-2.5g (realistic / 3D faces), via immich-app/buffalo_m.
  InsightFace model licence: non-commercial use.
- anime_face_s.onnx: deepghs/anime_face_detection face_detect_v1.4_s (YOLOv8), MIT.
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


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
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
