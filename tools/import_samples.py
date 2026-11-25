"""Turn the user's sample folders into the bundled real-voice references (assets/voices).

Each distinct speaker becomes exactly ONE voice, so no two voices share a real person.
The source folders are only read, never changed. Run once (offline):

    python tools/import_samples.py <LibriSpeech folder> <LJSpeech folder>

LibriSpeech folder: speaker_<id>/<id>-<chapter>-<utt>.wav + metadata.csv (file|speaker|text),
licensed CC BY 4.0. LJSpeech folder: LJxxx-xxxx.wav + metadata.csv (id|text|normalized),
public domain (one speaker).

For each speaker the tool picks one 9-14 s reference: the best single clip of that length,
or consecutive clips of one chapter joined with short pauses. The transcript is exactly
what is said (LibriSpeech's upper-case text in sentence case). The clip must pass the
same checks as a user's recording (app/voice_refs.py).
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import audio_qa, voice_refs  # noqa: E402
from app.presets import text_hash  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "assets" / "voices"
LO_S, HI_S, GAP_S = 6.0, 10.0, 0.35

# Speaker -> voice, chosen from measured pitch and voicing (tools/import_samples.py
# --measure): the lowest, warmest voice for the innkeeper, the smoothest (most voiced)
# for Lady Evelyn, the flattest for the kuudere, the two brighter ones for the shop and
# the guild desk, and the classic audiobook voice of LJSpeech for the narrator.
ASSIGN = {
    "8463": "f-female-innkeeper",
    "1995": "f-lady-evelyn",
    "2961": "f-kuudere",
    "3575": "f-shopkeeper",
    "2094": "f-guild-receptionist",
    "LJ": "f-female-narrator",
}
SOURCE = {"LJ": "LJSpeech (public domain)"}


def sentence_case(t: str) -> str:
    t = t.strip().lower()
    t = re.sub(r"\bi\b", "I", t)
    t = re.sub(r"\bi'(m|ll|ve|d)\b", lambda m: "I'" + m.group(1), t)
    return t[:1].upper() + t[1:] + ("" if t.endswith((".", "?", "!")) else ".")


def read_librispeech(folder: Path) -> dict[str, list[tuple[Path, str]]]:
    out: dict[str, list[tuple[Path, str]]] = {}
    for line in (folder / "metadata.csv").read_text(encoding="utf-8").splitlines()[1:]:
        f, spk, text = line.split("|", 2)
        p = folder / f
        if p.exists():
            out.setdefault(spk, []).append((p, sentence_case(text)))
    return out


def read_ljspeech(folder: Path) -> dict[str, list[tuple[Path, str]]]:
    clips = []
    for line in (folder / "metadata.csv").read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if len(parts) >= 2 and (folder / f"{parts[0]}.wav").exists():
            text = parts[2] if len(parts) > 2 and parts[2] else parts[1]
            clips.append((folder / f"{parts[0]}.wav", text.strip()))
    return {"LJ": clips} if clips else {}


def chapter(p: Path) -> str:
    return p.stem.rsplit("-", 1)[0]


def candidates(clips: list[tuple[Path, str]]):
    """Single clips and runs of consecutive clips (same chapter) of a usable length."""
    clips = sorted(clips, key=lambda c: c[0].name)
    for i in range(len(clips)):
        run, dur = [], 0.0
        for j in range(i, min(i + 4, len(clips))):
            if run and chapter(clips[j][0]) != chapter(run[0][0]):
                break
            d = sf.info(str(clips[j][0])).duration
            run.append(clips[j])
            dur += d + (GAP_S if len(run) > 1 else 0)
            if dur > HI_S:
                break
            if dur >= LO_S:
                yield list(run)
                break


def build(run: list[tuple[Path, str]]) -> tuple[np.ndarray, int, str]:
    parts, sr = [], None
    for p, _t in run:
        x, r = sf.read(str(p), dtype="float32", always_2d=True)
        x = x.mean(axis=1)
        if sr is None:
            sr = r
        elif r != sr:
            raise ValueError("mixed sample rates")
        if parts:
            parts.append(np.zeros(int(GAP_S * sr), np.float32))
        parts.append(x)
    x = voice_refs.trim(np.concatenate(parts), sr)
    peak = float(np.abs(x).max()) or 1.0
    if peak > 0.95:                          # (never clip: only scale down)
        x = x * (0.95 / peak)
    return x, sr, " ".join(t for _p, t in run)


def best_reference(clips):
    best, best_score, why_last = None, -1.0, "no clip of 9-14 s"
    for run in candidates(clips):
        x, sr, text = build(run)
        ok, why = voice_refs.check(x, sr, "female")
        if not ok:
            why_last = why
            continue
        a = audio_qa.analyse(voice_refs.to_wav(x, sr))
        score = a["voiced"] - 0.2 * len(run)  # clear speech; one clip beats a join
        if score > best_score:
            best, best_score = (x, sr, text, [p.name for p, _t in run], why), score
    return best, why_last


def main(folders: list[str]) -> int:
    speakers: dict[str, list] = {}
    for f in folders:
        p = Path(f)
        if (p / "metadata.csv").exists() and any(p.glob("speaker_*")):
            speakers.update(read_librispeech(p))
        elif (p / "metadata.csv").exists():
            speakers.update(read_ljspeech(p))
        else:
            print(f"skipped {p}: no metadata.csv")
    OUT.mkdir(parents=True, exist_ok=True)
    refs, used = {}, set()
    for spk, clips in sorted(speakers.items()):
        pid = ASSIGN.get(spk)
        if not pid or pid in used:
            print(f"speaker {spk}: no voice assigned, skipped")
            continue
        got, why = best_reference(clips)
        if got is None:
            print(f"speaker {spk}: no usable reference ({why})")
            continue
        x, sr, text, names, why = got
        wav = voice_refs.to_wav(x, sr)
        (OUT / f"{pid}.wav").write_bytes(wav)
        used.add(pid)
        src = SOURCE.get(spk, f"LibriSpeech speaker {spk} (CC BY 4.0)")
        refs[pid] = {"file": f"voices/{pid}.wav", "text": text, "source": src,
                     "hash": text_hash(voice_refs.audio_hash(wav), text),
                     "clips": names, "dur": round(len(x) / sr, 1)}
        a = audio_qa.analyse(wav)
        print(f"{pid:24s} <- {src:38s} {len(x) / sr:4.1f} s  {a['f0']:.0f} Hz  "
              f"{a['voiced']:.0%} voiced  ({', '.join(names)})")
    (OUT / "refs.json").write_text(json.dumps(refs, indent=1, ensure_ascii=False),
                                   encoding="utf-8")
    print(f"{len(refs)} references written to {OUT}")
    return 0 if refs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
