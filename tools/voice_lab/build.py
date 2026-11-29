"""Make the bundled reference take of every built-in voice (needs VoiceStudio running).

    python -m tools.voice_lab.build --phase 1        # leading ladies
    python -m tools.voice_lab.build --phase 2        # leading men
    python -m tools.voice_lab.build --phase 3..6     # supporting / background voices
    python -m tools.voice_lab.build --phase 7        # library-wide comparison only
    python -m tools.voice_lab.build --ids f-mara f-jess [--fresh]

For each voice:
  1. candidates: passages of its own script read with its design (instruct + seed,
     32 steps, guidance 2.0) through /v1/audio/speech, several seeds;
  2. every take is measured (score.py): clip check, transcript accuracy, pitch band,
     pitch movement (flat = robotic), voicing, pauses, closeness to voices already made;
  3. the best takes are cloned (with their exact transcript) and the clone reads the
     dialogue test suite (ref_scripts.TEST_LINES) at the app's Best quality: transcript
     accuracy, failures, and how far the clone drifts from its reference in pitch and
     timbre on every line;
  4. the take with the best combined score is saved as assets/voices/<id>.flac and
     listed in assets/voices/refs.json with its exact transcript.
Main voices get many more candidates, stricter limits and up to 3 rounds of new seeds.
Nothing here listens: build/voice_lab/library_status.json says "technically tested".
Every take and test line stays in build/voice_lab/<id>/ (reruns reuse them).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app import presets, voice_refs, voices  # noqa: E402
from app.ref_scripts import REF_SCRIPTS, test_lines  # noqa: E402
from app.tts.voicestudio import VoiceStudioEngine  # noqa: E402
from tools.voice_lab import score  # noqa: E402

URL = "http://127.0.0.1:3900"
OUT = ROOT / "build" / "voice_lab"
ASSETS = ROOT / "assets" / "voices"
STATUS = OUT / "library_status.json"
TEST_STEPS = 16            # what the app plays on "Best" (server default on /v1)
M_VERSION = 2              # measurement version (2: sub-sample pitch)

PHASES = {1: "lead-f", 2: "lead-m", 3: "support-f", 4: "support-m", 5: "extra-f",
          6: "extra-m"}
# per tier: seeds per round, which passages are tried, finalists cloned, rounds,
# transcript limits (candidate / clone mean), allowed failed test lines.
TIER = {
    "main": {"seeds": 10, "passages": (0, 1, 3), "finalists": 4, "rounds": 3,
             "cand_wer": 0.05, "clone_wer": 0.03, "fails": 0, "drift_st": 2.0},
    "side": {"seeds": 4, "passages": (0,), "finalists": 2, "rounds": 2,
             "cand_wer": 0.08, "clone_wer": 0.06, "fails": 0, "drift_st": 3.0},
    "background": {"seeds": 2, "passages": (0,), "finalists": 1, "rounds": 2,
                   "cand_wer": 0.08, "clone_wer": 0.08, "fails": 0, "drift_st": 3.0},
}
ALIKE_ST, ALIKE_TIMBRE, ALIKE_RATE = 0.7, 0.01, 0.08   # closer on all three: alike


def alike(a: dict, b: dict) -> bool:
    """Two voices measure alike: median pitch under ALIKE_ST semitones apart, timbre
    (mean of the take's and, when known, the clone's test lines) under ALIKE_TIMBRE, and
    (when both are known) speaking rate within ALIKE_RATE."""
    if score.semitones(a["f0"], b["f0"]) >= ALIKE_ST:
        return False
    d = [score.cos_dist(a["timbre"], b["timbre"])]
    if a.get("line_timbre") and b.get("line_timbre"):
        d.append(score.cos_dist(a["line_timbre"], b["line_timbre"]))
    if float(np.mean(d)) >= ALIKE_TIMBRE:
        return False
    if a.get("rate") and b.get("rate"):
        return abs(a["rate"] - b["rate"]) / max(a["rate"], b["rate"]) < ALIKE_RATE
    return True


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ state files
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------ the lab
class Lab:
    def __init__(self, url: str = URL):
        self.url = url
        self.vs = VoiceStudioEngine(url, timeout=300)
        self.http = requests.Session()
        self.status = load_json(STATUS, {})
        self.refs = load_json(ASSETS / "refs.json", {})
        self.timing: list[float] = []

    # ---- helpers
    def synth(self, text, voice, **kw) -> bytes:
        t = time.monotonic()
        wav = self.vs.synth(text, voice, language="en", **kw)
        self.timing.append(time.monotonic() - t)
        return wav

    def cached(self, path: Path, make) -> bytes:
        if path.exists():
            return path.read_bytes()
        wav = make()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wav)
        return wav

    def measured(self, path: Path, wav: bytes, text: str, gender: str, pitch: str) -> dict:
        mpath = path.with_suffix(".json")
        m = load_json(mpath, None)
        if m is None:
            m = score.describe(wav, gender, pitch)
            m["asr"] = score.transcribe(self.http, self.url, wav)
            m["v"] = M_VERSION
            save_json(mpath, m)
        elif m.get("v") != M_VERSION:            # measured by an older score.py: redo
            m = {**score.describe(wav, gender, pitch), "asr": m.get("asr", ""),
                 "v": M_VERSION}                 # (the words heard stay)
            save_json(mpath, m)
        m["wer"] = round(score.wer(text, m["asr"]), 3)      # (rules may have changed)
        return m

    def promoted(self, gender: str, skip: str) -> list[dict]:
        """Measurements of the voices of this gender already made (for distinctness)."""
        out = []
        for pid, st in self.status.items():
            if pid != skip and st.get("gender") == gender and st.get("ref_metrics"):
                out.append({"id": pid, **st["ref_metrics"],
                            "line_timbre": (st.get("clone") or {}).get("line_timbre"),
                            "rate": (st.get("clone") or {}).get("rate")})
        return out

    def alike_with(self, g: str, pid: str, m: dict) -> list[str]:
        return [o["id"] for o in self.promoted(g, pid) if alike(m, o)]

    # ---- one voice
    def build(self, p: dict, fresh: bool = False, more: int = 0) -> dict:
        pid, g = p["id"], p["gender"]
        tier = p["tier"]
        cfg = dict(TIER[tier])
        cfg["rounds"] += more                     # --more: extra rounds of new seeds
        ins = voices.instruct(p)
        gen = p.get("gen") or presets.GEN_DEFAULT
        script = REF_SCRIPTS[pid]
        folder = OUT / pid
        if fresh and folder.exists():
            for f in folder.glob("*"):
                f.unlink()
        lines = test_lines(tier)
        rounds = []
        best = None
        base_seed = int(p["seed"])
        for rnd in range(cfg["rounds"]):
            seeds = [base_seed + (rnd * cfg["seeds"] + k) * 7919 for k in range(cfg["seeds"])]
            cands = []
            passages = cfg["passages"]
            if rnd > 0 and len(passages) == 1:      # a later round: other passages too
                passages = tuple(range(min(3, len(script))))
            for pi in passages:
                text = script[pi]
                for sd in seeds:
                    path = folder / f"cand_p{pi}_s{sd}.wav"
                    raw = self.cached(path, lambda: self.synth(
                        text, "default", instruct=ins, seed=sd, steps=gen["num_step"],
                        guidance=gen["guidance_scale"]))
                    try:
                        wav, ok, why = voice_refs.prepare(raw, g)
                    except ValueError as e:
                        ok, why, wav = False, str(e), raw
                    m = self.measured(path, wav, text, g, p["pitch"])
                    c = {"passage": pi, "seed": sd, "file": path.name, "ok": ok, "why": why,
                         **{k: m[k] for k in ("dur", "f0", "voiced", "f0_spread",
                                              "out_of_band", "wer", "gap", "clipped")},
                         "asr": m["asr"]}
                    c["score"], c["reject"] = self.cand_score(c, m, g, pid, cfg)
                    c["_wav"], c["_timbre"] = wav, m["timbre"]
                    cands.append(c)
            usable = sorted((c for c in cands if not c["reject"]), key=lambda c: -c["score"])
            log(f"  {pid} round {rnd + 1}: {len(usable)}/{len(cands)} usable takes"
                + (f", best {usable[0]['score']:.2f} (p{usable[0]['passage']} "
                   f"s{usable[0]['seed']}, wer {usable[0]['wer']:.0%})" if usable else ""))
            finals = []
            for c in usable[:cfg["finalists"]]:
                t = self.clone_test(p, c, lines)
                c.update(t)
                c["total"] = round(c["score"] + t["clone_score"], 3)
                c["alike_full"] = self.alike_with(g, pid, {
                    "f0": c["f0"], "timbre": c["_timbre"], "line_timbre": t["line_timbre"],
                    "rate": t["rate"]})
                c["passed"] = (t["clone_wer"] <= cfg["clone_wer"] and t["fails"] <= cfg["fails"]
                               and t["drift_st"] <= cfg["drift_st"] and not c["alike_full"])
                finals.append(c)
                log(f"    p{c['passage']} s{c['seed']}: clone wer {t['clone_wer']:.1%}, "
                    f"fails {t['fails']}, drift {t['drift_st']:.1f} st / "
                    f"{t['drift_timbre']:.4f}, total {c['total']:.2f}"
                    f"{'  alike ' + ','.join(c['alike_full']) if c['alike_full'] else ''}"
                    f"{'  PASS' if c['passed'] else ''}")
            rounds.append({"round": rnd + 1, "seeds": seeds, "candidates": [
                {k: v for k, v in c.items() if not k.startswith("_")} for c in cands]})
            pool = [c for c in finals if c["passed"]]
            pick = max(pool or finals, key=lambda c: c["total"]) if (pool or finals) else None
            if pick and (best is None or (pick.get("passed"), pick["total"]) >
                         (best.get("passed"), best["total"])):
                best = pick
            if best and best.get("passed"):
                break
        if best is None:
            log(f"  !! {pid}: no usable take in {cfg['rounds']} rounds")
            st = {"id": pid, "gender": g, "tier": tier, "status": "failed", "instruct": ins,
                  "rounds": rounds}
            self.status[pid] = st
            save_json(STATUS, self.status)
            return st
        self.promote(p, best, ins, gen)
        st = {"id": pid, "name": p["name"], "gender": g, "tier": tier,
              "category": p["category"], "instruct": ins,
              "status": "technically tested" if best["passed"] else "below threshold",
              "listened": False, "seed": best["seed"], "passage": best["passage"],
              "transcript": script[best["passage"]], "gen": gen,
              "test_steps": TEST_STEPS,
              "ref_metrics": {k: best[k] for k in ("dur", "f0", "voiced", "f0_spread", "wer",
                                                   "out_of_band", "gap")}
              | {"timbre": best["_timbre"]},
              "clone": {k: best[k] for k in ("clone_wer", "fails", "drift_st",
                                             "drift_timbre", "rate", "lines", "line_timbre")},
              "alike": best.get("alike_full") or [],
              "score": best["score"], "total": best["total"],
              "rounds_used": len(rounds), "candidates_made": sum(len(r["candidates"])
                                                                 for r in rounds),
              "rounds": rounds}
        self.status[pid] = st
        save_json(STATUS, self.status)
        return st

    def cand_score(self, c: dict, m: dict, g: str, pid: str, cfg: dict) -> tuple[float, str]:
        """(score, why rejected or "")."""
        if not c["ok"]:
            return -99.0, c["why"]
        if c["wer"] > cfg["cand_wer"]:
            return -99.0, f"transcript {c['wer']:.0%} off"
        if c["gap"] > 1.0:
            return -99.0, f"{c['gap']:.1f} s of dead air"
        s = 2.0 * c["voiced"] - 20.0 * c["wer"] - 0.4 * c["out_of_band"]
        if c["f0_spread"] < 1.2:                    # flat: sounds read, not spoken
            s -= (1.2 - c["f0_spread"]) * 3.0
        elif c["f0_spread"] > 5.0:                  # wobbly / unstable
            s -= (c["f0_spread"] - 5.0)
        c["alike"] = self.alike_with(g, pid, {"f0": c["f0"], "timbre": m["timbre"]})
        if c["alike"]:
            s -= 3.0
        return round(s, 3), ""

    def clone_test(self, p: dict, c: dict, lines) -> dict:
        """Clone the take and have the clone read the test lines."""
        folder = OUT / p["id"]
        text = REF_SCRIPTS[p["id"]][c["passage"]]
        tag = f"p{c['passage']}_s{c['seed']}"
        prof = None
        results, timbres = [], []
        ref_f0 = c["f0"]
        try:
            for key, line in lines:
                path = folder / f"test_{tag}_{key}.wav"

                def make():
                    nonlocal prof
                    if prof is None:
                        prof = self.vs.create_clone_profile(f"VNR-LAB {p['id']} {tag}",
                                                            c["_wav"], text)
                    return self.synth(line, prof, steps=TEST_STEPS)
                wav = self.cached(path, make)
                m = self.measured(path, wav, line, p["gender"], p["pitch"])
                n_words = max(1, len(score.words(line)))
                # Words per second as the app plays it: the test speaks at 1.0, the app at
                # the voice's own speed (VoiceStudio's speed time-stretches the line).
                rate = n_words / max(0.3, m["dur"] - m["lead"] - m["tail"]) * \
                    float(p.get("speed") or 1.0)
                why = []
                if m["wer"] > 0.2:
                    why.append(f"wer {m['wer']:.0%}")
                if m["gap"] > 1.5:
                    why.append(f"{m['gap']:.1f}s pause")
                if not 1.3 <= rate <= 5.0:
                    why.append(f"{rate:.1f} words/s")
                if m["clipped"] > 0.002:
                    why.append("clipped")
                d_st = score.semitones(m["f0"], ref_f0)
                d_t = score.cos_dist(m["timbre"], c["_timbre"])
                timbres.append(m["timbre"])
                results.append({"line": key, "wer": m["wer"], "drift_st": round(d_st, 2),
                                "drift_timbre": round(d_t, 4), "rate": round(rate, 2),
                                "f0": m["f0"], "fail": ", ".join(why), "asr": m["asr"]})
        finally:
            if prof:
                self.vs.delete_profile(prof)
        wers = [r["wer"] for r in results]
        fails = sum(1 for r in results if r["fail"])
        d_st = float(np.mean([min(r["drift_st"], 12) for r in results]))
        d_t = float(np.mean([r["drift_timbre"] for r in results]))
        cs = -20.0 * float(np.mean(wers)) - 0.3 * d_st - 100.0 * d_t - 1.5 * fails
        return {"clone_wer": round(float(np.mean(wers)), 4), "fails": fails,
                "drift_st": round(d_st, 2), "drift_timbre": round(d_t, 4),
                "rate": round(float(np.mean([r["rate"] for r in results])), 3),
                "clone_score": round(cs, 3), "lines": results,
                "line_timbre": [round(float(v), 4) for v in np.mean(timbres, axis=0)]}

    def promote(self, p: dict, c: dict, ins: str, gen: dict) -> None:
        ASSETS.mkdir(parents=True, exist_ok=True)
        x, sr = voice_refs.decode(c["_wav"])
        sf.write(ASSETS / f"{p['id']}.flac", x, sr, format="FLAC", subtype="PCM_16")
        wav = voice_refs.to_wav(x, sr)
        text = REF_SCRIPTS[p["id"]][c["passage"]]
        self.refs[p["id"]] = {
            "file": f"voices/{p['id']}.flac", "text": text,
            "source": f"Designed reference (OmniVoice, {ins}, seed {c['seed']})",
            "hash": presets.text_hash(voice_refs.audio_hash(wav), text),
            "dur": round(len(x) / sr, 2), "seed": c["seed"], "instruct": ins,
            "steps": gen["num_step"], "guidance_scale": gen["guidance_scale"],
            "passage": c["passage"]}
        save_json(ASSETS / "refs.json", dict(sorted(self.refs.items())))
        log(f"  -> {p['id']}: take p{c['passage']} seed {c['seed']} "
            f"({self.refs[p['id']]['dur']} s) saved")

    # ---- library-wide
    def compare(self) -> list[dict]:
        """Every same-gender pair: reference and clone-line distances."""
        ids = [p["id"] for p in presets.DEFAULT_PRESETS if p["id"] in self.status
               and self.status[p["id"]].get("ref_metrics")]
        pairs = []

        def full(st):
            return {**st["ref_metrics"], "line_timbre": st["clone"]["line_timbre"],
                    "rate": st["clone"].get("rate")}
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                sa, sb = self.status[a], self.status[b]
                if sa["gender"] != sb["gender"]:
                    continue
                df0 = score.semitones(sa["ref_metrics"]["f0"], sb["ref_metrics"]["f0"])
                dt = score.cos_dist(sa["ref_metrics"]["timbre"], sb["ref_metrics"]["timbre"])
                dl = score.cos_dist(sa["clone"]["line_timbre"], sb["clone"]["line_timbre"])
                ra, rb = sa["clone"].get("rate") or 0, sb["clone"].get("rate") or 0
                pairs.append({"a": a, "b": b, "f0_st": round(df0, 2), "timbre": round(dt, 4),
                              "line_timbre": round(dl, 4),
                              "rate": round(abs(ra - rb) / max(ra, rb, 1e-9), 3),
                              "alike": alike(full(sa), full(sb))})
        save_json(OUT / "pairs.json", pairs)
        return pairs

    def prune_refs(self) -> None:
        """refs.json and assets/voices hold only today's built-in voices."""
        keep = {p["id"] for p in presets.DEFAULT_PRESETS}
        self.refs = {k: v for k, v in self.refs.items() if k in keep}
        save_json(ASSETS / "refs.json", dict(sorted(self.refs.items())))
        for f in ASSETS.glob("*.*"):
            if f.suffix in (".wav", ".flac") and f.stem not in keep:
                f.unlink()
                log(f"  removed old reference {f.name}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", type=int, choices=range(1, 8))
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--fresh", action="store_true", help="forget cached takes first")
    ap.add_argument("--more", type=int, default=0, help="extra rounds of new seeds")
    ap.add_argument("--all", action="store_true", help="every voice (reuses cached takes)")
    a = ap.parse_args(argv)
    lab = Lab()
    if not lab.vs.available():
        log("VoiceStudio is not running at", URL)
        return 2
    lab.prune_refs()
    for prof in lab.vs.profiles():                  # temporary clones of a stopped run
        if str(prof.get("name", "")).startswith("VNR-LAB "):
            lab.vs.delete_profile(prof["id"])
            log(f"  deleted leftover test clone {prof['name']}")
    todo = []
    if a.all:
        todo = list(presets.DEFAULT_PRESETS)
    elif a.ids:
        todo = [p for p in presets.DEFAULT_PRESETS if p["id"] in a.ids]
    elif a.phase and a.phase <= 6:
        todo = [p for p in presets.DEFAULT_PRESETS if p["category"] == PHASES[a.phase]]
    t0 = time.monotonic()
    for p in todo:
        log(f"== {p['name']} ({p['id']}, {voices.instruct(p)})")
        lab.build(p, fresh=a.fresh, more=a.more)
        if lab.timing:
            log(f"   [{len(lab.timing)} requests, {np.mean(lab.timing):.1f} s avg, "
                f"{(time.monotonic() - t0) / 60:.1f} min so far]")
    if a.phase == 7 or not todo:
        pairs = lab.compare()
        alike = [x for x in pairs if x["alike"]]
        log(f"{len(pairs)} pairs compared, {len(alike)} alike")
        for x in sorted(pairs, key=lambda x: x["timbre"] + x["f0_st"] / 100)[:12]:
            log(f"  {x['a']:<16} {x['b']:<16} f0 {x['f0_st']:.2f} st  timbre {x['timbre']:.4f}"
                f"  lines {x['line_timbre']:.4f}{'  ALIKE' if x['alike'] else ''}")
    bad = [k for k, v in lab.status.items() if v.get("status") != "technically tested"]
    log(f"status: {sum(1 for v in lab.status.values() if v.get('status') == 'technically tested')}"
        f" technically tested, below threshold/failed: {bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
