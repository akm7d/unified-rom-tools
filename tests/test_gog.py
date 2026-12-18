"""GOG installer checks: finding installers and their parts, versions against a gogdb.org record, matching extras,
and the signature check. A real GOG installer can be given with ROMTOOLS_TEST_GOG_EXE (it is only read)."""

import os
import shutil
import struct
from pathlib import Path

import pytest

from romtools import authenticode, gog


def _sparse(path: Path, size: int) -> Path:
    with open(path, "wb") as f:
        f.truncate(size)
    return path


def test_find_installers_parts_and_extras(tmp_path):
    root, tmp_path = tmp_path, tmp_path / "Game"
    tmp_path.mkdir()
    (tmp_path / "setup_game_1.2_(123).exe").write_bytes(b"MZ")
    _sparse(tmp_path / "setup_game_1.2_(123)-1.bin", gog.BIN_SPLIT - 1000)
    _sparse(tmp_path / "setup_game_1.2_(123)-2.bin", gog.BIN_SPLIT)
    _sparse(tmp_path / "setup_game_1.2_(123)-3.bin", 5000)
    (tmp_path / "setup_game_dlc_1.2_(123).exe").write_bytes(b"MZ")
    (tmp_path / "game_manual.zip").write_bytes(b"PK")
    (tmp_path / "GOG-Games.url").write_text("[InternetShortcut]")
    (tmp_path / "Extras").mkdir()
    (tmp_path / "Extras" / "soundtrack.zip").write_bytes(b"PK")
    insts, extras = gog.find_installers(tmp_path)
    assert sorted(i.exe.name for i in insts) == ["setup_game_1.2_(123).exe", "setup_game_dlc_1.2_(123).exe"]
    main = next(i for i in insts if "dlc" not in i.exe.name)
    assert [p.name[-6:] for p in main.parts] == ["-1.bin", "-2.bin", "-3.bin"] and not main.problems
    assert sorted(e.name for e in extras) == ["game_manual.zip", "soundtrack.zip"]      # no .url
    assert gog.game_folders(root, depth=1) == [tmp_path]


def test_find_installers_reports_missing_and_short_parts(tmp_path):
    (tmp_path / "setup_x_1.0_(1).exe").write_bytes(b"MZ")
    _sparse(tmp_path / "setup_x_1.0_(1)-1.bin", gog.BIN_SPLIT - 10)
    _sparse(tmp_path / "setup_x_1.0_(1)-2.bin", 1000)              # cut short, yet not the last
    _sparse(tmp_path / "setup_x_1.0_(1)-4.bin", 1000)              # -3 is missing
    (inst,), _ = gog.find_installers(tmp_path)
    assert any("-3.bin" in p for p in inst.problems)
    assert any("-2.bin is 1,000 bytes" in p for p in inst.problems)
    _sparse(tmp_path / "setup_y_1.0_(1)-1.bin", 10)                 # parts without their .exe
    insts, _ = gog.find_installers(tmp_path)
    assert any("missing" in p and "setup_y" in p for i in insts for p in i.problems)


def _product(version="1.3", size_mib=100):
    return {"type": "game", "title": "Game", "dlcs": [],
            "dl_installer": [{"os": "windows", "version": version, "total_size": size_mib << 20,
                              "language": {"code": "en"}}],
            "dl_patch": [{"os": "windows", "name": "Patch (1.2 to 1.3)", "version": "1.3"}],
            "dl_bonus": [{"name": "manual (28 pages)", "total_size": 2 << 20, "bonus_type": "manuals"},
                         {"name": "soundtrack (MP3)", "total_size": 150 << 20, "bonus_type": "audio"},
                         {"name": "wallpapers", "total_size": 7 << 20, "bonus_type": "wallpapers"}]}


