"""Finding out that a downloaded DAT is out of date (the server is replaced by files here)."""

import io
import urllib.request

import pytest

from romtools import datmanager as dm
from romtools.config import DAT_DIR
from romtools.systems import BY_ID

GB = BY_ID["gb"]


def dat(games, name="Nintendo - Game Boy"):
    return (f'<?xml version="1.0"?><datafile><header><name>{name}</name></header>' + "".join(
        f'<game name="{g}"><rom name="{g}.gb" size="4" sha1="{h * 40}"/></game>' for g, h in games.items()) +
        "</datafile>").encode()


@pytest.fixture
def server(monkeypatch):
    for f in DAT_DIR.glob("*") if DAT_DIR.is_dir() else []:
        f.unlink()
    st = {"data": dat({"A": "1", "B": "2"}), "etag": '"v1"', "gets": 0, "down": False}

    class Resp(io.BytesIO):
        headers: dict = {}

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def urlopen(req, timeout=0):
        if st["down"]:
            raise OSError("no network")
        head = req.get_method() == "HEAD"
        st["gets"] += not head
        r = Resp(b"" if head else st["data"])
        r.headers = {"ETag": st["etag"]}
        return r
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return st


def test_up_to_date_needs_no_download(server):
    path = dm.download(GB)
    assert server["gets"] == 1 and dm.check_update(GB).state == "current" and server["gets"] == 1
    assert dm.downloaded_dats() == [(GB, path)] and dm.oldest_check_days() == 0


def test_new_version_is_compared_and_only_replaced_when_asked(server):
    path = dm.download(GB)
    old = path.read_bytes()
    server["data"], server["etag"] = dat({"A": "9", "C": "3", "D": "4"}), '"v2"'
    u = dm.check_update(GB)
    assert (u.state, u.added, u.changed, u.removed) == ("new", 2, 1, 1) and path.read_bytes() == old
    dm.discard_update(u)
    assert path.read_bytes() == old and not list(DAT_DIR.glob("*.new"))
    u = dm.check_update(GB)                          # still out of date
    assert u.state == "new"
    dm.apply_update(u)
    assert path.read_bytes() == server["data"] and dm.check_update(GB).state == "current"


def test_dat_from_before_versions_were_remembered(server):
    path = dm.download(GB)
    (DAT_DIR / "dat-info.json").unlink()
    assert dm.check_update(GB).state == "current"     # same games: nothing to ask, and its version is known now
    gets = server["gets"]
    assert dm.check_update(GB).state == "current" and server["gets"] == gets
    assert path.is_file()


def test_bad_answers_change_nothing(server):
    path = dm.download(GB)
    old = path.read_bytes()
    server["data"], server["etag"] = b"<html>rate limited</html>", '"x"'
    assert dm.check_update(GB).state == "error"
    server["data"] = dat({})
    assert dm.check_update(GB).state == "error"
    server["down"] = True
    assert dm.check_update(GB).state == "error"
    assert path.read_bytes() == old and not list(DAT_DIR.glob("*.new"))


def test_wii_u_dat_isnt_offered_for_download():
    """Redump catalogues Wii U discs but doesn't publish the DAT: asking for it only returns an error page."""
    from romtools.systems import BY_ID, UNVERIFIABLE_HINT
    wiiu = BY_ID["wiiu"]
    assert wiiu.url == "" and "add the DAT yourself" in wiiu.label and "Add DAT File" in UNVERIFIABLE_HINT["wiiu"]
    assert BY_ID["wii"].url.endswith("/datfile/wii/")          # the others still download


def test_an_error_page_instead_of_a_dat_is_explained():
    from romtools import datmanager as dm
    page = (b"<html><head><title>redump.org &bull; Error</title></head><body><div>System &quot;wiiu&quot; "
            b"doesn&#039;t exist.</div></body></html>")
    assert dm._why_not_a_dat(page) == 'the server has no DAT for it (it says: System "wiiu" doesn\'t exist.)'
    assert "log in" in dm._why_not_a_dat(b"<html><title>Log in</title></html>")
    assert "web page instead of a DAT" in dm._why_not_a_dat(b"<html><title>Busy</title></html>")
