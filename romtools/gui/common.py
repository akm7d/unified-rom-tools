"""Shared Qt pieces: app bootstrap, status colours, background workers, system list."""

from __future__ import annotations

import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton, QSizePolicy,
                               QStyle, QStyleFactory, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem, QWidget)

from .. import scanner as sc
from ..config import get_config
from ..datmanager import ensure_mapping, system_for
from ..systems import UNVERIFIABLE_HINT

STATUS_COLORS = {
    sc.VERIFIED: "#2e9d53",
    sc.MISNAMED: "#2f7fd1",
    sc.MISPLACED: "#4f63d2",
    sc.MODIFIED: "#1a9c9c",
    sc.PARTIAL: "#d49a1b",
    sc.BAD: "#d1452f",
    sc.UNKNOWN: "#8a6fc9",
    sc.IDENTIFIED: "#3a9a7a",
    sc.ATTENTION: "#e07b1f",
    sc.NODAT: "#7f8790",
    sc.ERROR: "#c2185b",
    sc.SKIPPED: "#7f8790",
}
STATUS_HELP = {
    sc.VERIFIED: "Hashes match the DAT and the name is correct",
    sc.MISNAMED: "Good dump, but the name differs from the DAT (fix it in ROM Renamer)",
    sc.MISPLACED: "Good dump of another system's game: its data says it belongs in a different system folder (sort it "
                  "with ROM Renamer)",
    sc.MODIFIED: "Tagged as a hack, translation, undub or other modified ROM - expected not to match the DAT "
                 "(right-click → Mark as… to change); also trimmed dumps and dumps with extra bytes",
    sc.PARTIAL: "Some tracks/files match, others don't",
    sc.BAD: "The name is in the DAT but the data differs: bad dump, hack, trimmed or modified; or a console package that "
            "failed its integrity check",
    sc.UNKNOWN: "Not in any of your DATs (hacks, translations, homebrew); the Notes say which system its own header names",
    sc.IDENTIFIED: "Console package (PS4 PKG, Switch NSP/XCI, Wii U) identified from its own data - no DAT exists for these",
    sc.ATTENTION: "Console package with a problem: an update or DLC without its game, DLC for another region, a "
                  "duplicate or an older update",
    sc.NODAT: "No DAT loaded for this system - get one in Settings → DATs",
    sc.ERROR: "Could not read the file",
    sc.SKIPPED: "Folders and non-game files are not checked",
}


def make_app(name: str, icon: str) -> QApplication:
    QGuiApplication.setDesktopFileName(name.lower().replace(" ", "-"))
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(name)
    app.setOrganizationName("romtools")
    app.aboutToQuit.connect(Worker.wait_all)  # never destroy a running thread (Qt aborts the process)
    ic = QIcon.fromTheme(icon)
    if ic.isNull():
        from ..compat import resource_dir
        ic = QIcon(str(resource_dir() / "icons" / f"{icon}.svg"))
    app.setWindowIcon(ic)
    # Use the desktop's native style (Breeze on KDE, Adwaita-like on GNOME); fall back to Fusion.
    if app.style().objectName().lower() in ("windows", ""):
        app.setStyle(QStyleFactory.create("Fusion"))
    apply_theme(current_theme())
    return app


# ---------------------------------------------------------------- appearance

THEMES = {"system": "Follow system", "dark": "Dark", "light": "Light"}
_native: dict = {}


def default_theme() -> str:
    from ..compat import IS_WIN
    return "dark" if IS_WIN else "system"


def current_theme() -> str:
    t = get_config()["theme"] or default_theme()
    return t if t in THEMES else default_theme()


