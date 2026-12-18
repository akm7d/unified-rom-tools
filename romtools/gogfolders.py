"""GOG offline installers: one naming and folder scheme for an archive of them. Only plans; renamer.py carries it out.

  Title (Year) [v1.0] [GOG] {igdb-1234}/
      setup_….exe, setup_…-1.bin      the game's installer (all its languages), GOG's own file names unchanged
      DLC/                            installers of its DLC
      Extras/                         manuals, soundtracks, artbooks … (also those of DLC), unpacked ones too
      Patches/                        GOG's patch_….exe files
      Mods/                           left as it is (only its name is made the same)

What is what comes from the GOG check (gog.py). A folder that already has a name like this keeps its title, year and ID.
The year is the edition's first release (GOG's GamesDB). The IGDB ID comes from Wikidata, by the game's GOG or Steam ID;
when several fit, none is taken. Both are kept for a month in the cache folder.
"""

from __future__ import annotations

import hashlib
import re
import threading
import unicodedata
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import gog
from .config import CACHE_DIR
from .renamer import FolderTree, Op

GAMESDB = "https://gamesdb.gog.com/platforms/gog/external_releases/{id}"
WIKIDATA = "https://query.wikidata.org/sparql?format=json&query={q}"
MONTH = 30 * 24 * 3600
DLC, EXTRAS, PATCHES, MODS = "DLC", "Extras", "Patches", "Mods"
_ALIASES = {DLC: {"dlc", "dlcs", "addon", "addons", "add-ons", "expansion", "expansions"},
            EXTRAS: {"extras", "extra", "bonus", "goodies", "bonus content"},
            PATCHES: {"patches", "patch", "updates", "update"}, MODS: {"mods", "mod"}}
_PATCH = re.compile(r"^patch_.+\.(exe|bin)$", re.I)
SCHEME = re.compile(r"^(?P<title>.+?) \((?P<year>\d{4})\)(?: \[v(?P<version>[^\]]*)\])?(?: \[GOG\])"
                    r"(?: \{igdb-(?P<igdb>\d+)\})?$", re.I)


@dataclass
class Options:
    names: bool = True          # the game's folder: Title (Year) [v1.0] [GOG] {igdb-1}
    version: bool = True
    igdb: bool = True
    sort: bool = True           # DLC, Extras, Patches and Mods folders


# ------------------------------------------------------------------ names

def clean_title(title: str) -> tuple[str, str]:
    """(GOG's title as a folder name, the year GOG put in it or ""): no trade marks, no characters that Windows and
    Samba refuse, and shouted words in normal case."""
    t = unicodedata.normalize("NFC", re.sub("[™®©℠]", "", title))
    t = t.replace("’", "'").replace("‘", "'").replace("“", "").replace("”", "").replace("–", "-").replace("—", "-")
    year = ""
    if m := re.search(r"\s*\(((?:19|20)\d\d)\)$", t):
        t, year = t[:m.start()], m.group(1)
    t = re.sub(r"\s*:\s*", " - ", t)
    t = re.sub(r"[/\\|]", "-", t)
    t = re.sub(r'[*?"<>\x00-\x1f]', "", t)
    if re.search(r"\b[A-Z]{5,}\b", t):      # "QUEST FOR THE SUN II", but not "QUAD" or the numeral
        t = re.sub(r"\b[A-Z]{3,}\b", lambda w: w[0] if re.fullmatch("[IVXLC]+|GOTY|DLC", w[0]) else
                   w[0].capitalize(), t)
        t = re.sub(r"(?<=\w )(?:The|And|For|OF|TO|IN|ON|AT)\b", lambda w: w[0].lower(), t)
    return " ".join(t.split()).strip(" .-"), year


def local_version(exe: str) -> str:
    """The version in an installer's file name, when it's one to read ("1.10", "374751"), not a build string."""
    stem = re.sub(r"_\((?:64bit|32bit)\)|_\(\d+\)$", "", exe.rsplit(".", 1)[0], flags=re.I)
    if m := re.search(r"_v?(\d+(?:\.\d+)+[a-z]?)(?=[_( ]|$)", stem, re.I):
        return m.group(1)
    m = re.search(r"_(\d{4,6})$", stem)
    return m.group(1) if m and not re.fullmatch(r"(?:19|20)\d\d", m.group(1)) else ""


