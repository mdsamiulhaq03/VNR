"""A Ren'Py game's dialogue, read from its .rpy scripts (loose or inside .rpa archives),
and a matcher that finds the script line behind an OCR read.

The script gives the exact text (no OCR mistakes) and the speaker. [variables] such as
[StudioName] are filled in at run time by the game, so they are wildcards here: their
value is taken from the OCR text when possible.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .rpa import ArchiveError, RpaArchive


@dataclass
class ScriptLine:
    tag: str            # character variable, "" = narration
    text: str           # as written, with [variables], text tags removed
    file: str
    line: int

    @property
    def id(self) -> str:
        return f"{self.file}:{self.line}"


def script_id(hook_id: str) -> str:
    """The game hook's line id ("game/script.rpy:12", or "script.rpyc:12" from a game
    shipped compiled, whose .rpy text is in its .rpa) as a ScriptLine.id."""
    lid = hook_id[5:] if hook_id.startswith("game/") else hook_id
    f, sep, no = lid.rpartition(":")
    if sep and f.endswith(".rpyc"):
        lid = f"{f[:-1]}:{no}"
    return lid


@dataclass
class CharDef:
    tag: str
    name: str           # display name ("" = unknown / dynamic)
    colour: str = ""    # "#rrggbb" name colour from the script, if any
    image: str = ""     # the image tag of Character(image="...") ("" = none given)


@dataclass
class Script:
    lines: list[ScriptLine] = field(default_factory=list)
    chars: dict[str, CharDef] = field(default_factory=dict)
    # `image eileen happy = "eileen_happy.png"`: image name -> the files it names (in
    # order; several for a Composite, none for an expression the parser can't read)
    images: dict[str, list[str]] = field(default_factory=dict)
    layered: set[str] = field(default_factory=set)     # `layeredimage eileen:` tags

    def speaker(self, tag: str) -> str:
        """Display name for a tag ("" for narration or a name the game sets later)."""
        c = self.chars.get(tag)
        return c.name if c else ""

    def _index(self) -> dict[str, int]:
        idx = getattr(self, "_pos", None)
        if idx is None:
            idx = self._pos = {ln.id: i for i, ln in enumerate(self.lines)}
        return idx

    def line(self, line_id: str) -> ScriptLine | None:
        i = self._index().get(line_id)
        return None if i is None else self.lines[i]

    def next_line(self, line_id: str) -> ScriptLine | None:
        """The dialogue line written after this one in the same file (the likely next
        line; menus and jumps can lead elsewhere)."""
        i = self._index().get(line_id)
        if i is None or i + 1 >= len(self.lines):
            return None
        nxt = self.lines[i + 1]
        return nxt if nxt.file == self.lines[i].file else None


# ---------------------------------------------------------------- parsing
_CHAR_DEF = re.compile(r"^\s*(?:define\s+|default\s+|\$\s*)?(\w+)\s*=\s*"
                       r"(?:renpy\.)?(?:Dynamic)?Character\s*\((.*)$")   # `Character ("X")` too
# Statements (and screen-language words) that look like `word "string"` but aren't
# dialogue: a say line with one of these "tags" is not a line anyone says.
_NOT_SPEAKERS = frozenset("""
    play queue stop voice sound music audio show hide scene add image call jump window
    pause nvl text label define default at with return menu renpy python init style
    screen use key textbutton imagebutton input bar vbar null frame hbox vbox grid
    viewport timer transform layer zorder onlayer behind as camera translate
    old new tooltip title hotspot mousearea showif has fixed side
    variant background foreground thumb layout font color outline_scaling idle hover
    selected insensitive properties prefix suffix
