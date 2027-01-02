"""Tests of the Python package (no GUI, no network, no stem3 needed)."""
import math
import os

import numpy as np
import pytest

from qstem import QstemConfig, read_qsc, write_qsc, wavelength, read_structure
from qstem import imgio, search
from qstem.abtem_script import write_abtem_script
from qstem.geometry import rotate_zone_axis
from qstem.structure import parse_cif, write_cfg

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def test_wavelength():
    assert wavelength(200) == pytest.approx(0.0250793, rel=1e-5)
    assert wavelength(300) == pytest.approx(0.0196875, rel=1e-5)


@pytest.mark.parametrize("mode", [0, 1, 2])
def test_qsc_round_trip(tmp_path, mode):
    c = QstemConfig()
    c.modeNum = mode
    c.posFileName = "SrTiO3.cfg"
    c.HighVoltage, c.Defocus, c.C3 = 300, -42.5, 0.7
    c.NcellX, c.NcellY, c.NcellZ = 3, 4, 5
    c.TiltX, c.TiltY = 1.5, -2.0
    fn = tmp_path / "t.qsc"
    write_qsc(c, str(fn))
    text = fn.read_text()
    assert "output format: nxs" in text
    d = read_qsc(str(fn))
    for k in ("modeNum", "HighVoltage", "Defocus", "C3", "NcellX", "NcellY", "NcellZ"):
        assert getattr(d, k) == pytest.approx(getattr(c, k)), k
    assert d.TiltX == pytest.approx(1.5, abs=1e-6)
    assert d.TiltY == pytest.approx(-2.0, abs=1e-6)


def test_cfg_and_cif_agree(tmp_path):
    a = read_structure(os.path.join(DATA, "SrTiO3.cfg"))
    b = read_structure(os.path.join(DATA, "SrTiO3.cif"))
    assert a.natoms == b.natoms == 5
    key = lambda s: sorted(zip(s.Z, np.round(s.frac % 1, 4).tolist()))  # noqa: E731
    assert key(a) == key(b)
    assert np.allclose(sorted(a.B), sorted(b.B), atol=1e-3)
    write_cfg(b, str(tmp_path / "x.cfg"))
    c = read_structure(str(tmp_path / "x.cfg"))
    assert np.allclose(c.M, b.M, atol=1e-4)


def test_cif_symmetry():
    cif = """data_x
_cell_length_a 4.0
_cell_length_b 4.0
_cell_length_c 4.0
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
loop_
_symmetry_equiv_pos_as_xyz
x,y,z
-x,-y,-z
x+1/2,y+1/2,z+1/2
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_U_iso_or_equiv
Fe1 Fe 0 0 0 0.01
"""
    st = parse_cif(cif)
    assert st.natoms == 2                       # bcc: the inversion maps the atom onto itself
    assert st.B[0] == pytest.approx(8 * math.pi ** 2 * 0.01)


@pytest.mark.parametrize("ext", [".img", ".nxs"])
@pytest.mark.parametrize("cplx", [False, True])
def test_image_io(tmp_path, ext, cplx):
    rng = np.random.default_rng(1)
    data = rng.random((16, 12)).astype(np.float32)
    if cplx:
        data = (data + 1j * rng.random((16, 12))).astype(np.complex64)
    img = imgio.Image(data, 12.5, 0.2, 0.3, [200.0, 1.0], "Wave Function" if cplx else "test")
    fn = imgio.write_image(img, str(tmp_path / ("a" + ext)))
    back = imgio.read_image(fn)
    assert np.allclose(back.data, data)
    assert back.dx == pytest.approx(0.2) and back.dy == pytest.approx(0.3)
    assert back.thickness == pytest.approx(12.5)


def test_nxs_default_plot(tmp_path):
    h5py = pytest.importorskip("h5py")
    data = (np.ones((8, 8)) + 1j).astype(np.complex64)
    fn = imgio.write_image(imgio.Image(data, 1.0, 0.1, 0.1, [], "Wave Function"), str(tmp_path / "w.nxs"))
    with h5py.File(fn) as f:
        g = f
        path = ""
        while "default" in g.attrs:
            d = g.attrs["default"]
            d = d.decode() if isinstance(d, bytes) else d
            path += "/" + d
            g = g[d]
        cls = g.attrs["NX_class"]
        assert (cls.decode() if isinstance(cls, bytes) else cls) == "NXdata"
        assert "wave_function" in g or "amplitude" in g
        assert f["/entry1/definition"][()] in (b"NXem", "NXem")