def folder_name(title: str, year: str, version: str, igdb: str) -> str:
    return (title + (f" ({year})" if year else "") + (f" [v{version}]" if version else "") + " [GOG]" +
            (f" {{igdb-{igdb}}}" if igdb else ""))


# ------------------------------------------------------------------ year and IGDB ID

def _same(a: str, b: str) -> bool:
    def norm(s):
        return re.sub(r"[^a-z0-9]", "", clean_title(s)[0].lower())
    return norm(a) == norm(b)


def gamesdb(pid: int, refresh: bool = False) -> tuple[dict, str]:
    """GOG GamesDB's entry of a product (its game on every platform)."""
    doc, note = gog._fetch_json(GAMESDB.format(id=pid), CACHE_DIR / "gogdb" / f"gamesdb-{pid}.json", refresh,
                                max_age=MONTH)
    return doc or {}, "" if note == "404" else note


def release_year(product: dict, entry: dict) -> str:
    """When this edition first came out. GamesDB's date counts when it's about the same title, not the original of a
    remaster."""
    own = (product.get("global_date") or "")[:4] or (product.get("store_date") or "")[:4]
    game = entry.get("game") or {}
    first = (game.get("first_release_date") or "")[:4]
    if first and _same((game.get("title") or {}).get("*") or "", product.get("title") or ""):
        return min(first, own) if own else first
    return own


def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", clean_title(s)[0]).encode("ascii", "ignore").decode().lower().replace("'", "")
    return _arabic(re.sub(r"[^a-z0-9]+", "-", s).strip("-"))


def _arabic(slug: str) -> str:
    """game-ii -> game-2: GOG and IGDB don't always write a number the same way."""
    return "-".join(_ROMAN.get(w, w) for w in slug.split("-"))


_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}


def _wikidata(prop: str, values: list[str], refresh: bool) -> tuple[dict[str, dict[str, str]], str]:
    """{value: {IGDB number: IGDB name}} of the games with these GOG (P2725) or Steam (P1733) IDs."""
    out: dict[str, dict[str, str]] = {}
    values = sorted({v for v in values if re.fullmatch(r"[\w/-]+", v, re.ASCII)})
    for i in range(0, len(values), 100):
        part = " ".join(f'"{v}"' for v in values[i:i + 100])
        q = (f"SELECT ?k ?slug ?num WHERE {{ VALUES ?k {{ {part} }} ?item wdt:{prop} ?k ; p:P5794 ?st . "
             f"?st ps:P5794 ?slug ; pq:P9043 ?num . }}")
        key = hashlib.sha1(q.encode()).hexdigest()[:16]
        doc, note = gog._fetch_json(WIKIDATA.format(q=urllib.parse.quote(q)), CACHE_DIR / "gogdb" / f"igdb-{key}.json",
                                    refresh, max_age=MONTH)
        if doc is None:
            return out, note
        for b in (doc.get("results") or {}).get("bindings") or []:
            out.setdefault(b["k"]["value"], {})[b["num"]["value"]] = b["slug"]["value"]
    return out, ""


def pick_igdb(found: dict[str, str], title: str) -> str:
    """The only ID, or of several the one whose IGDB name is the title."""
    if len(found) == 1:
        return next(iter(found))
    want = _slug(title)
    hits = [n for n, slug in found.items() if _arabic(slug) == want]
    return hits[0] if len(hits) == 1 else ""


def igdb_ids(products: dict[int, dict], entries: dict[int, dict], refresh: bool = False) -> tuple[dict[int, str], str]:
    """({product ID: IGDB ID}, note) for these products, as far as Wikidata has them."""
    slugs = {pid: f"game/{d.get('slug')}" for pid, d in products.items() if d.get("slug")}
    by_gog, note = _wikidata("P2725", list(slugs.values()), refresh)
    out = {pid: n for pid, s in slugs.items() if (n := pick_igdb(by_gog.get(s, {}), products[pid].get("title") or ""))}
    steam = {pid: [r.get("external_id") or "" for r in (entries.get(pid, {}).get("game") or {}).get("releases") or []
                   if r.get("platform_id") == "steam"] for pid in products if pid not in out}
    if any(steam.values()):
        by_steam, note2 = _wikidata("P1733", [s for v in steam.values() for s in v], refresh)
        note = note or note2
        for pid, ids in steam.items():
            found = {n: s for i in ids for n, s in by_steam.get(i, {}).items()}
            if n := pick_igdb(found, products[pid].get("title") or ""):
                out[pid] = n
    return out, note


