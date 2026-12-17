"""Every achievement, defined in one place.

An achievement is a goal for one metric (app/achievements/facts.py works the metrics
out from what was recorded). Most come in tiers: a family of goals for the same metric,
each with its own name and rarity. To add one, add a line to a family below (or a new
family); ids are "<family>.<goal>" and must never change once released, since
achievements.json remembers unlocks by id.

scope "global": counted over every game. scope "game": earned once per game (stored as
"<id>@<game>")."""
from __future__ import annotations

from dataclasses import dataclass

CATEGORIES = [            # (key, label, icon), in page order
    ("playtime", "Playtime", "clock"),
    ("reading", "Reading", "book-open"),
    ("characters", "Characters", "users"),
    ("voices", "Voices", "audio-lines"),
    ("consistency", "Consistency", "flame"),
    ("collection", "Collection", "library"),
    ("special", "Special", "sparkles"),
]
CATEGORY_LABEL = {k: t for k, t, _i in CATEGORIES}

RARITIES = ["common", "uncommon", "rare", "epic", "legendary"]
RARITY_LABEL = {r: r.title() for r in RARITIES}
XP = {"common": 10, "uncommon": 25, "rare": 50, "epic": 100, "legendary": 250}
_LETTER = {"c": "common", "u": "uncommon", "r": "rare", "e": "epic", "l": "legendary"}


@dataclass(frozen=True)
class Ach:
    id: str
    category: str
    title: str
    desc: str
    icon: str
    rarity: str
    metric: str
    goal: float
    scope: str = "global"            # "global" | "game"
    hidden: bool = False             # shown as "Hidden achievement" until unlocked
    family: str = ""
    tier: int = 0                    # 1, 2, 3... within the family (0: a one-off)

    @property
    def xp(self) -> int:
        return XP[self.rarity]

    def key(self, game: str = "") -> str:
        """The id achievements.json stores it under."""
        return f"{self.id}@{game}" if self.scope == "game" else self.id


# ---- metrics: how a value is written ("12 h 05 m", "1,240 lines")
def _n(v: float) -> str:
    return f"{int(v):,}"


def _hours(v: float) -> str:
    s = int(round(v * 3600))
    h, m = s // 3600, (s % 3600) // 60
    return f"{h} h {m:02d} m" if h else f"{m} m"


UNITS = {            # metric -> (formatter, unit word or "")
    "play_hours": (_hours, ""), "longest_session_h": (_hours, ""),
    "sessions": (_n, "sessions"), "lines": (_n, "lines"), "words": (_n, "words"),
    "session_lines_max": (_n, "lines"), "met": (_n, "characters"),
    "char_lines_max": (_n, "lines"), "hand_voices": (_n, "voices"),
    "portraits": (_n, "portraits"), "fav_chars": (_n, "favourites"),
    "ai_cast": (_n, "characters"), "voiced": (_n, "lines"), "generated": (_n, "clips"),
    "presets_heard": (_n, "voices"), "presets_created": (_n, "voices"),
    "recorded_voices": (_n, "voices"), "fav_voices": (_n, "voices"),
    "days_played": (_n, "days"), "best_streak": (_n, "days"), "hour_days": (_n, "days"),
    "games_played": (_n, "games"), "games_finished": (_n, "games"),
    "stories_done": (_n, "stories"), "rated": (_n, "games"), "reviews": (_n, "reviews"),
    "story_pct": (lambda v: f"{int(v)}%", ""), "complete": (_n, ""),
    "first_session": (_n, ""), "night_owl": (_n, "sessions"), "early_bird": (_n, "sessions"),
    "marathon_h": (_hours, ""), "weekends": (_n, "weekends"), "comeback_days": (_n, "days"),
    "new_year": (_n, ""), "double_days": (_n, "days"), "instant": (_n, "sessions"),
}

# Metrics counted from VN Reader's own counters (achievements.json), which only started
# when achievements were added: the page says "tracked since <date>" for them.
TRACKED = {"voiced", "generated", "presets_heard"}


def fmt(metric: str, v: float) -> str:
    f, unit = UNITS.get(metric, (_n, ""))
    return f(v) + (f" {unit}" if unit else "")


def progress_text(metric: str, value: float, goal: float) -> str:
    f, unit = UNITS.get(metric, (_n, ""))
    return f"{f(min(value, goal))} / {f(goal)}" + (f" {unit}" if unit else "")


# ---- the registry
ALL: list[Ach] = []


