"""GOG offline installers: are they GOG's newest, complete, intact and unmodified? Read-only.

A folder holds one game: its installer (``setup_<game>_<version>_(<build>).exe`` and the ``-1.bin``, ``-2.bin`` …
parts), DLC installers, and the extras GOG offers as downloads (``.zip``, ``.pdf`` …, or unpacked into a folder), also
in folders of their own inside it ("DLC", "Extras" …). An installer in such a folder belongs to the game when GOG lists
it as its DLC; another game's is a game of its own. For each game:

  Version     the GOG product ID inside the installer (read with innoextract) is looked up on gogdb.org, which
              records every GOG download; the installer's version must be GOG's current one. GOG's installers from
              before about 2015 carry no ID: they are found in GOG's catalog by the name inside them, and taken as
              that product only when the size matches too (games GOG no longer sells are looked for on
              gogdb.org instead). When GOG's download differs, the date GOG signed yours
              and the dates of GOG's builds tell a newer game version from a newer installer of the same version
  Parts       every ``-N.bin`` part is there, and the ones in the middle have the size GOG splits at (GOG's older
              installers keep their data in RAR volumes instead, which only need to be of equal size)
  Extras      the game's extras (manual, soundtrack, artbook …) that aren't in the folder. Extras of DLC count when
              the DLC is yours (its installer or one of its extras is in the folder); other DLC are listed as
              optional, since only your GOG account knows what you own
  Signature   the installer is signed by GOG and unchanged since (Authenticode, see authenticode.py). GOG didn't sign
              its installers in its first years: those are recognised by the old Inno Setup they were made with
  Checksums   (slow, on request) every file inside the installer is read and compared with the checksums the
              installer carries (``innoextract --test``); RAR parts are tested with 7-Zip, through links in the
              cache folder (their password is derived from the product ID, as innoextract does)

Nothing is written next to the installers; gogdb.org's and GOG's catalog data and the results are kept in the cache
folder.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import authenticode
from .compat import find_tool, popen_session_kwargs, terminate
from .config import CACHE_DIR

GOGDB_PRODUCT = "https://www.gogdb.org/data/products/{id}/product.json"
GOGDB_PAGE = "https://www.gogdb.org/product/{id}"
GOGDB_SEARCH = "https://www.gogdb.org/products?search={q}"
GOG_CATALOG = "https://catalog.gog.com/v1/catalog?query={q}&limit=10"
GOGDB_MAX_AGE = 24 * 3600          # look again after a day
BIN_SPLIT = 4294967294             # GOG's parts are split at 4 GiB - 2 bytes
RAR4, RAR5 = b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"   # older installers: the parts are RAR volumes
MIB = 1 << 20
SIGNED_SINCE_INNO = (5, 5)         # GOG's installers made with an older Inno Setup (before 2012) were never signed
SIGNED_SINCE_YEAR = "2013"         # a GOG build from this year on is newer than any of those
PRESIGNING = "presigning"          # InstallerReport.signature: unsigned, as GOG's installers of that age are
LOOKUP = 2                         # raised when finding products improves, so "not found" is tried again

# a game's overall state, the worst first
DAMAGED, MODIFIED, INCOMPLETE, NOT_GOG, OUTDATED, MISSING_EXTRAS, UNKNOWN, OK = (
    "Damaged", "Modified", "Incomplete", "Not GOG", "Outdated", "Missing extras", "Unknown", "OK")
STATE_ORDER = [DAMAGED, MODIFIED, INCOMPLETE, NOT_GOG, OUTDATED, MISSING_EXTRAS, UNKNOWN, OK]
STATE_HELP = {
    DAMAGED: "the checksum test found damaged data in an installer or an extra (its line says which): download it again",
    MODIFIED: "an installer was changed after GOG signed it, its signature isn't GOG's, or GOG's signature is gone",
    INCOMPLETE: "a part (.bin) of an installer is missing or has the wrong size",
    NOT_GOG: "an installer that isn't one of GOG's offline installers (no GOG product ID inside, not signed by GOG)",
    OUTDATED: "GOG has a newer version of the game, or a newer installer of the same version",
    MISSING_EXTRAS: "extras that come with the game (or a DLC you have) aren't in the folder",
    UNKNOWN: "couldn't be checked (no innoextract, gogdb.org couldn't be reached, or which GOG product an older "
             "installer is couldn't be found)",
    OK: "GOG's current version, complete, signed by GOG (or from before GOG signed its installers); nothing missing",
}
# files that aren't extras
_JUNK = {".url", ".ds_store", ".txt", ".nfo", ".sfv", ".md5", ".sha1", ".sha256", ".json", ".log", ".ini", ".db"}
_EXTRA_FOLDERS = {"extras", "extra", "bonus", "goodies", "bonus content"}
# folders inside a game's folder that are taken as the game's when GOG's records can't tell
_OWN_FOLDERS = _EXTRA_FOLDERS | {"dlc", "dlcs", "addon", "addons", "add-ons", "expansion", "expansions", "patch",
                                 "patches", "update", "updates", "language packs"}
EXTRAS_DLC = 0.1                   # a DLC whose installer is this small next to its extras is those extras
NESTED = 5                         # how deep a game's own folder is read


class GogError(Exception):
    pass


# ------------------------------------------------------------------ installers on disk

@dataclass
class Installer:
    exe: Path
    parts: list[Path] = field(default_factory=list)      # the -N.bin files, in order
    product_id: int | None = None
    title: str = ""                                      # as the installer names it
    problems: list[str] = field(default_factory=list)    # missing or odd-sized parts
    rar: str = ""                                        # "rar4" / "rar5": GOG's older format, parts are RAR volumes

    @property
    def size(self) -> int:
        return sum(p.stat().st_size for p in [self.exe, *self.parts] if p.exists())

    @property
    def stamp(self) -> str:
        """Changes whenever a file of the installer does (size and date of each)."""
        out = []
        for p in [self.exe, *self.parts]:
            try:
                st = p.stat()
                out.append(f"{p.name}:{st.st_size}:{int(st.st_mtime)}")
            except OSError:
                out.append(f"{p.name}:-")
        return "|".join(out)


_SETUP = re.compile(r"^(setup_.+?)(?:-(\d+))?\.(exe|bin)$", re.I)


def _rar_kind(p: Path) -> str:
    try:
        with open(p, "rb") as f:
            head = f.read(8)
    except OSError:
        return ""
    return "rar5" if head.startswith(RAR5) else "rar4" if head.startswith(RAR4) else ""


def _read_folder(folder: Path) -> tuple[list[Installer], list[Path]]:
    """The installers in one folder (with their parts) and the other files that may be extras; not in its subfolders."""
    sets: dict[str, dict] = {}
    extras: list[Path] = []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return [], []
    for p in entries:
        if p.is_dir():
            continue
        m = _SETUP.match(p.name)
        if m:
            s = sets.setdefault(m.group(1).lower(), {"exe": None, "bins": {}})
            if m.group(3).lower() == "exe":
                s["exe"] = p
            else:
                s["bins"][int(m.group(2) or 0)] = p
        elif p.suffix.lower() not in _JUNK and not p.name.startswith("."):
            extras.append(p)
    out = []
    for key, s in sets.items():
        if s["exe"] is None:
            # parts without their .exe: report them as an incomplete installer
            first = next(iter(s["bins"].values()))
            inst = Installer(first.with_name(first.name.rsplit("-", 1)[0] + ".exe"), [s["bins"][k] for k in sorted(s["bins"])])
            inst.problems.append(f"{inst.exe.name} is missing (only its .bin parts are here)")
            out.append(inst)
            continue
        nums = sorted(s["bins"])
        inst = Installer(s["exe"], [s["bins"][k] for k in nums])
        if nums and nums != list(range(1, len(nums) + 1)):
            gaps = sorted(set(range(1, max(nums) + 1)) - set(nums))
            inst.problems.append("missing part(s): " + ", ".join(f"-{g}.bin" for g in gaps))
        inst.rar = _rar_kind(inst.parts[0]) if inst.parts else ""
        if inst.rar:                        # RAR volumes: all but the last are the size of the first
            first = inst.parts[0].stat().st_size
            for k in nums[1:-1]:
                sz = s["bins"][k].stat().st_size
                if sz != first:
                    inst.problems.append(f"-{k}.bin is {sz:,} bytes; the RAR parts before the last are {first:,} "
                                         f"like -1.bin")
        else:
            for k in nums[:-1]:
                sz = s["bins"][k].stat().st_size
                if sz != BIN_SPLIT and not (k == 1 and sz < BIN_SPLIT):
                    inst.problems.append(f"-{k}.bin is {sz:,} bytes; GOG's parts before the last are {BIN_SPLIT:,}")
        out.append(inst)
    return out, extras


def _subfolders(d: Path) -> list[Path]:
    try:
        return sorted((k for k in d.iterdir() if not k.name.startswith(".") and k.is_dir()),
                      key=lambda p: p.name.lower())
    except OSError:
        return []


def _has_installer(d: Path) -> bool:
    try:
        return any(_SETUP.match(k.name) and k.is_file() for k in d.iterdir())
    except OSError:
        return False


def _ints(xs) -> set[int]:
    return {int(x) for x in xs or [] if str(x).isdigit()}


def _product_of(inst: Installer, results: Results, refresh: bool) -> tuple[int | None, dict | None]:
    """(product ID, gogdb.org's record) of an installer, as far as they can be had. The ID is remembered."""
    known = results.get(inst)
    if "product_id" in known:
        pid = known["product_id"]
    else:
        try:
            pid, title = product_id(inst.exe)
            results.put(inst, product_id=pid, title=title)
        except (GogError, OSError, subprocess.SubprocessError):
            return None, None
    return pid, gogdb_product(pid, refresh)[0] if pid else None


class _Owner:
    """The game whose folder is being read, to tell which installers in the folders inside are its own."""

    def __init__(self, insts: list[Installer], results: Results, refresh: bool):
        self.results, self.refresh = results, refresh
        self.insts = insts
        self._ids: set[int] | None = None
        self.dlcs: set[int] = set()

    @property
    def ids(self) -> set[int]:
        if self._ids is None:               # only looked up when a folder inside holds installers
            self._ids = set()
            for i in self.insts:
                pid, doc = _product_of(i, self.results, self.refresh)
                if pid:
                    self._ids.add(pid)
                self.dlcs |= _ints((doc or {}).get("dlcs"))
        return self._ids

    def owns(self, insts: list[Installer], named: bool) -> bool:
        """Is a folder with these installers part of the game? ``named``: it's called "DLC" or the like, which
        decides when GOG's records don't."""
        ids, other = self.ids, False
        for i in insts:
            pid, doc = _product_of(i, self.results, self.refresh)
            if pid and (pid in ids or pid in self.dlcs):
                return True
            if doc:
                needs = _ints(doc.get("requires"))
                if doc.get("type") == "dlc" and needs & ids:
                    return True
                other = other or doc.get("type") != "dlc" or bool(needs)
        return named and not (other and ids)


def _base_folder(folder: Path, results: Results, refresh: bool) -> list[Installer]:
    """For a folder without installers of its own: the base game's, when it holds one game split over folders ("Base
    game", "DLC"), else none. A folder of several games is not one."""
    groups: list[tuple[Path, list[Installer]]] = []

    def walk(d: Path, level: int):
        for k in _subfolders(d):
            if len(groups) > 8:             # a library, not a game
                return
            if _has_installer(k):
                groups.append((k, _read_folder(k)[0]))
            elif level < 2:
                walk(k, level + 1)
    walk(folder, 1)
    if not 2 <= len(groups) <= 8 or len({g[0].relative_to(folder).parts[0] for g in groups}) < 2:
        return []                           # (all in one folder here: that one is the game's)
    games = [g for g in groups
             if any((_product_of(i, results, refresh)[1] or {}).get("type") == "game" for i in g[1])]
    if len(games) != 1:
        return []
    owner = _Owner(games[0][1], results, refresh)
    if all(g is games[0] or owner.owns(g[1], g[0].name.lower() in _OWN_FOLDERS) for g in groups):
        return owner.insts
    return []


def game_tree(folder: Path, results: Results | None = None, refresh: bool = False) -> tuple[list[Path], list[Path]]:
    """(the folders that belong to the game in ``folder``, itself first; folders inside that are other games)."""
    results = results or Results()
    direct = _read_folder(folder)[0] or _base_folder(folder, results, refresh)
    owner = _Owner(direct, results, refresh)
    own, others = [folder], []

    def walk(d: Path, level: int, named: bool):
        for k in _subfolders(d):
            n = named or k.name.lower() in _OWN_FOLDERS
            if _has_installer(k) and not owner.owns(_read_folder(k)[0], n):
                others.append(k)
                continue
            own.append(k)
            if level < NESTED:
                walk(k, level + 1, n)
    walk(folder, 1, False)
    return own, others


def find_installers(folder: Path, results: Results | None = None, refresh: bool = False
                    ) -> tuple[list[Installer], list[Path]]:
    """The installers of the game in a folder (with their parts) and the other files that may be extras, also from the
    folders inside it that belong to the game."""
    insts, files = [], []
    for d in game_tree(folder, results, refresh)[0]:
        i, f = _read_folder(d)
        insts += i
        files += f
    return insts, files


def game_folders(root: Path, depth: int = 2, results: Results | None = None, refresh: bool = False) -> list[Path]:
    """The folders of the games under root (or root itself): those that hold a GOG-style installer (setup_*.exe or its
    parts). The DLC folder inside a game's folder isn't one, another game's folder there is."""
    results = results or Results()
    found = []

    def walk(d: Path, level: int):
        if _has_installer(d) or _base_folder(d, results, refresh):
            found.append(d)
            for k in game_tree(d, results, refresh)[1]:
                walk(k, level + 1)
            return
        if level < depth:
            for k in _subfolders(d):
                walk(k, level + 1)
    walk(Path(root), 0)
    return found


# ------------------------------------------------------------------ innoextract

def innoextract() -> str | None:
    return find_tool("innoextract")


def product_id(exe: Path) -> tuple[int | None, str]:
    """(GOG product ID, title) as stored in the installer, or (None, title) if it isn't a GOG installer."""
    tool = innoextract()
    if not tool:
        raise GogError("innoextract isn't installed (needed to read the installers)")
    r = subprocess.run([tool, "--gog-game-id", str(exe)], capture_output=True, encoding="utf-8", errors="replace",
                       timeout=120, **popen_session_kwargs())
    out = r.stdout + r.stderr
    title = (re.search(r'Inspecting "(.*?)"', out) or [None, ""])[1]
    m = re.search(r"GOG\.com game ID is (\d+)", out)
    if r.returncode != 0 and not title:
        raise GogError(f"innoextract couldn't read it: {out.strip().splitlines()[-1] if out.strip() else r.returncode}")
    return (int(m.group(1)) if m else None), title


def made_by(exe: Path) -> tuple[str, bool]:
    """(version of the Inno Setup that made it or "", does it name GOG.com as its company?), read from the installer's
    program. Anyone can write that name into an installer: it tells what the file says it is, not who made it."""
    try:
        with open(exe, "rb") as f:
            head = f.read(8 << 20)
    except OSError:
        return "", False
    m = re.search(rb"Inno Setup Setup Data \((\d+(?:\.\d+)+)", head)
    return (m.group(1).decode() if m else ""), "GOG.com".encode("utf-16-le") in head


def _unsigned(inno: str, gog: bool, pid: int | None) -> tuple[str, str]:
    """(signature state, text) of an installer without a signature: one from before GOG signed them, or one that
    should have GOG's signature, or not GOG's at all."""
    if gog and inno and tuple(map(int, inno.split("."))) < SIGNED_SINCE_INNO:
        return PRESIGNING, (f"not signed, which is normal for its age: an older GOG installer (Inno Setup {inno}), "
                            f"from before GOG signed them. So there's no signature to prove it's unchanged")
    if gog or pid:
        return authenticode.UNSIGNED, "not signed, though GOG signs its installers of this age: the signature is gone"
    return authenticode.UNSIGNED, "not signed, and nothing in it says it's from GOG"


_SIZE = re.compile(r"\(([\d.]+) (B|KiB|MiB|GiB|TiB)\)\s*(?:-.*)?$")
_UNITS = {"B": 1, "KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30, "TiB": 1 << 40}


def test_checksums(exe: Path, progress: Callable[[float], None] = lambda f: None,
                   cancel: threading.Event | None = None) -> tuple[bool | None, str]:
    """Read everything in the installer and compare it with its checksums. (True, note) intact, (False, note)
    damaged, (None, note) couldn't be tested."""
    tool = innoextract()
    if not tool:
        return None, "innoextract isn't installed"
    listing = subprocess.run([tool, "--list", str(exe)], capture_output=True, encoding="utf-8", errors="replace",
                             cwd=exe.parent, **popen_session_kwargs())
    sizes = []
    for line in listing.stdout.splitlines():
        if line.startswith(" - "):
            m = _SIZE.search(line)
            sizes.append(float(m.group(1)) * _UNITS[m.group(2)] if m else 0)
    total = max(sum(sizes), 1)
    proc = subprocess.Popen([tool, "--test", "--color=0", str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace", cwd=exe.parent, **popen_session_kwargs())
    done, i, tail = 0.0, 0, []
    assert proc.stdout is not None
    for line in proc.stdout:
        if cancel is not None and cancel.is_set():
            terminate(proc)
            from .hashing import Cancelled
            raise Cancelled()
        if line.startswith(" - ") and i < len(sizes):
            done += sizes[i]
            i += 1
            progress(min(done / total, 1.0))
        else:
            tail.append(line.rstrip())
            tail = tail[-6:]
    rc = proc.wait()
    raw = " ".join(t for t in tail if t and not t.startswith(("Testing", "Done")))
    text = re.sub(r"\s*If you are sure the setup file is not corrupted.*", "", raw)
    text = " ".join(text.replace("└─ error reason:", "-").split()) or f"innoextract stopped with code {rc}"
    return _verdict(rc, raw, len(sizes)), (f"{len(sizes)} files match their checksums" if rc == 0 else text)


def _verdict(rc: int, output: str, files: int = 0) -> bool | None:
    """innoextract --test's exit code and last lines -> True intact, False damaged, None couldn't be tested."""
    if rc == 0:
        return True
    if "--gog" in output:                   # an old GOG installer with RAR parts: not tested without --gog
        return None
    if re.search(r"could not open|no such file|not a supported|unsupported|permission denied", output, re.I):
        return None
    # what innoextract says about bad data: a checksum that differs, a stream that can't be decompressed, data that
    # ends early
    if re.search(r"checksum|crc|mismatch|corrupt|unexpected end|stream error|zlib|lzma|bzip|decompress|"
                 r"error while extracting", output, re.I):
        return False
    return None


def rar_password(pid: int) -> str:
    """The password of an older GOG installer's RAR parts (as innoextract --gog uses it)."""
    return hashlib.md5(str(pid).encode()).hexdigest()


def _volume_names(kind: str, n: int) -> list[str]:
    if kind == "rar5":
        w = max(len(str(n)), 1)
        return [f"x.part{i:0{w}d}.rar" for i in range(1, n + 1)]
    return ["x.rar"] + [f"x.r{i:02d}" for i in range(n - 1)]


def _rar_verdict(rc: int, output: str) -> bool | None:
    """7-Zip's test of RAR volumes -> True intact, False damaged, None couldn't be tested. RAR4 can't tell a wrong
    password from bad data, so: some files fine and some not = damaged; every file failing = most likely the password."""
    if rc == 0:
        return True
    if re.search(r"can ?not open|is not archive|unsupported|permission denied|missing volume", output, re.I):
        return None
    m = re.search(r"Sub items Errors:\s*(\d+)", output) or re.search(r"Errors:\s*(\d+)", output)
    errors = int(m.group(1)) if m else 0
    f = re.search(r"^Files:\s*(\d+)", output, re.M)
    files = int(f.group(1)) if f else 0
    if errors and files and errors < files:
        return False
    if re.search(r"wrong password", output, re.I):
        return None
    if re.search(r"crc failed|data error|unexpected end|headers error|checksum", output, re.I):
        return False
    return None


def test_rar(inst: Installer, pid: int | None, progress: Callable[[float], None] = lambda f: None,
             cancel: threading.Event | None = None) -> tuple[bool | None, str]:
    """Test every file in an older installer's RAR parts with 7-Zip. The parts are linked under RAR names in the
    cache folder (never next to the installer); the links are removed afterwards."""
    if not pid:
        return None, "its RAR parts can't be opened without the GOG product ID (their password comes from it)"
    tool = find_tool("7z", "7zz", "7za")
    if not tool:
        return None, "7-Zip isn't installed (needed to test the RAR parts)"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="gog-rar-", dir=CACHE_DIR))
    try:
        names = _volume_names(inst.rar, len(inst.parts))
        try:
            for part, name in zip(inst.parts, names):
                os.symlink(part.resolve(), work / name)
        except (OSError, NotImplementedError) as exc:
            return None, (f"7-Zip needs links to the RAR parts, which couldn't be made ({exc.strerror or exc}); on "
                          f"Windows, turning on Developer Mode allows them")
        proc = subprocess.Popen([tool, "t", f"-p{rar_password(pid)}", "-bsp1", "-y", str(work / names[0])],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                cwd=work, **popen_session_kwargs())
        assert proc.stdout is not None
        out, buf = [], ""
        while True:
            if cancel is not None and cancel.is_set():
                terminate(proc)
                from .hashing import Cancelled
                raise Cancelled()
            chunk = proc.stdout.read(256)
            if not chunk:
                break
            out.append(chunk)
            buf = (buf + chunk)[-200:]
            pcts = re.findall(r"(\d{1,3})%", buf)
            if pcts:
                progress(min(int(pcts[-1]), 100) / 100)
        rc = proc.wait()
        text = "".join(out).replace("\b", "")
        ok = _rar_verdict(rc, text)
        files = re.search(r"^Files:\s*(\d+)", text, re.M)
        if ok:
            return True, f"{files.group(1) if files else 'all'} files in its RAR parts match their checksums"
        errs = [ln.strip() for ln in text.splitlines() if re.search(r"error|failed|wrong password|can ?not", ln, re.I)]
        return ok, "RAR parts: " + ("; ".join(dict.fromkeys(errs[:3])) or f"7-Zip stopped with code {rc}")
    finally:
        shutil.rmtree(work, ignore_errors=True)        # removes the links, not what they point to


# ------------------------------------------------------------------ gogdb.org

_fetch_lock = threading.Lock()
_last_fetch = 0.0


NO_PAGE = "gogdb.org doesn't know this product"


def _gogdb_file(pid: int) -> Path:
    return CACHE_DIR / "gogdb" / f"{pid}.json"


def gogdb_product(pid: int, refresh: bool = False, timeout: int = 30) -> tuple[dict | None, str]:
    """(gogdb.org's record of a GOG product, note). Kept for a day in the cache folder; an older copy is used when the
    site can't be reached."""
    doc, note = _fetch_json(GOGDB_PRODUCT.format(id=pid), _gogdb_file(pid), refresh, timeout)
    if doc is None and note == "404":
        return None, NO_PAGE
    return doc, note


def _fetch_json(url: str, f: Path, refresh: bool = False, timeout: int = 30,
                parse: Callable[[bytes], dict] = json.loads, max_age: float = GOGDB_MAX_AGE) -> tuple[dict | None, str]:
    """A JSON document (or what ``parse`` makes of a page), kept for ``max_age`` (a day) in ``f``. (doc, note);
    note "404" when the site has no such thing."""
    site = urllib.parse.urlsplit(url).hostname or "the site"
    if site.startswith("www."):
        site = site[4:]
    cached = None
    if f.is_file():
        try:
            cached = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if cached is not None and not refresh and time.time() - f.stat().st_mtime < max_age:
            return cached, ""
    req = urllib.request.Request(url, headers={"User-Agent": "romtools"})
    global _last_fetch
    with _fetch_lock:                       # one request at a time, a moment apart: gogdb.org is a small site
        wait = _last_fetch + 0.3 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_fetch = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        doc = parse(data)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".part")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        tmp.replace(f)
        return doc, ""
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "404"
        err = f"{site}: HTTP {exc.code}"
    except (OSError, ValueError) as exc:
        err = f"{site} couldn't be reached ({exc.__class__.__name__})"
    if cached is not None:
        age = (time.time() - f.stat().st_mtime) / 86400
        return cached, f"{err}; using what was saved {age:.0f} day(s) ago"
    return None, err


def catalog_search(query: str, refresh: bool = False) -> tuple[list[dict], str]:
    """GOG's own store catalog: products whose name matches. Only the name is sent."""
    q = " ".join(query.split())
    key = hashlib.sha1(q.lower().encode()).hexdigest()[:16]
    doc, note = _fetch_json(GOG_CATALOG.format(q=urllib.parse.quote(q)), CACHE_DIR / "gogdb" / f"search-{key}.json",
                            refresh)
    return (doc or {}).get("products") or [], ("" if note == "404" else note)


def _parse_gogdb_search(page: bytes) -> dict:
    """The products in gogdb.org's search results page, in the shape of GOG's catalog."""
    out = []
    for row in re.findall(r"<tr\b.*?</tr>", page.decode("utf-8", "replace"), re.S):
        name = re.search(r'class="col-name[^"]*".*?href="/product/(\d+)"[^>]*>(.*?)</a>', row, re.S)
        kind = re.search(r'class="col-type[^"]*"[^>]*>(.*?)</td>', row, re.S)
        if name:
            out.append({"id": name.group(1), "title": " ".join(html.unescape(name.group(2)).split()),
                        "productType": kind.group(1).strip().lower() if kind else None})
    return {"products": out}


def gogdb_search(query: str, refresh: bool = False) -> tuple[list[dict], str]:
    """gogdb.org's products whose name matches: it also knows the games GOG no longer sells. Only the name is sent."""
    q = " ".join(query.split())
    key = hashlib.sha1(q.lower().encode()).hexdigest()[:16]
    doc, note = _fetch_json(GOGDB_SEARCH.format(q=urllib.parse.quote(q)),
                            CACHE_DIR / "gogdb" / f"gogdb-search-{key}.json", refresh, parse=_parse_gogdb_search)
    return (doc or {}).get("products") or [], ("" if note == "404" else note)


def _title_words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower().replace("&", " and ")) if w not in {"the", "a", "of", "and"}}


