"""The chatbot: rules without a language model, the GUI fields it fills in, series scripts, the LLM path."""
import json
import os

import numpy as np
import pytest

from qstem import assistant as A
from qstem.search import Hit

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def test_parse_settings():
    bot = A.Assistant(A.Context())
    ch, mat, cmds = bot.parse("SrTiO3 [110], 20 nm thick, STEM at 300 kV, 25 mrad, HAADF 70-180 mrad and ABF, "
                              "10 TDS runs, 64 x 64 pixels")
    d = {a: v for a, v, _l in ch}
    assert mat == "SrTiO3" and d["mode"] == 1 and d["HighVoltage"] == 300 and d["alpha"] == 25
    assert d["zone"] == [1, 1, 0] and d["thickness"] == 200 and d["TDS"] is True and d["TDSruns"] == 10
    assert d["detectors"] == [[70.0, 180.0, "HAADF"], [None, None, "ABF"]] and d["pixels"] == [64, 64]
    ch, mat, cmds = bot.parse("silicon along 111, TEM, uncorrected, 200 kV, then run it")
    d = {a: v for a, v, _l in ch}
    assert mat == "Si" and d["mode"] == 0 and d["zone"] == [1, 1, 1] and d["corrector"] is False
    assert "start" in cmds
    ch, mat, _ = bot.parse("In CBED mode use 30 mrad")
    assert mat == "" and dict((a, v) for a, v, _l in ch)["mode"] == 2


def test_parse_series_and_ranges():
    assert A.parse_range("-60:2:60")[:2] == [-60, -58] and len(A.parse_range("-60:2:60")) == 61
    assert A.parse_range("from 0 to 50 nm in 6 steps") == [0, 10, 20, 30, 40, 50]
    s = A.parse_series("a tomographic tilt series of diffraction patterns about the y axis, upload to NOMAD")
    assert s.param == "TiltY" and s.values[0] == -60 and s.store == "nomad"
    s = A.parse_series("defocus series from -20 to 20 nm in steps of 10")
    assert s.param == "Defocus" and s.values == [-20, -10, 0, 10, 20]
    assert A.parse_series("thickness series").values == []
    assert A.fft_size(782) == 784 and A.fft_size(401) == 420


def test_series_script_compiles(tmp_path):
    s = A.parse_series("tilt series from -2 to 2 in steps of 2")
    code = A.series_script(str(tmp_path / "a.qsc"), "stem3", s)
    compile(code, "series.py", "exec")
    assert "NOMAD_TOKEN" in code and "VALUES = [-2.0, 0.0, 2.0]" in code


@pytest.fixture
def gui(tmp_path, monkeypatch):
    pytest.importorskip("ipywidgets")
    from qstem import search
    from qstem.gui.main import QstemApp
    from qstem.structure import read_structure
    st = read_structure(os.path.join(DATA, "SrTiO3.cfg"))
    monkeypatch.setattr(search, "search_cod", lambda els, exact=True, text="", spacegroup="", limit=200, get=None:
                        [Hit("COD", "9999", "O3 Sr2 Ti", "P 1"), Hit("COD", "1000", "O3 Sr Ti", "P m -3 m", "3.905")])
    monkeypatch.setattr(search, "search_nomad", lambda *a, **k: [])
    monkeypatch.setattr(search, "load_hit", lambda hit, get=None: (st, None))
    return QstemApp(str(tmp_path))


def test_chat_fills_the_gui(gui, tmp_path):
    from qstem.gui.chat_window import AppContext, same_stoichiometry
    assert same_stoichiometry("O3 Sr Ti", "SrTiO3") and not same_stoichiometry("O3 Sr2 Ti", "SrTiO3")
    bot = A.Assistant(AppContext(gui))
    msgs = bot.start()
    assert msgs[-1]["choices"]
    msgs = bot.say("SrTiO3, 5 nm thick, STEM at 300 kV, 25 mrad, HAADF, no TDS")
    hits = msgs[-1]["choices"]
    assert hits[0][1] == "__hit0" and "P m -3 m" in hits[0][0]       # same stoichiometry first
    bot.choose("__hit0", hits[0][0])
    w, c = gui.win, gui.cfg
    assert gui.st is not None and c.modeNum == 1 and w.get("radiobutton_STEM", "Value")
    assert float(w.get("edit_HighVoltage", "String")) == 300 and float(w.get("edit_alpha", "String")) == 25
    assert c.Detectors == [[70.0, 200.0, 0.0, 0.0]] and not c.TDS
    assert int(float(w.get("edit_NcellZ", "String"))) == round(50 / 3.905)
    assert c.ProbeMaxAngleX >= 0.2 * 0.999                          # sampling made fine enough for 200 mrad
    # zone axis: box cut from the tilted crystal
    bot.say("[110] 4 nm thick")
    assert c.BoxMode and abs(c.BoxZ - 40) < 1e-6 and abs(abs(c.TiltY) - 45) < 1 or abs(abs(c.TiltX) - 45) < 1
    # scan window, then the summary and saving
    bot.choose("__scan:cell:20", "one unit cell")
    assert c.Xpixels == 20 and c.Xstop > c.Xstart
    msgs = bot.say("save")
    assert any("Saved" in m["html"] for m in msgs) and (tmp_path / "qstem.qsc").exists()


def test_chat_series_and_llm(gui, tmp_path):
    from qstem.gui.chat_window import AppContext

    class FakeLLM:
        max_tokens = 400
        url, key, model = "x", "k", "m"

        def chat(self, system, user, max_tokens=None, history=()):
            if "Extract simulation settings" in system:
                return json.dumps({"mode": "CBED", "voltage_kV": 120})
            if "write Python scripts" in system:
                return "```python\n\"\"\"vary C3\"\"\"\nprint('hello')\n```"
            return "An answer."

    bot = A.Assistant(AppContext(gui), llm=FakeLLM())
    bot.start()
    bot.say("load SrTiO3")
    bot.choose("__hit0")
    bot.say("please make it a nanobeam thing with the one-twenty setting")   # rules: mode only; LLM: 120 kV
    assert gui.cfg.modeNum == 2
    msgs = bot.say("write a script that varies C3 and the defocus together on a 3 x 3 grid")
    assert "vary C3" in msgs[-1]["html"] and os.path.exists(bot.script_path)
    msgs = bot.say("defocus series -10:10:10")
    msgs = bot.choose("__store:local")
    assert bot.script_path.endswith("qstem_series_defocus.py") and "Run it now" in msgs[-1]["choices"][0][0]
    compile(open(bot.script_path).read(), bot.script_path, "exec")
    assert "An answer" in bot.say("why is the sky blue?")[1]["html"]


def test_chat_window_opens(gui):
    w = gui.open_chat()
    w._run(lambda: w.bot.say("300 kV"), wait=True)
    assert float(gui.win.get("edit_HighVoltage", "String")) == 300
    assert "300 kV" in w.log_html.value
