"""The top bar is the same in all three apps, and Settings is shared by them."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QToolBar, QToolButton  # noqa: E402

from romtools.config import get_config  # noqa: E402


@pytest.fixture(autouse=True)
def no_blocking_dialogs(monkeypatch):
    """A message box nobody answers would hang the tests: fail instead (tests that expect one replace this)."""
    from PySide6.QtWidgets import QMessageBox

    def unexpected(*a, **k):
        raise AssertionError(f"unexpected dialog: {a[1:3]}")
    for name in ("question", "warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, unexpected)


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
    assert {tuple(l) for l, _r in seen.values()} == {("ROM Verifier", "ROM Renamer", "ROM Workshop")}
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


def test_settings_saves_for_all_apps_and_the_workshop_takes_it_over(windows, tmp_path):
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


def test_settings_asks_before_saving_new_keys_it_cant_find(windows, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from romtools.gui.settings import KEYS, SettingsDialog
    answers, asked = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: (asked.append(a[2]), answers.pop(0))[1])
    before = get_config()["switch_keys"]
    missing = str(tmp_path / "missing.keys")
    d = SettingsDialog(windows["renamer"])
    d.keys.setText(missing)
    d.accept()                                           # "Save anyway?" No: nothing saved, the keys page shown
    assert d.result() != SettingsDialog.DialogCode.Accepted and d.nav.currentRow() == KEYS
    assert get_config()["switch_keys"] == before
    d.accept()                                           # Yes: saved (the share may just not be mounted)
    assert d.result() == SettingsDialog.DialogCode.Accepted and get_config()["switch_keys"] == missing
    assert len(asked) == 2 and "missing.keys" in asked[0]


def test_unreachable_keys_and_library_are_kept_when_something_else_is_changed(windows, tmp_path):
    """A NAS that isn't mounted: Settings must neither empty the saved paths nor refuse to save."""
    from romtools.gui.settings import SettingsDialog
    cfg = get_config()
    gone = str(tmp_path / "share" / "prod.keys")
    cfg["switch_keys"], cfg["library_root"] = gone, str(tmp_path / "share" / "roms")
    cfg.save()
    d = SettingsDialog(windows["verifier"])
    assert d.keys.text() == gone
    d.theme.setCurrentIndex(d.theme.findData("light"))
    d.accept()
    assert d.result() == SettingsDialog.DialogCode.Accepted
    assert cfg["switch_keys"] == gone and cfg["library_root"] == str(tmp_path / "share" / "roms")


def test_esc_on_the_dats_page_closes_settings(windows):
    QTest = pytest.importorskip("PySide6.QtTest").QTest
    from PySide6.QtCore import Qt
    from romtools.gui.settings import DATS, SettingsDialog
    d = SettingsDialog(windows["verifier"], DATS)
    d.show()
    assert d._dats is not None
    QTest.keyClick(d._dats.table, Qt.Key.Key_Escape)
    assert not d.isVisible() and d.result() == SettingsDialog.DialogCode.Rejected
    assert not d._dats.isHidden()             # the page itself wasn't hidden


def test_settings_changed_in_another_app_reach_this_one(windows, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from romtools import config
    cfg = get_config()
    cfg["window_state"]["mine_unsaved"] = 1                 # changed here, not saved yet: must stay
    other = config.Config()                                  # another app's copy of the settings
    other["switch_keys"] = str(tmp_path / "new.keys")
    other.save()
    called = []
    monkeypatch.setattr(type(windows["renamer"]), "settings_changed", lambda self: called.append(self), raising=False)
    QApplication.sendEvent(windows["renamer"], QEvent(QEvent.Type.WindowActivate))
    assert cfg["switch_keys"] == str(tmp_path / "new.keys") and cfg["window_state"]["mine_unsaved"] == 1
    assert called == [windows["renamer"]]
    called.clear()
    QApplication.sendEvent(windows["renamer"], QEvent(QEvent.Type.WindowActivate))
    assert called == []                                      # nothing new: nothing to take over


def test_workshop_has_no_chdman_tab_and_settings_has_a_chdman_page(windows, monkeypatch):
    from romtools.gui.settings import CHDMAN, SettingsDialog
    tabs = windows["converter"].tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Convert && Extract", "ROM Storage Advisor",
                                                              "Patches && Translations"]
    get_config()["check_updates_at_launch"] = False          # no network in tests
    d = SettingsDialog(windows["verifier"], CHDMAN)
    page = d._chdman
    assert page is not None and page.choice.count() >= 2      # the bundled / system one, and "Choose another…"
    assert page.using.text()                                   # the chdman in use is shown

    class Running:
        def isRunning(self):
            return True
    page.worker = Running()                                    # a build is going on: Settings stays open
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", lambda *a, **k: None)
    d.show()
    d.reject()
    assert d.isVisible() and d.nav.currentRow() == CHDMAN      # still open, showing the build
    page.worker = None
    d.reject()
    assert not d.isVisible()