def find_product(inst: Installer, title: str, refresh: bool = False) -> tuple[int | None, str, str]:
    """Which GOG product an installer without a product ID is (GOG's older installers), from the name inside it:
    in GOG's catalog, then on gogdb.org (which keeps the games GOG no longer sells).
    -> (product ID, "size" when name and size both match / "name" when only the name does, note)."""
    queries = []
    for q in (title, re.sub(r"(_v?\d[\d._]*)?(_\(\d+\))?$", "", inst.exe.stem.removeprefix("setup_")).replace("_", " ")):
        q = " ".join(re.sub(r"[^\w&' ]+", " ", q).split())
        if q and q.lower() not in [x.lower() for x in queries]:
            queries.append(q)
    named: list[tuple[int, str]] = []
    notes = []
    for search in (catalog_search, gogdb_search):
        new: list[tuple[int, str]] = []
        for q in queries:
            found, note = search(q, refresh)
            if note:
                notes.append(note)
            want = _title_words(q)
            for p in found:
                if p.get("productType") not in ("game", "dlc", "pack", None):
                    continue
                try:
                    pid = int(p["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                have = _title_words(p.get("title") or "")
                if want and want <= have and pid not in [n for n, _ in named + new]:
                    new.append((pid, p.get("title") or ""))
        for pid, _t in new[:6]:
            doc, _note = gogdb_product(pid, refresh)
            wins = [i for i in (doc or {}).get("dl_installer") or [] if i.get("os") == "windows"]
            if any(_size_fits(inst, i.get("total_size") or 0) for i in wins):
                return pid, "size", ""
        named += new
    exact = [n for n in named if _title_words(n[1]) == _title_words(title)]
    for found_ in (named, exact):
        if len(found_) == 1:
            return found_[0][0], "name", ""
    return None, "", "; ".join(dict.fromkeys(notes))


# ------------------------------------------------------------------ versions

def _norm(s: str) -> str:
    return re.sub(r"[\s_]+", "_", s.lower().strip())


def _names_version(stem: str, version: str) -> bool:
    """Does a file name carry this version as a whole word ("_1.1_", not inside "_1.10_" or a build number)?"""
    v = _norm(version)
    return bool(v) and re.search(r"(?:^|_)" + re.escape(v) + r"(?:_|$)", stem) is not None


@dataclass
class VersionCheck:
    state: str                 # "current", "outdated" (newer game version on GOG), "newer_installer" (same version,
    text: str                  # newer installer on GOG), "different" (differs, can't tell which is newer), "unknown"
    gog_version: str = ""


def _size_fits(inst: Installer, gog: int) -> bool:
    """Same size as one of GOG's installers? gogdb rounds each file down to whole MiB."""
    n = len(inst.parts) + 1
    return bool(gog) and gog - MIB <= inst.size <= gog + (n + 1) * MIB


def _latest_build(product: dict) -> tuple[str, str]:
    """(date, version) of GOG's newest public Windows build, as gogdb.org has them."""
    best = ("", "")
    for b in product.get("builds") or []:
        if b.get("os") != "windows" or b.get("public") is False:
            continue
        d = (b.get("date_published") or "")[:10]
        if d > best[0]:
            best = (d, b.get("version") or "")
    return best


def _other_edition(stem: str, product: dict, main: list[str]) -> str:
    """GOG keeps two editions of some games up to date, each with its own version numbers (1.0.8 and 3.0.8), and
    gogdb.org has only one as the game's installer. The version in ``stem`` if it's GOG's newest build and the other
    edition's, "" otherwise."""
    _date, newest = _latest_build(product)
    if not newest or newest in main or not _names_version(stem, newest):
        return ""
    # GOG must offer it as a whole download of its own, not as a patch "(1.2 to 1.3)"
    offered = any((p.get("version") or "") == newest and not re.search(r"\bto\b", p.get("name") or "")
                  for p in product.get("dl_patch") or [] if p.get("os") == "windows")
    built = {b.get("version") for b in product.get("builds") or [] if b.get("os") == "windows"}
    return newest if offered and built & set(main) else ""


def edition_name(exe: str, product: dict) -> str:
    """The name of the edition an installer is, when it's not GOG's main download of the game ("" otherwise)."""
    main = [v for i in product.get("dl_installer") or [] if i.get("os") == "windows" and (v := i.get("version"))]
    if v := _other_edition(_norm(Path(exe).stem), product, main):
        return next((re.sub(r"\s*\(\d+/\d+\)$", "", p["name"]) for p in product.get("dl_patch") or []
                     if p.get("version") == v and p.get("name")), "")
    return ""


def _days(a: str, b: str) -> int:
    """Days from date a to date b (YYYY-MM-DD), 0 if either is unknown."""
    import datetime as dt
    try:
        return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days
    except ValueError:
        return 0


def check_version(inst: Installer, product: dict, signed_on: str = "") -> VersionCheck:
    """Is the installer GOG's current one? Its file name carries the version; gogdb.org has GOG's. When it isn't,
    the date GOG signed it and GOG's build dates tell a newer game version from a newer installer of the same one."""
    wins = [i for i in product.get("dl_installer") or [] if i.get("os") == "windows"]
    if not wins:
        return VersionCheck("unknown", "GOG has no Windows installer for it now")
    stem = _norm(inst.exe.stem)
    versions = []
    for i in wins:
        v = (i.get("version") or "").strip()
        if v and v not in versions:
            versions.append(v)
    shown = versions[0] if versions else "?"
    for v in versions:
        if _names_version(stem, v):
            return VersionCheck("current", f"GOG's current version ({v})", v)
    # older versions named in GOG's patches ("Patch (1.2 to 1.3)")
    for p in product.get("dl_patch") or []:
        m = re.match(r"Patch \((.+?) to (.+?)\)", p.get("name") or "")
        if m and _names_version(stem, m.group(1)):
            return VersionCheck("outdated", f"version {m.group(1)}; GOG has a newer version: {shown}", shown)
    if v := _other_edition(stem, product, versions):
        return VersionCheck("current", f"GOG's newest build ({v}): another edition than GOG's main download ({shown})", v)
    # same size as GOG's installer: the same build under another name
    for i in wins:
        if _size_fits(inst, i.get("total_size") or 0):
            return VersionCheck("current", "the size of GOG's current installer (" +
                                (i.get("version") or "GOG gives it no version number") + ")", i.get("version") or "")
    gog_size = max((i.get("total_size") or 0 for i in wins), default=0)
    label = f"{shown}, {gog_size / (1 << 30):.1f} GB" if shown != "?" else f"{gog_size / (1 << 30):.1f} GB"
    built, bver = _latest_build(product)
    if signed_on and built:
        if _days(signed_on, built) > 2:
            return VersionCheck("outdated", f"GOG has a newer version: {shown}" +
                                (f" (build {bver}" if bver and bver != shown else " (build") +
                                f" of {built}; yours was signed {signed_on[:10]}) - download it again", shown)
        return VersionCheck("newer_installer", f"GOG has a newer installer ({label}) for the same version: GOG's "
                            f"newest build is from {built}, before yours was signed ({signed_on[:10]}) - download it "
                            f"again for GOG's current installer", shown)
    return VersionCheck("different", f"not GOG's current installer ({label}): a different version or build", shown)


def _presigning_version(title: str, product: dict) -> VersionCheck | None:
    """An installer from before GOG signed them, found by its name only: when that is the product's whole name and GOG
    has built it since, GOG's installer is surely a newer one (if the game itself changed can't be told)."""
    built, _v = _latest_build(product)
    wins = [i for i in product.get("dl_installer") or [] if i.get("os") == "windows"]
    if not wins or built < SIGNED_SINCE_YEAR or _title_words(title) != _title_words(product.get("title") or ""):
        return None
    shown = (wins[0].get("version") or "").strip() or "?"
    size = max(i.get("total_size") or 0 for i in wins)
    return VersionCheck("different", f"an older installer: GOG's current one ({shown}, {size / (1 << 30):.1f} GB) is "
                        f"from {built}, years after yours. Whether the game itself changed isn't known", shown)


# ------------------------------------------------------------------ extras

_SYN = {"ost": "soundtrack", "music": "soundtrack", "wallpapers": "wallpaper", "avatars": "avatar", "artworks": "artwork",
        "arts": "artwork", "art": "artwork", "manuals": "manual", "artbook": "artbook", "videos": "video",
        "wallapers": "wallpaper", "notes": "documents", "docs": "documents", "document": "documents",
        "wave": "wav", "lorebook": "lorebooks", "comix": "comic", "comics": "comic", "handbuch": "manual",
        "losungsbuch": "guide"}
_LANG = {"en": "english", "de": "german", "fr": "french", "it": "italian", "es": "spanish", "pl": "polish",
         "ru": "russian", "jp": "japanese", "ja": "japanese", "cz": "czech", "cs": "czech", "hu": "hungarian",
         "zh": "chinese", "ch": "chinese", "tr": "turkish", "pt": "portuguese", "ko": "korean"}
_LANG_OF = {"handbuch": "german", "losungsbuch": "german"}          # a German title says the language too
_STOP = {"the", "of", "a", "an", "and", "zip", "pdf", "rar", "7z", "win", "windows", "gog", "pages", "page", "official",
         "hd", "collection", "edition", "complete", "tracks", "in", "game"}


_LANGS = frozenset(_LANG.values())


def _tokens(s: str, drop: set[str] = frozenset()) -> set[str]:
    s = re.sub(r"\(\d+\s*(?:pages?|tracks?)\)", " ", s.lower())
    s = re.sub(r"art\s*book", "artbook", s)
    s = re.sub(r"comic\s*book", "comic", s)
    words = re.findall(r"[a-z0-9]+", s)
    out = set()
    for w in words:
        if w in _LANG_OF:
            out.add(_LANG_OF[w])
        w = _SYN.get(w, _LANG.get(w, w))
        if w not in _STOP and w not in drop and not w.isdigit():
            out.add(w)
    return out


@dataclass
class Extra:
    name: str
    size: int                 # as gogdb.org has it (whole MiB, rounded down)
    kind: str                 # GOG's bonus type: manuals, audio, artworks …
    dlc_id: int | None = None
    dlc_title: str = ""


def _bonuses(product: dict, dlc: dict | None = None) -> list[Extra]:
    out = []
    for bn in product.get("dl_bonus") or []:
        if bn.get("count") == 0 and not bn.get("total_size"):
            continue                        # nothing to download: GOG only says that it's in the game
        out.append(Extra(bn.get("name") or "?", int(bn.get("total_size") or 0), bn.get("bonus_type") or "",
                         dlc and dlc.get("id"), dlc.get("title", "") if dlc else ""))
    return out


def _same_extra_size(size: int, x: Extra) -> bool:
    return x.size - MIB <= size <= x.size + 2 * MIB + x.size // 50


def _folder_size(d: Path) -> int:
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())


def match_extras(files: list[Path], extras: list[Extra], game_title: str = "",
                 folders: list[Path] = ()) -> tuple[dict[Path, Extra], list[Path]]:
    """Pair local files with GOG's extras: by name (words in common) and size. ``folders`` may each be an extra that
    was unpacked. -> ({file or folder: extra}, files left over)."""
    drop = _tokens(game_title)
    scores = []
    for f in [*files, *folders]:
        is_folder = f in folders
        try:
            size = _folder_size(f) if is_folder else f.stat().st_size
        except OSError:
            continue
        stem = f.name if is_folder else f.stem
        if is_folder and not size:
            continue
        ft = _tokens(stem, drop) or _tokens(stem)
        for x in extras:
            xt = _tokens(x.name, drop) or _tokens(x.name)
            fl, xl = ft & _LANGS, xt & _LANGS
            if fl and xl and not fl & xl:
                continue                    # the same thing in another language
            common = len(ft & xt)
            name = common / max(len(xt), 1) if xt else 0.0
            if not common:
                # "some_game_art_book" vs "artbook": compare the letters
                fj, xj = "".join(sorted(ft)), "".join(sorted(xt))
                name = 0.6 if xj and xj in "".join(ft) or fj and fj in "".join(xt) else 0.0
            same_size = _same_extra_size(size, x)
            close = x.size and 0.7 <= size / max(x.size, 1) <= 1.4
            score = name + (0.6 if same_size else 0.15 if close else 0.0) - (0.05 if bool(fl) != bool(xl) else 0.0)
            if not close and x.size > 2 * MIB and not same_size:
                # the same name but another size: GOG's copy changed, or yours is another one. Still that extra
                score = 0.62 if name >= 1.0 else score * 0.3
            if score >= 0.6:
                scores.append((score, f, x))
    scores.sort(key=lambda t: -t[0])
    pairs: dict[Path, Extra] = {}
    used: set[int] = set()
    for score, f, x in scores:
        if f in pairs or id(x) in used or any(q in f.parents or f in q.parents for q in pairs):
            continue                        # (also when its folder, or a file in it, is one already)
        pairs[f] = x
        used.add(id(x))
    return pairs, [f for f in files if f not in pairs and not any(q in f.parents for q in pairs)]


def _left_over(files: list[Path], folder: Path) -> list[str]:
    """Files that are none of GOG's extras, as shown: those of a folder inside (mods …) as one line."""
    out: dict[str, int] = {}
    for f in files:
        rel = f.relative_to(folder)
        own = len(rel.parts) == 1 or rel.parts[0].lower() in _OWN_FOLDERS
        key = rel.as_posix() if own else rel.parts[0] + "/"
        out[key] = out.get(key, 0) + 1
    return [k + (f" ({n} file{'s' if n > 1 else ''})" if k.endswith("/") else "") for k, n in out.items()]


def zip_files(files: list[Path]) -> list[Path]:
    """The zip files among a game's files (not those of its Mods folder, which aren't GOG's)."""
    return [f for f in files if f.suffix.lower() == ".zip" and not any(p.name.lower() in ("mods", "mod")
                                                                        for p in f.parents)]


def test_zip(f: Path, progress: Callable[[float], None] = lambda f: None,
             cancel: threading.Event | None = None) -> tuple[bool | None, str]:
    """Read a zip file through and compare everything in it with its checksums. (None, why) if that can't be done."""
    done, bad, n = 0, [], 0
    try:
        with zipfile.ZipFile(f) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            total = max(sum(i.file_size for i in infos), 1)
            for i in infos:
                n += 1
                try:
                    with z.open(i) as fh:
                        while b := fh.read(1 << 20):
                            if cancel is not None and cancel.is_set():
                                from .hashing import Cancelled
                                raise Cancelled()
                            done += len(b)
                            progress(min(done / total, 1.0))
                except (zipfile.BadZipFile, zlib.error, EOFError):
                    bad.append(i.filename)
    except (zipfile.BadZipFile, EOFError):
        return False, "not a complete zip file: cut short or damaged"
    except (NotImplementedError, RuntimeError) as exc:      # an unusual compression, a password
        return None, f"can't be tested: {exc}"
    except OSError as exc:
        return None, f"couldn't be read: {exc}"
    if bad:
        return False, (f"{len(bad)} of {n} files in it are damaged: " + ", ".join(bad[:3]) +
                       (" …" if len(bad) > 3 else "") + " - download it again")
    return True, f"{n} files match their checksums"


# ------------------------------------------------------------------ one game

@dataclass
class ZipReport:
    file: str
    path: str
    size: int
    checksums: str = ""                # intact / damaged / untested / "" (not tested yet)
    checksums_text: str = ""


@dataclass
class InstallerReport:
    file: str
    path: str
    size: int
    product_id: int | None
    title: str
    kind: str = ""                     # game / dlc / pack / ""
    version: str = ""                  # current / outdated / newer_installer / different / unknown
    id_source: str = ""                # "" from the installer; "size" / "name" found in GOG's catalog or on gogdb.org
    version_text: str = ""
    gog_version: str = ""
    problems: list[str] = field(default_factory=list)
    signature: str = ""                # valid / invalid / unsigned / presigning / unknown
    signature_text: str = ""
    signed_on: str = ""
    says_gog: bool = False             # an unsigned installer that names GOG.com as its company
    checksums: str = ""                # intact / damaged / untested / "" (not tested yet)
    checksums_text: str = ""
    checksums_when: float = 0.0
    stamp: str = ""


@dataclass
class GameReport:
    folder: str
    title: str = ""
    product_id: int | None = None
    state: str = UNKNOWN
    notes: list[str] = field(default_factory=list)
    installers: list[InstallerReport] = field(default_factory=list)
    extras_found: list[tuple[str, str]] = field(default_factory=list)       # (file, GOG's name for it)
    extras_different: list[dict] = field(default_factory=list)              # same name as GOG's, another size
    extras_missing: list[dict] = field(default_factory=list)                # base game + DLC you have
    extras_optional: list[dict] = field(default_factory=list)               # DLC not seen here: if you own them
    dlc_missing: list[dict] = field(default_factory=list)                   # DLC installers not here (if you own them)
    dlc_by_extras: list[dict] = field(default_factory=list)                 # DLC that are their extras (a soundtrack),
    #                                                                         all here; only a small installer isn't
    dlc_unlisted: list[int] = field(default_factory=list)                   # its DLC that gogdb.org has no page for
    zips: list[ZipReport] = field(default_factory=list)                     # extras that can be tested
    other_files: list[str] = field(default_factory=list)                    # not one of GOG's extras
    gogdb: str = ""                                                          # gogdb.org page

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def size(self) -> int:
        return sum(i.size for i in self.installers)


def _state(g: GameReport) -> str:
    ins = g.installers
    if any(i.checksums == "damaged" for i in [*ins, *g.zips]):
        return DAMAGED
    if any(i.signature == authenticode.INVALID or i.signature == authenticode.UNSIGNED and (i.product_id or i.says_gog)
           for i in ins):
        return MODIFIED
    if any(i.problems for i in ins):
        return INCOMPLETE
    if any(i.product_id is None and i.title and i.signature not in (authenticode.VALID, PRESIGNING)
           for i in ins):
        return NOT_GOG
    if any(i.version in ("outdated", "newer_installer", "different") for i in ins):
        return OUTDATED
    if g.extras_missing:
        return MISSING_EXTRAS
    if not ins or any(i.version in ("", "unknown") for i in ins) or g.product_id is None:
        return UNKNOWN
    return OK


class Results:
    """What was found before, by installer: signature and checksum test results stay until a file changes. An installer
    that was moved (the folder renamed, say) keeps them: its files still have the same names, sizes and dates."""

    def __init__(self, path: Path | None = None):
        self.path = path or CACHE_DIR / "gog-installers.json"
        try:
            self.data: dict = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.lock = threading.Lock()
        self.by_stamp = {d["stamp"]: d for d in self.data.values() if isinstance(d, dict) and d.get("stamp")}

    def get(self, inst: Installer) -> dict:
        d, stamp = self.data.get(str(inst.exe)) or {}, inst.stamp
        if d.get("stamp") == stamp:
            return d
        return dict(self.by_stamp.get(stamp) or {}) if not stamp.endswith(":-") else {}

    def put(self, inst: Installer, **vals) -> None:
        with self.lock:
            d = self.get(inst)
            d.update(vals, stamp=inst.stamp)
            self.data[str(inst.exe)] = self.by_stamp[d["stamp"]] = d

    @staticmethod
    def _zip_key(f: Path) -> tuple[str, str]:
        st = f.stat()
        return f"zip:{f}", f"zip:{f.name}:{st.st_size}:{int(st.st_mtime)}"

    def get_zip(self, f: Path) -> dict:
        key, stamp = self._zip_key(f)
        d = self.data.get(key) or {}
        return (d if d.get("stamp") == stamp else self.by_stamp.get(stamp) or {}).get("checksums") or {}

    def put_zip(self, f: Path, checksums: dict) -> None:
        with self.lock:
            key, stamp = self._zip_key(f)
            self.data[key] = self.by_stamp[stamp] = {"stamp": stamp, "checksums": checksums}

    def save(self) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".part")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            tmp.replace(self.path)


