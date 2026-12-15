"""Settings pages: Tools (the bundled helper programs), BIOS files, and Data and storage."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ..config import get_config
from .common import Worker


def _head(lay, title: str, intro: str = "") -> None:
    lay.addWidget(QLabel(f"<b>{title}</b>"))
    if intro:
        lab = QLabel(f"<small>{intro}</small>")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(lab)


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    if path.is_dir():
        for p in path.rglob("*"):
            try:
                if p.is_file() and not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                pass
    return total


def _mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 104858 else f"{n / 1024:.0f} KB" if n else "empty"


# ====================================================================== Tools

# key (the name Settings stores), shown name, the names it's looked up by, what asks its version, what it's for
TOOLS = (("7z", "7-Zip", ("7z", "7zz", "7za"), [], "Reads zip, 7z and rar archives"),
         ("nodtool", "nodtool", ("nodtool",), ["--version"], "GameCube and Wii images (RVZ, CISO, GCZ, WIA, WBFS)"),
         ("nsz", "nsz", ("nsz",), None, "Switch NSZ / XCZ: compressing and decompressing"),
         ("nstool", "nstool", ("nstool",), [], "Switch packages: unpacking RomFS / ExeFS"),
         ("xdelta3", "xdelta3", ("xdelta3",), ["-V"], "xdelta patches"),
         ("innoextract", "innoextract", ("innoextract",), ["--version"],
          "GOG installers: product ID and checksums (Check GOG Installers)"))
_VERSION = re.compile(r"\bv?(\d+\.\d+(?:\.\d+)?(?:-[\w.]+)?)")


def tool_version(exe: str, args: list | None) -> str:
    """The version a tool prints about itself ("" if it doesn't say)."""
    if args is None or not exe:
        return ""
    try:
        r = subprocess.run([exe, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=15,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in (r.stdout + "\n" + r.stderr).splitlines():
        if line.strip() and not line.strip().startswith(("usage", "Usage", "/")):
            m = _VERSION.search(line)
            if m:
                return m.group(1)
    return ""


class ToolsPage(QWidget):
    """Which copy of each helper program is used, and its version. Your own copy can replace the bundled one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        _head(lay, "Tools", "The helper programs the apps use, besides chdman (which has its own page). Packaged "
                            "builds bring their own; you can point one at your own copy instead. A change applies the "
                            "next time an app starts.")
        grid = QGridLayout()
        grid.setColumnStretch(2, 1)
        own = get_config()["tool_paths"] or {}
        self.edits: dict[str, QLineEdit] = {}
        self.found: dict[str, QLabel] = {}
        for row, (key, name, _names, _args, what) in enumerate(TOOLS):
            title = QLabel(f"<b>{name}</b><br><small>{what}</small>")
            found = QLabel("…")
            found.setWordWrap(True)
            found.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            edit = QLineEdit(own.get(key, ""))
            edit.setPlaceholderText("Use the bundled one / the one installed")
            edit.setClearButtonEnabled(True)
            pick = QPushButton("Browse…")
            pick.clicked.connect(lambda _=False, e=edit, n=name: (f := QFileDialog.getOpenFileName(
                self, f"Your own {n}", e.text() or str(Path.home()))[0]) and e.setText(f))
            grid.addWidget(title, row * 2, 0, 2, 1)
            grid.addWidget(found, row * 2, 1, 1, 3)
            grid.addWidget(QLabel("Your own copy:"), row * 2 + 1, 1)
            grid.addWidget(edit, row * 2 + 1, 2)
            grid.addWidget(pick, row * 2 + 1, 3)
            self.edits[key], self.found[key] = edit, found
        lay.addLayout(grid)
        lay.addStretch(1)
        self.worker = Worker(self._look, parent=self)        # versions are asked off the window's thread
        self.worker.done.connect(self._show)
        self.worker.start()

    @staticmethod
    def _look(_w):
        from ..compat import find_tool
        return {key: (exe := find_tool(*names), tool_version(exe, args) if exe else "")
                for key, _n, names, args, _w2 in TOOLS}

    def _show(self, found: dict):
        for key, (exe, ver) in found.items():
            self.found[key].setText(
                f"In use: {exe}" + (f" · version {ver}" if ver else " · doesn't report its version")
                if exe else "<span style='color:#d1452f'>Not found</span>: what needs it is skipped")

    def values(self) -> dict:
        """{tool key: your own copy} (only the ones set)."""
        return {k: e.text().strip() for k, e in self.edits.items() if e.text().strip()}

    def missing(self) -> list[str]:
        return [p for p in self.values().values() if not Path(p).expanduser().is_file()]

    def busy(self) -> bool:
        return self.worker.isRunning()


# ====================================================================== BIOS files

class BiosPage(QWidget):
    """The folders Library Checks → Check BIOS Files looks in, and the BIOS list it compares them with."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from .. import bios as bi
        cfg = get_config()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        _head(lay, "BIOS files", "Library Checks → Check BIOS Files compares the BIOS / firmware files in these folders "
                                 "with the hashes in the libretro database (the files RetroArch's cores use). It only "
                                 "looks; nothing is renamed or changed.")
        root = Path(cfg["library_root"]).expanduser() if cfg["library_root"] else None
        saved = cfg["window_state"].get("bios_folders")
        self.folders = QListWidget()
        self.folders.setMaximumHeight(130)
        for f in ([Path(x) for x in saved] if saved is not None else bi.usual_folders(root)):
            self.folders.addItem(str(f))
        add = QPushButton(QIcon.fromTheme("list-add"), "Add Folder…")
        add.clicked.connect(self._add)
        rem = QPushButton(QIcon.fromTheme("list-remove"), "Remove")
        rem.clicked.connect(lambda: [self.folders.takeItem(self.folders.row(i)) for i in self.folders.selectedItems()])
        side = QVBoxLayout()
        side.addWidget(add)
        side.addWidget(rem)
        side.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(self.folders, 1)
        row.addLayout(side)
        form = QFormLayout()
        form.addRow("Folders:", row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow("BIOS list:", self.status)
        btns = QHBoxLayout()
        self.b_dl = QPushButton(QIcon.fromTheme("download"), "Download Now")
        self.b_dl.clicked.connect(self._download)
        self.b_del = QPushButton(QIcon.fromTheme("edit-delete"), "Delete Downloaded List")
        self.b_del.clicked.connect(self._delete)
        btns.addWidget(self.b_dl)
        btns.addWidget(self.b_del)
        btns.addStretch(1)
        form.addRow("", btns)
        lay.addLayout(form)
        lay.addStretch(1)
        self.worker: Worker | None = None
        self._show_status()

    def _add(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with BIOS files", str(Path.home()))
        if d and d not in self.paths():
            self.folders.addItem(d)

    def paths(self) -> list[str]:
        return [self.folders.item(i).text() for i in range(self.folders.count())]

    def _show_status(self, error: str = ""):
        from .. import bios as bi
        if bi.LIST.is_file():
            try:
                n = len(bi.parse(bi.LIST.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                n = 0
            days = bi.list_age_days() or 0
            text = (f"Downloaded {'today' if days == 0 else f'{days} day(s) ago'} · {n:,} BIOS file{'' if n == 1 else 's'} known · "
                    f"{_mb(bi.LIST.stat().st_size)}")
        else:
            text = "Not downloaded yet: it's fetched the first time you check, or with Download Now."
        self.status.setText(text + (f"<br><span style='color:#d1452f'>{error}</span>" if error else ""))
        self.b_del.setEnabled(bi.LIST.is_file())

    def _download(self):
        from .. import bios as bi
        self.b_dl.setEnabled(False)
        self.status.setText("Downloading…")
        self.worker = Worker(lambda _w: bi.download(), parent=self)
        self.worker.done.connect(lambda _p: (self.b_dl.setEnabled(True), self._show_status()))
        self.worker.failed.connect(lambda e: (self.b_dl.setEnabled(True),
                                              self._show_status(f"Couldn't download it: {e.split(': ', 1)[-1]}")))
        self.worker.start()

    def _delete(self):
        from .. import bios as bi
        bi.LIST.unlink(missing_ok=True)
        self._show_status()

    def busy(self) -> bool:
        return bool(self.worker and self.worker.isRunning())


# ====================================================================== Data and storage

class DataPage(QWidget):
    """Where everything the apps keep is stored, how big it is, and moving settings to another computer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from .. import bios as bi
        from .. import updates as up
        from ..chdman_tool import BUILD_DIR
        from ..compat import FROZEN, portable_root
        from ..config import CACHE_DIR, CONFIG_DIR, DAT_DIR, DATA_DIR, JOURNAL_DIR
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if portable_root() is not None:
            where = (f"This copy is <b>portable</b>: everything is kept in its own folder ({DATA_DIR}), so the folder "
                     f"can be moved or copied with it. Deleting portable.txt next to the programs switches to your "
                     f"user folders instead.")
        else:
            where = ("Everything is kept in your user folders." + (" (Put an empty portable.txt next to the programs "
                                                                   "to keep it all in the program's folder instead.)"
                                                                   if FROZEN else ""))
        _head(lay, "Data and storage", where)
        self.items = (("Settings", CONFIG_DIR, "Your choices, in all three apps"),
                      ("DATs", DAT_DIR, "The No-Intro and Redump lists ROMs are checked against"),
                      ("Remembered scans", CACHE_DIR, "So a scan only reads what's new or changed"),
                      ("Job logs", DATA_DIR / "logs", "ROM Workshop's logs of failed jobs"),
                      ("Rename history", JOURNAL_DIR, "What Rename History can undo"),
                      ("BIOS list", bi.LIST.parent, "Downloaded for Check BIOS Files"),
                      ("Game update list", up._versions_file(), "Downloaded for Check Game Updates"),
                      ("chdman builds", BUILD_DIR, "Versions built in Settings → chdman"))
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.sizes: dict[str, QLabel] = {}
        for i, (name, path, what) in enumerate(self.items):
            grid.addWidget(QLabel(f"<b>{name}</b>"), i, 0)
            lab = QLabel(f"<small>{what}</small>")
            lab.setToolTip(str(path))
            grid.addWidget(lab, i, 1)
            size = QLabel("…")
            grid.addWidget(size, i, 2)
            self.sizes[name] = size
            b = QPushButton(QIcon.fromTheme("folder-open"), "Open")
            b.setToolTip(str(path))
            b.clicked.connect(lambda _=False, p=path: _open_folder(p if p.suffix == "" else p.parent))
            grid.addWidget(b, i, 3)
        lay.addLayout(grid)
        clear = QPushButton(QIcon.fromTheme("edit-clear"), "Clear Job Logs…")
        clear.clicked.connect(self._clear_logs)
        save = QPushButton(QIcon.fromTheme("document-save"), "Save Settings to File…")
        save.setToolTip("Every setting in one file, to keep as a backup or to load on another computer")
        save.clicked.connect(self._export)
        load = QPushButton(QIcon.fromTheme("document-open"), "Load Settings from File…")
        load.clicked.connect(self._import)
        row = QHBoxLayout()
        for b in (clear, save, load):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("<small>Forgetting remembered scans is on the Library page.</small>"))
        lay.addStretch(1)
        self.loaded = False                     # settings were loaded from a file (Settings closes then)
        self._measure()

    def _measure(self):
        self.worker = Worker(lambda _w: {n: _size(p) for n, p, _w2 in self.items}, parent=self)
        self.worker.done.connect(lambda sizes: [self.sizes[n].setText(_mb(v)) for n, v in sizes.items()])
        self.worker.start()

    def _clear_logs(self):
        from ..config import DATA_DIR
        logs = [p for p in (DATA_DIR / "logs").glob("*.log") if p.is_file()]
        if not logs:
            QMessageBox.information(self, "Job logs", "There are no job logs.")
            return
        if QMessageBox.question(self, "Job logs", f"Delete {len(logs)} job log(s)? They're only kept to see why a "
                                                  f"job failed.") != QMessageBox.StandardButton.Yes:
            return
        for p in logs:
            p.unlink(missing_ok=True)
        self._measure()

    def _export(self):
        from .. import __version__
        f, _ = QFileDialog.getSaveFileName(self, "Save settings", str(Path.home() / "unified-rom-tools-settings.json"),
                                           "Settings (*.json)")
        if not f:
            return
        data = {"unified_rom_tools_settings": __version__, "saved": time.strftime("%Y-%m-%d %H:%M"),
                "settings": get_config().data}
        Path(f).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        QMessageBox.information(self, "Settings", f"Saved to {f}.")

    def _import(self):
        f, _ = QFileDialog.getOpenFileName(self, "Load settings", str(Path.home()), "Settings (*.json)")
        if not f:
            return
        try:
            data = json.loads(Path(f).read_text(encoding="utf-8"))
            settings = data["settings"]
            if not isinstance(settings, dict):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            QMessageBox.warning(self, "Settings", "That isn't a settings file saved by these apps.")
            return
        if QMessageBox.question(self, "Load settings", f"Replace all settings with the ones saved "
                                f"{data.get('saved', '')}? Folders in them (library, keys, DATs) must exist on this "
                                f"computer to work.") != QMessageBox.StandardButton.Yes:
            return
        load_settings(settings)
        self.loaded = True
        QMessageBox.information(self, "Settings", "Loaded. Apps that are open take them over when you switch to them.")
        dlg = self.window()
        if hasattr(dlg, "accept_loaded"):
            dlg.accept_loaded()                 # this window's own fields would undo what was just loaded

    def busy(self) -> bool:
        return False


def load_settings(settings: dict) -> None:
    """Replace the settings with ones saved to a file (only what the apps know; anything else is ignored)."""
    from ..config import DEFAULTS
    cfg = get_config()
    for k in DEFAULTS:
        if k in settings:
            cfg[k] = settings[k]
    cfg.save()