def _captured_palette() -> QPalette | None:
    """The desktop colour scheme captured by packaging/capture_theme.py (shipped as theme/dark-palette.json)."""
    import json
    from ..compat import FROZEN, resource_dir
    path = resource_dir() / ("theme" if FROZEN else "packaging/theme") / "dark-palette.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    p = QPalette()
    for gname, roles in data.get("colours", {}).items():
        group = getattr(QPalette.ColorGroup, gname, None)
        for rname, col in roles.items():
            role = getattr(QPalette.ColorRole, rname, None)
            if group is not None and role is not None:
                p.setColor(group, role, QColor(col))
    return p if p.color(QPalette.ColorRole.Window).lightness() < 128 else None


def dark_palette() -> QPalette:
    captured = _captured_palette()
    if captured is not None:
        return captured
    p = QPalette()
    c = {
        QPalette.ColorRole.Window: "#202124", QPalette.ColorRole.WindowText: "#e8eaed",
        QPalette.ColorRole.Base: "#17181a", QPalette.ColorRole.AlternateBase: "#232427",
        QPalette.ColorRole.Text: "#e8eaed", QPalette.ColorRole.Button: "#2b2d31",
        QPalette.ColorRole.ButtonText: "#e8eaed", QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: "#2b2d31", QPalette.ColorRole.ToolTipText: "#e8eaed",
        QPalette.ColorRole.Highlight: "#2f7fd1", QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: "#6ab0ff", QPalette.ColorRole.LinkVisited: "#b39ddb",
        QPalette.ColorRole.PlaceholderText: "#8a8f98", QPalette.ColorRole.Light: "#3a3c41",
        QPalette.ColorRole.Midlight: "#313338", QPalette.ColorRole.Mid: "#26282b",
        QPalette.ColorRole.Dark: "#141517", QPalette.ColorRole.Shadow: "#000000",
    }
    for role, col in c.items():
        p.setColor(role, QColor(col))
    for role, col in ((QPalette.ColorRole.WindowText, "#6f737a"), (QPalette.ColorRole.Text, "#6f737a"),
                      (QPalette.ColorRole.ButtonText, "#6f737a"), (QPalette.ColorRole.Base, "#1c1d20"),
                      (QPalette.ColorRole.Button, "#242528"), (QPalette.ColorRole.Highlight, "#3a3c41")):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(col))
    return p


def apply_theme(theme: str) -> None:
    """dark / light: Fusion style with an explicit palette (works the same on every OS, Wine included).
    system: the desktop's own style and colours. Windows title bars follow via Qt's colour-scheme hint."""
    app = QApplication.instance()
    if app is None:
        return
    if not _native:
        _native["style"] = app.style().name()
        _native["palette"] = QPalette(app.palette())
    hints = app.styleHints()
    scheme = getattr(Qt, "ColorScheme", None)
    if theme == "dark":
        app.setStyle(QStyleFactory.create("Fusion"))
        app.setPalette(dark_palette())
        if scheme and hasattr(hints, "setColorScheme"):
            hints.setColorScheme(scheme.Dark)
    elif theme == "light":
        app.setStyle(QStyleFactory.create("Fusion"))
        app.setPalette(app.style().standardPalette())
        if scheme and hasattr(hints, "setColorScheme"):
            hints.setColorScheme(scheme.Light)
    else:
        if hasattr(hints, "unsetColorScheme"):
            hints.unsetColorScheme()
        app.setStyle(QStyleFactory.create(_native["style"]) or QStyleFactory.create("Fusion"))
        app.setPalette(_native["palette"])


def is_dark() -> bool:
    pal = QApplication.palette()
    return pal.color(QPalette.ColorRole.Window).lightness() < 128


def human(n: int) -> str:
    f = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if f < 1024 or unit == "TiB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return str(n)


def error_box(parent, title: str, exc: BaseException | str) -> None:
    QMessageBox.critical(parent, title, str(exc))