def _plural(n: float, word: str) -> str:
    n_ = int(n) if float(n).is_integer() else n
    return f"{n_:,} {word}{'' if n_ == 1 else 's'}"


def _gid(goal: float) -> str:
    return str(int(goal)) if float(goal).is_integer() else f"{goal}"


def tiers(family: str, category: str, metric: str, icon: str, desc, steps,
          scope: str = "global", hidden: bool = False) -> None:
    """steps: [(goal, title, rarity letter c/u/r/e/l)]; desc: goal -> text."""
    for i, (goal, title, r) in enumerate(steps, 1):
        ALL.append(Ach(f"{family}.{_gid(goal)}", category, title, desc(goal), icon, _LETTER[r],
                       metric, float(goal), scope, hidden, family, i))


def one(id_: str, category: str, metric: str, goal: float, title: str, desc: str,
        icon: str, rarity: str, scope: str = "global", hidden: bool = False) -> None:
    ALL.append(Ach(id_, category, title, desc, icon, _LETTER[rarity], metric, float(goal),
                   scope, hidden, id_.split(".")[0], 0))


# 1. Playtime
one("first.session", "playtime", "first_session", 1, "Opening Scene",
    "Read along with your first game", "rocket", "c")
tiers("hours", "playtime", "play_hours", "clock",
      lambda n: f"Read for {_plural(n, 'hour')} in total", [
          (1, "Settling In", "c"), (5, "Getting Comfortable", "c"), (10, "Regular", "u"),
          (25, "Devoted Reader", "u"), (50, "Story Enthusiast", "r"),
          (100, "Centurion", "r"), (250, "Lost in Stories", "e"),
          (500, "Living in Fiction", "e"), (1000, "A Thousand Hours", "l")])
tiers("session", "playtime", "longest_session_h", "hourglass",
      lambda n: f"Read for {_plural(n, 'hour')} in one session", [
          (1, "One More Scene", "c"), (3, "Deep Dive", "u"), (6, "Marathon Session", "e")])
tiers("sessions", "playtime", "sessions", "timer",
      lambda n: f"Start {n:,} reading sessions", [
          (10, "Coming Back", "c"), (50, "Habit Forming", "u"), (100, "Part of the Day", "r"),
          (500, "Lifelong Reader", "l")])
tiers("game.hours", "playtime", "play_hours", "clock",
      lambda n: f"Read one game for {_plural(n, 'hour')}", [
          (1, "First Hour", "c"), (5, "Hooked", "c"), (10, "Invested", "u"),
          (25, "Committed", "r"), (50, "Obsessed", "e")], scope="game")

# 2. Reading
tiers("lines", "reading", "lines", "book-open",
      lambda n: f"Read {n:,} lines of dialogue", [
          (100, "First Words", "c"), (1000, "Page Turner", "c"), (5000, "Bookworm", "u"),
          (10000, "Avid Reader", "u"), (25000, "Library Card", "r"),
          (50000, "Literary Veteran", "r"), (100000, "Living Archive", "e"),
          (250000, "Tome Devourer", "e"), (500000, "Endless Story", "l")])
tiers("words", "reading", "words", "scroll-text",
      lambda n: f"Read {n:,} words", [
          (10000, "A Short Story", "c"), (100000, "A Novel's Worth", "u"),
          (1000000, "Million Words", "e"), (5000000, "Word Ocean", "l")])
tiers("burst", "reading", "session_lines_max", "message-square-quote",
      lambda n: f"Read {n:,} lines in one session", [
          (500, "On a Roll", "u"), (1000, "Can't Put It Down", "r"),
          (2500, "Binge Reader", "e")])
tiers("game.lines", "reading", "lines", "book-marked",
      lambda n: f"Read {n:,} lines in one game", [
          (1000, "Into the Story", "c"), (5000, "Following Along", "u"),
          (10000, "Deep in the Plot", "u"), (25000, "Chapter after Chapter", "r"),
          (50000, "Every Word", "e")], scope="game")

# 3. Characters
tiers("met", "characters", "met", "user-round-plus",
      lambda n: f"Meet {n:,} characters across your games", [
          (10, "New Faces", "c"), (50, "Social Circle", "u"), (100, "Familiar Faces", "r"),
          (250, "Cast of Hundreds", "e"), (500, "Everyone's Friend", "l")])
tiers("game.met", "characters", "met", "users",
      lambda n: f"Meet {n:,} characters in one game", [
          (5, "Introductions", "c"), (10, "Full Cast", "u"), (20, "Ensemble", "r"),
          (40, "Crowded Stage", "e")], scope="game")
