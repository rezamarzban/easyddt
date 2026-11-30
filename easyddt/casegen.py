"""Write the OpenFOAM case directories that ddtFoam / pddtFoam run on.

Layout produced (mirrors the two tutorials shipped with ddtFoam)::

    <out>/
      Allrun  Allclean
      pddtFoam/   0/  constant/  system/      (stage 1, low-Mach solver)
      ddtFoam/    <t_switch>/ constant/ system/  (stage 2, density-based)
"""
from __future__ import print_function, division

import os
import re
import shutil

from . import EasyDDTError
from .compat import makedirs, write_text, read_text, xrange
from . import polymesh_io

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SPECIES = ["H", "H2", "H2O", "H2O2", "HO2", "N2", "O", "O2", "OH"]

DIMS = {
    "p": "[1 -1 -2 0 0 0 0]", "T": "[0 0 0 1 0 0 0]", "Tu": "[0 0 0 1 0 0 0]",
    "U": "[0 1 -1 0 0 0 0]", "k": "[0 2 -2 0 0 0 0]",
    "epsilon": "[0 2 -3 0 0 0 0]", "omega": "[0 0 -1 0 0 0 0]",
}
ZERO = "[0 0 0 0 0 0 0]"

# initial turbulence levels taken from the two tutorials
TURB = {
    "pddtFoam": {"k": 0.1, "epsilon": 5.3, "omega": 53.0},
    "ddtFoam": {"k": 10.0, "epsilon": 86.0, "omega": 8.6},
}


def _g(x):
    return "%.8g" % x


# ------------------------------------------------------------------ fields
def _wall_bc(field, solver, p):
    if field == "U":
        return "type fixedValue; value uniform (0 0 0);"
    if field == "k":
        return ("type compressible::kqRWallFunction; value uniform %s;"
                % _g(TURB[solver]["k"]))
    if field == "epsilon":
        return ("type compressible::epsilonWallFunction; value uniform %s;"
                % _g(TURB[solver]["epsilon"]))
    if field == "omega":
        return ("type compressible::omegaWallFunction; value uniform %s;"
                % _g(TURB[solver]["omega"]))
    if field == "Tu" and solver == "pddtFoam":
        return "type fixedValue; value uniform %s;" % _g(p.temperature)
    return "type zeroGradient;"


def write_field(path, name, time, internal, patches, solver, p):
    """internal: ('uniform', text) or ('nonuniform', [values])."""
    is_vec = name == "U"
    cls = "volVectorField" if is_vec else "volScalarField"
    out = ["FoamFile\n{\n    version     2.0;\n    format      ascii;\n"
           "    class       %s;\n    location    \"%s\";\n    object      %s;\n}\n\n"
           % (cls, time, name),
           "dimensions      %s;\n\n" % DIMS.get(name, ZERO)]
    kind, val = internal
    if kind == "uniform":
        out.append("internalField   uniform %s;\n\n" % val)
    else:
        out.append("internalField   nonuniform List<%s> %d\n(\n%s\n);\n\n"
                   % ("vector" if is_vec else "scalar", len(val),
                      "\n".join(val)))
    out.append("boundaryField\n{\n")
    for pname, ptype, _, _ in patches:
        if ptype == "empty":
            body = "type empty;"
        elif ptype == "symmetryPlane":
            body = "type symmetryPlane;"
        else:
            body = _wall_bc(name, solver, p)
        out.append("    %s\n    {\n        %s\n    }\n" % (pname, body))
    out.append("}\n")
    write_text(path, "".join(out))


def write_initial_fields(dirpath, time, pm, solver, p, kernel_cells,
                         unburnt, burnt):
    makedirs(dirpath)
    n = pm.n_cells
    ign = set(kernel_cells)

    def uniform(name, text):
        write_field(os.path.join(dirpath, name), name, time,
                    ("uniform", text), pm.patches, solver, p)

    def with_kernel(name, base, kern):
        vals = [(_g(kern) if i in ign else _g(base)) for i in xrange(n)]
        write_field(os.path.join(dirpath, name), name, time,
                    ("nonuniform", vals), pm.patches, solver, p)

    uniform("p", _g(p.pressure))
    uniform("U", "(0 0 0)")
    uniform("Tu", _g(p.temperature))
    uniform("fH", _g(p.fH))
    uniform("Xi", "1")
    uniform("tau", "0")
    for f in ("k", "epsilon", "omega"):
        uniform(f, _g(TURB[solver][f]))
    with_kernel("T", p.temperature, p.ign_T)
    with_kernel("c", 0.0, 1.0)
    for s in SPECIES:
        with_kernel(s, unburnt.get(s, 0.0), burnt.get(s, 0.0))


# ------------------------------------------------------------ dictionaries
def _foam_head(cls, loc, obj):
    return ("FoamFile\n{\n    version     2.0;\n    format      ascii;\n"
            "    class       %s;\n    location    \"%s\";\n    object      %s;\n}\n\n"
            % (cls, loc, obj))


