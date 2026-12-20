# Unified Rom Tools (URT)

**ROM Verifier, ROM Renamer & ROM Workshop** (the code and settings folders are named `romtools`).

> **Disclaimer: written by AI.** This software was written by **Claude**, an AI model made by Anthropic, directed
> and tested by its maintainer. It's provided as is, without warranty (see the GPL). It only renames, moves,
> converts or deletes files when you tell it to, always with a preview, a check or an undo, but **keep backups of
> anything you can't replace** and review what it proposes before applying it.
> Thanks to the open-source tools and databases it builds on: see **[CREDITS.md](CREDITS.md)**.

Three Linux-native Qt (PySide6) desktop apps for a RomM-style library (`roms/<system>/…`).

## Install

**Linux (from source, for development):**

```bash
./install.sh
```

**Linux / Windows (portable builds):** `romtools-<version>-linux-x64.tar.gz` and
`romtools-<version>-windows-x64.zip` need no installation. Extract and run `rom-verifier` / `ROM Verifier.exe`.
Both bundle chdman and 7-Zip, and keep all settings, DATs, tags and remembered scans in a `data` folder next to
the programs, so the folder can be moved or carried on a USB stick (delete `portable.txt` to use per-user
settings instead). On Linux, `./install.sh` inside the folder optionally adds menu entries. The Linux build
runs on distros with glibc 2.38 or newer (Ubuntu 24.04+, Debian 13, Fedora 39+, current Arch/CachyOS). To
build either yourself, see [BUILDING.md](BUILDING.md).

Adds `rom-verifier`, `rom-renamer` and `rom-workshop` (old names `rom-optimizer` and `rom-converter` still work) to `~/.local/bin` and to your app menu (Games / Utilities).
Requirements (already present on this machine): `pyside6`, `mame-tools` (chdman), `7zip`. It also fetches the
same pinned, checksum-verified `nodtool` (RVZ/CISO), `nsz`, `xdelta3` and `innoextract` (GOG installers) the builds
bundle into `./tools`
(`make tools` does just that step).

## ROM Verifier (read-only)

ROMs are identified by **what's in them**: folder names, file names and extensions only serve as hints. Loose files,
deep folder trees, files without an extension, wrong folders, zips inside zips, copier headers, byte-swapped N64 dumps
and trimmed dumps are all fine. What no DAT knows is still recognised by its own header where the format has one (not:
Atari 2600, PC Engine cartridges and a few others, nor CHDs, which only their hash can tell).

Point it at **any folder**. Sub-folders recognised as systems (`psx/`, `snes/`, … as RomM, ES-DE or Batocera
lay them out) are checked against their own DAT. Everything else (ROMs and zip/7z/rar archives lying directly
in the folder, game-named folders like `Blue Stinger (USA)/`, nested collections up to 3 levels deep) appears
as **Other folders & loose files** and is identified against all your DATs at once, so no system has to be
picked. If the folder you choose is itself a system folder (e.g. `…/gb`), its own DAT is used.

**Check Files…** (top bar, `Ctrl+O` / `Ctrl+Shift+O`, or drag files and folders onto the window) verifies
any ROM, archive or folder right away, wherever it is, without touching your library setting or ticked systems.

**Compressed GameCube / Wii images** (`.rvz`, `.ciso`, `.gcz`, `.wia`, `.wbfs`) are checked by the disc inside
them: the bundled `nodtool` decompresses the image in memory (nothing is written to disk) and its SHA-1 is
compared with the Redump entry for the plain `.iso`. WBFS files are scrubbed when made, so they can't match.