class Worker(QThread):
    """Run a callable off the GUI thread. The callable receives this worker (for cancel/progress)."""
    progress = Signal(int, int, str, float)
    message = Signal(str)
    failed = Signal(str)
    done = Signal(object)

    live: set = set()   # running workers, so the app can wait for them before exiting

    def __init__(self, fn, *args, parent=None):
        super().__init__(parent)
        self.fn, self.args = fn, args
        self.cancel = threading.Event()
        Worker.live.add(self)
        self.finished.connect(lambda: Worker.live.discard(self))

    @staticmethod
    def wait_all(timeout_ms: int = 8000) -> None:
        for w in list(Worker.live):
            w.cancel.set()
        for w in list(Worker.live):
            if w.isRunning():
                w.wait(timeout_ms)
        if any(w.isRunning() for w in list(Worker.live)):
            # something that can't be interrupted (a network share that hangs): end here, quietly. Tearing Qt down under a
            # running thread would abort the program with a crash report.
            import os
            sys.stdout and sys.stdout.flush()
            os._exit(0)

    def run(self):
        try:
            self.done.emit(self.fn(self, *self.args))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.failed.emit(f"{exc.__class__.__name__}: {exc}")


class SystemList(QTreeWidget):
    """Checkable list of the library's system folders, with their DAT status."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderLabels(["System folder", "DAT"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.header().setStretchLastSection(True)
        self.root = Path()

    def load(self, root: Path) -> None:
        from .. import library
        self.root = root
        cfg = get_config()
        folders, others, loose = library.split(cfg, root)
        ensure_mapping(cfg, folders)
        checked = set(cfg["window_state"].get("checked_systems", folders + [library.OTHER]))
        self.clear()
        if others or loose:
            label, dat_text = library.other_label(cfg, root)
            it = QTreeWidgetItem([label, dat_text])
            it.setData(0, Qt.ItemDataRole.UserRole, library.OTHER)
            it.setIcon(0, QIcon.fromTheme("folder-open"))
            parts = []
            if loose:
                parts.append(f"{len(loose)} file(s) directly in this folder")
            if others:
                parts.append(f"{len(others)} other folder(s): " + ", ".join(o.name for o in others[:8])
                             + (" …" if len(others) > 8 else ""))
            tip = ("ROMs and archives that aren't inside a system folder. No system needs to be picked: each "
                   "file is identified against all your downloaded DATs.\n\n" + "\n".join(parts))
            it.setToolTip(0, tip)
            it.setToolTip(1, tip)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if (library.OTHER in checked or not folders)
                             else Qt.CheckState.Unchecked)
            self.addTopLevelItem(it)
        for f in folders:
            s = cfg.system(f)
            sysdef = system_for(cfg, f)
            dats = [d for d in s["dats"] if Path(d).is_file()]
            if sysdef and sysdef.source == "package":
                on = s.get("read_packages", True) is not False
                label, icon = ("package data" if on else "package data: off"), "dialog-information"
            elif dats:
                # the short system name ("Game Boy Color"), not the DAT file name that all start "Nintendo - …"
                label = sysdef.name if sysdef else ", ".join(Path(d).stem for d in dats)
                if len(dats) > 1:
                    label += f" + {len(dats) - 1} more DAT(s)"
                icon = "emblem-ok-symbolic"
            elif f in UNVERIFIABLE_HINT:
                label, icon = "no public DAT", "dialog-information"
            elif sysdef:
                label, icon = f"not downloaded ({sysdef.name})", "dialog-warning"
            else:
                label, icon = "no system mapped", "dialog-warning"
            it = QTreeWidgetItem([f, label])
            it.setData(0, Qt.ItemDataRole.UserRole, f)
            it.setIcon(1, QIcon.fromTheme(icon))
            tip = UNVERIFIABLE_HINT.get(f, "") or "\n".join(Path(d).name for d in dats)
            it.setToolTip(1, tip or label)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if f in checked else Qt.CheckState.Unchecked)
            if not dats and not (sysdef and sysdef.source == "package"):
                it.setForeground(1, QColor("#9a7b2f" if not is_dark() else "#e0b050"))
            self.addTopLevelItem(it)
        self.resizeColumnToContents(0)

    def checked(self) -> list[str]:
        """Keys of the ticked rows: system folder names, or library.OTHER."""
        out = []
        for i in range(self.topLevelItemCount()):
            it = self.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                out.append(it.data(0, Qt.ItemDataRole.UserRole) or it.text(0))
        return out

    def set_all(self, on: bool) -> None:
        for i in range(self.topLevelItemCount()):
            self.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def remember(self) -> None:
        cfg = get_config()
        cfg["window_state"]["checked_systems"] = self.checked()
        cfg.save()


def restore_geometry(win, key: str) -> None:
    s = QSettings("romtools", key)
    g = s.value("geometry")
    if g is not None:
        win.restoreGeometry(g)
    st = s.value("state")
    if st is not None and hasattr(win, "restoreState"):
        win.restoreState(st)


def save_geometry(win, key: str) -> None:
    s = QSettings("romtools", key)
    s.setValue("geometry", win.saveGeometry())
    if hasattr(win, "saveState"):
        s.setValue("state", win.saveState())



# ---------------------------------------------------------------- updates (romtools itself)

def startup_update_check(win, module: str) -> None:
    """Called once a window is shown: quietly check for a newer release (if enabled and not checked recently)."""
    from PySide6.QtCore import QTimer
    from .. import selfupdate as su
    if su.GITHUB_REPO and su.due(get_config()):
        QTimer.singleShot(2500, lambda: check_updates(win, module, False))


def check_updates(win, module: str, manual: bool) -> None:
    """Look for a newer release in the background. ``manual``: also report "up to date" and errors."""
    from .. import __version__
    from .. import selfupdate as su
    if getattr(win, "_update_busy", False):         # one check / update at a time
        win._update_manual = getattr(win, "_update_manual", False) or manual
        return
    win._update_busy, win._update_manual = True, manual

    def job(_w):
        return su.latest()

    def done(rel):
        manual = win._update_manual
        cfg = get_config()
        su.mark_checked(cfg)
        skipped = cfg["window_state"].get("update_skip_version", "")
        if not su.newer(rel.version):
            if manual:
                QMessageBox.information(win, "Updates", f"romtools {__version__} is the newest version.")
            win._update_busy = False
            return
        if not manual and rel.version == skipped:
            win._update_busy = False
            return
        if not _offer(win, module, rel):
            win._update_busy = False

    def failed(err):
        su.mark_checked(get_config())
        win._update_busy = False
        if win._update_manual:
            QMessageBox.warning(win, "Updates", f"Couldn't check for updates:\n{err.split(': ', 1)[-1]}")

    w = Worker(job, parent=win)
    w.done.connect(done)
    w.failed.connect(failed)
    win._update_worker = w
    w.start()


def _offer(win, module: str, rel) -> bool:
    """Ask, and start updating if wanted. True while an update is running."""
    from PySide6.QtWidgets import QProgressDialog
    from .. import __version__
    from .. import selfupdate as su
    kind = su.install_kind()
    box = QMessageBox(QMessageBox.Icon.Information, "Update available",
                      f"<b>romtools {rel.version}</b> is available (you have {__version__}).", parent=win)
    how = {"build": "It's downloaded, checked against its signed checksum and unpacked next to this folder; "
                    "your settings and DATs come along, and this version stays where it is.",
           "git": "Your copy is updated with git (git pull), then the bundled tools are fetched again.",
           "source": "This copy has no git history: open the release page to download it."}[kind]
    box.setInformativeText(how)
    if rel.notes:
        box.setDetailedText(rel.notes)
    upd = box.addButton("Update Now" if kind != "source" else "Open Release Page", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    skip = box.addButton("Skip This Version", QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(upd)
    box.exec()
    clicked = box.clickedButton()
    if clicked is skip:
        cfg = get_config()
        cfg["window_state"]["update_skip_version"] = rel.version
        cfg.save()
        return False
    if clicked is later or clicked is None:
        return False
    if kind == "source":
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(rel.page))
        return False
    dlg = QProgressDialog("Starting…", None, 0, 1000, win)
    dlg.setWindowTitle(f"Updating to {rel.version}")
    dlg.setMinimumDuration(0)
    dlg.setValue(0)

    def job(wk):
        def progress(s, f):
            if wk.cancel.is_set() and f < 1:        # the window was closed: stop and leave nothing behind
                raise su.UpdateError("stopped")
            wk.progress.emit(int(f * 1000), 1000, s, f)
        return su.apply(rel, progress)

    w = Worker(job, parent=win)
    w.progress.connect(lambda d, _t, s, _f: (dlg.setLabelText(s), dlg.setValue(d)))

    def finished(res):
        dlg.close()
        win._update_busy = False
        folder, msg = res
        if QMessageBox.question(win, "Updated", msg + "\n\nRestart now with the new version?") != \
                QMessageBox.StandardButton.Yes:
            return
        from ..compat import launch_app, start_app
        if not win.close():                         # something is running and shouldn't be stopped
            return
        if getattr(win, "_instance", None):         # the new version must open its own window, not find this one
            win._instance.close()
        try:
            if folder is not None:
                try:
                    su.carry_over(folder)           # what the window saved while closing
                finally:
                    start_app(su.launcher(folder, module), folder)
            else:
                launch_app(module)
        except OSError as exc:
            QMessageBox.warning(None, "Updated", f"The new version couldn't be started, or not all of its settings could be "
                                                 f"copied:\n{exc}")

    def failed(err):
        dlg.close()
        win._update_busy = False
        QMessageBox.warning(win, "Update failed", err.split(": ", 1)[-1] + "\n\nNothing was changed.")

    w.done.connect(finished)
    w.failed.connect(failed)
    win._update_worker = w
    w.start()
    return True


def show_credits(parent) -> None:
    """The bundled CREDITS.md (tools, libraries, databases, the AI note) in a window."""
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout
    from ..compat import app_dir, resource_dir
    text = next((p.read_text(encoding="utf-8") for p in (resource_dir() / "CREDITS.md", app_dir() / "CREDITS.md")
                 if p.is_file()), "CREDITS.md is missing from this copy - see the project page on GitHub.")
    dlg = QDialog(parent)
    dlg.setWindowTitle("Credits - Unified Rom Tools")
    dlg.resize(900, 640)
    view = QTextBrowser()
    view.setOpenExternalLinks(True)
    view.setMarkdown(text)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    bb.rejected.connect(dlg.reject)
    lay = QVBoxLayout(dlg)
    lay.addWidget(view)
    lay.addWidget(bb)
    dlg.exec()


APPS = (("verifier", "ROM Verifier", "rom-verifier"), ("renamer", "ROM Renamer", "rom-renamer"),
        ("converter", "ROM Workshop", "rom-workshop"))


def _launch(win, module: str, name: str) -> None:
    from ..compat import launch_app
    from .instance import activate
    if activate(module):                # open already: brought to the front, nothing new is started
        return
    try:
        launch_app(module)
    except OSError as exc:
        QMessageBox.warning(win, f"Open {name}", f"{name} couldn't be started:\n{exc}")


# ---------------------------------------------------------------- the top bar, the same in all three apps
#   [ROM Verifier | ROM Renamer | ROM Workshop]  this app's own actions …………  [Settings] [☰]

def _about(win) -> None:
    from .. import __version__
    from .. import selfupdate as su
    where = f"<br>Updates: <a href='https://github.com/{su.GITHUB_REPO}/releases'>github.com/{su.GITHUB_REPO}" \
            f"</a>" if su.GITHUB_REPO else ""
    QMessageBox.about(win, "About Unified Rom Tools",
                      f"<b>Unified Rom Tools (URT) {__version__}</b><br>ROM Verifier, ROM Renamer and ROM "
                      f"Workshop.<br>Free software under the GNU GPL v3.0, without any warranty.{where}"
                      f"<br><br><b>Written by AI:</b> this software was written by Claude, an AI model made by "
                      f"Anthropic, directed and tested by its maintainer. Keep backups of anything you can't "
                      f"replace and check previews before applying changes.<br><br>Built on many open-source "
                      f"tools and databases: ☰ ▸ <i>Credits</i>.")


class AppSwitcher(QWidget):
    """The three apps side by side; the one this window is stays pressed, the others start it."""

    def __init__(self, win, current: str):
        super().__init__(win)
        from ..compat import resource_dir
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.buttons = {}
        for module, name, icon in APPS:
            b = QToolButton(self)
            b.setText(name)
            b.setIcon(QIcon.fromTheme(icon, QIcon(str(resource_dir() / "icons" / f"{icon}.svg"))))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)    # like the other top-bar buttons (no focus frame at start)
            b.setAutoRaise(module != current)
            if module == current:
                b.setChecked(True)
                b.setToolTip(f"You're in {name}")
                b.clicked.connect(lambda _=False, b=b: b.setChecked(True))
            else:
                b.setToolTip(f"Open {name} (in its own window)")
                b.clicked.connect(lambda _=False, b=b, m=module, n=name: (b.setChecked(False), _launch(win, m, n)))
            lay.addWidget(b)
            self.buttons[module] = b


class MainMenuButton(QToolButton):
    """☰: the app's rarely used extras (``extra``), then updates, about, credits."""

    def __init__(self, win, module: str, extra: list | None = None):
        super().__init__(win)
        from .. import __version__
        self.setIcon(QIcon.fromTheme("application-menu", QIcon.fromTheme("open-menu")))
        self.setText("☰")
        self.setAccessibleName("Menu")
        self.setToolTip(f"Unified Rom Tools {__version__}: updates, about, credits")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        for a in extra or []:
            menu.addAction(a)
        if extra:
            menu.addSeparator()
        menu.addAction(QIcon.fromTheme("system-software-update"), "Check for Updates Now",
                       lambda: check_updates(win, module, True))
        menu.addSeparator()
        menu.addAction(QIcon.fromTheme("help-about"), f"About Unified Rom Tools {__version__}", lambda: _about(win))
        menu.addAction(QIcon.fromTheme("help-contents"), "Credits (Tools, Libraries, Databases)",
                       lambda: show_credits(win))
        self.setMenu(menu)


