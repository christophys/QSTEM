# Installers

`.github/workflows/installer.yml` builds

* **QSTEM-Setup-Windows.exe**: Inno Setup 6 (`windows/qstem.iss`). Installs QSTEM into *Program Files* (or, when
  chosen at the start, only for the current user), start menu entries (QSTEM, working folder, user manual,
  stem3 command prompt, uninstall), an optional desktop icon, stem3 on the `PATH`, `.qsc` files open with QSTEM.
  A page asks for the working folder (default `Documents\QSTEM`); the examples (`examples/`) and the examples of
  an earlier QSTEM 2 installation are copied into it without replacing existing files.  Uninstalling keeps the
  working folder.
* **QSTEM-macOS.pkg**: macOS installer (`macos/`), one file for Apple Silicon (macOS 14+) and Intel Macs
  (macOS 15+).  QSTEM.app in *Applications*, `/usr/local/bin/stem3`, the working folder `~/Documents/QSTEM` with
  the examples, optionally (*Customize*) an icon on the desktop.

Both contain stem3 (HDF5, OpenCL, OpenMP), a private Python (python-build-standalone) with QSTEM, the user
manual and the icon (`icons/`, drawn by `icons/make_icon.py`).  The desktop icon starts `qstem.launcher`: the
QSTEM web app in the browser, and a small window with the address and *Quit*.

The workflow runs for tags `v*` (and then makes a GitHub release: the links
`https://github.com/christophys/QSTEM/releases/latest/download/QSTEM-Setup-Windows.exe` and
`.../QSTEM-macOS.pkg` always give the newest version) and when files in `packaging/` change (artifacts only).

## Code signing

The installers are not signed: Windows SmartScreen shows "Windows protected your PC" (*More info* → *Run
anyway*), and macOS says that the package is from an unidentified developer (*System Settings* → *Privacy &
Security* → *Open Anyway*).  With a code signing certificate (Windows) or an Apple Developer ID (macOS:
*Developer ID Application* for the app, *Developer ID Installer* for the package, then `xcrun notarytool submit`
and `xcrun stapler staple`) these warnings disappear; the signing steps belong after `build_app.sh` /
`make_product.sh` and the Inno Setup step (`SignTool=` in `qstem.iss`).
