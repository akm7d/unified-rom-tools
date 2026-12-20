"""Is there a newer official update than the one you have?

* Switch: the public, key-free title database (github.com/blawar/titledb, ``versions.json``: base Title ID ->
  {version: release date}). Downloaded once a day into the cache folder (~1.7 MB); nothing about your library
  is sent anywhere.
* Wii U: a list that comes with the apps (wiiu_updates_data.py, from wiiubrew.org's title database): update title ID ->
  versions, without dates.
* PS4: there's no public source that can be read without Sony's own signing key, so instead the Verifier offers
  to open the game's patch page (orbispatches.com) in your browser.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import CACHE_DIR

TITLEDB_URL = "https://raw.githubusercontent.com/blawar/titledb/master/versions.json"
PS4_PATCH_PAGE = "https://orbispatches.com/{title_id}"


@dataclass
class Latest:
    base_id: str
    version: int          # raw Switch version (65536 per update)
    date: str             # release date "YYYY-MM-DD"


def _versions_file() -> Path:
    return CACHE_DIR / "titledb-versions.json"


class NoList(Exception):
    """The Switch update list hasn't been downloaded yet (Settings → Game Updates → Update Now)."""


def _meta_file() -> Path:
    return CACHE_DIR / "titledb-versions.meta.json"