def _by_the_game(g: GameReport, main: InstallerReport, base: dict) -> None:
    """What GOG's records of a DLC can't say, its game's do: a DLC that gogdb.org has no page for, and the version of
    one made for the game's other edition. GOG builds both together, with the same version number."""
    newest = main.gog_version if main.version == "current" else ""
    ids = _ints(base.get("dlcs") or [])
    for r in g.installers:
        if r is main or r.product_id not in ids:
            continue
        unknown = not r.kind
        r.kind = r.kind or "dlc"
        if newest and r.version in ("unknown", "outdated", "newer_installer", "different") and \
                _names_version(_norm(Path(r.path).stem), newest):
            r.version, r.gog_version = "current", newest
            r.version_text = f"the same version as the game's current one ({newest})" + (
                "; gogdb.org has no page for this DLC" if unknown else "")


def check_game(folder: Path, results: Results | None = None, checksums: bool = False, refresh: bool = False,
               progress: Callable[[float, str], None] = lambda f, what: None,
               cancel: threading.Event | None = None) -> GameReport:
    """Everything about one game's folder. ``checksums``: also read the installers through (slow)."""
    results = results or Results()
    folder = Path(folder)
    g = GameReport(str(folder), folder.name)
    own = game_tree(folder, results, refresh)[0]
    insts, files, unpacked = [], [], []
    for d in own:
        i, f = _read_folder(d)
        insts += i
        files += f
    for d in own[1:]:                       # an extra may be unpacked into a folder; one with installers isn't that
        if d.name.lower() not in _OWN_FOLDERS and not any(d in i.exe.parents for i in insts):
            unpacked.append(d)

    def rel(p: Path) -> str:
        return p.relative_to(folder).as_posix() + ("/" if p in unpacked else "")
    products: dict[int, dict] = {}
    have_ids: set[int] = set()
    for inst in insts:
        if cancel is not None and cancel.is_set():
            break
        known = results.get(inst)
        r = InstallerReport(rel(inst.exe), str(inst.exe), inst.size, None, "", problems=list(inst.problems),
                            stamp=inst.stamp)
        g.installers.append(r)
        if not inst.exe.exists():
            continue
        # product ID
        if "product_id" in known:
            r.product_id, r.title = known["product_id"], known.get("title", "")
            r.id_source = known.get("id_source", "")
        else:
            try:
                r.product_id, r.title = product_id(inst.exe)
                results.put(inst, product_id=r.product_id, title=r.title)
            except (GogError, OSError, subprocess.SubprocessError) as exc:
                g.notes.append(f"{inst.exe.name}: {exc}")
        # signature (fast, remembered)
        sig = known.get("signature")
        if not sig:
            s = authenticode.verify(inst.exe)
            sig = {"state": s.state, "text": s.note, "when": s.when}
            results.put(inst, signature=sig)
        r.signature, r.signature_text, r.signed_on = sig["state"], sig["text"], sig.get("when", "")
        if r.signature == authenticode.VALID and "gog" not in r.signature_text.lower():
            r.signature, r.signature_text = authenticode.INVALID, "signed, but not by GOG: " + r.signature_text
        if r.signature == authenticode.UNSIGNED:
            made = known.get("made_by")
            if not made:
                made = list(made_by(inst.exe))
                results.put(inst, made_by=made)
            r.says_gog = made[1]
            r.signature, r.signature_text = _unsigned(made[0], made[1], r.product_id)
        ck = known.get("checksums")
        if ck:
            r.checksums, r.checksums_text, r.checksums_when = ck["state"], ck["text"], ck.get("when", 0.0)
        # GOG's older installers carry no ID: find the product by its name (if GOG signed it, or it's from before that)
        gogs = r.signature in (authenticode.VALID, PRESIGNING)
        if r.product_id is None and r.title and gogs and known.get("lookup") != LOOKUP:
            pid, src, note = find_product(inst, r.title, refresh)
            if note:
                g.notes.append(note)
            if pid or not note:             # remember a result, but not a failure to reach GOG
                r.product_id, r.id_source = pid, src
                results.put(inst, product_id=pid, title=r.title, id_source=src, lookup=LOOKUP)
        if r.product_id:
            have_ids.add(r.product_id)
            if r.product_id not in products:
                doc, note = gogdb_product(r.product_id, refresh)
                if note:
                    g.notes.append(note)
                if doc:
                    products[r.product_id] = doc
            doc = products.get(r.product_id)
            old = None
            if doc and r.signature == PRESIGNING and r.id_source == "name":
                old = _presigning_version(r.title, doc)
            if old:
                r.kind = doc.get("type", "")
                r.version, r.version_text, r.gog_version = old.state, old.text, old.gog_version
                r.version_text += " (no product ID inside: found by its name)"
            elif doc and r.id_source == "name":
                r.kind = doc.get("type", "")
                r.version, r.version_text = "unknown", (
                    f"probably {doc.get('title') or r.title} (GOG's older installer without a product ID, found by "
                    f"its name only: its size matches none of GOG's current downloads, so it may be an older one)")
            elif doc:
                r.kind = doc.get("type", "")
                v = check_version(inst, doc, r.signed_on)
                r.version, r.version_text, r.gog_version = v.state, v.text, v.gog_version
                if r.id_source == "size":
                    r.version_text += " (an older GOG installer without a product ID, found by its name and size)"
            else:
                r.version, r.version_text = "unknown", "not found on gogdb.org"
        elif r.title and gogs:
            r.version, r.version_text = "unknown", ("one of GOG's older installers, without a product ID inside; "
                                                    "neither GOG's catalog nor gogdb.org has it under its name")
        elif r.title:
            r.version, r.version_text = "unknown", "no GOG product ID in this installer"
    # the main game: the product that isn't a DLC (or the first)
    main = next((r for r in g.installers if r.kind == "game"), None) or next(
        (r for r in g.installers if r.product_id and r.kind != "dlc"), None) or next(
        (r for r in g.installers if r.product_id), None)
    base = None
    if main is not None:
        base = products.get(main.product_id)
        g.product_id = main.product_id
        g.gogdb = GOGDB_PAGE.format(id=main.product_id)
        if base:
            g.title = base.get("title") or main.title or g.title
    # extras: the base game's and its DLC's
    candidates: list[Extra] = []
    dlcs: dict[int, dict] = {}
    if base:
        candidates += _bonuses(base)
        for did in base.get("dlcs") or []:
            if cancel is not None and cancel.is_set():
                break
            doc, _note = gogdb_product(int(did), refresh)
            if not doc and _note == NO_PAGE and int(did) not in have_ids:
                g.dlc_unlisted.append(int(did))
            if doc:
                dlcs[int(did)] = doc
                candidates += _bonuses(doc, doc)
        _by_the_game(g, main, base)
    pairs, rest = match_extras(files, candidates, g.title, unpacked)
    g.extras_found = [(rel(f), x.name + (f" ({x.dlc_title})" if x.dlc_title else "")) for f, x in pairs.items()]
    for f, x in pairs.items():
        if f in unpacked:                   # the download is packed: another size says nothing
            continue
        size = f.stat().st_size
        if not _same_extra_size(size, x):
            g.extras_different.append({"file": rel(f), "size": size, "name": x.name, "gog_size": x.size,
                                       "dlc": x.dlc_title})
    g.other_files = _left_over(rest, folder)
    owned = set(have_ids) | {x.dlc_id for x in pairs.values() if x.dlc_id}
    got = {id(x) for x in pairs.values()}
    for x in candidates:
        if id(x) in got:
            continue
        item = {"name": x.name, "size": x.size, "kind": x.kind, "dlc": x.dlc_title}
        (g.extras_missing if x.dlc_id is None or x.dlc_id in owned else g.extras_optional).append(item)
    for did, doc in dlcs.items():
        if did in have_ids:
            continue
        sizes = [i.get("total_size") or 0 for i in doc.get("dl_installer") or [] if i.get("os") == "windows"]
        if not sizes:
            continue
        item = {"id": did, "title": doc.get("title", str(did)), "owned_extras": did in owned, "size": max(sizes)}
        own_x = [x for x in candidates if x.dlc_id == did]
        # a soundtrack or artbook DLC: what was bought are the extras, its installer is too small to hold them
        if own_x and all(id(x) in got for x in own_x) and max(sizes) <= sum(x.size for x in own_x) * EXTRAS_DLC:
            g.dlc_by_extras.append(item)
        else:
            g.dlc_missing.append(item)
    zips = zip_files(files)
    for f in zips:
        ck = results.get_zip(f)
        g.zips.append(ZipReport(rel(f), str(f), f.stat().st_size, ck.get("state", ""), ck.get("text", "")))
    # checksums last (slow)
    if checksums:
        for inst, r in zip(insts, g.installers):
            if cancel is not None and cancel.is_set():
                break
            if not inst.exe.exists() or r.checksums in ("intact", "damaged"):
                continue
            if inst.rar:                    # older format: the installer itself, then its RAR parts
                ok, note = test_checksums(inst.exe, lambda f, n=inst.exe.name: progress(f * 0.05, n), cancel)
                if ok is not False:
                    ok2, note2 = test_rar(inst, r.product_id, lambda f, n=inst.exe.name: progress(0.05 + f * 0.95, n),
                                          cancel)
                    ok = False if ok2 is False else ok if ok2 else None
                    note = note2 if ok2 is not True else f"{note}; {note2}"
            else:
                ok, note = test_checksums(inst.exe, lambda f, n=inst.exe.name: progress(f, n), cancel)
            r.checksums = "intact" if ok else "damaged" if ok is False else "untested"
            r.checksums_text, r.checksums_when = note, time.time()
            results.put(inst, checksums={"state": r.checksums, "text": note, "when": r.checksums_when})
        for f, zr in zip(zips, g.zips):
            if cancel is not None and cancel.is_set():
                break
            if zr.checksums in ("intact", "damaged"):
                continue
            ok, zr.checksums_text = test_zip(f, lambda x, n=f.name: progress(x, n), cancel)
            zr.checksums = "intact" if ok else "damaged" if ok is False else "untested"
            results.put_zip(f, {"state": zr.checksums, "text": zr.checksums_text, "when": time.time()})
    g.state = _state(g)
    return g


