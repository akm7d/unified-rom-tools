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
    g = gog.check_game(folder, gog.Results(tmp_path / "r3.json"))
    assert g.state == gog.UNKNOWN and g.installers[0].product_id is None


def test_extra_with_another_size_is_reported(tmp_path):
    """An extra named like GOG's but of another size is that extra (not missing), and is reported as differing."""
    wp = _sparse(tmp_path / "game_wallpapers.zip", 20 << 20)
    pairs, rest = gog.match_extras([wp], gog._bonuses(_product()), "Game")
    assert pairs[wp].name == "wallpapers" and not rest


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