def test_check_version(tmp_path):
    cur = tmp_path / "setup_game_1.3_(55).exe"
    _sparse(cur, 3 << 20)
    v = gog.check_version(gog.Installer(cur), _product())
    assert v.state == "current" and v.gog_version == "1.3"
    old = tmp_path / "setup_game_1.2_(50).exe"
    _sparse(old, 3 << 20)
    v = gog.check_version(gog.Installer(old), _product())
    assert v.state == "outdated" and "1.2" in v.text
    odd = tmp_path / "setup_game_0.9beta_(9).exe"
    _sparse(odd, 3 << 20)
    assert gog.check_version(gog.Installer(odd), _product()).state == "different"
    # another name, but exactly the size of GOG's current installer (gogdb rounds down to whole MiB)
    same = tmp_path / "setup_game_renamed_(9).exe"
    _sparse(same, (100 << 20) + 12345)
    assert gog.check_version(gog.Installer(same), _product()).state == "current"
    # names with spaces in GOG's version: "3.1.20 EN update2"
    # a short version must not match inside another version or the build number
    for name, version in (("setup_x_1.5_(12345).exe", "2"), ("setup_x_1.10_(9).exe", "1.1"),
                          ("setup_x_21.0_(1).exe", "1.0")):
        f = tmp_path / name
        _sparse(f, 1)
        assert gog.check_version(gog.Installer(f), _product(version)).state != "current", name
    p = tmp_path / "setup_x_3.1.20_en_update2_(777).exe"
    _sparse(p, 1)
    assert gog.check_version(gog.Installer(p), _product("3.1.20 EN update2")).state == "current"


def test_match_extras(tmp_path):
    files = []
    for name, size in (("game_manual.zip", (2 << 20) + 500_000), ("Game_OST.zip", (150 << 20) + 9),
                       ("game_combat_guide.zip", 4 << 20)):
        files.append(_sparse(tmp_path / name, size))
    extras = gog._bonuses(_product())
    pairs, rest = gog.match_extras(files, extras, "Game")
    assert {f.name: x.name for f, x in pairs.items()} == {"game_manual.zip": "manual (28 pages)",
                                                          "Game_OST.zip": "soundtrack (MP3)"}
    assert [f.name for f in rest] == ["game_combat_guide.zip"]


def test_match_extras_prefers_name_over_size(tmp_path):
    """Two extras of 1 MiB each: the name decides."""
    av = _sparse(tmp_path / "game_avatars.zip", 300_000)
    wp = _sparse(tmp_path / "game_wallpaper.zip", 400_000)
    extras = [gog.Extra("wallpaper", 0, "wallpapers"), gog.Extra("avatars", 0, "avatars")]
    pairs, _ = gog.match_extras([av, wp], extras, "Game")
    assert pairs[av].name == "avatars" and pairs[wp].name == "wallpaper"


def test_check_game_offline(tmp_path, monkeypatch):
    """The whole check for one folder, with gogdb.org and innoextract replaced: a DLC's extra counts as missing once
    one of its other extras is in the folder (so the DLC is yours)."""
    base = _product()
    base["dlcs"] = [2]
    dlc = {"type": "dlc", "title": "Game: Soundtrack", "dl_installer": [],
           "dl_bonus": [{"name": "Soundtrack (FLAC)", "total_size": 300 << 20, "bonus_type": "audio"},
                        {"name": "Bonus Soundtrack (MP3)", "total_size": 37 << 20, "bonus_type": "audio"}]}
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: ({1: base, 2: dlc}[pid], ""))
    monkeypatch.setattr(gog, "product_id", lambda exe: (1, "Game"))
    monkeypatch.setattr(authenticode, "verify", lambda p: authenticode.Signature("valid", "signed by GOG sp. z o.o"))
    _sparse(tmp_path / "setup_game_1.3_(55).exe", 100 << 20)
    _sparse(tmp_path / "game_manual.zip", 2 << 20)
    _sparse(tmp_path / "game_soundtrack_flac.zip", 300 << 20)
    g = gog.check_game(tmp_path, gog.Results(tmp_path.parent / "results.json"))
    assert g.state == gog.MISSING_EXTRAS
    missing = sorted(x["name"] for x in g.extras_missing)
    assert missing == ["Bonus Soundtrack (MP3)", "soundtrack (MP3)", "wallpapers"], missing
    assert g.installers[0].version == "current" and g.installers[0].signature == "valid"


def test_checksum_verdicts():
    """What innoextract --test said, as intact / damaged / couldn't be tested."""
    assert gog._verdict(0, "") is True
    assert gog._verdict(1, "Stream error while extracting files! └─ error reason: zlib error: iostream error") is False
    assert gog._verdict(1, "Checksum mismatch: app/data.pak") is False
    assert gog._verdict(1, "Unexpected end of file") is False
    assert gog._verdict(1, "use the --gog option to also extract RAR archives") is None
    assert gog._verdict(1, "Could not open setup_x-2.bin") is None
    assert gog._verdict(1, "something else entirely") is None


