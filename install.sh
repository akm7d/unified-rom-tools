#!/usr/bin/env bash
# Installs launchers and menu entries for ROM Verifier and ROM Renamer (per-user, no root).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"; ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN" "$APPS" "$ICONS"

missing=()
python3 -c 'import PySide6' 2>/dev/null || missing+=(pyside6)
python3 -c 'import cryptography' 2>/dev/null || missing+=(python-cryptography)
command -v chdman >/dev/null || missing+=(mame-tools)
command -v 7z >/dev/null || missing+=(7zip)
if ((${#missing[@]})); then
  echo "Missing packages: ${missing[*]}"
  echo "Install with:  sudo pacman -S ${missing[*]}"
fi

# nodtool (RVZ/CISO checks and conversion), nsz (NSZ), xdelta3 (patches) and innoextract (GOG installers): the same
# pinned, checksum-verified binaries the packaged builds bundle, fetched into ./tools
if [ "$(uname -s)" = Linux ]; then
  python3 "$HERE/packaging/build.py" tools || echo "Could not fetch nodtool/nsz/xdelta3/innoextract (offline?) - re-run later"
fi

for app in verifier renamer converter; do
  name="rom-$app"; [ "$app" = converter ] && name=rom-workshop
  cat > "$BIN/$name" <<SH
#!/bin/sh
export PYTHONPATH="$HERE\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m romtools.gui.$app "\$@"
SH
  chmod +x "$BIN/$name"
  cp "$HERE/icons/$name.svg" "$ICONS/$name.svg"
done

# the Exec= value of a menu entry: quoted, so any folder name works
exec_value() {
  local s="$1"
  s="${s//\\/\\\\\\\\}"; s="${s//\"/\\\\\"}"; s="${s//\`/\\\\\`}"; s="${s//\$/\\\\\$}"; s="${s//%/%%}"
  printf '"%s"' "$s"
}
cat > "$APPS/rom-verifier.desktop" <<D
[Desktop Entry]
Type=Application
Name=ROM Verifier
GenericName=ROM hash checker
Comment=Verify ROMs and CHDs against No-Intro and Redump DATs
Exec=$(exec_value "$BIN/rom-verifier")
Icon=rom-verifier
Terminal=false
Categories=Game;Utility;Emulator;
Keywords=rom;chd;redump;nointro;dat;hash;verify;
StartupWMClass=rom-verifier
D
cat > "$APPS/rom-renamer.desktop" <<D
[Desktop Entry]
Type=Application
Name=ROM Renamer
GenericName=ROM renaming tool
Comment=Rename ROMs to their No-Intro / Redump names, with preview and undo
Exec=$(exec_value "$BIN/rom-renamer")
Icon=rom-renamer
Terminal=false
Categories=Game;Utility;Emulator;
Keywords=rom;rename;redump;nointro;dat;m3u;
StartupWMClass=rom-renamer
D
cat > "$APPS/rom-workshop.desktop" <<D
[Desktop Entry]
Type=Application
Name=ROM Workshop
GenericName=ROM converter, compressor and patcher
Comment=Convert, compress, trim, patch and fix ROMs and disc images; find space savings
Exec=$(exec_value "$BIN/rom-workshop")
Icon=rom-workshop
Terminal=false
Categories=Game;Utility;Emulator;
Keywords=rom;chd;chdman;convert;compress;patch;rvz;nsz;trim;iso;cue;gdi;
StartupWMClass=rom-workshop
D
# renamed (ROM Converter until 1.3.0, ROM Optimizer until 1.19.0): keep the old commands working, drop the old menu entries
for old in converter optimizer; do
  ln -sf "$BIN/rom-workshop" "$BIN/rom-$old"
  rm -f "$APPS/rom-$old.desktop" "$ICONS/rom-$old.svg"
done
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Installed: rom-verifier, rom-renamer, rom-workshop (rom-optimizer and rom-converter still work) (menu: Games / Utilities)"
