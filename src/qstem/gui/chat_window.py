# SPDX-License-Identifier: BSD-3-Clause
"""The chatbot window of the QSTEM GUI (:mod:`qstem.assistant`): a conversation with prepared choices that fills
in the fields of the main window; a language model (default: the HU LLM) only for questions, unusual wording and
scripts."""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import threading
import traceback

import ipywidgets as W

from .. import assistant as A
from .. import search
from .windows import PopupWindow


def formula_counts(formula: str):
    """{'Sr': 1, 'Ti': 1, 'O': 3} from 'SrTiO3', 'O3 Sr Ti' or 'Sr1 Ti1 O3'."""
    out = {}
    for el, n in re.findall(r"([A-Z][a-z]?)\s*(\d*\.?\d*)", formula or ""):
        out[el] = out.get(el, 0) + (float(n) if n else 1.0)
    return out


def same_stoichiometry(f1: str, f2: str, tol: float = 0.02) -> bool:
    a, b = formula_counts(f1), formula_counts(f2)
    if set(a) != set(b) or not a:
        return False
    ka = min(a.values())
    kb = min(b.values())
    return all(abs(a[e] / ka - b[e] / kb) <= tol * max(1.0, a[e] / ka) for e in a)


class AppContext(A.Context):
    """What the chatbot does in the main window."""

    def __init__(self, app):
        self.app = app

    def sync(self):
        try:
            self.app.readAllFields()
        except Exception:  # noqa: BLE001  (fields of a mode that is not shown)
            pass

    def cfg(self):
        return self.app.cfg

    def apply(self):
        app = self.app
        app.writeAllFields()
        app.pushbutton_UpdateView_Callback()

    def structure(self):
        return self.app.st

    def search(self, formula: str):
        """COD and the central NOMAD; entries with the same stoichiometry first."""
        els = search.parse_elements(formula)
        if not els:
            raise RuntimeError(f"'{formula}' is not a chemical formula")
        hits, errors = [], []
        try:
            hits += search.search_cod(els, True, limit=60)
        except Exception as e:  # noqa: BLE001
            errors.append(f"COD: {e}")
        try:
            hits += search.search_nomad(els, True, search.nomad_search_api(), limit=40)
        except Exception as e:  # noqa: BLE001
            errors.append(f"NOMAD: {e}")
        if not hits and errors:
            raise RuntimeError("; ".join(errors))
        has_numbers = bool(re.search(r"\d", formula))
        if has_numbers or len(els) > 1:
            good = [h for h in hits if same_stoichiometry(h.formula, formula)]
            hits = good + [h for h in hits if h not in good]
        # CIF-based entries with small cells first within the same stoichiometry
        return hits

    def load_hit(self, hit):
        st, cif = search.load_hit(hit)
        name = re.sub(r"\W+", "_", f"{st.formula or hit.formula}_{hit.source}_{hit.ident}")[:60]
        path = self.app.set_structure(st, cif, name)
        return os.path.basename(path)

    def set_zone(self, hkl):
        self.app._zone_chosen([str(int(h)) for h in hkl])
        self.app.readAllFields()

    def bounding_box(self):
        return self.app.boundingBox

    def save_config(self) -> str:
        app = self.app
        path = app._path(app.cfg.configFile or "qstem.qsc")
        app.pushbutton_SaveConfigFile_Callback(path)
        return path

    def start_simulation(self):
        self.app.pushbutton_RunStem3_Callback()

    def stem3(self) -> str:
        from .main import find_stem3
        return find_stem3() or "stem3"

    def work_dir(self) -> str:
        return self.app.cfg.configPath or self.app.work_dir

    def run_script(self, path: str, nomad: bool = False):
        from .windows import LogWindow
        app = self.app
        log = LogWindow(app.desktop, f"python {os.path.basename(path)}")
        env = dict(os.environ)
        nm = getattr(app, "nomad", None) or {}
        if nomad and nm.get("api") and nm.get("token"):           # NOMAD dashboard: this NOMAD, in memory only
            env.setdefault("NOMAD_URL", nm["api"])
            env.setdefault("NOMAD_TOKEN", nm["token"])
        py = sys.executable
        if os.path.basename(py).lower() == "pythonw.exe":
            py = os.path.join(os.path.dirname(py), "python.exe")

        def run():
            try:
                proc = subprocess.Popen([py, path], cwd=os.path.dirname(path), env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, bufsize=1)
                log.set_process(proc)
                for line in proc.stdout:
                    log.append(line)
                log.append(f"\n*** finished (exit code {proc.wait()}) ***\n")
            except Exception as e:  # noqa: BLE001
                log.append(f"\nERROR: {e}\n")
        threading.Thread(target=run, daemon=True).start()