**Console packages** (PS4 `.pkg`, Switch `.nsp` / `.nsz` / `.xci` / `.xcz`) have no DAT, so they are
**Identified** from their own data instead of hashed (only headers are read, so it takes milliseconds): title,
Title ID, Game / Update / DLC (and what a Switch bundle contains), version and display version, region,
content ID, required firmware, backport. Looking at the whole folder together, packages are marked **Check**
when an update or DLC has no base game, DLC is for another region's version of your game, a file is a
duplicate, or an update is older than another one you have. Switch packages need your own `prod.keys`
(*Settings → Switch keys*: prod.keys, and title.keys for packages without a ticket; shared by all three apps). *Library Checks → Check Game Updates* compares your Switch updates with
the newest one in the public, key-free title list (github.com/blawar/titledb, community-kept). The list is kept on
this computer, so the check works offline; *Settings → Game updates* updates it (*Update Now*, or by itself when ROM
Verifier starts), downloading it only when it changed. The **Update** column says it in words, e.g. *Up to date (update 4, 1 Feb 2024)* or *Update 5 available
(10 May 2024) · you have 4*; the *Newer update* chip and the banner's *Show Them* list just those games. Wii U games are
compared the same way with a list that comes with the app (no release dates; a game that isn't in it says *No update
listed*). For PS4, right-click a package → *Look Up Updates Online* opens its patch page.
For every other system the same check looks for a **newer revision** in your DATs: No-Intro and Redump name
re-releases *(Rev 1)*, *(Rev A)* or *(v1.1)*, so a game whose DAT lists a later revision of the same release (title,
region and other tags alike) says *Newer revision in the DAT: Rev 1 · you have the original*. No download needed.

1. **Settings → DATs** → *Download All Missing*. Disc systems get official **Redump** DATs; cartridge systems
   get **No-Intro** DATs (libretro mirror). *Add DAT File…* imports any Logiqx / ClrMamePro DAT
   (Dat-o-Matic packs, translation DATs, …); several DATs per folder are merged.
