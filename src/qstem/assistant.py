# SPDX-License-Identifier: BSD-3-Clause
"""The QSTEM chatbot: sets up a simulation from a conversation, like the chatbot of EMingest.

Most of it works without a language model: rules recognise what is typed ("SrTiO3 [110] 20 nm thick, STEM,
300 kV, 25 mrad, HAADF, 30 TDS runs"), fill in the fields of the GUI at once, and every step offers prepared
choices (one click).  A structure is found in the databases (COD, the central NOMAD), the model box is cut for the
zone axis, the scan window, probe sampling and detectors are set.  Series of simulations (tilt series for
tomography, defocus, thickness, voltage ...) are written as a Python script from a template, with the results kept
on this computer or uploaded to NOMAD.

A language model (:class:`LLM`, OpenAI-compatible chat completions; default: the HU LLM, like EMingest) is used
only when the rules are not enough: free questions, settings the rules do not understand, and scripts for more
complex sequences of simulations.  URL, API key and model can be changed (``QSTEM_LLM_URL``, ``QSTEM_LLM_KEY``,
``QSTEM_LLM_MODEL``); the key is kept in memory only.
"""
from __future__ import annotations

import html
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import List, Optional, Tuple

DEFAULT_LLM_URL = "https://llm3-compute.cms.hu-berlin.de/v1/chat/completions"
DEFAULT_LLM_KEY = "required-but-not-used"
DEFAULT_LLM_MODEL = "llm3"
# OpenAI-compatible endpoints: (url, model); the model names can be changed in the chat settings
LLM_PRESETS = {
    "HU LLM (default)": (DEFAULT_LLM_URL, DEFAULT_LLM_MODEL),
    "OpenAI": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    "Anthropic Claude": ("https://api.anthropic.com/v1/chat/completions", "claude-sonnet-5-5"),
    "Other (OpenAI-compatible)": ("", ""),
}
YES, EDIT, SKIP = "__yes__", "__edit__", "__skip__"


# ================================================================================================ LLM
class LLMError(Exception):
    pass


class LLM:
    """OpenAI-compatible chat completions (``POST <url>`` with model, messages, temperature, max_tokens)."""

    def __init__(self, url=None, key=None, model=None, temperature=0.1, max_tokens=600, timeout=90):
        self.url = url or os.environ.get("QSTEM_LLM_URL") or DEFAULT_LLM_URL
        self.key = key if key is not None else os.environ.get("QSTEM_LLM_KEY", DEFAULT_LLM_KEY)
        self.model = model or os.environ.get("QSTEM_LLM_MODEL") or DEFAULT_LLM_MODEL
        self.temperature = float(temperature)
        self.max_tokens = int(max_tokens)
        self.timeout = timeout

    def _auth(self):
        k = str(self.key or "").strip()
        if not k or k == DEFAULT_LLM_KEY or k.lower().startswith("bearer "):
            return k or DEFAULT_LLM_KEY
        return "Bearer " + k

    def chat(self, system, user, max_tokens=None, history=()):
        msgs = [{"role": "system", "content": system}] + list(history) + [{"role": "user", "content": user}]
        body = {"model": self.model, "messages": msgs, "temperature": self.temperature,
                "max_tokens": int(max_tokens or self.max_tokens)}
        hdr = {"Content-Type": "application/json", "Authorization": self._auth()}
        if "anthropic.com" in self.url and self.key and self.key != DEFAULT_LLM_KEY:
            hdr["x-api-key"] = str(self.key).replace("Bearer ", "").strip()
            hdr["anthropic-version"] = "2023-06-01"
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            raise LLMError(f"the language model refused the request ({e.code})") from None
        except Exception as e:  # noqa: BLE001
            raise LLMError(f"the language model is not reachable ({e})") from None
        try:
            return str(d["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError):
            raise LLMError("unexpected answer of the language model") from None


def parse_json(text, keys=None):
    """The first JSON object in ``text`` (restricted to ``keys``); {} if there is none."""
    m = re.search(r"\{.*\}", str(text or ""), re.DOTALL)
    if not m:
        return {}
    for cand in (m.group(0), re.sub(r",\s*([}\]])", r"\1", m.group(0))):
        try:
            d = json.loads(cand)
            break
        except ValueError:
            d = None
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if (keys is None or k in keys) and v not in (None, "", [], "null")}


def code_block(text: str) -> str:
    """The (first) Python code block of an answer, or the whole answer."""
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text or "", re.DOTALL)
    return (m.group(1) if m else text or "").strip() + "\n"


# ================================================================================================ knowledge
NOTES = {
    "tds|frozen phonon|thermal diffuse": "TDS (frozen phonons) averages over random thermal displacements of the "
    "atoms; it is needed for quantitative HAADF intensities. 10-30 runs are typical; each run costs as much as a "
    "simulation without TDS.",
    "slice": "The slice thickness should be about 1-2 A (one atomic plane per slice for crystals along a zone "
             "axis). QSTEM derives it from the number of slices and the model thickness.",
    "probe array|sampling|resolution|pixel size|nx": "The probe array (e.g. 400 x 400 pixels of 0.05 A) limits "
    "the largest scattering angle: about lambda / (3 x pixel size). For a HAADF detector to 200 mrad at 300 kV "
    "(lambda = 1.97 pm) the pixels must be smaller than 0.033 A.",
    "convergence|alpha|semi-angle": "The convergence semi-angle sets the probe size: 20-30 mrad for "
    "aberration-corrected microscopes, about 10 mrad without a corrector.",
    "haadf|adf|abf|detector|bright field": "Typical detectors: HAADF 70-200 mrad (Z contrast), ADF 40-200, ABF "
    "about alpha/2 to alpha (light atoms), BF 0 to alpha/2.",
    "defocus|scherzer": "Scherzer defocus gives the widest band of uniform phase contrast for an uncorrected "
    "microscope: -1.2 sqrt(Cs lambda). With a corrector, defocus 0 is usual.",
    "cs|c3|spherical": "C3 (= Cs) is about 1-1.5 mm without a corrector and a few micrometres with one.",
    "zone axis|orientation|tilt": "The zone axis [uvw] is turned onto the beam (z) direction by the crystal "
    "tilts; a box cut from the tilted crystal gives a model with the right thickness.",
    "box|thickness|super ?cell": "The model is either N x N x N unit cells or a box (in A) cut from the tilted "
    "crystal; the thickness is the size along the beam.",
    "gpu|opencl": "stem3 can run STEM on a GPU (OpenCL); 'gpu: yes' in the configuration or the GPU setting.",
    "series|tomograph|script": "Series of simulations (tilt series for tomography, defocus, thickness, voltage "
    "...) are written as a Python script that changes one parameter, runs stem3 for every value and keeps the "
    "results in one folder per value, on this computer or uploaded to NOMAD.",
    "nomad": "The structures are searched in the central NOMAD (CIF files); results of a series can be uploaded "
             "to a NOMAD installation with an access token (NOMAD_URL, NOMAD_TOKEN).",
}

MATERIALS = {  # names -> formula for the structure search
    "silicon": "Si", "germanium": "Ge", "diamond": "C", "graphite": "C", "graphene": "C", "gold": "Au",
    "silver": "Ag", "copper": "Cu", "aluminium": "Al", "aluminum": "Al", "platinum": "Pt", "palladium": "Pd",
    "nickel": "Ni", "iron": "Fe", "tungsten": "W", "molybdenum": "Mo", "titanium": "Ti",
    "strontium titanate": "SrTiO3", "sto": "SrTiO3", "barium titanate": "BaTiO3", "lead titanate": "PbTiO3",
    "gallium arsenide": "GaAs", "gallium nitride": "GaN", "indium phosphide": "InP", "silicon carbide": "SiC",
    "zinc oxide": "ZnO", "magnesium oxide": "MgO", "periclase": "MgO", "rutile": "TiO2", "anatase": "TiO2",
    "alumina": "Al2O3", "corundum": "Al2O3", "sapphire": "Al2O3", "quartz": "SiO2", "molybdenite": "MoS2",
    "molybdenum disulfide": "MoS2", "boron nitride": "BN", "hbn": "BN", "perovskite": "CaTiO3",
    "lanthanum aluminate": "LaAlO3", "lao": "LaAlO3", "ceria": "CeO2", "zirconia": "ZrO2", "hematite": "Fe2O3",
    "magnetite": "Fe3O4", "rock salt": "NaCl", "halite": "NaCl", "fluorite": "CaF2", "calcite": "CaCO3",
}
PICKS = ["SrTiO3", "Si", "Au", "GaAs", "MoS2", "GaN"]