def check_all(root: Path, checksums: bool = False, refresh: bool = False,
              progress: Callable[[int, int, str, float], None] = lambda i, n, what, f: None,
              cancel: threading.Event | None = None, results: Results | None = None) -> list[GameReport]:
    results = results or Results()
    folders = game_folders(Path(root), results=results, refresh=refresh)
    out = []
    try:
        for i, d in enumerate(folders):
            if cancel is not None and cancel.is_set():
                break
            progress(i, len(folders), d.name, 0.0)
            out.append(check_game(d, results, checksums, refresh,
                                  lambda f, what, i=i, d=d: progress(i, len(folders), f"{d.name}: {what}", f), cancel))
            results.save()
    finally:
        results.save()
    return out


# ------------------------------------------------------------------ reports

def _mib(n: int) -> str:
    return f"{n / MIB:,.0f} MB" if n >= MIB else "<1 MB"


def about_size(gog_size: int) -> str:
    return f"GOG's records say {_mib(gog_size)}, but their sizes of extras are often off"


def unlisted(g: GameReport) -> str:
    n = len(g.dlc_unlisted)
    return (f"{n} more DLC of this game {'has' if n == 1 else 'have'} no page on gogdb.org, so whether you're missing "
            f"{'it' if n == 1 else 'them'} can't be checked (product ID {', '.join(map(str, g.dlc_unlisted))})")