2. Tick systems → **Scan Library** (F5; *Full Rescan* is Shift+F5). If a ticked system has no DAT yet, the Verifier offers to download it first
   (*Download and scan* / *Scan without them*, with *Don't ask again for these systems*).

**Switch keys** (your own; romtools never includes any) are set in one place and used by all three apps:
ROM Verifier → *Settings* → *Switch prod.keys* / *Switch title.keys*, or ROM Workshop → *Convert & Extract* → *Options* →
*Switch keys* / *Title keys*. `prod.keys` is needed to read Switch packages and for NSZ / RomFS extraction;
`title.keys` (hactool format, `rights ID = key`) only for content whose package carries no ticket. If a task
needs one that isn't set, ROM Workshop asks you to locate it.

| Status | Meaning |
|---|---|
| Verified | hashes match the DAT and the name is right |
| Misnamed | good dump, wrong name → fix with ROM Renamer |
| Wrong folder | good dump, but in another system's folder → sort it with ROM Renamer |
| Partial | some tracks match (e.g. a Dreamcast CHD built from a TOSEC GDI: data OK, audio offset differs) |
| Bad dump | name is in the DAT but data differs (bad dump, hack, trimmed, patched) |
| Unknown | hashes aren't in the DAT (hacks, translations, homebrew) |
| Modified | tagged as a hack / translation / undub / other mod, so it's expected not to match |

**Hacks & translations:** a modified ROM can never match No-Intro/Redump, so it would otherwise show as
*Bad dump* (original name) or *Unknown*. Files are tagged automatically from common naming conventions
(`[T-En by …]`, `(T-En)`, `English Patched`, `(Hack)`, `[h1]`, `Undub`, `[f1]`, `[t1]`, `(Proto)`,
`(PD)`/Homebrew, …), and **right-click → Mark as…** sets *Translation, Hack, Undub, Improvement, Homebrew,
Trainer, Prototype, Modified* or a custom tag; *Not modified* overrides name detection and *Automatic* goes
back to it. Marks are stored by file content in `~/.local/share/romtools/marks.json`, so they survive
renames and moves. Tagged files get the *Modified* status (with its own filter chip), a *Tag* column (✎ =
marked by you) and are never renamed by the Renamer's DAT mode.

How formats are checked:
- **CHD**: the original tracks are rebuilt with `chdman` (CD split per track, GD-ROM via GDI, DVD as ISO)
  and hashed. The CHD itself is only read. *Settings → Performance* picks where the rebuilt data goes:
  - **RAM (default, no SSD writes)**: `chdman` writes into `/dev/shm` while the tool hashes right behind
    it and frees each chunk once hashed. If hashing falls behind, `chdman` is paused. Peak RAM is about
    35 MB per CHD, even for 8.5 GB PS2 discs.
  - **SSD**: full temp files in the Settings temp folder (default `/var/tmp/romtools`), deleted after
    hashing. Writes up to a whole disc image per CHD to disk.
  - Switching during a run only affects the next run.
- **zip / 7z / rar**: every member is hashed by streaming (no extraction to disk). An archive holding several
  games shows one row per game (`collection.zip › Game (USA).gb`), each with its own status; files of one game
  (e.g. a zipped .cue/.bin) stay together. The Renamer never renames an archive after one game inside it.
- **cue/bin, gdi** sets: every track hashed.
- **Dreamcast GD-ROM CHDs** are rebuilt as split .cue/.bin (not .gdi), and a 2-second pregap that chdman
  leaves out of the track file is hashed back in as silence, the way Redump's track files contain it.
  (.gdi output drops or misplaces that pregap, so every Dreamcast CHD used to show *Partial*.)
- **NES / FDS / Lynx / 7800 / SNES copier headers**: hashed with and without the header in one pass.
- **Scan Library (F5)** reuses results remembered from earlier scans and only hashes ROMs that are new or
  changed (by size/date). **Full Rescan (Shift+F5)** re-hashes everything and replaces what's remembered.
  Right-click → *Full re-scan of selected* does the same for a few rows. Remembered results show up as soon
  as the window opens (`~/.cache/romtools/hashes.sqlite`; Settings → *Forget all remembered scans*).

**CHD type check:** every CHD gets a *CHD type* column (CD / DVD / GD). A CHD stored as the wrong type is
flagged (e.g. a PS2 DVD game packed with `createcd`), using: a "CD" bigger than any CD can hold, the Redump
DAT (.iso = DVD, .bin/.cue = CD), or the system (PS1 = CD, PSP = DVD, Dreamcast = GD-ROM). The *Wrong CHD
type* chip filters to them. **Fix CHD Types…** (top bar, lit up when there's something to fix, or right-click) converts them: the disc image is
unpacked to RAM or the SSD temp folder (as chosen in *Settings → Performance*), a new CHD is created next to the original,
`chdman verify`'d and read back to prove its data SHA-1 is identical; only then is the original moved to the
trash and the new CHD given its name. Any failure leaves the original untouched. Single-track 2048-byte CD
CHDs (made from an .iso) convert to DVD losslessly; DVD → CD is also supported. GD-ROM mismatches are reported
but must be re-created from the original .gdi/.cue.

Right-click rows for: open folder, copy paths / SHA-1s / DAT names, re-check. *☰ → Export Report* writes a CSV
(per track hashes) or a plain-text summary.

**Wii U**: `.wua` archives and extracted games are identified from their own data (no keys needed); `.wud` / `.iso` disc images
are checked with Redump's DAT, `.wux` can't be checked.

**Library Checks** (top bar) check the whole collection:
- **Check package integrity**: reads whole PS4 / Switch packages and compares them with the hashes and signatures they
  carry, without extracting. Proves the data is as it was packed, not that a game runs.
- **Duplicates**: identical copies, the same game with other data, and other versions; ticked copies go to the trash.
- **Missing discs** of multi-disc games, and **BIOS files** against the libretro database's hashes.
- **Check GOG installers**: a window of its own for GOG offline installers (`setup_*.exe` with its `-1.bin`, `-2.bin`
  … parts), in any folder: a game's folder or one of game folders. DLC and extras may be in folders inside the game's
  folder, under any name; extras also unpacked. For each game it says
  - whether each installer is **GOG's current version**: the GOG product ID inside the installer (read with
    `innoextract`) is looked up on **[gogdb.org](https://www.gogdb.org)**, which records every GOG download. GOG's
    installers from before about 2015 carry no ID: they are found in GOG's own store catalog by the game's name inside
    them (or on gogdb.org, when GOG no longer sells the game), and taken as that game only when the size matches too,
    or, for installers from before GOG signed them, when the whole name does. When GOG's download differs from yours, it
    says
    whether GOG has a **newer version** of the game (a build published after GOG signed yours) or a **newer installer
    of the same version** (GOG re-packed it);
    an edition GOG keeps next to its main download, with version numbers of its own, counts as current too;
  - whether a **part is missing** or cut short (GOG's older installers keep their data in RAR parts of another size;
    those are recognised);
  - which **extras** GOG offers (manual, soundtrack, artbook …) **aren't in the folder**. Extras of a DLC count once the
    DLC is yours (its installer or one of its extras is there); other DLC are listed as *if you own it*, since only your
    GOG account knows what you own. A DLC without a page on gogdb.org is mentioned by its product ID;
  - that each installer carries **GOG's valid digital signature** and is unchanged since GOG signed it (checked in
    Python, no tools needed). The signer's certificate is not checked against a certificate authority.
    GOG's installers from its first years (before about 2012) were never signed: they are recognised by the old Inno
    Setup they were made with and marked *None (older GOG)*, as there is no signature to check;
  - and, with **Test Checksums…**, that every file inside an installer, or a zip file of extras, matches the checksum it carries
    (`innoextract --test`; the RAR parts of older installers with 7-Zip, through temporary links in the cache folder,
    never next to the installers; reads everything, about 10 seconds per GB over a network).

  Statuses, worst first: *Damaged*, *Modified* (changed since GOG signed it, or GOG's signature is missing),
  *Incomplete*, *Not GOG*,
  *Outdated*, *Missing extras*, *Unknown*, *OK*. gogdb.org's records are kept for a day; signature and checksum results
  until a file changes. Nothing is changed or downloaded but those records. Without innoextract (`pacman -S innoextract`,
  or Settings → Tools; the builds and `make tools` bring it) only signatures and parts are checked. gogdb.org sees which GOG
  product IDs are looked up, and it and GOG's catalog (catalog.gog.com) the game names of older installers without an
  ID; nothing else about your files. The same check runs on the command line:
  `rom-verifier --gog-check <folder> [--checksums] [--json report.json]` (on Windows `ROM Verifier.exe` has no console:
  use `--json` and read the file).

## The top bar and Settings (all three apps)

Every app has the same top bar: the three apps on the left (**ROM Verifier**, **ROM Renamer**, **ROM Workshop**,
the one you're in highlighted; click another to open it), the app's own few actions in the middle, and **Settings**
(`Ctrl+,`) and **☰** (check for updates, about, credits) on the right.

**Settings** is one window shared by all three apps: *Library* (the folder, forgetting remembered scans), *DATs*
(download, update, import, and which DAT each system folder uses), *Switch keys*, *Game updates* (the Switch update list: when it was fetched, how often, download or delete it),
*BIOS files* (the folders checked, the BIOS list), *Tools* (7-Zip, nodtool, nsz, nstool, xdelta3: version, your own
copy), *Data and storage* (where everything is kept and how big it is; saving and loading all settings),
*Performance* (files and CHDs at once,
unpacking CHDs in RAM or on the SSD, the temp folder), *Conversion* (ROM Workshop's compression, hunk size, .iso
detection, CPU threads), *chdman* (which one, its version, updating it) and *General* (theme, what happens when a long
task ends, checking for new versions).

**When a long task ends** (a scan, preview, check, rename or conversion queue that took over a minute), a short sound
plays and a summary window shows what happened, with a button to the problems where there are some. Both can be turned
off in *Settings → General*; shorter tasks only update the window, and the taskbar always shows that a task ended.

## ROM Renamer (preview first, undoable)

One panel with four sections; tick the ones you want and press **Scan Library for Renames** (F5) for one combined preview, or
**Rename Specific Files…** (or drag and drop) to preview them for picked files or folders only.
If two sections would rename the same file, the DAT name wins, then the package name, then the cleanup rules; the
*Reason* column says which section each change comes from.

- **Sort into system folders** (off by default): moves loose or misplaced ROMs into their system's folder, using the one
  you already have or making it. Tracks, playlists and saves go along; extensions the system doesn't use can be fixed,
  and folders left empty removed.
- **Game folders (games of several files)** (off by default): a disc with track files (.cue + .bin, .gdi,
  .ccd + .img + .sub, .mds + .mdf) gets a folder of its own; the discs of a multi-disc game share one, with an .m3u
  playlist in disc order (an .m3u you already have is moved along and updated). Each part can be switched off, the
  playlist can also go next to the discs without a folder, and folders can be named like the file inside
  (`Game (USA).m3u/`) so ES-DE shows each as one game. Works on the names the other sections give; games of one file,
  and games already in a folder of their own, stay as they are.
- **GOG games (offline installers)**: one scheme for an archive of them, in any folder (not part of the library scan).
  *Preview GOG Games* shows every change, *Rename Now* makes them, *Rename History* undoes them:

  ```
  Game Title (2021) [v1.10] [GOG] {igdb-1234}/
      setup_game_title_1.10_(56780).exe, …-1.bin      the game's installer, all languages
      DLC/  Extras/  Patches/  Mods/                   only those that are needed
  ```

  GOG's own file names never change (versions are read from them). Which installer is the game, which a DLC and which
  files are extras comes from GOG's records, as in *Check GOG Installers*; files that aren't GOG's extras are proposed for
  *Extras* but not ticked. The version and the IGDB ID can be left out. Folders that already have such a name keep their
  title, year and ID; when GOG or IGDB has the installer's edition under another name or ID (*Definitive Edition*, GOTY
  …), the correction is listed but not ticked. The year is the edition's first release (GOG's GamesDB); the IGDB ID is looked up on Wikidata by
  the game's GOG or Steam ID, without an account, and left out when several fit. Those sites see which GOG games are
  looked up, nothing else. Folders with several games in them, or unknown ones, are left alone and listed in the status line.
- **Official names from DATs (No-Intro / Redump)**: renames verified-good ROMs to their exact DAT name (identified
  by hash, shares the Verifier's cache). By default it skips CHDs ROM Verifier hasn't checked yet; untick that to
  check them now, and choose whether they're unpacked in RAM or on the SSD.
- **Console packages (PS4 / Switch)**: see below.
- **Cleanup rules (any file)**: for names no DAT or package can give: strip ` (1)` duplicate markers,
  underscores → spaces, move leading "The", remove SMB-unsafe characters, find & replace / regex,
  optionally folders too.

Every proposal shows in a table: untick or edit the new name (double-click). Problems (target exists, two
items → same name, invalid name) are flagged and never applied. **`.m3u` playlists are updated** when
discs are renamed (and renamed themselves when all of their discs are). Nothing changes until **Rename Now**;
existing files are never overwritten. Every batch is journaled in `~/.local/share/romtools/rename-journal/`
and can be reverted from **Rename History**.

**Console packages** section: names PS4 PKGs and Switch packages from their own data, in the library's style:
`Title [CUSA00000]`, `Title [CUSA00000] (Update v1.09)`, `Title [CUSA00000] (DLC - Name)`, and for Switch
`Title [0100…][v0]` (bundles add `(+Update v…)` / `(+2 DLC)`). The title you already use for a game is kept,
release-group prefixes, ™ and full-width colons go, and names that only differ in punctuation are left alone.
Optionally **puts each game's base game, updates and DLC into one folder** (your existing game folder if
there is one; only for games with more than one file by default). Moves are undoable too; folders created
for them are removed again by Undo.

## ROM Workshop (formerly ROM Optimizer, and before that ROM Converter)

Converts, compresses, trims, patches and fixes ROMs and disc images. Three tabs, in the order you'd use them:
**Convert & Extract** (pick a task, add files, run the queue), **ROM Storage Advisor** (find what can be stored
smaller or load faster, and convert it right there) and **Patches & Translations**. Which chdman is used, and updating
it, is in *Settings → chdman*.

- **Convert & Extract** tab — pick a task, add files/folders (or drag & drop), *Start queue*:
  - *Create CHD (auto)*: `.cue/.gdi/.toc/.nrg` → `createcd`. For `.iso` it **detects CD vs DVD** and shows why
    in the *Detected as* column: the disc's own contents first (PSP `PSP GAME`; PS2 `BOOT2` vs PS1 `BOOT` in
    `SYSTEM.CNF`; Xbox / Xbox 360 / GameCube / Wii / Saturn / Sega CD / Dreamcast headers), then for small PS2
    images the Redump DAT (CD games are listed as .bin/.cue, DVD games as .iso), then the system folder,
    then size. It warns when the target emulator can't read CHD (Dolphin, xemu, Xenia, Cemu, RPCS3).
    *Always DVD* / *Always CD* override it.
  - *Extract CHD (auto)*: CD → `.cue` + `.bin` (one per track for multi-track discs), GD-ROM → `.gdi`,
    DVD → `.iso`, HD → `.img`.
  - *Verify*, *Recompress (copy with new codecs)*, *Info*, and **Fix CHD Types** (CD ↔ DVD, as in ROM Verifier).
  - **GameCube / Wii ↔ RVZ** (Dolphin's format, via the bundled `nodtool`; checked against the disc's SHA-1, and
    nodtool confirms Redump matches), **Switch NSP/XCI ↔ NSZ/XCZ** (bundled `nsz`, with your own `prod.keys`;
    verified by nsz, and decompressing gives back the identical NSP).
  - **Switch NSP / XCI → RomFS + ExeFS folders** (bundled `nstool`, your own `prod.keys`): one folder per game,
    `Title [TitleID] (vUpdate)/exefs` and `/romfs`, with the **newest update applied** (found in the same package
    or next to it, e.g. in the game's folder); DLC gets `Title [DLC ID] (DLC)/romfs`. The NCAs are copied out
    of the package into a work folder beside the output and removed afterwards. NSZ / XCZ: convert back first.
    A *sparse* base game (packaged without the data its update replaces) needs that update next to it.
  - **PS4 PKG → extracted game folder (BETA, use with care)**: romtools' own reader (`ps4pkg.py`), no other program
    and no key material: the keys of fake / homebrew packages come from their content ID and the default passcode.
    Official packages and licence-only DLC are skipped with the reason. All game data is checked against the
    signatures, and all system files against the digests, that the packer stored in the package; every written file
    is read back; output that doesn't match is removed. Packages are only read. Folders are named for shadPS4
    (`CUSA00000`). A game's newest update is merged in (or put into the already extracted game, keeping what it
    replaces); with *Merge updates* off it gets its own `CUSA00000-patch`. Split packages (`…_0.pkg`, `…_1.pkg`) work.
  - **Multi-disc playlists**: writes `Game (Region).m3u` for every set of `(Disc N)` files that lacks one.
  - **Trim / untrim NDS & 3DS** (reversible: only trims when the cut-off part is plain padding, checks that untrim
    gives back the exact file first; untrim picks the padding that matches No-Intro).
  - Every task writes a new file under a temporary name, checks it, and only then moves it into place; the
    original only goes to the trash when you ask for it (or for trim/untrim in place, after the check).
  - Options: output next to source or into a folder, CD/DVD codec presets (default / Zstandard / LZMA) or
    custom codecs, hunk size, jobs at once, CPU threads per job, overwrite, verify-after-create, and
    *move sources to the trash after a verified success* (off by default; only after `chdman verify` passes).
  - While it runs: a **queue status bar** (overall progress weighted by file size, counts per state,
    elapsed, ETA, throughput), a **Now running** card per active job (step "2/2 · Verifying CHD", chdman's
    live phase and compression ratio, step ETA, speed, output name), running rows highlighted with their
    step, and *Follow running job* keeps the live chdman log on screen. Progress is mirrored in the window
    title, the Convert & Extract tab label and the bottom status bar, so it's visible from every tab.
  - Existing outputs are skipped unless *Overwrite* is ticked; half-written CHDs are removed on failure or
    Stop; a free-space check runs before starting. Every job keeps its full chdman log.