def _middle(win):
    """The labels between the app switcher and the spacer."""
    tb = win.findChild(QToolBar, "main-toolbar")
    out = []
    for a in tb.actions()[1:]:
        w = tb.widgetForAction(a)
        if a.isSeparator():
            continue
        if w is not None and not isinstance(w, QToolButton):
            break                                   # the spacer
        out.append(w.text() if isinstance(w, QToolButton) and w.defaultAction() is None else a.text() or w.text())
    return out


def test_buttons_say_what_they_do(windows):
    assert _middle(windows["verifier"]) == ["Scan Library", "Check Files…", "Stop", "Library Checks", "Fix CHD Types…"]
    assert _middle(windows["renamer"]) == ["Scan Library for Renames", "Rename Specific Files…", "Stop", "Rename Now…", "Rename History…"]
    from romtools.gui.common import MainMenuButton
    menu = windows["verifier"].findChild(MainMenuButton).menu()
    assert [a.text() for a in menu.actions()][0] == "Export Report…"
    assert not windows["verifier"].act_fix.isEnabled()      # nothing to fix before a scan found something


def test_long_tasks_end_with_a_sound_and_a_summary(windows, monkeypatch):
    import time
    from romtools import compat
    from romtools.gui import common
    sounds = []
    monkeypatch.setattr(compat, "play_done_sound", lambda: sounds.append(1) or True)
    win, cfg = windows["verifier"], get_config()
    cfg["notify_popup"] = cfg["notify_sound"] = True
    common.task_finished(win, "Scan", "Scan finished in 5 s.", time.monotonic() - 5)
    assert not sounds and getattr(win, "_finished_box", None) is None          # short: only the taskbar
    shown = []
    common.task_finished(win, "Scan", "Scan finished in 2.0 min.", time.monotonic() - 120, details="3 bad dump",
                         action=("Show Problems", lambda: shown.append(1)))
    box = win._finished_box
    assert sounds == [1] and box.isVisible() and not box.isModal() and box.informativeText() == "3 bad dump"
    next(b for b in box.buttons() if b.text() == "Show Problems").click()
    assert shown == [1]
    win._finished_box = None
    cfg["notify_popup"] = cfg["notify_sound"] = False
    common.task_finished(win, "Scan", "Scan finished in 2.0 min.", time.monotonic() - 120)
    assert sounds == [1] and win._finished_box is None                          # both turned off in Settings
    cfg["notify_popup"] = cfg["notify_sound"] = True


def test_show_problems_filters_the_list(windows):
    from romtools import scanner as sc
    from romtools.gui.verifier import PROBLEMS
    v = windows["verifier"]
    v.show_problems()
    assert {s for s, b in v.chips.items() if b.isChecked()} == PROBLEMS
    assert sc.VERIFIED not in PROBLEMS
    for b in v.chips.values():
        b.setChecked(True)


def test_verifier_starts_without_scanning(windows):
    from PySide6.QtWidgets import QApplication
    from romtools.gui.verifier import VerifierWindow
    v = VerifierWindow()
    for _ in range(5):
        QApplication.processEvents()
    assert v.worker is None and not v.model.rows and "Scan Library" in v.current.text()
    v.close()