_EDITION = re.compile(r"\b(edition|goty|game of the year|remaster(?:ed)?|remake|redux|director'?s cut|definitive|"
                      r"celebration|anniversary|reloaded|complete|enhanced|ultimate)\b", re.I)


def _edition_slug(title: str) -> str:
    """The title as IGDB would write it in an address, with GOTY written out."""
    t = re.sub(r"\bGOTY(?:\s+Edition)?\b", "Game of the Year Edition", clean_title(title)[0], flags=re.I)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def same_edition(a: str, b: str) -> bool:
    """Do two titles say the same, spelling aside (II or 2, GOTY or Game of the Year, dashes)?"""
    return _arabic(_edition_slug(a)) == _arabic(_edition_slug(b))


def edition_ids(titles: dict[int, str], refresh: bool = False) -> tuple[dict[int, str], str]:
    """({product ID: IGDB ID}, note) of those editions that IGDB has an entry of their own for, by its exact name. Only
    titles that name an edition: "Quest" alone could be several games."""
    slugs = {pid: _edition_slug(t) for pid, t in titles.items() if _EDITION.search(t)}
    want = sorted(set(slugs.values()))
    out: dict[str, set[str]] = {}
    for i in range(0, len(want), 100):
        part = " ".join(f'"{s}"' for s in want[i:i + 100])
        q = f"SELECT ?slug ?num WHERE {{ VALUES ?slug {{ {part} }} ?st ps:P5794 ?slug ; pq:P9043 ?num . }}"
        key = hashlib.sha1(q.encode()).hexdigest()[:16]
        doc, note = gog._fetch_json(WIKIDATA.format(q=urllib.parse.quote(q)), CACHE_DIR / "gogdb" / f"igdb-{key}.json",
                                    refresh, max_age=MONTH)
        if doc is None:
            return {}, note
        for b in (doc.get("results") or {}).get("bindings") or []:
            out.setdefault(b["slug"]["value"], set()).add(b["num"]["value"])
    return {pid: next(iter(out[s])) for pid, s in slugs.items() if len(out.get(s, ())) == 1}, ""


# ------------------------------------------------------------------ inside a game's folder

def _alias(name: str) -> str:
    return next((k for k, v in _ALIASES.items() if name.lower() in v), "")