def _rar_part(path: Path, size: int, head: bytes = gog.RAR4) -> Path:
    with open(path, "wb") as f:
        f.write(head)
        f.truncate(size)
    return path


def test_older_installers_with_rar_parts(tmp_path):
    """GOG's older installers keep their data in RAR volumes split at another size: equal parts are fine, an odd one in
    the middle is not."""
    (tmp_path / "setup_game_2.1.0.5.exe").write_bytes(b"MZ")
    for k, size in ((1, 4000000000), (2, 4000000000), (3, 300000000)):
        _rar_part(tmp_path / f"setup_game_2.1.0.5-{k}.bin", size)
    (inst,), _ = gog.find_installers(tmp_path)
    assert inst.rar == "rar4" and not inst.problems
    _rar_part(tmp_path / "setup_game_2.1.0.5-2.bin", 1000)
    (inst,), _ = gog.find_installers(tmp_path)
    assert any("-2.bin is 1,000 bytes" in p for p in inst.problems)


def test_rar_names_password_and_verdicts():
    assert gog._volume_names("rar4", 3) == ["x.rar", "x.r00", "x.r01"]
    assert gog._volume_names("rar5", 2) == ["x.part1.rar", "x.part2.rar"]
    assert gog.rar_password(1234567890) == "e807f1fcf82d132f9bb018ca6738a19f"
    assert gog._rar_verdict(0, "Everything is Ok") is True
    some = "ERROR: CRC Failed in encrypted file. Wrong password? : game/a.pak\nSub items Errors: 1\nFiles: 900"
    assert gog._rar_verdict(2, some) is False                          # most files fine, one bad: damaged
    every = "ERROR: CRC Failed in encrypted file. Wrong password? : a\nSub items Errors: 900\nFiles: 900"
    assert gog._rar_verdict(2, every) is None                          # all of them: the password, not the data
    assert gog._rar_verdict(2, "ERROR: Missing volume : x.r01") is None
    assert gog.test_rar(gog.Installer(Path("x.exe"), [Path("x-1.bin")], rar="rar4"), None)[0] is None


def test_newer_version_or_newer_installer(tmp_path):
    """When GOG's installer differs: a build GOG published after yours was signed means a newer version; otherwise
    GOG re-packed the same version."""
    f = _sparse(tmp_path / "setup_game_2.1.0.5.exe", 3 << 20)
    prod = _product("1.4.0.10 (gog-2)")
    prod["dl_patch"] = []
    prod["builds"] = [{"os": "windows", "public": True, "version": "1.4.0.10", "date_published": "2016-03-10T12:00:00"}]
    v = gog.check_version(gog.Installer(f), prod, "2016-03-11")
    assert v.state == "newer_installer" and "same version" in v.text
    v = gog.check_version(gog.Installer(f), prod, "2015-01-01")
    assert v.state == "outdated" and "newer version" in v.text
    assert gog.check_version(gog.Installer(f), prod).state == "different"       # no signing date: can't tell


def test_older_installer_without_product_id(tmp_path, monkeypatch):
    """GOG-signed but no ID inside: found in GOG's catalog by name, taken as that product when the size fits; a match
    by name alone is only "probably", never Outdated; not found at all is Unknown, not "Not GOG"."""
    monkeypatch.setattr(gog, "product_id", lambda exe: (None, "Game -  Subtitle"))
    monkeypatch.setattr(authenticode, "verify", lambda p: authenticode.Signature("valid", "signed by GOG Limited"))
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (_product(None, 100), ""))
    monkeypatch.setattr(gog, "gogdb_search", lambda q, refresh=False: ([], ""))
    monkeypatch.setattr(gog, "catalog_search",
                        lambda q, refresh=False: ([{"id": "7", "title": "Game 3: Subtitle", "productType": "game"},
                                                   {"id": "8", "title": "Other Game", "productType": "game"}], ""))
    folder = tmp_path / "g"
    folder.mkdir()
    exe = _sparse(folder / "setup_game3_2.1.0.7.exe", (100 << 20) + 5000)
    for name in ("game_manual.zip", "game_soundtrack.zip", "game_wallpapers.zip"):
        _sparse(folder / name, {"m": 2 << 20, "s": 150 << 20, "w": 7 << 20}[name[5]])
    g = gog.check_game(folder, gog.Results(tmp_path / "r1.json"))
    assert g.product_id == 7 and g.installers[0].id_source == "size" and g.state == gog.OK, (g.state, g.notes)
    _sparse(exe, 50 << 20)                                              # same name, another size
    g = gog.check_game(folder, gog.Results(tmp_path / "r2.json"))
    assert g.installers[0].id_source == "name" and g.state == gog.UNKNOWN
    assert "probably" in g.installers[0].version_text
    monkeypatch.setattr(gog, "catalog_search", lambda q, refresh=False: ([], ""))
    monkeypatch.setattr(gog, "gogdb_search", lambda q, refresh=False: ([], ""))
    g = gog.check_game(folder, gog.Results(tmp_path / "r3.json"))
    assert g.state == gog.UNKNOWN and g.installers[0].product_id is None