def test_every_task_ends_with_a_banner_even_a_quick_one(windows, monkeypatch):
    import time
    from romtools import compat
    from romtools.gui import common
    monkeypatch.setattr(compat, "play_done_sound", lambda: True)
    v = windows["verifier"]
    v.show()
    assert v.banner.isHidden()
    clicked = []
    common.task_finished(v, "Scan", "Scan finished in 4 s.", time.monotonic() - 4, details="309 verified\n\n3 need a look.",
                         action=("Show Problems", lambda: clicked.append(1)), banner=v.banner, state="warn")
    assert v.banner.isVisible() and v.banner.state == "warn" and "Scan finished in 4 s." in v.banner.text.text()
    assert "3 need a look." in v.banner.text.text() and "\n" not in v.banner.text.text()
    v.banner.button.click()
    assert clicked == [1] and getattr(v, "_finished_box", None) is None        # quick: no popup, just the banner
    v._set_running(True)                                                         # the next task starts: it goes away
    assert v.banner.isHidden()
    v._set_running(False)
    for state in ("ok", "stop"):
        common.task_finished(v, "Scan", "Done.", time.monotonic(), banner=v.banner, state=state)
        assert v.banner.state == state and v.banner.button.isHidden()
    v.banner.clear()
    assert v.banner.isHidden()
    for w in (windows["renamer"].banner, windows["converter"].batch.banner, windows["converter"].space.banner):
        assert w.isHidden()


def test_update_notes_say_it_in_words():
    from romtools import updates as up
    L = up.Latest("0100ABCD00010000", 4 * 65536, "2024-02-01")
    assert up.describe(L, 4 * 65536, "1.6.0")[:2] == ("current", "Up to date (update 4, 1 Feb 2024)")
    state, text, tip = up.describe(L, 3 * 65536, "1.5.0")
    assert (state, text) == ("newer", "Update 4 available (1 Feb 2024) · you have 3")
    assert "You have update 3 (1.5.0)." in tip and "titledb" in tip
    assert up.describe(L, 0)[1] == "Update 4 available (1 Feb 2024) · you have none"
    assert up.describe(up.Latest("X", 0, "2023-01-01"), 0)[:2] == ("none released", "No updates released")
    assert up.describe(None, 0)[:2] == ("unknown", "Not in the update list")


def test_check_game_updates_fills_the_update_column(windows, tmp_path):
    from romtools import scanner as sc
    from romtools.gui.verifier import C_NOTE, C_UPDATE
    v = windows["verifier"]
    v.model.clear()

    def row(name, kind, contents):
        it = sc.Item("switch", tmp_path / name, "package")
        pkg = {"platform": "switch", "base_id": "0100ABCD00010000", "kind": kind, "contents": contents}
        r = sc.Result(it, sc.IDENTIFIED, note="Some Game", chd_info={"package": pkg})
        v.model.add(r)
        return r
    game = row("game.nsp", "Game", [{"kind": "Game", "version": 0}])
    upd = row("upd.nsp", "Update", [{"kind": "Update", "version": 3 * 65536, "display_version": "1.5.0"}])
    dlc = row("dlc.nsp", "DLC", [{"kind": "DLC", "version": 0}])
    db = {"0100abcd00010000": {"0": "2023-01-01", str(4 * 65536): "2024-02-01"}}
    v._show_updates([game, upd, dlc], db)
    text = lambda r, c: v.model.data(v.model.index(v.model.rows.index(r), c))
    assert text(game, C_UPDATE) == text(upd, C_UPDATE) == "Update 4 available (1 Feb 2024) · you have 3"
    assert text(dlc, C_UPDATE) == "" and "⟶" not in text(game, C_NOTE)
    assert not v.update_chip.isHidden() and v.update_chip.text() == "Newer update: 1"
    assert v.banner.state == "warn" and "1 has a newer update" in v.banner.text.text()
    v.banner.button.click()                                      # Show Them
    assert v.proxy.only_newer_update and v.proxy.rowCount() == 2
    v.update_chip.setChecked(False)
    assert v.proxy.rowCount() == 3
    v.model.clear()


