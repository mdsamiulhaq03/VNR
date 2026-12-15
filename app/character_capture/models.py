"""The shapes every portrait source shares: what is asked for, how good a picture is,
and what comes back. No Qt, no image processing here."""
from __future__ import annotations

from dataclasses import dataclass, field

# Where a portrait came from. "manual" is anything the user chose (drag box, file,
# paste, the face picker, the hotkey); the rest were found automatically.
MANUAL = "manual"
SOURCES = ("renpy", "asset", "screen", "segment")
# Better sources replace worse ones (the game's own sprite beats a screenshot).
SOURCE_RANK = {"renpy": 3, "asset": 2, "segment": 1, "screen": 1}


def auto_src(source: str) -> str:
    return f"auto-{source}"


def source_of(portrait_src: str) -> str:
    """"auto-renpy" -> "renpy"; "" / "manual" -> "manual"."""
    s = str(portrait_src or "")
    return s[5:] if s.startswith("auto-") else MANUAL


@dataclass(frozen=True)
class NormRect:
    """A rectangle in fractions of the image (0..1), so it fits any window size."""
    x: float
    y: float
    w: float
    h: float

    @staticmethod
    def from_px(rect, width: int, height: int) -> "NormRect":
        x, y, w, h = rect
        return NormRect(x / width, y / height, w / width, h / height)

    def to_px(self, width: int, height: int) -> tuple[int, int, int, int]:
        return (int(round(self.x * width)), int(round(self.y * height)),
                max(1, int(round(self.w * width))), max(1, int(round(self.h * height))))

    def clamp(self) -> "NormRect":
        x, y = max(0.0, self.x), max(0.0, self.y)
        r, b = min(1.0, self.x + self.w), min(1.0, self.y + self.h)
        return NormRect(x, y, max(0.0, r - x), max(0.0, b - y))

    def as_list(self) -> list[float]:
        return [round(self.x, 5), round(self.y, 5), round(self.w, 5), round(self.h, 5)]


@dataclass
class Region:
    """A part of the screen a portrait must not show."""
    rect: NormRect
    kind: str            # "dialogue" | "name" | "text" | "panel" | "menu"
    source: str          # "config" | "ocr" | "auto" | "cache"


@dataclass
class QualityPolicy:
    """How strict the automatic portraits are. Scores are 0..100."""
    weights: dict = field(default_factory=lambda: {
        "face": 25, "sharpness": 20, "ui": 20, "visibility": 15, "exposure": 10,
        "stability": 10})
    save_min: float = 85.0         # this good: saved automatically
    retry_min: float = 70.0        # 70..85: worth another frame or crop
    min_face_px: int = 48          # a smaller face is too small for a portrait
    second_face: float = 0.35      # another face this big (vs. the speaker's) in the
    #                                crop: two people in the picture
    upgrade_margin: float = 5.0    # an automatic portrait is replaced only by a better one
    native_no_face: bool = True    # a sprite of the right character without a found face
    #                                may still be used (the head from the sprite's top)
    fade_delta: float = 0.06       # frame brightness this far from the brightest: a fade
    min_brightness: float = 0.08   # a frame this dark is black (a scene change)


@dataclass
class QualityReport:
    score: float = 0.0                                   # 0..100
    parts: dict = field(default_factory=dict)            # name -> 0..1
    fails: list = field(default_factory=list)            # mandatory: never saved
    notes: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.fails

    def verdict(self, policy: QualityPolicy) -> str:
        """"save", "retry" (try another frame or crop) or "reject"."""
        if self.fails:
            return "reject"
        if self.score >= policy.save_min:
            return "save"
        return "retry" if self.score >= policy.retry_min else "reject"

    def as_dict(self) -> dict:
        return {"score": round(self.score, 1),
                "parts": {k: round(v, 3) for k, v in self.parts.items()},
                "fails": list(self.fails), "notes": list(self.notes)}