def _unsigned_exe(path: Path, inno: str, company: str = "GOG.com") -> Path:
    path.write_bytes(_tiny_pe() + f"Inno Setup Setup Data ({inno})".encode() + company.encode("utf-16-le"))
    return path


def test_unsigned_installers(tmp_path, monkeypatch):
    """No signature: normal for GOG's oldest installers (also found when GOG no longer sells the game), Modified when
    GOG's should be there, Not GOG when nothing says it's GOG's."""
    product = _product("1.0", 100)
    product.update(title="Made-Up Quest", type="game", dl_bonus=[],
                   builds=[{"os": "windows", "date_published": "2018-06-01T00:00:00+00:00", "version": "1.0"}])
    monkeypatch.setattr(gog, "product_id", lambda exe: (None, "Made-up Quest"))
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (product, ""))
    monkeypatch.setattr(gog, "catalog_search", lambda q, refresh=False: ([], ""))
    monkeypatch.setattr(gog, "gogdb_search", lambda q, refresh=False: (
        [{"id": "9", "title": "Made-Up Quest", "productType": "game"},
         {"id": "10", "title": "Made-Up Quest 2", "productType": "game"}], ""))

    def check(name, inno, company="GOG.com"):
        folder = tmp_path / name
        folder.mkdir()
        _unsigned_exe(folder / "setup_made_up_quest.exe", inno, company)
        g = gog.check_game(folder, gog.Results(tmp_path / f"{name}.json"))
        return g, g.installers[0]
    g, r = check("old", "5.2.3")
    assert r.signature == gog.PRESIGNING and g.product_id == 9 and r.version == "different", (r, g.notes)
    assert g.state == gog.OUTDATED and "2018-06-01" in r.version_text
    product["title"] = "Made-Up Quest: Remade"                     # not the whole name: only "probably"
    g, r = check("other", "5.2.3")
    assert g.state == gog.UNKNOWN and "probably" in r.version_text
    g, r = check("stripped", "5.6.2")
    assert r.signature == "unsigned" and g.state == gog.MODIFIED
    g, r = check("foreign", "5.2.3", "Somebody")
    assert r.signature == "unsigned" and g.state == gog.NOT_GOG


def test_old_not_found_result_is_looked_up_again(tmp_path, monkeypatch):
    """A product not found by an earlier version of the lookup is tried again, once."""
    calls = []
    monkeypatch.setattr(gog, "find_product", lambda *a: calls.append(1) or (None, "", ""))
    exe = _unsigned_exe(tmp_path / "setup_made_up_quest.exe", "5.2.3")
    res = gog.Results(tmp_path.parent / "lookup.json")
    res.put(gog.Installer(exe), product_id=None, title="Made-up Quest", id_source="")
    for _ in range(2):
        g = gog.check_game(tmp_path, res)
    assert len(calls) == 1 and g.state == gog.UNKNOWN


def test_gogdb_search_page():
    page = b"""<table><tr><th class="col-name">Name</th></tr>
      <tr><td class="col-id"><a href="/product/9">9</a></td><td class="col-name prod-unlisted">
      <a href="/product/9" class="hoveronly"> Made &amp; Up </a></td><td class="col-type">Game</td></tr></table>"""
    assert gog._parse_gogdb_search(page) == {"products": [{"id": "9", "title": "Made & Up", "productType": "game"}]}