def test_an_update_merged_into_the_game_is_recognised():
    """Some tools merge an update into the game but leave its records at version 0 (seen in packages made by an old merging tool)."""
    from romtools import updates as up
    assert up.merged_version("1.4.0") == "1.4.0"
    for base in ("", "1.0", "1.0.0", "1.0.2", "1.00"):
        assert up.merged_version(base) == ""
    L = up.Latest("0100ABCD00020000", 5 * 65536, "2020-04-29")
    state, text, tip = up.describe(L, 0, "", "1.4.0")
    assert state == "merged" and text == "Update merged in (1.4.0) · newest is update 5 (29 Apr 2020)"
    assert "version 0" in tip and "can't be read" in tip
    assert up.describe(L, 5 * 65536, "1.5.0", "1.4.0")[0] == "current"      # a separate update you have wins


def test_merged_game_row_in_the_update_column(windows, tmp_path):
    from romtools import scanner as sc
    from romtools.gui.verifier import C_UPDATE
    v = windows["verifier"]
    v.model.clear()
    from romtools.packages import Content, PackageInfo
    pkg = PackageInfo("switch", str(tmp_path / "merged.nsp"), title="Some Game", title_id="0100ABCD00020000",
                      base_id="0100ABCD00020000", kind="Game + 2 DLC", version_str="v0", display_version="1.4.0",
                      contents=[Content("Game", "0100ABCD00020000", 0, "v0", "1.4.0"),
                                Content("DLC", "0100ABCD00021001", 0, "v0")]).as_dict()
    r = sc.Result(sc.Item("switch", tmp_path / "merged.nsp", "package"), sc.IDENTIFIED, chd_info={"package": pkg})
    v.model.add(r)
    v._show_updates([r], {"0100abcd00020000": {str(5 * 65536): "2020-04-29"}})
    assert v.model.data(v.model.index(0, C_UPDATE)).startswith("Update merged in (1.4.0)")
    banner = v.banner.text.text()
    assert v.update_chip.isHidden() and "no newer updates found" in banner and "compared exactly" in banner
    v.table.selectRow(0)                                        # the details pane shows it too (it crashed once)
    v._show_detail(v.proxy.index(0, 0), None)
    assert "all are up to date" not in banner
    v.model.clear()


def test_game_update_list_is_local_and_updated_only_when_it_changed(windows, monkeypatch):
    import io
    import json
    import os
    import time
    import urllib.error
    from romtools import updates as up
    from romtools.gui.settings import GAME_UPDATES, SettingsDialog
    up.delete_list()
    try:
        up.switch_versions()
        raise AssertionError("no list: should say so")
    except up.NoList:
        pass
    calls, server = [], {"etag": '"v1"', "data": {"0100abcd00010000": {"0": "2023-01-01"}}}

    class Resp:
        def __init__(self, body, etag):
            self.body, self.headers = body, {"ETag": etag}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return self.body

    def urlopen(req, timeout=0):
        calls.append(req.get_header("If-none-match"))
        if req.get_header("If-none-match") == server["etag"]:
            raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, io.BytesIO())
        return Resp(json.dumps(server["data"]).encode(), server["etag"])
    monkeypatch.setattr(up.urllib.request, "urlopen", urlopen)
    d = SettingsDialog(windows["verifier"], GAME_UPDATES)
    assert "Not on this computer yet" in d.upd_status.text()
    assert up.refresh_list() == "updated" and calls == [None]
    assert up.switch_versions() == server["data"]
    assert up.refresh_list() == "unchanged" and calls[-1] == '"v1"'          # asked, nothing downloaded
    server.update(etag='"v2"', data={"0100abcd00010000": {"0": "2023-01-01", "65536": "2024-01-01"}})
    assert up.refresh_list() == "updated" and "65536" in up.switch_versions()["0100abcd00010000"]
    # when an app starts: by the schedule in Settings
    cfg = get_config()
    old = time.time() - 3 * 86400
    os.utime(up._versions_file(), (old, old))
    up._save_meta(checked=old)
    for days, due in ((-1, False), (7, False), (1, True), (0, True)):
        cfg["titledb_refresh_days"] = days
        assert up.refresh_due() is due, days
    cfg["titledb_refresh_days"] = 1
    d = SettingsDialog(windows["verifier"], GAME_UPDATES)
    assert "3 days ago" in d.upd_status.text() and "· 1 game ·" in d.upd_status.text()
    d._delete_titledb()
    assert not up._versions_file().exists() and "Not on this computer yet" in d.upd_status.text()
    d.reject()