def plan_inside(g: gog.GameReport, results: gog.Results) -> tuple[list[Op], list[str]]:
    """Moves that put a game's DLC, extras and patches into their folders."""
    folder = Path(g.folder)
    ops: list[Op] = []
    notes: list[str] = []
    title = g.title

    def move(src: Path, dst: Path, why: str, on: bool = True):
        if src != dst:
            ops.append(Op(src, dst, why, system=title, move=True, enabled=on))
    # folders with another name for the same thing come first: what goes into them then finds them
    taken = {k.name: k for k in gog._subfolders(folder) if k.name in _ALIASES}
    now: dict[Path, Path] = {}              # such a folder -> where its content will be
    for k in gog._subfolders(folder):
        kind = _alias(k.name)
        if not kind:
            continue
        if taken.setdefault(kind, k) == k:
            now[k] = folder / kind
            move(k, folder / kind, f"Folder for {kind.lower() if kind != DLC else kind}: the same name everywhere")
        else:                               # there is one already: this one goes inside it as it is
            now[k] = folder / kind / k.name
            move(k, folder / kind / k.name, f"A second folder for {kind.lower() if kind != DLC else kind}")

    def home(p: Path) -> str | None:
        """Which of the scheme's folders a file is in ("" = the game's own), None in another one."""
        rel = p.relative_to(folder).parts
        return (_alias(rel[0]) or None) if len(rel) > 1 else ""

    def put(p: Path, kind: str, why: str, on: bool = True):
        if home(p) == kind:
            return
        inside = next((k for k in now if k in p.parents), None)
        if inside is not None:              # its folder was renamed just before
            p = now[inside] / p.relative_to(inside)
        move(p, folder / kind / p.name if kind else folder / p.name, why, on)
    # installers
    base = next((r for r in g.installers if r.product_id == g.product_id), None)
    insts = {str(i.exe): i for i in gog.find_installers(folder, results)[0]}
    for r in g.installers:
        inst = insts.get(r.path)
        if inst is None:
            continue
        if r.kind == "dlc" and r.product_id != g.product_id:
            kind, why = DLC, f"DLC installer: {r.title}"
        elif base is not None and r.product_id == g.product_id:
            kind, why = "", "The game's installer goes in the game's folder"
            if inst.exe.parent == folder:
                continue
        else:
            notes.append(f"{title}: {inst.exe.name} isn't moved (GOG's records don't say it's the game's DLC)")
            continue
        for p in [inst.exe, *inst.parts]:
            if p.exists():
                put(p, kind, why)
    # extras
    matched = []
    for rel, name in g.extras_found:
        p = folder / rel.rstrip("/")
        matched.append(p)
        if home(p) != MODS:
            put(p, EXTRAS, f"Extra: GOG's {name}")
    for p in sorted((q for d in [folder, *(k for k in gog._subfolders(folder) if _alias(k.name) in (DLC, EXTRAS))]
                     for q in d.iterdir() if q.is_file()), key=lambda q: q.name.lower()):
        if _PATCH.match(p.name):
            put(p, PATCHES, "GOG patch")
        elif p.parent == folder and p not in matched and not gog._SETUP.match(p.name) and \
                p.suffix.lower() not in gog._JUNK and not p.name.startswith("."):
            put(p, EXTRAS, "Not one of GOG's extras: tick it if it belongs in Extras", on=False)
    return ops, notes


def gog_major(r: gog.InstallerReport) -> str:
    return (r.gog_version or "").split(".")[0]


def _about(name: str, title: str) -> bool:
    """Does a folder's name look like this game's?"""
    def flat(s):
        return re.sub(r"[^a-z0-9]", "", s.lower())
    words = {w for w in gog._title_words(title) if len(w) > 2}
    return bool(words & gog._title_words(name.replace("_", " "))) or flat(title) in flat(name)


# ------------------------------------------------------------------ the whole archive

