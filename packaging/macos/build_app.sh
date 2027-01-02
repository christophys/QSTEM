#!/bin/bash
# Builds QSTEM.app for the architecture of this Mac and its component package:
#   packaging/macos/build_app.sh <version> <stem3 executable> <min macOS>
# -> dist/macos/QSTEM.app, dist/macos/qstem-app-<arch>.pkg
set -euo pipefail
VERSION="$1"; STEM3="$2"; MINOS="$3"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ARCH="$(uname -m)"
OUT="$ROOT/dist/macos"
APP="$OUT/stage/Applications/QSTEM.app"
rm -rf "$OUT/stage" && mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/bin" "$APP/Contents/Resources/libs"
C="$APP/Contents"; R="$C/Resources"

sed -e "s/@VERSION@/$VERSION/g" -e "s/@MINOS@/$MINOS/g" "$ROOT/packaging/macos/Info.plist.in" > "$C/Info.plist"
cp "$ROOT/packaging/macos/QSTEM.sh" "$C/MacOS/QSTEM"; chmod +x "$C/MacOS/QSTEM"

# icon
ICONSET="$OUT/qstem.iconset"; rm -rf "$ICONSET"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ROOT/packaging/icons/qstem.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((2*s)) $((2*s)) "$ROOT/packaging/icons/qstem.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$R/qstem.icns"
cp "$ROOT/packaging/icons/qstem.png" "$R/qstem.png"

# stem3 with its libraries (HDF5, libomp) inside the app
cp "$STEM3" "$R/bin/stem3"
"${PYTHON:-python3}" "$ROOT/packaging/macos/bundle_dylibs.py" "$R/bin/stem3" "$R/libs"

# Python with QSTEM
"${PYTHON:-python3}" "$ROOT/packaging/bundle_python.py" "$R"
PY="$(ls "$R"/python/bin/python3.* | grep -E 'python3\.[0-9]+$' | head -1)"
cp "$PY" "$C/MacOS/qstem-python"
# the copy must find libpython (if it is linked dynamically) from Contents/MacOS
for dep in $(otool -L "$C/MacOS/qstem-python" | awk 'NR>1 {print $1}' | grep '@executable_path/../lib/' || true); do
  install_name_tool -change "$dep" "@executable_path/../Resources/python/lib/${dep##*/}" "$C/MacOS/qstem-python"
done
cp "$ROOT/packaging/icons/qstem.png" "$R/qstem.png"
mkdir -p "$R/docs" "$R/examples"
cp "$ROOT/docs/QSTEM_User_Manual.pdf" "$R/docs/"
cp -R "$ROOT/examples/." "$R/examples/"

# ad-hoc signature (Apple Silicon needs signed code; a Developer ID signature replaces it, see README)
find "$R" -type f \( -name "*.so" -o -name "*.dylib" \) -exec codesign --force -s - {} \; 2>/dev/null
codesign --force -s - "$R/bin/stem3" "$C/MacOS/qstem-python" "$R/python/bin/python3" 2>/dev/null || true
codesign --force --deep -s - "$APP"

# smoke tests
"$R/bin/stem3" --help | head -3
PYTHONHOME="$R/python" "$C/MacOS/qstem-python" -c "import qstem.launcher, tkinter; print('launcher OK')"

# component package (not relocatable: always /Applications/QSTEM.app)
pkgbuild --analyze --root "$OUT/stage" "$OUT/component.plist"
plutil -replace 0.BundleIsRelocatable -bool NO "$OUT/component.plist"
pkgbuild --root "$OUT/stage" --component-plist "$OUT/component.plist" --install-location / \
  --scripts "$ROOT/packaging/macos/scripts" --identifier "de.hu-berlin.physik.qstem.$ARCH" --version "$VERSION" \
  "$OUT/qstem-app-$ARCH.pkg"
ls -la "$OUT"