def test_check_without_a_list_points_to_settings(windows, tmp_path):
    from romtools import scanner as sc
    v = windows["verifier"]
    v.model.clear()
    pkg = {"platform": "switch", "base_id": "0100ABCD00020000", "kind": "Game", "contents": [{"kind": "Game", "version": 0}]}
    r = sc.Result(sc.Item("switch", tmp_path / "g.nsp", "package"), sc.IDENTIFIED, chd_info={"package": pkg})
    v.model.add(r)
    v._show_updates([r], None, (), None, "no list")
    assert v.banner.state == "warn" and "no update list on this computer" in v.banner.text.text()
    assert v.banner.button.text() == "Open Settings"
    v.model.clear()


def test_tools_page_and_your_own_copy_of_a_tool(windows, tmp_path, monkeypatch):
    from romtools import compat
    from romtools.gui.settings import TOOLS, SettingsDialog
    mine = tmp_path / "my-nodtool"
    mine.write_text("#!/bin/sh\necho 'nodtool 9.9.9'\n")
    mine.chmod(0o755)
    d = SettingsDialog(windows["verifier"], TOOLS)
    page = d._lazy[TOOLS]
    page.worker.wait(30000)
    assert set(page.found) == {"7z", "nodtool", "nsz", "nstool", "xdelta3", "innoextract"}
    page.edits["nodtool"].setText(str(mine))
    d.accept()
    assert get_config()["tool_paths"] == {"nodtool": str(mine)}
    assert compat.find_tool("nodtool") == str(mine)
    from romtools.gui.settings_pages import tool_version
    assert tool_version(str(mine), ["--version"]) == "9.9.9"
    get_config()["tool_paths"] = {}
    assert compat.find_tool("nodtool") != str(mine)


def test_bios_page_keeps_its_folders(windows, tmp_path):
    from romtools import bios as bi
    from romtools.gui.settings import BIOS, SettingsDialog
    bi.LIST.parent.mkdir(parents=True, exist_ok=True)
    bi.LIST.write_text('game (\n\tname "System"\n\tcomment "Sony - PlayStation"\n'
                       '\trom ( name scph5501.bin size 524288 crc 8d8cb7e4 md5 490f666e1afb15b7362b406ed1cea246 '
                       'sha1 b05def971d8ec59f346f2d9ac21fb742e3eb6917 )\n)\n')
    d = SettingsDialog(windows["verifier"], BIOS)
    page = d._lazy[BIOS]
    assert "· 1 BIOS file known ·" in page.status.text()
    page.folders.clear()
    page.folders.addItem(str(tmp_path))
    d.accept()
    assert get_config()["window_state"]["bios_folders"] == [str(tmp_path)]
    d = SettingsDialog(windows["verifier"], BIOS)
    d._lazy[BIOS]._delete()
    assert not bi.LIST.exists() and "Not downloaded yet" in d._lazy[BIOS].status.text()
    d.reject()


