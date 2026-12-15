"""A game's own images: loose files under game/ (or the folder) and those packed in its
Ren'Py .rpa archives, behind one index. Used for cover art and for character portraits
taken from the game's sprites. Loose files win over archived ones of the same name.
"""
from __future__ import annotations

import io
from pathlib import Path

EXT = (".png", ".jpg", ".jpeg", ".webp")


class GameImages:
    """The game's images: loose files under game/ (or the folder) and .rpa archives."""

    def __init__(self, folder: str | Path):
        root = Path(folder)
        self.base = root / "game" if (root / "game").is_dir() else root
        self.files: dict[str, Path] = {}
        self.arcs: dict[str, tuple] = {}         # name -> (archive, length)
        self.archives: list[Path] = []
        try:
            for f in self.base.rglob("*"):
                if f.suffix.lower() in EXT and f.is_file():
                    rel = f.relative_to(self.base).as_posix()
                    self.files[rel] = f
        except OSError:
            pass
        try:
            arcs = sorted(self.base.glob("*.rpa"))
        except OSError:
            arcs = []
        for arc in arcs:
            from .rpa import RpaArchive
            try:
                a = RpaArchive(arc)
            except Exception:
                continue
            self.archives.append(arc)
            for n, (_o, ln, _p) in a.index.items():
                if Path(n).suffix.lower() in EXT and n not in self.files:
                    self.arcs[n] = (a, ln)
        self._lower: dict[str, str] | None = None

    def names(self) -> list[str]:
        return list(self.files) + [n for n in self.arcs if n not in self.files]

    def size(self, name: str) -> int:
        if name in self.files:
            try:
                return self.files[name].stat().st_size
            except OSError:
                return 0
        return self.arcs.get(name, (None, 0))[1]

    def open(self, name: str):
        from PIL import Image
        if name in self.files:
            return Image.open(self.files[name])
        a, _ln = self.arcs[name]
        return Image.open(io.BytesIO(a.read(name)))

    def ref(self, name: str):
        """A file Path, or (archive Path, name inside it)."""
        if name in self.files:
            return self.files[name]
        return self.arcs[name][0].path, name

    def resolve(self, file: str) -> str | None:
        """The index name of a file as a script names it ("eileen happy.png" is looked up
        as written and under images/, any case, like Ren'Py's search path)."""
        if self._lower is None:
            self._lower = {n.lower(): n for n in self.names()}
        f = str(file).replace("\\", "/").lstrip("/").lower()
        for cand in (f, "images/" + f):
            if cand in self._lower:
                return self._lower[cand]
        return None

    def signature(self) -> str:
        """Changes when the game's images change (a new version): the archives' sizes and
        times and the number of loose images."""
        parts = [str(len(self.files))]
        for a in self.archives:
            try:
                st = a.stat()
                parts.append(f"{a.name}:{st.st_size}:{int(st.st_mtime)}")
            except OSError:
                pass
        return "|".join(parts)
