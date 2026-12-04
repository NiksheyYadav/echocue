#!/usr/bin/env bash
# Builds EchoCue for macOS or Linux (run it ON that OS; PyInstaller cannot cross-compile).
#   macOS -> dist/EchoCue-macOS-<arch>.zip   (contains EchoCue.app)
#   Linux -> dist/EchoCue-Linux-<arch>.tar.gz (contains EchoCue/, install.sh)
# Usage: ./build.sh            (needs: python3 -m pip install -r requirements.txt pyinstaller)
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
OS="$(uname -s)"
ARCH="$(uname -m)"; [ "$ARCH" = "aarch64" ] && ARCH="arm64"; [ "$ARCH" = "x86_64" ] && ARCH="x64"

COMMON=(--noconfirm --clean --name EchoCue --add-data "assets:assets"
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime --collect-all av
  --collect-submodules pynput
  --exclude-module gradio --exclude-module matplotlib --exclude-module tkinter)

if [ "$OS" = "Darwin" ]; then
  "$PY" -m PyInstaller "${COMMON[@]}" --windowed --icon assets/icon.icns \
    --osx-bundle-identifier io.github.niksheyyadav.echocue \
    --collect-all sounddevice --collect-all _sounddevice_data echocue.py
  PLIST="dist/EchoCue.app/Contents/Info.plist"
  # macOS kills an app that opens an input device without a usage string, so add it, then re-sign (ad-hoc)
  /usr/libexec/PlistBuddy -c "Add :NSMicrophoneUsageDescription string 'EchoCue listens to a virtual loopback device (such as BlackHole) to hear the call audio you play. It never records your microphone.'" "$PLIST" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string '${ECHOCUE_VERSION:-1.3.0}'" "$PLIST" 2>/dev/null || true
  codesign --force --deep --sign - dist/EchoCue.app
  OUT="dist/EchoCue-macOS-${ARCH}.zip"
  rm -f "$OUT"
  ditto -c -k --keepParent dist/EchoCue.app "$OUT"   # plain `zip` breaks the symlinks inside Qt's frameworks
  echo "$OUT ($(du -h "$OUT" | cut -f1))"
else
  "$PY" -m PyInstaller "${COMMON[@]}" --collect-all soundcard --hidden-import _cffi_backend echocue.py
  cp packaging/install-linux.sh dist/EchoCue/install.sh
  cp assets/icon-512.png dist/EchoCue/echocue.png
  chmod +x dist/EchoCue/install.sh dist/EchoCue/EchoCue
  OUT="dist/EchoCue-Linux-${ARCH}.tar.gz"
  rm -f "$OUT"
  tar -C dist -czf "$OUT" EchoCue
  echo "$OUT ($(du -h "$OUT" | cut -f1))"
fi