def _library(monkeypatch):
    """Made-up games known to "gogdb.org": 1 with DLC 2 and 3, and 5, a game of its own; IDs by file name."""
    def doc(t, title, **kw):
        return {**_product("1.0"), "type": t, "title": title, "dl_bonus": [], **kw}
    docs = {1: doc("game", "Quest", dlcs=[2, 3], dl_bonus=[
                {"name": "wallpapers", "total_size": 4 << 20, "bonus_type": "wallpapers"},
                {"name": "manual", "total_size": 2 << 20, "bonus_type": "manuals"}]),
            2: doc("dlc", "Quest: Isles", requires=[1]), 3: doc("dlc", "Quest: Hats", requires=[1]),
            5: doc("game", "Quest II", requires=[1])}
    ids = {"quest": 1, "isles": 2, "hats": 3, "second": 5}
    monkeypatch.setattr(gog, "product_id", lambda exe: (next((v for k, v in ids.items() if f"_{k}_" in exe.name), None),
                                                        "Quest"))
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (docs.get(pid), ""))
    monkeypatch.setattr(authenticode, "verify", lambda p: authenticode.Signature("valid", "signed by GOG"))


def _put(path: Path, size: int = 100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return _sparse(path, size)


def test_dlc_and_extras_in_folders_inside(tmp_path, monkeypatch):
    _library(monkeypatch)
    d = tmp_path / "lib" / "Quest"
    _put(d / "setup_quest_1.0_(1).exe")
    _put(d / "DLC" / "setup_isles_1.0_(1).exe")
    _put(d / "DLC" / "setup_isles_1.0_(1)-1.bin")
    _put(d / "stuff" / "deeper" / "setup_hats_1.0_(1).exe")
    for n in range(4):                                              # unpacked
        _put(d / "quest_wallpapers" / f"{n}.jpg", 1 << 20)
    _put(d / "other" / "quest_manual.pdf", 2 << 20)
    _put(d / "Mods" / "a.7z")
    _put(d / "Mods" / "b.7z")
    res = gog.Results(tmp_path / "r.json")
    assert gog.game_folders(tmp_path / "lib", results=res) == [d]
    g = gog.check_game(d, res)
    assert [r.file for r in g.installers] == ["setup_quest_1.0_(1).exe", "DLC/setup_isles_1.0_(1).exe",
                                              "stuff/deeper/setup_hats_1.0_(1).exe"]
    assert not g.dlc_missing and not g.extras_missing and not g.extras_different, g
    assert dict(g.extras_found) == {"quest_wallpapers/": "wallpapers", "other/quest_manual.pdf": "manual"}
    assert g.other_files == ["Mods/ (2 files)"] and g.state == gog.OK


def test_soundtrack_dlc_is_its_extras(tmp_path, monkeypatch):
    """A DLC whose extras are all here isn't "not here" for lack of a tiny installer; with one missing, or an installer
    that holds something, it is."""
    _library(monkeypatch)
    dlc = {"id": 2, "type": "dlc", "title": "Quest Soundtrack", "requires": [1],
           "dl_installer": [{"os": "windows", "version": "1.0", "total_size": 6 << 20}],
           "dl_bonus": [{"name": "soundtrack (MP3)", "total_size": 200 << 20, "bonus_type": "audio"},
                        {"name": "soundtrack (FLAC)", "total_size": 900 << 20, "bonus_type": "audio"}]}
    base = {**_product("1.0"), "title": "Quest", "dlcs": [2], "dl_bonus": []}
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: ({1: base, 2: dlc}[pid], ""))
    res = gog.Results(tmp_path / "r.json")
    d = tmp_path / "Quest"
    _put(d / "setup_quest_1.0_(1).exe")
    _put(d / "OST_MP3.zip", 205 << 20)
    g = gog.check_game(d, res)
    assert [x["id"] for x in g.dlc_missing] == [2] and g.dlc_missing[0]["owned_extras"] and len(g.extras_missing) == 1
    _put(d / "OST_FLAC.zip", 910 << 20)
    g = gog.check_game(d, res)
    assert not g.dlc_missing and not g.extras_missing and [x["id"] for x in g.dlc_by_extras] == [2]
    assert any("OST_FLAC.zip - GOG's soundtrack (FLAC)" in ln for ln in gog.describe(g))
    dlc["dl_installer"][0]["total_size"] = 800 << 20
    assert [x["id"] for x in gog.check_game(d, res).dlc_missing] == [2]