tiers("bond", "characters", "char_lines_max", "heart",
      lambda n: f"Hear {n:,} lines from a single character", [
          (500, "Getting Close", "u"), (1000, "Kindred Spirit", "r"),
          (5000, "Inseparable", "l")])
tiers("handpicked", "characters", "hand_voices", "user-check",
      lambda n: f"Pick a voice by hand for {_plural(n, 'character')}", [
          (1, "Casting Call", "c"), (10, "Casting Director", "u"),
          (50, "Voice Matchmaker", "r"), (200, "Master of Casting", "e")])
tiers("portraits", "characters", "portraits", "image",
      lambda n: f"Give {_plural(n, 'character')} a portrait", [
          (1, "Say Cheese", "c"), (25, "Photo Album", "u"), (100, "Portrait Gallery", "r")])
tiers("favchars", "characters", "fav_chars", "heart",
      lambda n: f"Mark {_plural(n, 'favourite character')}", [
          (1, "Soft Spot", "c"), (10, "Fan Club", "u")])
tiers("aicast", "characters", "ai_cast", "sparkles",
      lambda n: f"Let the AI cast {n:,} characters", [
          (10, "Assisted Casting", "c"), (100, "Trusting the Director", "r")])

# 4. Voices (lines voiced / clips / voices heard are counted from now on)
tiers("voiced", "voices", "voiced", "audio-lines",
      lambda n: f"Have {n:,} lines read aloud", [
          (100, "First Performance", "c"), (1000, "Radio Drama", "u"),
          (10000, "Audiobook", "r"), (50000, "Full Production", "e"),
          (100000, "Voice of a Generation", "l")])
tiers("generated", "voices", "generated", "wand-sparkles",
      lambda n: f"Generate {n:,} AI voice clips", [
          (100, "Warming Up the Studio", "c"), (1000, "Studio Session", "u"),
          (10000, "Recording Marathon", "e")])
tiers("variety", "voices", "presets_heard", "palette",
      lambda n: f"Hear {n:,} different voices", [
          (5, "Variety Show", "c"), (15, "Many Voices", "u"), (30, "Full Chorus", "r")])
tiers("presets", "voices", "presets_created", "mic-vocal",
      lambda n: f"Create {_plural(n, 'voice')} of your own", [
          (1, "Sound Designer", "c"), (5, "Voice Crafter", "u"), (15, "Voice Architect", "r")])
tiers("recorded", "voices", "recorded_voices", "mic",
      lambda n: f"Make {_plural(n, 'voice')} from your own recordings", [
          (1, "Behind the Mic", "u"), (5, "Recording Artist", "r")])
tiers("favvoices", "voices", "fav_voices", "star",
      lambda n: f"Star {_plural(n, 'favourite voice')}", [
          (1, "Good Ear", "c"), (10, "Connoisseur", "u")])

# 5. Consistency
tiers("days", "consistency", "days_played", "calendar-check",
      lambda n: f"Read on {n:,} different days", [
          (7, "A Week of Stories", "c"), (30, "Month of Reading", "u"),
          (100, "Hundred Days", "r"), (365, "A Year of Stories", "l")])
tiers("streak", "consistency", "best_streak", "flame",
      lambda n: f"Read {n:,} days in a row", [
          (3, "Kindling", "c"), (7, "Week Streak", "u"), (14, "Fortnight Flame", "u"),
          (30, "Monthly Ritual", "r"), (60, "Unbroken", "e"), (100, "Eternal Flame", "e"),
          (365, "Every Single Day", "l")])
tiers("hourdays", "consistency", "hour_days", "calendar-days",
      lambda n: f"Read for at least an hour on {n:,} days", [
          (7, "Quality Time", "u"), (30, "Dedicated Evenings", "r"),
          (100, "Reading Is Life", "e")])

# 6. Collection
tiers("games", "collection", "games_played", "gamepad-2",
      lambda n: f"Read {_plural(n, 'game')}", [
          (1, "First Story", "c"), (3, "Sampler", "c"), (5, "Collector", "u"),
          (10, "Curator", "r"), (25, "Archivist", "e"), (50, "Grand Library", "l")])
tiers("finished", "collection", "games_finished", "flag",
      lambda n: f"Mark {_plural(n, 'game')} as finished", [
          (1, "The End", "c"), (3, "Closure", "u"), (5, "Finisher", "r"),
          (10, "Completionist Spirit", "e"), (25, "Saga Master", "l")])