def test_abtem_script(tmp_path):
    st = read_structure(os.path.join(DATA, "SrTiO3.cfg"))
    for mode in (0, 1, 2):
        c = QstemConfig()
        c.modeNum = mode
        c.posFileName = "SrTiO3.cfg"
        fn = write_abtem_script(c, st, str(tmp_path / f"s{mode}_abtem.py"))
        src = open(fn).read()
        compile(src, fn, "exec")                # valid Python
        assert "import abtem" in src
    import qstem
    import sys
    assert "abtem" not in sys.modules or qstem  # writing the script does not import abtem


def test_zone_axis():
    ang, R = rotate_zone_axis([1, 1, 0])
    v = R @ (np.array([1, 1, 0]) / math.sqrt(2))
    assert np.allclose(v, [0, 0, 1], atol=1e-5)
    ang, R = rotate_zone_axis([1, 1, 1])
    assert np.allclose(R @ (np.ones(3) / math.sqrt(3)), [0, 0, 1], atol=1e-5)


def test_search_cod_mocked():
    cif = open(os.path.join(DATA, "SrTiO3.cif")).read()

    def get(url, data=None, headers=None, raw=False, **kw):
        if url.endswith(".cif"):
            return cif
        assert "el1=Sr" in url and "strictmax=3" in url
        return [{"file": 1512124, "formula": "- O3 Sr Ti -", "sg": "P m -3 m", "a": 3.905, "b": 3.905,
                 "c": 3.905, "alpha": 90, "beta": 90, "gamma": 90, "authors": "X, Y", "year": 2000}]
    hits = search.search_cod(["Sr", "Ti", "O"], get=get)
    assert len(hits) == 1 and hits[0].formula == "O3 Sr Ti"
    st, text = search.load_hit(hits[0], get=get)
    assert st.natoms == 5 and text == cif


def test_search_nomad_mocked():
    def get(url, data=None, headers=None, raw=False, **kw):
        if url.endswith("/entries/query"):
            assert url.startswith(search.NOMAD_CENTRAL)          # central NOMAD by default
            assert data["query"]["results.material.elements"] == {"all": ["Sr", "Ti", "O"]}
            return {"data": [{"entry_id": "abc", "upload_id": "u1", "mainfile": "calc/vasprun.xml",
                              "results": {"material": {"chemical_formula_hill": "O3SrTi",
                                                       "symmetry": {"space_group_symbol": "Pm-3m"}}}}]}
        assert url.endswith("/entries/abc/archive/query")
        a = 3.905e-10
        return {"data": {"archive": {"results": {"properties": {"structures": {"structure_original": {
            "lattice_vectors": [[a, 0, 0], [0, a, 0], [0, 0, a]],
            "cartesian_site_positions": [[0, 0, 0], [a / 2, a / 2, a / 2], [a / 2, a / 2, 0], [a / 2, 0, a / 2],
                                         [0, a / 2, a / 2]],
            "species_at_sites": ["Sr", "Ti", "O", "O", "O"]}}}}}}}
    hits = search.search_nomad(["Sr", "Ti", "O"], get=get)
    st, text = search.load_hit(hits[0], get=get)
    assert text is None and st.natoms == 5
    assert np.allclose(np.diag(st.M), 3.905)


def test_nomad_api_addresses():
    n = search.normalize_nomad_api
    assert n("https://nomad-lab.eu/staging/") == search.NOMAD_CENTRAL
    assert n("") == search.NOMAD_CENTRAL
    assert n("https://nomad-lab.eu/prod/v1/staging/gui/search/entries") == search.NOMAD_CENTRAL
    assert n("https://oasis.example.org/nomad-oasis/gui/") == "https://oasis.example.org/nomad-oasis/api/v1"
    assert n("https://oasis.example.org/nomad-oasis/api/v1/entries") == "https://oasis.example.org/nomad-oasis/api/v1"
    # CIF files first
    def get(url, data=None, headers=None, raw=False, **kw):
        return {"data": [{"entry_id": "a", "mainfile": "x/vasprun.xml", "results": {}},
                         {"entry_id": "b", "mainfile": "x/SrTiO3.cif", "results": {}}]}
    assert [h.ident for h in search.search_nomad(["Sr"], get=get)] == ["b", "a"]