def menu_button(win, text: str, icon: str, tip: str, actions: list) -> QToolButton:
    """A top-bar button with a dropdown. ``actions``: QActions, or None for a separator. Their shortcuts work without
    opening the menu."""
    b = QToolButton(win)
    b.setText(text)
    b.setIcon(QIcon.fromTheme(icon))
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setToolTip(tip)
    m = QMenu(b)
    m.setToolTipsVisible(True)
    for a in actions:
        m.addSeparator() if a is None else m.addAction(a)
    win.addActions([a for a in actions if a is not None])
    b.setMenu(m)
    return b


def build_top_bar(win, module: str, middle: list, menu_extra: list | None = None) -> QToolBar:
    """The top bar every app shares. ``middle``: this app's own actions (QAction or a widget); ``menu_extra``: actions
    for the top of the ☰ menu."""
    from .settings import open_settings
    tb = QToolBar("Main")
    tb.setObjectName("main-toolbar")
    tb.setMovable(False)
    tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    win.addToolBar(tb)
    tb.addWidget(AppSwitcher(win, module))
    if middle:
        tb.addSeparator()
    for item in middle:
        tb.addAction(item) if isinstance(item, QAction) else tb.addWidget(item)
    spacer = QWidget()
    spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    tb.addWidget(spacer)
    win.act_settings = QAction(QIcon.fromTheme("configure", QIcon.fromTheme("preferences-system")), "Settings", win)
    win.act_settings.setShortcut(QKeySequence("Ctrl+,"))
    win.act_settings.setToolTip("Settings for all three apps: library, DATs, Switch keys, performance, conversion, "
                                "theme (Ctrl+,)")
    win.act_settings.triggered.connect(lambda: open_settings(win))
    tb.addAction(win.act_settings)
    tb.addWidget(MainMenuButton(win, module, menu_extra))
    win.addActions(menu_extra or [])
    win._settings_watcher = SettingsWatcher(win)
    return tb


