#!/usr/bin/env python3
"""Copies the non-system libraries of an executable (HDF5, libomp, ...) into a folder of the app and points the
executable and the libraries to them (@executable_path/../libs/).  Like dylibbundler, without Homebrew.

    python3 bundle_dylibs.py <executable> <libs folder>
"""
import os
import shutil
import subprocess
import sys

SYSTEM = ("/usr/lib/", "/System/")


def deps(path):
    out = subprocess.check_output(["otool", "-L", path], text=True).splitlines()[1:]
    return [line.strip().split(" (")[0] for line in out if line.strip()]


def rpaths(path):
    out = subprocess.check_output(["otool", "-l", path], text=True).splitlines()
    return [out[i + 2].split()[1] for i, line in enumerate(out) if "LC_RPATH" in line]


def resolve(dep, origin, rp):
    if dep.startswith("@rpath/"):
        for r in rp:
            r = r.replace("@loader_path", os.path.dirname(origin)).replace("@executable_path", os.path.dirname(origin))
            cand = os.path.join(r, dep[len("@rpath/"):])
            if os.path.exists(cand):
                return os.path.realpath(cand)
        return None
    if dep.startswith("@loader_path/"):
        cand = os.path.join(os.path.dirname(origin), dep[len("@loader_path/"):])
        return os.path.realpath(cand) if os.path.exists(cand) else None
    return os.path.realpath(dep) if os.path.exists(dep) else None


def main(exe, libdir):
    os.makedirs(libdir, exist_ok=True)
    exe = os.path.abspath(exe)
    # (original file: where its dependencies and rpaths are resolved, file to change)
    todo, done = [(exe, exe)], set()
    while todo:
        orig, f = todo.pop()
        if f in done:
            continue
        done.add(f)
        rp = rpaths(orig)
        for d in deps(orig):
            if d.startswith(SYSTEM):
                continue
            src = resolve(d, orig, rp)
            if src is None:
                if os.path.basename(d) == os.path.basename(orig):     # its own install name
                    continue
                sys.exit(f"{orig}: cannot find {d}")
            if os.path.realpath(src) == os.path.realpath(orig):
                continue
            name = os.path.basename(src)
            dst = os.path.join(libdir, name)
            if not os.path.exists(dst):
                shutil.copy2(src, dst)
                os.chmod(dst, 0o755)
                subprocess.check_call(["install_name_tool", "-id", f"@executable_path/../libs/{name}", dst])
                todo.append((src, dst))
            subprocess.check_call(["install_name_tool", "-change", d, f"@executable_path/../libs/{name}", f])
        if f != exe:
            for r in rpaths(f):
                subprocess.call(["install_name_tool", "-delete_rpath", r, f], stderr=subprocess.DEVNULL)
    print("bundled:", sorted(os.listdir(libdir)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