def test_data_page_sizes_and_moving_settings_to_another_computer(windows, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from romtools.gui.settings import DATA, SettingsDialog
    cfg = get_config()
    cfg["workers"] = 6
    cfg.save()
    d = SettingsDialog(windows["verifier"], DATA)
    page = d._lazy[DATA]
    page.worker.wait(30000)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    assert page.sizes["Settings"].text() not in ("…", "")
    target = tmp_path / "settings.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(target), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page._export()
    saved = json.loads(target.read_text())
    assert saved["settings"]["workers"] == 6
    saved["settings"]["workers"] = 2
    saved["settings"]["not_a_setting"] = "ignored"
    target.write_text(json.dumps(saved))
    d.show()
    page._import()
    assert cfg["workers"] == 2 and "not_a_setting" not in cfg.data
    assert d.result() == SettingsDialog.DialogCode.Accepted and not d.isVisible()
    assert cfg["workers"] == 2                                   # closing didn't save the old fields over it


def test_switching_apps_finds_the_folder_and_explains_a_missing_app(tmp_path, monkeypatch):
    import sys
    from romtools import compat
    started = []
    monkeypatch.setattr(compat, "FROZEN", True)
    monkeypatch.setattr(compat, "start_app", lambda argv, folder: started.append((argv, folder)))
    real = tmp_path / "real"
    real.mkdir()
    for module in ("verifier", "renamer"):
        compat.app_file(real, module).write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(compat.app_file(real, "renamer")))
    monkeypatch.setattr(sys, "argv", [sys.executable])
    compat.launch_app("verifier")
    assert started == [([str(compat.app_file(real, "verifier"))], real)]
    try:
        compat.launch_app("converter")                   # not there (deleted, quarantined)
        raise AssertionError("should have said so")
    except OSError as exc:
        assert compat.APP_FILES["converter"][0 if compat.IS_WIN else 1] in str(exc) and "antivirus" in str(exc)


def test_every_launcher_name_starts_the_right_app(monkeypatch):
    import sys
    from romtools.__main__ import pick_app
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for exe, app in (("ROM Verifier.exe", "verifier"), ("rom-renamer", "renamer"), ("ROM Workshop.exe", "converter"),
                     ("rom-workshop", "converter"), ("ROM Optimizer.exe", "converter"), ("rom-optimizer", "converter"),
                     ("rom-converter", "converter")):
        monkeypatch.setattr(sys, "executable", f"/x/{exe}")
        assert pick_app([exe]) == app, exe


def test_one_window_per_app(windows):
    from PySide6.QtWidgets import QApplication
    from romtools.gui import instance
    assert not instance.activate("renamer")                     # nothing listening yet
    one = instance.claim("renamer")
    assert one is not None and one.listener is not None
    w = windows["renamer"]
    w.hide()
    one.serve(w)
    assert not instance.activate("renamer")                     # its window is closed: start a new one
    w.show()
    shown = []
    one._bridge.show.connect(lambda: shown.append(1))
    assert instance.activate("renamer")
    QApplication.processEvents()
    assert shown == [1] and w.isVisible()
    assert instance.claim("renamer") is None                    # a second start hands over and quits
    QApplication.processEvents()
    one.close()
    assert not instance.activate("renamer")
    again = instance.claim("renamer")                           # after it quits (even after a crash): free again
    assert again is not None and again.listener is not None
    again.close()


def test_renamer_gog_games_preview_rename_and_undo(windows, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    import romtools.renamer as rn
    from romtools import authenticode, gog, gogfolders
    from romtools.gui.renamer import C_ACT
    r = windows["renamer"]
    docs = {1: {"id": 1, "type": "game", "title": "Fake Quest", "slug": "fake_quest", "dlcs": [2],
                "global_date": "2020-01-01", "dl_installer": [{"os": "windows", "version": "1.0", "total_size": 0}]},
            2: {"id": 2, "type": "dlc", "title": "Fake Quest: Hats", "requires": [1]}}
    monkeypatch.setattr(gog, "innoextract", lambda: "x")
    monkeypatch.setattr(gog, "product_id", lambda exe: (2 if "hats" in exe.name else 1, "Fake Quest"))
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (docs[pid], ""))
    monkeypatch.setattr(authenticode, "verify", lambda p: authenticode.Signature("valid", "signed by GOG"))
    monkeypatch.setattr(gogfolders, "gamesdb", lambda pid, refresh=False: ({}, ""))
    monkeypatch.setattr(gogfolders, "igdb_ids", lambda p, e, refresh=False: ({1: "42"}, ""))
    lib = tmp_path / "gog"
    (lib / "fq").mkdir(parents=True)
    for n in ("setup_fake_quest_1.0_(1).exe", "setup_fake_quest_hats_1.0_(1).exe"):
        (lib / "fq" / n).write_bytes(b"x")
    r.g_folder.setText(str(lib))
    r.g_preview.click()
    r.worker.wait(20000)
    for _ in range(20):
        QApplication.processEvents()
    assert [r.table.item(i, C_ACT).text() for i in range(r.table.rowCount())] == [
        "Move into DLC/ (new folder)", "Rename game folder"], [(o.src, o.problem) for o in r.ops]
    journal, errors = rn.apply(r.ops)
    new = lib / "Fake Quest (2020) [v1.0] [GOG] {igdb-42}"
    assert not errors and sorted(p.name for p in new.iterdir()) == ["DLC", "setup_fake_quest_1.0_(1).exe"]
    assert not rn.undo(journal) and len(list((lib / "fq").iterdir())) == 2
    assert r.cfg["window_state"]["gog_folder"] == str(lib)