@dataclass
class Series:
    param: str                  # config attribute
    label: str                  # e.g. "tilt about x"
    values: List[float]
    unit: str = ""
    relative: bool = False      # added to the current value (tilts)
    store: str = "local"        # "local" or "nomad"


SERIES_PARAMS = [  # (regex, attribute, label, unit, relative)
    (r"beam[- ]tilt", "BeamTiltX", "beam tilt", "deg", False),
    (r"tilt|tomograph|rotation series", "TiltX", "tilt", "deg", True),
    (r"through[- ]focus|defocus|focal series|focus", "Defocus", "defocus", "nm", False),
    (r"thickness", "thickness", "thickness", "nm", False),
    (r"voltage|kv|energy", "HighVoltage", "high voltage", "kV", False),
    (r"convergence|alpha|semi[- ]angle", "alpha", "convergence angle", "mrad", False),
    (r"temperature", "Temperature", "temperature", "K", False),
]

NUM = r"[-+]?\d+(?:\.\d+)?"


def fft_size(n: int) -> int:
    """The smallest even n' >= n with only the prime factors 2, 3, 5, 7 (fast FFTs)."""
    m = max(2, n + (n % 2))
    while True:
        k = m
        for p in (2, 3, 5, 7):
            while k % p == 0:
                k //= p
        if k == 1:
            return m
        m += 2


def _f(x) -> float:
    return float(str(x).replace("−", "-"))


def parse_range(t: str) -> Optional[List[float]]:
    """'from -60 to 60 in steps of 2', '-60:2:60', '-60 to 60 step 5', '10 values from 0 to 50',
    '0 to 50 in 11 steps', 'values 0, 5, 10'."""
    t = t.replace("−", "-").replace("°", " ")
    m = re.search(rf"({NUM})\s*:\s*({NUM})\s*:\s*({NUM})", t)
    if m:
        a, s, b = map(_f, m.groups())
        return _arange(a, b, s)
    m = re.search(rf"(?:from\s+|between\s+)?({NUM})\s*\w{{0,4}}\s*(?:to|and|\.\.|–|—|-)\s*({NUM})\s*\w{{0,4}}\s*"
                  rf"(?:in\s+|with\s+|,\s*)?(?:(?:steps?\s+of|increments?\s+of|every|step|by|increment)\s*({NUM})|"
                  rf"({NUM})\s*(?:steps|values|images|patterns|points|settings))", t)
    if m:
        a, b = _f(m.group(1)), _f(m.group(2))
        if m.group(3):
            return _arange(a, b, _f(m.group(3)))
        n = int(_f(m.group(4)))
        return [a + (b - a) * i / (n - 1) for i in range(n)] if n > 1 else [a]
    m = re.search(rf"(\d+)\s*(?:values|images|patterns|steps|points)\s+(?:from|between)\s*({NUM})\s*\w{{0,4}}\s*"
                  rf"(?:to|and)\s*({NUM})", t)
    if m:
        n, a, b = int(m.group(1)), _f(m.group(2)), _f(m.group(3))
        return [a + (b - a) * i / (n - 1) for i in range(n)] if n > 1 else [a]
    m = re.search(rf"(?:values?|at)\s*[:=]?\s*((?:{NUM}\s*,\s*)+{NUM})", t)
    if m:
        return [_f(v) for v in m.group(1).split(",")]
    return None


def _arange(a, b, s):
    if s == 0:
        return [a]
    s = abs(s) if b >= a else -abs(s)
    n = int(math.floor((b - a) / s + 1e-9)) + 1
    return [round(a + i * s, 10) for i in range(max(n, 1))]


def parse_series(text: str) -> Optional[Series]:
    t = text.lower()
    if not re.search(r"series|tomograph|sweep|vary|varying|range|for (?:each|every)|loop|through[- ]focus|"
                     r"sequence|step", t):
        return None
    for rx, attr, label, unit, rel in SERIES_PARAMS:
        if re.search(rx, t):
            vals = parse_range(t)
            if vals is None:
                if attr == "TiltX" and re.search(r"tomograph", t):
                    vals = _arange(-60, 60, 2)          # a usual tomographic tilt range
                else:
                    return Series(attr, label, [], unit, rel)
            if attr == "TiltX" and re.search(r"(?:about|around|axis)\s*(?:the\s*)?y\b|y[- ]axis|\by[- ]tilt", t):
                attr, label = "TiltY", "tilt"
            s = Series(attr, label + (" about y" if attr == "TiltY" else " about x" if attr == "TiltX" else ""),
                       vals, unit, rel)
            if re.search(r"nomad", t):
                s.store = "nomad"
            if attr == "thickness" and re.search(rf"{NUM}\s*(?:a\b|å|angstrom)", t):
                s.unit = "A"
            return s
    return None


def series_script(cfg_file: str, stem3: str, s: Series, mode_note: str = "") -> str:
    """A Python script that runs stem3 for every value of the series (template; no language model)."""
    name = os.path.splitext(os.path.basename(cfg_file))[0]
    param = s.param
    if param == "thickness":
        setter = ("    if c.BoxMode:\n        c.BoxZ = v * %s\n    else:\n"
                  "        c.NcellZ = max(1, round(v * %s / CELL_C))\n" % ("10.0" if s.unit != "A" else "1.0",
                                                                          "10.0" if s.unit != "A" else "1.0"))
    elif s.relative:
        setter = f"    c.degree = True\n    c.{param} = BASE_{param} + v\n"
    else:
        setter = f"    c.{param} = v\n"
    tag = re.sub(r"\W+", "_", s.label).strip("_")
    return f'''#!/usr/bin/env python3
"""QSTEM series: {s.label} = {s.values[0]:g} ... {s.values[-1]:g} {s.unit} ({len(s.values)} simulations).
Written by the QSTEM chatbot from the configuration {os.path.basename(cfg_file)}{mode_note}.

Every value gets its own configuration file and output folder ({name}_{tag}/NNN_<value>/).
Results: STORE = "local" keeps them here; STORE = "nomad" also uploads the folder as one NOMAD upload
(the environment variables NOMAD_URL (API, e.g. https://nomad-lab.eu/prod/v1/api/v1) and NOMAD_TOKEN are read;
no token is written into this file).
"""
import copy
import math
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

from qstem.config import read_qsc, write_qsc

CONFIG = r"{cfg_file}"
STEM3 = r"{stem3}"
VALUES = {[float(v) for v in s.values]!r}
STORE = "{s.store}"            # "local" or "nomad"

base = read_qsc(CONFIG)
folder = os.path.dirname(os.path.abspath(CONFIG))
series_dir = "{name}_{tag}"
os.makedirs(os.path.join(folder, series_dir), exist_ok=True)
if not base.degree:                           # tilts in degrees
    base.TiltX, base.TiltY, base.TiltZ = (math.degrees(x) for x in (base.TiltX, base.TiltY, base.TiltZ))
    base.degree = True
BASE_TiltX, BASE_TiltY = base.TiltX, base.TiltY
try:
    from qstem.structure import read_structure
    CELL_C = read_structure(os.path.join(folder, base.posFileName)).M[2, 2]
except Exception:
    CELL_C = 1.0

for i, v in enumerate(VALUES):
    c = copy.deepcopy(base)
{setter}    c.OutputFolder = f"{{series_dir}}/{{i:03d}}_{{v:g}}"
    fn = os.path.join(folder, series_dir, f"{name}_{{i:03d}}.qsc")
    c.configPath = folder
    with open(fn, "w") as f:
        f.write(write_qsc(c, fn))
    print(f"[{{i + 1}}/{{len(VALUES)}}] {s.label} = {{v:g}} {s.unit}", flush=True)
    subprocess.run([STEM3, fn], cwd=folder, check=True)


def upload_to_nomad(path, name):
    api, token = os.environ.get("NOMAD_URL", "").rstrip("/"), os.environ.get("NOMAD_TOKEN", "")
    if not api or not token:
        sys.exit("set NOMAD_URL and NOMAD_TOKEN to upload the results to NOMAD")
    zip_file = shutil.make_archive(path, "zip", path)
    q = urllib.parse.urlencode({{"file_name": os.path.basename(zip_file), "upload_name": name}})
    with open(zip_file, "rb") as f:
        req = urllib.request.Request(f"{{api}}/uploads?{{q}}", data=f.read(), method="POST",
                                     headers={{"Authorization": f"Bearer {{token}}",
                                              "Content-Type": "application/octet-stream"}})
    with urllib.request.urlopen(req, timeout=600) as r:
        print("uploaded to NOMAD:", r.read().decode()[:300])


if STORE == "nomad":
    upload_to_nomad(os.path.join(folder, series_dir), series_dir)
print("results in", os.path.join(folder, series_dir))
'''


