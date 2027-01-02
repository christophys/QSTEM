#!/bin/bash
# QSTEM.app/Contents/MacOS/QSTEM: starts the QSTEM launcher with the bundled Python.  The Python executable is a
# copy inside Contents/MacOS, so that macOS shows the QSTEM icon and name in the Dock.
HERE="$(cd "$(dirname "$0")" && pwd)"
RES="$HERE/../Resources"
export PYTHONHOME="$RES/python"
export PYTHONNOUSERSITE=1
exec "$HERE/qstem-python" -m qstem.launcher "$@"