def test_renamer_game_folders_section_previews_folders_and_a_playlist(windows, tmp_path):
    from PySide6.QtWidgets import QApplication
    import romtools.renamer as rn
    from romtools.gui.renamer import C_ACT, C_OLD
    r = windows["renamer"]
    lib = tmp_path / "loose"
    for d in (1, 2):
        (lib).mkdir(exist_ok=True)
        (lib / f"Fake Quest (USA) (Disc {d}).chd").write_bytes(b"x")
    (lib / "Other Game (USA).chd").write_bytes(b"x")         # a shared folder, not the game's own
    for sec in (r.sec_dat, r.sec_pkg, r.sec_sort, r.sec_rules):
        sec.setChecked(False)
    r.sec_fold.setChecked(True)
    r.build_preview(targets=[lib])
    r.worker.wait(20000)
    for _ in range(20):
        QApplication.processEvents()
    kinds = sorted(o.kind for o in r.ops)
    assert kinds == sorted([rn.FILE, rn.FILE, rn.M3U_NEW]), [(o.kind, o.dst) for o in r.ops]
    row = next(i for i, o in enumerate(r.ops) if o.kind == rn.M3U_NEW)
    assert r.table.item(row, C_OLD).text() == "(new)"
    assert r.table.item(row, C_ACT).text() == "Create playlist in Fake Quest (USA)/"
    assert r.cfg["window_state"]["renamer_sections"]["folders"] is True
    r.sec_fold.setChecked(False)


def test_wii_u_rows_in_the_update_column(windows, tmp_path, monkeypatch):
    """A library with only Wii U games is checked too; an update in its own file counts for its game."""
    from romtools import scanner as sc
    from romtools.gui.verifier import C_UPDATE
    v = windows["verifier"]
    v.model.clear()

    def row(name, base, kind, *contents):
        pkg = {"platform": "wiiu", "base_id": base, "kind": kind,
               "contents": [{"kind": k, "version": n} for k, n in contents]}
        r = sc.Result(sc.Item("wiiu", tmp_path / name, "package"), sc.IDENTIFIED, chd_info={"package": pkg})
        v.model.add(r)
        return r
    rows = [row("a.wua", "0005000010101D00", "Game", ("Game", 0)), row("a-upd.wua", "0005000010101D00", "Update", ("Update", 48)),
            row("a-dlc.wua", "0005000010101D00", "DLC", ("DLC", 16)),
            row("b.wua", "0005000010101E00", "Game + Update", ("Game", 0), ("Update", 80)),
            row("c.wua", "00050000FFFFFF00", "Game", ("Game", 0))]
    v.check_updates()
    assert v._upd_worker.wait(10000)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    text = [v.model.data(v.model.index(v.model.rows.index(r), C_UPDATE)) for r in rows]
    assert text == ["Update v64 available · you have v48"] * 2 + ["", "Up to date (v80)", "No update listed"]
    assert v.update_chip.text() == "Newer update: 1" and "3 Wii U game(s): 1 has a newer update" in v.banner.text.text()
    v.model.clear()