def test_another_game_inside_is_its_own(tmp_path, monkeypatch):
    _library(monkeypatch)
    lib, res = tmp_path / "lib", gog.Results(tmp_path / "r.json")
    _put(lib / "setup_quest_1.0_(1).exe")                           # next to the folder of another game
    _put(lib / "Second" / "setup_second_1.0_(1).exe")
    _put(lib / "unknown" / "setup_old_thing.exe")
    _put(lib / "DLC" / "setup_whatever.exe")                        # GOG's records can't tell: the folder's name does
    assert gog.game_folders(lib, results=res) == [lib, lib / "Second", lib / "unknown"]
    files = [r.file for r in gog.check_game(lib, res).installers]
    assert files == ["setup_quest_1.0_(1).exe", "DLC/setup_whatever.exe"]


def test_game_split_into_folders(tmp_path, monkeypatch):
    _library(monkeypatch)
    lib, res = tmp_path / "lib", gog.Results(tmp_path / "r.json")
    _put(lib / "Quest" / "Base game" / "setup_quest_1.0_(1).exe")
    _put(lib / "Quest" / "Isles" / "setup_isles_1.0_(1).exe")
    _put(lib / "Both" / "One" / "setup_quest_1.0_(1).exe")          # two games in one folder stay two
    _put(lib / "Both" / "Two" / "setup_second_1.0_(1).exe")
    assert gog.game_folders(lib, results=res) == [lib / "Both" / "One", lib / "Both" / "Two", lib / "Quest"]
    shutil.rmtree(lib / "Both")                                     # the library itself isn't the game
    assert gog.game_folders(lib, results=res) == [lib / "Quest"]
    g = gog.check_game(lib / "Quest", res)
    assert g.product_id == 1 and [d["id"] for d in g.dlc_missing] == [3]


def test_extra_with_another_size_is_reported(tmp_path):
    """An extra named like GOG's but of another size is that extra (not missing), and is reported as differing."""
    wp = _sparse(tmp_path / "game_wallpapers.zip", 20 << 20)
    pairs, rest = gog.match_extras([wp], gog._bonuses(_product()), "Game")
    assert pairs[wp].name == "wallpapers" and not rest


def test_language_spelling_and_empty_extras(tmp_path):
    """Two languages of one thing aren't mixed up, "comix" is a comic, and an entry without a download isn't missing."""
    names = ["manual", "manual (German)", "manual (Polish)", "game guide (German)", "comic book (50 pages)"]
    extras = gog._bonuses({"dl_bonus": [{"name": n, "total_size": 9 << 20, "count": 1} for n in names] + [
        {"name": "Base game", "total_size": 0, "count": 0}]})
    assert [x.name for x in extras] == names
    files = [_sparse(tmp_path / n, (30 if "comix" in n else 9) << 20) for n in ("quest_manual_pl.zip", "quest_handbuch.zip", "quest_manual.zip",
                                                      "quest_losungsbuch.zip", "quest_ee_comix.zip")]
    pairs, rest = gog.match_extras(files, extras, "Quest")
    assert not rest and {f.name: x.name for f, x in pairs.items()} == {
        "quest_manual_pl.zip": "manual (Polish)", "quest_handbuch.zip": "manual (German)",
        "quest_manual.zip": "manual", "quest_losungsbuch.zip": "game guide (German)",
        "quest_ee_comix.zip": "comic book (50 pages)"}


def test_other_edition_and_dlc_without_a_page(tmp_path, monkeypatch):
    """GOG's second edition of a game is current at its own newest version, its DLC with it; a DLC gogdb.org has no page
    for is the game's all the same, and one that isn't here is mentioned."""
    _library(monkeypatch)
    builds = [{"os": "windows", "public": True, "version": v, "date_published": d} for v, d in (
        ("3.0.7", "2021-01-01"), ("1.0.8", "2023-02-10"), ("3.0.8", "2023-02-13"))]
    base = {**_product("1.0.8"), "title": "Quest", "dlcs": [2, 3, 4], "dl_bonus": [], "builds": builds, "dl_patch": [
        {"os": "windows", "name": "Quest Enhanced Edition (1/2)", "version": "3.0.8"}]}
    isles = {"id": 2, "type": "dlc", "title": "Isles", "requires": [1], "dl_bonus": [],
             "dl_installer": [{"os": "windows", "version": "1.0.8", "total_size": 900 << 20}]}
    docs = {1: base, 2: isles}
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (docs.get(pid), "" if pid in docs else gog.NO_PAGE))
    monkeypatch.setattr(gog, "product_id", lambda exe: ({"quest": 1, "isles": 2, "hats": 3}[exe.name.split("_")[1]], "X"))
    d = tmp_path / "Quest"
    for n in ("quest", "isles", "hats"):
        _put(d / f"setup_{n}_3.0.8_(1).exe")
    g = gog.check_game(d, gog.Results(tmp_path / "r.json"))
    assert {(r.kind, r.version) for r in g.installers} == {("game", "current"), ("dlc", "current")}, g.installers
    assert g.state == gog.OK and g.dlc_unlisted == [4] and any("(product ID 4)" in ln for ln in gog.describe(g))
    old = gog.Installer(_put(d / "setup_quest_3.0.7_(1).exe"))      # an older one of that edition
    assert gog.check_version(old, base, "2021-01-02").state == "outdated"
    del base["dl_patch"]                                            # GOG doesn't offer it (any more)
    new = gog.Installer(d / "setup_quest_3.0.8_(1).exe")
    assert gog.check_version(new, base, "2023-03-01").state != "current"