- **Patches & Translations** tab — apply **IPS / EBP, BPS, UPS, PPF (1/2/3) and xdelta** patches (translations, hacks, fixes),
  several in a row if needed. Works on plain ROMs, single-game zip/7z/rar, `.cue` sets, `.iso` and **CHDs**
  (unpacked, patched and rebuilt as a new CHD of the same type, then `chdman verify`'d). The original is
  identified against your DATs first; BPS/UPS checksums are enforced (wrong ROM or already-patched ROM is
  refused) and copier headers are handled automatically. The original is never modified, an existing file is
  never overwritten, and the result can be tagged (Translation, Hack…) so ROM Verifier lists it as *Modified*.
- **Patches & Translations → Auto-match a folder of patches…** — each patch is matched to a ROM in your library: by the
  checksum BPS/UPS record (certain; unscanned files of the right size are hashed on the spot), by the original's
  name that xdelta patches store, or by name similarity (marked "check"). Tick and patch them all at once.
- **ROM Storage Advisor** tab — analyses a folder and lists what can be stored smaller without losing anything (disc
  images → CHD, GameCube/Wii → RVZ, Switch → NSZ, NDS/3DS trimming, Xbox ISOs → CHD for archiving) or load
  faster (LZMA CHDs → Zstandard), with estimates from compressing samples of your files and a warning where the
  emulator can't read the result. Every file gets its own row with its own estimate and tick box (tick a
  suggestion to tick all its files). **Run Ticked Now** converts them right there: a *Status* column shows each
  file's progress and result, and *Move the originals to the trash once the new file is verified* (on the tab)
  frees the space. *Add Ticked to Convert & Extract* only queues them, to check the options first.
