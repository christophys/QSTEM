#!/usr/bin/env python3
"""Puts a relocatable Python (python-build-standalone, installed with uv) with QSTEM and its packages into
<target>/python.  Used by .github/workflows/installer.yml for the Windows and macOS installers.

    python packaging/bundle_python.py <target folder> [--python 3.12] [--extras hpc,images]
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys

EMINGEST = "emingest @ git+https://github.com/christophys/EMingest.git"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--python", default="3.12")
    ap.add_argument("--extras", default="")
    a = ap.parse_args()
    target = os.path.abspath(a.target)
    dest = os.path.join(target, "python")
    tmp = os.path.join(target, "_uv_python")
    shutil.rmtree(dest, ignore_errors=True)
    shutil.rmtree(tmp, ignore_errors=True)
    run(["uv", "python", "install", a.python, "--install-dir", tmp])
    # the folder with the full version (cpython-3.12.16-...); cpython-3.12-... is a link (or junction) to it
    found = [d for d in glob.glob(os.path.join(tmp, "cpython-*"))
             if os.path.isdir(d) and re.match(r"cpython-\d+\.\d+\.\d+", os.path.basename(d))]
    if len(found) != 1:
        sys.exit(f"expected one Python in {tmp}: {found}")
    shutil.move(found[0], dest)
    shutil.rmtree(tmp, ignore_errors=True)
    win = sys.platform.startswith("win")
    py = os.path.join(dest, "python.exe") if win else os.path.join(dest, "bin", "python3")
    for marker in glob.glob(os.path.join(dest, "**", "EXTERNALLY-MANAGED"), recursive=True):
        os.remove(marker)                       # pip may install into this private Python
    run([py, "-m", "ensurepip", "--upgrade"])
    run([py, "-m", "pip", "install", "--no-cache-dir", "--upgrade", "pip"])
    spec = ROOT + (f"[{a.extras}]" if a.extras else "")
    run([py, "-m", "pip", "install", "--no-cache-dir", spec])
    # HPC block: only emingest.hpc / hpc_ssh / browserstore / galaxy are used, which need ipywidgets and paramiko;
    # the data-conversion dependencies of EMingest (pynxtools, rosettasciio, ...) are not installed
    run([py, "-m", "pip", "install", "--no-cache-dir", "--no-deps", EMINGEST])
    run([py, "-m", "pip", "install", "--no-cache-dir", "paramiko>=3", "pillow"])
    # not bundled: ncempy (dm3/dm4 background images in the model builder; it needs matplotlib and hdf5plugin,
    # 250 MB) and pymatgen; "python -m pip install ncempy" in the installation's python folder adds it
    # smaller: no pip caches, no test suites of the packages, no Tcl/Tk demos
    site = os.path.join(dest, "Lib" if win else os.path.join("lib", f"python{a.python}"), "site-packages")
    for pat in ("*/tests", "*/*/tests", "*/testing/tests"):
        for d in glob.glob(os.path.join(site, pat)):
            if os.path.basename(os.path.dirname(d)) not in ("numpy",):   # numpy.testing needs its own
                shutil.rmtree(d, ignore_errors=True)
    for d in glob.glob(os.path.join(dest, "**", "tk8.6", "demos"), recursive=True):
        shutil.rmtree(d, ignore_errors=True)
    # byte-compile: the program folder is read-only for the user
    run([py, "-m", "compileall", "-q", "-j", "0", os.path.join(dest, "Lib" if win else "lib")])
    run([py, "-c", "import qstem, qstem.launcher, qstem.gui.main, solara, h5py, tkinter, emingest.hpc, paramiko; "
                   "print('QSTEM', qstem.__version__, 'bundled OK')"])


if __name__ == "__main__":
    main()
