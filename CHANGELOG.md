# Changelog

The version lives in `romtools/__init__.py` (`__version__`) and is bumped for every fix or feature:
patch (1.2.x) for fixes, minor (1.x.0) for new features. Builds are named after it.

## 1.24.0
- **Check Game Updates covers Wii U**: your updates (.wua archives and extracted games) are compared with the newest known
  version: *Update v64 available · you have v48*, or *Up to date (v64)*. The list comes with the app, so it works offline
  with nothing to download. It comes from WiiUBrew's title database, which has no release dates; a game that isn't in it
  says *No update listed*.

## 1.23.0
- **ROM Workshop → Switch RomFS + ExeFS: sparse base games can be extracted.** Some base games are packaged without the
  data their update replaces; nstool can't read those and the extraction failed with "nstool produced no romfs". The
  work copy now gets its normal layout back first, so the game comes out complete, with the update applied.
- Such a base game without its update next to it is skipped with the reason (parts of it aren't in the file), and an
  update that doesn't supply what the base leaves out is refused instead of giving wrong files.

## 1.22.0
- **ROM Renamer → GOG games**: one naming and folder scheme for an archive of GOG offline installers. Game folders become
  `Title (Year) [v1.10] [GOG] {igdb-1234}` (version and ID optional; a folder that has such a name keeps its title, year
  and ID), DLC installers go into *DLC*, manuals, soundtracks and the like into *Extras*, GOG's patch files into
  *Patches*; *Bonus*, *Goodies* … become *Extras*, *Mods* stay as they are, and a game inside another one's folder gets
  its own. GOG's own file names never change. What belongs where comes from GOG's records, the year from GOG's GamesDB,
  the IGDB ID from Wikidata (no account; left out when it isn't certain). Previewed, editable and undoable like every
  other rename.
- **ROM Renamer → GOG games suggests the right edition**: a folder that is named in the scheme already, but after another
  edition than its installer (its title, or the IGDB ID), gets a correction in the preview, not ticked. New folders are
  named after the edition their installer is, also when GOG keeps two as one product. A mod that comes as a GOG
  installer stays in *Mods*.
- **Check GOG Installers tests extras too**: *Test Checksums…* also reads the zip files of manuals, soundtracks … through
  and reports damaged ones; tested ones are remembered like installers.
- **Check GOG Installers: wrong results fixed.** A game that GOG keeps in two editions with version numbers of their own
  (1.0 and an Enhanced Edition 3.0) was called outdated when it was the second one, its DLC "different". Entries in
  GOG's records without a download ("included in the game") were reported as missing extras, and so was a comic whose
  file is called *comix*. Manuals in several languages are no longer mixed up.
- Extras of another size than GOG's records say are no longer reported as "differs, GOG's copy may be newer": those sizes
  are often wrong. The size is still shown.
- DLC that gogdb.org has no page for is listed as such instead of being skipped silently; an installer of one counts as
  the game's DLC, current when it has the version of the game.
- **Check GOG Installers keeps its results when installers are moved or their folders renamed**: nothing has to be read
  through again.

## 1.21.1
- **Check GOG Installers: GOG's oldest installers aren't called Modified any more.** GOG didn't sign its installers in
  its first years (made with Inno Setup before 5.5). Those now show *None (older GOG)* as their signature, with an
  explanation, and get their version and extras checked like the others. *Modified* is kept for a broken signature, one
  that isn't GOG's, or a missing one where GOG's should be; an unsigned installer with nothing of GOG's in it is
  *Not GOG*.
- **Games GOG no longer sells are found too**: older installers without a product ID are looked for on gogdb.org when
  GOG's store catalog doesn't have them.
- **Folders inside a game's folder are read too**, whatever they're called: DLC installers in a *DLC* folder no longer
  count as missing (and are checked like the others), and extras count in any folder, also when they were unpacked
  into one (a *wallpapers* folder of pictures). GOG's own records say which installers are the game's DLC, so another
  game's folder inside is listed as a game of its own, and a game split into *Base game* and *DLC* folders is one game.
- **A soundtrack or artbook DLC counts as here when its files are.** GOG also has a tiny installer for some of these,
  which was reported as a DLC not here. The extras found are now listed too, with the name GOG gives them.

## 1.21.0
- **ROM Verifier → Library Checks → Check GOG Installers…**: checks GOG offline installers in any folder. For each
  game: GOG's current version or not (looked up on gogdb.org by the product ID inside the installer), missing or
  cut-short `.bin` parts, the extras GOG offers that aren't in the folder (DLC extras once the DLC is yours; other DLC
  as *if you own it*), and GOG's digital signature (valid and unchanged since GOG signed it, checked in Python).
  *Test Checksums…* reads the installers through and compares every file with the checksums inside. Results show
  worst first, with details per game and a gogdb.org link, and can be exported as text or JSON. Signature and
  checksum results are remembered until a file changes: Test Checksums reads only installers not tested yet (or changed
  since), and right-click → Test Checksums Again redoes the selected ones. GOG's **older installers** are understood
  too: those without a product ID inside are found in GOG's catalog by name (and size), and RAR parts are recognised
  and tested with 7-Zip. When GOG's download differs, the report says whether GOG has a **newer version** or a **newer
  installer of the same version**, and extras of another size than GOG's are shown as differing. Both builds now
  bundle **innoextract 1.9** (official release, signature checked) for the versions and checksums; from source,
  `make tools` fetches it.
- **Command line**: `rom-verifier --gog-check <folder> [--checksums] [--refresh] [--json FILE]` prints the same report
  (exit code 1 when an installer is damaged, modified, incomplete or not GOG's).

## 1.20.0
- **ROM Optimizer is now ROM Workshop.** It converts, compresses, trims, patches and fixes, so "Optimizer" undersold it.
  The program is `ROM Workshop.exe` / `rom-workshop`. The old names still start it: `ROM Optimizer.exe` /
  `rom-optimizer` stay in the folder (for your shortcuts, and so 1.19.0's updater can start this version), and
  `rom-optimizer` / `rom-converter` stay in ~/.local/bin. On Linux, `install.sh` replaces the old menu entry.
  Settings are unchanged.
- **One window per app.** Opening an app that's already open (from the app switcher at the top, the menu or a
  shortcut) brings its window to the front instead of opening a second one. Separate portable copies (with their own
  settings) stay separate.
- **ROM Renamer → Game folders**: games of several files get a folder of their own. A disc with its tracks
  (.cue + .bin, .gdi, .ccd + .img + .sub, .mds + .mdf), and multi-disc games (Disc 1, 2 …) together, with an .m3u
  playlist in disc order (an existing playlist is moved along and updated rather than duplicated). Options: each kind on
  or off, a playlist without a folder, and ES-DE folder names (`Game (USA).m3u/`). Saves and .sbi files go with
  their disc. It combines with official names and sorting, and Rename History undoes all of it, removing the made
  folders and playlists.

## 1.19.0
- **Check Game Updates works offline**: it only uses the update list on this computer and never downloads during a check.
  Without a list yet, the banner says so, with *Open Settings*.
- **Settings → Game updates → Update Now** asks for a newer Switch update list and downloads it only when it changed
  (otherwise nothing is downloaded); the page shows when it was downloaded and when it was last looked at.
- **Fix: ROM Renamer now renames misnamed cue/bin games** (e.g. a PS1 `Game.cue` the Verifier marks Misnamed). Before, it
  skipped every cue set. The cue gets the DAT name; misnamed tracks are renamed too and the cue's FILE lines rewritten
  to match (its encoding and line ends kept); playlists (.m3u) that list the cue are updated. All of it can be undone.
- ROM Renamer: *Undo Renames…* is now **Rename History…** (the list of every rename batch, each of which can be undone).
- **Fix (Windows): switching to another app with the buttons at the top could fail** with "couldn't be started:
  WinError 2" on some drives (cloud drives, RAM disks, mapped or substituted drives): the program's folder is no
  longer worked out by following links. If an app really is missing, the message says which file and suggests
  checking the antivirus's quarantine. The self-test checks that each app can find the other two.
- *Look for a newer list*: in the background when ROM Verifier starts, once a day (the default) or once a week, every
  start, or never (only with Update Now).

## 1.18.0
A simpler, shared layout for all three apps:
- **The same top bar everywhere**: the three apps on the left (ROM Verifier, ROM Renamer, ROM Optimizer; the one you're in
  is highlighted, click another to open it), each app's own few actions in the middle, **Settings** and **☰** (updates,
  about, credits) on the right. ROM Verifier's bar went from 17 items to 5 and fits a laptop screen again: *Scan Library*
  (Full Rescan in its dropdown), *Check Files…*, *Stop*, **Library Checks** (package integrity, duplicates, missing
  discs, BIOS files, game updates) and *Fix CHD Types…*, which lights up only when a scan found something to fix;
  *Export Report* is in ☰. ROM Renamer: *Scan Library for Renames*, *Rename Specific Files…*, *Stop*, *Rename Now…*, *Undo Renames…*.
- **One Settings window for all three apps** (`Ctrl+,`): Library, DATs (the former Manage DATs), Switch keys (set once
  instead of in two places), Performance (including unpacking CHDs in RAM or on the SSD, formerly a box in the top
  bar), Conversion (ROM Optimizer's compression, hunk size, .iso detection, CPU threads), chdman and General (theme,
  update checks).
- ROM Verifier no longer loads earlier results when it starts: the list stays empty until you press *Scan Library*,
  which brings remembered results back in seconds and checks only what's new or changed.
- The library folder is shown on the left of ROM Verifier and Renamer and changed in Settings; a folder that can't be
  found (a network share that isn't connected) is marked.
- ROM Optimizer's options panel only keeps what you choose per task (output, safety, jobs at once, PS4 updates).
- ROM Optimizer's *chdman (advanced)* tab is gone. Which chdman is used, its version and updating it (building it from
  MAME's source, or MAME's official chdman.exe on Windows) are in **Settings → chdman**. *Run a chdman command* is
  gone: Convert & Extract covers what it was used for.
- **A result banner after every task**, however quick, across the top of the list: green when all is well, amber when
  something needs a look (with *Show Problems*, *Rename Now…* or *Retry Failed*), grey when you pressed Stop. It stays
  until you close it or start the next task.
- **When a long task ends** (over a minute: scans, previews, package checks, renames, conversion queues, ROM Storage
  Advisor), a short sound plays and a summary window shows what happened, with *Show Problems* where there are some.
  Both can be turned off in Settings → General.
- A change in Settings reaches the other two apps when you switch to them, even when they're already open.
- Settings keeps a key file or library on a network share that isn't mounted right now, instead of emptying it.
- **Check Game Updates** fills a new **Update** column in words ("Up to date (update 4, 1 Feb 2024)", "Update 5
  available (10 May 2024) · you have 4") instead of raw versions after an arrow in the Notes; DLC rows stay empty. A
  *Newer update* chip and the banner's *Show Them* list the games with a newer update; reports include the column.
  It also checks **every other system for a newer revision** in your DATs (No-Intro and Redump name re-releases
  "(Rev 1)", "(Rev A)", "(v1.1)"): *Newer revision in the DAT: Rev 1 · you have the original*, or *Newest revision (Rev 1)*.
  Offline, no download; games with only one release stay empty.
  Switch packages with an update merged into the game (whose records still say version 0) are recognised from the
  version the game itself shows: *Update merged in (1.4.0) · newest is update 5 (29 Apr 2020)*.
- **Settings → Game updates**: when the downloaded list was fetched and how many games it has, how often a fresh one is
  downloaded (every check, once a day, once a week, or never by itself), *Download Now* and *Delete Downloaded List*.
- **Settings → BIOS files**: the folders Check BIOS Files looks in, when its BIOS list was downloaded, *Download Now*
  and *Delete Downloaded List*.
- **Settings → Tools**: 7-Zip, nodtool, nsz, nstool and xdelta3: which copy is used and its version; any of them can be
  pointed at your own copy.
- **Settings → Data and storage**: where settings, DATs, remembered scans, logs, rename history and downloaded lists are
  kept, how much space each takes, *Open* for each, *Clear Job Logs…*, and *Save / Load Settings to / from File* to
  move them to another computer.
- The Wii U DAT is no longer offered for download: Redump doesn't publish it, so the download always failed. If you have
  it, add it with *Add DAT File…*. When a DAT download gets a web page instead, the server's own reason is shown.

## 1.17.3
- A new install's library folder is `ROMs` in your home folder (until you pick yours). It used to be the whole home
  folder, which ROM Verifier searched at every start to show remembered results - that could take minutes.

## 1.17.2
Found by really updating a copy of 1.17.0. Updating (takes effect when updating *from* this version on):
- **Only one update check or update runs at a time.** The automatic check could come up on top of one you had started; two
  updates then got in each other's way. Closing the window stops an update and leaves nothing behind.
- **Settings a window saves while it closes** (e.g. ROM Optimizer's options) are taken to the new version too.
- **A copy without portable.txt stays that way**: the update brought the file back, so your settings seemed to be gone.
- The database of remembered scans is copied safely while it's in use.

Also fixed:
- **Linux build: file managers, browsers and terminals opened from it could crash**, because they were given the build's own
  libraries.
- **chdman's commands were missing when the folder's path contains a space** (Linux and Windows).
- Portable copies keep all paths inside their folder relative (Switch keys, output, patch and BIOS folders too). Ones saved
  by an earlier version are found again in the new folder.
- Linux menu entries work in folders with spaces and special characters.

## 1.17.1
A review of the whole suite. Serious:
- The **"Open ROM …" buttons** didn't work in the Linux build (they looked for .exe files). The self-test now starts all three
  programs of a build.
- **Settings and tags changed in one app were undone by another** that was open at the same time. Each window now saves only
  what it changed. Settings that can't be read are kept as config.damaged-1.json instead of being overwritten.
- **Duplicates** no longer takes a link for a copy, and refuses to trash anything that changed since it was scanned, or when
  the copy that should stay isn't there.
- **Converting and extracting with chdman** writes into a work folder; files only get their real names once every step,
  also verify, has succeeded. Overwriting keeps the old file until then, a stopped extraction leaves nothing half-written,
  and a CHD that fails its check isn't kept.
- **Closing ROM Optimizer while patching** crashed it. Patching can be stopped (new Stop button) and leaves nothing behind.
- **Windows**: .cue / .gdi files naming tracks with accents, and archives holding files with accents, weren't read correctly.

Also fixed:
- One job that fails in an unexpected way no longer stops the rest of the queue; output folders that don't exist yet are made.
- Fix CHD types says so when the original couldn't be moved to the trash.
- Playlists keep their encoding, line ends and byte order mark when discs are renamed, and Undo restores them exactly.
- Linked game folders are searched again (since 1.13 they were skipped); package searches don't enter extracted PS4 games.
- Sorting and renaming leave files in BIOS, arcade and other platforms' folders alone, BIOS files a DAT lists, and archives
  of several files in which only one is recognised.
- A patched .cue always names the patched track; IPS patches with a change at 0x454F46 ("EOF") are applied completely.
- "Move sources to the trash" never touches tracks outside the sheet's own folder.
- Archive members are taken literally whatever they're called, checked against the archive's checksums, and solid archives
  are unpacked once. Password-protected archives are reported instead of waiting.
- ROM Optimizer looks for a newer chdman when its tab is opened, not at every start, and only if update checks are on.
- A huge file called .cue isn't read into memory; trimming a file that shrinks ends with an error; tools leave no threads.

## 1.17.0
- **Wii U**: `.wua` archives and extracted games (code/content/meta, or title.tmd with its .app files) are identified from
  their own data - title, ID, Game / Update / DLC, version, region, product code - without keys or a DAT. Archives holding a
  game with its update and DLC are shown as such. Works like PS4 and Switch everywhere: ROM Verifier, problems (update
  without its game, older update, duplicate), ROM Renamer (a name that already says it is kept), sorting, duplicates, and
  the integrity check (an archive's own SHA-256).
- Extracted Wii U games are no longer just "Skipped".
- PS4, Switch and Wii U packages without an extension, or with another one, are read by their content ("not a console
  package" before).

## 1.16.0
- ROM Verifier → **Collection → Check package integrity** (also in the right-click menu): reads whole PS4 / Switch packages
  and compares them with the hashes and signatures inside them, without extracting. PS4: header, system data, file tables
  and every block of game data. Switch: every content file's SHA-256 (no keys needed; compressed ones with nsz) and
  whether any are missing; converted game-card dumps and content rewritten by a converter are told apart from damage with
  your prod.keys (through the hash trees inside), and files that differ are named. Official PS4 packages are compared with
  their header's digest. Results are remembered until a package changes; those that aren't intact are listed as *Bad dump*.
- **Collection → Duplicates**: games stored more than once - identical data (whatever it's stored in), the same game with
  other data, or other versions (region, revision, translation). Nothing is ticked by itself; ticked copies go to the trash
  and one copy always stays.
- **Collection → Missing discs**: multi-disc games with discs missing, from the DATs (or gaps in the numbers).
- **Collection → BIOS files**: compares your BIOS files with the hashes in the libretro database (downloaded on first use).
- **Manage DATs → Check for updates**: says which downloaded DATs are out of date and what changed, and replaces the ones
  you tick (it used to download everything again). A hint is shown when the last check was 30 days ago.
- ROM Renamer → Sort into system folders: **Remove folders that are empty (or will be)**, in the preview and undoable.
  Never inside extracted games, never a system's own folder, and only if really nothing is in it.

## 1.15.1
- ROM Optimizer, PS4: a game that gets its update merged in is listed as "Game v1.00; update v1.02 (next row) is merged
  in → CUSA…/" instead of "Game + update v1.02", which read as if the package itself held both.

## 1.15.0
- ROM Optimizer, PS4 (beta): **updates are merged into the game's folder**, like for Switch games. A game's newest update
  (picked with it, or lying next to it) is put on top file by file while extracting, shown as its own row, so there's
  one finished CUSA… folder. An update on its own goes into the already extracted game in the output folder: it's
  extracted and checked completely first, everything it replaces is kept in a folder next to the game, and the game is
  left as it was if anything goes wrong. Can be turned off (then: CUSA…-patch folders as before). Updates that can't be
  used (official, older) are listed with the reason.
- **Split packages** (…_0.pkg, …_1.pkg) are read as one, and shown as one item in ROM Verifier; ROM Renamer keeps their
  pieces' names.
- Official Sony packages are named as such instead of "or a fake one with another passcode".

## 1.14.0
- ROM Renamer: **Check file/folder**, like in ROM Verifier (also Ctrl+O, Ctrl+Shift+O and drag and drop): previews the
  ticked sections for picked files or folders only. Inside the library, sorting uses its system folders; elsewhere the
  folders are made right there. CHDs picked by hand are checked even if "Skip CHDs…" is on, and packages are still
  named with the rest of their game in mind.
- Picking one track of a disc (in ROM Verifier too) checks the whole disc, and picked folders inside a system folder
  know which system they are in.
- The cleanup rules no longer rename the tracks a .cue / .gdi lists (the sheet couldn't find them afterwards).

## 1.13.0
- **ROM Verifier identifies ROMs by their content**, not by the folder, name or extension:
  - A file its folder's DAT doesn't know is looked up in all your DATs. New status **Wrong folder** for good dumps that
    lie in another system's folder ("gb → snes" in the System column).
  - Recognises ROMs, disc images, archives and packages by their own signature (new `identify.py`, 25+ systems). What no
    DAT knows still gets its system and internal title; missing DATs for systems found that way are offered.
  - Folders are searched at any depth, files without or with a wrong extension are found, zips inside zips are opened,
    a zip called .sfc is read as a zip, and disc tracks without their .cue are checked as one disc.
  - Copier / iNES headers, .v64 / .n64 byte order and .smd dumps are recognised by content. Trimmed dumps and dumps with
    extra bytes are named as such instead of "Bad dump".
  - A matching *name* alone no longer makes a file a "Bad dump" of another system's game of that name.
  - Folder names people use are understood: "Super Nintendo", "GBA Games", "Nintendo - Game Boy" …
- **ROM Renamer: Sort into system folders** (off by default): moves loose and misplaced ROMs into their system's folder,
  with tracks, playlists and saves, and fixes extensions the system doesn't use. Preview, Apply and Undo as usual.
- **Fixed: a move could replace a file of the same name** in the target folder (Renamer, "One folder per game": the
  check for names that only differ in case ignored the folder). It's now refused in the preview and when applying.
- "(SGB Enhanced)" and similar in official names no longer count as a hack tag.
- The search for Switch keys looks two levels deep, once: without saved keys every start and scan walked the whole
  library, which froze the windows for minutes on a network share.
- All DATs are parsed only once, and folders are listed with fewer network requests.

## 1.12.1
- ROM Optimizer: changing the **output folder** (or any other option) after files were added was silently ignored:
  queued jobs kept the options from the moment they were added. *Start queue* now notices, shows both folders and
  asks whether to use the current options or keep them as added.
- Adding a file that is already queued for the same task updates its job to the current options (it was silently
  dropped, also when it was queued for a *different* task).
- "Into this folder:" without a folder chosen now asks for one instead of writing next to the source.
- The job queue's **Output** column shows the full path, not just the name (shortened in the middle when needed).
- **Retry failed** works for every task. It only retried chdman jobs: PS4, Switch, RVZ, NSZ, trim, CHD-type and
  playlist jobs were left alone. Jobs are looked at again with the current options (so a missing key or an
  "output exists, tick Overwrite" can be put right and retried), and their old log, timing and progress are cleared.
- One unreadable or cut-off file no longer keeps all the others from being added: it gets its own *Skipped* row with
  the reason.

## 1.12.0
- ROM Optimizer: **PS4 PKG → extracted game folder (BETA - use with care)**, with romtools' own reader for the
  encrypted PS4 package file system (`ps4pkg.py`): no other program to install and no key material. Both key schemes
  are supported. All game data is checked against the packer's signatures and all system files against the package's
  digests while reading, every written file is read back, and output that doesn't match is removed; the package is
  never changed. Official packages and licence-only DLC are skipped with the reason. A warning is shown when the task
  is used (until turned off) and in its options.
- `./install.sh` (running from source) also checks for the Python `cryptography` package.

## 1.11.4
- ROM Renamer's preview makes moves obvious: a new **Action** column says *Rename*, *Move into ‹folder›/* or
  *Rename + move into ‹folder›/* (with "(new folder)" when it doesn't exist yet), moves are shown in blue with a
  folder icon, a pure move shows "(same name)", the summary counts moves and new folders separately, and the Apply
  confirmation lists moves as "MOVE ‹file› → ‹folder›/".

## 1.11.3
- Every app has buttons to open the other two, in the same order and place (next to Theme / Updates) with the
  apps' own icons. ROM Verifier and ROM Renamer couldn't open ROM Optimizer before.

## 1.11.2
- ROM Verifier and ROM Renamer: the "CHD temp: RAM / SSD" switch now reads *Unpack CHDs in RAM (slower, spares the
  SSD)* / *Unpack CHDs on the SSD (faster)*, with a plain explanation of the trade-off in its tooltip.

## 1.11.1
- ROM Renamer: the DAT-extension option now reads *Change the extension to the one the DAT uses (e.g. .smc → .sfc)*,
  with a tooltip showing both outcomes and when it never applies.

## 1.11.0
- **ROM Renamer redesigned**: the three tabs are one panel with three sections - *Official names from DATs*,
  *Console packages (PS4 / Switch)* and *Cleanup rules* - each switched on by its title, with one combined preview.
  When two would rename the same file, the DAT name wins, then the package name, then the cleanup rules; the
  *Reason* column shows the section. Choices are remembered.
- The RAM / SSD choice left the Renamer's toolbar: it only matters when checking CHDs ROM Verifier hasn't checked
  yet, so it's now next to that option (and greyed out while those CHDs are skipped).
- A PS4 DLC without its game nearby is named from the game its own title mentions:
  "Sky Racer 2 [CUSA00002] (DLC - Red Wings)" instead of "Red Wings(SKY RACER 2) [CUSA00002] (DLC)".

## 1.10.1
- Fix: NSP → NSZ (and back) showed no progress, so long runs looked stuck. nsz prints no readable progress outside a
  terminal, so ROM Optimizer now shows how much has been written, then *Verifying* while nsz reads the result back.
- When nsz's own check finds that the NSZ wouldn't give back the identical file (common with non-standard dumps,
  e.g. NSPs whose content was decrypted), the job now says so plainly; nothing is made and the original is untouched.
- Fix: ROM Optimizer stopped responding during big Switch extractions. nstool prints a line per extracted file
  (tens of thousands for a large game) and the window rebuilt the whole log on every line. Log lines are now picked
  up on the twice-a-second refresh and appended, jobs keep their newest 20,000 lines, and the extraction progress
  counts the output only every 10 s.
- Fix: the progress bar of a RomFS / ExeFS extraction **with an update** reached 100% long before it was done: it
  estimated the size from the small update file (1 GB for Breath of the Wild) instead of the whole patched game
  (15 GB). It now uses the exact size recorded in the game data, counts the copy and the extraction by bytes, and
  shows "x of y GB". Tool runs (nstool, nsz, nodtool) also no longer reset a job's bar to 0% between its steps.
- ROM Optimizer's task list starts each task with the systems it's for (`[GC/Wii]`, `[NSW]`, `[NDS/3DS]`,
  `[PS1/PS2/PSP/DC/SAT/SCD/PCE…]`), with the full system names in the tooltip.
- The Switch RomFS / ExeFS task is now called *NSP / XCI → RomFS + ExeFS folders (auto-applies the newest update
  NSP / XCI)*, and the update it applies gets **its own row** in the job list ("↳ apply update v…") right under the
  game, showing queued / running / applied (or why not). It's still applied in the same pass, which nstool needs.
- ROM Optimizer tabs renamed to say what they do: **Convert & Extract** (was Tasks), **ROM Storage Advisor** (was
  Save space), **Patches & Translations** (was Patch).
- ROM Optimizer's window title is just "ROM Optimizer" (the chdman version stays on the chdman tab).
- Convert & Extract: the log under the job list is now a **Job log** for any tool, with a summary of the selected job
  (status, source → output, time taken, result or error), errors in red, warnings in orange, commands dimmed, and
  **Copy**, **Save…** and **Logs folder** buttons. The full live output is kept.
- NSP → NSZ skips NSPs that bundle several titles with their own tickets (e.g. a game plus its update) with a clear
  reason, and ROM Storage Advisor no longer suggests them: nsz 5.0.0 crashes on those (a known nsz bug, fixed
  upstream on 2026-10-25 but not in a release yet). The originals were never affected.
- Switch package names are also read from NSZ / XCZ files (nsz leaves the small control data uncompressed).

## 1.10.0
- **Signed releases**: each release's SHA256SUMS is signed with the project's Ed25519 key (kept off GitHub); the
  updater only installs a release whose signature matches the key built into the apps, so a compromised GitHub
  account alone can't push an update.
- ROM Verifier: **extracted Switch games** (folders with `exefs/main.npdm`, e.g. made by the RomFS + ExeFS task) are
  identified from the NPDM's Title ID (name from a `control.nacp` if present, else the folder) instead of
  *Skipped*. Package folders are walked without descending into extracted games' RomFS.
- ROM Optimizer: adding files plans the jobs in the background, so the window no longer freezes while it reads a
  big Switch folder over the network.
- Fix: renames that depend on each other (A→B while B→C, or two names swapped) passed the check but then failed
  half-way when applied; they now go through temporary names, for both Apply and Undo.
- **Test suite**: `make test` runs pytest over renaming/undo, patching, console packages, trim/untrim, scanning
  and signed updates, always with throwaway settings folders.

## 1.9.0
- **PS4, Switch and Switch 2 are systems** now (folders `ps4`, `switch`, `switch-2`, …) instead of "Other folders &
  loose files". They need no DAT: Manage DATs shows *No DAT needed* and a **Read package data** toggle per folder
  (on by default; off lists the packages without reading them).
- ROM Verifier's system list shows the short system name ("Game Boy Color") instead of the DAT file name, which
  was cut off to "Nintendo - Gam…" for Game Boy, Game Boy Color and Game Boy Advance alike.

## 1.8.2
- Fix: **untrim** read the whole ROM into memory plus a full-size block of padding (4-8 GB for a large 3DS game);
  trim's reversibility check built the padding in memory too. Both are streamed in 8 MB blocks now.
- Safer in-place replacement (trim / untrim in place, Fix CHD types): the original steps aside as
  "Name (original).ext", the new file is put in place, and only then is the original trashed. Before, the original
  was trashed first, so a failed final rename (e.g. a network share hiccup) could leave the game only in the trash.
  In the trash it now has a readable name.

## 1.8.1
- Fix: the packaged builds were missing the `cryptography` library, so Switch packages couldn't be read there
  (running from source was fine). It's now pinned and the self-test decrypts with it.
- **AI disclaimer** in the README and the About box: this software was written by Claude (Anthropic's AI model),
  directed and tested by its maintainer.
- **Credits**: `CREDITS.md` lists every bundled tool, library and database used, with links and licenses; it ships
  in the builds and opens from *Updates ▸ Credits* in every app.

## 1.8.0
- **Updates**: an *Updates* button in all three apps (*Check for updates now*, *Check for updates when an app starts*
  (on by default, at most twice a day), *About*). Packaged builds download the new release, check it against the
  release's SHA256SUMS and unpack it next to the current folder, bringing a portable build's settings and DATs
  along (the old version stays). A git checkout updates with `git pull --ff-only`. *Skip this version* is
  remembered.
- Builds also write `dist/SHA256SUMS` and `dist/RELEASE_NOTES.md` for publishing a release.

## 1.7.0
- **Title keys**: a `title.keys` setting (ROM Verifier → Settings, ROM Optimizer → Options), shared by all apps. Used
  to read Switch packages without a ticket and passed to nstool for RomFS / ExeFS extraction.
- ROM Optimizer asks you to **locate prod.keys / title.keys** when a Switch task needs one that isn't set (and
  saves it for all apps); games that still lack a title key are skipped with the reason.
- ROM Verifier offers to **download missing DATs** when a Quick or Full scan includes systems without one.

## 1.6.1
- Fix: Switch RomFS / ExeFS extraction asked nstool for partition "/0" instead of "/0/" and failed with "Failed to
  extract virtual path". The output folder is created first, and if a part still comes out empty the log now
  includes nstool's listing of the NCA.
- ROM Optimizer: a failed job's full log is saved in `~/.local/share/romtools/logs/` (portable: `data/logs/`).

## 1.6.0
- ROM Optimizer: **Switch NSP / XCI → RomFS + ExeFS folders** task (bundled nstool 1.9.2, MIT). One job per game
  with the newest update applied (from the same package or one next to it) and one per DLC. Needs your
  prod.keys; NSZ/XCZ must be decompressed first.

## 1.5.0
- ROM Verifier: **PS4 PKG and Switch NSP/NSZ/XCI/XCZ are identified** from their own data (title, Title ID,
  type, version, region, firmware, bundle contents) with new statuses *Identified* and *Check*. *Check* flags an
  update/DLC without its base game, DLC for another region's version, duplicates and older updates.
- ROM Verifier: **Check game updates** (Switch, via the public titledb) and *Look up updates online* for PS4.
- ROM Verifier → Settings: **Switch keys** (shared by all three apps).
- ROM Renamer: new **Console packages** tab (names from package data, optional one folder per game; undoable,
  including the moves).

## 1.4.1
- Fix: running from the source folder (the `./install.sh` menu launchers), RVZ/CISO files showed *Error*
  ("nodtool not found") because nodtool, nsz and xdelta3 only came with the packaged builds. `./install.sh` now
  fetches the same pinned, checksum-verified binaries into `./tools` (`make tools` does only that), and the
  error says how to fix it.

## 1.4.0
- ROM Optimizer → Save space: **Run ticked now** converts the ticked files right there, without going to Tasks.
  A new *Status* column shows each file's progress (Queued, ▶ 45% · Compressing, ✔ Done, ✖ Failed with the
  reason), finished files are un-ticked so they aren't redone, and *Stop* stops the run. A *Move the originals to
  the trash once verified* box on the tab frees the space. *Add ticked to Tasks* is still there for checking
  options first. Files added while a run is going start as soon as it ends.

## 1.3.0
- ROM Converter is now **ROM Optimizer** (`rom-optimizer`, `ROM Optimizer.exe`); `rom-converter` still starts it and
  its settings carry over.
- Clearer tabs: **Tasks** (was Batch), **Save space** (was Space saver), **Patch**, and **chdman (advanced)**, which
  holds *Run a chdman command* and *chdman version & updates*. Every tab has a tooltip saying what it's for.

## 1.2.0
- ROM Verifier: compressed GameCube / Wii images (RVZ, CISO, GCZ, WIA, WBFS) are checked by the disc inside
  them (via the bundled nodtool, in memory) instead of showing as Bad dump.
- ROM Converter → Space saver: every file is listed in its own row under its suggestion, with its own size
  estimate and tick box; queue just the files you want.

## 1.1.0
- ROM Converter: auto-match patches, RVZ, NSZ, playlists, NDS/3DS trim, Fix CHD types, Space saver.
- Patch tab (IPS/EBP, BPS, UPS, PPF, xdelta).
