#!/bin/bash
# Combines the component packages into one installer for Apple Silicon and Intel Macs:
#   packaging/macos/make_product.sh <version> <folder with qstem-app-arm64.pkg and/or qstem-app-x86_64.pkg>
# -> dist/QSTEM-macOS.pkg  (the installer picks the package of the Mac's architecture)
set -euo pipefail
VERSION="$1"; PKGS="$(cd "$2" && pwd)"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$ROOT/dist/macos_product"; rm -rf "$WORK"; mkdir -p "$WORK/res"
cp "$PKGS"/qstem-app-*.pkg "$WORK/"
pkgbuild --nopayload --scripts "$ROOT/packaging/macos/desktop_scripts" --identifier de.hu-berlin.physik.qstem.desktop \
  --version "$VERSION" "$WORK/qstem-desktop.pkg"
cp "$ROOT/packaging/macos/resources/"* "$WORK/res/"
cp "$ROOT/License.txt" "$WORK/res/License.txt"
HAS_ARM=false; HAS_X86=false
[ -f "$WORK/qstem-app-arm64.pkg" ] && HAS_ARM=true
[ -f "$WORK/qstem-app-x86_64.pkg" ] && HAS_X86=true
python3 "$ROOT/packaging/macos/distribution.py" "$VERSION" "$HAS_ARM" "$HAS_X86" > "$WORK/distribution.xml"
mkdir -p "$ROOT/dist"
productbuild --distribution "$WORK/distribution.xml" --resources "$WORK/res" --package-path "$WORK" \
  "$ROOT/dist/QSTEM-macOS.pkg"
ls -la "$ROOT/dist/QSTEM-macOS.pkg"