def describe(g: GameReport) -> list[str]:
    """The lines of a text report for one game."""
    lines = [f"[{g.state}] {g.title}  ({g.folder})"]
    for r in g.installers:
        bits = [r.version_text or r.version or "version not checked"]
        bits.append({"valid": "signed by GOG", "invalid": "SIGNATURE INVALID", "unsigned": "NOT SIGNED",
                     PRESIGNING: "from before GOG signed its installers",
                     "unknown": "signature not checked"}.get(r.signature, "signature not checked")
                    + (f" {r.signed_on}" if r.signature == "valid" and r.signed_on else ""))
        if r.checksums:
            bits.append({"intact": "checksums OK", "damaged": "CHECKSUMS FAILED",
                         "untested": "checksums not tested"}[r.checksums])
        lines.append(f"    {r.file}: " + "; ".join(bits))
        for p in r.problems:
            lines.append(f"      ! {p}")
        if r.signature in ("invalid", "unsigned") and r.signature_text:
            lines.append(f"      ! {r.signature_text}")
        if r.signature == PRESIGNING:
            lines.append(f"      - {r.signature_text}")
        if r.checksums in ("damaged", "untested") and r.checksums_text:
            lines.append(f"      {'!' if r.checksums == 'damaged' else '-'} {r.checksums_text}")
    zips = {z.file: z for z in g.zips}
    sizes = {x["file"]: x["gog_size"] for x in g.extras_different}
    for f, name in g.extras_found:
        z = zips.get(f)
        lines.append(f"    extra: {f} - GOG's {name}" + (f" ({about_size(sizes[f])})" if f in sizes else "") +
                     ("; checksums OK" if z and z.checksums == "intact" else ""))
    for z in g.zips:
        if z.checksums == "damaged":
            lines.append(f"      ! {z.file}: DAMAGED, {z.checksums_text}")
    for d in g.dlc_by_extras:
        lines.append(f"    DLC: {d['title']} - all its extras are here (only GOG's {_mib(d['size'])} installer "
                     f"for it isn't, too small to hold them)")
    for x in g.extras_missing:
        lines.append(f"    missing extra: {x['name']} ({_mib(x['size'])})" + (f" - from {x['dlc']}" if x["dlc"] else ""))
    for d in g.dlc_missing:
        why = "you have extras of it" if d["owned_extras"] else "if you own it"
        lines.append(f"    DLC installer not here ({why}): {d['title']}")
    if g.dlc_unlisted:
        lines.append(f"    {unlisted(g)}")
    for x in g.extras_optional:
        lines.append(f"    DLC extra (if you own {x['dlc']}): {x['name']} ({_mib(x['size'])})")
    for f in g.other_files:
        lines.append(f"    not in gogdb.org's list of extras: {f}")
    for n in g.notes:
        lines.append(f"    note: {n}")
    return lines


