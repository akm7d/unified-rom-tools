"""The top bar is the same in all three apps, and Settings is shared by them."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QToolBar, QToolButton  # noqa: E402

from romtools.config import get_config  # noqa: E402


@pytest.fixture(scope="module")
def windows():
    from romtools.gui.common import Worker, make_app
    make_app("test", "rom-verifier")
    from romtools.gui.converter import ConverterWindow
    from romtools.gui.renamer import RenamerWindow
    from romtools.gui.verifier import VerifierWindow
    wins = {"verifier": VerifierWindow(), "renamer": RenamerWindow(), "converter": ConverterWindow()}
    yield wins
    Worker.wait_all(10000)
    for w in wins.values():
        w.close()


def _ends(win):
    """(left part, right part) of a window's top bar: the app switcher's labels, and what comes after the spacer."""
    from romtools.gui.common import AppSwitcher, MainMenuButton
    tb = win.findChild(QToolBar, "main-toolbar")
    widgets = [tb.widgetForAction(a) for a in tb.actions()]
    switcher = widgets[0]
    assert isinstance(switcher, AppSwitcher)
    left = [b.text() for b in switcher.findChildren(QToolButton)]
    right = []
    for a, w in zip(tb.actions()[-2:], widgets[-2:]):
        right.append("☰" if isinstance(w, MainMenuButton) else a.text())
    return left, right, tb


def test_same_switcher_and_right_end_in_all_three(windows):
    seen = {m: _ends(w)[:2] for m, w in windows.items()}
    assert {tuple(l) for l, _r in seen.values()} == {("ROM Verifier", "ROM Renamer", "ROM Optimizer")}
    assert {tuple(r) for _l, r in seen.values()} == {("Settings", "☰")}


def test_current_app_is_pressed_and_the_bars_fit_a_laptop(windows):
    from romtools.gui.common import AppSwitcher
    for module, w in windows.items():
        sw = w.findChild(AppSwitcher)
        assert [m for m, b in sw.buttons.items() if b.isChecked()] == [module]
        assert _ends(w)[2].sizeHint().width() <= 1050, module


def test_shortcuts_still_work_from_menus(windows):
    def reachable(win):     # actions on the window itself or on its (always visible) top bar
        return {a.shortcut().toString() for a in win.actions() + win.findChild(QToolBar, "main-toolbar").actions()}
    assert {"F5", "Shift+F5", "Ctrl+O", "Ctrl+Shift+O", "Ctrl+,"} <= reachable(windows["verifier"])
    assert {"F5", "Ctrl+O", "Ctrl+Shift+O", "Ctrl+,"} <= reachable(windows["renamer"])
    assert "Ctrl+," in reachable(windows["converter"])


def test_settings_saves_for_all_apps_and_the_optimizer_takes_it_over(windows, tmp_path):
    from romtools.gui.settings import SettingsDialog
    keys = tmp_path / "prod.keys"
    keys.write_text("# made-up test file\n")
    lib = tmp_path / "roms"
    lib.mkdir()
    d = SettingsDialog(windows["converter"])
    d.library.setText(str(lib))
    d.keys.setText(str(keys))
    d.workers.setValue(3)
    d.cd_codec.setCurrentIndex(d.cd_codec.count() - 1)
    d.iso_as.setCurrentIndex(d.iso_as.findData("dvd"))
    d.procs.setValue(2)
    d.accept()
    cfg = get_config()
    assert cfg["library_root"] == str(lib) and cfg["switch_keys"] == str(keys) and cfg["workers"] == 3
    saved = cfg["window_state"]["converter_opts"]
    assert saved["iso_mode"] == "dvd" and saved["procs"] == 2
    batch = windows["converter"].batch
    windows["converter"].settings_changed()
    opts = batch.options()
    assert opts.iso_as == "dvd" and opts.processors == 2 and opts.switch_keys == str(keys)
    assert opts.cd_codec == saved["cd_codec"]
    windows["verifier"].settings_changed()
    assert windows["verifier"].picker.path() == lib


def test_settings_refuses_keys_that_dont_exist(windows, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from romtools.gui.settings import KEYS, SettingsDialog
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    before = get_config()["switch_keys"]
    d = SettingsDialog(windows["renamer"])
    d.keys.setText(str(tmp_path / "missing.keys"))
    d.accept()
    assert d.result() != SettingsDialog.DialogCode.Accepted and d.nav.currentRow() == KEYS
    assert get_config()["switch_keys"] == before
