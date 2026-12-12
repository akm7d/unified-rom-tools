#!/usr/bin/env bash
# Optional: adds the portable ROM Verifier / Renamer / Workshop to your app menu and ~/.local/bin.
# The programs also run straight from this folder without it. Re-run after moving the folder.
# chdman and 7-Zip are bundled in tools/, nothing else needs installing.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"; ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN" "$APPS" "$ICONS"
# the Exec= value of a menu entry: quoted, so any folder name works
exec_value() {
  local s="$1"
  s="${s//\\/\\\\\\\\}"; s="${s//\"/\\\\\"}"; s="${s//\`/\\\\\`}"; s="${s//\$/\\\\\$}"; s="${s//%/%%}"
  printf '"%s"' "$s"
}
declare -A NAME=([verifier]="ROM Verifier" [renamer]="ROM Renamer" [workshop]="ROM Workshop")
declare -A DESC=([verifier]="Verify ROMs and CHDs against No-Intro and Redump DATs"
                 [renamer]="Rename ROMs to their No-Intro / Redump names, with preview and undo"
                 [workshop]="Convert, compress, trim, patch and fix ROMs and disc images; find space savings")
for app in verifier renamer workshop; do
  ln -sf "$HERE/rom-$app" "$BIN/rom-$app"
  cp "$HERE/icons/rom-$app.svg" "$ICONS/rom-$app.svg"
  cat > "$APPS/rom-$app.desktop" <<D
[Desktop Entry]
Type=Application
Name=${NAME[$app]}
Comment=${DESC[$app]}
Exec=$(exec_value "$HERE/rom-$app")
Icon=rom-$app
Terminal=false
Categories=Game;Utility;Emulator;
StartupWMClass=rom-$app
D
done
# renamed (ROM Converter until 1.3.0, ROM Optimizer until 1.19.0): keep the old commands working, drop the old menu entries
for old in converter optimizer; do
  ln -sf "$HERE/rom-workshop" "$BIN/rom-$old"
  rm -f "$APPS/rom-$old.desktop" "$ICONS/rom-$old.svg"
done
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "Installed ROM Verifier, ROM Renamer and ROM Workshop (menu: Games / Utilities)."