class LibraryLine(QWidget):
    """The library folder, shown on the left of ROM Verifier and ROM Renamer. It's chosen in Settings."""
    changed = Signal(str)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        from PySide6.QtWidgets import QVBoxLayout
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.label = QLabel()                   # the whole path, wrapped at its "/" when the panel is narrow
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        btn = QPushButton("Change…")
        btn.setToolTip("Choose the library folder in Settings (used by all three apps)")
        btn.clicked.connect(self._change)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(btn)
        lay.addWidget(self.label)
        lay.addLayout(row)
        self._path = ""
        self.set_path(get_config()["library_root"] or "")

    def set_path(self, p: str) -> None:
        import html as _html
        self._path = p
        missing = p and not Path(p).expanduser().is_dir()
        # an invisible break after each separator lets a long path wrap there instead of stretching the panel
        shown = _html.escape(p).replace("/", "/\u200b").replace("\\", "\\\u200b") if p else "(none chosen)"
        self.label.setText(shown + (" <span style='color:#d1452f'>(not found)</span>" if missing else ""))
        self.label.setToolTip(p + ("\nThis folder can't be found right now (a network share that isn't connected?)"
                                   if missing else ""))

    def path_str(self) -> str:
        return self._path

    def path(self) -> Path:
        return Path(self._path).expanduser()

    def _change(self):
        from .settings import LIBRARY, open_settings
        open_settings(self.win, LIBRARY)

    def sync(self) -> None:
        """After Settings: take over a new library folder."""
        new = get_config()["library_root"] or ""
        if new != self._path:
            self.set_path(new)
            self.changed.emit(new)
        else:
            self.set_path(new)


