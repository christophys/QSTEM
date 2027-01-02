# SPDX-License-Identifier: BSD-3-Clause
"""Desktop launcher of the installed QSTEM (start menu / Applications icon).

``python -m qstem.launcher [working folder | config.qsc]`` starts the QSTEM web app (Solara) on this computer,
opens it in the default browser and shows a small window with the address and the buttons *Open in browser*,
*Working folder*, *User manual* and *Quit* (quitting stops the app).  Without a folder the working folder is
``Documents/QSTEM``.  A .qsc file opens with its folder as working folder and is loaded at the start.

The installers put stem3 into ``<installation>/bin`` next to the bundled Python (``<installation>/python``);
the launcher tells the GUI where it is (``QSTEM_STEM3``) and adds it to the ``PATH`` of the app.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

from . import __version__

MANUAL_URL = "https://raw.githubusercontent.com/christophys/QSTEM/master/docs/QSTEM_User_Manual.pdf"
WIN = sys.platform.startswith("win")


def install_dir() -> str:
    """Folder of the installation: the bundled Python lives in <installation>/python."""
    return os.path.dirname(os.path.abspath(sys.prefix))


def bundled_stem3():
    exe = os.path.join(install_dir(), "bin", "stem3.exe" if WIN else "stem3")
    return exe if os.path.isfile(exe) else None


def default_work_dir() -> str:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    if WIN:
        try:  # the real Documents folder (can be moved, e.g. to OneDrive)
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                docs = buf.value
        except Exception:  # noqa: BLE001
            pass
    return os.path.join(docs, "QSTEM")


def free_port(preferred: int = 8765) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 40)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def is_up(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def open_path(path: str):
    if WIN:
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def manual_path():
    p = os.path.join(install_dir(), "docs", "QSTEM_User_Manual.pdf")
    return p if os.path.isfile(p) else None


def resolve(target):
    """(working folder, config file to open or None) from the command line argument."""
    if target and os.path.isfile(target):
        return os.path.dirname(os.path.abspath(target)), os.path.abspath(target)
    return os.path.abspath(target or default_work_dir()), None


def server_command(port: int):
    py = sys.executable
    if WIN and os.path.basename(py).lower() == "pythonw.exe":     # no console window for the server
        alt = os.path.join(os.path.dirname(py), "python.exe")
        py = alt if os.path.isfile(alt) else py
    page = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui", "solara_page.py")
    return [py, "-m", "solara", "run", page, "--port", str(port), "--host", "localhost", "--production",
            "--no-open"]


def start_server(work: str, open_file, port: int, log_file: str):
    env = dict(os.environ)
    env["QSTEM_WORK"] = work
    if open_file:
        env["QSTEM_OPEN"] = open_file
    stem3 = bundled_stem3()
    if stem3:
        env.setdefault("QSTEM_STEM3", stem3)
        env["PATH"] = os.path.dirname(stem3) + os.pathsep + env.get("PATH", "")
    env.setdefault("SOLARA_TELEMETRY_MIXPANEL_ENABLE", "False")   # no usage statistics from the local app
    env.setdefault("PYTHONIOENCODING", "utf-8")
    log = open(log_file, "w", encoding="utf-8", errors="replace")
    kw = {"cwd": work, "env": env, "stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
    if WIN:
        kw["creationflags"] = 0x08000000                           # CREATE_NO_WINDOW
    proc = subprocess.Popen(server_command(port), **kw)
    if WIN:
        _kill_with_launcher(proc)
    return proc


def _kill_with_launcher(proc):
    """Windows: the server ends with the launcher, even if the launcher is killed (job object)."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                       "OtherOperationCount", "ReadTransferCount",
                                                       "WriteTransferCount", "OtherTransferCount")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32.CreateJobObjectW.restype = wintypes.HANDLE
        job = k32.CreateJobObjectW(None, None)
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
        k32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle)))
        proc._qstem_job = job                                   # keep the handle open while the launcher runs
    except Exception:  # noqa: BLE001
        pass


