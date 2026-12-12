"""Newer revisions from your DATs: No-Intro and Redump name re-releases of a game "(Rev 1)", "(Rev A)" or "(v1.1)". A game
whose DAT also lists a later revision of the same release (same title, region and other tags) has a newer one - found
without any download.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# "(Rev 1)", "(Rev A)", "(Rev 1.1)", "(v1.1)", "(v1.0.2)", "(Version 1.1)"
_REV = re.compile(r"\s*\((?:Rev\s+([0-9A-Z]+(?:\.[0-9]+)*)|v(?:ersion)?\s?([0-9]+(?:\.[0-9]+)*[a-z]?))\)", re.I)


@dataclass(frozen=True)
class Revision:
    base: str           # the name without its revision: same base = same release
    key: tuple          # for ordering: () = the original, then (1,), (1, 1), (2,) ...
    label: str          # "Rev 2", "v1.1", "the original"


def _numbers(text: str) -> tuple:
    out = []
    for part in text.split("."):
        if part.isdigit():
            out.append(int(part))
        elif len(part) == 1 and part.isalpha():
            out.append(ord(part.upper()) - ord("A") + 1)        # Rev A is the first re-release, like Rev 1
        else:
            m = re.match(r"(\d+)([a-z])$", part, re.I)
            out += [int(m.group(1)), ord(m.group(2).lower()) - ord("a") + 1] if m else [0]
    return tuple(out)


def revision(name: str) -> Revision:
    m = _REV.search(name)
    if not m:
        return Revision(name.strip(), (), "the original")
    rev, ver = m.group(1), m.group(2)
    base = (name[:m.start()] + name[m.end():]).strip()
    return Revision(base, _numbers(rev or ver), f"Rev {rev}" if rev else f"v{ver}")


class RevisionIndex:
    """Every release in some DATs with all its revisions, newest last."""

    def __init__(self, games) -> None:
        """``games``: (DAT name, game name) pairs."""
        self._by: dict[tuple[str, str], list[tuple[tuple, str]]] = {}
        for dat, name in games:
            r = revision(name)
            revs = self._by.setdefault((dat, r.base.lower()), [])
            if (r.key, name) not in revs:          # some DATs list a game twice
                revs.append((r.key, name))
        for v in self._by.values():
            v.sort()

    def newest(self, dat: str, name: str) -> tuple[Revision, str, list[str]] | None:
        """(your revision, the newest game name, all revision names) when the DAT lists more than one revision of
        this release; None otherwise."""
        mine = revision(name)
        revs = self._by.get((dat, mine.base.lower()), [])
        if len({k for k, _n in revs}) < 2:          # only one revision (two names with the same one aren't newer)
            return None
        return mine, revs[-1][1], [n for _k, n in revs]


def describe(found: tuple[Revision, str, list[str]] | None) -> tuple[str, str, str] | None:
    """(state, short text for the Update column, tooltip) like updates.describe, or None for a game with only one
    revision."""
    if found is None:
        return None
    mine, newest_name, names = found
    newest = revision(newest_name)
    listed = "\n".join(f"• {n}" for n in names)
    src = "From your DATs (No-Intro / Redump): no download needed."
    if newest.key <= mine.key:
        return "current", f"Newest revision ({mine.label})", \
            f"You have the newest revision the DAT lists ({mine.label}). All of them:\n{listed}\n{src}"
    return "newer", f"Newer revision in the DAT: {newest.label} · you have {mine.label}", \
        f"The DAT lists a newer revision of this game: {newest_name}. You have {mine.label}. Revisions are " \
        f"re-releases of the same game, usually with fixes. All of them:\n{listed}\n{src}"
