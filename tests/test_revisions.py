"""Newer revisions of a game in your DATs (Rev 1, Rev A, v1.1 …)."""

from romtools.revisions import RevisionIndex, describe, revision


def test_revision_names_are_understood():
    assert revision("Super Mario Bros. 3 (USA)") .key == () and revision("Super Mario Bros. 3 (USA)").label == "the original"
    r = revision("Super Mario Bros. 3 (USA) (Rev 1)")
    assert (r.base, r.key, r.label) == ("Super Mario Bros. 3 (USA)", (1,), "Rev 1")
    assert revision("Game (Europe) (Rev A)").key == (1,) < revision("Game (Europe) (Rev B)").key
    assert revision("Game (World) (v1.1)").key < revision("Game (World) (v1.10)").key
    assert revision("Metal Gear Solid (USA) (Disc 1) (Rev 1)").base == "Metal Gear Solid (USA) (Disc 1)"
    for not_a_revision in ("Armored Core - Nexus (USA) (Disc 2) (Revolution)", "Analog Controller Service Disc (Revised) (USA)"):
        assert revision(not_a_revision).key == ()


def test_newer_revision_of_the_same_release_only():
    games = [("NES", "Game (USA)"), ("NES", "Game (USA) (Rev 1)"), ("NES", "Game (USA) (Rev 2)"),
             ("NES", "Game (Europe)"), ("NES", "Game (USA) (Beta)"), ("NES", "Other (USA)"), ("NES", "Other (USA)"),
             ("SNES", "Game (USA)")]
    idx = RevisionIndex(games)
    state, text, tip = describe(idx.newest("NES", "Game (USA) (Rev 1)"))
    assert (state, text) == ("newer", "Newer revision in the DAT: Rev 2 · you have Rev 1")
    assert "Game (USA) (Rev 2)" in tip and "no download needed" in tip
    assert describe(idx.newest("NES", "Game (USA) (Rev 2)"))[:2] == ("current", "Newest revision (Rev 2)")
    assert describe(idx.newest("NES", "Game (Europe)")) is None              # another region: its own release
    assert describe(idx.newest("NES", "Game (USA) (Beta)")) is None          # a beta isn't a revision
    assert describe(idx.newest("NES", "Other (USA)")) is None                # listed twice, still one revision
    assert describe(idx.newest("SNES", "Game (USA)")) is None                # another DAT


def test_check_game_updates_shows_revisions_for_any_system(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip("PySide6")
    from romtools import scanner as sc
    from romtools.config import get_config
    from romtools.gui.common import make_app
    make_app("test", "rom-verifier")
    from romtools.gui.verifier import C_UPDATE, VerifierWindow
    v = VerifierWindow()

    def row(name, status=sc.VERIFIED):
        r = sc.Result(sc.Item("nes", tmp_path / f"{name}.nes", "file"), status, game=name, dat="NES")
        v.model.add(r)
        return r
    old, new, alone = row("Game (USA)"), row("Game (USA) (Rev 1)"), row("Solo (USA)")
    bad = row("Game (Japan)", sc.BAD)
    idx = RevisionIndex([("NES", n) for n in ("Game (USA)", "Game (USA) (Rev 1)", "Solo (USA)", "Game (Japan)",
                                              "Game (Japan) (Rev 1)")])
    v._show_updates([], None, [old, new, alone], idx)
    cell = lambda r: v.model.data(v.model.index(v.model.rows.index(r), C_UPDATE))
    assert cell(old) == "Newer revision in the DAT: Rev 1 · you have the original"
    assert cell(new) == "Newest revision (Rev 1)" and cell(alone) == "" and cell(bad) == ""
    assert v.banner.state == "warn" and "1 has a newer revision" in v.banner.text.text()
    v.banner.button.click()
    assert v.proxy.rowCount() == 1
    v.close()
