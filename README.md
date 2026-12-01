# easyddt

Generate a ready-to-run **ddtFoam** case (OpenFOAM deflagration-to-detonation
solver) from **one parameter file and one Gmsh mesh**.
Pure Python **2.7**, standard library only, no OpenFOAM needed to *generate* the case.

```
mycase/
  case.py     # one page of parameters
  mesh.msh    # your Gmsh mesh (ASCII, MSH 2.2 or 4.1)
```

```python
# case.py
mesh = "mesh.msh"
scale = 0.001                 # mm -> m
pressure = 101325
temperature = 300
mixture = "H2-air"            # only mixtures that have lookup tables
ignition = dict(center=(0, 0, 0), radius=0.002, T=2500)   # metres
end_time = 1e-3
write_every = 1e-5
```

```
python bin/easyddt mycase          # -> mycase/foam/
cd mycase/foam && ./Allrun         # needs OpenFOAM 2.1.1 + compiled ddtFoam/pddtFoam
```
`easyddt mycase --info` only checks the mesh and prints a summary.

## What is generated
`foam/pddtFoam` (low-Mach stage from t = 0) and `foam/ddtFoam` (density-based stage,
restarted from `switch_time`), mirroring the two ddtFoam tutorials, plus `Allrun`
(pddtFoam -> mapFields -> ddtFoam). A completely quiescent start cannot be run with
ddtFoam alone (see ddtFoam's readme), hence the two stages; `solver = "ddtFoam"` or
`"pddtFoam"` selects one stage only.

The mesh is converted to `constant/polyMesh` in Python: tets, hexes, prisms and
pyramids; patch names come from Gmsh *physical groups* (`empty*`/`frontAndBack` ->
empty, `sym*` -> symmetryPlane, everything else, incl. unnamed faces -> wall;
override with `boundaries = {"name": "wall"|"symmetry"|"empty"}`).
A pure 2-D mesh (only triangles/quads + named lines) is extruded to one cell with an
`empty` front/back patch.

## Parameters
Required: `mesh, pressure, temperature, mixture, ignition, end_time, write_every`.
Optional: `scale` (1), `phi` or `x_H2` (default stoichiometric), `solver` ("both"),
`switch_time` (default ~2/3 of end_time, multiple of `write_every`), `gravity`,
`inviscid`, `boundaries`, `thickness` (2-D extrusion, m), `n_procs`.
The file is parsed, not executed: only literals, arithmetic, `dict(...)` and
`_private` helper variables are allowed.

## Run with the ddtfoam container (podman)
Generate the case with Python 3 (or 2.7), run the solvers inside the image:

```
podman pull ghcr.io/rezamarzban/ddtfoam:latest
mkdir -p $HOME/work && cd $HOME/work
git clone https://github.com/rezamarzban/easyddt
mkdir mycase && cp easyddt/examples/channel2d/* mycase/
python3 easyddt/bin/easyddt mycase --info      # check the mesh only
python3 easyddt/bin/easyddt mycase             # writes mycase/foam/

podman run -it --rm -v $HOME/work:/work ghcr.io/rezamarzban/ddtfoam:latest
cd /work/mycase/foam && ./Allrun               # logs: pddtFoam/log.pddtFoam, ddtFoam/log.ddtFoam
```
Regenerate with `rm -rf mycase/foam` first; do not rename time directories by hand. For ParaView run
`foamToVTK` in `foam/ddtFoam`.

Known issue (aarch64 container): `pddtFoam`/`ddtFoam` abort *after* the run, at process exit
("corrupted size vs. prev_size"). The debug workflow showed this is independent of the image (slim and dev behave
identically) and of the case (`pddtFoam -help` aborts too; `simpleFoam -help` does not). valgrind reports only
exit-time errors (a `Foam::word` destroyed twice from `__cxa_finalize`); the run itself has no invalid memory
accesses. `Allrun` therefore treats a run as successful when the log ends with `End`/`End of run.`, prints a note,
and continues; a crash before that is still reported as a failure. See `KNOWN_ISSUES.md` (all probable ddtFoam bugs) and `debug/README.md`.

## Debugging on GitHub Actions
`.github/workflows/tests.yml` runs the unit tests on every push. `.github/workflows/debug-variants` (manual) runs the
pipeline on several container images and compares the results automatically; see `debug/README.md`.

## Mixtures
The supported family is **H2-air at any composition**: give `phi` (equivalence ratio, about 0.03-3.3) or
`x_H2` (H2 mole fraction, 0.01-0.60), with p 1e4-1e7 Pa and T 250-1590 K. These limits come from the
`cTable`/`tignTable` files shipped with ddtFoam and are checked before anything is written.

Every other mixture is rejected with a clear message. This is deliberate: ddtFoam's sources hard-code the
species H2/O2/N2, the fresh-gas thermo (`unburnedThermo`) and an H2/air laminar flame speed correlation
(`compute_sL.H`), so other fuels or oxidizers would need changes in the solver itself, not just new tables.

The ignition kernel is initialised with c = 1, the user temperature `T` and the burnt composition
interpolated from `cTable`.

## Status
Case generation and mesh conversion are covered by unit tests (standard library only). A full run of the
generated case with OpenFOAM 2.1.1 and compiled ddtFoam/pddtFoam has to be confirmed on your machine.

## Tests
`python -m unittest discover -s tests` and `python tools/check_py27.py`
(static Python-2.7 syntax guard). See `NOTICE.md` for data provenance/licence.