def control_dict(p, solver, start_time, end_time, delta_t):
    if solver == "pddtFoam":
        max_co, max_dt = 0.2, 2e-5
    else:
        max_co, max_dt = 0.3, 2e-5
    return (_foam_head("dictionary", "system", "controlDict") + """\
startFrom           latestTime;

startTime           %(start)s;

stopAt              endTime;

endTime             %(end)s;

deltaT              %(dt)s;

writeControl        adjustableRunTime;

writeInterval       %(wi)s;

purgeWrite          0;

writeFormat         ascii;

writePrecision      8;

writeCompression    uncompressed;

timeFormat          fixed;

timePrecision       9;

adjustTimeStep      yes;

maxCo               %(co)s;

maxDeltaT           %(mdt)s;

runTimeModifiable   yes;
""" % {"start": _g(start_time), "end": _g(end_time), "dt": _g(delta_t),
       "wi": _g(p.write_every), "co": _g(max_co), "mdt": _g(max_dt)})


def initial_dt(pm, solver):
    """Conservative first time step: Co 0.1 on the smallest edge with a
    1000 m/s signal speed, never above the tutorial's value."""
    default = 1e-6 if solver == "pddtFoam" else 2e-7
    if pm.h_min and pm.h_min > 0:
        return min(default, 0.1 * pm.h_min / 1000.0)
    return default


def decompose_dict(n):
    return (_foam_head("dictionary", "system", "decomposeParDict") + """\
numberOfSubdomains %d;

method          scotch;

// ***************************************************************** //
""" % n)


MAP_FIELDS = (_foam_head("dictionary", "system", "mapFieldsDict") + """\
patchMap
(
);

cuttingPatches
(
);
""")


def gravity_file(p):
    return (_foam_head("uniformDimensionedVectorField", "constant", "g") + """\
dimensions      [0 1 -2 0 0 0 0];
value           (%s %s %s);
""" % tuple(_g(x) for x in p.gravity))


def _template(solver, kind, name):
    return read_text(os.path.join(DATA, "templates", solver, kind, name))


def write_static_files(case_dir, solver, p, mixture):
    makedirs(os.path.join(case_dir, "constant"))
    makedirs(os.path.join(case_dir, "system"))
    for name in ("chemistryProperties", "additionalProperties",
                 "RASProperties", "turbulenceProperties",
                 "thermophysicalProperties"):
        text = _template(solver, "constant", name)
        if name == "additionalProperties":
            text = re.sub(r"inviscid\s+\w+\s*;",
                          "inviscid        %s;" % ("on" if p.inviscid else "off"),
                          text)
        write_text(os.path.join(case_dir, "constant", name), text)
    for name in ("fvSchemes", "fvSolution"):
        write_text(os.path.join(case_dir, "system", name),
                   _template(solver, "system", name))
    write_text(os.path.join(case_dir, "constant", "g"), gravity_file(p))
    for name in mixture.mech_files:
        shutil.copyfile(os.path.join(mixture.data_dir, name),
                        os.path.join(case_dir, "constant", name))
    shutil.copyfile(os.path.join(mixture.data_dir, mixture.c_table),
                    os.path.join(case_dir, "constant", "cTable"))
    if solver == "ddtFoam":
        shutil.copyfile(os.path.join(mixture.data_dir, mixture.tign_table),
                        os.path.join(case_dir, "constant", "tignTable"))
    write_text(os.path.join(case_dir, "system", "mapFieldsDict"), MAP_FIELDS)
    if p.n_procs > 1:
        write_text(os.path.join(case_dir, "system", "decomposeParDict"),
                   decompose_dict(p.n_procs))


# ------------------------------------------------------------------ scripts
ALLRUN = """\
#!/bin/bash
# Generated by easyddt.  Needs a working OpenFOAM 2.1.1 environment with
# ddtFoam and pddtFoam compiled (run Allwmake in the ddtFoam sources).
cd "$(dirname "$0")" || exit 1
NPROCS=%(nprocs)d

finished() {   # did the solver reach the end of its run? (last log lines contain "End")
    if tail -n 5 "$1" | grep -q '^End'; then
        echo "easyddt: note: $1 ended normally but the process aborted on exit (ignored)"
        return 0
    fi
    return 1
}

run_solver() {   # $1 = case directory, $2 = solver
    ( cd "$1" || exit 1
      if [ "$NPROCS" -gt 1 ]; then
          decomposePar -force > log.decomposePar 2>&1 || exit 1
          mpirun -np "$NPROCS" "$2" -parallel > "log.$2" 2>&1 || finished "log.$2" || exit 1
          reconstructPar -latestTime > log.reconstructPar 2>&1 || exit 1
      else
          "$2" > "log.$2" 2>&1 || finished "log.$2" || exit 1
      fi )
}
%(body)s
echo "easyddt: finished"
"""

