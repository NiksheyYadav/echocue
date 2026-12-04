#!/usr/bin/env bash
# Installs EchoCue for the current user: copies it to ~/.local/share/EchoCue and adds a menu entry.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/EchoCue"
mkdir -p "$DEST" "$HOME/.local/share/applications" "$HOME/.local/bin"
rm -rf "$DEST"/*
cp -r "$HERE"/. "$DEST"/
ln -sf "$DEST/EchoCue" "$HOME/.local/bin/echocue"
cat > "$HOME/.local/share/applications/echocue.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=EchoCue
Comment=Live answers for practice calls and meetings
Exec=$DEST/EchoCue
Icon=$DEST/echocue.png
Terminal=false
Categories=Utility;AudioVideo;
EOF
echo "Installed. Start EchoCue from your app menu, or run: echocue"
echo "Needs PulseAudio or PipeWire (pipewire-pulse) for audio. On Debian/Ubuntu also: sudo apt install libxcb-cursor0 libpulse0"