def plan(root: Path, results: gog.Results | None = None, opts: Options | None = None, refresh: bool = False,
         say: Callable[[int, int, str], None] = lambda i, n, what: None,
         cancel: threading.Event | None = None) -> tuple[list[Op], list[str], FolderTree]:
    """(changes, notes, folder tree for finding folders that end up empty) for the games under ``root``."""
    results, opts, root = results or gog.Results(), opts or Options(), Path(root)
    notes: list[str] = []
    say(0, 0, "Looking for GOG installers…")
    folders = gog.game_folders(root, results=results, refresh=refresh)
    games: list[gog.GameReport] = []

    def stopped() -> bool:
        return cancel is not None and cancel.is_set()
    for i, d in enumerate(folders):
        if stopped():
            break
        say(i, len(folders), f"Reading {d.name}")
        games.append(gog.check_game(d, results, refresh=refresh, cancel=cancel))
        results.save()
    known = {g.folder: g for g in games if g.product_id}
    for g in games:
        if not g.product_id:
            notes.append(f"{Path(g.folder).name}: not known to GOG, left alone")
    products = {g.product_id: gog.gogdb_product(g.product_id)[0] or {} for g in known.values()}
    entries: dict[int, dict] = {}
    ids: dict[int, str] = {}
    if opts.names and not stopped():
        for i, pid in enumerate(products):
            if stopped():
                break
            say(i, len(products), f"Release year: {products[pid].get('title') or pid}")
            entries[pid], note = gamesdb(pid, refresh)
            if note and note not in notes:
                notes.append(note)
        if opts.igdb and not stopped():
            say(0, 0, "Looking up IGDB IDs…")
            ids, note = igdb_ids(products, entries, refresh)
            if note:
                notes.append(f"IGDB IDs are incomplete: {note}")
    mains_of = {g.product_id: next(r for r in g.installers if r.product_id == g.product_id) for g in known.values()}
    titles = {pid: gog.edition_name(Path(r.path).name, products[pid]) or products[pid].get("title") or ""
              for pid, r in mains_of.items()}     # GOG's name of the edition that is here
    own_ids: dict[int, str] = {}
    if opts.names and opts.igdb and not stopped():
        own_ids, note = edition_ids(titles, refresh)
        if note:
            notes.append(f"IGDB IDs of editions are incomplete: {note}")
    ops: list[Op] = []
    containers: list[Path] = []
    for g in known.values():
        if stopped():
            break
        folder = Path(g.folder)
        mains = {r.product_id for r in g.installers if r.kind == "game"}
        if any(_alias(p.name) == MODS and str(p.parent) in known for p in folder.parents):
            continue                        # a mod that comes with a GOG installer: it stays in the game's Mods folder
        nested = [d for d in gog.game_tree(folder, results)[1] if _alias(d.relative_to(folder).parts[0]) != MODS]
        if len(mains) > 1 or nested:        # a library with loose installers, or several games in one folder
            notes.append(f"{folder.name}: holds more than one game, left alone (give each a folder first)")
            continue
        if opts.sort:
            inside, n = plan_inside(g, results)
            ops += inside
            notes += n
        if not opts.names:
            continue
        product = products[g.product_id]
        gogs = titles[g.product_id] or g.title
        title, year = clean_title(gogs)
        if not same_edition(gogs, product.get("title") or gogs):        # GOG's other edition: no date or ID of its own
            year, ids[g.product_id] = "", ""
            builds = sorted(b.get("date_published") or "9" for b in product.get("builds") or []
                            if (b.get("version") or "").split(".")[0] == gog_major(mains_of[g.product_id]))
            year = builds[0][:4] if builds and builds[0] != "9" else ""
        else:
            year = year or release_year(product, entries.get(g.product_id, {}))
        igdb = own_ids.get(g.product_id) or ids.get(g.product_id, "")
        new = (title, year, igdb)
        if folder == root and not _about(folder.name, title):
            notes.append(f"{folder.name}: not renamed, its name says nothing about {title}")
            continue                        # a downloads folder with one installer in it, say
        parent, box = folder.parent, None
        if folder != root and folder.parent != root and (m := SCHEME.match(folder.parent.name)):
            parent, box = folder.parent.parent, m       # a game inside another one's folder gets its own next to it
            containers.append(folder.parent)
        had = SCHEME.match(folder.name) or (box if box and box["igdb"] and box["igdb"] == igdb else None)
        if had:
            title, year, igdb = had["title"], had["year"], had["igdb"] or igdb
        main = next(r for r in g.installers if r.product_id == g.product_id)
        version = local_version(Path(main.path).name) if opts.version else ""
        name = folder_name(title, year, version, igdb if opts.igdb else "")
        if had and not box and parent / name == folder:
            # the folder's name is in order, but is it this edition's? Only suggested: the user may have chosen it
            other = not same_edition(title, gogs)
            wrong_id = bool(opts.igdb and (best := own_ids.get(g.product_id)) and best != igdb)
            if other or wrong_id:
                better = folder_name(new[0] if other else title, (new[1] or year) if other else year, version,
                                     (new[2] or igdb if other else new[2]) if opts.igdb else "")
                why = " and ".join(w for w, on in ((f"GOG calls it “{clean_title(gogs)[0]}”", other),
                                                   (f"IGDB has this edition as {best if wrong_id else ''}", wrong_id)) if on)
                ops.append(Op(folder, parent / better, f"Edition: {why}. Tick to correct it", system=g.title, move=True,
                              enabled=False))
        if parent / name == folder:
            continue
        missing = [w for w, v in (("year", year), ("IGDB ID", igdb or not opts.igdb)) if not v]
        unsure = main.id_source == "name"
        ops.append(Op(folder, parent / name, "Game folder" + (" of its own" if box else "") +
                      (" (found by its name only: check it)" if unsure else "") +
                      (f" (no {' or '.join(missing)} found)" if missing else ""), system=g.title, move=True))
    say(0, 0, "Looking for folders that end up empty…")
    tree = FolderTree([*containers, *map(Path, known)], set(containers), cancel)
    return ops, notes, tree