tiers("stories", "collection", "stories_done", "badge-check",
      lambda n: f"Read every line of {n:,} {'story' if n == 1 else 'stories'}", [
          (1, "Every Last Line", "r"), (5, "Thorough Reader", "e"),
          (10, "Nothing Left Unread", "l")])
tiers("rated", "collection", "rated", "star",
      lambda n: f"Rate {_plural(n, 'game')}", [
          (1, "Critic", "c"), (5, "Reviewer", "u"), (10, "Tastemaker", "r")])
tiers("reviews", "collection", "reviews", "quote",
      lambda n: f"Write {_plural(n, 'review')}", [
          (1, "Thoughts Shared", "c"), (5, "Columnist", "u")])
tiers("game.story", "collection", "story_pct", "target",
      lambda n: "Read the whole story" if n == 100 else f"Read {n:g}% of the story", [
          (25, "Act One", "c"), (50, "Halfway There", "u"), (75, "The Final Act", "r"),
          (100, "Story Complete", "e")], scope="game")
one("game.complete", "collection", "complete", 1, "Completionist",
    "Read the whole story and meet 20 or more characters", "crown", "l", scope="game")

# 7. Special (hidden until unlocked)
one("night.owl", "special", "night_owl", 1, "Night Owl",
    "Start a reading session of 10 minutes or more between midnight and 4 am", "moon-star",
    "u", hidden=True)
one("early.bird", "special", "early_bird", 1, "Early Bird",
    "Start a reading session of 10 minutes or more between 5 and 7 am", "sunrise", "u",
    hidden=True)
one("marathon.day", "special", "marathon_h", 8, "Marathon Day",
    "Read for 8 hours in a single day", "mountain", "e", hidden=True)
one("weekend.reader", "special", "weekends", 4, "Weekend Reader",
    "Read on both Saturday and Sunday of 4 weekends", "party-popper", "r", hidden=True)
one("comeback", "special", "comeback_days", 30, "The Return",
    "Come back to reading after 30 days or more away", "repeat", "u", hidden=True)
one("new.year", "special", "new_year", 1, "New Year, New Story",
    "Read on the first of January", "sparkle", "r", hidden=True)
one("double.feature", "special", "double_days", 1, "Double Feature",
    "Read two different games on the same day", "swords", "u", hidden=True)
one("instant.voice", "special", "instant", 1, "Instant Voice",
    "Have a session of 100+ lines where nearly every voice was ready in under half a second",
    "zap", "e", hidden=True)

BY_ID = {a.id: a for a in ALL}
GLOBAL = [a for a in ALL if a.scope == "global"]
PER_GAME = [a for a in ALL if a.scope == "game"]


def family_of(a: Ach) -> list[Ach]:
    """The tiers of a's family, lowest first (just [a] for a one-off)."""
    if not a.tier:
        return [a]
    return [x for x in ALL if x.family == a.family and x.scope == a.scope]


# ---- levels: XP needed for level L is 25 * L * (L - 1)  (L2 at 50, L10 at 2,250)
def xp_for_level(level: int) -> int:
    return 25 * level * (level - 1)


def level_for(xp: int) -> tuple[int, int, int]:
    """(level, xp into this level, xp this level needs)."""
    lv = 1
    while xp >= xp_for_level(lv + 1):
        lv += 1
    lo, hi = xp_for_level(lv), xp_for_level(lv + 1)
    return lv, xp - lo, hi - lo


def check_registry() -> list[str]:
    """Problems with the definitions (empty when fine): for the selftest and tests."""
    out = []
    ids = [a.id for a in ALL]
    for i in sorted({x for x in ids if ids.count(x) > 1}):
        out.append(f"duplicate id {i}")
    cats = {k for k, _t, _i in CATEGORIES}
    for a in ALL:
        if a.category not in cats:
            out.append(f"{a.id}: unknown category {a.category}")
        if a.metric not in UNITS:
            out.append(f"{a.id}: unknown metric {a.metric}")
        if a.rarity not in XP:
            out.append(f"{a.id}: unknown rarity {a.rarity}")
    fams: dict[tuple, list[Ach]] = {}
    for a in ALL:
        if a.tier:
            fams.setdefault((a.family, a.scope), []).append(a)
    for (fam, _s), xs in fams.items():
        goals = [a.goal for a in xs]
        if goals != sorted(goals) or len(set(goals)) != len(goals):
            out.append(f"{fam}: goals must rise")
        rs = [RARITIES.index(a.rarity) for a in xs]
        if rs != sorted(rs):
            out.append(f"{fam}: rarities must not fall")
    return out