@dataclass
class SpriteInfo:
    """What the Ren'Py hook knows about the speaker's sprite on screen (hook v9+)."""
    tag: str = ""
    attrs: tuple = ()
    bounds: tuple | None = None      # x, y, w, h in the game's virtual pixels
    screen: tuple | None = None      # the game's virtual width, height
    shown: tuple = ()                # tags shown on the master layer
    version: tuple = ()              # renpy.version_tuple
    render: bool = False             # the game can render a displayable to a file

    @staticmethod
    def from_packet(d) -> "SpriteInfo | None":
        if not isinstance(d, dict):
            return None

        def nums(v, n):
            try:
                if isinstance(v, (list, tuple)) and len(v) == n:
                    out = tuple(float(x) for x in v)
                    return out if all(x == x for x in out) else None
            except (TypeError, ValueError):
                pass
            return None

        tag = d.get("tag")
        tag = " ".join(str(tag).split()) if isinstance(tag, str) else ""
        attrs = tuple(str(a) for a in (d.get("attrs") or ()) if isinstance(a, str))[:12]
        shown = tuple(str(a) for a in (d.get("shown") or ()) if isinstance(a, str))[:16]
        ver = tuple(int(x) for x in (d.get("rv") or ()) if isinstance(x, int))[:4]
        return SpriteInfo(tag[:64], attrs, nums(d.get("bounds"), 4), nums(d.get("scr"), 2),
                          shown, ver, bool(d.get("render")))

    @property
    def name(self) -> str:
        """The full image name shown: tag plus attributes ("eileen happy")."""
        return " ".join((self.tag,) + tuple(self.attrs)).strip()

    def bounds_px(self, width: int, height: int) -> tuple[int, int, int, int] | None:
        """The sprite's box in the captured window's pixels."""
        if not self.bounds or not self.screen or self.screen[0] <= 0 or self.screen[1] <= 0:
            return None
        sx, sy = width / self.screen[0], height / self.screen[1]
        x, y, w, h = self.bounds
        return int(x * sx), int(y * sy), max(1, int(w * sx)), max(1, int(h * sy))


@dataclass
class CaptureRequest:
    """Everything a portrait attempt needs, gathered on the UI thread."""
    game: str
    name: str
    folder: str = ""                 # the game's folder (asset search), "" = unknown
    exe: str = ""
    regions: dict = field(default_factory=dict)   # {"text": frac, "name": frac}
    sprite: SpriteInfo | None = None
    tags: tuple = ()                 # image tags the script ties to this character
    existing_src: str = ""           # the character's portrait_src ("" with a portrait = manual)
    existing_score: float = 0.0
    has_portrait: bool = False


@dataclass
class CaptureResult:
    """One candidate portrait from any source."""
    image: object                    # PIL image (RGBA for sprites and assets)
    source: str                      # "renpy" | "asset" | "screen" | "segment"
    report: QualityReport
    key: str = ""                    # identifies the attempt (never retried once failed)
    face: tuple | None = None        # x, y, w, h in the source image
    crop: tuple | None = None        # x, y, w, h of the crop in the source image
    meta: dict = field(default_factory=dict)

    @property
    def score(self) -> float:
        return self.report.score

    def eligible(self, policy: QualityPolicy) -> bool:
        return self.report.verdict(policy) == "save"


def should_replace(has_portrait: bool, existing_src: str, existing_score: float,
                   new: CaptureResult | None, policy: QualityPolicy) -> bool:
    """May an automatic result become the character's portrait? Never over a portrait
    the user chose (or one from before sources were recorded); over an automatic one
    only when clearly better."""
    if new is None or not new.eligible(policy):
        return False
    if not has_portrait:
        return True
    old = source_of(existing_src)
    if not existing_src or old == MANUAL:
        return False
    new_rank, old_rank = SOURCE_RANK.get(new.source, 0), SOURCE_RANK.get(old, 0)
    if new_rank != old_rank:                 # a sprite beats a screenshot, never the reverse
        return new_rank > old_rank
    return new.score >= float(existing_score or 0) + policy.upgrade_margin
