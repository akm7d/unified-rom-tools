"""The naming and folder scheme for GOG installers, on made-up games, with the websites replaced."""

import os
from pathlib import Path

import pytest

from romtools import authenticode, gog, gogfolders as gf, renamer as rn


@pytest.fixture
def site(monkeypatch):
    def doc(pid, t, title, **kw):
        return {"id": pid, "type": t, "title": title, "slug": title.lower().replace(" ", "_"), "dl_bonus": [],
                "dl_patch": [], "dl_installer": [{"os": "windows", "version": "1.2", "total_size": 0}],
                "global_date": "2022-05-01", **kw}
    docs = {1: doc(1, "game", "QUEST™: Isles of Glass", dlcs=[2], dl_bonus=[
                {"name": "wallpapers", "total_size": 4 << 20, "bonus_type": "wallpapers"},
                {"name": "manual", "total_size": 2 << 20, "bonus_type": "manuals"}]),
            2: doc(2, "dlc", "Quest: Hats", requires=[1]), 5: doc(5, "game", "Second Thing", global_date="2011-01-01")}
    ids = {"quest": 1, "hats": 2, "second": 5}
    monkeypatch.setattr(gog, "product_id",
                        lambda exe: (next((v for k, v in ids.items() if f"_{k}_" in exe.name), None), "Quest"))
    monkeypatch.setattr(gog, "gogdb_product", lambda pid, refresh=False: (docs.get(pid), ""))
    monkeypatch.setattr(gog, "catalog_search", lambda q, refresh=False: ([], ""))
    monkeypatch.setattr(gog, "gogdb_search", lambda q, refresh=False: ([], ""))
    monkeypatch.setattr(authenticode, "verify", lambda p: authenticode.Signature("valid", "signed by GOG"))
    monkeypatch.setattr(gf, "gamesdb", lambda pid, refresh=False: ({}, ""))
    monkeypatch.setattr(gf, "igdb_ids", lambda p, e, refresh=False: ({k: str(k * 111) for k in p if k in (1, 5)}, ""))
    monkeypatch.setattr(gf, "edition_ids", lambda t, refresh=False: ({}, ""))
    return docs


def put(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)
    return path


def files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() + ("/" if p.is_dir() else "") for p in root.rglob("*")}


def run(lib: Path, tmp: Path, **opts):
    ops, notes, tree = gf.plan(lib, gog.Results(tmp / "r.json"), gf.Options(**opts))
    ops = rn.validate(ops)
    return ops + rn.validate(rn.plan_empty_folders(tree, ops)), notes


NEW = "Quest - Isles of Glass (2022) [v1.2] [GOG] {igdb-111}"


def test_everything_gets_its_place_and_undo_puts_it_back(tmp_path, site):
    lib = tmp_path / "lib"
    g = lib / "quest_windows_gog_(1)"
    for n in ("setup_quest_1.2_(1).exe", "setup_quest_1.2_(1)-1.bin", "setup_hats_1.2_(1).exe",
              "setup_hats_1.2_(1)-1.bin", "patch_quest_1.1_(0)_to_1.2_(1).exe", "stuff/deep/notes.txt", "mods/A/a.7z", "thing.zip", "GOG.url"):
        put(g / n)
    put(g / "Bonus" / "quest_manual.pdf", 2 << 20)
    put(g / "Bonus" / "patch_quest_1.0_(9)_to_1.1_(0).exe")
    for i in range(4):
        put(g / "quest_wallpapers" / f"{i}.jpg", 1 << 20)
    before = files(lib)
    ops, notes = run(lib, tmp_path)
    assert not [o for o in ops if not o.ok], [(o.src, o.problem) for o in ops if not o.ok]
    _j, errors = rn.apply(ops)
    assert not errors
    assert files(lib) == {NEW + "/" + n for n in (
        "", "setup_quest_1.2_(1).exe", "setup_quest_1.2_(1)-1.bin", "GOG.url", "thing.zip", "stuff/", "stuff/deep/",
        "stuff/deep/notes.txt", "DLC/", "DLC/setup_hats_1.2_(1).exe", "DLC/setup_hats_1.2_(1)-1.bin", "Extras/",
        "Extras/quest_manual.pdf", "Extras/quest_wallpapers/", *(f"Extras/quest_wallpapers/{i}.jpg" for i in range(4)),
        "Patches/", "Patches/patch_quest_1.1_(0)_to_1.2_(1).exe", "Patches/patch_quest_1.0_(9)_to_1.1_(0).exe",
        "Mods/", "Mods/A/", "Mods/A/a.7z")}                        # thing.zip isn't one of GOG's extras: not ticked
    again, _n = run(lib, tmp_path)
    assert [o for o in again if o.enabled] == [], again             # done is done
    assert not rn.undo(_j) and files(lib) == before


