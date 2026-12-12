"""ROM Renamer → Game folders: games of several files get a folder of their own (made-up games only)."""

import hashlib

import romtools.renamer as rn
from romtools import scanner as sc


def put(p, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def cueset(folder, stem, tracks=2, crlf=False):
    nl = "\r\n" if crlf else "\n"
    names = [f"{stem} (Track {i}).bin" for i in range(1, tracks + 1)]
    for n in names:
        put(folder / n, n.encode())
    put(folder / f"{stem}.cue", "".join(f'FILE "{n}" BINARY{nl}  TRACK {i:02d} AUDIO{nl}'
                                        for i, n in enumerate(names, 1)).encode())
    return names


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha1(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def plan(folder, opts=None, ops=(), root=None):
    items = sc._items_in("psx", folder)
    out, _notes = rn.plan_game_folders(items, list(ops), opts or rn.FolderOptions(), root)
    return rn.validate(rn.add_playlist_ops(out))


def moves(ops, base):
    return sorted((str(o.src.relative_to(base)), str(o.dst.relative_to(base)), o.kind) for o in ops)


def test_a_cue_with_its_tracks_gets_a_folder_and_single_files_dont(tmp_path):
    lib = tmp_path / "psx"
    cueset(lib, "Fake Racer (USA)")
    put(lib / "Fake Racer (USA).sbi")
    put(lib / "Solo Game (USA).chd")
    ops = plan(lib, root=tmp_path)
    assert moves(ops, lib) == [
        ("Fake Racer (USA) (Track 1).bin", "Fake Racer (USA)/Fake Racer (USA) (Track 1).bin", rn.FILE),
        ("Fake Racer (USA) (Track 2).bin", "Fake Racer (USA)/Fake Racer (USA) (Track 2).bin", rn.FILE),
        ("Fake Racer (USA).cue", "Fake Racer (USA)/Fake Racer (USA).cue", rn.FILE),
        ("Fake Racer (USA).sbi", "Fake Racer (USA)/Fake Racer (USA).sbi", rn.FILE)]
    assert all(o.ok for o in ops)
    assert plan(lib, rn.FolderOptions(tracks=False), root=tmp_path) == []


def test_multi_disc_game_gets_one_folder_and_a_playlist_and_undo_restores_everything(tmp_path):
    lib = tmp_path / "psx"
    for d in (1, 2, 3):
        cueset(lib, f"Fake Quest (USA) (Disc {d})", tracks=1)
    put(lib / "Other Game (USA).chd")
    before = tree(tmp_path)
    ops = plan(lib, root=tmp_path)
    new = [o for o in ops if o.kind == rn.M3U_NEW]
    assert len(new) == 1 and new[0].dst == lib / "Fake Quest (USA)" / "Fake Quest (USA).m3u"
    assert new[0].new_text == "".join(f"Fake Quest (USA) (Disc {d}).cue\n" for d in (1, 2, 3))
    assert {o.dst.parent.name for o in ops} == {"Fake Quest (USA)"} and all(o.ok for o in ops)
    jpath, errors = rn.apply(ops)
    assert not errors
    assert sorted(p.name for p in (lib / "Fake Quest (USA)").iterdir()) == sorted(
        [f"Fake Quest (USA) (Disc {d}){x}" for d in (1, 2, 3) for x in (".cue", " (Track 1).bin")] +
        ["Fake Quest (USA).m3u"])
    assert plan(lib, root=tmp_path) == []                       # a second run has nothing to do
    assert not rn.undo(jpath)
    assert tree(tmp_path) == before and not (lib / "Fake Quest (USA)").exists()


def test_disc_order_is_natural_and_chds_work(tmp_path):
    lib = tmp_path / "psx"
    for d in (1, 2, 10):
        put(lib / f"Long Saga (Europe) (Disc {d}).chd")
    ops = plan(lib, root=tmp_path)
    m3u = next(o for o in ops if o.kind == rn.M3U_NEW)
    assert m3u.new_text.splitlines() == [f"Long Saga (Europe) (Disc {d}).chd" for d in (1, 2, 10)]


def test_playlist_only_keeps_the_discs_where_they_are(tmp_path):
    lib = tmp_path / "psx"
    for d in (1, 2):
        put(lib / f"Fake Quest (USA) (Disc {d}).chd")
    ops = plan(lib, rn.FolderOptions(discs=False), root=tmp_path)
    assert [(o.kind, o.dst) for o in ops] == [(rn.M3U_NEW, lib / "Fake Quest (USA).m3u")]
    assert not rn.apply(ops)[1] and (lib / "Fake Quest (USA).m3u").read_text() == \
        "Fake Quest (USA) (Disc 1).chd\nFake Quest (USA) (Disc 2).chd\n"
    assert plan(lib, rn.FolderOptions(discs=False), root=tmp_path) == []   # it has one now


def test_an_existing_playlist_is_moved_in_not_duplicated(tmp_path):
    lib = tmp_path / "psx"
    for d in (1, 2):
        put(lib / f"Fake Quest (USA) (Disc {d}).chd")
    put(lib / "fq.m3u", b"Fake Quest (USA) (Disc 1).chd\r\nFake Quest (USA) (Disc 2).chd\r\n")
    ops = plan(lib, root=tmp_path)
    assert not [o for o in ops if o.kind == rn.M3U_NEW]
    edit = next(o for o in ops if o.kind == rn.M3U_EDIT)
    assert edit.dst == lib / "Fake Quest (USA)" / "Fake Quest (USA).m3u"
    assert edit.raw == b"Fake Quest (USA) (Disc 1).chd\r\nFake Quest (USA) (Disc 2).chd\r\n"    # line ends kept
    assert not rn.apply(ops)[1] and (lib / "Fake Quest (USA)" / "Fake Quest (USA).m3u").exists()


def test_esde_names_the_folder_like_the_file_it_launches(tmp_path):
    lib = tmp_path / "psx"
    for d in (1, 2):
        put(lib / f"Fake Quest (USA) (Disc {d}).chd")
    cueset(lib, "Fake Racer (USA)")
    ops = plan(lib, rn.FolderOptions(esde=True), root=tmp_path)
    dsts = {str(o.dst.relative_to(lib)) for o in ops}
    assert "Fake Quest (USA).m3u/Fake Quest (USA).m3u" in dsts
    assert "Fake Quest (USA).m3u/Fake Quest (USA) (Disc 1).chd" in dsts
    assert "Fake Racer (USA).cue/Fake Racer (USA).cue" in dsts


def test_games_already_in_their_own_folder_stay(tmp_path):
    lib = tmp_path / "psx"
    cueset(lib / "my racer", "Fake Racer (USA)")
    put(lib / "my racer" / "cover.jpg")
    for d in (1, 2):
        put(lib / "saga" / f"Long Saga (Europe) (Disc {d}).chd")
    ops = plan(lib / "my racer", root=tmp_path) + plan(lib / "saga", root=tmp_path)
    assert [(o.kind, o.dst.relative_to(lib)) for o in ops] == [(rn.M3U_NEW, rn.Path("saga/Long Saga (Europe).m3u"))]


def test_ccd_img_sub_and_dat_renames_go_together(tmp_path):
    lib = tmp_path / "psx"
    for x in (".ccd", ".img", ".sub"):
        put(lib / f"rally{x}")
    items = sc._items_in("psx", lib)
    dat = [rn.Op(lib / f"rally{x}", lib / f"Fake Rally (Japan){x}", "DAT match", system="psx")
           for x in (".ccd", ".img", ".sub")]
    out, _n = rn.plan_game_folders(items, dat, rn.FolderOptions(), tmp_path)
    assert sorted(str(o.dst.relative_to(lib)) for o in rn.validate(out)) == [
        f"Fake Rally (Japan)/Fake Rally (Japan){x}" for x in (".ccd", ".img", ".sub")]
    assert all("Game folder" in o.reason and o.reason.startswith("DAT") for o in out)


def test_a_lone_disc_one_is_not_a_multi_disc_game(tmp_path):
    lib = tmp_path / "psx"
    put(lib / "Fake Quest (USA) (Disc 1).chd")
    assert plan(lib, root=tmp_path) == []
