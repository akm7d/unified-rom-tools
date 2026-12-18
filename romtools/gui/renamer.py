"""ROM Renamer - preview-first renaming from DAT matches, console package data and cleanup rules, with undo."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QSizePolicy)

from .. import __version__
from .. import renamer as rn
from .. import scanner as sc
from ..cache import HashCache
from ..config import get_config
from ..datmanager import IndexCache
from .common import LibraryLine, SystemList, build_top_bar, menu_button, startup_update_check, task_finished, ResultBanner, Worker, is_dark, make_app, restore_geometry, save_geometry

C_ON, C_SYS, C_ACT, C_OLD, C_NEW, C_WHY, C_PROBLEM = range(7)
SAME_NAME = "(same name)"
MOVE_COLOR = "#2f7fd1"


def op_action(op) -> tuple[str, bool]:
    """(what the change does, in words; whether it moves the file to another folder)."""
    if op.kind == rn.RMDIR:
        return "Remove empty folder", False
    if op.kind == rn.M3U_EDIT and op.move and op.dst.parent != op.src.parent:
        return f"Update playlist + move into {op.dst.parent.name}/", True
    if op.kind == rn.M3U_EDIT:
        return ("Update playlist" + (" + rename" if op.dst != op.src else "")), False
    if op.kind == rn.M3U_NEW:
        return "Create playlist" + (f" in {op.dst.parent.name}/" if op.move else ""), op.move
    if op.kind == rn.CUE_EDIT and op.move and op.dst.parent != op.src.parent:
        return f"Update cue sheet + move into {op.dst.parent.name}/", True
    if op.kind == rn.CUE_EDIT:
        return ("Update cue sheet" + (" + rename" if op.dst != op.src else "")), False
    if op.reason.startswith("Edition: ") and op.dst.parent == op.src.parent:
        return "Correct the edition?", False
    if op.reason.startswith("Game folder") and op.dst.parent == op.src.parent:
        return "Rename game folder", False
    if not op.move or op.dst.parent == op.src.parent:
        return "Rename", False
    home = op.dst.parent
    # a game's folder inside another one ("psx/Final Fantasy VII"): show both
    name = home.name if home.parent in (op.src.parent, op.src.parent.parent) else f"{home.parent.name}/{home.name}"
    where = name + "/" + ("" if op.dst.parent.exists() else " (new folder)")
    return (f"Move into {where}" if op.dst.name == op.src.name else f"Rename + move into {where}"), True


class HistoryDialog(QDialog):
    def __init__(self, parent, cache):
        super().__init__(parent)
        self.setWindowTitle("Rename History")
        self.resize(760, 460)
        self.cache = cache
        self.list = QListWidget()
        self.view = QTableWidget(0, 2)
        self.view.setHorizontalHeaderLabels(["Old name", "New name"])
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.view.verticalHeader().hide()
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.currentRowChanged.connect(self._show)
        self.undo_btn = QPushButton(QIcon.fromTheme("edit-undo"), "Undo This Batch")
        self.undo_btn.clicked.connect(self._undo)
        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(self.view)
        split.setSizes([240, 520])
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.addButton(self.undo_btn, QDialogButtonBox.ButtonRole.ActionRole)
        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addWidget(bb)
        self._load()

    def _load(self):
        self.journals = rn.list_journals()
        self.list.clear()
        for p, d in self.journals:
            n = sum(1 for e in d["entries"] if e.get("done"))
            label = f"{d.get('created', p.stem)}  —  {n} change(s)" + ("  [undone]" if d.get("undone") else "")
            QListWidgetItem(label, self.list)
        if self.journals:
            self.list.setCurrentRow(0)
        self.undo_btn.setEnabled(bool(self.journals))

    def _show(self, row):
        self.view.setRowCount(0)
        if row < 0 or row >= len(self.journals):
            return
        _p, d = self.journals[row]
        rows = [e for e in d["entries"]]
        self.view.setRowCount(len(rows))
        for i, e in enumerate(rows):
            old = QTableWidgetItem(Path(e["src"]).name)
            new = QTableWidgetItem(Path(e["dst"]).name + ("  (playlist edited)" if e["kind"] == rn.M3U_EDIT else
                                                               "  (cue sheet edited)" if e["kind"] == rn.CUE_EDIT else
                                                               "  (playlist created)" if e["kind"] == rn.M3U_NEW else
                                                               "  (empty folder removed)" if e["kind"] == rn.RMDIR else ""))
            if not e.get("done"):
                for it in (old, new):
                    it.setForeground(QColor("#888"))
            self.view.setItem(i, 0, old)
            self.view.setItem(i, 1, new)
        self.undo_btn.setEnabled(any(e.get("done") for e in rows))

    def _undo(self):
        row = self.list.currentRow()
        if row < 0:
            return
        p, d = self.journals[row]
        n = sum(1 for e in d["entries"] if e.get("done"))
        if QMessageBox.question(self, "Undo", f"Revert {n} change(s) from {d.get('created')}?") != \
                QMessageBox.StandardButton.Yes:
            return
        errs = rn.undo(p, self.cache)
        if errs:
            QMessageBox.warning(self, "Undo finished with problems", "\n".join(errs[:30]))
        else:
            QMessageBox.information(self, "Undo", "All changes reverted.")
        self._load()


class RenamerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ROM Renamer")
        self.resize(1400, 820)
        self.cfg = get_config()
        self.cache = HashCache()
        self.indexes = IndexCache()
        self.ops: list[rn.Op] = []
        self.base_ops: list[rn.Op] = []
        self.worker: Worker | None = None
        self.tree: rn.FolderTree | None = None      # for finding folders that end up empty
        self.preview_of = ""            # what was picked with Check file/folder ("" = the library)
        self._filling = False

        self.act_preview = QAction(QIcon.fromTheme("document-preview"), "Scan Library for Renames", self)
        self.act_preview.setShortcut(QKeySequence("F5"))
        self.act_preview.setToolTip("Scan Library for Renames (F5): shows every rename the ticked sections would make. Nothing changes "
                                    "until you press Rename Now.")
        self.act_preview.triggered.connect(self.build_preview)
        self.act_stop = QAction(QIcon.fromTheme("media-playback-stop"), "Stop", self)
        self.act_stop.setEnabled(False)
        self.act_stop.triggered.connect(lambda: self.worker and self.worker.cancel.set())
        self.act_apply = QAction(QIcon.fromTheme("dialog-ok-apply"), "Rename Now…", self)
        self.act_apply.setEnabled(False)
        self.act_apply.setToolTip("Carry out the ticked renames (you can undo them later)")
        self.act_apply.triggered.connect(self.apply)
        act_hist = QAction(QIcon.fromTheme("document-open-recent"), "Rename History…", self)
        act_hist.setToolTip("Every rename batch you applied; undo any of them")
        act_hist.triggered.connect(lambda: HistoryDialog(self, self.cache).exec())
        a_files = QAction(QIcon.fromTheme("document-open"), "ROM / Archive File(s)…", self)
        a_files.setShortcut(QKeySequence("Ctrl+O"))
        a_files.triggered.connect(self.check_files)
        a_folder = QAction(QIcon.fromTheme("folder-open"), "Folder…", self)
        a_folder.setShortcut(QKeySequence("Ctrl+Shift+O"))
        a_folder.triggered.connect(self.check_folder)
        self.check_btn = menu_button(self, "Rename Specific Files…", "document-open",
                                     "Preview the ticked sections for any ROM, archive or folder right away - no "
                                     "library or system needed.\nYou can also drag files or folders onto this window. "
                                     "Nothing is changed before you press Rename Now.", [a_files, a_folder])
        self.setAcceptDrops(True)
        build_top_bar(self, "renamer", [self.act_preview, self.check_btn, self.act_stop, self.act_apply, act_hist])

        # ---- left
        self.picker = LibraryLine(self)
        self.picker.changed.connect(self._library_changed)
        self.systems = SystemList()
        a, n = QPushButton("All"), QPushButton("None")
        a.clicked.connect(lambda: self.systems.set_all(True))
        n.clicked.connect(lambda: self.systems.set_all(False))
        row = QHBoxLayout()
        row.addWidget(QLabel("<b>Systems</b>"))
        row.addStretch(1)
        row.addWidget(a)
        row.addWidget(n)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("<b>Library</b>"))
        ll.addWidget(self.picker)
        ll.addLayout(row)
        ll.addWidget(self.systems, 1)

        # ---- what to rename: one panel, a section per kind of renaming (each switched on/off by its title)
        st = self.cfg["window_state"].get("renamer_sections", {})

        sec_dat = QGroupBox("Official names from DATs (No-Intro / Redump)")
        sec_dat.setCheckable(True)
        sec_dat.setChecked(st.get("dat", True))
        sec_dat.setToolTip("ROMs are identified by hash, so the new name is always the official one. Hashes are shared "
                           "with ROM Verifier, so anything it has checked is instant.")
        dl = QVBoxLayout(sec_dat)
        self.use_dat_ext = QCheckBox("Change the extension to the one the DAT uses (e.g. .smc → .sfc)")
        self.use_dat_ext.setToolTip("Off: only the name changes and your extension stays (Super Mario World (USA).smc).\n"
                                    "On: the extension becomes the DAT's too (Super Mario World (USA).sfc).\n"
                                    "Never applies to CHDs, archives, .cue sets, or ROMs matched without their "
                                    "copier header.")
        self.use_dat_ext.setChecked(self.cfg["rename_use_dat_ext"])
        self.skip_uncached = QCheckBox("Skip CHDs ROM Verifier hasn't checked yet (checking unpacks each disc)")
        self.skip_uncached.setChecked(st.get("skip_uncached", True))
        self.skip_uncached.setToolTip("Off: CHDs ROM Verifier hasn't checked are unpacked here to find their names, in "
                                      "RAM or on the SSD as set in Settings → Performance.")
        for w in (self.use_dat_ext, self.skip_uncached):
            dl.addWidget(w)
        dl.addStretch(1)

        sec_pkg = QGroupBox("Console packages (PS4 / Switch / Wii U)")
        sec_pkg.setCheckable(True)
        sec_pkg.setChecked(st.get("pkg", True))
        sec_pkg.setToolTip("PS4 PKG and Switch NSP / NSZ / XCI / XCZ named from their own data: “Title [CUSA00000] "
                           "(Update v1.09)”, “Title [0100…][v0]”. Titles you already use for a game are kept. Switch "
                           "packages need your prod.keys (ROM Verifier → Settings).")
        pl = QVBoxLayout(sec_pkg)
        self.p_rename = QCheckBox("Name them from the package data")
        self.p_rename.setChecked(st.get("p_rename", True))
        self.p_org = QCheckBox("One folder per game (base game, updates, DLC)")
        self.p_org.setToolTip("Uses the game's existing folder if it has one")
        self.p_org.setChecked(st.get("p_org", False))
        self.p_multi = QCheckBox("…only for games with more than one file")
        self.p_multi.setChecked(st.get("p_multi", True))
        self.p_org.toggled.connect(self.p_multi.setEnabled)
        self.p_multi.setEnabled(self.p_org.isChecked())
        mi = QHBoxLayout()
        mi.setContentsMargins(22, 0, 0, 0)
        mi.addWidget(self.p_multi)
        for w in (self.p_rename, self.p_org):
            pl.addWidget(w)
        pl.addLayout(mi)
        pl.addStretch(1)

        sec_sort = QGroupBox("Sort into system folders")
        sec_sort.setCheckable(True)
        sec_sort.setChecked(st.get("sort", False))
        sec_sort.setToolTip("Moves ROMs that lie loose, or in another system's folder, into their own system's folder "
                            "(snes, psx …). The system comes from the ROM's data, never from its name or where it is. "
                            "Uses the folder you already have for a system, or makes one. Nothing moves before you "
                            "press Rename Now, and Rename History can put everything back.")
        sl = QVBoxLayout(sec_sort)
        self.s_header = QCheckBox("Also ROMs no DAT knows (by their own header)")
        self.s_header.setToolTip("Hacks, translations, homebrew, and systems without a DAT: the ROM's own header says "
                                 "which console it is for. Off: only ROMs whose data matches a DAT (or packages).")
        self.s_header.setChecked(st.get("s_header", True))
        self.s_ext = QCheckBox("Fix extensions the system doesn't use (rom.bin → rom.gba)")
        self.s_ext.setChecked(st.get("s_ext", True))
        self.s_empty = QCheckBox("Remove folders that are empty (or will be)")
        self.s_empty.setToolTip("Only folders with nothing at all in them: one picture or hidden file keeps a folder. "
                                "Folders of systems directly in the library stay, even when empty. Undo makes them "
                                "again.")
        self.s_empty.setChecked(st.get("s_empty", False))
        for w in (self.s_header, self.s_ext, self.s_empty):
            sl.addWidget(w)
        note = QLabel("<small>Tick <i>Other folders &amp; loose files</i> on the left to include loose ROMs. Discs move "
                      "with their tracks, playlists and saves; folders that hold one game stay together.</small>")
        note.setWordWrap(True)
        sl.addWidget(note)
        sl.addStretch(1)

        sec_fold = QGroupBox("Game folders (games of several files)")
        sec_fold.setCheckable(True)
        sec_fold.setChecked(st.get("folders", False))
        sec_fold.setToolTip("Puts each game made of several files into a folder of its own, named after the game. "
                            "Works together with the other sections (official names, sorting). Games of one file, and "
                            "games that already have a folder of their own, stay as they are.")
        fl = QGridLayout(sec_fold)
        self.f_tracks = QCheckBox("Discs with track files (.cue + .bin, .gdi, .ccd + .img + .sub, .mds + .mdf)")
        self.f_tracks.setChecked(st.get("f_tracks", True))
        self.f_discs = QCheckBox("Multi-disc games (Disc 1, Disc 2 …) in one folder")
        self.f_discs.setChecked(st.get("f_discs", True))
        self.f_m3u = QCheckBox("An .m3u playlist for multi-disc games")
        self.f_m3u.setToolTip("Lists the discs in order, so emulators (RetroArch and others) can change discs and "
                              "frontends show the game once. An .m3u you already have is moved along and updated "
                              "instead. Without “in one folder” it goes next to the discs.")
        self.f_m3u.setChecked(st.get("f_m3u", True))
        self.f_esde = QCheckBox("Name folders like the file inside (“Game.m3u/”, “Game.cue/”) for ES-DE")
        self.f_esde.setToolTip("ES-DE shows such a folder as one game and starts the file of the same name in it. "
                               "Other frontends just see a folder.")
        self.f_esde.setChecked(st.get("f_esde", False))
        fl.addWidget(self.f_tracks, 0, 0)
        fl.addWidget(self.f_discs, 1, 0)
        fl.addWidget(self.f_m3u, 0, 1)
        fl.addWidget(self.f_esde, 1, 1)
        fnote = QLabel("<small>Saves and .sbi files go with their disc. Rename History can put everything back.</small>")
        fnote.setWordWrap(True)
        fl.addWidget(fnote, 2, 0, 1, 2)

        sec_rules = QGroupBox("Cleanup rules (any file)")
        sec_rules.setCheckable(True)
        sec_rules.setChecked(st.get("rules", False))
        sec_rules.setToolTip("Tidy names that no DAT or package can name: duplicate markers, underscores, characters "
                             "that break Samba / Windows, and your own find & replace")
        rg = QVBoxLayout(sec_rules)
        self.r_dup = QCheckBox("Remove duplicate markers: “Game (1)” → “Game”")
        self.r_dup.setChecked(True)
        self.r_us = QCheckBox("Underscores → spaces")
        self.r_dots = QCheckBox("Dots between words → spaces")
        self.r_the = QCheckBox("Leading “The” → “…, The”")
        self.r_safe = QCheckBox("Remove characters that break Samba / Windows ( : ? * \" < > | \\ )")
        self.r_safe.setChecked(True)
        self.r_space = QCheckBox("Collapse repeated spaces")
        self.r_space.setChecked(True)
        self.r_ext = QCheckBox("Lower-case extensions (.ISO → .iso)")
        self.r_dirs = QCheckBox("Also rename folders")
        self._rule_boxes = {"dup": self.r_dup, "us": self.r_us, "dots": self.r_dots, "the": self.r_the,
                            "safe": self.r_safe, "space": self.r_space, "ext": self.r_ext, "dirs": self.r_dirs}
        for k, box in self._rule_boxes.items():          # remembered like the other choices
            if k in st.get("rule_boxes", {}):
                box.setChecked(st["rule_boxes"][k])
        grid = QHBoxLayout()
        c1, c2 = QVBoxLayout(), QVBoxLayout()
        for i, w in enumerate((self.r_dup, self.r_us, self.r_dots, self.r_the, self.r_safe, self.r_space, self.r_ext,
                               self.r_dirs)):
            (c1 if i < 4 else c2).addWidget(w)
        grid.addLayout(c1)
        grid.addLayout(c2)
        rg.addLayout(grid)
        self.r_find = QLineEdit()
        self.r_find.setPlaceholderText("find")
        self.r_repl = QLineEdit()
        self.r_repl.setPlaceholderText("replace with")
        self.r_regex = QCheckBox("Regex")
        self.r_regex.setToolTip("Regular expression (Python syntax, \\1 for groups)")
        fr = QHBoxLayout()
        fr.addWidget(QLabel("Find & replace:"))
        fr.addWidget(self.r_find, 1)
        fr.addWidget(self.r_repl, 1)
        fr.addWidget(self.r_regex)
        rg.addLayout(fr)

        sec_gog = QGroupBox("GOG games (offline installers, in a folder of their own: not part of the library scan)")
        sec_gog.setToolTip("Gives an archive of GOG installers one naming and folder scheme. What is the game, its DLC or "
                           "an extra comes from GOG's records (gogdb.org), as in ROM Verifier → Check GOG Installers. "
                           "GOG's own file names never change: versions are read from them.")
        self.g_folder = QLineEdit(self.cfg["window_state"].get("gog_folder", ""))
        self.g_folder.setPlaceholderText("The folder that holds your GOG game folders")
        g_browse = QPushButton(QIcon.fromTheme("folder-open"), "Browse…")
        g_browse.clicked.connect(self._browse_gog)
        self.g_preview = QPushButton(QIcon.fromTheme("document-preview"), "Preview GOG Games")
        self.g_preview.setToolTip("Shows every change in the list below. Nothing changes until you press Rename Now, and "
                                  "Rename History can put everything back. The first time takes a few seconds per game.")
        self.g_preview.clicked.connect(self.preview_gog)
        self.g_names = QCheckBox("Name folders “Title (Year) [GOG]”, with:")
        self.g_names.setToolTip("Game Title (2021) [v1.10] [GOG] {igdb-1234}. A folder that has such a name already keeps "
                                "its title, year and ID. The year is this edition's first release.")
        self.g_version = QCheckBox("[version]")
        self.g_version.setToolTip("From the installer's name, when it's one to read: no build strings")
        self.g_igdb = QCheckBox("{igdb-ID}")
        self.g_igdb.setToolTip("The game's number on igdb.com, as library managers use it. Looked up on Wikidata by the "
                               "game's GOG or Steam ID, no account needed; left out when it isn't certain.")
        self.g_sort = QCheckBox("Sort into DLC, Extras, Patches and Mods folders")
        self.g_sort.setToolTip("The game's installer stays in its folder; DLC installers go into DLC, manuals, soundtracks "
                               "and the like into Extras, GOG's patch files into Patches. Folders named Bonus, Goodies "
                               "… become Extras. Mods stay as they are. A game inside another one's folder gets its own.")
        for box, key in ((self.g_names, "g_names"), (self.g_version, "g_version"), (self.g_igdb, "g_igdb"),
                         (self.g_sort, "g_sort")):
            box.setChecked(st.get(key, True))
        for box in (self.g_version, self.g_igdb):
            self.g_names.toggled.connect(box.setEnabled)
            box.setEnabled(self.g_names.isChecked())
        g1, g2 = QHBoxLayout(), QHBoxLayout()
        g1.addWidget(self.g_folder, 1)
        g1.addWidget(g_browse)
        g1.addWidget(self.g_preview)
        for w in (self.g_names, self.g_version, self.g_igdb):
            g2.addWidget(w)
        g2.addSpacing(24)
        g2.addWidget(self.g_sort)
        g2.addStretch(1)
        gl = QVBoxLayout(sec_gog)
        gl.addLayout(g1)
        gl.addLayout(g2)

        self.sec_dat, self.sec_pkg, self.sec_sort, self.sec_rules = sec_dat, sec_pkg, sec_sort, sec_rules
        self.sec_fold = sec_fold
        for g in (sec_dat, sec_pkg, sec_sort, sec_rules, sec_fold):
            g.toggled.connect(lambda _on: self._sections_changed())
        self.sections = QWidget()
        secl = QGridLayout(self.sections)          # two by two: all four in a row would need a very wide window
        secl.setContentsMargins(0, 0, 0, 0)
        secl.addWidget(sec_dat, 0, 0)
        secl.addWidget(sec_pkg, 0, 1)
        secl.addWidget(sec_sort, 1, 0)
        secl.addWidget(sec_rules, 1, 1)
        secl.addWidget(sec_fold, 2, 0, 1, 2)
        secl.addWidget(sec_gog, 3, 0, 1, 2)
        secl.setColumnStretch(0, 1)
        secl.setColumnStretch(1, 1)
        self.order_note = QLabel("<small>One preview for all ticked sections. If two would rename the same file, the "
                                 "DAT name wins, then the package name, then the cleanup rules. Sorting and game folders "
                                 "only decide the folder.</small>")
        self.order_note.setWordWrap(True)

        # ---- preview table
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["", "System", "Action", "Current name", "New name (double-click to edit)",
                                              "Reason", "Problem"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(C_ON, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_SYS, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_ACT, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(C_ACT, 230)
        hh.setSectionResizeMode(C_OLD, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(C_NEW, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(C_WHY, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(C_PROBLEM, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(C_WHY, 200)
        self.table.setColumnWidth(C_PROBLEM, 120)
        self.table.itemChanged.connect(self._item_changed)

        sel_all, sel_none = QPushButton("Check All"), QPushButton("Check None")
        sel_all.clicked.connect(lambda: self._check_all(True))
        sel_none.clicked.connect(lambda: self._check_all(False))
        self.summary = QLabel("Press Scan Library for Renames to see what would change. Nothing is changed until you press Rename Now.")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        bottom = QHBoxLayout()
        bottom.addWidget(sel_all)
        bottom.addWidget(sel_none)
        bottom.addWidget(self.summary, 1)
        self.apply_btn = QPushButton(QIcon.fromTheme("dialog-ok-apply"), "Rename Now…")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply)
        bottom.addWidget(self.apply_btn)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.sections.setSizePolicy(self.sections.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        rl.addWidget(self.sections)
        rl.addWidget(self.order_note)
        self.banner = ResultBanner()            # how the last scan or rename ended
        rl.addWidget(self.banner)
        rl.addWidget(self.table, 1)
        rl.addLayout(bottom)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 1100])
        self.setCentralWidget(split)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(320)
        self.progress.setVisible(False)
        self.status = QLabel("Ready")
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.progress)
        restore_geometry(self, "renamer")
        self.systems.load(self.picker.path())

    # ------------------------------------------------------------------
    def _library_changed(self, path):
        self.cfg["library_root"] = path
        self.cfg.save()
        self.systems.load(Path(path).expanduser())

    def manage_dats(self):
        from .settings import DATS, open_settings
        open_settings(self, DATS)

    def settings_changed(self):
        """Settings were closed: take over the library folder and DATs."""
        self.picker.sync()
        self.systems.load(self.picker.path())

    def _save_sections(self):
        self.cfg["window_state"]["renamer_sections"] = {
            "dat": self.sec_dat.isChecked(), "pkg": self.sec_pkg.isChecked(), "rules": self.sec_rules.isChecked(),
            "sort": self.sec_sort.isChecked(), "s_header": self.s_header.isChecked(), "s_ext": self.s_ext.isChecked(),
            "s_empty": self.s_empty.isChecked(),
            "skip_uncached": self.skip_uncached.isChecked(), "p_rename": self.p_rename.isChecked(),
            "p_org": self.p_org.isChecked(), "p_multi": self.p_multi.isChecked(),
            "folders": self.sec_fold.isChecked(), "f_tracks": self.f_tracks.isChecked(),
            "f_discs": self.f_discs.isChecked(), "f_m3u": self.f_m3u.isChecked(), "f_esde": self.f_esde.isChecked(),
            "g_names": self.g_names.isChecked(), "g_version": self.g_version.isChecked(),
            "g_igdb": self.g_igdb.isChecked(), "g_sort": self.g_sort.isChecked(),
            "rule_boxes": {k: b.isChecked() for k, b in self._rule_boxes.items()}}
        self.cfg.save()

    def _sections_changed(self):
        on = any(s.isChecked() for s in (self.sec_dat, self.sec_pkg, self.sec_sort, self.sec_rules, self.sec_fold))
        self.act_preview.setEnabled(on and not (self.worker and self.worker.isRunning()))
        self._save_sections()

    def _rules(self) -> rn.Rules:
        return rn.Rules(strip_dup_suffix=self.r_dup.isChecked(), underscores=self.r_us.isChecked(),
                        dots_to_spaces=self.r_dots.isChecked(), collapse_spaces=self.r_space.isChecked(),
                        the_suffix=self.r_the.isChecked(), cifs_safe=self.r_safe.isChecked(),
                        find=self.r_find.text(), replace=self.r_repl.text(), regex=self.r_regex.isChecked(),
                        include_folders=self.r_dirs.isChecked(), extensions_lower=self.r_ext.isChecked())

    # ------------------------------------------------------------------ any file / folder
    def check_files(self):
        from ..hashing import ARCHIVE_EXTS
        exts = " ".join(f"*{e}" for e in sorted(sc.ROM_EXTS | ARCHIVE_EXTS))
        start = self.cfg["window_state"].get("last_check_dir") or self.picker.path_str()
        files, _ = QFileDialog.getOpenFileNames(self, "Check ROM / archive files", start,
                                                f"ROMs and archives ({exts});;All files (*)")
        if files:
            self.check_paths([Path(f) for f in files])

    def check_folder(self):
        start = self.cfg["window_state"].get("last_check_dir") or self.picker.path_str()
        d = QFileDialog.getExistingDirectory(self, "Check a folder (with everything in it)", start)
        if d:
            self.check_paths([Path(d)])

    def check_paths(self, paths: list[Path]):
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Busy", "Wait for the current preview to finish, or press Stop.")
            return
        self.cfg["window_state"]["last_check_dir"] = str(paths[0] if paths[0].is_dir() else paths[0].parent)
        self.cfg.save()
        self.build_preview(targets=paths)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.check_paths([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])

    def build_preview(self, _checked=False, targets: list[Path] | None = None):
        """Preview for the ticked systems of the library, or (``targets``) for picked files and folders only."""
        if self.worker and self.worker.isRunning():
            return
        root = self.picker.path()
        systems = self.systems.checked()
        if targets is None:
            if not systems:
                QMessageBox.information(self, "Preview", "Tick at least one system on the left.")
                return
            self.systems.remember()
        do_dat, do_pkg, do_rules = (self.sec_dat.isChecked(), self.sec_pkg.isChecked(), self.sec_rules.isChecked())
        do_sort, s_opts = self.sec_sort.isChecked(), (self.s_header.isChecked(), self.s_ext.isChecked())
        do_fold = self.sec_fold.isChecked()
        f_opts = rn.FolderOptions(self.f_tracks.isChecked(), self.f_discs.isChecked(), self.f_m3u.isChecked(),
                                  self.f_esde.isChecked())
        if not (do_dat or do_pkg or do_rules or do_sort or do_fold):
            QMessageBox.information(self, "Preview", "Tick at least one section: official names, console packages, "
                                                     "sorting, game folders or cleanup rules.")
            return
        self._save_sections()
        do_empty = do_sort and self.s_empty.isChecked()
        p_opts = (self.p_rename.isChecked(), self.p_org.isChecked(), self.p_multi.isChecked())
        self.cfg["rename_use_dat_ext"] = self.use_dat_ext.isChecked()
        self.cfg.save()
        rules = self._rules()
        use_ext, skip_unc = self.use_dat_ext.isChecked(), self.skip_uncached.isChecked()
        cfg, cache, idxc = self.cfg, self.cache, self.indexes

        def job(w: Worker):
            from .. import library
            from .. import packages as pk
            from ..datmanager import system_for
            say = lambda m: w.progress.emit(0, 0, m, 0)       # noqa: E731
            ops: list[rn.Op] = []
            notes: list[str] = []
            sorting: list[rn.Op] = []
            files = [p for p in targets or [] if p.is_file()]

            def picked(p: Path) -> bool:
                return targets is None or any(p == t or t in p.parents for t in targets)
            listed = []
            if do_dat or do_sort or do_fold:
                results, skipped, items = [], [], []
                if targets is None:
                    listed, indexes = library.collect(cfg, root, systems, idxc, say)
                else:
                    listed, indexes = library.collect_paths(cfg, targets, idxc, say)
                pkg_sys = {s for s in systems if (system_for(cfg, s) or None) and system_for(cfg, s).source == "package"}
                nodat = sorted({it.system for it in listed if indexes.get(it.system) is None} - pkg_sys
                               - {library.OTHER})
                for it in listed if do_dat or do_sort else []:     # game folders go by names: nothing to check
                    if it.kind in ("folder", "package") and not do_sort:
                        continue
                    if indexes.get(it.system) is None and not do_sort and it.kind != "package":
                        continue
                    if skip_unc and it.kind == "chd" and it.path not in files:   # picked by hand: check it
                        try:
                            st = it.path.stat()
                            if not cache.get(it.path, st.st_size, st.st_mtime):
                                skipped.append(it)
                                continue
                        except OSError:
                            continue
                    items.append(it)
                scanner = sc.make_scanner(cfg, cache, sc.QUICK)
                scanner.cancel = w.cancel
                scanner.run(items, indexes, results.append, lambda d, t, m, f: w.progress.emit(d, t, m, f))
                for op in rn.plan_from_results(results, use_ext) if do_dat else []:
                    op.reason = op.reason if op.reason.startswith("DAT") else "DAT: " + op.reason
                    ops.append(op)
                if do_sort and not w.cancel.is_set():
                    # inside the library: into its system folders; elsewhere: into folders made right there
                    for base in [root] if targets is None else dict.fromkeys(
                            root if root in t.parents or t == root else t if t.is_dir() else t.parent for t in targets):
                        mine = [r for r in results if base in r.item.path.parents]
                        sops, snotes = rn.plan_sorting(mine, base, cfg, *s_opts)
                        sorting += [o for o in sops if o.src not in {x.src for x in sorting}]
                        notes += snotes
                    if not do_dat:
                        nodat = []
                if nodat and (do_dat or do_sort):
                    notes.append(f"No DAT for: {', '.join(nodat)} (Settings → DATs, or use the cleanup rules)")
                if skipped:
                    notes.append(f"{len(skipped)} CHD(s) not checked yet were skipped (check them in ROM Verifier, "
                                 f"or untick “Skip CHDs…”)")
            if do_pkg and not w.cancel.is_set():
                where = library.rule_folders(cfg, root, systems) if targets is None else \
                    library.package_folders(cfg, targets)
                pops, pnotes = rn.plan_packages(where, pk.switch_keys(cfg), *p_opts, progress=say)
                pops = [op for op in pops if picked(op.src)]
                for op in pops:
                    op.reason = "Package: " + op.reason
                ops += pops
                notes += pnotes
            if do_rules and not w.cancel.is_set():
                if targets is None:
                    rops = rn.plan_from_rules(library.rule_folders(cfg, root, systems), rules)
                else:
                    rops = rn.plan_rules_for(files, rules)
                    for d in (t for t in targets if t.is_dir()):
                        rops += rn.plan_from_rules(library.rule_folders(cfg, d, library.split(cfg, d)[0] +
                                                                        [library.OTHER]), rules)
                for op in rops:
                    op.reason = "Cleanup: " + op.reason if op.reason else "Cleanup"
                    ops.append(op)
            tree = None
            if do_empty and not w.cancel.is_set():
                say("Looking for empty folders…")
                if targets is not None:
                    tree = rn.FolderTree([t for t in targets if t.is_dir()], cancel=w.cancel)
                else:               # a system's own folder stays; other folders directly in the library can go
                    others = {root / o for o in library.split(cfg, root)[1]} if library.OTHER in systems else set()
                    tree = rn.FolderTree([root / k for k in systems if k != library.OTHER] + sorted(others), others,
                                         w.cancel)
            # one change per file: DAT name, then package name, then cleanup rules (that's the order added above)
            merged = rn.merge(ops, sorting)
            if do_fold and not w.cancel.is_set():
                say("Looking for games of several files…")
                merged, fnotes = rn.plan_game_folders([it for it in listed if picked(it.path)], merged, f_opts,
                                                      root if targets is None else None)
                notes += fnotes
            return merged, notes, tree

        self._start(job, "" if targets is None else ", ".join(t.name for t in targets[:3]) + (
            " …" if len(targets) > 3 else ""))

    # ------------------------------------------------------------------ GOG games
    def _browse_gog(self):
        d = QFileDialog.getExistingDirectory(self, "GOG games folder", self.g_folder.text() or str(Path.home()))
        if d:
            self.g_folder.setText(d)

    def preview_gog(self):
        if self.worker and self.worker.isRunning():
            return
        from .. import gog, gogfolders
        text = self.g_folder.text().strip()
        root = Path(text).expanduser()
        if not text or not root.is_dir():
            QMessageBox.information(self, "GOG games", "Choose the folder that holds your GOG game folders first.")
            return
        opts = gogfolders.Options(self.g_names.isChecked(), self.g_version.isChecked(), self.g_igdb.isChecked(),
                                  self.g_sort.isChecked())
        if not (opts.names or opts.sort):
            QMessageBox.information(self, "GOG games", "Tick what to do: name the folders, sort into folders, or both.")
            return
        if not gog.innoextract():
            QMessageBox.warning(self, "GOG games", "innoextract isn't installed, and it's needed to tell which game an "
                                                   "installer is (install innoextract, or set it in Settings → Tools).")
            return
        self.cfg["window_state"]["gog_folder"] = text
        self._save_sections()

        def job(w: Worker):
            return gogfolders.plan(root, opts=opts, say=lambda i, n, m: w.progress.emit(i, n, m, 0), cancel=w.cancel)
        self._start(job, root.name)

    def _start(self, job, what: str):
        """Make a preview in the background. ``what``: what it is of ("" = the library)."""
        self.worker = Worker(job, parent=self)
        self.worker.progress.connect(self._on_progress)
        self.preview_of = what
        self.worker.done.connect(self._preview_ready)
        self.worker.failed.connect(lambda e: (self._busy(False), QMessageBox.critical(self, "Preview failed", e)))
        self._busy(True)
        self.started = time.monotonic()
        self.worker.start()

    def _on_progress(self, d, t, msg, _f):
        if t:
            self.progress.setRange(0, t)
            self.progress.setValue(d)
        self.status.setText(msg)

    def _busy(self, on):
        if on:
            self.banner.clear()
        self.act_preview.setEnabled(not on)
        self.check_btn.setEnabled(not on)
        self.g_preview.setEnabled(not on)
        self.act_stop.setEnabled(on)
        self.progress.setVisible(on)
        self.progress.setRange(0, 0)
        if on:
            self.act_apply.setEnabled(False)
            self.apply_btn.setEnabled(False)

    def _preview_ready(self, res):
        ops, notes, self.tree = res
        self._busy(False)
        self.base_ops = ops
        self.ops = self._complete(ops)
        self._fill()
        of = f"Scan of {self.preview_of}" if self.preview_of else "Scan"
        self.status.setText(f"{of}: " + "  ·  ".join(notes) if notes else
                            f"{of} ready — nothing has been changed yet.")
        self.status.setToolTip("\n".join(notes))
        todo = sum(1 for o in self.ops if o.enabled and o.ok)
        stopped = bool(self.worker and self.worker.cancel.is_set())
        took = time.monotonic() - self.started
        took = f"{took / 60:.1f} min" if took > 90 else f"{took:.0f} s"
        what = "Scan" if not self.preview_of else f"Scan of {self.preview_of}"
        if stopped:
            summary, details = f"{what} stopped after {took}.", "The list shows only what was found until then."
        elif todo:
            summary = f"{what} finished in {took}: {todo} rename(s) proposed."
            details = "Nothing has been changed yet. Check the list, then press Rename Now."
        else:
            summary = f"{what} finished in {took}: nothing to rename."
            details = "  ·  ".join(notes) if notes else "Everything already has the right name."
        task_finished(self, "Scan Library for Renames", summary, self.started, details=details, banner=self.banner,
                      action=("Rename Now…", self.apply) if todo and not stopped else None,
                      state="stop" if stopped else "ok")

    def _complete(self, ops: list[rn.Op]) -> list[rn.Op]:
        """The planned changes plus what follows from them: playlists, and folders that end up empty."""
        out = rn.validate(rn.add_playlist_ops([o for o in ops if o.kind != rn.RMDIR]))
        return out + rn.validate(rn.plan_empty_folders(self.tree, out)) if self.tree is not None else out

    # ------------------------------------------------------------------ table
    def _fill(self):
        self._filling = True
        self.table.setRowCount(len(self.ops))
        warn = QColor("#e0b050" if is_dark() else "#9a6b00")
        for r, op in enumerate(self.ops):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            if not op.ok:
                op.enabled = False
            chk.setCheckState(Qt.CheckState.Checked if op.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(r, C_ON, chk)
            action, moves = op_action(op)
            for c, text in ((C_SYS, op.system or op.src.parent.name), (C_ACT, action),
                            (C_OLD, "(new)" if op.kind == rn.M3U_NEW else op.src.name),
                            (C_WHY, op.reason)):
                # a GOG game's whole title would leave no room for the names
                it = QTableWidgetItem(text if c != C_SYS or len(text) <= 24 else text[:23].rstrip() + "…")
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                it.setToolTip(str(op.src) if c == C_OLD else
                              f"from {op.src.parent}\nto   {op.dst.parent}" if c == C_ACT and moves else text)
                if c == C_ACT:
                    it.setIcon(QIcon.fromTheme("folder" if moves else "edit-rename"))
                    if moves:
                        it.setForeground(QColor(MOVE_COLOR))
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                self.table.setItem(r, c, it)
            new = QTableWidgetItem(op.dst.name)
            if moves and op.dst.name == op.src.name:
                new.setText(SAME_NAME)                 # a pure move: the name doesn't change
                new.setForeground(QColor("#888"))
            new.setToolTip(str(op.dst))
            if op.kind == rn.RMDIR:
                new.setText("(removed)")
                new.setForeground(QColor("#888"))
                new.setFlags(new.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if op.kind in rn.EDITS or op.kind == rn.M3U_NEW:
                new.setFlags(new.flags() & ~Qt.ItemFlag.ItemIsEditable)
                new.setToolTip(("Cue sheet" if op.kind == rn.CUE_EDIT else "Playlist") + " contents:\n" + (op.new_text or ""))
            self.table.setItem(r, C_NEW, new)
            prob = QTableWidgetItem(op.problem or "ok")
            prob.setFlags(prob.flags() & ~Qt.ItemFlag.ItemIsEditable)
            prob.setForeground(warn if op.problem else QColor("#2e9d53"))
            self.table.setItem(r, C_PROBLEM, prob)
        self._filling = False
        self._update_summary()

    def _item_changed(self, item: QTableWidgetItem):
        if self._filling:
            return
        r = item.row()
        op = self.ops[r]
        if item.column() == C_ON:
            op.enabled = item.checkState() == Qt.CheckState.Checked
        elif item.column() == C_NEW:
            text = item.text().strip()
            if text and text != SAME_NAME:
                op.dst = op.dst.with_name(text)
            op.enabled = True
        else:
            return
        # Playlist edits depend on which discs are renamed: rebuild them.
        enabled_before = {id(o): o.enabled for o in self.ops}
        unticked = {o.src for o in self.ops if o.kind == rn.RMDIR and not o.enabled}
        self.ops = self._complete(self.base_ops)
        for o in self.ops:
            if o.ok and id(o) in enabled_before:
                o.enabled = enabled_before[id(o)]
            elif o.kind == rn.RMDIR and o.src in unticked:
                o.enabled = False
        self._fill()

    def _check_all(self, on: bool):
        for op in self.ops:
            op.enabled = on and op.ok
        self._fill()

    def _update_summary(self):
        n_on = sum(1 for o in self.ops if o.enabled and o.ok)
        n_bad = sum(1 for o in self.ops if not o.ok)
        moving = [o for o in self.ops if op_action(o)[1]]
        new_dirs = {o.dst.parent for o in moving if not o.dst.parent.exists()}
        n_dirs = sum(1 for o in self.ops if o.kind == rn.RMDIR)
        n_ren = len(self.ops) - len(moving) - n_dirs
        parts = [f"{n_ren} rename(s)"] if n_ren else []
        if moving:
            parts.append(f"<span style='color:{MOVE_COLOR}'><b>{len(moving)} move(s)</b></span>" +
                         (f" into {len(new_dirs)} new folder(s)" if new_dirs else ""))
        if n_dirs:
            parts.append(f"{n_dirs} empty folder(s)")
        what = " · ".join(parts)
        self.summary.setText(f"{what} · {n_on} checked · {n_bad} with problems (not applied)"
                             if self.ops else f"Nothing to change in {self.preview_of}." if self.preview_of else
                             "Nothing to change for the checked systems.")
        self.act_apply.setEnabled(n_on > 0)
        self.apply_btn.setEnabled(n_on > 0)
        self.apply_btn.setText(f"Apply {n_on} change(s)…")

    # ------------------------------------------------------------------ apply
    def apply(self):
        todo = [o for o in rn.validate(self.ops) if o.enabled and o.ok]
        if not todo:
            return
        def line(o):
            action, moves = op_action(o)
            if o.kind == rn.RMDIR:
                return f"• REMOVE empty folder {o.src}"
            if moves:
                return f"• MOVE {o.src.name}  →  {o.dst.parent.name}/" + \
                    ("" if o.dst.name == o.src.name else f" as {o.dst.name}")
            return f"• {o.src.name}  →  {o.dst.name}"
        sample = "\n".join(line(o) for o in todo[:30])
        more = f"\n… and {len(todo) - 30} more" if len(todo) > 30 else ""
        n_move = sum(1 for o in todo if op_action(o)[1])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Rename Now")
        n_dirs = sum(1 for o in todo if o.kind == rn.RMDIR)
        box.setText(f"Make {len(todo)} change(s) to your library: {len(todo) - n_move - n_dirs} rename(s)"
                    + (f", {n_move} move(s) into other folders" if n_move else "")
                    + (f", {n_dirs} empty folder(s) removed" if n_dirs else "") + "?")
        box.setInformativeText("Existing files are never overwritten. Every change is logged and can be reverted "
                               "from Rename History.")
        box.setDetailedText(sample + more)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        started = time.monotonic()
        jpath, errors = rn.apply(self.ops, self.cache)
        done = len(todo) - len(errors)
        if errors:
            QMessageBox.warning(self, "Some renames failed", f"{done} done, {len(errors)} failed:\n\n"
                                + "\n".join(errors[:30]))
        self.status.setText(f"Renamed {done} item(s). Rename History can undo them (log: {jpath.name}).")
        task_finished(self, "Rename Now", f"Renamed {done} item(s)" + (f", {len(errors)} failed." if errors else "."),
                      started, details="Rename History can undo them.", popup=not errors, banner=self.banner,
                      state="warn" if errors else "ok")
        self.ops = []
        self._fill()

    def closeEvent(self, ev):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set()
            self.worker.wait(15000)
        self.systems.remember()
        save_geometry(self, "renamer")
        super().closeEvent(ev)


def main():
    app = make_app("ROM Renamer", "rom-renamer")
    app.setApplicationVersion(__version__)
    from . import instance
    one = instance.claim("renamer")
    if one is None:                     # already open: its window was brought to the front
        return
    app.aboutToQuit.connect(one.close)
    w = RenamerWindow()
    one.serve(w)
    w.show()
    startup_update_check(w, "renamer")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