- **Settings → chdman** — which chdman all three apps use, its version, the latest official MAME release and your
  pacman package. Update via *pacman* (opens a terminal: `sudo pacman -Syu mame-tools`) or *Build latest
  from official source* (MAME's GitHub tag, tools only, built in RAM when possible, installed to
  `~/.local/share/romtools/chdman/<tag>/`). On Windows, *Download latest official chdman.exe* (checked against MAME's
  published SHA-256).

## Updates

Every app's **☰** menu has *Check for Updates Now*; *Settings → General* has *Check for a new version when
an app starts* (on by default; at most twice a day; it reads one small file from GitHub's public API). A packaged build downloads the new
release, checks it against the release's `SHA256SUMS`, and unpacks it **next to** the current folder; a portable
build's `data/` (settings, DATs, tags, rename history) is copied over and the Linux menu entries are pointed at it.
The old folder is left as it was, so you can go back. Releases are **signed**: the update is only installed if the signature on its checksums matches the project's key built into the apps. A copy cloned with git is updated with `git pull --ff-only`.

## Files

| Path | What |
|---|---|
| `~/.config/romtools/config.json` | library path, folder → system/DAT mapping, settings |
| `~/.local/share/romtools/dats/` | downloaded / imported DATs |
| `~/.local/share/romtools/rename-journal/` | rename history (undo) |
| `~/.local/share/romtools/marks.json` | your hack / translation tags |
| `~/.cache/romtools/hashes.sqlite` | hash cache |
| `~/.local/share/romtools/chdman/` | chdman builds made by the updater |

## Disclaimer

Unified Rom Tools was written by Claude (Anthropic's AI model) with its maintainer, who directs the work, tests it
on a real library and publishes it. AI-written code can contain mistakes: it comes **without any warranty**, so
keep backups and check previews before applying changes. It is not affiliated with Nintendo, Sony, Sega,
Microsoft or any of the projects it uses, and it includes no keys, BIOS, firmware or games. Credits for every
bundled tool, library and database: **[CREDITS.md](CREDITS.md)**.

## License

Unified Rom Tools is free software under the **GNU General Public License v3.0** (see [LICENSE](LICENSE)). The
bundled third-party tools keep their own licenses, listed next to each one in `tools/` in the builds: chdman
(MAME, GPL-2.0-or-later), 7-Zip (LGPL), xdelta3 (Apache-2.0), nodtool (Apache-2.0 / MIT), nsz (MIT) and
nstool (MIT). No console keys or copyrighted game data are included; you supply your own `prod.keys` / `title.keys`.
