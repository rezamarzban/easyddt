"""Command line interface:  easyddt CASE [-o OUTDIR] [--force] [--info]"""
from __future__ import print_function, division

import argparse
import os
import sys
import time

from . import EasyDDTError, __version__
from . import params, gmsh, polymesh, polymesh_io, casegen, mixtures


def build_parser():
    ap = argparse.ArgumentParser(
        prog="easyddt",
        description="Create a ready-to-run ddtFoam case from one parameter "
                    "file (case.py) and one Gmsh mesh.")
    ap.add_argument("case", help="case directory (containing case.py) or the "
                                 "path of a parameter file")
    ap.add_argument("-o", "--output", help="output directory "
                                           "(default: <case dir>/foam)")
    ap.add_argument("-f", "--force", action="store_true",
                    help="overwrite an existing output directory")
    ap.add_argument("-n", "--info", action="store_true",
                    help="read and check everything, print a summary, write "
                         "nothing")
    ap.add_argument("--version", action="version",
                    version="easyddt " + __version__)
    return ap


def run(argv=None):
    args = build_parser().parse_args(argv)
    p = params.load(args.case)
    out = args.output or os.path.join(p.case_dir, "foam")

    t0 = time.time()
    print("easyddt %s" % __version__)
    print("mixture   : %s  x_H2 = %.4f  (fH = %.5f)  p = %g Pa  T = %g K"
          % (p.mixture.name, p.x_H2, p.fH, p.pressure, p.temperature))
    print("mesh      : %s  (scale %g)" % (p.mesh_path, p.scale))
    gm = gmsh.read(p.mesh_path)
    pm = polymesh.build(gm, p.scale, p.thickness, p.boundaries)
    polymesh.check(pm)
    xs = [q[0] for q in pm.points]
    ys = [q[1] for q in pm.points]
    zs = [q[2] for q in pm.points]
    print("            %d cells, %d points, %d faces (%d internal)%s"
          % (pm.n_cells, len(pm.points), len(pm.faces), len(pm.neighbour),
             ", 2-D (extruded, 'empty' front/back)" if pm.is_2d else ""))
    print("            bounding box [m]: x %.4g..%.4g  y %.4g..%.4g  z %.4g..%.4g"
          % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
    for name, typ, start, n in pm.patches:
        print("            patch %-16s %-14s %d faces" % (name, typ, n))
    for note in pm.notes:
        print("            " + note)
    problems = polymesh_io.verify(pm)
    if problems:
        raise EasyDDTError("internal polyMesh check failed: " + "; ".join(problems))

    if args.info:
        print("(--info: nothing written)")
        return 0
    report = casegen.generate(p, pm, out, args.force)
    for line in report:
        print(line)
    print("written to %s  (%.1f s)" % (out, time.time() - t0))
    print("next: cd %s && ./Allrun" % out)
    return 0


def main(argv=None):
    try:
        return run(argv)
    except EasyDDTError as e:
        print("easyddt: error: %s" % e, file=sys.stderr)
        return 2
