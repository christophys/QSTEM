#!/usr/bin/env python3
"""Regression test for stem3.

Runs small STEM, TEM and CBED simulations of SrTiO3 and compares them with the results of the C version
2.22 of stem3 (stem3_src_2013_04_21, computed on one CPU thread; tests/stem3/reference_v2.22.npz, made with
make_reference.py).  Also checks that
  * several CPU threads give the same result as one thread,
  * a CIF file gives the same result as the equivalent CFG file,
  * NeXus output has a default plot with the same data as the .img output,
  * the GPU (OpenCL) gives the same result as the CPU, if a device is found.

Intentional differences to version 2.22, not covered by the references (see CHANGES in the README):
thickness in the headers (2.22: one slice too small), pixel size of diffraction patterns, the final
thickness when it is not a multiple of 'slices between outputs', waveIntensity.img (2.22: image.img),
tilt back of wave.img, the 2D potential (2.22: NaN), and no detector shadow in the STEM diffraction patterns.

usage: run_regression.py --stem3 path/to/stem3 [--work folder] [--opencl-cpu]
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
SEED = "12345"      # QSTEM_SEED: reproducible thermal displacements

# name: (mode, settings that replace lines of template.qsc, files compared with version 2.22)
CASES = {
    "stem": ("STEM", {}, ["detector1_0.img", "detector1_1.img", "detector2_1.img", "detector3_1.img",
                          "detector4_0.img", "detector4_1.img", "diffAvg_2_3.img", "diffAvg_5_0.img"]),
    "tem": ("TEM", {}, ["wave_0.img", "wave_1.img", "diffAvg_1.img"]),
    "cbed": ("CBED", {}, ["diff_0.img", "diff_1.img", "diffAvg_1.img"]),
    "stem_tilt": ("STEM", {"Crystal tilt X": "0.02", "Crystal tilt Y": "-0.01"}, ["detector1_1.img", "detector3_1.img"]),
    "cbed_aberr": ("CBED", {"astigmatism": "5.0", "astigmatism angle": "30", "C5": "1.0", "a_33": "50",
                            "phi_33": "30", "smooth": "no"}, ["diff_1.img"]),
    "stem_subslab": ("STEM", {"NCELLZ": "4/2", "slices": "4"}, ["detector1_1.img", "detector4_1.img"]),
    "stem_tds": ("STEM", {"tds": "yes", "Runs for averaging": "2"}, ["detector1_1.img", "detector3_0.img"]),
    "tem_tds": ("TEM", {"tds": "yes", "Runs for averaging": "2"}, ["wave_1_1.img", "diffAvg_2.img"]),
    "cbed_tds": ("CBED", {"tds": "yes", "Runs for averaging": "3"}, ["diff_1.img", "diffAvg_3.img"]),
}


def read_img(fn):
    with open(fn, "rb") as f:
        hs, ps, cs, nx, ny, cf, ds, ver, t, dx, dy = struct.unpack("iiiiiiiiddd", f.read(56))
        f.seek(hs + 8 * max(ps, 0) + max(cs, 0))
        dt = {(0, 4): np.float32, (0, 8): np.float64, (1, 8): np.complex64, (1, 16): np.complex128}[(cf, ds)]
        return np.fromfile(f, dt, nx * ny).reshape(nx, ny)


def write_img(fn, a, dx, dy, comment="wave function"):
    """complex64 .img file (QSTEM format, header version 1)."""
    a = np.asarray(a, np.complex64)
    c = comment.encode()
    with open(fn, "wb") as f:
        f.write(struct.pack("iiiiiiiiddd", 56, 0, len(c), a.shape[0], a.shape[1], 1, 8, 1, 0.0, dx, dy))
        f.write(c)
        f.write(a.tobytes())


def config(mode, model, folder, settings=None):
    t = open(os.path.join(HERE, "template.qsc")).read()
    t = t.replace("{mode}", mode).replace("{model}", model).replace("{folder}", folder)
    for k, v in (settings or {}).items():
        t, n = re.subn(r"(?m)^" + re.escape(k) + r":.*$", f"{k}: {v}", t)
        if n == 0:
            t += f"\n{k}: {v}\n"
    return t


def run(stem3, work, mode, model, folder, extra=(), env=None, settings=None):
    qsc = os.path.join(work, folder + ".qsc")
    with open(qsc, "w") as f:
        f.write(config(mode, model, folder, settings))
    shutil.rmtree(os.path.join(work, folder), ignore_errors=True)
    e = dict(os.environ, QSTEM_SEED=SEED, **(env or {}))
    p = subprocess.run([stem3, *extra, os.path.basename(qsc)], cwd=work, env=e, capture_output=True, text=True)
    if p.returncode != 0:
        print(p.stdout[-3000:], p.stderr[-3000:])
        raise SystemExit(f"stem3 failed for {folder} (exit {p.returncode})")
    return os.path.join(work, folder), p.stdout


def rel(a, b):
    return float(np.abs(a - b).max() / max(np.abs(b).max(), 1e-30))


def compare(name, a, b, tol, failures):
    d = rel(a, b)
    ok = d <= tol
    print(f"  {'ok  ' if ok else 'FAIL'} {name:34s} {d:.2e} (tolerance {tol:.0e})")
    if not ok:
        failures.append(name)


def prepare(work):
    os.makedirs(work, exist_ok=True)
    for f in ("SrTiO3.cfg", "SrTiO3.cif"):
        shutil.copy(os.path.join(DATA, f), work)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stem3", required=True)
    ap.add_argument("--work", default="regression_work")
    ap.add_argument("--opencl-cpu", action="store_true", help="accept OpenCL CPU devices for the GPU test")
    a = ap.parse_args()
    stem3 = os.path.abspath(a.stem3)
    work = os.path.abspath(a.work)
    prepare(work)
    ref = np.load(os.path.join(HERE, "reference_v2.22.npz"))
    failures = []
    cpu = ["--cpu", "--img"]

    print("CPU, one thread, against stem3 2.22 (C version):")
    out = {}
    for name, (mode, settings, files) in CASES.items():
        out[name], _ = run(stem3, work, mode, "SrTiO3.cfg", name + "_1t", cpu, {"OMP_NUM_THREADS": "1"}, settings)
        for fn in files:
            compare(f"{name}/{fn}", read_img(os.path.join(out[name], fn)), ref[f"{name}/{fn}"], 2e-5, failures)

    print("CPU, all threads, against one thread:")
    d, _ = run(stem3, work, "STEM", "SrTiO3.cfg", "stem_mt", cpu)
    for fn in ("detector1_1.img", "detector3_1.img", "detector1_0.img", "diffAvg_2_3.img"):
        compare("stem/" + fn, read_img(os.path.join(d, fn)), read_img(os.path.join(out["stem"], fn)), 1e-6, failures)
    d, _ = run(stem3, work, "STEM", "SrTiO3.cfg", "stem_tds_mt", cpu, settings=CASES["stem_tds"][1])
    compare("stem_tds/detector1_1.img", read_img(os.path.join(d, "detector1_1.img")),
            read_img(os.path.join(out["stem_tds"], "detector1_1.img")), 1e-6, failures)

    print("CIF against CFG:")
    d, _ = run(stem3, work, "STEM", "SrTiO3.cif", "stem_cif", cpu)
    for fn in ("detector1_1.img", "detector4_1.img"):
        compare("stem/" + fn, read_img(os.path.join(d, fn)), read_img(os.path.join(out["stem"], fn)), 1e-4, failures)

    version = subprocess.run([stem3, "--version"], capture_output=True, text=True).stdout.strip()
    print(f"NeXus output ({version}):")
    d, log = run(stem3, work, "TEM", "SrTiO3.cfg", "tem_nxs", ["--cpu", "--nxs"], {"OMP_NUM_THREADS": "1"})
    if "built without HDF5" in log:
        print("  skipped: stem3 was built without HDF5")
    else:
        try:
            import h5py
        except ImportError:
            h5py = None
            print("  files written; content not checked (h5py not installed)")
        for fn in ("wave_1", "diffAvg_1"):
            path = os.path.join(d, fn + ".nxs")
            if not os.path.exists(path):
                print(f"  FAIL {fn}.nxs missing")
                failures.append(fn + ".nxs")
                continue
            if h5py is None:
                continue
            with h5py.File(path, "r") as f:
                g, p = f, ""
                while "default" in g.attrs:          # follow the NeXus default plot
                    name = g.attrs["default"]
                    p += "/" + (name.decode() if isinstance(name, bytes) else name)
                    g = f[p]
                cls = g.attrs.get("NX_class")
                cls = cls.decode() if isinstance(cls, bytes) else cls
                key = "wave_function" if fn.startswith("wave") else "intensity"
                if cls != "NXdata" or key not in g:
                    print(f"  FAIL {fn}.nxs: no default NXdata plot with {key}")
                    failures.append(fn + ".nxs")
                    continue
                compare(f"tem/{fn}.nxs (default plot {p})", g[key][()].T, read_img(os.path.join(out["tem"], fn + ".img")),
                        1e-6, failures)

    print("Incident wave (incident wave:), scan mask (scan mask:), model in a folder:")
    one = {"OMP_NUM_THREADS": "1"}
    # the probe of the CBED run (written with save level 3) as incident wave gives the same results
    d, _ = run(stem3, work, "CBED", "SrTiO3.cfg", "cbed_probe", cpu, one, {"save level": "3"})
    shutil.copy(os.path.join(d, "wave_probe.img"), os.path.join(work, "probe_in.img"))
    d, _ = run(stem3, work, "CBED", "SrTiO3.cfg", "cbed_wavein", cpu, one, {"incident wave": "probe_in.img"})
    compare("cbed_wavein/diff_1.img", read_img(os.path.join(d, "diff_1.img")),
            read_img(os.path.join(out["cbed"], "diff_1.img")), 1e-5, failures)
    d, _ = run(stem3, work, "STEM", "SrTiO3.cfg", "stem_wavein", cpu, None, {"incident wave": "probe_in.img"})
    for fn in ("detector1_1.img", "detector4_1.img"):
        compare("stem_wavein/" + fn, read_img(os.path.join(d, fn)), read_img(os.path.join(out["stem"], fn)), 1e-5,
                failures)
    # off-centre probe (source size): the centred wave is shifted like the probe
    src = {"Source Size (diameter)": "1.5", "save level": "1"}
    d0, _ = run(stem3, work, "CBED", "SrTiO3.cfg", "cbed_src", cpu, one, src)
    d, _ = run(stem3, work, "CBED", "SrTiO3.cfg", "cbed_src_wavein", cpu, one, dict(src, **{"incident wave": "probe_in.img"}))
    compare("cbed_src_wavein/diff_1.img", read_img(os.path.join(d, "diff_1.img")),
            read_img(os.path.join(d0, "diff_1.img")), 1e-4, failures)
    # a plane wave of ones as incident wave in TEM mode
    write_img(os.path.join(work, "plane.img"), np.ones((128, 128), np.complex64), 0.1, 0.1)
    d, _ = run(stem3, work, "TEM", "SrTiO3.cfg", "tem_wavein", cpu, one, {"incident wave": '"plane.img"'})
    compare("tem_wavein/wave_1.img", read_img(os.path.join(d, "wave_1.img")),
            read_img(os.path.join(out["tem"], "wave_1.img")), 1e-6, failures)
    # scan mask: the selected pixels as in the full scan, the others 0
    mask = np.zeros((6, 6), int)            # rows: y, columns: x
    mask[1:4, 2:6] = 1
    mask[5, 0] = 1
    with open(os.path.join(work, "mask.txt"), "w") as f:
        f.write("# scan mask: 6 rows (y) of 6 values (x)\n" + "\n".join(" ".join(map(str, r)) for r in mask) + "\n")
    d, log = run(stem3, work, "STEM", "SrTiO3.cfg", "stem_mask", cpu, None, {"scan mask": "mask.txt"})
    if "Scan mask mask.txt: 13 of 36 pixels" not in log:
        print("  FAIL stem_mask: pixel count not reported")
        failures.append("stem_mask/log")
    for fn in ("detector1_1.img", "detector3_1.img"):
        full, m = read_img(os.path.join(out["stem"], fn)), read_img(os.path.join(d, fn))
        sel = mask.T.astype(bool)              # images are [ix, iy]
        compare("stem_mask/" + fn + " (selected)", m[sel], full[sel], 1e-6, failures)
        if np.any(m[~sel] != 0):
            print(f"  FAIL stem_mask/{fn}: pixels outside the mask are not 0")
            failures.append("stem_mask/" + fn)
    # model file in a folder: the potential slices are written into the output folder
    os.makedirs(os.path.join(work, "models"), exist_ok=True)
    shutil.copy(os.path.join(work, "SrTiO3.cfg"), os.path.join(work, "models", "SrTiO3.v2.cfg"))
    d, _ = run(stem3, work, "TEM", "models/SrTiO3.v2.cfg", "tem_folder", cpu, one, {"save potential": "yes"})
    pots = sorted(f for f in os.listdir(d) if f.startswith("SrTiO3.v2_") and f.endswith(".img"))
    if not pots:
        print(f"  FAIL tem_folder: no potential slices SrTiO3.v2_<n>.img in {d}: {sorted(os.listdir(d))[:8]}")
        failures.append("tem_folder/potential")
    else:
        print(f"  ok   tem_folder: {len(pots)} potential slices ({pots[0]} ...)")
    compare("tem_folder/wave_1.img", read_img(os.path.join(d, "wave_1.img")),
            read_img(os.path.join(out["tem"], "wave_1.img")), 1e-6, failures)

    gpu = ["--gpu", "--img"] + (["--opencl-cpu"] if a.opencl_cpu else [])
    probe = subprocess.run([stem3, "--list-devices"], capture_output=True, text=True).stdout
    has_gpu = "without OpenCL" not in probe and (("GPU)" in probe) or (a.opencl_cpu and "platform" in probe))
    if has_gpu:
        print("GPU (OpenCL) against CPU:")
        for name, files in (("stem", ("detector1_1.img", "detector2_1.img", "detector4_0.img", "diffAvg_4_1.img")),
                            ("tem", ("wave_0.img", "wave_1.img", "diffAvg_1.img")),
                            ("cbed", ("diff_0.img", "diff_1.img")),
                            ("stem_tds", ("detector1_1.img",))):
            mode, settings, _ = CASES[name]
            d, log = run(stem3, work, mode, "SrTiO3.cfg", name + "_gpu", gpu, settings=settings)
            for fn in files:
                compare(f"{name}/{fn}", read_img(os.path.join(d, fn)), read_img(os.path.join(out[name], fn)), 2e-5,
                        failures)
        d, _ = run(stem3, work, "STEM", "SrTiO3.cfg", "stem_mask_gpu", gpu, settings={"scan mask": "mask.txt"})
        compare("stem_mask/detector1_1.img", read_img(os.path.join(d, "detector1_1.img")),
                read_img(os.path.join(work, "stem_mask", "detector1_1.img")), 2e-5, failures)
    else:
        print("GPU test skipped (no OpenCL GPU found)")

    if failures:
        print(f"{len(failures)} comparison(s) failed")
        return 1
    print("all comparisons passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