LLM_SCRIPT_GUIDE = """You write Python scripts for QSTEM (multislice simulation of STEM, TEM and CBED).
Use only the Python standard library, numpy and the qstem package:
  from qstem.config import read_qsc, write_qsc   # cfg = read_qsc(path); text = write_qsc(cfg, path)
  QstemConfig attributes: modeNum (0 TEM, 1 STEM, 2 CBED), posFileName, NcellX/Y/Z, BoxMode, BoxX/Y/Z (A),
  TiltX/Y/Z (degrees if cfg.degree), Nslice, Xstart/Xstop/Ystart/Ystop (A), Xpixels/Ypixels, ProbeNx/Ny,
  ProbeResolutionX/Y (A), HighVoltage (kV), Defocus (nm), C3 (mm), alpha (mrad), TDS, TDSruns, Temperature (K),
  BeamTiltX/Y (deg), Detectors ([[inner, outer, offset x, offset y] in mrad]), OutputFolder, gpu ("auto"/"yes"/"no").
Run a simulation: write the configuration (write_qsc) to a .qsc file in the folder of the original configuration,
then subprocess.run([STEM3, qsc_file], cwd=folder, check=True). Give every simulation its own OutputFolder.
Results are NeXus files (.nxs, HDF5; read with h5py) in the output folders.
To upload results to NOMAD read the API address and token from the environment variables NOMAD_URL and
NOMAD_TOKEN (never write a token into the script): zip the folder and POST it to NOMAD_URL + "/uploads?file_name=
<name>.zip&upload_name=<name>" with the header "Authorization: Bearer <token>" and content type
application/octet-stream.
Reply with ONE Python code block and nothing else. Start the script with a docstring that says what it does."""


# ================================================================================================ the dialog
class Context:
    """What the assistant can do in the GUI (implemented by the chat window; a fake one in the tests)."""

    def sync(self):                             # read the fields of the GUI into the configuration
        pass

    def cfg(self):                              # the current configuration (the same object until sync)
        raise NotImplementedError

    def apply(self):                            # show the configuration in the fields and update the model view
        raise NotImplementedError

    def structure(self):                        # Structure or None
        raise NotImplementedError

    def search(self, formula: str):             # [Hit]
        raise NotImplementedError

    def load_hit(self, hit):                    # -> name of the loaded model
        raise NotImplementedError

    def set_zone(self, hkl):                    # crystal tilts for the zone axis
        raise NotImplementedError

    def bounding_box(self):                     # (8, 3) corners of the model in A or None
        raise NotImplementedError

    def save_config(self) -> str:               # -> path of the .qsc file
        raise NotImplementedError

    def start_simulation(self):                 # the Start Simulation pop-up
        raise NotImplementedError

    def stem3(self) -> str:
        return "stem3"

    def work_dir(self) -> str:
        return os.getcwd()

    def run_script(self, path: str, nomad: bool = False):
        raise NotImplementedError


