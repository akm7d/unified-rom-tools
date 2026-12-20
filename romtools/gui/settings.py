"""One Settings window shared by ROM Verifier, ROM Renamer and ROM Workshop (pages on the left, one page shown)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..config import get_config

LIBRARY, DATS, KEYS, GAME_UPDATES, BIOS, PERFORMANCE, CONVERSION, CHDMAN, TOOLS, DATA, GENERAL = range(11)
PAGES = ((LIBRARY, "Library", "folder"), (DATS, "DATs", "view-list-details"),
         (KEYS, "Switch keys", "dialog-password"), (GAME_UPDATES, "Game updates", "system-software-update"),
         (BIOS, "BIOS files", "cpu"), (PERFORMANCE, "Performance", "speedometer"),
         (CONVERSION, "Conversion", "media-optical"), (CHDMAN, "chdman", "system-software-update"),
         (TOOLS, "Tools", "applications-utilities"), (DATA, "Data and storage", "drive-harddisk"),
         (GENERAL, "General", "preferences-desktop-theme"))
# pages made when first shown: they ask programs for their versions, measure folders or read lists
LAZY = {TOOLS: "ToolsPage", BIOS: "BiosPage", DATA: "DataPage"}


def _path_row(edit: QLineEdit, parent, title: str, folder: bool, filter_: str = "") -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    btn = QPushButton(QIcon.fromTheme("folder-open"), "Browse…")

    def browse():
        if folder:
            got = QFileDialog.getExistingDirectory(parent, title, edit.text())
        else:
            got = QFileDialog.getOpenFileName(parent, title, edit.text(), filter_)[0]
        if got:
            edit.setText(got)
    btn.clicked.connect(browse)
    lay.addWidget(edit, 1)
    lay.addWidget(btn)
    return w


class _KeysToSettings(QObject):
    """Esc and Enter on the embedded DAT manager close Settings (a dialog of its own would just hide itself)."""

    def __init__(self, dlg: QDialog):
        super().__init__(dlg)
        self.dlg = dlg

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Escape:
                self.dlg.reject()
                return True
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.dlg.accept()
                return True
        return False


def _note(text: str) -> QLabel:
    lab = QLabel(f"<small>{text}</small>")
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.TextFormat.RichText)
    return lab


class SettingsDialog(QDialog):
    """Settings for all three apps. Nothing is saved until OK; the DATs page saves as you go (downloads)."""

    def __init__(self, parent=None, page: int = LIBRARY):
        super().__init__(parent)
        self.setWindowTitle("Settings - Unified Rom Tools")
        self.resize(980, 620)
        self.cfg = get_config()
        self._dats = None                       # the DAT manager page, made when first shown
        self._keys_to_settings = _KeysToSettings(self)
        self._dats_root = None

        self.nav = QListWidget()
        self.nav.setMaximumWidth(210)
        self.stack = QStackedWidget()
        builders = {LIBRARY: self._library_page, DATS: self._dats_page, KEYS: self._keys_page,
                    GAME_UPDATES: self._game_updates_page,
                    PERFORMANCE: self._performance_page, CONVERSION: self._conversion_page,
                    CHDMAN: self._chdman_page, GENERAL: self._general_page}
        self._lazy: dict[int, QWidget] = {}         # LAZY pages made so far
        for key in LAZY:
            builders[key] = self._lazy_box
        for key, label, icon in PAGES:
            self.nav.addItem(QListWidgetItem(QIcon.fromTheme(icon), label))
            self.stack.addWidget(builders[key]())
        self.nav.currentRowChanged.connect(self._show)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        body = QHBoxLayout()
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addWidget(bb)
        self.nav.setCurrentRow(page)

    # ------------------------------------------------------------------ pages
    def _page(self, title: str, intro: str = "") -> tuple[QWidget, QFormLayout]:
        w = QWidget()
        outer = QVBoxLayout(w)
        head = QLabel(f"<b>{title}</b>")
        outer.addWidget(head)
        if intro:
            outer.addWidget(_note(intro))
        form = QFormLayout()
        outer.addLayout(form)
        outer.addStretch(1)
        return w, form

    def _library_page(self) -> QWidget:
        w, form = self._page("Library", "The folder that holds your ROMs, with one sub-folder per system (psx, snes, "
                                        "switch …, as RomM, ES-DE or Batocera name them). Used by all three apps.")
        self.library = QLineEdit(self.cfg["library_root"] or "")
        self._library_before = self.library.text().strip()
        self.library.setPlaceholderText("Folder with one sub-folder per system")
        form.addRow("Library folder:", _path_row(self.library, self, "Choose ROM library folder", True))
        forget = QPushButton(QIcon.fromTheme("edit-clear-history"), "Forget All Remembered Scans…")
        forget.setToolTip("Deletes the stored hashes. The next scan will check every ROM again.")
        forget.clicked.connect(self._forget)
        form.addRow("Remembered scans:", forget)
        form.addRow("", _note("Scan results are remembered, so the next scan only checks files that are new or "
                              "changed."))
        return w

    def _dats_page(self) -> QWidget:
        self.dats_box = QWidget()
        QVBoxLayout(self.dats_box).setContentsMargins(0, 0, 0, 0)
        return self.dats_box

    def _keys_page(self) -> QWidget:
        from .. import packages as _pk
        w, form = self._page("Switch keys", "Your own console keys, read but never copied. Needed to read Switch "
                                            "packages' names and versions, and for NSZ and RomFS / ExeFS in ROM "
                                            "Workshop. No keys are included with these apps.")
        # what is saved, even when it can't be reached right now (keys on a network share that isn't mounted);
        # only when nothing is saved, one found in ~/.switch or the library is offered
        saved = self.cfg["switch_keys"] or (self.cfg["window_state"].get("converter_opts") or {}).get("switch_keys") or ""
        self.keys = QLineEdit(saved or str(_pk.switch_keys(self.cfg) or ""))
        self.keys.setPlaceholderText("prod.keys")
        self.tkeys = QLineEdit(self.cfg["title_keys"] or "")
        self.tkeys.setPlaceholderText("title.keys (optional)")
        form.addRow("prod.keys:", _path_row(self.keys, self, "Switch keys", False,
                                            "Keys (prod.keys keys.txt);;All files (*)"))
        form.addRow("title.keys:", _path_row(self.tkeys, self, "Title keys", False,
                                             "Title keys (title.keys);;All files (*)"))
        form.addRow("", _note("title.keys is only needed for games whose package has no ticket; most have one."))
        self._keys_before = (self.keys.text().strip(), self.tkeys.text().strip())
        return w

    def _performance_page(self) -> QWidget:
        from ..compat import ram_mode_supported
        w, form = self._page("Performance", "How hard the apps work at once. Fewer at once suits a network share; "
                                            "more helps on a fast local drive.")
        self.workers = QSpinBox(minimum=1, maximum=32, value=int(self.cfg["workers"]))
        form.addRow("Files checked at once:", self.workers)
        self.chd_workers = QSpinBox(minimum=1, maximum=8, value=int(self.cfg["chd_workers"]))
        form.addRow("CHDs unpacked at once:", self.chd_workers)
        self.temp_mode = QComboBox()
        self.temp_mode.addItem("In RAM (a bit slower, nothing written to your SSD)", "ram")
        self.temp_mode.addItem("On the SSD (faster, writes up to a whole disc per CHD)", "ssd")
        if not ram_mode_supported():
            self.temp_mode.model().item(0).setEnabled(False)
            self.temp_mode.setItemText(0, "In RAM (Linux only)")
        self.temp_mode.setCurrentIndex(max(0, self.temp_mode.findData(self.cfg["temp_mode"])))
        form.addRow("Unpack CHDs to check them:", self.temp_mode)
        self.tmp = QLineEdit(self.cfg["tmp_dir"])
        form.addRow("SSD temp folder:", _path_row(self.tmp, self, "Temp folder", True))
        form.addRow("", _note("Used when CHDs are unpacked on the SSD. A PS2 DVD needs up to about 9 GB here. "
                              "A change applies from the next scan."))
        return w

    def _conversion_page(self) -> QWidget:
        from .. import converter as cv
        w, form = self._page("Conversion", "Defaults for ROM Workshop's conversions. The chdman defaults give the "
                                           "best compatibility with emulators.")
        saved = self.cfg["window_state"].get("converter_opts", {})
        self.cd_codec, self.dvd_codec = QComboBox(), QComboBox()
        for box, codecs, key in ((self.cd_codec, cv.CD_CODECS, "cd_codec"), (self.dvd_codec, cv.DVD_CODECS, "dvd_codec")):
            for k, (label, _v) in codecs.items():
                box.addItem(label, k)
            box.setCurrentIndex(max(0, box.findData(saved.get(key, "default"))))
        form.addRow("CD compression:", self.cd_codec)
        form.addRow("DVD compression:", self.dvd_codec)
        self.custom_codec = QLineEdit(saved.get("custom_codec", ""))
        self.custom_codec.setPlaceholderText("lzma,zlib,huff,flac")
        form.addRow("Custom codecs:", self.custom_codec)
        form.addRow("", _note("Optional. When set, it replaces both compressions above."))
        self.hunk = QComboBox()
        self.hunk.setEditable(True)
        self.hunk.addItem("chdman default", "")
        self.hunk.addItem("2048 - PSP / PS2 DVDs (faster seeking, slightly bigger)", "2048")
        self.hunk.addItem("19584 - CD default", "19584")
        i = self.hunk.findData(saved.get("hunk", ""))
        if i >= 0:
            self.hunk.setCurrentIndex(i)
        else:
            self.hunk.setEditText(str(saved.get("hunk", "")))
        form.addRow("Hunk size:", self.hunk)
        self.iso_as = QComboBox()
        self.iso_as.addItem("Detect from the disc, DAT and system folder (recommended)", "detect")
        self.iso_as.addItem("Always DVD", "dvd")
        self.iso_as.addItem("Always CD", "cd")
        self.iso_as.setCurrentIndex(max(0, self.iso_as.findData(saved.get("iso_mode", "detect"))))
        form.addRow(".iso files are:", self.iso_as)
        import os
        self.procs = QSpinBox(minimum=0, maximum=os.cpu_count() or 64, value=int(saved.get("procs", 0) or 0))
        self.procs.setSpecialValueText("all cores")
        form.addRow("CPU threads per job:", self.procs)
        form.addRow("", _note("Which chdman is used, and updating it: the chdman page."))
        return w

    REFRESH = ((1, "When ROM Verifier starts, once a day (recommended)"), (7, "When ROM Verifier starts, once a week"),
               (0, "Every time ROM Verifier starts"), (-1, "Never: only with Update Now"))

    def _game_updates_page(self) -> QWidget:
        w, form = self._page("Game updates", "Library Checks → Check Game Updates compares your Switch updates with a "
                                             "public, community-kept list of every Switch game's updates and their "
                                             "release dates (github.com/blawar/titledb). The list is kept on this "
                                             "computer, so checking never downloads anything and works offline; it's "
                                             "updated here. Nothing about your library is sent anywhere. Other "
                                             "systems are checked for newer revisions with your DATs.")
        self.upd_status = QLabel()
        self.upd_status.setWordWrap(True)
        form.addRow("Switch update list:", self.upd_status)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        self.upd_download = QPushButton(QIcon.fromTheme("view-refresh"), "Update Now")
        self.upd_download.setToolTip("Asks for a newer list; it's only downloaded (about 2 MB) when it changed")
        self.upd_download.clicked.connect(self._download_titledb)
        self.upd_delete = QPushButton(QIcon.fromTheme("edit-delete"), "Delete Downloaded List")
        self.upd_delete.clicked.connect(self._delete_titledb)
        rl.addWidget(self.upd_download)
        rl.addWidget(self.upd_delete)
        rl.addStretch(1)
        form.addRow("", row)
        self.upd_refresh = QComboBox()
        for days, label in self.REFRESH:
            self.upd_refresh.addItem(label, days)
        self.upd_refresh.setCurrentIndex(max(0, self.upd_refresh.findData(self.cfg["titledb_refresh_days"])))
        form.addRow("Look for a newer list:", self.upd_refresh)
        form.addRow("", _note("In the background, without slowing anything down; nothing is downloaded when the list "
                              "hasn't changed."))
        from ..wiiu_updates_data import AS_OF, VERSIONS
        form.addRow("Wii U:", _note(f"The list comes with the app, nothing to download: {len(VERSIONS)} games with "
                                    f"updates, from wiiubrew.org's title database ({AS_OF}). New versions of the app "
                                    "bring a newer one."))
        form.addRow("PS4:", _note("There's no public list for PS4 updates. Right-click a PS4 package in ROM Verifier → "
                                  "Look Up Updates Online opens its patch page (orbispatches.com) in your browser."))
        self._upd_worker = None
        self._show_titledb()
        return w

    @staticmethod
    def _ago(when: float) -> str:
        import time as _t
        age = _t.time() - when
        return ("just now" if age < 120 else f"{age / 60:.0f} minutes ago" if age < 3600 else
                f"{age / 3600:.0f} hours ago" if age < 86400 else f"{age / 86400:.0f} days ago")

    def _show_titledb(self, note: str = "", error: str = ""):
        from .. import updates as up
        st = up.list_status()
        if st["exists"]:
            n = st["games"]
            text = (f"Downloaded {self._ago(st['when'])} · {n:,} game{'' if n == 1 else 's'} · "
                    f"{st['size'] / 1048576:.1f} MB")
            if st["checked"] - st["when"] > 120:
                text += f"<br>Last looked for a newer one {self._ago(st['checked'])}"
        else:
            text = "Not on this computer yet: press Update Now to get it."
        self.upd_status.setText(text + (f"<br><b>{note}</b>" if note else "") +
                                (f"<br><span style='color:#d1452f'>{error}</span>" if error else ""))
        self.upd_delete.setEnabled(st["exists"])

    def _download_titledb(self):
        from .. import updates as up
        from .common import Worker
        self.upd_download.setEnabled(False)
        self.upd_status.setText("Looking for a newer list…")
        self._upd_worker = Worker(lambda _w: up.refresh_list(), parent=self)
        self._upd_worker.done.connect(lambda res: (self.upd_download.setEnabled(True), self._show_titledb(
            "Updated to the newest list." if res == "updated" else "Already the newest list: nothing downloaded.")))
        self._upd_worker.failed.connect(lambda e: (self.upd_download.setEnabled(True), self._show_titledb(
            error=f"Couldn't reach it: {e.split(': ', 1)[-1]}. The list on this computer is still used.")))
        self._upd_worker.start()

    def _delete_titledb(self):
        from .. import updates as up
        up.delete_list()
        self._show_titledb()

    def _chdman_page(self) -> QWidget:
        self.chdman_box = QWidget()
        QVBoxLayout(self.chdman_box).setContentsMargins(0, 0, 0, 0)
        self._chdman = None                     # made when first shown (it reads chdman's version)
        return self.chdman_box

    def _general_page(self) -> QWidget:
        from .common import LONG_TASK, THEMES, current_theme
        w, form = self._page("General")
        self.theme = QComboBox()
        for key, label in THEMES.items():
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(current_theme())))
        form.addRow("Theme:", self.theme)
        self.notify_popup = QCheckBox("Show a summary window")
        self.notify_popup.setChecked(bool(self.cfg["notify_popup"]))
        self.notify_sound = QCheckBox("Play a sound")
        self.notify_sound.setChecked(bool(self.cfg["notify_sound"]))
        form.addRow("When a long task ends:", self.notify_popup)
        form.addRow("", self.notify_sound)
        form.addRow("", _note(f"For scans, previews, checks and conversion queues that took over {LONG_TASK // 60} "
                              f"minute. Shorter ones only update the window, and the taskbar always shows that a "
                              f"task has ended."))
        self.check_updates = QCheckBox("Check for a new version when an app starts (at most twice a day)")
        self.check_updates.setChecked(bool(self.cfg["check_updates_at_launch"]))
        form.addRow("Updates:", self.check_updates)
        return w

    # ------------------------------------------------------------------ behaviour
    def _lazy_box(self) -> QWidget:
        box = QWidget()
        QVBoxLayout(box).setContentsMargins(0, 0, 0, 0)
        return box

    def _show(self, row: int):
        if row in LAZY and row not in self._lazy:
            from . import settings_pages
            page = getattr(settings_pages, LAZY[row])(self)
            self.stack.widget(row).layout().addWidget(page)
            self._lazy[row] = page
        if row == DATS:
            self._make_dats()
        if row == CHDMAN and self._chdman is None:
            from .chdman_page import ChdmanPage
            self._chdman = ChdmanPage(self.chdman_box)
            self.chdman_box.layout().addWidget(self._chdman)
        self.stack.setCurrentIndex(row)

    def _make_dats(self):
        """The DAT manager, for the library folder currently entered on the Library page."""
        from .datdialog import DatDialog
        from PySide6.QtWidgets import QDialogButtonBox as BB
        root = Path(self.library.text().strip() or "/nonexistent").expanduser()
        if self._dats is not None and self._dats_root == root:
            return
        if self._dats is not None:
            if self._dats.worker and self._dats.worker.isRunning():
                return                      # keep the running one
            self._dats.setParent(None)
            self._dats.deleteLater()
        self._dats = DatDialog(root, self.dats_box)
        self._dats.setWindowFlags(Qt.WindowType.Widget)
        self._dats.installEventFilter(self._keys_to_settings)
        for bb in self._dats.findChildren(BB):
            bb.hide()                       # its Close button: Settings has its own
        self.dats_box.layout().addWidget(self._dats)
        self._dats_root = root

    def _forget(self):
        if QMessageBox.question(self, "Forget remembered scans",
                                "Delete all remembered scan results? The next scan will have to check every ROM "
                                "again (hours for a large CHD library).") != QMessageBox.StandardButton.Yes:
            return
        from ..cache import HashCache
        HashCache().clear()
        QMessageBox.information(self, "Remembered scans", "Forgotten.")

    def _dats_busy(self) -> bool:
        """Something is still downloading or building here: Settings stays open until it's done."""
        if self._dats is not None and self._dats.worker and self._dats.worker.isRunning():
            QMessageBox.information(self, "DATs", "DATs are still downloading. Close Settings when they're done.")
            self.nav.setCurrentRow(DATS)
            return True
        if BIOS in getattr(self, "_lazy", {}) and self._lazy[BIOS].busy():
            QMessageBox.information(self, "BIOS files", "The BIOS list is still downloading. Close Settings when "
                                                        "it's done.")
            self.nav.setCurrentRow(BIOS)
            return True
        if getattr(self, "_upd_worker", None) is not None and self._upd_worker.isRunning():
            QMessageBox.information(self, "Game updates", "The update list is still downloading. Close Settings when "
                                                          "it's done.")
            self.nav.setCurrentRow(GAME_UPDATES)
            return True
        if getattr(self, "_chdman", None) is not None and self._chdman.busy():
            QMessageBox.information(self, "chdman", "chdman is still being built or downloaded. Close Settings when "
                                                    "it's done, or cancel it.")
            self.nav.setCurrentRow(CHDMAN)
            return True
        return False

    def _finish_workers(self) -> None:
        """Pages that look things up in the background (tool versions, folder sizes) finish first: a window can't
        close under a running thread."""
        for page in getattr(self, "_lazy", {}).values():
            w = getattr(page, "worker", None)
            if w is not None and w.isRunning():
                w.cancel.set()
                w.wait(20000)

    def accept_loaded(self):
        """Settings were loaded from a file (Data and storage): close without saving this window's fields over them."""
        self._finish_workers()
        QDialog.accept(self)

    def reject(self):
        if not self._dats_busy():
            self._finish_workers()
            super().reject()

    def accept(self):
        if self._dats_busy():
            return
        if TOOLS in self._lazy and self._lazy[TOOLS].missing():
            self.nav.setCurrentRow(TOOLS)
            if QMessageBox.question(self, "Tools", "This can't be found: " + ", ".join(self._lazy[TOOLS].missing()) +
                                    ". Save it anyway?") != QMessageBox.StandardButton.Yes:
                return
        from ..compat import default_tmp_dir
        # only what was changed here is checked: a saved path may just be on a share that isn't mounted right now
        k, t = self.keys.text().strip(), self.tkeys.text().strip()
        for path, before, what in ((k, self._keys_before[0], "prod.keys"), (t, self._keys_before[1], "title.keys")):
            if path and path != before and not Path(path).expanduser().is_file():
                self.nav.setCurrentRow(KEYS)
                if QMessageBox.question(self, "Switch keys", f"{what}: {path} can't be found (right now). Save it "
                                                             f"anyway?") != QMessageBox.StandardButton.Yes:
                    return
        lib = self.library.text().strip()
        if lib and lib != self._library_before and not Path(lib).expanduser().is_dir():
            self.nav.setCurrentRow(LIBRARY)
            if QMessageBox.question(self, "Library", f"{lib} can't be found (right now). Use it anyway?") \
                    != QMessageBox.StandardButton.Yes:
                return
        cfg = self.cfg
        cfg["library_root"] = lib or cfg["library_root"]
        cfg["switch_keys"], cfg["title_keys"] = k, t
        cfg["workers"], cfg["chd_workers"] = self.workers.value(), self.chd_workers.value()
        cfg["temp_mode"] = self.temp_mode.currentData()
        cfg["tmp_dir"] = self.tmp.text().strip() or default_tmp_dir()
        hunk = self.hunk.currentData() if self.hunk.currentText() == self.hunk.itemText(self.hunk.currentIndex()) \
            else self.hunk.currentText().strip()
        opts = cfg["window_state"].setdefault("converter_opts", {})
        opts.update(cd_codec=self.cd_codec.currentData(), dvd_codec=self.dvd_codec.currentData(),
                    custom_codec=self.custom_codec.text().strip(), hunk=hunk or "", iso_mode=self.iso_as.currentData(),
                    procs=self.procs.value(), switch_keys=k)
        cfg["check_updates_at_launch"] = self.check_updates.isChecked()
        cfg["notify_popup"], cfg["notify_sound"] = self.notify_popup.isChecked(), self.notify_sound.isChecked()
        cfg["titledb_refresh_days"] = self.upd_refresh.currentData()
        if TOOLS in self._lazy:
            cfg["tool_paths"] = self._lazy[TOOLS].values()
        if BIOS in self._lazy:
            cfg["window_state"]["bios_folders"] = self._lazy[BIOS].paths()
        theme = self.theme.currentData()
        changed_theme = theme != (cfg["theme"] or "")
        cfg["theme"] = theme
        cfg.save()
        if changed_theme:
            from .common import apply_theme
            apply_theme(theme)
        self._finish_workers()
        super().accept()


def open_settings(win, page: int = LIBRARY) -> bool:
    """Show Settings over ``win``; afterwards the window takes over what changed (``win.settings_changed()``)."""
    dlg = SettingsDialog(win, page)
    ok = dlg.exec() == QDialog.DialogCode.Accepted
    if ok and hasattr(win, "settings_changed"):
        win.settings_changed()
    elif hasattr(win, "settings_changed") and dlg._dats is not None:
        win.settings_changed()              # DATs may have been downloaded even when cancelling
    return ok