class ChatWindow(PopupWindow):
    kind = "chat"

    def __init__(self, app):
        self.app = app
        self.log_html = W.HTML(layout=W.Layout(width="100%"))
        self.scroll = W.Box([self.log_html], layout=W.Layout(border="1px solid #e3e3e3", padding="6px",
                                                             width="700px"))
        self.show_all = W.Checkbox(value=False, indent=False, description="show the whole conversation",
                                   layout=W.Layout(width="auto"))
        self.show_all.observe(lambda _c: self._render(), names="value")
        self.choices = W.HBox(layout=W.Layout(flex_flow="row wrap", width="700px"))
        self.inp = W.Text(placeholder="type settings, a material, a question or a series, then Enter",
                          continuous_update=False, layout=W.Layout(width="500px"))
        self.inp.observe(self._typed, names="value")
        send = W.Button(description="Send", icon="paper-plane", layout=W.Layout(width="80px"))
        send.on_click(lambda _: self._typed({"new": self.inp.value}))
        restart = W.Button(description="Start over", icon="refresh", layout=W.Layout(width="110px"))
        restart.on_click(lambda _: self._run(lambda: self.bot.start(), clear=True))
        # language model
        self.preset = W.Dropdown(options=list(A.LLM_PRESETS), value="HU LLM (default)", description="Model:",
                                 layout=W.Layout(width="330px"))
        llm = A.LLM()
        self.url = W.Text(value=llm.url, description="Endpoint:", layout=W.Layout(width="620px"))
        self.key = W.Password(value="" if llm.key == A.DEFAULT_LLM_KEY else llm.key, description="API key:",
                              placeholder="not needed for the HU LLM", layout=W.Layout(width="420px"))
        self.model = W.Text(value=llm.model, description="Model name:", layout=W.Layout(width="330px"))
        self.use_llm = W.Checkbox(value=os.environ.get("QSTEM_LLM", "on") != "off", indent=False,
                                  description="use the language model (questions, unusual wording, scripts)")
        test = W.Button(description="Test", icon="plug", layout=W.Layout(width="80px"))
        self.llm_status = W.HTML()
        test.on_click(lambda _: threading.Thread(target=self._test_llm, daemon=True).start())
        self.preset.observe(self._preset, names="value")
        settings = W.VBox([W.HBox([self.preset, self.model]), self.url, W.HBox([self.key, test, self.llm_status]),
                           self.use_llm,
                           W.HTML("<small>The HU LLM needs the network of the HU Berlin (or its VPN). For another "
                                  "OpenAI-compatible model enter its endpoint and API key; the key is kept only "
                                  "while this window is open and is never saved.</small>")])
        acc = W.Accordion(children=[settings])
        acc.set_title(0, "Settings: language model")
        acc.selected_index = None
        self.bot = A.Assistant(AppContext(app), llm=None, log=app.say)
        self.msgs = []
        body = W.VBox([W.HTML("<small>The chatbot fills in the fields of the QSTEM window; you can check and change "
                              "everything there.</small>"), self.scroll, self.choices,
                       W.HBox([self.inp, send, restart]), self.show_all, acc])
        body.add_class("qdlg")
        super().__init__(app.desktop, "QSTEM chatbot", body, width=730)
        self._run(lambda: self.bot.start(), clear=True)

    # ------------------------------------------------------------------ language model settings
    def _preset(self, ch):
        url, model = A.LLM_PRESETS[ch["new"]]
        if url:
            self.url.value = url
        if model:
            self.model.value = model
        if ch["new"] == "HU LLM (default)":
            self.key.value = ""

    def _llm(self):
        if not self.use_llm.value:
            return None
        return A.LLM(url=self.url.value.strip(), key=self.key.value.strip() or A.DEFAULT_LLM_KEY,
                     model=self.model.value.strip())

    def _test_llm(self):
        llm = A.LLM(url=self.url.value.strip(), key=self.key.value.strip() or A.DEFAULT_LLM_KEY,
                    model=self.model.value.strip(), max_tokens=20, timeout=20)
        self.llm_status.value = "<i>…</i>"
        try:
            a = llm.chat("Answer with the single word OK.", "Are you there?")
            self.llm_status.value = f"<span style='color:#0a7d2c'>✔ answers ({html.escape(a[:30])})</span>"
        except A.LLMError as e:
            self.llm_status.value = f"<span style='color:#b00020'>{html.escape(str(e))}</span>"

    # ------------------------------------------------------------------ conversation
    def _typed(self, ch):
        text = str(ch.get("new") or "").strip()
        if not text or getattr(self, "_clearing", False):
            return
        self._clearing = True
        self.inp.value = ""
        self._clearing = False
        self._run(lambda: self.bot.say(text))

    def _run(self, fn, clear=False, wait=False):
        def run():
            llm = self._llm()
            if llm is not None and (self.bot.llm is None or self.bot.llm.url != llm.url or
                                    self.bot.llm.key != llm.key or self.bot.llm.model != llm.model):
                self.bot.llm_ok = None
            self.bot.llm = llm
            self._render(thinking=True)
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.bot._bot(f"Something went wrong: {html.escape(str(e))}")
                self.app.say(traceback.format_exc())
            self.msgs = list(self.bot.history)
            self._render()
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    def _render(self, thinking=False):
        parts = []
        msgs = self.bot.history
        n_last = 7
        if len(msgs) > n_last and not self.show_all.value:     # the latest messages: no scrolling needed
            parts.append(f"<div style='color:#999;font-size:12px'>… {len(msgs) - n_last} earlier message(s)</div>")
            msgs = msgs[-n_last:]
        bubble = "display:inline-block;border-radius:12px;padding:5px 10px;line-height:1.35;"
        for m in msgs:
            if m["role"] == "user":
                parts.append(f"<div style='text-align:right;margin:4px 0'><span style='{bubble}background:#e3f0fb;"
                             f"max-width:75%;text-align:left'>{m['html']}</span></div>")
            else:
                parts.append(f"<div style='margin:4px 0'><span style='{bubble}background:#f4f4f4;max-width:90%'>"
                             f"🤖 {m['html']}</span></div>")
        if thinking:
            parts.append("<div style='color:#999;margin:4px 0'>🤖 …</div>")
        self.log_html.value = "<div style='line-height:1.35'>" + "".join(parts) + "</div>"
        last = self.bot.history[-1] if self.bot.history and not thinking else None
        btns = []
        for label, value in (last or {}).get("choices") or []:
            b = W.Button(description=str(label)[:48], tooltip=str(label), layout=W.Layout(width="auto", margin="2px"))
            b.on_click(lambda _b, v=value, lb=label: self._run(lambda: self.bot.choose(v, lb)))
            btns.append(b)
        self.choices.children = btns
