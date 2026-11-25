"""Live check of AI casting against the real providers (Gemini and/or Ollama).

    .venv\\Scripts\\python tools\\ai_cast_check.py            # both
    .venv\\Scripts\\python tools\\ai_cast_check.py ollama     # one

A small made-up cast is sent; the voice ids picked, the reasons and timings are printed.
The Gemini key comes from GEMINI_API_KEY (environment or .env); it is never printed.
Your settings.json is not read or changed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai_cast, llm, presets  # noqa: E402
from app.config import Settings  # noqa: E402
from app.game_scripts.renpy_script import CharDef, Script, ScriptLine  # noqa: E402

CAST = {
    "m": ("Mira", [
        "Hmph. It's not like I waited for you or anything, idiot.",
        "D-don't get the wrong idea! I just happened to be here.",
        "You're late again. Honestly, what would you do without me?",
        "Fine. I'll help you study. But only because you're hopeless.",
        "Wh-why are you staring at me like that?!",
        "I made too much lunch. You can have the rest. Don't thank me.",
    ]),
    "q": ("Queen Seraphine", [
        "Kneel. You stand before the throne of the Ashen Court.",
        "I have ruled this realm for forty years. Patience is a luxury I no longer keep.",
        "Your kingdom's envoy speaks boldly. Boldness is often the last thing a fool owns.",
        "Bring me the traitor's ring, and you shall have your answer.",
        "Leave us. The child and I have matters to discuss.",
        "Power, my dear, is the only promise that is ever kept.",
    ]),
    "g": ("Garrick", [
        "Oi! Mind the barrels, they're full of the good stuff.",
        "Been running this tavern twenty years, never seen a night like this.",
        "Pay up front, friend. Last fellow who ran a tab ran off with my mule.",
        "Ha! That's the best story I've heard all week. Drinks on me.",
        "Keep your voice down. The guards have ears in every corner.",
        "You want a room? Upstairs, second door. Don't touch the cat.",
    ]),
}


def script() -> Script:
    s = Script()
    n = 0
    for tag, (name, lines) in CAST.items():
        s.chars[tag] = CharDef(tag, name)
        for t in lines:
            n += 1
            s.lines.append(ScriptLine(tag, t, "check.rpy", n))
            s.lines.append(ScriptLine("", f"{name} looks at you.", "check.rpy", n + 1000))
    return s


def run(kind: str) -> bool:
    st = Settings()
    st.ai_cast = True
    st.ai_provider = kind
    st.ai_fallback_ollama = False
    online, ollama = llm.providers(st)
    p = online if kind == "online" else ollama
    print(f"\n== {p.label} ==")
    if kind == "online" and not p.key:
        print("no key: put GEMINI_API_KEY=... in the .env file (or the environment)")
        return False
    chars = ai_cast.collect(script(), lambda n: (n, ""), read_narrator=False, min_lines=3)
    t0 = time.monotonic()
    try:
        results, label = ai_cast.ask_cast(st, chars, presets.defaults(), {})
    except llm.LlmError as e:
        print(f"FAILED ({e.kind}): {e}")
        return False
    print(f"answered by {label} in {time.monotonic() - t0:.1f} s")
    names = {x["id"]: x["name"] for x in presets.defaults()}
    for name, r in results.items():
        new = r.get("new_voice")
        print(f"  {name:16} {r['gender']:7} {r['age'] or '-':12} role={r['role'] or '-':14} "
              f"voices={[names.get(v, v) for v in r['voices']]}"
              + (f"  new voice: {new['pitch']}, {new['accent'] or 'any accent'}" if new else ""))
        print(f"  {'':16} why: {r['why']}")
        if r.get("profile"):
            print(f"  {'':16} profile: {r['profile']}")
    return bool(results)


if __name__ == "__main__":
    kinds = sys.argv[1:] or ["online", "ollama"]
    ok = [run(k) for k in kinds]
    sys.exit(0 if all(ok) else 1)
