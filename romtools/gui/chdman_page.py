"""Settings → chdman: which chdman the three apps use, its version, and updating it (building it from MAME's official
source on Linux, downloading MAME's official chdman.exe on Windows)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from .. import chdman_tool as ct
from .. import updater as up
from ..compat import FROZEN, IS_WIN, find_tool
from ..config import get_config
from .common import Worker


class ChdmanPage(QWidget):
    """Settings → chdman: which chdman all three apps use, its version, and updating it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker: Worker | None = None
        self.proc: ct.Process | None = None
        self.release: up.Release | None = None

        self.using = QLabel()
        self.using.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.choice = QComboBox()
        self.choice.activated.connect(self._choose)
        self.latest = QLabel("—")
        self.pkg = QLabel("—")
        self.verdict = QLabel()
        self.verdict.setWordWrap(True)

        check = QPushButton(QIcon.fromTheme("view-refresh"), "Check for updates")
        check.clicked.connect(self.check)
        self.pac_btn = QPushButton(QIcon.fromTheme("system-software-update"), "Update system package…")
        self.pac_btn.setToolTip("Opens a terminal running: sudo pacman -Syu mame-tools")
        self.pac_btn.clicked.connect(self.pacman_update)
        self.build_btn = QPushButton(QIcon.fromTheme("run-build"), "Build latest from official source…")
        self.build_btn.setToolTip("Downloads MAME's official source for the latest release from GitHub and builds "
                                  "only the tools (no emulator). Installed for your user only.")
        self.build_btn.clicked.connect(self.build)
        self.cancel_btn = QPushButton(QIcon.fromTheme("process-stop"), "Cancel build")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(lambda: self.proc and self.proc.cancel())
        self.jobs = QSpinBox(minimum=1, maximum=os.cpu_count() or 16, value=max(1, (os.cpu_count() or 4) - 2))
        self.in_ram = QCheckBox("Build in RAM (no SSD writes; needs ~6 GB free)")
        self.in_ram.setChecked(str(up.build_dir_default()).startswith("/dev/shm"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.setMaximumBlockCount(4000)
        self.log.setPlaceholderText("Build output appears here. Updating via pacman opens its own terminal window.")
        self.bar = QProgressBar()
        self.bar.setVisible(False)

        info = QGroupBox("Version")
        f = QFormLayout(info)
        f.addRow("Use:", self.choice)
        f.addRow("Selected binary:", self.using)
        f.addRow("Latest MAME release:", self.latest)
        f.addRow("System package:", self.pkg)
        f.addRow("", self.verdict)
        actions = QGroupBox("Update")
        a = QGridLayout(actions)
        a.addWidget(check, 0, 0)
        a.addWidget(self.pac_btn, 0, 1)
        a.addWidget(self.build_btn, 1, 0)
        a.addWidget(self.cancel_btn, 1, 1)
        opts = QHBoxLayout()
        opts.addWidget(QLabel("Build jobs:"))
        opts.addWidget(self.jobs)
        opts.addWidget(self.in_ram)
        opts.addStretch(1)
        a.addLayout(opts, 2, 0, 1, 2)
        if IS_WIN:  # no pacman / compiler: update by downloading MAME's official Windows chdman.exe
            self.pac_btn.setVisible(False)
            for w in (self.jobs, self.in_ram):
                w.setVisible(False)
            opts.itemAt(0).widget().setVisible(False)
            self.build_btn.setText("Download latest official chdman.exe…")
            self.build_btn.setToolTip("Downloads MAME's official Windows release from GitHub, checks it against "
                                      "MAME's published SHA-256, and keeps only chdman.exe.")
            self.cancel_btn.setText("Cancel download")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QLabel("<b>chdman</b>")
        lay.addWidget(head)
        note = QLabel("<small>MAME's tool for CHD files. All three apps use the one chosen here: ROM Verifier and "
                      "Renamer to check CHDs, ROM Optimizer to make and unpack them.</small>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(info)
        lay.addWidget(actions)
        lay.addWidget(self.bar)
        lay.addWidget(self.log, 3)
        lay.addStretch(1)                       # keeps the page together while the log is hidden
        self.log.setVisible(False)              # only while building or downloading
        self.refresh()
        self.latest.setText("not checked yet")
        self._asked = False

    def showEvent(self, ev):
        """Look for a newer chdman when this page is first opened - not at every start of the apps, and not at all
        when looking for updates is turned off (Settings → Appearance and updates)."""
        super().showEvent(ev)
        if not self._asked and get_config()["check_updates_at_launch"]:
            self._asked = True
            QTimer.singleShot(300, self.check)

    def refresh(self):
        cfg = get_config()
        self.choice.blockSignals(True)
        self.choice.clear()
        sysbin = find_tool("chdman")
        sv = ct.version(sysbin) if sysbin else None
        label = "Bundled" if (IS_WIN or FROZEN) else "System"
        self.choice.addItem(f"{label}: {sysbin or 'not installed'}" + (f"  (v{sv.number})" if sv else ""), "system")
        for tag, exe in up.built_versions():
            v = ct.version(str(exe))
            self.choice.addItem(f"Built by updater: {tag}" + (f"  (v{v.number})" if v else ""), str(exe))
        sel = cfg["chdman_path"] or "system"
        if sel != "system" and self.choice.findData(sel) < 0:
            self.choice.addItem(f"Custom: {sel}", sel)
        self.choice.addItem("Choose another chdman binary…", "__pick__")
        self.choice.setCurrentIndex(max(0, self.choice.findData(sel)))
        self.choice.blockSignals(False)
        exe = ct.chdman_bin()
        v = ct.version(exe) if exe else None
        self.using.setText(f"{exe or 'none'}" + (f" — {v.raw.replace('manager ', 'version ')}" if v else ""))
        self._verdict()

    def _choose(self, i):
        data = self.choice.itemData(i)
        cfg = get_config()
        if data == "__pick__":
            p, _ = QFileDialog.getOpenFileName(self, "Choose chdman binary", str(Path.home()))
            if not p or not ct.version(p):
                if p:
                    QMessageBox.warning(self, "Not chdman", f"{p} doesn't look like chdman.")
                self.refresh()
                return
            data = p
        cfg["chdman_path"] = data
        cfg.save()
        self.refresh()

    def check(self):
        self.latest.setText("checking…")

        def job(_w):
            rel = None
            err = ""
            try:
                rel = up.latest_release()
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
            return rel, err, up.package_info()

        w = Worker(job, parent=self)

        def done(res):
            rel, err, pkg = res
            self.release = rel
            self.latest.setText(f"{rel.number} ({rel.tag}, {rel.date})" if rel else f"could not check: {err}")
            if pkg.owner:
                self.pkg.setText(f"{pkg.owner} {pkg.installed} installed · {pkg.repo or '?'} in your pacman "
                                 f"database (as of your last sync)")
            else:
                self.pkg.setText("not managed by pacman")
            self.pac_btn.setEnabled(bool(pkg.owner))
            self._verdict()

        w.done.connect(done)
        w.start()
        self._check_worker = w

    def _verdict(self):
        exe = ct.chdman_bin()
        v = ct.version(exe) if exe else None
        rel = self.release
        if not v:
            self.verdict.setText("<span style='color:#d1452f'><b>chdman not found.</b></span> Update the system "
                                 "package or build it from source.")
        elif rel and v.key >= rel.key:
            self.verdict.setText(f"<span style='color:#2e9d53'><b>Up to date</b></span> — the selected chdman is "
                                 f"{v.number}, the latest MAME release is {rel.number}.")
        elif rel:
            self.verdict.setText(f"<span style='color:#d49a1b'><b>Update available:</b></span> {v.number} → "
                                 f"{rel.number}. Arch/CachyOS packages usually follow within days; building from "
                                 f"source gets it now.")
        else:
            self.verdict.setText("")

    def pacman_update(self):
        pkg = up.package_info().owner or "mame-tools"
        if not up.open_in_terminal(up.pacman_update_command(pkg)):
            QMessageBox.information(self, "Update", f"No terminal found. Run this yourself:\n\nsudo pacman -Syu {pkg}")

    def build(self):
        if not self.release:
            QMessageBox.information(self, "Build", "Check for updates first.")
            return
        tag = self.release.tag
        if any(t == tag for t, _ in up.built_versions()):
            if QMessageBox.question(self, "Build", f"{tag} is already built. Build it again?") != \
                    QMessageBox.StandardButton.Yes:
                return
        if IS_WIN:
            return self._download_windows(tag)
        root = Path("/dev/shm/romtools-build") if self.in_ram.isChecked() else Path.home() / ".cache/romtools/build"
        if QMessageBox.question(
                self, "Build chdman from source",
                f"Download the official MAME {self.release.number} source package (~160 MB, checked against MAME's published SHA-256) from github.com/mamedev/mame and build "
                f"chdman with {self.jobs.value()} jobs in {root}?\n\nThis takes a few minutes (about 2 on a 16-thread CPU) and uses a lot "
                f"of CPU. The build folder is deleted afterwards; only chdman is kept.") != \
                QMessageBox.StandardButton.Yes:
            return
        script = up.build_script(tag, root, self.jobs.value())
        self.log.clear()
        self.log.setVisible(True)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self.proc = ct.Process(["nice", "-n", "10", "bash", "-c", script], lambda s: self.worker.message.emit(s))
        self.worker = Worker(lambda w: self.proc.run(), parent=self)
        self.worker.message.connect(self._log_line)
        self.worker.done.connect(lambda rc: self._built(rc, tag))
        self.build_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.worker.start()

    def _download_windows(self, tag: str):
        if QMessageBox.question(self, "Download chdman", f"Download MAME {self.release.number}'s official Windows "
                                f"release (~90 MB) from github.com/mamedev/mame, check its SHA-256 and keep only "
                                f"chdman.exe?") != QMessageBox.StandardButton.Yes:
            return
        self.log.clear()
        self.log.setVisible(True)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)

        def job(w):
            try:
                up.install_official_windows(tag, w.message.emit, w.cancel)
                return 0
            except Exception as exc:  # noqa: BLE001
                w.message.emit(f"== Failed: {exc}")
                return 1

        self.worker = Worker(job, parent=self)
        self.proc = None
        self.cancel_btn.clicked.disconnect()
        self.cancel_btn.clicked.connect(lambda: self.worker and self.worker.cancel.set())
        self.worker.message.connect(self._log_line)
        self.worker.done.connect(lambda rc: self._built(rc, tag))
        self.build_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.worker.start()

    def _log_line(self, s: str):
        self.log.appendPlainText(s)

    def _built(self, rc, tag):
        self.bar.setVisible(False)
        self.build_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        exe = next((e for t, e in up.built_versions() if t == tag), None)
        if rc == 0 and exe:
            if QMessageBox.question(self, "chdman ready", f"chdman {tag} is ready:\n{exe}\n\nUse it from now on "
                                    f"(in all three tools)?") == QMessageBox.StandardButton.Yes:
                cfg = get_config()
                cfg["chdman_path"] = str(exe)
                cfg.save()
            self.refresh()
        else:
            QMessageBox.warning(self, "Build failed", "The build did not finish — see the log for details.")

    def busy(self) -> bool:
        """A build or download is running (Settings mustn't close under it)."""
        return bool(self.worker and self.worker.isRunning())
