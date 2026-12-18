"""ROM Verifier → Library Checks → Check GOG Installers…: GOG offline installers, checked against gogdb.org and
against themselves (signature, checksums). Read-only: nothing next to the installers is changed."""

from __future__ import annotations

import html
import json
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import gog
from ..config import get_config
from .common import ResultBanner, Worker, human, restore_geometry, save_geometry, task_finished

COLORS = {gog.DAMAGED: "#d1452f", gog.MODIFIED: "#c2185b", gog.INCOMPLETE: "#e07b1f", gog.NOT_GOG: "#e07b1f",
          gog.OUTDATED: "#2f7fd1", gog.MISSING_EXTRAS: "#d49a1b", gog.UNKNOWN: "#7f8790", gog.OK: "#2e9d53"}
GREY = "#7f8790"
COLS = ["Game / file", "Status", "Version", "Signature", "Checksums", "Notes"]
C_NAME, C_STATE, C_VER, C_SIG, C_SUM, C_NOTE = range(len(COLS))
ROLE_FOLDER = Qt.ItemDataRole.UserRole + 1


class _Worker(Worker):
    game = Signal(object)


class _Item(QTreeWidgetItem):
    """Sorts the Status column worst first, not alphabetically."""

    def __lt__(self, other):
        c = self.treeWidget().sortColumn() if self.treeWidget() else 0
        if c == C_STATE:
            a, b = self.data(C_STATE, Qt.ItemDataRole.UserRole), other.data(C_STATE, Qt.ItemDataRole.UserRole)
            if a is not None and b is not None and a != b:
                return a < b
            return self.text(C_NAME).lower() < other.text(C_NAME).lower()
        return self.text(c).lower() < other.text(c).lower()


def _ver(r: gog.InstallerReport) -> str:
    return {"current": "Current", "outdated": f"Newer on GOG: {r.gog_version}",
            "newer_installer": "Newer installer on GOG", "different": f"Differs from GOG's ({r.gog_version})",
            "unknown": "Not known"}.get(r.version, "")


def _sig(r: gog.InstallerReport) -> str:
    return {"valid": "GOG" + (f" ({r.signed_on})" if r.signed_on else ""), "invalid": "INVALID", "unsigned": "Not signed",
            gog.PRESIGNING: "None (older GOG)", "unknown": "Not checked"}.get(r.signature, "")


def _sum(r: gog.InstallerReport) -> str:
    return {"intact": "Intact", "damaged": "DAMAGED", "untested": "Couldn't test"}.get(r.checksums, "Not tested")


class GogDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GOG Installers")
        self.resize(1250, 760)
        self.cfg = get_config()
        self.worker: _Worker | None = None
        self.games: dict[str, gog.GameReport] = {}            # folder -> report
        self.results = gog.Results()
        intro = QLabel("Checks GOG offline installers (setup_*.exe and its .bin parts): whether each is GOG's current "
                       "version (from gogdb.org, which records every GOG download), whether a part is missing, which "
                       "extras GOG offers that aren't in the folder, and that GOG's digital signature is valid. "
                       "<b>Test Checksums</b> also reads every installer through. Nothing is changed or downloaded "
                       "but gogdb.org's records.")
        intro.setWordWrap(True)
        self.folder = QLineEdit(self.cfg["window_state"].get("gog_folder", ""))
        self.folder.setPlaceholderText("A game's folder, or a folder of game folders")
        b_browse = QPushButton(QIcon.fromTheme("folder-open"), "Browse…")
        b_browse.clicked.connect(self._browse)
        self.b_check = QPushButton(QIcon.fromTheme("media-playback-start"), "Check")
        self.b_check.setToolTip("Versions, parts, extras and signatures: a few seconds per game (more the first time, "
                                "while gogdb.org's records are fetched)")
        self.b_check.clicked.connect(lambda: self.run(False))
        self.b_sums = QPushButton(QIcon.fromTheme("security-high"), "Test Checksums…")
        self.b_sums.setToolTip("Reads installers through and compares the data with the checksums inside: the selected "
                               "games', or every game's. Installers already tested and unchanged since are skipped "
                               "(right-click → Test Checksums Again to redo them). Results are remembered until a file "
                               "changes.")
        self.b_sums.clicked.connect(lambda: self.test_checksums())
        self.b_stop = QPushButton(QIcon.fromTheme("media-playback-stop"), "Stop")
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(lambda: self.worker and self.worker.cancel.set())
        self.refresh = QCheckBox("Ask gogdb.org again")
        self.refresh.setToolTip("gogdb.org's records are kept for a day; tick to fetch them again now")
        top = QHBoxLayout()
        top.addWidget(QLabel("Folder:"))
        top.addWidget(self.folder, 1)
        top.addWidget(b_browse)
        top.addWidget(self.b_check)
        top.addWidget(self.b_sums)
        top.addWidget(self.b_stop)
        top.addWidget(self.refresh)

        self.banner = ResultBanner()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(COLS)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(C_STATE, Qt.SortOrder.AscendingOrder)
        for c, w in ((C_NAME, 420), (C_STATE, 120), (C_VER, 170), (C_SIG, 130), (C_SUM, 110)):
            self.tree.setColumnWidth(c, w)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tree.header().setStretchLastSection(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.currentItemChanged.connect(self._show)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(True)
        self.detail.setPlaceholderText("Select a game to see everything about it.")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)

        self.status = QLabel("Choose a folder and press Check.")
        self.bar = QProgressBar()
        self.bar.setMaximumWidth(260)
        self.bar.setVisible(False)
        b_export = QPushButton(QIcon.fromTheme("document-export"), "Export Report…")
        b_export.clicked.connect(self.export)
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.bar)
        bottom.addWidget(b_export)
        bottom.addWidget(b_close)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addLayout(top)
        lay.addWidget(self.banner)
        lay.addWidget(split, 1)
        lay.addLayout(bottom)
        if not gog.innoextract():
            self.status.setText("innoextract isn't installed: only signatures and parts can be checked (install "
                                "innoextract, or set it in Settings → Tools).")
        restore_geometry(self, "gog")

    # ------------------------------------------------------------------ running
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "GOG installers folder", self.folder.text() or str(Path.home()))
        if d:
            self.folder.setText(d)

    def _root(self) -> Path | None:
        root = Path(self.folder.text().strip()).expanduser()
        if not self.folder.text().strip() or not root.is_dir():
            QMessageBox.information(self, "GOG installers", "Choose a folder first: a game's folder, or one that holds "
                                                            "game folders.")
            return None
        self.cfg["window_state"]["gog_folder"] = str(root)
        self.cfg.save()
        return root

    def _busy(self) -> bool:
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "GOG installers", "Wait for the current check to finish, or press Stop.")
            return True
        return False

    def run(self, checksums: bool, folders: list[Path] | None = None):
        if self._busy():
            return
        root = self._root() if folders is None else None
        if folders is None and root is None:
            return
        refresh = self.refresh.isChecked()
        results = self.results
        started = time.monotonic()
        if folders is None:
            self.tree.clear()
            self.games.clear()
        self.banner.clear()

        def job(w: _Worker):
            todo = folders if folders is not None else gog.game_folders(root, results=results, refresh=refresh)
            out = []
            for i, d in enumerate(todo):
                if w.cancel.is_set():
                    break
                w.progress.emit(i, len(todo), d.name, 0.0)
                try:
                    g = gog.check_game(d, results, checksums, refresh,
                                       lambda f, what, i=i, d=d: w.progress.emit(i, len(todo), f"{d.name}: {what}", f),
                                       w.cancel)
                except Exception as exc:  # noqa: BLE001 - one game must not stop the rest
                    if exc.__class__.__name__ == "Cancelled":
                        break
                    g = gog.GameReport(str(d), d.name, notes=[f"couldn't be checked: {exc}"])
                results.save()
                out.append(g)
                w.game.emit(g)
            results.save()
            return out

        def done(out):
            self._running(False)
            stopped = self.worker.cancel.is_set()
            games = list(self.games.values())
            counts = {s: sum(g.state == s for g in games) for s in gog.STATE_ORDER}
            summary = (f"{len(games)} game(s): " + ", ".join(f"{n} {s}" for s, n in counts.items() if n)
                       if games else "No GOG installers found in this folder")
            self.status.setText(summary + (" - stopped" if stopped else ""))
            problems = len(games) - counts[gog.OK]
            task_finished(self, "GOG installers", ("Stopped. " if stopped else "") + summary + ".", started,
                          details="Select a game to see what's missing or wrong." if problems else "",
                          banner=self.banner, state="stop" if stopped else "warn" if problems else "ok")

        self.worker = _Worker(job, parent=self)
        self.worker.game.connect(self._add)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(done)
        self.worker.failed.connect(lambda e: (self._running(False), QMessageBox.critical(self, "GOG installers", e)))
        self._running(True)
        self.worker.start()

    def test_checksums(self, again: bool = False):
        """Read installers through and compare them with their checksums. By default only installers without a
        result yet (new, changed, or never tested) are read; ``again`` forgets the remembered results first."""
        if self._busy():
            return
        title = "Test checksums again" if again else "Test checksums"
        chosen = [Path(f) for f in self._selected_folders()] or [Path(g.folder) for g in self.games.values()]
        if not chosen:
            if again:
                return
            root = self._root()             # nothing listed yet: check the folder, testing what wasn't tested
            if root is None:
                return
            box = QMessageBox(QMessageBox.Icon.Question, title,
                              f"Check every game in {root} and read through each installer that wasn't tested "
                              f"yet?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, self)
            box.setInformativeText("Installers already tested, and unchanged since, are skipped. Over a network "
                                   "this takes about 10 seconds per GB. Nothing is extracted or written.")
            if box.exec() == QMessageBox.StandardButton.Yes:
                self.run(True)
            return

        def todo(i) -> bool:
            return again or i.checksums not in ("intact", "damaged")
        reports = [self.games[str(f)] for f in chosen if str(f) in self.games]
        unknown = [f for f in chosen if str(f) not in self.games]
        n = sum(todo(i) for g in reports for i in g.installers)
        nz = sum(todo(z) for g in reports for z in g.zips)
        if not n and not nz and not unknown:
            QMessageBox.information(self, title, "Every installer and extra here was already tested, and none has changed "
                                                 "since. To read them through anyway, select the games, right-click "
                                                 "and choose Test Checksums Again.")
            return
        chosen = [f for f in chosen if str(f) not in self.games or any(
            todo(i) for i in [*self.games[str(f)].installers, *self.games[str(f)].zips])]
        size = sum(i.size for g in reports for i in [*g.installers, *g.zips] if todo(i))
        skipped = sum(len(g.installers) + len(g.zips) for g in reports) - n - nz
        box = QMessageBox(QMessageBox.Icon.Question, title,
                          f"Read {n} installer(s) and {nz} extra(s) of {len(chosen)} game(s) completely ({human(size)})?"
                          if not unknown else f"Read the untested installers and extras of {len(chosen)} game(s) completely?",
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, self)
        box.setInformativeText(("Those already tested are read again too. " if again else
                                f"{skipped} already tested and unchanged are skipped. " if skipped else "") +
                               "Each file inside an installer or a zip of extras is compared with the checksum it carries. "
                               "Over a network this takes about 10 seconds per GB. Nothing is extracted or written.")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        if again:
            for f in chosen:                # forget what was remembered
                g = self.games.get(str(f))
                for r in g.installers if g else []:
                    r.checksums = ""
                for z in g.zips if g else []:
                    z.checksums = ""
                    self.results.put_zip(Path(z.path), {})
                for inst in gog.find_installers(f, self.results)[0]:
                    d = self.results.get(inst)
                    if d.pop("checksums", None) is not None:
                        self.results.data[str(inst.exe)] = self.results.by_stamp[inst.stamp] = d
        self.run(True, chosen)

    def _running(self, on: bool):
        self.b_check.setEnabled(not on)
        self.b_sums.setEnabled(not on)
        self.b_stop.setEnabled(on)
        self.bar.setVisible(on)
        if on:
            self.status.setText("Checking…")

    def _progress(self, i: int, n: int, what: str, frac: float):
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * (i + frac) / max(n, 1)))
        self.bar.setFormat(f"{i + 1} of {n}")
        self.status.setText(what)

    # ------------------------------------------------------------------ the list
    def _add(self, g: gog.GameReport):
        self.games[g.folder] = g
        sorting = self.tree.isSortingEnabled()
        self.tree.setSortingEnabled(False)
        for k in range(self.tree.topLevelItemCount()):
            if self.tree.topLevelItem(k).data(0, ROLE_FOLDER) == g.folder:
                self.tree.takeTopLevelItem(k)
                break
        top = _Item()
        ins = g.installers
        vers = {i.version for i in ins}
        sums = [i.checksums for i in ins]
        sigs = {i.signature for i in ins}
        top.setText(C_NAME, g.title)
        top.setText(C_STATE, g.state)
        top.setText(C_VER, "Newer on GOG" if "outdated" in vers else "Newer installer on GOG" if "newer_installer" in vers
                    else "Differs from GOG's" if "different" in vers else "Current" if vers == {"current"} else
                    "Not known" if ins else "")
        top.setText(C_SIG, "GOG" if sigs == {"valid"} else "INVALID" if "invalid" in sigs else
                    "Not signed" if "unsigned" in sigs else
                    "None (older GOG)" if gog.PRESIGNING in sigs and sigs <= {"valid", gog.PRESIGNING} else
                    "Not checked" if ins else "")
        top.setToolTip(C_SIG, next((i.signature_text for i in ins if i.signature != "valid"), ""))
        n_ok = sum(s == "intact" for s in sums)
        top.setText(C_SUM, "DAMAGED" if "damaged" in sums or any(z.checksums == "damaged" for z in g.zips) else "Intact" if ins and n_ok == len(sums) else
                    f"{n_ok} of {len(sums)} intact" if n_ok else "Not tested")
        notes = []
        if bad := sum(z.checksums == "damaged" for z in g.zips):
            notes.append(f"{bad} extra(s) damaged")
        if g.extras_missing:
            notes.append(f"{len(g.extras_missing)} extra(s) missing")
        if g.dlc_missing or g.extras_optional:
            notes.append(f"{len(g.dlc_missing) + len({x['dlc'] for x in g.extras_optional})} DLC not here (if you own them)")
        notes += [p for i in ins for p in i.problems][:1] + g.notes[:1]
        top.setText(C_NOTE, " · ".join(notes))
        top.setToolTip(C_STATE, gog.STATE_HELP.get(g.state, ""))
        top.setData(0, ROLE_FOLDER, g.folder)
        top.setData(C_STATE, Qt.ItemDataRole.UserRole, gog.STATE_ORDER.index(g.state))
        f = QFont()
        f.setBold(True)
        top.setFont(C_STATE, f)
        top.setForeground(C_STATE, QColor(COLORS[g.state]))
        for r in ins:
            c = QTreeWidgetItem(top, [r.file, "", _ver(r), _sig(r), _sum(r), "; ".join(r.problems) or
                                      (r.checksums_text if r.checksums == "damaged" else r.version_text)])
            c.setToolTip(C_NAME, r.path)
            c.setToolTip(C_SIG, r.signature_text)
            c.setToolTip(C_SUM, r.checksums_text)
            c.setToolTip(C_VER, r.version_text)
            for col, bad in ((C_VER, r.version in ("outdated", "newer_installer", "different")),
                             (C_SIG, r.signature in ("invalid", "unsigned")), (C_SUM, r.checksums == "damaged")):
                if bad:
                    c.setForeground(col, QColor(COLORS[gog.DAMAGED]))
        zips = {z.file: z for z in g.zips}
        sizes = {x["file"]: x["gog_size"] for x in g.extras_different}
        shown = {fn for fn, _ in g.extras_found} | set(g.other_files)
        for fn, what in [*((fn, f"Extra: GOG's {name}") for fn, name in g.extras_found),
                         *((fn, "not in gogdb.org's list of extras") for fn in g.other_files),
                         *((z.file, "") for z in g.zips if z.checksums == "damaged" and z.file not in shown)]:
            z = zips.get(fn)
            c = QTreeWidgetItem(top, [fn, "", "", "", _sum(z) if z else "", what])
            if fn in sizes:
                c.setToolTip(C_NOTE, gog.about_size(sizes[fn]))
            if z and z.checksums == "damaged":
                c.setText(C_NOTE, z.checksums_text)
                c.setForeground(C_SUM, QColor(COLORS[gog.DAMAGED]))
            elif fn in g.other_files:
                c.setForeground(C_NAME, QColor(GREY))
        for d in g.dlc_by_extras:
            QTreeWidgetItem(top, [f"DLC: {d['title']}", "", "", "", "",
                                  f"all its extras are here; only GOG's {gog._mib(d['size'])} installer for it isn't, "
                                  f"too small to hold them"])
        for x in g.extras_missing:
            c = QTreeWidgetItem(top, [f"Missing extra: {x['name']}", "", "", "", "",
                                      f"{gog._mib(x['size'])}" + (f" · from {x['dlc']}" if x["dlc"] else "")])
            c.setForeground(C_NAME, QColor(COLORS[gog.MISSING_EXTRAS]))
        for d in g.dlc_missing:
            c = QTreeWidgetItem(top, [f"DLC not here: {d['title']}", "", "", "", "",
                                      "its installer; you have extras of it" if d["owned_extras"] else
                                      "only if you own it"])
            c.setForeground(C_NAME, QColor(GREY))
        for x in g.extras_optional:
            c = QTreeWidgetItem(top, [f"DLC extra: {x['name']}", "", "", "", "",
                                      f"{gog._mib(x['size'])} · if you own {x['dlc']}"])
            c.setForeground(C_NAME, QColor(GREY))
        if g.dlc_unlisted:
            c = QTreeWidgetItem(top, [f"DLC gogdb.org has no page for: {len(g.dlc_unlisted)}", "", "", "", "",
                                      gog.unlisted(g)])
            c.setForeground(C_NAME, QColor(GREY))
        self.tree.addTopLevelItem(top)
        self.tree.setSortingEnabled(sorting)
        cur = self.tree.currentItem()
        if cur is not None and self._folder_of(cur) == g.folder:
            self._show(cur, None)

    @staticmethod
    def _folder_of(it: QTreeWidgetItem | None) -> str | None:
        while it is not None and it.parent() is not None:
            it = it.parent()
        return it.data(0, ROLE_FOLDER) if it is not None else None

    def _selected_folders(self) -> list[str]:
        out = []
        for it in self.tree.selectedItems():
            f = self._folder_of(it)
            if f and f not in out:
                out.append(f)
        return out

    def _show(self, cur, _prev):
        g = self.games.get(self._folder_of(cur) or "")
        if g is None:
            self.detail.clear()
            return
        lines = gog.describe(g)
        body = "<br>".join(html.escape(ln).replace("  ", "&nbsp;&nbsp;") for ln in lines)
        link = f"<p><a href='{g.gogdb}'>{html.escape(g.title)} on gogdb.org</a></p>" if g.gogdb else ""
        self.detail.setHtml(f"<div style='font-family:monospace'>{body}</div>{link}")

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        folder = self._folder_of(it)
        if not folder:
            return
        g = self.games.get(folder)
        m = QMenu(self.tree)
        m.addAction(QIcon.fromTheme("folder-open"), "Open Folder",
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        if g and g.gogdb:
            m.addAction(QIcon.fromTheme("internet-web-browser"), "Open on gogdb.org",
                        lambda: QDesktopServices.openUrl(QUrl(g.gogdb)))
        m.addSeparator()
        a = m.addAction("Check Again", lambda: self.run(False, [Path(f) for f in self._selected_folders()]))
        a.setEnabled(not (self.worker and self.worker.isRunning()))
        busy = bool(self.worker and self.worker.isRunning())
        a = m.addAction(QIcon.fromTheme("security-high"), "Test Checksums…", self.test_checksums)
        a.setToolTip("Only installers not tested yet (or changed since)")
        a.setEnabled(not busy)
        a = m.addAction("Test Checksums Again…", lambda: self.test_checksums(again=True))
        a.setToolTip("Read every selected installer through again, even those already tested")
        a.setEnabled(not busy)
        m.setToolTipsVisible(True)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ export
    def export(self):
        if not self.games:
            QMessageBox.information(self, "Export", "Nothing to export yet: press Check first.")
            return
        path, flt = QFileDialog.getSaveFileName(self, "Export GOG report", str(Path.home() / "gog-installers.txt"),
                                                "Text report (*.txt);;JSON (*.json)")
        if not path:
            return
        games = list(self.games.values())
        p = Path(path)
        if p.suffix.lower() == ".json" or "json" in flt:
            p = p.with_suffix(".json")
            p.write_text(json.dumps([g.as_dict() for g in games], indent=1), encoding="utf-8")
        else:
            p.write_text(gog.text_report(games), encoding="utf-8")
        self.status.setText(f"Saved {p}")

    def closeEvent(self, ev):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set()
            self.worker.wait(5000)
        save_geometry(self, "gog")
        super().closeEvent(ev)