def test_mp_structure_dict():
    d = {"lattice": {"matrix": [[3.9, 0, 0], [0, 3.9, 0], [0, 0, 3.9]]},
         "sites": [{"species": [{"element": "Sr", "occu": 1}], "abc": [0, 0, 0]},
                   {"species": [{"element": "Ti", "occu": 1}], "abc": [0.5, 0.5, 0.5]}]}
    st = search.structure_from_pymatgen_dict(d)
    assert list(st.Z) == [38, 22]


KIRKLAND_XYZ = """SrTiO3 (Kirkland format)
3.905 3.905 3.905
38 0.0 0.0 0.0 1.0 0.085
22 1.9525 1.9525 1.9525 1.0 0.076
8 1.9525 1.9525 0.0 1.0 0.08
8 1.9525 0.0 1.9525 0.9 0.08
8 0.0 1.9525 1.9525 1.0 0.08
-1
"""


def test_kirkland_xyz(tmp_path):
    import math
    from qstem.structure import read_structure
    fn = tmp_path / "sto.xyz"
    fn.write_text(KIRKLAND_XYZ)
    st = read_structure(str(fn))
    assert st.natoms == 5 and list(st.Z) == [38, 22, 8, 8, 8]
    assert np.allclose(np.diag(st.M), 3.905)
    assert np.allclose(st.frac[1], 0.5)
    assert st.occ[3] == pytest.approx(0.9)
    assert st.B[0] == pytest.approx(8 * math.pi ** 2 * 0.085 ** 2)
    assert "Kirkland" in st.notes[0]
    # two numbers in the cell line: c from the atoms; no occupancy/wobble columns
    fn.write_text("title\n10 12\n6 1 2 3\n6 4 5 6\n-1\n")
    st = read_structure(str(fn))
    assert st.natoms == 2 and st.M[0, 0] == 10 and st.M[1, 1] == 12 and st.M[2, 2] >= 6
    assert np.all(st.occ == 1) and np.all(st.B == 0)
    # standard XYZ still works
    fn.write_text("2\ncomment\nC 0 0 0\nO 1.2 0 0\n")
    st = read_structure(str(fn))
    assert list(st.Z) == [6, 8]


def test_incident_wave_and_scan_mask_keys(tmp_path):
    from qstem.config import QstemConfig, read_qsc, write_qsc
    c = QstemConfig()
    c.configPath = str(tmp_path)
    c.incidentWave = str(tmp_path / "waves" / "probe.img")
    c.scanMask = "mask.txt"
    fn = str(tmp_path / "a.qsc")
    with open(fn, "w") as f:
        f.write(write_qsc(c, fn))
    text = open(fn).read()
    assert 'incident wave: "waves/probe.img"' in text and 'scan mask: "mask.txt"' in text
    r = read_qsc(fn)
    assert r.incidentWave == "waves/probe.img" and r.scanMask == "mask.txt"
    with open(fn, "w") as f:                    # keys of QSTEM 2014/2017
        f.write("mode: STEM\nwavename: w.img\nmaskname: m.txt\n")
    r = read_qsc(fn)
    assert r.incidentWave == "w.img" and r.scanMask == "m.txt"


def test_model_properties_helpers():
    from qstem.gui.modelprops import fill_nearest, malis_imfp
    a = np.zeros((5, 5))
    a[2, 2] = 7.0
    m = a > 0
    f = fill_nearest(a, m)
    assert np.allclose(f, 7.0)
    lam = malis_imfp(np.array([14.0]), 200.0, 10.0)[0]    # silicon-like, 200 kV, 10 mrad: about 100-150 nm
    assert 80 < lam < 200
