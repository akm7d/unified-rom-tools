from pathlib import Path

from romtools import renamer as rn


def files(d: Path) -> list[str]:
    return sorted(str(p.relative_to(d)) for p in d.rglob("*"))


def test_validate_flags_conflicts(tmp_path):
    (tmp_path / "a.sfc").write_bytes(b"a")
    (tmp_path / "b.sfc").write_bytes(b"b")
    (tmp_path / "c.sfc").write_bytes(b"c")
    (tmp_path / "keep.sfc").write_bytes(b"k")
    ops = rn.validate([rn.Op(tmp_path / "a.sfc", tmp_path / "keep.sfc"),       # target exists (not renamed away)
                       rn.Op(tmp_path / "b.sfc", tmp_path / "x.sfc"),
                       rn.Op(tmp_path / "c.sfc", tmp_path / "x.sfc"),          # two items -> same name
                       rn.Op(tmp_path / "a.sfc", tmp_path / "sub" / "a.sfc")])  # moves need move=True
    assert ops[0].problem == "target already exists"
    assert ops[1].problem == ops[2].problem == "two items would get this name"
    assert ops[3].problem == "must stay in the same folder"


def test_apply_and_undo_restores_everything(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in ("Game (USA) (1).sfc", "other.sfc", "Case.SFC"):
        (lib / n).write_bytes(n.encode())
    before = files(lib)
    ops = [rn.Op(lib / "Game (USA) (1).sfc", lib / "Game (USA).sfc"),
           rn.Op(lib / "Case.SFC", lib / "Case.sfc"),                          # case-only rename
           rn.Op(lib / "other.sfc", lib / "New Folder" / "other.sfc", move=True)]
    jpath, errors = rn.apply(ops)
    assert not errors
    assert (lib / "Game (USA).sfc").read_bytes() == b"Game (USA) (1).sfc"
    assert (lib / "New Folder" / "other.sfc").exists()
    assert "Case.sfc" in [p.name for p in lib.iterdir()]
    assert not rn.undo(jpath)
    assert files(lib) == before                       # the folder made for the move is gone again


def test_chained_renames_are_allowed(tmp_path):
    (tmp_path / "a.sfc").write_bytes(b"a")
    (tmp_path / "b.sfc").write_bytes(b"b")
    ops = rn.validate([rn.Op(tmp_path / "a.sfc", tmp_path / "b.sfc"), rn.Op(tmp_path / "b.sfc", tmp_path / "c.sfc")])
    assert all(o.ok for o in ops)                     # b.sfc is freed by the second rename


def test_apply_never_overwrites(tmp_path):
    (tmp_path / "a.nes").write_bytes(b"a")
    (tmp_path / "b.nes").write_bytes(b"b")
    _j, _err = rn.apply([rn.Op(tmp_path / "a.nes", tmp_path / "b.nes")])
    assert (tmp_path / "b.nes").read_bytes() == b"b" and (tmp_path / "a.nes").exists()


def test_cleanup_rules():
    r = rn.Rules(strip_dup_suffix=True, underscores=True, collapse_spaces=True, cifs_safe=True, the_suffix=True)
    assert rn.apply_rules("The Legend of X - Y (USA) (1).sfc", r) == "Legend of X, The - Y (USA).sfc"
    assert rn.apply_rules("Some_Game_3.nsp", r) == "Some Game 3.nsp"
    assert ":" not in rn.apply_rules("Title: Sub.iso", r)


def test_chains_and_swaps_apply_and_undo(tmp_path):
    (tmp_path / "a.sfc").write_bytes(b"a")
    (tmp_path / "b.sfc").write_bytes(b"b")
    (tmp_path / "x.sfc").write_bytes(b"x")
    (tmp_path / "y.sfc").write_bytes(b"y")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    ops = [rn.Op(tmp_path / "a.sfc", tmp_path / "b.sfc"), rn.Op(tmp_path / "b.sfc", tmp_path / "c.sfc"),  # chain
           rn.Op(tmp_path / "x.sfc", tmp_path / "y.sfc"), rn.Op(tmp_path / "y.sfc", tmp_path / "x.sfc")]  # swap
    jpath, errors = rn.apply(ops)
    assert not errors
    after = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert after == {"b.sfc": b"a", "c.sfc": b"b", "y.sfc": b"x", "x.sfc": b"y"}
    assert not rn.undo(jpath)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_move_never_replaces_a_file_of_the_same_name(tmp_path):
    """The exception for names that differ only in case is for one folder; in another folder it's another file."""
    from romtools import renamer as rn
    a, b = tmp_path / "a" / "Game.pkg", tmp_path / "b" / "Game.pkg"
    for f, d in ((a, b"new"), (b, b"precious")):
        f.parent.mkdir()
        f.write_bytes(d)
    op = rn.Op(a, b, move=True)
    assert rn.validate([op])[0].problem == "target already exists"
    import pytest
    with pytest.raises(FileExistsError):
        rn._rename(a, b)
    with pytest.raises(FileExistsError):
        rn._rename(a, tmp_path / "b" / "Game.pkg")
    assert a.read_bytes() == b"new" and b.read_bytes() == b"precious"
    c = tmp_path / "a" / "game.PKG"
    rn._rename(a, c)                    # only the case: still works
    assert c.read_bytes() == b"new"


def test_empty_folders_are_found_removed_and_made_again(tmp_path):
    from romtools import renamer as rn
    lib = tmp_path / "lib"

    def put(rel, data=b"x"):
        f = lib / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        return f
    a = put("dl/deep/er/a.sfc")
    put("dl/pic/cover.jpg")
    put("hid/.hidden")
    put("ps3/Game/PS3_GAME/PARAM.SFO")
    (lib / "ps3/Game/PS3_GAME/USRDIR/empty").mkdir(parents=True)        # a game's own empty folder
    (lib / "old/older").mkdir(parents=True)
    (lib / "snes").mkdir()                                              # a system's folder stays, empty or not
    (lib / "snes/nothing").mkdir()
    others = {lib / "dl", lib / "hid", lib / "old"}
    tree = rn.FolderTree([lib / "snes", lib / "ps3", *sorted(others)], others)
    move = rn.Op(a, lib / "snes" / "a.sfc", move=True)
    ops = rn.validate([move])
    dirs = rn.plan_empty_folders(tree, ops)
    assert [str(o.src.relative_to(lib)).replace("\\", "/") for o in dirs] == \
        ["snes/nothing", "dl/deep/er", "dl/deep", "old/older", "old"]
    move.enabled = False                                                # not moved: its folders stay
    assert {o.src.name for o in rn.plan_empty_folders(tree, ops)} == {"nothing", "older", "old"}
    move.enabled = True
    put("old/older/just arrived.txt")                                   # filled after the preview: it stays too
    j, errs = rn.apply(ops + dirs)
    assert not errs
    assert not (lib / "dl/deep").exists() and not (lib / "snes/nothing").exists()
    assert (lib / "old/older/just arrived.txt").is_file() and (lib / "dl/pic/cover.jpg").is_file()
    assert (lib / "ps3/Game/PS3_GAME/USRDIR/empty").is_dir()
    assert rn.undo(j) == []
    assert a.is_file() and (lib / "snes/nothing").is_dir()


# ---------------------------------------------------------------- cue / bin sets (they were never renamed before 1.19.0)

def _cueset(tmp_path, cue_name, tracks, dat_tracks, game="Some Disc (USA)", cue_text=None, crlf=False):
    """A cue sheet with its .bin tracks on disk, and the result a scan gives it."""
    from romtools import scanner as sc
    from romtools.hashing import Entry, HashSet
    for t in tracks:
        (tmp_path / t).write_bytes(b"x" * 2352)
    nl = "\r\n" if crlf else "\n"
    text = cue_text or "".join(f'FILE "{t}" BINARY{nl}  TRACK {i:02d} {"MODE2/2352" if i == 1 else "AUDIO"}{nl}'
                               f"    INDEX 01 00:00:00{nl}" for i, t in enumerate(tracks, 1))
    cue = tmp_path / cue_name
    cue.write_bytes(text.encode("utf-8"))
    item = sc.Item("psx", cue, "cueset", [tmp_path / t for t in tracks])
    ers = [sc.EntryResult(Entry(t, HashSet(2352, "00000000", "", "")), d) for t, d in zip(tracks, dat_tracks)]
    return sc.Result(item, sc.MISNAMED, game, "Sony - PlayStation", entries=ers)


def test_cue_with_right_track_names_is_renamed(tmp_path):
    import romtools.renamer as rn
    tracks = [f"Some Disc (USA) (Track {i}).bin" for i in (1, 2)]
    r = _cueset(tmp_path, "somedisc.cue", tracks, tracks)
    ops = rn.validate(rn.plan_from_results([r]))
    assert [(o.src.name, o.dst.name, o.kind) for o in ops] == [("somedisc.cue", "Some Disc (USA).cue", rn.FILE)]
    assert all(o.ok for o in ops)


def test_misnamed_tracks_are_renamed_and_the_cue_rewritten_and_undone_exactly(tmp_path):
    import romtools.renamer as rn
    old = ["somedisc 1.bin", "somedisc 2.bin"]
    new = ["Some Disc (USA) (Track 1).bin", "Some Disc (USA) (Track 2).bin"]
    r = _cueset(tmp_path, "somedisc.cue", old, new, crlf=True)
    before = (tmp_path / "somedisc.cue").read_bytes()
    ops = rn.validate(rn.add_playlist_ops(rn.plan_from_results([r])))
    kinds = sorted((o.src.name, o.dst.name, o.kind) for o in ops)
    assert kinds == [("somedisc 1.bin", new[0], rn.FILE), ("somedisc 2.bin", new[1], rn.FILE),
                     ("somedisc.cue", "Some Disc (USA).cue", rn.CUE_EDIT)]
    jpath, errors = rn.apply(ops)
    assert not errors
    cue = (tmp_path / "Some Disc (USA).cue").read_bytes()
    assert b'FILE "Some Disc (USA) (Track 1).bin" BINARY\r\n' in cue and b"somedisc" not in cue    # line ends kept
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(new + ["Some Disc (USA).cue"])
    assert not rn.undo(jpath)
    assert (tmp_path / "somedisc.cue").read_bytes() == before                                 # byte for byte
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(old + ["somedisc.cue"])


def test_playlist_follows_a_renamed_cue(tmp_path):
    import romtools.renamer as rn
    tracks = ["Some Disc (USA) (Disc 1) (Track 1).bin"]
    r = _cueset(tmp_path, "disc1.cue", tracks, tracks, game="Some Disc (USA) (Disc 1)")
    (tmp_path / "Some Disc.m3u").write_text("disc1.cue\n")
    ops = rn.validate(rn.add_playlist_ops(rn.plan_from_results([r])))
    m3u = next(o for o in ops if o.kind == rn.M3U_EDIT)
    assert m3u.new_text == "Some Disc (USA) (Disc 1).cue\n"
    assert not rn.apply(ops)[1] and (tmp_path / "Some Disc (USA).m3u").exists()


def test_cue_set_not_renamed_when_it_isnt_misnamed_or_is_left_alone(tmp_path):
    import dataclasses
    import romtools.renamer as rn
    from romtools import scanner as sc
    tracks = ["Some Disc (USA) (Track 1).bin"]
    r = _cueset(tmp_path, "x.cue", tracks, tracks)
    assert rn.plan_from_results([dataclasses.replace(r, status=sc.VERIFIED)]) == []
    assert rn.plan_from_results([dataclasses.replace(r, item=dataclasses.replace(r.item, keep="bios"))]) == []
