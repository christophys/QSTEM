QSTEM
=====

Multislice simulation of STEM, TEM (HRTEM) and coherent CBED images.

**User manual (PDF):** [docs/QSTEM_User_Manual.pdf](https://raw.githubusercontent.com/christophys/QSTEM/master/docs/QSTEM_User_Manual.pdf)

QSTEM consists of two parts, as it always did:

1. **The QSTEM GUI** sets up a simulation — model, sample tilt, slicing, probe, microscope, detectors — and only
   *writes a configuration file* (`.qsc`).  Alternatively it writes a Python script for
   [abTEM](https://abtem.readthedocs.io) (QSTEM itself does not need abTEM).
2. **stem3** runs the configuration file: `stem3 config.qsc`.  It can run on another computer (cluster), on the
   CPU (all cores) or on a GPU (OpenCL).

Version 3.0 is a refactoring of the original program:

* the GUI was rebuilt in Python with the layout and the behaviour of the original MATLAB GUI (main window,
  aberration dialogs, model properties, virtual goniometer, TEM image formation `imageSim`, model builder
  `qmb`, result viewer `showimage`, 3D model view).  It runs as a standalone web app (`qstem-gui`, Solara),
  in Jupyter or Voila, and as a **NOMAD dashboard**;
* models can be loaded from `.cfg`, `.cif` and `.xyz` files, and searched in **NOMAD**, the **Crystallography
  Open Database (COD)** and the **Materials Project** (menu *Search Structures…*);
* stem3 builds with CMake on Linux, macOS and Windows without external dependencies (FFTW is used if found,
  otherwise the bundled pocketfft), uses OpenMP threads, and runs STEM, TEM and CBED simulations on GPUs through
  OpenCL + VkFFT;
* stem3 reads CIF files directly (`Model file: SrTiO3.cif`);
* results are written as **NeXus/NXem** files (`.nxs`, HDF5) with a default plot (image or wave function) —
  viewable in NOMAD, H5Web, silx, … .  The old `.img` format is still available (`stem3 --img`, or
  `output format: img` in the configuration file) and is read everywhere.

The original MATLAB GUI is kept in [legacy/](legacy/) for reference.

Install
-------

### Installers (Windows, macOS)

* **Windows 10/11 (64 bit):** [QSTEM-Setup-Windows.exe](https://github.com/christophys/QSTEM/releases/latest/download/QSTEM-Setup-Windows.exe)
* **macOS 14 or newer (Apple Silicon and Intel):** [QSTEM-macOS.pkg](https://github.com/christophys/QSTEM/releases/latest/download/QSTEM-macOS.pkg)

Download and double-click.  The installers put QSTEM (GUI, stem3 with GPU support, the manual) into the program
folder, add QSTEM to the start menu (Launchpad) and optionally to the desktop, put stem3 on the `PATH` and create
the working folder `Documents/QSTEM` with the examples (and, on Windows, the examples of an earlier QSTEM 2
installation).  The QSTEM icon opens the GUI in the web browser; a small QSTEM window shows the address and stops
QSTEM when it is closed.  The installers are not signed yet: Windows asks to confirm (*More info* → *Run
anyway*), macOS to allow the package (*System Settings* → *Privacy & Security* → *Open Anyway*).  How they are
built: [packaging/](packaging/).

### GUI and Python tools

```bash
pip install "qstem @ git+https://github.com/christophys/QSTEM"
qstem-gui my_simulations          # opens the GUI in the browser (http://localhost:8765)
```

Optional extras: `qstem[images]` (background images in the model builder), `qstem[structures]` (pymatgen for
Materials Project cells).  In Jupyter: `from qstem.gui import QstemApp; QstemApp("my_simulations").ui`.

For the Materials Project search, get an API key at <https://materialsproject.org/api> and enter it in the search
window or set `MP_API_KEY`.

**Chatbot** (menu bar): set up a simulation in a conversation.  Type what you want, several things at once
(*SrTiO3 [110], 20 nm thick, STEM at 300 kV, 25 mrad, HAADF and ABF, 30 TDS runs*), or click the prepared
choices of each step; the chatbot fills in the fields of the main window.  Rules do most of it without a language
model: the structure is searched in COD and the central NOMAD (same stoichiometry first), the box is cut from the
crystal tilted to the zone axis, probe sampling is made fine enough for the detectors, the scan window is set.
Series of simulations (*tilt series from -60 to 60 in steps of 2*, *defocus series -20:4:20*, thickness,
voltage, convergence; *tomographic tilt series of diffraction patterns*) become a Python script from a template,
with the results kept in the working folder or uploaded to NOMAD (`NOMAD_URL`, `NOMAD_TOKEN`; set by the NOMAD
dashboard).  A language model is used only for questions, unusual wording and more complex scripts: by default the
HU LLM (as in EMingest; HU network or VPN), or any OpenAI-compatible model with its API key (entered in the chat
settings, kept in memory only; or `QSTEM_LLM_URL`, `QSTEM_LLM_KEY`, `QSTEM_LLM_MODEL`).

**Search Structures** searches the central NOMAD (`https://nomad-lab.eu/prod/v1/staging/api/v1`, more CIF files
than a local Oasis; `QSTEM_NOMAD_SEARCH_API` changes it), the COD, the Materials Project and the CIF files of your
own NOMAD uploads.  **Model Properties** (port of the MATLAB dialog): projected charge (with the total charge), Z,
Z², (Z·DW)², mean inner potential of neutral and charged atoms, occupancy, average Z and the inelastic mean free
path (Malis formula, with energy and collection angle), maps saved as `.nxs`/`.img`; displacement maps of one
element relative to its neighbours of another, exported as a table.

*Start Simulation* saves the configuration and opens a pop-up with two ways to run it:

* **a) on this computer**: *Run in a terminal window* opens a terminal (Windows: `cmd`, macOS: Terminal, Linux:
  the default terminal emulator) with `stem3 config.qsc` in the folder of the configuration; *Run here* shows
  the output of stem3 in a window of the GUI.
* **b) on a remote HPC server** (SLURM, over SSH; `pip install "qstem[hpc]"`, which adds
  [EMingest](https://github.com/christophys/EMingest) and paramiko): enter the login node, user name, password
  (and one-time code) and the SLURM settings (partition, GPU, account, modules, e-mail).  The configuration and
  the model file are sent to `~/qstem_jobs/<job>`, stem3 is built there from this repository if it is not on the
  `PATH`, and the job is submitted with `sbatch`.  *queue and log*, *cancel the job*, *fetch the results*
  (into the folder of the configuration) and *delete data of the job* (only after all files were fetched
  unchanged, compared by SHA-256).  Or *make the start command* and run it in a terminal on your computer with
  your own ssh key.  Password and one-time code are used for the login only and never stored; the servers and
  SLURM settings are remembered in the browser.

### stem3

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j
ctest --test-dir build -C Release      # regression test against the C version 2.22 of stem3
```

Options (all `AUTO` by default): `-DQSTEM_FFT=FFTW|POCKETFFT`, `-DQSTEM_OPENCL=ON|OFF` (GPU),
`-DQSTEM_HDF5=ON|OFF` (NeXus output), `-DQSTEM_OPENMP=ON|OFF`.  Dependencies on Ubuntu:
`apt install cmake g++ libfftw3-dev libhdf5-dev ocl-icd-opencl-dev`; macOS: `brew install cmake hdf5 libomp`;
Windows: Visual Studio + `vcpkg install hdf5`.  The GUI finds stem3 in `build/bin`, on the `PATH`, or through
the environment variable `QSTEM_STEM3`.

```
stem3 [options] config.qsc
  --gpu | --cpu          use an OpenCL GPU (default: auto) / only the CPU
  --gpu-device P:D       OpenCL platform P, device D (see --list-devices)
  --gpu-batch N          probe positions propagated at once on the GPU
  --threads N            number of CPU threads
  --nxs | --img          output format (default: .nxs)
```

Configuration keys of QSTEM 3 besides those of 2.22 (GUI: Advanced Settings):

```
incident wave: "probe.img"   % complex wave (.img or .nxs) of the size of the probe array (nx x ny): replaces
                             % the probe in STEM and CBED (its centre pixel nx/2, ny/2 is moved to each probe
                             % position) and the plane wave in TEM; normalized like the probe
scan mask: "mask.txt"        % STEM: text file with scan_y_pixels rows of scan_x_pixels values 0 or 1; only the
                             % pixels marked 1 are computed, the others are 0 in the images ('#' starts a comment)
write TDS trajectory: yes    % the displaced atoms of every TDS run as <model>_TDS_<run>.cfg
```

`incident wave:` and `scan mask:` take up ideas of the QSTEM repository after 2013 (`wavename:`, R. McLeod,
2014; `maskname:`, C. Kramberger, 2017; both names are also read).  A measured or shaped probe (vortex beam,
a wave from a holography set-up) can be used this way; the wave file can be an exit wave or probe written by
stem3 (`wave_probe.img` with save level 3 in CBED mode).  The GUI reads models in Kirkland's XYZ format
(title, cell, `Z x y z occupancy wobble`, `-1`; B = 8π² wobble²) as well as standard XYZ files, and writes
them as `<name>_xyz.cfg` for stem3.

### Results compared with the C version 2.22

stem3 3.0 gives the same results as the C version 2.22 of stem3 (`legacy/stem3_c_2.22`, April 2013), which was
tested most rigorously, to single-precision rounding: STEM images, diffraction patterns, exit waves,
Pendellösung data, with and without tilts, aberrations, sub-slabs and thermal diffuse scattering
(`tests/stem3/run_regression.py`; set the environment variable `QSTEM_SEED` for reproducible thermal
displacements).  Intentional differences:

* the thickness in the file headers is the thickness after the last slice (2.22: one slice less);
* diffraction patterns have the pixel size 1/(N·Δx) in their headers (2.22: Δx or 1/a, depending on the file);
* if the total number of slices is not a multiple of *slices between outputs*, the final thickness is written
  to its own files (`detector1.img`, `diff_N.img`); 2.22 averaged it into the last intermediate result;
* |ψ|² of the exit wave in TEM mode is `waveIntensity.img` or `waveIntensity.nxs`, depending on the output
  format (as in 2.30; 2.22: `image.img`);
* the STEM diffraction patterns contain no detector shadow (2.22 marked the detector areas in `diff_*.img`);
* *Tilt back* multiplies `wave.img` by the correct phase (2.22 multiplied real and imaginary part separately);
* box mode (`Cube:`) with an offset (`xOffset`, `yOffset`, `zOffset`) finds all unit cells that reach into the
  box (2.22 applied the offset after rotating the corners of the cube and could miss atoms);
* a model file in another folder (`filename: models/SrTiO3.v2.cfg`) gives the potential slices
  `SrTiO3.v2_<n>.img` in the output folder (2.22 kept the folder on Linux and macOS and cut the name at the first
  dot; fix from the QSTEM repository, R. McLeod, 2015);
* the 2D potential (`potential3D: no`) no longer contains NaN (2.22 read outside the atom potential box);
* bugs of the later C++ version 2.30 are fixed: no averaging of STEM images over TDS runs, crashes in TEM and
  CBED mode, corrupted averaged CBED patterns with TDS, atom configuration files written in every TDS run,
  file names longer than 32 characters;
* new: GPU support, CIF input, NeXus/NXem output, multi-threading that gives the same result as one thread,
  incident wave and STEM scan mask (see above);
* new: `write TDS trajectory: yes` (GUI: Advanced Settings) writes the displaced atoms of every TDS run as
  `<model>_TDS_<run>.cfg` into the output folder.

### abTEM scripts

*Export abTEM Script…* in the GUI, or `qstem-abtem config.qsc`, writes a self-contained script
(`config_abtem.py`) that builds the same model and runs the same simulation with abTEM
(`pip install abtem; python config_abtem.py`); its results are written as NXem `.nxs` files, too.

### NOMAD

`pip install "qstem[nomad]"` into the NOMAD (Oasis) environment adds the dashboard *QSTEM image simulation*
(entry point `qstem_dashboard`).  Each session works in its own folder; files are exchanged with the user's
computer by upload/download, and the structure search uses the NOMAD login of the user.

Repository
----------

| Folder | Content |
| --- | --- |
| `stem3/`, `libs/` | the simulation program (C++17) |
| `gbmaker/`, `qscRg12/` | model tools (grain boundaries, QSC AutoScript) |
| `src/qstem/` | Python package: configuration files, structures (CFG/CIF/XYZ), image I/O (.img/.nxs), structure search, abTEM scripts, GUI |
| `src/qstem_nomad/` | NOMAD plugin (dashboard) |
| `tests/` | regression tests of stem3 (`tests/stem3`), tests of the Python package (`tests/python`) |
| `third_party/` | pocketfft, VkFFT |
| `legacy/` | the original MATLAB GUI, the C version 2.22 of stem3 |
| `docs/` | user manual |

License
-------

QSTEM is GPL software (GPL-3.0, see [License.txt](License.txt)).  Bundled: pocketfft (BSD-3), VkFFT (MIT).