def test_emptied_folders_go_also_when_the_game_folder_is_renamed(tmp_path, site):
    lib = tmp_path / "lib"
    put(lib / "Quest" / "Base game" / "setup_quest_1.2_(1).exe")
    put(lib / "Quest" / "Hats" / "setup_hats_1.2_(1).exe")
    before = files(lib)
    ops, _n = run(lib, tmp_path)
    j, errors = rn.apply(ops)
    assert not errors, errors
    assert files(lib) == {NEW + "/", NEW + "/setup_quest_1.2_(1).exe", NEW + "/DLC/",
                                         NEW + "/DLC/setup_hats_1.2_(1).exe"}
    assert not rn.undo(j) and files(lib) == before


def test_a_game_inside_another_ones_folder_gets_its_own(tmp_path, site):
    lib = tmp_path / "lib"
    box = lib / "Quest Collection (2001) [v9] [GOG] {igdb-111}"
    put(box / "one" / "setup_quest_1.2_(1).exe")
    put(box / "two" / "setup_second_1.2_(1).exe")
    ops, _n = run(lib, tmp_path)
    _j, errors = rn.apply(ops)
    assert not errors
    assert {p.name for p in lib.iterdir()} == {"Quest Collection (2001) [v1.2] [GOG] {igdb-111}",   # same ID: its name
                                               "Second Thing (2011) [v1.2] [GOG] {igdb-555}"}


def test_what_is_left_alone(tmp_path, site):
    lib = tmp_path / "Downloads"                                    # one loose installer: not "the game's folder"
    put(lib / "setup_quest_1.2_(1).exe")
    ops, notes = run(lib, tmp_path)
    assert not ops and "not renamed" in notes[0]
    put(lib / "other" / "setup_second_1.2_(1).exe")                 # … and with another game inside
    ops, notes = run(lib, tmp_path)
    assert [o.src.name for o in ops] == ["other"] and any("more than one game" in n for n in notes)
    put(lib / "odd" / "setup_unknown.exe")
    assert any("odd: not known to GOG" in n for n in run(lib, tmp_path)[1])
    named = tmp_path / "x" / "My Own Title (1999) [GOG] {igdb-7}"   # a name in the scheme keeps title, year and ID
    put(named / "setup_quest_1.2_(1).exe")
    ops, _n = run(tmp_path / "x", tmp_path)
    assert [o.dst.name for o in ops] == ["My Own Title (1999) [v1.2] [GOG] {igdb-7}"]
    assert not [o for o in run(tmp_path / "x", tmp_path, version=False)[0] if o.enabled]    # (only suggested, below)


def test_titles_versions_and_ids():
    assert gf.clean_title("FINAL ADVENTURE VII: The “End”™") == ("Final Adventure VII - The End", "")
    assert gf.clean_title("THE TOWER OF THE SUN: Remake")[0] == "The Tower of the Sun - Remake"
    assert gf.clean_title("DOOR (2016)") == ("DOOR", "2016")
    assert gf.clean_title("Ten/Ten-2 HD") == ("Ten-Ten-2 HD", "")
    for name, want in (("setup_game_1.10_win_(56780).exe", "1.10"),
                       ("setup_game_2_374751_(64bit)_(35526).exe", "374751"),
                       ("setup_game3_2.0.0.11.exe", "2.0.0.11"), ("setup_game_2025_update_2_(8334).exe", ""),
                       ("setup_game_20240321-110145-gentle-wolf_(80244).exe", ""), ("setup_game_(2021)_(5).exe", ""),
                       ("setup_game_1.0(a)_(3356).exe", "1.0"), ("setup_game_v2.2_(88218).exe", "2.2")):
        assert gf.local_version(name) == want, name
    assert gf.pick_igdb({"5": "whatever"}, "Game") == "5"
    assert gf.pick_igdb({"5": "game-2--1", "6": "game-2"}, "GAME® 2") == "6"
    assert gf.pick_igdb({"5": "game-ii", "6": "game-ii-gold"}, "Game 2: Gold") == "6"
    assert gf.pick_igdb({"5": "game-x", "6": "game-y"}, "Game") == ""
    entry = {"game": {"first_release_date": "2005-01-01", "title": {"*": "Game"}}}
    assert gf.release_year({"title": "GAME™", "global_date": "2012-01-01"}, entry) == "2005"
    assert gf.release_year({"title": "Game Remastered", "global_date": "2012-01-01"}, entry) == "2012"