def _tail(fn: str, n: int = 15) -> str:
    try:
        with open(fn, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def run_window(proc, url: str, port: int, work: str, log_file: str) -> int:
    import tkinter as tk
    from tkinter import ttk

    if WIN:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("QSTEM.App")
        except Exception:  # noqa: BLE001
            pass
    root = tk.Tk()
    root.title("QSTEM")
    root.resizable(False, False)
    ico = os.path.join(install_dir(), "qstem.ico")
    png = os.path.join(install_dir(), "qstem.png")
    try:
        if WIN and os.path.isfile(ico):
            root.iconbitmap(ico)
        elif os.path.isfile(png):
            root.iconphoto(True, tk.PhotoImage(file=png).subsample(8, 8))
    except Exception:  # noqa: BLE001
        pass
    frm = ttk.Frame(root, padding=14)
    frm.grid()
    ttk.Label(frm, text=f"QSTEM {__version__}", font=("TkDefaultFont", 13, "bold")).grid(row=0, column=0,
                                                                                       columnspan=4, sticky="w")
    status = tk.StringVar(value="starting ...")
    ttk.Label(frm, textvariable=status, width=58).grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 2))
    ttk.Label(frm, text=f"Working folder: {work}", foreground="#555").grid(row=2, column=0, columnspan=4,
                                                                           sticky="w", pady=(0, 10))
    b_open = ttk.Button(frm, text="Open in browser", command=lambda: webbrowser.open(url), state="disabled")
    b_open.grid(row=3, column=0, padx=(0, 6))
    ttk.Button(frm, text="Working folder", command=lambda: open_path(work)).grid(row=3, column=1, padx=6)
    ttk.Button(frm, text="User manual",
               command=lambda: open_path(manual_path()) if manual_path() else webbrowser.open(MANUAL_URL)).grid(
        row=3, column=2, padx=6)

    def quit_app():
        try:
            proc.terminate()
            proc.wait(5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        root.destroy()

    ttk.Button(frm, text="Quit", command=quit_app).grid(row=3, column=3, padx=(6, 0))
    ttk.Label(frm, text="Closing this window stops QSTEM.", foreground="#777").grid(row=4, column=0, columnspan=4,
                                                                                   sticky="w", pady=(10, 0))
    root.protocol("WM_DELETE_WINDOW", quit_app)
    state = {"opened": False, "t0": time.time()}

    def poll():
        if proc.poll() is not None:
            status.set("QSTEM stopped (see the log below)")
            b_open.state(["disabled"])
            txt = tk.Text(frm, width=80, height=12)
            txt.insert("1.0", f"{log_file}\n\n{_tail(log_file)}")
            txt.grid(row=5, column=0, columnspan=4, pady=(8, 0))
            return
        if not state["opened"] and is_up(port):
            state["opened"] = True
            status.set(f"running at {url}")
            b_open.state(["!disabled"])
            webbrowser.open(url)
        elif not state["opened"]:
            status.set(f"starting ... {int(time.time() - state['t0'])} s")
        root.after(400, poll)

    root.after(300, poll)
    root.mainloop()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="QSTEM desktop launcher")
    ap.add_argument("target", nargs="?", help="working folder, or a .qsc file to open")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-window", action="store_true", help="no launcher window (stop with Ctrl+C)")
    a = ap.parse_args(argv)
    work, open_file = resolve(a.target)
    os.makedirs(work, exist_ok=True)
    port = free_port(a.port)
    url = f"http://localhost:{port}/"
    log_file = os.path.join(tempfile.gettempdir(), f"qstem_server_{port}.log")
    proc = start_server(work, open_file, port, log_file)
    if not a.no_window:
        try:
            return run_window(proc, url, port, work, log_file)
        except Exception as e:  # noqa: BLE001  (no Tk: continue without the window)
            print(f"QSTEM launcher window not available ({e}); running without it")
    print(f"QSTEM: {url} (working folder {work}); stop with Ctrl+C")

    def opener():
        for _ in range(300):
            if proc.poll() is not None:
                return
            if is_up(port):
                webbrowser.open(url)
                return
            time.sleep(0.4)

    threading.Thread(target=opener, daemon=True).start()
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0


if __name__ == "__main__":
    sys.exit(main())