class Assistant:
    """:meth:`start`, :meth:`say` (typed text) and :meth:`choose` (a prepared choice) return the new messages:
    dicts ``{"role": "bot" | "user", "html": ..., "choices": [(label, value)]}``."""

    STEPS = ("structure", "orientation", "size", "mode", "microscope", "optics", "scan", "detectors", "tds",
             "summary")

    def __init__(self, ctx: Context, llm: Optional[LLM] = None, log=None):
        self.ctx = ctx
        self.llm = llm
        self.log = log or (lambda m: None)
        self.history: List[dict] = []
        self.step: Optional[str] = None
        self.done: set = set()
        self.hits = []
        self.script_path = ""
        self.series: Optional[Series] = None
        self.llm_ok = None
        self._pending = ([], [])

    # --------------------------------------------------------------- messages
    def _bot(self, text, choices=()):
        m = {"role": "bot", "html": text, "choices": list(choices)}
        self.history.append(m)
        return m

    def _user(self, text):
        m = {"role": "user", "html": html.escape(text), "choices": []}
        self.history.append(m)
        return m

    # --------------------------------------------------------------- entry points
    def start(self):
        self.ctx.sync()
        self.history, self.done, self.step = [], set(), None
        st = self.ctx.structure()
        hello = ("Hello! I set up your simulation and fill in the fields of the QSTEM window. Click a choice or "
                 "type what you want, several things at once if you like, e.g. <i>SrTiO3 [110], 20 nm thick, "
                 "STEM at 300 kV, 25 mrad, HAADF</i>. A question or a series of simulations (<i>tilt series from "
                 "-60 to 60 in steps of 2</i>) works too.")
        if st is not None:
            self.done.add("structure")
        return [self._bot(hello)] + self._goto(self._next_open())

    def _begin(self):
        """The state at the first message if start() was not called."""
        if self.step is None:
            if self.ctx.structure() is not None:
                self.done.add("structure")
            self.step = self._next_open()

    def say(self, text: str):
        text = str(text or "").strip()
        if not text:
            return []
        self.ctx.sync()
        out = [self._user(text)]
        self._begin()
        low = text.lower()
        # a series of simulations / a script
        s = parse_series(text)
        if s is not None or re.search(r"\bscript\b|\bpython\b", low):
            return out + self._series(text, s)
        if self._is_question(text):
            out.append(self._bot(self.answer(text)))
            return out + self._ask(self.step, repeat=True)
        if self.step == "scan" and re.fullmatch(rf"\s*{NUM}(?:\s*[,; ]\s*{NUM}){{3}}\s*(?:a|å)?\s*", low):
            x0, x1, y0, y1 = (_f(v) for v in re.findall(NUM, low))
            return out + self._scan_window(x0, x1, y0, y1)
        changes, material, commands = self.parse(text)
        msgs = []
        if material and (self.step == "structure" or "structure" not in self.done or
                         re.search(r"\b(find|search|load|use|take|structure|model|crystal|material)\b", low)):
            return out + self._search(material, pending=(changes, commands))
        if changes:
            msgs.append(self._apply(changes))
        elif not commands and self.llm is not None and self.llm_ok is not False:
            extra = self._llm_settings(text)
            if extra:
                c2, m2, _ = extra
                if m2:
                    return out + self._search(m2, pending=(c2, []))
                if c2:
                    msgs.append(self._apply(c2))
        if "start" in commands:
            return out + msgs + self._run()
        if "save" in commands:
            p = self.ctx.save_config()
            msgs.append(self._bot(f"💾 Saved: <code>{html.escape(p)}</code>"))
        if not msgs and not commands:
            if self.step == "structure" or "structure" not in self.done:
                return out + self._search(text.strip(), pending=([], []))
            msgs.append(self._bot("I did not understand that. Click one of the choices, or type e.g. <i>300 kV</i>, "
                                  "<i>[110]</i>, <i>10 nm thick</i>, <i>HAADF</i>, <i>no TDS</i>."
                                  + ("" if self.llm else " (With the language model switched on I could try harder.)")))
            return out + msgs + self._ask(self.step, repeat=True)
        return out + msgs + self._goto(self._next_open())

    def choose(self, value, label=None):
        self.ctx.sync()
        out = [self._user(label or str(value))]
        self._begin()
        return out + self._handle_choice(self.step, value)

    # --------------------------------------------------------------- parsing (no language model)
    def parse(self, text: str) -> Tuple[List[tuple], str, List[str]]:
        """Settings in the text: ([(action, value, label)], material, commands)."""
        t = " " + text.replace("−", "-").replace("×", "x").replace("Å", "A").replace("µ", "u") + " "
        low = t.lower()
        ch: List[tuple] = []
        cmds: List[str] = []
        consumed = []

        def take(m):
            consumed.append(m.span())

        # mode
        if re.search(r"\bcbed\b|\bnbed\b|nano[- ]?beam|convergent[- ]beam|diffraction pattern", low):
            ch.append(("mode", 2, "CBED"))
        elif re.search(r"\bstem\b|\bhaadf[- ]stem\b|scanning", low):
            ch.append(("mode", 1, "STEM"))
        elif re.search(r"\b(?:hr)?tem\b|exit wave|high[- ]resolution tem|plane wave", low):
            ch.append(("mode", 0, "TEM"))
        # voltage
        for m in re.finditer(rf"({NUM})\s*(?:kv|kev)\b", low):
            ch.append(("HighVoltage", _f(m.group(1)), f"high voltage {_f(m.group(1)):g} kV"))
            take(m)
        # convergence angle
        m = re.search(rf"(?:convergence|alpha|semi[- ]?angle|aperture)[^0-9\-]{{0,25}}({NUM})\s*mrad", low) or \
            re.search(rf"({NUM})\s*mrad\s*(?:convergence|semi|probe|alpha|aperture)", low)
        if not m:   # a lone "25 mrad" (not a detector range "70-200 mrad")
            for m2 in re.finditer(rf"(?<![-\d.])\s({NUM})\s*mrad\b", low):
                before = low[max(0, m2.start() - 12):m2.start()]
                if not re.search(rf"(?:-|to|–)\s*$|{NUM}\s*(?:-|to|–)\s*$", before) and \
                        not re.search(r"(haadf|adf|abf|bf|detector)\W*$", before):
                    m = m2
                    break
        if m:
            ch.append(("alpha", _f(m.group(1)), f"convergence {_f(m.group(1)):g} mrad"))
            take(m)
        # aberrations
        if re.search(r"\buncorrected\b|without (?:a )?corrector|no corrector", low):
            ch.append(("corrector", False, "no aberration corrector (C3 = 1.2 mm, Scherzer defocus)"))
        elif re.search(r"aberration[- ]corrected|\bcorrected\b|with (?:a )?corrector|probe corrector", low):
            ch.append(("corrector", True, "aberration-corrected (C3 = 1 um, defocus 0)"))
        m = re.search(rf"\b(?:cs|c3)\s*(?:=|:|of)?\s*({NUM})\s*(mm|um|nm)?", low)
        if m:
            v = _f(m.group(1)) * {"um": 1e-3, "nm": 1e-6}.get(m.group(2) or "mm", 1.0)
            ch.append(("C3", v, f"C3 {v:g} mm"))
            take(m)
        if re.search(r"scherzer", low):
            ch.append(("scherzer", True, "Scherzer defocus"))
        m = re.search(rf"\b(?:defocus|df|focus)\s*(?:=|:|of)?\s*({NUM})\s*(nm|a)?\b", low)
        if m:
            v = _f(m.group(1)) * (0.1 if m.group(2) == "a" else 1.0)
            ch.append(("Defocus", v, f"defocus {v:g} nm"))
            take(m)
        # zone axis
        m = re.search(r"\[\s*(-?\d)\s*[, ]?\s*(-?\d)\s*[, ]?\s*(-?\d)\s*\]", low) or \
            re.search(r"(?:zone(?:[- ]axis)?|along|orientation|direction)\s*<?\s*(-?\d)\s*[, ]?\s*(-?\d)\s*[, ]?\s*"
                      r"(-?\d)\b", low)
        if m:
            hkl = [int(g) for g in m.groups()]
            ch.append(("zone", hkl, f"zone axis [{''.join(str(i) for i in hkl)}]"))
            take(m)
        # thickness and lateral size
        m = re.search(rf"({NUM})\s*(nm|a|angstrom)\s*(?:thick|thickness|deep)", low) or \
            re.search(rf"(?:thickness|thick)\D{{0,12}}({NUM})\s*(nm|a|angstrom)", low)
        if m:
            v = _f(m.group(1)) * (10.0 if m.group(2) == "nm" else 1.0)
            ch.append(("thickness", v, f"thickness {v / 10:g} nm"))
            take(m)
        m = re.search(rf"({NUM})\s*x\s*({NUM})\s*(?:x\s*({NUM})\s*)?(nm|a|angstrom|unit cells|cells|uc)\b", low)
        if m and not re.search(r"pixel|px", low[m.end():m.end() + 12]):
            a, b, c, unit = m.group(1), m.group(2), m.group(3), m.group(4)
            if unit in ("unit cells", "cells", "uc"):
                ch.append(("cells", [int(_f(a)), int(_f(b)), int(_f(c)) if c else None],
                           f"{a} x {b}" + (f" x {c}" if c else "") + " unit cells"))
            else:
                f = 10.0 if unit == "nm" else 1.0
                ch.append(("lateral", [_f(a) * f, _f(b) * f], f"lateral size {_f(a) * f / 10:g} x {_f(b) * f / 10:g} nm"))
                if c:
                    ch.append(("thickness", _f(c) * f, f"thickness {_f(c) * f / 10:g} nm"))
            take(m)
        # scan
        m = re.search(r"(\d+)\s*x\s*(\d+)\s*(?:pixels|px|scan points|points|positions)", low)
        if m:
            ch.append(("pixels", [int(m.group(1)), int(m.group(2))], f"{m.group(1)} x {m.group(2)} scan pixels"))
            take(m)
        if re.search(r"(?:scan|window).{0,20}(?:whole|entire|full|all)|(?:whole|entire|full) (?:model|cell|area)", low):
            ch.append(("scan", "whole", "scan the whole model"))
        elif re.search(r"(?:scan|window).{0,20}(?:one|1|a|single) unit cell|unit[- ]cell scan", low):
            ch.append(("scan", "cell", "scan one unit cell"))
        m = re.search(rf"(?:scan|window)\D{{0,20}}({NUM})\s*x\s*({NUM})\s*(nm|a)\b", low)
        if m:
            f = 10.0 if m.group(3) == "nm" else 1.0
            ch.append(("scan", ("size", _f(m.group(1)) * f, _f(m.group(2)) * f),
                       f"scan window {_f(m.group(1)) * f / 10:g} x {_f(m.group(2)) * f / 10:g} nm at the centre"))
        # detectors
        dets = []
        for m in re.finditer(rf"\b(haadf|maadf|laadf|adf|abf|bf|lower|upper)\b(?:\s*(?:detector)?\s*\(?\s*({NUM})\s*"
                             rf"(?:-|to|–)\s*({NUM})\s*mrad)?", low):
            name = m.group(1)
            if m.group(2):
                dets.append([_f(m.group(2)), _f(m.group(3)), name.upper()])
            else:
                dets.append([None, None, name.upper()])
            take(m)
        if dets:
            ch.append(("detectors", dets, "detectors " + ", ".join(d[2] for d in dets)))
        # TDS
        if re.search(r"\bno tds\b|without tds|tds off|no (?:frozen )?phonons?|no thermal", low):
            ch.append(("TDS", False, "no TDS"))
        elif re.search(r"\btds\b|frozen[- ]phonon|thermal diffuse", low):
            m = re.search(r"(\d+)\s*(?:tds\s*)?(?:runs|configurations|phonon configurations|averages)", low)
            runs = int(m.group(1)) if m else None
            ch.append(("TDS", True, "TDS" + (f", {runs} runs" if runs else "")))
            if runs:
                ch.append(("TDSruns", runs, ""))
        m = re.search(rf"({NUM})\s*k\b(?!ev|v)", low)
        if m and "temperature" in low or (m and re.search(r"tds|phonon", low)):
            ch.append(("Temperature", _f(m.group(1)), f"temperature {_f(m.group(1)):g} K"))
        # probe array, slices, GPU, output
        m = re.search(r"(?:probe array|array|nx)\D{0,6}(\d{2,5})\s*(?:x\s*(\d{2,5}))?", low)
        if m:
            n1 = int(m.group(1))
            ch.append(("probe_n", [n1, int(m.group(2) or n1)], f"probe array {n1} x {int(m.group(2) or n1)}"))
        m = re.search(rf"({NUM})\s*a\s*(?:/\s*pixel|per pixel|sampling|resolution|pixel size)", low)
        if m:
            ch.append(("probe_res", _f(m.group(1)), f"probe pixels {_f(m.group(1)):g} A"))
        m = re.search(rf"slices?\s*(?:thickness\s*)?(?:of\s*)?({NUM})\s*(a|nm)\b", low)
        if m:
            v = _f(m.group(1)) * (10.0 if m.group(2) == "nm" else 1.0)
            ch.append(("slice", v, f"slices of {v:g} A"))
        if re.search(r"\bgpu\b", low):
            ch.append(("gpu", "yes", "run on the GPU"))
        elif re.search(r"cpu only|no gpu|without gpu", low):
            ch.append(("gpu", "no", "CPU only"))
        m = re.search(r"output (?:folder|directory)\s*[:=]?\s*[\"']?([\w\-./]+)", text, re.I)
        if m:
            ch.append(("OutputFolder", m.group(1), f"output folder {m.group(1)}"))
        # commands
        if re.search(r"^\s*(?:run|start|go|simulate)\b|start (?:the )?simulation|run (?:the )?simulation|\brun it\b",
                     low):
            cmds.append("start")
        if re.search(r"\bsave\b", low):
            cmds.append("save")
        # material: a formula or a name
        material = ""
        rest = list(t)
        for a, b in consumed:
            rest[a:b] = " " * (b - a)
        rest = "".join(rest)
        for name, formula in sorted(MATERIALS.items(), key=lambda kv: -len(kv[0])):
            if re.search(rf"\b{re.escape(name)}\b", rest.lower()):
                material = formula
                break
        if not material:
            from .structure import ELEMENTS
            for tok in re.findall(r"\b([A-Z][a-z]?(?:\d*\.?\d*)(?:[A-Z][a-z]?\d*\.?\d*)*)\b", rest):
                syms = re.findall(r"[A-Z][a-z]?", tok)
                if tok in ("In", "As", "At", "No", "Be", "He", "Hi", "Am", "Ho", "Pu", "Cs", "Bi", "Nb") and \
                        not re.search(rf"(?:find|load|search|use|structure of|model of)\s+{tok}\b", rest):
                    continue
                if syms and all(s in ELEMENTS for s in syms) and tok.upper() not in (
                        "STEM", "TEM", "CBED", "HAADF", "ADF", "ABF", "BF", "TDS", "GPU", "CPU", "NOMAD", "I", "A",
                        "OK", "CS", "C", "B", "V", "K", "N", "S", "P", "U", "W", "Y", "F", "H", "O"):
                    material = tok
                    break
                if tok in ("C", "B", "V", "K", "N", "S", "P", "U", "W", "Y", "F", "H", "O") and \
                        re.search(rf"(?:^|\s)(?:find|load|search|use|structure of|model of)\s+{tok}\b", rest):
                    material = tok
                    break
        return ch, material, cmds

    # --------------------------------------------------------------- applying settings
    def _apply(self, changes) -> dict:
        """Zone axis first (the box depends on the tilts), then the geometry, then scan window and detectors (they
        depend on the model box); the fields of the GUI are updated in between."""
        cfg = self.ctx.cfg()
        done, notes = [], []
        zones = [c for c in changes if c[0] == "zone"]
        late = [c for c in changes if c[0] in ("scan", "pixels", "detectors")]
        early = [c for c in changes if c[0] != "zone" and c not in late]
        for _a, value, label in zones[-1:]:
            if self.ctx.structure() is None:
                notes.append("the zone axis needs a structure first")
                continue
            self.ctx.apply()
            self.ctx.set_zone(value)
            self._use_box_for_tilt(cfg)
            done.append(label or f"zone axis [{''.join(str(i) for i in value)}]")
            self.done.add("orientation")
        for group in (early, late):
            for action, value, label in group:
                try:
                    note = self._set(cfg, action, value)
                except ValueError as e:
                    notes.append(str(e))
                    continue
                if note:
                    notes.append(note)
                if label:
                    done.append(label)
                self.done.update(self._steps_of(action))
            if group is early and (early or zones):
                if cfg.modeNum == 2 and (zones or any(a in ("mode", "thickness", "lateral", "cells") for a, _v, _l in
                                                      early)):
                    self.ctx.apply()
                    self._scan_centre(cfg)
                self.ctx.apply()
        self._check_sampling(cfg, notes)
        self.ctx.apply()
        text = "✔ " + "; ".join(done) if done else ""
        if notes:
            text += ("<br>" if text else "") + "<small>" + "<br>".join(html.escape(n) for n in notes) + "</small>"
        return self._bot(text or "✔")

    @staticmethod
    def _steps_of(action):
        return {"mode": ["mode"], "HighVoltage": ["microscope"], "alpha": ["optics"], "corrector": ["optics"],
                "C3": ["optics"], "Defocus": ["optics"], "scherzer": ["optics"], "thickness": ["size"],
                "lateral": ["size"], "cells": ["size"], "scan": ["scan"], "pixels": ["scan"],
                "detectors": ["detectors"], "TDS": ["tds"]}.get(action, [])

    def _set(self, cfg, action, value) -> str:
        st = self.ctx.structure()
        if action == "mode":
            cfg.modeNum = int(value)
            if value == 2:
                self._scan_centre(cfg)
        elif action in ("HighVoltage", "alpha", "C3", "Defocus", "TDSruns", "Temperature", "OutputFolder", "gpu"):
            setattr(cfg, action, value)
        elif action == "corrector":
            if value:
                cfg.C3, cfg.Defocus = 0.001, 0.0
                if cfg.alpha < 18:
                    cfg.alpha = 25.0
            else:
                cfg.C3 = 1.2
                cfg.Defocus = cfg.scherzer_defocus()
                if cfg.alpha > 15:
                    cfg.alpha = 10.0
        elif action == "scherzer":
            cfg.Defocus = cfg.scherzer_defocus()
        elif action == "TDS":
            cfg.TDS = bool(value)
            if value and cfg.TDSruns < 2:
                cfg.TDSruns = 10
        elif action == "thickness":
            self._thickness(cfg, value, st)
        elif action == "lateral":
            self._lateral(cfg, value, st)
        elif action == "cells":
            nx, ny, nz = value
            cfg.BoxMode = False
            cfg.NcellX, cfg.NcellY = max(1, nx), max(1, ny)
            if nz:
                cfg.NcellZ = max(1, nz)
        elif action == "pixels":
            cfg.Xpixels, cfg.Ypixels = value
        elif action == "scan":
            return self._scan(cfg, value)
        elif action == "detectors":
            return self._detectors(cfg, value)
        elif action == "probe_n":
            cfg.ProbeNx, cfg.ProbeNy = value
        elif action == "probe_res":
            cfg.ProbeResolutionX = cfg.ProbeResolutionY = float(value)
        elif action == "slice":
            thick = cfg.BoxZ if cfg.BoxMode else (st.M[2, 2] * cfg.NcellZ if st is not None else cfg.BoxZ)
            cfg.Nslice = max(1, int(round(thick / max(value, 0.1) / max(cfg.NsubSlabs, 1))))
        return ""

    def _tilted(self, cfg) -> bool:
        return any(abs(v) > 1e-6 for v in (cfg.TiltX, cfg.TiltY, cfg.TiltZ))

    def _use_box_for_tilt(self, cfg):
        """A tilted crystal: a box (in A) cut from it, as large as the super cell was."""
        st = self.ctx.structure()
        if st is None or cfg.BoxMode:
            return
        if self._tilted(cfg):
            cfg.BoxMode = True
            cfg.BoxX = max(40.0, st.M[0, 0] * cfg.NcellX)
            cfg.BoxY = max(40.0, st.M[1, 1] * cfg.NcellY)
            cfg.BoxZ = max(10.0, st.M[2, 2] * cfg.NcellZ)

    def _thickness(self, cfg, t, st):
        if cfg.BoxMode or (st is not None and self._tilted(cfg)):
            if not cfg.BoxMode:
                self._use_box_for_tilt(cfg)
            cfg.BoxZ = float(t)
        elif st is not None:
            cfg.NcellZ = max(1, int(round(t / st.M[2, 2])))
        else:
            cfg.BoxMode, cfg.BoxZ = True, float(t)
        self._slices(cfg, st)

    def _lateral(self, cfg, xy, st):
        if cfg.BoxMode or st is None or self._tilted(cfg):
            if not cfg.BoxMode:
                self._use_box_for_tilt(cfg)
                cfg.BoxMode = True
            cfg.BoxX, cfg.BoxY = xy
        else:
            cfg.NcellX = max(1, int(math.ceil(xy[0] / st.M[0, 0])))
            cfg.NcellY = max(1, int(math.ceil(xy[1] / st.M[1, 1])))

    def _slices(self, cfg, st):
        """About 2 A per slice (one slice per unit cell height or less)."""
        thick = cfg.BoxZ if cfg.BoxMode else (st.M[2, 2] * cfg.NcellZ if st is not None else cfg.BoxZ)
        cfg.NsubSlabs = 1
        cfg.Nslice = max(1, int(round(thick / 2.0)))

    def _box_xy(self, cfg):
        bb = self.ctx.bounding_box()
        if bb is not None:
            return (float(bb[:, 0].min()), float(bb[:, 0].max()), float(bb[:, 1].min()), float(bb[:, 1].max()))
        st = self.ctx.structure()
        if cfg.BoxMode or st is None:
            return 0.0, cfg.BoxX, 0.0, cfg.BoxY
        return 0.0, st.M[0, 0] * cfg.NcellX, 0.0, st.M[1, 1] * cfg.NcellY

    def _scan_centre(self, cfg):
        x0, x1, y0, y1 = self._box_xy(cfg)
        cfg.Xstart = cfg.Xstop = round(0.5 * (x0 + x1), 2)
        cfg.Ystart = cfg.Ystop = round(0.5 * (y0 + y1), 2)
        cfg.Xpixels = cfg.Ypixels = 1

    def _scan(self, cfg, how) -> str:
        x0, x1, y0, y1 = self._box_xy(cfg)
        cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        st = self.ctx.structure()
        if how == "whole":
            hx, hy = 0.5 * cfg.ProbeWindowX, 0.5 * cfg.ProbeWindowY
            a, b = (x0 + hx, x1 - hx) if x1 - x0 > 2 * hx else (x0, x1)
            c, d = (y0 + hy, y1 - hy) if y1 - y0 > 2 * hy else (y0, y1)
        elif how == "cell" and st is not None and not self._tilted(cfg):
            a, b = cx - 0.5 * st.M[0, 0], cx + 0.5 * st.M[0, 0]
            c, d = cy - 0.5 * st.M[1, 1], cy + 0.5 * st.M[1, 1]
        elif how in ("cell", "cells2") and st is not None:
            n = 1 if how == "cell" else 2
            sx, sy = (st.M[0, 0] * n, st.M[1, 1] * n) if not self._tilted(cfg) else (10.0 * n, 10.0 * n)
            a, b, c, d = cx - sx / 2, cx + sx / 2, cy - sy / 2, cy + sy / 2
        elif isinstance(how, tuple) and how[0] == "size":
            a, b, c, d = cx - how[1] / 2, cx + how[1] / 2, cy - how[2] / 2, cy + how[2] / 2
        else:
            a, b, c, d = cx - 5, cx + 5, cy - 5, cy + 5
        cfg.Xstart, cfg.Xstop, cfg.Ystart, cfg.Ystop = (round(v, 2) for v in (a, b, c, d))
        if cfg.Xpixels < 2 or cfg.Ypixels < 2:
            cfg.Xpixels = cfg.Ypixels = 20
        return ""

    def _scan_window(self, x0, x1, y0, y1):
        cfg = self.ctx.cfg()
        cfg.Xstart, cfg.Xstop, cfg.Ystart, cfg.Ystop = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        self.ctx.apply()
        self.done.add("scan")
        return [self._bot(f"✔ scan window x {cfg.Xstart:g}-{cfg.Xstop:g} A, y {cfg.Ystart:g}-{cfg.Ystop:g} A")] + \
            self._goto(self._next_open())

    def _detectors(self, cfg, dets) -> str:
        a = cfg.alpha
        default = {"HAADF": (70.0, 200.0), "MAADF": (40.0, 70.0), "LAADF": (20.0, 40.0), "ADF": (40.0, 200.0),
                   "ABF": (a / 2, a), "BF": (0.0, a / 2), "LOWER": (40.0, 200.0), "UPPER": (0.0, a)}
        rows = []
        for inner, outer, name in dets:
            if inner is None:
                inner, outer = default.get(name, (70.0, 200.0))
            rows.append([round(float(inner), 2), round(float(outer), 2), 0.0, 0.0])
        cfg.Detectors = rows
        return ""

    def _check_sampling(self, cfg, notes):
        """Probe pixels fine enough for the largest detector angle (2/3 of the Nyquist angle), probe window at least
        25 A."""
        if cfg.modeNum == 0 or not cfg.Detectors:
            return
        need = max(r[1] for r in cfg.Detectors) * 1e-3
        if cfg.modeNum == 1 and cfg.ProbeMaxAngleX < need * 0.999:
            res = math.floor(cfg.Wavelength / (3 * need) * 1000) / 1000
            win = max(25.0, cfg.ProbeWindowX)
            n = fft_size(int(math.ceil(win / res)))
            cfg.ProbeResolutionX = cfg.ProbeResolutionY = res
            cfg.ProbeNx = cfg.ProbeNy = n
            notes.append(f"probe array {n} x {n} pixels of {res:g} A: scattering angles up to "
                         f"{1e3 * cfg.ProbeMaxAngleX:.0f} mrad for the detectors")

    # --------------------------------------------------------------- structure search
    def _search(self, material: str, pending=([], [])):
        self._pending = pending
        formula = MATERIALS.get(material.lower().strip(), material.strip())
        try:
            hits = self.ctx.search(formula)
        except Exception as e:  # noqa: BLE001
            return [self._bot(f"The structure search did not work ({html.escape(str(e))}). Load a model with "
                              "<i>Load Model…</i> or try another name.")] + self._ask("structure", repeat=True)
        self.hits = hits[:8]
        self.step = "pick"
        if not self.hits:
            return [self._bot(f"No structure found for <b>{html.escape(formula)}</b> in COD and NOMAD. Try a "
                              "formula (e.g. <i>GaAs</i>) or a mineral name.")] + self._ask("structure", repeat=True)
        ch = [(f"{h.formula} {h.spacegroup} · {h.source} {h.ident}"[:60], f"__hit{i}") for i, h in enumerate(self.hits)]
        return [self._bot(f"Found {len(hits)} structure(s) for <b>{html.escape(formula)}</b>. Which one?", ch)]

    def _load_hit(self, i):
        hit = self.hits[i]
        try:
            name = self.ctx.load_hit(hit)
        except Exception as e:  # noqa: BLE001
            return [self._bot(f"Could not load it ({html.escape(str(e))}). Choose another one.",
                              self.history[-2]["choices"] if len(self.history) > 1 else [])]
        self.done.add("structure")
        out = [self._bot(f"✔ Model: <b>{html.escape(name)}</b> ({html.escape(hit.source)} {html.escape(hit.ident)})")]
        changes, cmds = getattr(self, "_pending", ([], []))
        self._pending = ([], [])
        if changes:
            out.append(self._apply(changes))
        if "start" in cmds:
            return out + self._run()
        return out + self._goto(self._next_open())

    # --------------------------------------------------------------- steps and choices
    def _next_open(self):
        cfg = self.ctx.cfg()
        for s in self.STEPS:
            if s in self.done:
                continue
            if s == "scan" and cfg.modeNum == 0:
                continue
            if s == "detectors" and cfg.modeNum != 1:
                continue
            if s == "optics" and cfg.modeNum == 0 and "optics" in self.done:
                continue
            return s
        return "summary"

    def _goto(self, step):
        self.step = step
        return self._ask(step)

    def _ask(self, step, repeat=False):
        cfg = self.ctx.cfg()
        st = self.ctx.structure()
        if step == "structure" or step == "pick":
            ch = ([(f"✔ keep {st.formula}", YES)] if st is not None else []) + [(p, f"__mat:{p}") for p in PICKS]
            return [self._bot("Which material? Type a formula or name (I search COD and the central NOMAD), or "
                              "pick one:", ch)]
        if step == "orientation":
            return [self._bot("Which zone axis should be along the beam?",
                              [("[001]", "__zone:001"), ("[110]", "__zone:110"), ("[111]", "__zone:111"),
                               ("[100]", "__zone:100"), ("as it is", SKIP)])]
        if step == "size":
            return [self._bot("How thick should the specimen be? (lateral size: about 4 nm, or type e.g. "
                              "<i>5 x 5 nm</i>)", [("2 nm", "__t:20"), ("5 nm", "__t:50"), ("10 nm", "__t:100"),
                                                  ("20 nm", "__t:200"), ("50 nm", "__t:500")])]
        if step == "mode":
            return [self._bot("What should be simulated?", [("STEM images", "__mode:1"), ("TEM (HRTEM) exit waves",
                                                                                      "__mode:0"),
                                                             ("CBED pattern", "__mode:2")])]
        if step == "microscope":
            return [self._bot(f"High voltage? (now {cfg.HighVoltage:g} kV)",
                              [("60 kV", "__kv:60"), ("80 kV", "__kv:80"), ("120 kV", "__kv:120"),
                               ("200 kV", "__kv:200"), ("300 kV", "__kv:300")])]
        if step == "optics":
            if cfg.modeNum == 0:
                return [self._bot("Objective lens?", [("aberration-corrected (C3 = 1 um, defocus 0)", "__corr:1"),
                                                      ("uncorrected, Scherzer defocus", "__corr:0")])]
            return [self._bot("Probe: corrector and convergence semi-angle?",
                              [("corrected, 20 mrad", "__probe:1:20"), ("corrected, 25 mrad", "__probe:1:25"),
                               ("corrected, 30 mrad", "__probe:1:30"), ("uncorrected, 10 mrad", "__probe:0:10")])]
        if step == "scan":
            if cfg.modeNum == 2:
                return [self._bot("Where is the probe? (or type x y in A)", [("centre of the model", "__scan:centre")])]
            return [self._bot("Scan window and pixels? (or type x0 x1 y0 y1 in A)",
                              [("one unit cell, 20 x 20", "__scan:cell:20"), ("2 x 2 unit cells, 40 x 40",
                                                                           "__scan:cells2:40"),
                               ("whole model, 50 x 50", "__scan:whole:50"), ("1 x 1 nm, 20 x 20", "__scan:1nm:20")])]
        if step == "detectors":
            return [self._bot("Detectors?", [("HAADF (70-200 mrad)", "__det:HAADF"),
                                             ("HAADF + ABF + BF", "__det:HAADF,ABF,BF"),
                                             ("HAADF + MAADF + BF", "__det:HAADF,MAADF,BF"),
                                             ("ADF (40-200 mrad)", "__det:ADF")])]
        if step == "tds":
            return [self._bot("Thermal diffuse scattering (frozen phonons)?",
                              [("no TDS (fast)", "__tds:0"), ("TDS, 10 runs", "__tds:10"),
                               ("TDS, 30 runs", "__tds:30")])]
        return [self._bot(self._summary(), [("▶ Start simulation", "__start"), ("💾 Save config", "__save"),
                                            ("🎞 Tilt series (tomography)", "__series:tilt"),
                                            ("🎞 Defocus series", "__series:defocus"),
                                            ("🎞 Thickness series", "__series:thickness"),
                                            ("↺ Start over", "__restart")])]

    def _summary(self):
        c = self.ctx.cfg()
        st = self.ctx.structure()
        mode = ["TEM", "STEM", "CBED"][c.modeNum]
        size = (f"box {c.BoxX / 10:g} x {c.BoxY / 10:g} x {c.BoxZ / 10:g} nm" if c.BoxMode else
                f"{c.NcellX} x {c.NcellY} x {c.NcellZ} unit cells")
        tilt = f"tilt {c.TiltX:.1f}, {c.TiltY:.1f}, {c.TiltZ:.1f}{'°' if c.degree else ' rad'}"
        rows = [f"<b>{html.escape(st.formula) if st is not None else 'no model yet'}</b>, {size}, {tilt}",
                f"{mode}, {c.HighVoltage:g} kV, C3 {c.C3:g} mm, defocus {c.Defocus:g} nm" +
                (f", alpha {c.alpha:g} mrad" if c.modeNum else ""),
                f"probe array {c.ProbeNx} x {c.ProbeNy} of {c.ProbeResolutionX:g} A, {c.NsliceTot} slices"]
        if c.modeNum == 1:
            rows.append(f"scan x {c.Xstart:g}-{c.Xstop:g}, y {c.Ystart:g}-{c.Ystop:g} A, "
                        f"{c.Xpixels} x {c.Ypixels} pixels; detectors " +
                        ", ".join(f"{d[0]:g}-{d[1]:g}" for d in c.Detectors) + " mrad")
        elif c.modeNum == 2:
            rows.append(f"probe at x {c.Xstart:g}, y {c.Ystart:g} A")
        rows.append(f"TDS: {c.TDSruns} runs at {c.Temperature:g} K" if c.TDS else "no TDS")
        return "Ready. " + "<br>".join(rows) + "<br>Change anything by typing it, or:"

    def _handle_choice(self, step, v):
        cfg = self.ctx.cfg()
        v = str(v)
        if v == "__restart":
            return self.start()
        if v.startswith("__hit"):
            return self._load_hit(int(v[5:]))
        if v.startswith("__mat:"):
            return self._search(v[6:])
        if v == YES and step in ("structure", "pick"):
            self.done.add("structure")
            return self._goto(self._next_open())
        if v == SKIP:
            self.done.add(step)
            return self._goto(self._next_open())
        if v.startswith("__zone:"):
            return [self._apply([("zone", [int(c) for c in v[7:]], "")])] + self._goto(self._next_open())
        if v.startswith("__t:"):
            out = [self._apply([("thickness", float(v[4:]), f"thickness {float(v[4:]) / 10:g} nm")])]
            self._default_lateral()
            return out + self._goto(self._next_open())
        if v.startswith("__mode:"):
            return [self._apply([("mode", int(v[7:]), ["TEM", "STEM", "CBED"][int(v[7:])])])] + \
                self._goto(self._next_open())
        if v.startswith("__kv:"):
            return [self._apply([("HighVoltage", float(v[5:]), f"{v[5:]} kV")])] + self._goto(self._next_open())
        if v.startswith("__corr:"):
            return [self._apply([("corrector", v[7:] == "1", "corrected" if v[7:] == "1" else "uncorrected, Scherzer")])] \
                + self._goto(self._next_open())
        if v.startswith("__probe:"):
            _, corr, a = v.split(":")
            ch = [("corrector", corr == "1", "corrected" if corr == "1" else "uncorrected"),
                  ("alpha", float(a), f"{a} mrad")]
            return [self._apply(ch)] + self._goto(self._next_open())
        if v.startswith("__scan:"):
            parts = v.split(":")
            if parts[1] == "centre":
                self.ctx.apply()
                self._scan_centre(cfg)
                self.ctx.apply()
                self.done.add("scan")
                return [self._bot(f"✔ probe at x {cfg.Xstart:g}, y {cfg.Ystart:g} A")] + self._goto(self._next_open())
            n = int(parts[2])
            how = {"1nm": ("size", 10.0, 10.0)}.get(parts[1], parts[1])
            what = {"cell": "one unit cell", "cells2": "2 x 2 unit cells", "whole": "the whole model",
                    "1nm": "1 x 1 nm"}.get(parts[1], parts[1])
            return [self._apply([("pixels", [n, n], ""), ("scan", how, f"scan window: {what}, {n} x {n} pixels")])] + \
                self._goto(self._next_open())
        if v.startswith("__det:"):
            dets = [[None, None, d] for d in v[6:].split(",")]
            return [self._apply([("detectors", dets, "detectors " + v[6:].replace(",", ", "))])] + \
                self._goto(self._next_open())
        if v.startswith("__tds:"):
            n = int(v[6:])
            ch = [("TDS", n > 0, "TDS" if n else "no TDS")] + ([("TDSruns", n, f"{n} runs")] if n else [])
            return [self._apply(ch)] + self._goto(self._next_open())
        if v == "__start":
            return self._run()
        if v == "__save":
            p = self.ctx.save_config()
            return [self._bot(f"💾 Saved: <code>{html.escape(p)}</code>")] + self._ask("summary")
        if v.startswith("__series:"):
            kind = v[9:]
            hint = {"tilt": "tilt series from -60 to 60 in steps of 2",
                    "defocus": "defocus series from -20 to 20 nm in steps of 4",
                    "thickness": "thickness series from 2 to 20 nm in steps of 2"}[kind]
            return self._series(hint, parse_series(hint))
        if v.startswith("__store:"):
            if self.series is not None:
                self.series.store = v[8:]
                return self._write_series()
        if v == "__runscript":
            if self.script_path:
                self.ctx.run_script(self.script_path, nomad=bool(self.series and self.series.store == "nomad"))
                return [self._bot(f"▶ Running <code>{html.escape(os.path.basename(self.script_path))}</code> (see the "
                                  "log window).")]
        if v == "__showscript" and self.script_path:
            with open(self.script_path, encoding="utf-8") as f:
                code = f.read()
            return [self._bot("<pre style='max-height:300px;overflow:auto;font-size:11px'>" + html.escape(code) +
                              "</pre>", [("▶ Run it", "__runscript")])]
        return self._ask(step, repeat=True)

    def _default_lateral(self):
        """About 4 nm laterally if nothing else was chosen."""
        cfg = self.ctx.cfg()
        st = self.ctx.structure()
        if st is None:
            return
        if cfg.BoxMode:
            if cfg.BoxX < 30 or cfg.BoxY < 30:
                cfg.BoxX = cfg.BoxY = 40.0
        else:
            cfg.NcellX = max(cfg.NcellX, int(math.ceil(40.0 / st.M[0, 0])))
            cfg.NcellY = max(cfg.NcellY, int(math.ceil(40.0 / st.M[1, 1])))
        self.ctx.apply()

    def _run(self):
        p = self.ctx.save_config()
        self.ctx.start_simulation()
        return [self._bot(f"💾 {html.escape(os.path.basename(p))} saved. ▶ The <i>Start Simulation</i> window is "
                          "open: run stem3 in a terminal, here, or on an HPC cluster.")]

    # --------------------------------------------------------------- series and scripts
    def _series(self, text, s: Optional[Series]):
        if s is not None and s.values:
            self.series = s
            if re.search(r"diffraction|cbed", text.lower()):
                cfg = self.ctx.cfg()
                cfg.modeNum = 2
                self._scan_centre(cfg)
                self.ctx.apply()
            n = len(s.values)
            return [self._bot(f"A {html.escape(s.label)} series: {s.values[0]:g} … {s.values[-1]:g} {s.unit}, "
                              f"{n} simulation(s), one output folder each. Where should the results go?",
                              [("💻 this computer", "__store:local"), ("☁ NOMAD (upload)", "__store:nomad")])]
        if s is not None and not s.values:
            return [self._bot(f"Which values for the {html.escape(s.label)}? e.g. <i>from -60 to 60 in steps of 2</i> "
                              f"or <i>-60:2:60</i> ({s.unit}).")]
        return self._llm_script(text)

    def _write_series(self):
        s = self.series
        cfgp = self.ctx.save_config()
        cfg = self.ctx.cfg()
        note = " (CBED: one diffraction pattern per value)" if cfg.modeNum == 2 else ""
        code = series_script(cfgp, self.ctx.stem3(), s, note)
        tag = re.sub(r"\W+", "_", s.label).strip("_")
        path = os.path.join(self.ctx.work_dir(), f"qstem_series_{tag}.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        self.script_path = path
        where = ("uploaded to NOMAD (needs NOMAD_URL and NOMAD_TOKEN, set automatically in the NOMAD dashboard)"
                 if s.store == "nomad" else "kept in the working folder")
        return [self._bot(f"📝 Script written: <code>{html.escape(path)}</code><br>{len(s.values)} simulations, "
                          f"results {where}.", [("▶ Run it now", "__runscript"), ("👁 Show the script",
                                                                                   "__showscript")])]

    def _llm_script(self, text):
        if self.llm is None:
            return [self._bot("For this I need the language model (switch it on in the chat settings). Simple series "
                              "I can write myself, e.g. <i>tilt series from -60 to 60 in steps of 2</i>, <i>defocus "
                              "series -20:4:20</i>, <i>thickness series 2 to 20 nm in 10 steps</i>.")]
        cfgp = self.ctx.save_config()
        cfg = self.ctx.cfg()
        keys = ("modeNum", "posFileName", "NcellX", "NcellY", "NcellZ", "BoxMode", "BoxX", "BoxY", "BoxZ", "TiltX",
                "TiltY", "TiltZ", "degree", "HighVoltage", "Defocus", "C3", "alpha", "TDS", "TDSruns", "Xstart",
                "Xstop", "Ystart", "Ystop", "Xpixels", "Ypixels", "Detectors", "OutputFolder")
        now = {k: getattr(cfg, k) for k in keys}
        prompt = (f"{text}\n\nThe current configuration file is {cfgp} (the script should read it with read_qsc):\n"
                  f"{json.dumps(now, default=str)}\nstem3 executable: {self.ctx.stem3()}")
        try:
            answer = self.llm.chat(LLM_SCRIPT_GUIDE, prompt, max_tokens=max(self.llm.max_tokens, 1800))
            self.llm_ok = True
        except LLMError as e:
            self.llm_ok = False
            return [self._bot(f"The language model did not answer ({html.escape(str(e))}).")]
        code = code_block(answer)
        path = os.path.join(self.ctx.work_dir(), f"qstem_script_{time.strftime('%Y%m%d_%H%M%S')}.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        self.script_path = path
        self.series = None
        return [self._bot(f"📝 The language model wrote <code>{html.escape(os.path.basename(path))}</code>. Please "
                          "check it before running it:<pre style='max-height:260px;overflow:auto;font-size:11px'>" +
                          html.escape(code) + "</pre>", [("▶ Run it", "__runscript")])]

    # --------------------------------------------------------------- questions and the language model
    @staticmethod
    def _is_question(text):
        t = text.strip().lower()
        return (t.endswith("?") and len(t) > 3) or bool(re.match(
            r"^(what|why|how|which|where|who|when|should|can i|is it|does|do i|explain|wie|warum|welche|was)\b", t))

    def answer(self, question):
        q = question.lower()
        notes = [v for k, v in NOTES.items() if re.search(k, q)]
        if self.llm is not None and self.llm_ok is not False:
            try:
                a = self.llm.chat("You are the assistant of QSTEM, a multislice program for STEM, TEM and CBED "
                                  "simulations. Answer briefly (at most 5 sentences), in the user's language. Use the "
                                  "notes where they apply; if you do not know, say so.\n\nNotes:\n" + "\n".join(
                                      notes or NOTES.values()), question, max_tokens=400)
                self.llm_ok = True
                return html.escape(a).replace("\n", "<br>")
            except LLMError as e:
                self.llm_ok = False
                self.log(f"chatbot: {e}")
        if notes:
            return "<br>".join(html.escape(n) for n in notes[:2])
        return "I cannot answer that without the language model, sorry (switch it on in the chat settings)."

    def _llm_settings(self, text):
        """Settings that the rules did not recognise, as JSON from the language model."""
        keys = ["material", "zone_axis", "thickness_nm", "lateral_nm", "mode", "voltage_kV", "alpha_mrad",
                "defocus_nm", "C3_mm", "detectors", "tds", "tds_runs", "pixels"]
        try:
            out = self.llm.chat("Extract simulation settings for the multislice program QSTEM from the user's text. "
                                "Reply with ONE JSON object with these keys (null if not mentioned, never invent): "
                                + ", ".join(keys) + ". mode: STEM, TEM or CBED; zone_axis: [u,v,w]; detectors: list "
                                "of names (HAADF, ADF, ABF, BF); tds: true/false; pixels: [nx, ny].", text,
                                max_tokens=300)
            self.llm_ok = True
        except LLMError as e:
            self.llm_ok = False
            self.log(f"chatbot: {e}")
            return None
        d = parse_json(out, keys)
        ch = []
        try:
            if "mode" in d:
                ch.append(("mode", {"TEM": 0, "STEM": 1, "CBED": 2}[str(d["mode"]).upper()], str(d["mode"]).upper()))
            if "zone_axis" in d:
                ch.append(("zone", [int(v) for v in d["zone_axis"]][:3], f"zone axis {d['zone_axis']}"))
            if "thickness_nm" in d:
                ch.append(("thickness", 10 * float(d["thickness_nm"]), f"thickness {d['thickness_nm']} nm"))
            if "lateral_nm" in d:
                v = d["lateral_nm"] if isinstance(d["lateral_nm"], list) else [d["lateral_nm"]] * 2
                ch.append(("lateral", [10 * float(v[0]), 10 * float(v[1])], f"lateral {v[0]} x {v[1]} nm"))
            for k, a in (("voltage_kV", "HighVoltage"), ("alpha_mrad", "alpha"), ("defocus_nm", "Defocus"),
                         ("C3_mm", "C3")):
                if k in d:
                    ch.append((a, float(d[k]), f"{k.split('_')[0]} {d[k]}"))
            if "detectors" in d:
                ch.append(("detectors", [[None, None, str(n).upper()] for n in d["detectors"]],
                           "detectors " + ", ".join(map(str, d["detectors"]))))
            if "tds" in d:
                ch.append(("TDS", bool(d["tds"]), "TDS" if d["tds"] else "no TDS"))
            if "tds_runs" in d:
                ch.append(("TDSruns", int(d["tds_runs"]), f"{d['tds_runs']} TDS runs"))
            if "pixels" in d:
                ch.append(("pixels", [int(d["pixels"][0]), int(d["pixels"][1])], f"{d['pixels']} pixels"))
        except (KeyError, ValueError, TypeError, IndexError):
            pass
        return ch, str(d.get("material") or ""), []