def text_report(games: list[GameReport]) -> str:
    counts = {s: sum(g.state == s for g in games) for s in STATE_ORDER}
    head = f"GOG installers: {len(games)} game(s) - " + ", ".join(f"{n} {s}" for s, n in counts.items() if n)
    body = []
    for g in sorted(games, key=lambda g: (STATE_ORDER.index(g.state), g.title.lower())):
        body += describe(g) + [""]
    return head + "\n\n" + "\n".join(body)


# ------------------------------------------------------------------ command line

def cli(argv: list[str]) -> int:
    """rom-verifier --gog-check <folder> [--checksums] [--refresh] [--json FILE]"""
    import argparse
    ap = argparse.ArgumentParser(prog="rom-verifier --gog-check",
                                 description="Check GOG offline installers: version (gogdb.org), parts, extras, "
                                             "GOG's signature and, with --checksums, the data inside. Read-only.")
    ap.add_argument("folder", type=Path, help="a game's folder, or a folder of game folders")
    ap.add_argument("--checksums", action="store_true", help="also read every installer through (slow)")
    ap.add_argument("--refresh", action="store_true", help="ask gogdb.org again even if its data is less than a day old")
    ap.add_argument("--json", type=Path, metavar="FILE", help="also save the results as JSON")
    a = ap.parse_args(argv)
    if not a.folder.is_dir():
        ap.error(f"not a folder: {a.folder}")
    if not innoextract():
        print("innoextract isn't installed: versions and checksums can't be checked (only signatures and parts).")

    import sys
    tty = sys.stdout is not None and sys.stdout.isatty()

    def prog(i, n, what, f):
        if not tty:
            return
        print(f"\r[{i + 1}/{n}] {what[:70]:<70} {f * 100:5.1f}%", end="", flush=True)
    try:
        games = check_all(a.folder, a.checksums, a.refresh, prog)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    if tty:
        print("\r" + " " * 90 + "\r", end="")
    print(text_report(games))
    if a.json:
        a.json.write_text(json.dumps([g.as_dict() for g in games], indent=1), encoding="utf-8")
        print(f"Saved {a.json}")
    bad = {DAMAGED, MODIFIED, INCOMPLETE, NOT_GOG}
    return 1 if any(g.state in bad for g in games) else 0
