"""Edit a game's details: its name, developer, release year, version, status, genres,
tags and description, its cover (tall) and banner (wide) pictures, and "Fill from
VNDB" (only the game's name is sent). Nothing is saved until Save; pictures chosen are
used only then."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from .. import covers
from .components import Dialog, button, confirm, info as info_dialog, label

FIELDS = ("developer", "released", "version", "description")
STATUS = [("playing", "Playing"), ("finished", "Finished"), ("on_hold", "On hold"),
          ("dropped", "Dropped")]


class _Relay(QObject):
    found = Signal(object)            # VNDB results (from the worker)


def _split(text: str) -> list[str]:
    return list(dict.fromkeys(t.strip().lstrip("#") for t in text.split(",")
                              if t.strip().lstrip("#")))


class GameEditDialog(Dialog):
    def __init__(self, parent, cfg, base: Path, game: str, voice_label=None):
        super().__init__(parent, f"Edit {game}", "Changes are saved when you press Save.",
                         "pencil", width=760)
        self.cfg, self.base, self.game = cfg, Path(base), game
        self.info = cfg.game_info(game)
        self.folder_wanted = False
        self._images: dict[str, str] = {}      # kind -> file to use, or "" to reset
        self._entry: dict | None = None        # a VNDB entry chosen (its art on Save)
        self._relay = _Relay()
        self._relay.found.connect(self._on_found)

        cols = QHBoxLayout()
        cols.setSpacing(20)
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.ed_name = QLineEdit(game)
        self.ed_dev = QLineEdit(self.info.get("developer", ""))
        self.ed_dev.setPlaceholderText("Studio or person")
        self.ed_year = QLineEdit(self.info.get("released", ""))
        self.ed_year.setPlaceholderText("Year, e.g. 2025")
        self.ed_ver = QLineEdit(self.info.get("version", ""))
        auto = self.info.get("version_auto", "")
        self.ed_ver.setPlaceholderText(f"{auto} (read from the game)" if auto
                                       else "Not known")
        self.cb_status = QComboBox()
        for k, t in STATUS:
            self.cb_status.addItem(t, k)
        self.cb_status.setCurrentIndex(max(0, self.cb_status.findData(
            self.info.get("status", "playing"))))
        self.ed_genres = QLineEdit(", ".join(self.info.get("genres") or []))
        self.ed_genres.setPlaceholderText("Mystery, Romance…")
        self.ed_tags = QLineEdit(", ".join(self.info.get("tags") or []))
        self.ed_tags.setPlaceholderText("Your own tags, e.g. favourite")
        self.ed_desc = QPlainTextEdit(self.info.get("description", ""))
        self.ed_desc.setPlaceholderText("What the game is about")
        self.ed_desc.setFixedHeight(110)
        rows = [("Name", self.ed_name), ("Developer", self.ed_dev), ("Released", self.ed_year),
                ("Version", self.ed_ver), ("Status", self.cb_status), ("Genres", self.ed_genres),
                ("Tags", self.ed_tags), ("Description", self.ed_desc)]
        for i, (k, w) in enumerate(rows):
            lb = label(k, "footnote")
            lb.setBuddy(w)
            w.setAccessibleName(k)
            form.addWidget(lb, i, 0, Qt.AlignTop if k == "Description" else Qt.AlignVCenter)
            form.addWidget(w, i, 1)
        form.setColumnStretch(1, 1)
        left = QWidget()
        left.setLayout(form)
        cols.addWidget(left, 3)

        pics = QVBoxLayout()
        pics.setSpacing(8)
        self.lbl_poster = QLabel()
        self.lbl_poster.setFixedSize(110, 165)
        self.lbl_banner = QLabel()
        self.lbl_banner.setFixedSize(208, 117)
        for lbl in (self.lbl_poster, self.lbl_banner):
            lbl.setObjectName("artPreview")
            lbl.setAlignment(Qt.AlignCenter)
        for kind, lbl, title in (("poster", self.lbl_poster, "Cover (tall)"),
                                 ("banner", self.lbl_banner, "Banner (wide)")):
            pics.addWidget(label(title, "footnote"))
            pics.addWidget(lbl)
            r = QHBoxLayout()
            r.setSpacing(6)
            r.addWidget(button("Choose file…", "image", "",
                               slot=lambda _=False, k=kind: self._choose(k)))
            r.addWidget(button("Reset", "", "link", tip="Use the game's own art again",
                               slot=lambda _=False, k=kind: self._reset(k)))
            r.addStretch(1)
            pics.addLayout(r)
        pics.addStretch(1)
        cols.addLayout(pics, 2)
        self.content.addLayout(cols)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.b_vndb = button("Fill from VNDB", "globe", "",
                             tip="Look the game up on vndb.org: developer, description, "
                                 "release year, cover and banner (only its name is sent)",
                             slot=self.fill_from_vndb)
        tools.addWidget(self.b_vndb)
        tools.addWidget(button("Change folder…", "folder-open", "link",
                               tip="Save, then point to the game's folder (a new version)",
                               slot=self._folder))
        tools.addStretch(1)
        self.lbl_note = label("", "footnote")
        tools.addWidget(self.lbl_note)
        self.content.addLayout(tools)
        self.add_button("Cancel", accept=False)
        b = self.add_button("Save", "primary", accept=False)
        b.setDefault(True)
        b.clicked.connect(self._save)
        self._show_art()

    # ---------------------------------------------------------- pictures
    def _art_path(self, kind: str) -> str | None:
        if kind in self._images:
            return self._images[kind] or None
        if kind == "poster":
            p = covers.cached_poster(self.base, self.game)
        else:
            p = covers.cached(self.base, self.game)
        return str(p) if p else None

    def _show_art(self):
        for kind, lbl in (("poster", self.lbl_poster), ("banner", self.lbl_banner)):
            path = self._art_path(kind)
            pm = QPixmap(path) if path else QPixmap()
            if pm.isNull():
                lbl.setPixmap(QPixmap())
                lbl.setText("Made from the game's art" if kind == "poster" else "No banner yet")
                continue
            pm = pm.scaled(lbl.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - lbl.width()) // 2, (pm.height() - lbl.height()) // 2,
                         lbl.width(), lbl.height())
            lbl.setPixmap(pm)

    def _choose(self, kind: str):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            if QPixmap(path).isNull():
                info_dialog(self, "Not a picture", f"{path} couldn't be opened as a picture.")
                return
            self._images[kind] = path
            self._show_art()

    def _reset(self, kind: str):
        self._images[kind] = ""
        self._show_art()

    def _folder(self):
        self.folder_wanted = True
        self._save()

    # ---------------------------------------------------------- VNDB
    def fill_from_vndb(self):
        self.b_vndb.setEnabled(False)
        self.lbl_note.setText("Looking it up on VNDB…")
        names = covers.search_names(self.ed_name.text().strip() or self.game, self.info)
        vid = self.info.get("vndb_id") or ""

        def work():
            try:
                if vid:
                    got, sure = covers.vndb_query(["id", "=", vid], 1), True
                else:
                    got, sure = covers.vndb_search(names)
                payload = {"results": got, "sure": sure}
            except Exception as e:
                payload = {"error": str(e)}
            try:
                self._relay.found.emit(payload)
            except RuntimeError:
                pass
        threading.Thread(target=work, name="vndb", daemon=True).start()

    def _on_found(self, payload: dict):
        self.b_vndb.setEnabled(True)
        self.lbl_note.setText("")
        if payload.get("error"):
            info_dialog(self, "VNDB didn't answer", f"Couldn't reach vndb.org: {payload['error']}")
            return
        got = payload.get("results") or []
        if not got:
            info_dialog(self, "Not on VNDB", "VNDB has no game by this name. Try the game's "
                        "full title as its name.")
            return
        entry = got[0] if payload.get("sure") and len(got) >= 1 else self._pick(got)
        if entry is None:
            return
        meta = covers.vndb_metadata(entry)
        edits = {"developer": self.ed_dev, "released": self.ed_year}
        clash = [k for k, w in edits.items() if meta.get(k) and w.text().strip()
                 and w.text().strip() != meta[k]]
        if meta.get("description") and self.ed_desc.toPlainText().strip() and \
                self.ed_desc.toPlainText().strip() != meta["description"]:
            clash.append("description")
        replace = True
        if clash:
            replace = confirm(self, "Replace what you wrote?",
                              "VNDB has a different " + ", ".join(clash) +
                              ". Replace yours with VNDB's? (Empty fields are filled "
                              "either way.)", "Replace")
        for k, w in edits.items():
            if meta.get(k) and (replace or not w.text().strip()):
                w.setText(meta[k])
        if meta.get("description") and (replace or not self.ed_desc.toPlainText().strip()):
            self.ed_desc.setPlainText(meta["description"])
        self._entry = entry
        self.lbl_note.setText(f"From VNDB: {entry.get('title', '')}. Its cover is used "
                              "when you save.")

    def _pick(self, got: list[dict]) -> dict | None:
        d = Dialog(self, "Which one is it?", "VNDB entries with this name.", "globe")
        lst = QListWidget()
        lst.setAccessibleName("VNDB entries")
        for e in got[:8]:
            it = QListWidgetItem(covers.describe(e))
            it.setData(Qt.UserRole, e)
            lst.addItem(it)
        lst.setCurrentRow(0)
        lst.setMinimumHeight(150)
        d.content.addWidget(lst)
        d.add_button("Cancel", accept=False)
        b = d.add_button("Use this one", "primary")
        b.setDefault(True)
        lst.itemDoubleClicked.connect(lambda _i: d.accept())
        if d.exec() != QDialog.Accepted or lst.currentItem() is None:
            return None
        return lst.currentItem().data(Qt.UserRole)

    # ---------------------------------------------------------- save
    def new_name(self) -> str:
        n = self.ed_name.text().strip()
        return n if n and n != self.game else ""

    def _save(self):
        new = self.new_name()
        if new and (new in self.cfg.settings.games or new in self.cfg.settings.voices):
            info_dialog(self, "Name taken", f"There's already a game called “{new}”.")
            return
        info = self.info
        for k, w in (("developer", self.ed_dev), ("released", self.ed_year),
                     ("version", self.ed_ver)):
            v = w.text().strip()
            if v:
                info[k] = v
            else:
                info.pop(k, None)
        desc = self.ed_desc.toPlainText().strip()
        if desc:
            info["description"] = desc
        else:
            info.pop("description", None)
        info["status"] = self.cb_status.currentData()
        for k, w in (("genres", self.ed_genres), ("tags", self.ed_tags)):
            vals = _split(w.text())
            if vals:
                info[k] = vals
            else:
                info.pop(k, None)
        for kind, path in self._images.items():
            try:
                if path:
                    covers.set_image(self.base, self.game, path, kind)
                else:
                    covers.clear_image(self.base, self.game, kind)
            except Exception as e:
                info_dialog(self, "Couldn't use the picture", f"{path}\n\n{e}")
                return
        if self._entry is not None:
            info["vndb_id"] = self._entry.get("id", "")
            entry, base, game = self._entry, self.base, self.game
            host = self.parent()

            def work():
                try:
                    covers.vndb_save(base, game, entry)
                    covers.compose_poster(base, game)
                    covers.make_backdrop(base, game)
                except Exception as e:
                    from .. import applog
                    applog.log("games", f"{game}: couldn't download the VNDB art ({e})")
                    return
                sig = getattr(host, "cover_ready", None)
                if sig is not None:
                    try:
                        sig.emit(game)
                    except RuntimeError:
                        pass
            threading.Thread(target=work, name="vndb", daemon=True).start()
        self.cfg.save()
        self.accept()