# settings that, when another app changes them, a window has to take over (see SettingsWatcher)
_WATCHED = ("library_root", "switch_keys", "title_keys", "temp_mode", "workers", "chd_workers", "tmp_dir", "systems",
            "theme")
_WATCHED_OPTS = ("cd_codec", "dvd_codec", "custom_codec", "hunk", "iso_mode", "procs")


def _watched(cfg) -> tuple:
    opts = cfg["window_state"].get("converter_opts") or {}
    return tuple(repr(cfg[k]) for k in _WATCHED) + tuple(repr(opts.get(k)) for k in _WATCHED_OPTS)


class SettingsWatcher(QObject):
    """Settings are shared by all three apps: when a window comes to the front, it takes over what was changed in
    another app meanwhile (library, DATs, keys, performance, conversion, theme)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        win.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if obj is self.win and ev.type() == QEvent.Type.WindowActivate:
            cfg = get_config()
            before = _watched(cfg)
            if cfg.refresh() and _watched(cfg) != before:
                if repr(cfg["theme"]) != before[_WATCHED.index("theme")]:
                    apply_theme(current_theme())
                if hasattr(self.win, "settings_changed"):
                    self.win.settings_changed()
        return False


# ---------------------------------------------------------------- telling you a long task is done

LONG_TASK = 60      # seconds: shorter tasks only update the window (you're probably still watching)


class ResultBanner(QFrame):
    """A strip across the top of a list saying how the last task ended: green (fine), amber (something needs a look,
    with a button to it), grey (stopped). Stays until closed or the next task starts."""

    COLORS = {   # state: (light background, border, text), (dark background, border, text)
        "ok": (("#e6f4ea", "#2e9d53", "#1e6b38"), ("#17301f", "#2e9d53", "#9fdcb0")),
        "warn": (("#fdf3e1", "#d49a1b", "#7a5408"), ("#3a2e14", "#d49a1b", "#f2cf86")),
        "stop": (("#eef0f2", "#7f8790", "#3d4349"), ("#25292d", "#7f8790", "#c3c8cd")),
    }
    ICONS = {"ok": ("dialog-ok-apply", "✔"), "warn": ("dialog-warning", "⚠"), "stop": ("media-playback-stop", "■")}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("result-banner")
        self.icon = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.button = QPushButton()
        self.button.setVisible(False)
        self._action = None
        self.button.clicked.connect(lambda: self._action and self._action())
        close = QToolButton()
        close.setText("×")
        close.setAutoRaise(True)
        close.setToolTip("Close")
        close.setAccessibleName("Close")
        close.clicked.connect(self.clear)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 6, 6)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.button)
        lay.addWidget(close)
        self.state = ""
        self.setVisible(False)

    def show_result(self, state: str, summary: str, details: str = "", action=None) -> None:
        """``action``: (button text, function) or None."""
        import html as _html
        self.state = state
        bg, border, fg = self.COLORS[state][1 if is_dark() else 0]
        self.setStyleSheet(f"QFrame#result-banner {{ background: {bg}; border: 1px solid {border}; border-radius: 6px; }}"
                           f"QFrame#result-banner QLabel {{ color: {fg}; background: transparent; }}")
        name, glyph = self.ICONS[state]
        if QIcon.hasThemeIcon(name):                # the desktop's icon (KDE, GNOME …)
            self.icon.setPixmap(QIcon.fromTheme(name).pixmap(20, 20))
        else:                                       # no icon theme (Windows): a symbol in the banner's colour
            self.icon.setText(f"<span style='font-size:15px'>{glyph}</span>")
        # paragraphs become sentences on one line
        parts = [" ".join(par.split()) for par in details.split("\n\n") if par.strip()]
        rest = " ".join(p if p[-1] in ".!?…:" else p + "." for p in parts)
        self.text.setText(f"<b>{_html.escape(summary)}</b>" + (f" {_html.escape(rest)}" if rest else ""))
        self._action = action[1] if action else None
        self.button.setText(action[0] if action else "")
        self.button.setVisible(bool(action))
        self.setVisible(True)

    def clear(self) -> None:
        self.state = ""
        self.setVisible(False)


def task_finished(win, title: str, summary: str, started: float, details: str = "", action=None,
                  popup: bool = True, banner: "ResultBanner | None" = None, state: str = "ok") -> None:
    """A task ended. ``banner`` (if given) always shows the result; the taskbar entry asks for attention; a task that
    took over a minute also plays a sound and shows a summary window (each can be turned off in Settings → General).
    ``action``: (button text, function), e.g. ("Show Problems", …); ``state``: ok / warn / stop; ``popup``: False
    when the caller shows its own window."""
    if banner is not None:
        banner.show_result(state, summary, details, action)
    QApplication.alert(win)
    if time.monotonic() - started < LONG_TASK:
        return
    cfg = get_config()
    if cfg["notify_sound"]:
        from ..compat import play_done_sound
        if not play_done_sound():
            QApplication.beep()
    if not (popup and cfg["notify_popup"]):
        return
    box = QMessageBox(QMessageBox.Icon.Warning if state == "warn" else QMessageBox.Icon.Information, title, summary,
                      parent=win)
    if details:
        box.setInformativeText(details)
    box.addButton(QMessageBox.StandardButton.Ok)
    if action:
        b = box.addButton(action[0], QMessageBox.ButtonRole.ActionRole)
        b.clicked.connect(action[1])
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.setModal(False)                 # the window behind stays usable
    box.show()
    win._finished_box = box