def _meta() -> dict:
    try:
        return json.loads(_meta_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_meta(**vals) -> None:
    m = {**_meta(), **vals}
    _meta_file().parent.mkdir(parents=True, exist_ok=True)
    _meta_file().write_text(json.dumps(m), encoding="utf-8")


def list_status() -> dict:
    """What's on this computer: {"exists", "when" (downloaded, epoch), "checked" (last asked for a newer one),
    "size" (bytes), "games"}."""
    f = _versions_file()
    if not f.is_file():
        return {"exists": False, "when": 0, "checked": _meta().get("checked", 0), "size": 0, "games": 0}
    try:
        games = len(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        games = 0
    st = f.stat()
    return {"exists": True, "when": st.st_mtime, "checked": max(_meta().get("checked", 0), st.st_mtime),
            "size": st.st_size, "games": games}


def delete_list() -> bool:
    _meta_file().unlink(missing_ok=True)
    try:
        _versions_file().unlink()
        return True
    except FileNotFoundError:
        return False


def switch_versions() -> dict:
    """{base id (lower-case): {version str: date}} from the copy on this computer. Never downloads: that's done by
    refresh_list (Settings → Game Updates, or when an app starts if Settings say so). Raises NoList without a copy."""
    f = _versions_file()
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NoList("the Switch update list hasn't been downloaded yet (Settings → Game Updates → Update Now)") from None
    except ValueError as exc:
        raise NoList(f"the downloaded Switch update list can't be read ({exc}); update it in Settings → Game "
                     f"Updates") from None


def refresh_list(timeout: int = 60) -> str:
    """Ask for a newer list; it's only downloaded when it changed (the server says whether). Returns "updated" or
    "unchanged". Raises OSError / ValueError when it can't be had; the copy on this computer is kept then."""
    import urllib.error
    f = _versions_file()
    m = _meta()
    headers = {"User-Agent": "romtools"}
    if f.is_file() and m.get("etag"):
        headers["If-None-Match"] = m["etag"]
    req = urllib.request.Request(TITLEDB_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            etag = resp.headers.get("ETag", "")
    except urllib.error.HTTPError as exc:
        if exc.code == 304:                         # not changed since the copy here
            _save_meta(checked=time.time())
            return "unchanged"
        raise
    json.loads(data)                                # only keep it if it parses
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(f)
    _save_meta(etag=etag, checked=time.time())
    return "updated"


def refresh_due() -> bool:
    """Should an app that starts look for a newer list (Settings → Game Updates)?"""
    from .config import get_config
    days = get_config()["titledb_refresh_days"]
    if days is None or days < 0:
        return False
    st = list_status()
    return not st["exists"] or time.time() - st["checked"] >= days * 86400


def switch_latest(base_id: str, db: dict) -> Latest | None:
    vers = db.get(base_id.lower()) or {}
    if not vers:
        return None
    v = max(vers, key=lambda k: int(k))
    return Latest(base_id.upper(), int(v), vers[v])


UPDATE_STEP = 65536      # a Switch update's version goes up by this much each time: v262144 is update 4

CURRENT, NEWER, NONE_RELEASED, UNKNOWN, MERGED = "current", "newer", "none released", "unknown", "merged"


def merged_version(game_display: str) -> str:
    """A game without a separate update whose own data shows a version past 1.0.x has one merged in (some tools build
    "merged" packages whose records still say version 0). Returns that version, or "" for a plain base game."""
    v = (game_display or "").strip()
    return v if v and not (v == "1.0" or v.startswith("1.0.") or v.startswith("1.00")) else ""


def _when(date: str) -> str:
    """"2024-02-01" -> "1 Feb 2024" (as it was if it isn't a date)."""
    import datetime
    try:
        d = datetime.date.fromisoformat(date)
    except (TypeError, ValueError):
        return date or "date unknown"
    return f"{d.day} {d.strftime('%b')} {d.year}"


def describe(latest: Latest | None, mine: int, mine_display: str = "", merged: str = "") -> tuple[str, str, str]:
    """(state, short text for the Update column, longer text for its tooltip). ``mine``: the raw version of the newest
    update you have (0 = none); ``mine_display``: its version as the game shows it ("1.6.0"); ``merged``: the version
    the game shows when an update is merged into it (see merged_version)."""
    src = "From the public Switch title list (github.com/blawar/titledb), checked at most once a day."
    if latest is None:
        return UNKNOWN, "Not in the update list", "This game isn't in the title list, so it can't be compared.\n" + src
    newest, have = latest.version // UPDATE_STEP, mine // UPDATE_STEP
    when = _when(latest.date)
    yours = f"update {have}" + (f" ({mine_display})" if mine_display else "") if mine else "none"
    if newest == 0:
        return NONE_RELEASED, "No updates released", "No update has been released for this game.\n" + src
    if merged and not mine:
        return MERGED, f"Update merged in ({merged}) · newest is update {newest} ({when})", \
            (f"An update is merged into this package: the game's own data shows version {merged}, although the "
             f"package's records still say version 0 (some tools build merged packages like that). Which update number "
             f"that is can't be read from the package, so it isn't compared. The newest update is update {newest}, "
             f"released {when}: if that's newer than {merged}, there's a newer one.\n" + src)
    if mine >= latest.version:
        return CURRENT, f"Up to date (update {newest}, {when})", \
            f"You have the newest update: update {newest}" + (f" ({mine_display})" if mine_display else "") + \
            f", released {when}.\n" + src
    return NEWER, f"Update {newest} available ({when}) · you have {'none' if not mine else have}", \
        f"A newer update is out: update {newest}, released {when}. You have {yours}.\n" + src


def describe_wiiu(base_id: str, mine: int) -> tuple[str, str, str]:
    """(state, text, tooltip) for a Wii U game, like describe(). ``mine``: the newest update you have (0 = none).
    Versions are shown as they are: their steps are mostly, but not always, 16."""
    from .wiiu_updates_data import AS_OF, VERSIONS
    src = f"From the list of Wii U updates that comes with this app (wiiubrew.org's title database, {AS_OF})."
    known = VERSIONS.get("0005000E" + base_id[8:].upper())
    if not known:
        return UNKNOWN, "No update listed" + (f" · you have v{mine}" if mine else ""), \
            "The list has no update for this game. Most likely none was released, but the list may miss one.\n" + src
    newest = max(known)
    if mine > newest:
        return CURRENT, f"Up to date (v{mine})", \
            f"You have update v{mine}, newer than the newest one in the list (v{newest}).\n" + src
    if mine == newest:
        return CURRENT, f"Up to date (v{newest})", f"You have the newest update, v{newest}.\n" + src
    return NEWER, f"Update v{newest} available · you have {f'v{mine}' if mine else 'none'}", \
        f"A newer update exists: v{newest}. You have {f'v{mine}' if mine else 'no update for this game'}.\n" + src


def ps4_patch_page(title_id: str) -> str:
    return PS4_PATCH_PAGE.format(title_id=title_id)