def test_results_follow_a_moved_installer(tmp_path):
    exe = put(tmp_path / "a" / "setup_x_1.0_(1).exe")
    res = gog.Results(tmp_path / "r.json")
    res.put(gog.Installer(exe), checksums={"state": "intact"})
    res.save()
    os.rename(tmp_path / "a", tmp_path / "b")
    res, moved = gog.Results(tmp_path / "r.json"), gog.Installer(tmp_path / "b" / exe.name)
    assert res.get(moved)["checksums"]["state"] == "intact"
    put(moved.exe, 11)                                              # changed: forgotten
    assert not res.get(moved)


def test_a_wrong_edition_is_suggested_not_ticked(tmp_path, site, monkeypatch):
    lib = tmp_path / "lib"
    f = lib / "Quest (2001) [v1.2] [GOG] {igdb-7}"
    put(f / "setup_quest_1.2_(1).exe")
    site[1]["title"] = "QUEST™ GOTY"
    monkeypatch.setattr(gf, "edition_ids", lambda t, refresh=False: ({1: "99"} if t.get(1) == "QUEST™ GOTY" else {}, ""))
    (op,), _n = run(lib, tmp_path)
    assert not op.enabled and op.ok and op.dst.name == "Quest GOTY (2022) [v1.2] [GOG] {igdb-99}", op
    assert "GOG calls it" in op.reason and "as 99" in op.reason
    f.rename(lib / "Quest - Game of the Year Edition (2001) [v1.2] [GOG] {igdb-7}")     # the right name: only its ID
    (op,), _n = run(lib, tmp_path)
    assert op.dst.name == "Quest - Game of the Year Edition (2001) [v1.2] [GOG] {igdb-99}" and not op.enabled
    op.enabled = True
    assert not rn.apply([op])[1] and not run(lib, tmp_path)[0]      # corrected: nothing more to say


def test_the_other_edition_has_its_own_name(tmp_path, site):
    """GOG keeps two editions of a game as one product: the installer's version tells which one it is."""
    site[1].update(title="Quest", dl_patch=[{"os": "windows", "name": "Quest Enhanced Edition (1/2)", "version": "3.2"}],
                   builds=[{"os": "windows", "version": v, "date_published": d} for v, d in (
                       ("1.0", "2019-01-01"), ("3.0", "2021-04-01"), ("1.2", "2023-02-01"), ("3.2", "2023-02-03"))])
    lib = tmp_path / "lib"
    put(lib / "quest" / "setup_quest_3.2_(1).exe")
    assert [o.dst.name for o in run(lib, tmp_path)[0]] == ["Quest Enhanced Edition (2021) [v3.2] [GOG]"]


def test_same_edition():
    for a, b in (("Quest 2", "Quest II"), ("Quest GOTY", "Quest: Game of the Year Edition"), ("A - B", "A: B™"),
                 ("X/Y-2 HD Remaster", "X-Y-2 HD Remaster")):
        assert gf.same_edition(a, b), (a, b)
    assert not gf.same_edition("Quest", "Quest: Definitive Edition") and not gf.same_edition("Quest XY-2", "Quest X/Y-2")


def test_a_mod_with_an_installer_stays_in_mods(tmp_path, site):
    lib = tmp_path / "lib"
    put(lib / "q" / "setup_quest_1.2_(1).exe")
    put(lib / "q" / "Mods" / "Big Patch" / "setup_second_1.2_(1).exe")
    ops, notes = run(lib, tmp_path)
    assert [(o.src.name, o.dst.name) for o in ops] == [("q", NEW)] and not notes
