#!/usr/bin/env bash
# Build the optional GDUTgrabber AppImage from the already-built PyInstaller
# one-folder bundle in dist/GDUTgrabber (run scripts/build.py first).
#
# Usage: scripts/build_appimage.sh <version>
#
# The AppImage is a convenience wrapper: appimagetool is downloaded from the
# official AppImage GitHub releases (no FUSE needed thanks to
# --appimage-extract-and-run). CI runs this step as "best effort"; the .deb and
# the .tar.gz are the guaranteed Linux artifacts.
set -euo pipefail

VERSION="${1:?usage: build_appimage.sh <version>}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BUNDLE="dist/GDUTgrabber"
[ -d "$BUNDLE" ] || { echo "missing $BUNDLE - run scripts/build.py first" >&2; exit 1; }
[ -x "$BUNDLE/GDUTgrabber" ] || { echo "missing executable $BUNDLE/GDUTgrabber" >&2; exit 1; }

APPDIR="$ROOT/build/appimage/GDUTgrabber.AppDir"
rm -rf "$(dirname "$APPDIR")"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor"

# Bundle (GDUTgrabber + _internal/) goes to usr/bin.
cp -a "$BUNDLE/." "$APPDIR/usr/bin/"

install -m 0755 packaging/linux/AppRun "$APPDIR/AppRun"
install -m 0644 packaging/linux/gdutgrabber.desktop "$APPDIR/gdutgrabber.desktop"
install -m 0644 packaging/linux/gdutgrabber.desktop "$APPDIR/usr/share/applications/gdutgrabber.desktop"
cp -a packaging/icons/hicolor/. "$APPDIR/usr/share/icons/hicolor/"
install -m 0644 packaging/icons/hicolor/256x256/apps/gdutgrabber.png "$APPDIR/gdutgrabber.png"
install -m 0644 LICENSE "$APPDIR/LICENSE"

TOOL_DIR="$ROOT/build/tools"
TOOL="$TOOL_DIR/appimagetool-x86_64.AppImage"
mkdir -p "$TOOL_DIR"
if [ ! -x "$TOOL" ]; then
  echo ">> downloading appimagetool (official AppImage release)"
  curl -fsSL --retry 3 --retry-delay 2 \
    -o "$TOOL" \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
  chmod +x "$TOOL"
fi

OUTPUT="$ROOT/dist/GDUTgrabber-${VERSION}-linux-x64.AppImage"
echo ">> building $OUTPUT"
# ARCH is required by appimagetool; --appimage-extract-and-run lets the tool run
# on CI runners/containers without FUSE. --no-appstream skips AppStream checks.
ARCH=x86_64 "$TOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUTPUT"

[ -s "$OUTPUT" ] || { echo "appimagetool did not produce $OUTPUT" >&2; exit 1; }
echo ">> AppImage built: $OUTPUT ($(du -h "$OUTPUT" | cut -f1))"