def test_damaged_extra(tmp_path, monkeypatch):
    import zipfile
    _library(monkeypatch)
    monkeypatch.setattr(gog, "test_checksums", lambda exe, p=None, c=None: (True, "fine"))
    d = tmp_path / "Quest"
    _put(d / "setup_quest_1.0_(1).exe")
    good, bad, cut = d / "good.zip", d / "bad.zip", d / "cut.zip"
    for z in (good, bad, cut):
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.txt", "a" * 1000)
            f.writestr("b.txt", "b" * 1000)
    raw = bytearray(bad.read_bytes())
    raw[100] ^= 1
    bad.write_bytes(raw)
    cut.write_bytes(cut.read_bytes()[:900])
    (d / "Mods").mkdir()
    (d / "Mods" / "mod.zip").write_bytes(b"not looked at")
    res = gog.Results(tmp_path / "r.json")
    assert {z.checksums for z in gog.check_game(d, res).zips} == {""}
    g = gog.check_game(d, res, checksums=True)
    assert {z.file: z.checksums for z in g.zips} == {"good.zip": "intact", "bad.zip": "damaged", "cut.zip": "damaged"}
    assert g.state == gog.DAMAGED and any("bad.zip: DAMAGED, 1 of 2 files" in ln for ln in gog.describe(g))
    res.save()
    monkeypatch.setattr(gog, "test_zip", lambda *a: 1 / 0)          # remembered, also when the folder is renamed
    d.rename(tmp_path / "New name")
    assert gog.check_game(tmp_path / "New name", gog.Results(tmp_path / "r.json"), checksums=True).state == gog.DAMAGED


def _tiny_pe(signed_blob: bytes | None = None) -> bytes:
    """A minimal PE32 file: DOS header, PE header, optional header with its 16 data directories."""
    pe = bytearray(0x200)
    pe[:2] = b"MZ"
    struct.pack_into("<I", pe, 0x3C, 0x80)
    pe[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", pe, 0x80 + 24, 0x10B)              # PE32
    if signed_blob is not None:
        struct.pack_into("<II", pe, 0x80 + 24 + 96 + 32, len(pe), len(signed_blob) + 8)
        pe += struct.pack("<IHH", len(signed_blob) + 8, 0x200, 2) + signed_blob
    return bytes(pe)


def test_authenticode_unsigned_and_garbage(tmp_path):
    p = tmp_path / "a.exe"
    p.write_bytes(_tiny_pe())
    assert authenticode.verify(p).state == authenticode.UNSIGNED
    p.write_bytes(_tiny_pe(b"\x30\x03\x02\x01\x00"))
    assert authenticode.verify(p).state == authenticode.UNKNOWN
    p.write_bytes(b"not a program")
    assert authenticode.verify(p).state == authenticode.UNKNOWN


@pytest.mark.skipif(not os.environ.get("ROMTOOLS_TEST_GOG_EXE"), reason="set ROMTOOLS_TEST_GOG_EXE to a GOG installer")
def test_authenticode_real_installer(tmp_path):
    src = Path(os.environ["ROMTOOLS_TEST_GOG_EXE"])
    s = authenticode.verify(src)
    assert s.state == authenticode.VALID and "gog" in s.signer.lower(), s
    bad = tmp_path / src.name
    shutil.copyfile(src, bad)
    with open(bad, "r+b") as f:                                  # one byte in the middle
        f.seek(bad.stat().st_size // 2)
        b = f.read(1)
        f.seek(-1, 1)
        f.write(bytes([b[0] ^ 0xFF]))
    assert authenticode.verify(bad).state == authenticode.INVALID