BODY_BOTH = """
echo "easyddt: stage 1/2  pddtFoam (t = 0 .. %(sw)s s)"
run_solver pddtFoam pddtFoam || { echo "pddtFoam failed, see pddtFoam/log.pddtFoam"; exit 1; }

echo "easyddt: mapping t = %(sw)s s from pddtFoam to ddtFoam"
( cd ddtFoam || exit 1
  rm -rf processor*
  mapFields ../pddtFoam -consistent > log.mapFields 2>&1 || \\
  mapFields ../pddtFoam > log.mapFields 2>&1 ) || { echo "mapFields failed, see ddtFoam/log.mapFields"; exit 1; }

echo "easyddt: stage 2/2  ddtFoam (t = %(sw)s .. %(end)s s)"
run_solver ddtFoam ddtFoam || { echo "ddtFoam failed, see ddtFoam/log.ddtFoam"; exit 1; }
"""

BODY_ONE = """
echo "easyddt: running %(solver)s"
run_solver %(solver)s %(solver)s || { echo "%(solver)s failed, see %(solver)s/log.%(solver)s"; exit 1; }
"""

ALLCLEAN = """\
#!/bin/bash
cd "$(dirname "$0")" || exit 1
for d in pddtFoam ddtFoam; do
    [ -d "$d" ] || continue
    ( cd "$d" && rm -rf processor* log.* VTK )
done
echo "easyddt: logs removed (time directories are kept; delete them by hand)"
"""


def _timename(t):
    return "%.9f" % t


def generate(p, pm, outdir, force=False):
    """Create the case under outdir; returns a short report (list of str)."""
    if os.path.exists(outdir) and not force:
        raise EasyDDTError("output directory exists: %s (use --force to "
                           "overwrite)" % outdir)
    report = []

    # ---- ignition kernel (selected in Python from the real cell centres)
    from . import polymesh
    vol, ctr = polymesh.check(pm)
    cx, cy, cz = p.ign_center
    r2 = p.ign_radius ** 2
    if pm.is_2d:     # extruded 2-D mesh: the kernel is a disc, z is ignored
        cz = 0.0
        dist2 = [(c[0] - cx) ** 2 + (c[1] - cy) ** 2 for c in ctr]
    else:
        dist2 = [(c[0] - cx) ** 2 + (c[1] - cy) ** 2 + (c[2] - cz) ** 2
                 for c in ctr]
    kernel = [i for i, d in enumerate(dist2) if d <= r2]
    if not kernel:
        nearest = min(dist2) ** 0.5
        raise EasyDDTError(
            "no cell centre lies inside the ignition sphere (centre %s, radius "
            "%g m). The nearest cell centre is %.4g m away: enlarge 'radius' "
            "or move 'center'. Remember: ignition values are in metres after "
            "'scale' is applied." % (p.ign_center, p.ign_radius, nearest))
    frac = len(kernel) / float(pm.n_cells)
    report.append("ignition kernel: %d cells (%.2f %% of the domain)"
                  % (len(kernel), 100.0 * frac))
    if len(kernel) < (2 if pm.is_2d else 4):
        report.append("WARNING: the kernel is only %d cell(s); such a small "
                      "kernel may quench instead of igniting" % len(kernel))
    if frac > 0.3:
        report.append("WARNING: the kernel fills %.0f %% of the domain"
                      % (100 * frac))

    if os.path.exists(outdir):      # only after every check has passed
        shutil.rmtree(outdir)
    makedirs(outdir)
    mix = p.mixture
    unburnt = mix.unburnt_Y(p.fH)
    burnt = mix.burnt_Y(p.fH, p.pressure, p.temperature)

    stages = []
    if p.solver in ("both", "pddtFoam"):
        stages.append(("pddtFoam", 0.0))
    if p.solver in ("both", "ddtFoam"):
        stages.append(("ddtFoam", p.switch_time if p.solver == "both" else 0.0))

    for solver, t0 in stages:
        cdir = os.path.join(outdir, solver)
        makedirs(cdir)
        polymesh_io.write(pm, cdir)
        write_static_files(cdir, solver, p, mix)
        if solver == "pddtFoam":
            t_end = p.switch_time if p.solver == "both" else p.end_time
        else:
            t_end = p.end_time
        write_text(os.path.join(cdir, "system", "controlDict"),
                   control_dict(p, solver, t0, t_end, initial_dt(pm, solver)))
        tname = _timename(t0)    # fixed 9-decimal format also for t = 0 (timeFormat fixed)
        write_initial_fields(os.path.join(cdir, tname), tname, pm, solver, p,
                             kernel, unburnt, burnt)
        report.append("%s: 0 .. %g s, start directory '%s'"
                      % (solver, t_end, tname))

    if p.solver == "both":
        body = BODY_BOTH % {"sw": _g(p.switch_time), "end": _g(p.end_time)}
    else:
        body = BODY_ONE % {"solver": p.solver}
    for name, text in (("Allrun", ALLRUN % {"nprocs": p.n_procs, "body": body}),
                       ("Allclean", ALLCLEAN)):
        path = os.path.join(outdir, name)
        write_text(path, text)
        os.chmod(path, 0o755)
    return report