""".split())
_FIRST_ARG = re.compile(r"""^\s*(?:_{1,2}\(\s*)?(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|None)""")
_COLOUR = re.compile(r"""\bcolor\s*=\s*["'](#[0-9a-fA-F]{3,8})["']""")
_IMAGE_KW = re.compile(r"""\bimage\s*=\s*["']([^"']+)["']""")
_IMAGE_DEF = re.compile(r"^\s*image\s+(\w[\w ]*?)\s*=\s*(.+)$")
_LAYERED = re.compile(r"^\s*layeredimage\s+(\w+)\s*:")
_IMG_FILE = re.compile(r"""["']([^"']+\.(?:png|jpe?g|webp))["']""", re.I)
_SAY = re.compile(r'''^(?:(\w+)(?:\s+[\w-]+)*\s+)?"((?:[^"\\]|\\.)*)"(.*)$''')
# Ren'Py also takes the speaker as a string: `"Sect Mate" "text"` (any attributes between).
_SAY_NAMED = re.compile(r'''^"((?:[^"\\]|\\.)*)"(?:\s+[\w-]+)*\s+"((?:[^"\\]|\\.)*)"(.*)$''')
_SAY_TAIL = re.compile(r"^\s*((with|id)\s+[\w.()]+\s*)*(\(.*\))?\s*$")
_TEXT_TAG = re.compile(r"\{[^{}]*\}")
_VAR = re.compile(r"\[[^\[\]]+\]|%\(\w+\)[sdif]")   # [name] or old-style %(name)s


def strip_tags(s: str) -> str:
    s = s.replace("{{", "\0").replace("[[", "\1")
    s = _TEXT_TAG.sub("", s)
    return s.replace("\0", "{").replace("\1", "[")


def _unescape(s: str) -> str:
    return (s.replace('\\"', '"').replace("\\'", "'").replace("\\n", " ")
            .replace("\\\\", "\\").replace("%%", "%"))


def parse(sources: dict[str, str]) -> Script:
    """sources: {file name: .rpy text}. Translation files (tl/) are skipped."""
    out = Script()
    texts = {n: t for n, t in sources.items() if not n.replace("\\", "/").startswith("tl/")
             and "/tl/" not in n.replace("\\", "/")}
    for t in texts.values():                         # characters first
        for raw in t.splitlines():
            m = _CHAR_DEF.match(raw)
            if not m:
                continue
            tag, rest = m.group(1), m.group(2)
            a = _FIRST_ARG.match(rest)
            name = ""
            if a and (a.group(1) is not None or a.group(2) is not None):
                name = strip_tags(_unescape(a.group(1) if a.group(1) is not None else a.group(2)))
                if _VAR.search(name):                # e.g. "[MCName]": set by the player
                    name = ""
            # DynamicCharacter("persistent.mc_name") / dynamic=True: the string is an
            # expression the game evaluates (the player's chosen name), not the name.
            # Left unknown, it is learned from the game's lines (hook) instead.
            if re.search(r"\bDynamicCharacter\s*\(", raw) or \
                    re.search(r"\bdynamic\s*=\s*True\b", rest):
                name = ""
            c = _COLOUR.search(rest)
            im = _IMAGE_KW.search(rest)
            out.chars[tag] = CharDef(tag, name.strip(), c.group(1) if c else "",
                                     " ".join(im.group(1).split()) if im else "")
        for raw in t.splitlines():                   # images the script defines
            m = _IMAGE_DEF.match(raw)
            if m:
                out.images[" ".join(m.group(1).split())] = _IMG_FILE.findall(m.group(2))
                continue
            m = _LAYERED.match(raw)
            if m:
                out.layered.add(m.group(1))
    for fname, t in texts.items():
        in_python = 0                                # indentation of a python block
        in_screen = 0                                # ... of a screen block (+1)
        for no, raw in enumerate(t.splitlines(), 1):
            s = raw.strip()
            ind = len(raw) - len(raw.lstrip())
            if in_python and s and ind <= in_python - 1:
                in_python = 0
            if in_screen and s and not s.startswith("#") and ind <= in_screen - 1:
                in_screen = 0
            if not in_screen and re.match(
                    r"(screen|style|transform|image|layeredimage)\s+\w+.*:$", s):
                in_screen = ind + 1
                continue
            if s.endswith(":") and re.match(r"(init\s+[-\d\s]*)?python\b|.*\bpython\s*:$", s):
                in_python = ind + 1
                continue
            if in_python or not s or s.startswith("#") or s.endswith(":"):
                continue
            n = _SAY_NAMED.match(s)
            if n:                                    # `"Name" "text"`: a synthetic tag
                name = " ".join(strip_tags(_unescape(n.group(1))).split())
                tag = '"' + name + '"'
                if tag not in out.chars:
                    # "???", "...", "[mc]": the game decides; learned from the hook
                    real = name if re.search(r"\w", name) and not _VAR.search(name) else ""
                    out.chars[tag] = CharDef(tag, real)
                body, tail = n.group(2), n.group(3)
            else:
                m = _SAY.match(s)
                if not m:
                    continue
                tag, body, tail = m.group(1) or "", m.group(2), m.group(3)
            if tag == "narrator" and tag not in out.chars:
                tag = ""                             # Ren'Py's built-in narrator
            if tag and tag not in out.chars and (tag in _NOT_SPEAKERS or in_screen):
                continue                             # `add "x"`, `play music "y"`, …
            # A tag with no Character found (defined some other way, or only in a
            # .rpyc) is still a line: its name is learned from the game hook.
            if not _SAY_TAIL.match(tail):
                continue
            text = " ".join(strip_tags(_unescape(body)).split())
            if not text or not re.search(r"\w", text):
                continue
            out.lines.append(ScriptLine("" if tag == "extend" else tag, text, fname, no))
    return out


def load_folder(folder: str | Path) -> Script | None:
    """The dialogue of the Ren'Py game in `folder` (the one holding game/), or None
    when it has no readable scripts (e.g. only compiled .rpyc files)."""
    game = Path(folder) / "game"
    if not game.is_dir():
        game = Path(folder)
    sources: dict[str, str] = {}
    for p in game.rglob("*.rpy"):
        rel = p.relative_to(game).as_posix()
        try:
            sources[rel] = p.read_text("utf-8", "replace")
        except OSError:
            pass
    for arc in sorted(game.glob("*.rpa")):
        try:
            a = RpaArchive(arc)
        except (ArchiveError, OSError):
            continue
        for n in a.names():
            if n.endswith(".rpy") and n not in sources:
                try:
                    sources[n] = a.read(n).decode("utf-8", "replace")
                except OSError:
                    pass
    if not sources:
        return None
    sc = parse(sources)
    return sc if sc.lines else None


# ---------------------------------------------------------------- matching
def _norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", s.lower().replace("’", "'")))


@dataclass
class Match:
    line: ScriptLine
    speaker: str        # display name from the script ("" = unknown)
    text: str           # final text: the script's, with [variables] filled from OCR
    score: float
    speaker_sure: bool = True   # False: the same words are said by others too ("Yes.")


class Matcher:
    """Finds the script line behind an OCR read (fast enough for every line)."""
    MIN_SCORE = 0.8

    def __init__(self, script: Script):
        self.script = script
        self._norm = [_norm(_VAR.sub(" ", ln.text)) for ln in script.lines]
        self._index: dict[str, list[int]] = defaultdict(list)
        for i, n in enumerate(self._norm):
            for k in self._keys(n):
                self._index[k].append(i)
        # Words in a large share of all lines ("the", "you") only cost time.
        common = max(200, len(self._norm) // 25)
        self._index = {k: v for k, v in self._index.items() if len(v) <= common}
        self._last = -1                              # index of the last matched line
        self._said_by: dict[str, set[str]] = defaultdict(set)
        for n, ln in zip(self._norm, script.lines):
            self._said_by[n].add(ln.tag)

    @staticmethod
    def _keys(n: str) -> set[str]:
        """Words that can find a line even when the OCR got other words wrong."""
        return {w for w in n.split() if len(w) >= 3} or set(n.split())

    def match(self, text: str, name: str | None = None) -> Match | None:
        n = _norm(text)
        if not n:
            return None
        votes: dict[int, int] = defaultdict(int)
        for k in self._keys(n):
            for i in self._index.get(k, ()):
                votes[i] += 1
        if not votes:
            return None
        cands = sorted(votes, key=lambda i: -votes[i])[:40]
        best, best_score = None, 0.0
        for i in cands:
            r = difflib.SequenceMatcher(None, n, self._norm[i], autojunk=False).ratio()
            if 0 <= i - self._last <= 30:            # the story usually moves forward
                r += 0.03
            ln = self.script.lines[i]
            if name and self.script.speaker(ln.tag).lower() == name.lower():
                r += 0.02
            if r > best_score:
                best, best_score = i, r
        if best is None or best_score < self.MIN_SCORE:
            return None
        self._last = best
        ln = self.script.lines[best]
        sure = len(self._said_by[self._norm[best]]) == 1 and len(self._norm[best].split()) >= 3
        return Match(ln, self.script.speaker(ln.tag), fill_vars(ln.text, text), best_score, sure)


def _var_values(script_text: str, seen_text: str) -> list[str] | None:
    """What stands in place of each [variable] of script_text in seen_text (found by
    aligning the two texts, so slips elsewhere don't matter); None if one can't be
    placed."""
    marked = _VAR.sub("\x01", script_text)
    seen = seen_text.strip()
    sm = difflib.SequenceMatcher(None, marked, seen, autojunk=False)
    vals = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        n = marked.count("\x01", i1, i2)
        for _ in range(n):
            vals.append(seen[j1:j2].strip() if op != "equal" and n == 1 else "")
    return None if any(not v for v in vals) else vals


def fill_vars(script_text: str, ocr_text: str) -> str:
    """The script text with each [variable] replaced by what the OCR saw in its place
    (found by aligning the two texts, so OCR slips elsewhere don't matter)."""
    if not _VAR.search(script_text):
        return script_text
    vals = _var_values(script_text, ocr_text)
    if vals is None:
        return ocr_text            # couldn't place a variable: the OCR text is safer
    it = iter(vals)
    return _VAR.sub(lambda _m: next(it), script_text)


class Learned:
    """What the game showed for things the script leaves open, learned from the game
    hook's exact lines: the name of a character whose name is a variable
    (`define mc = Character("[player]")`) and the values of [variables] in dialogue.
    Lets the next lines be prepared ahead even for such characters (often the hero).

    A tag or variable seen with two different values is not trusted any more (one
    Character used for several people, a variable that changes): a wrong guess would
    only waste a request, but it would never help either."""

    def __init__(self, data: dict | None = None):
        data = data if isinstance(data, dict) else {}
        self.names: dict[str, str] = {str(k): str(v) for k, v in
                                      (data.get("names") or {}).items()}
        self.vars: dict[str, str] = {str(k): str(v) for k, v in
                                     (data.get("vars") or {}).items()}
        self.unsure: set[str] = {str(x) for x in (data.get("unsure") or [])}

    def to_dict(self) -> dict:
        return {"names": dict(self.names), "vars": dict(self.vars),
                "unsure": sorted(self.unsure)}

    def _put(self, table: dict, key: str, value: str, unsure_key: str) -> bool:
        if unsure_key in self.unsure or not value:
            return False
        old = table.get(key)
        if old is None:
            table[key] = value
            return True
        if old != value:
            del table[key]
            self.unsure.add(unsure_key)
            return True
        return False

    def learn(self, script: Script, line_id: str, who: str, text: str) -> bool:
        """A line the game showed (hook). True when something new was learned."""
        ln = script.line(line_id)
        if ln is None:
            return False
        changed = False
        who = (who or "").strip()
        if ln.tag and not script.speaker(ln.tag) and who:
            changed |= self._put(self.names, ln.tag, who, "tag:" + ln.tag)
        if text and _VAR.search(ln.text):
            vals = _var_values(ln.text, text)
            if vals is not None:
                it = iter(vals)
                filled = _VAR.sub(lambda _m: next(it), ln.text)
                if filled.split() != text.split():      # not exactly this line: no guess
                    vals = None
            if vals is not None:
                for var, val in zip(_VAR.findall(ln.text), vals):
                    if len(val) <= 40:                  # a name or a word, not a sentence
                        changed |= self._put(self.vars, var, val, "var:" + var)
        return changed

    def speaker(self, script: Script, tag: str) -> str:
        """Display name for a tag, from the script or learned ("" = still unknown)."""
        return script.speaker(tag) or self.names.get(tag, "")

    def fill(self, text: str) -> str | None:
        """The text with every [variable] filled from what was learned, or None when
        one isn't known yet."""
        missing = []

        def sub(m):
            v = self.vars.get(m.group(0))
            if v is None:
                missing.append(m.group(0))
                return m.group(0)
            return v
        out = _VAR.sub(sub, text)
        return None if missing else out
