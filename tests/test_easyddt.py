# -*- coding: utf-8 -*-
"""Unit tests (standard library only; run: python -m unittest discover tests)."""
from __future__ import print_function, division

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import meshgen                                    # noqa: E402
from easyddt import (EasyDDTError, params, mixtures, gmsh, polymesh,  # noqa
                     polymesh_io, casegen, cli)


def _read(path):
    with open(path) as fh:
        return fh.read()


def _write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


class TmpDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="easyddt_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *a):
        return os.path.join(self.tmp, *a)

    def write_case(self, text, mesh_writer=None):
        with open(self.path("case.py"), "w") as f:
            f.write(text)
        return self.path("case.py")


# ----------------------------------------------------------------- mixtures
class TestMixture(unittest.TestCase):
    def setUp(self):
        self.m = mixtures.get("H2-air")

    def test_stoichiometric_matches_solver_constant(self):
        x = self.m.x_from_phi(1.0)
        self.assertAlmostEqual(x, 0.2958, places=3)
        # tutorial: fStoich = 0.028511
        self.assertAlmostEqual(self.m.fh_from_x(x), 0.028511, places=5)

    def test_tutorial_fH(self):
        self.assertAlmostEqual(self.m.fh_from_x(0.30), 0.02908, places=5)
        self.assertAlmostEqual(self.m.fh_from_x(0.121), 0.00949, places=4)

    def test_unburnt_sums_to_one(self):
        y = self.m.unburnt_Y(0.02908)
        self.assertAlmostEqual(sum(y.values()), 1.0, places=12)
        self.assertAlmostEqual(y["O2"], 0.22617, places=4)  # tutorial value

    def test_burnt_from_table(self):
        y = self.m.burnt_Y(0.02908, 1.01325e5, 293.0)
        self.assertAlmostEqual(sum(y.values()), 1.0, places=9)
        self.assertTrue(0.23 < y["H2O"] < 0.27)
        self.assertTrue(all(v >= 0 for v in y.values()))

    def test_range_errors(self):
        with self.assertRaises(EasyDDTError):
            self.m.check_state(0.7, 1e5, 300)
        with self.assertRaises(EasyDDTError):
            self.m.check_state(0.3, 1e3, 300)
        with self.assertRaises(EasyDDTError):
            self.m.check_state(0.3, 1e5, 2000)

    def test_unknown_mixture(self):
        with self.assertRaises(EasyDDTError) as cm:
            mixtures.get("CH4-air")
        self.assertIn("tables", str(cm.exception))


# ------------------------------------------------------------------ params
BASE = """
mesh = "mesh.msh"
scale = 0.001
pressure = 101325
temperature = 300
mixture = "H2-air"
ignition = dict(center=(0, 0, 0), radius=0.002, T=2500)
end_time = 1e-3
write_every = 1e-5
"""


class TestParams(TmpDirTest):
    def load(self, text):
        _write(self.path("mesh.msh"), "x")
        self.write_case(text)
        return params.load(self.path("case.py"))

    def test_example_from_the_task(self):
        p = self.load(BASE)
        self.assertEqual(p.solver, "both")
        self.assertAlmostEqual(p.end_time, 1e-3)
        self.assertAlmostEqual(p.x_H2, 0.2958, places=3)   # stoichiometric
        self.assertAlmostEqual(p.switch_time, 6.7e-4, places=9)
        self.assertEqual(p.ign_center, (0.0, 0.0, 0.0))

    def test_phi_and_x(self):
        self.assertAlmostEqual(self.load(BASE + "phi = 0.5\n").x_H2,
                               0.17, places=2)
        self.assertAlmostEqual(self.load(BASE + "x_H2 = 0.4\n").x_H2, 0.4)
        with self.assertRaises(EasyDDTError):
            self.load(BASE + "phi = 1\nx_H2 = 0.3\n")

    def test_no_code_execution(self):
        for evil in ("x = __import__('os').getcwd()\n",
                     "import os\n",
                     "mesh = _read('/etc/passwd')\n",
                     "y = [i for i in range(3)]\n"):
            with self.assertRaises(EasyDDTError):
                self.load(BASE + evil)

    def test_arithmetic_and_names(self):
        p = self.load(BASE.replace("end_time = 1e-3", "_L = 2e-3\nend_time = _L / 2"))
        self.assertAlmostEqual(p.end_time, 1e-3)

    def test_unknown_parameter_has_hint(self):
        with self.assertRaises(EasyDDTError) as cm:
            self.load(BASE + "presure = 1\n")
        self.assertIn("pressure", str(cm.exception))

    def test_missing_and_bad_values(self):
        with self.assertRaises(EasyDDTError):
            self.load(BASE.replace('pressure = 101325\n', ''))
        with self.assertRaises(EasyDDTError):
            self.load(BASE.replace("end_time = 1e-3", "end_time = -1"))
        with self.assertRaises(EasyDDTError):
            self.load(BASE.replace("T=2500", "T=50"))
        with self.assertRaises(EasyDDTError):
            self.load(BASE + "solver = 'both'\nswitch_time = 2e-3\n")


# -------------------------------------------------------------------- mesh
class MeshBuildMixin(object):
    def convert(self, nodes, els, names, version=2, scale=1.0, **kw):
        path = self.path("m.msh")
        (meshgen.write_v2 if version == 2 else meshgen.write_v41)(
            path, nodes, els, names)
        pm = polymesh.build(gmsh.read(path), scale, **kw)
        vol, ctr = polymesh.check(pm)
        self.assertEqual(polymesh_io.verify(pm), [])
        return pm, vol, ctr

    def roundtrip(self, pm):
        polymesh_io.write(pm, self.path("case"))
        pm2 = polymesh_io.read(self.path("case"))
        self.assertEqual(pm2.owner, pm.owner)
        self.assertEqual(pm2.neighbour, pm.neighbour)
        self.assertEqual(pm2.faces, pm.faces)
        self.assertEqual(pm2.patches, pm.patches)
        self.assertEqual(polymesh_io.verify(pm2), [])


class TestMesh(TmpDirTest, MeshBuildMixin):
    NAMES = {(2, 1): "walls", (2, 2): "frontAndBack", (3, 9): "fluid"}

    def test_hex_box_v2_and_v41(self):
        for ver in (2, 4):
            nodes, els = meshgen.box(4, 3, 2, 0.4, 0.3, 0.2, "hex")
            pm, vol, _ = self.convert(nodes, els, self.NAMES, ver)
            self.assertEqual(pm.n_cells, 24)
            self.assertAlmostEqual(sum(vol), 0.4 * 0.3 * 0.2, places=12)
            # internal faces of a 4x3x2 hex grid
            self.assertEqual(len(pm.neighbour),
                             3 * 3 * 2 + 4 * 2 * 2 + 4 * 3 * 1)
            names = dict((n, (t, c)) for n, t, s, c in pm.patches)
            self.assertEqual(names["walls"], ("wall", 2 * (3 * 2) + 2 * (4 * 2)))
            self.assertEqual(names["frontAndBack"], ("empty", 2 * 4 * 3))
            self.roundtrip(pm)

    def test_scale_and_volume(self):
        nodes, els = meshgen.box(2, 2, 2, 100.0, 100.0, 100.0, "hex")  # mm
        pm, vol, _ = self.convert(nodes, els, self.NAMES, 2, scale=0.001)
        self.assertAlmostEqual(sum(vol), 1e-3, places=12)

    def test_tetrahedra_default_patch(self):
        nodes, els = meshgen.box(2, 2, 2, 1.0, 1.0, 1.0, "tet")
        pm, vol, _ = self.convert(nodes, els, {}, 2)
        self.assertEqual(pm.n_cells, 8 * 6)
        self.assertAlmostEqual(sum(vol), 1.0, places=12)
        self.assertEqual([p[0] for p in pm.patches], ["defaultFaces"])
        self.assertTrue(any("no physical name" in n for n in pm.notes))
        self.roundtrip(pm)

    def test_prisms(self):
        nodes, els = meshgen.box(2, 2, 2, 1.0, 1.0, 1.0, "prism")
        pm, vol, _ = self.convert(nodes, els, self.NAMES, 2)
        self.assertAlmostEqual(sum(vol), 1.0, places=12)
        self.roundtrip(pm)

    def test_pyramid_and_mixed_cells(self):
        # unit cube cut into one pyramid-free hex + a pyramid on top
        nodes = {1: (0, 0, 0), 2: (1, 0, 0), 3: (1, 1, 0), 4: (0, 1, 0),
                 5: (0, 0, 1), 6: (1, 0, 1), 7: (1, 1, 1), 8: (0, 1, 1),
                 9: (0.5, 0.5, 2)}
        els = [(3, 5, 9, [1, 2, 3, 4, 5, 6, 7, 8]),
               (3, 7, 9, [5, 6, 7, 8, 9])]
        pm, vol, _ = self.convert(nodes, els, {}, 2)
        self.assertAlmostEqual(sum(vol), 1.0 + 1.0 / 3.0, places=12)

    def test_2d_quads_extruded(self):
        nodes, els = meshgen.rect2d(8, 4, 0.08, 0.04)
        pm, vol, ctr = self.convert(
            nodes, els, {(1, 1): "walls", (2, 7): "domain"}, 2, thickness=0.01)
        self.assertTrue(pm.is_2d)
        self.assertEqual(pm.n_cells, 32)
        self.assertAlmostEqual(sum(vol), 0.08 * 0.04 * 0.01, places=12)
        types = dict((n, t) for n, t, s, c in pm.patches)
        self.assertEqual(types, {"walls": "wall", "frontAndBack": "empty"})
        self.assertAlmostEqual(pm.h_min, 0.01, places=9)
        self.roundtrip(pm)

    def test_2d_triangles_extruded_v41(self):
        nodes, els = meshgen.rect2d(6, 3, 0.06, 0.03, tri=True)
        pm, vol, _ = self.convert(nodes, els,
                                  {(1, 1): "walls", (2, 7): "domain"}, 4)
        self.assertEqual(pm.n_cells, 36)
        self.assertAlmostEqual(sum(vol), 0.06 * 0.03 * pm.points[-1][2] * 2,
                               places=12)

    def test_patch_type_inference_and_override(self):
        names = {(2, 1): "symmetry_left", (2, 2): "outlet", (3, 9): "fluid"}
        nodes, els = meshgen.box(2, 2, 2, 1, 1, 1, "hex")
        pm, _, _ = self.convert(nodes, els, names, 2,
                                overrides={"outlet": "symmetryPlane"})
        self.assertEqual(dict((n, t) for n, t, s, c in pm.patches),
                         {"symmetry_left": "symmetryPlane",
                          "outlet": "symmetryPlane"})

    def test_fluent_binary_and_garbage_rejected(self):
        with open(self.path("f.msh"), "w") as f:
            f.write('(0 "Fluent")\n(2 3)\n')
        with self.assertRaises(EasyDDTError) as cm:
            gmsh.read(self.path("f.msh"))
        self.assertIn("Fluent", str(cm.exception))
        with open(self.path("b.msh"), "w") as f:
            f.write("$MeshFormat\n2.2 1 8\n$EndMeshFormat\n")
        with self.assertRaises(EasyDDTError):
            gmsh.read(self.path("b.msh"))
        with open(self.path("g.msh"), "w") as f:
            f.write("hello\n")
        with self.assertRaises(EasyDDTError):
            gmsh.read(self.path("g.msh"))

    def test_non_planar_surface_mesh_rejected(self):
        nodes = {1: (0, 0, 0), 2: (1, 0, 0), 3: (1, 1, 1)}
        with self.assertRaises(EasyDDTError):
            self.convert(nodes, [(2, 2, 1, [1, 2, 3])], {}, 2)

    def test_inverted_cell_orientation_is_irrelevant(self):
        nodes, els = meshgen.box(1, 1, 1, 1, 1, 1, "hex")
        flipped = [(d, et, ph, ids[::-1] if d == 3 else ids)
                   for d, et, ph, ids in els]
        # reversing node order of a hex gives a different but valid topology
        # only if the face table still matches: use the mirrored hex instead
        h = els[0][3]
        mirror = [h[4], h[5], h[6], h[7], h[0], h[1], h[2], h[3]]
        els2 = [(3, 5, 9, mirror)] + [e for e in els if e[0] == 2]
        pm, vol, _ = self.convert(nodes, els2, self.NAMES, 2)
        self.assertAlmostEqual(vol[0], 1.0, places=12)


# ------------------------------------------------------------ whole pipeline
class TestEndToEnd(TmpDirTest):
    def make_case(self, extra="", ign="dict(center=(0.01, 0.004, 0), radius=0.003, T=2500)",
                  tri=False, nx=40, ny=8):
        nodes, els = meshgen.rect2d(nx, ny, 40.0, 8.0, tri=tri)   # mm
        meshgen.write_v2(self.path("mesh.msh"), nodes, els,
                         {(1, 1): "walls", (2, 7): "domain"})
        with open(self.path("case.py"), "w") as f:
            f.write(BASE.replace("dict(center=(0, 0, 0), radius=0.002, T=2500)",
                                 ign) + extra)

    def run_cli(self, *args):
        return cli.main([self.path("case.py")] + list(args))

    def test_default_two_stage_case(self):
        self.make_case("x_H2 = 0.30\n")
        self.assertEqual(self.run_cli(), 0)
        out = self.path("foam")
        for f in ("Allrun", "Allclean"):
            self.assertTrue(os.access(os.path.join(out, f), os.X_OK))
        for solver, t in (("pddtFoam", "0.000000000"), ("ddtFoam", "0.000670000")):
            c = os.path.join(out, solver)
            for f in ("points", "faces", "owner", "neighbour", "boundary"):
                self.assertTrue(os.path.isfile(os.path.join(c, "constant", "polyMesh", f)))
            for f in ("thermophysicalProperties", "chemistryProperties",
                      "additionalProperties", "turbulenceProperties",
                      "RASProperties", "g", "OConaire.inp",
                      "therm_extended.dat", "cTable"):
                self.assertTrue(os.path.isfile(os.path.join(c, "constant", f)), f)
            for f in ("controlDict", "fvSchemes", "fvSolution", "mapFieldsDict"):
                self.assertTrue(os.path.isfile(os.path.join(c, "system", f)), f)
            fields = sorted(os.listdir(os.path.join(c, t)))
            self.assertEqual(fields, sorted(
                ["H", "H2", "H2O", "H2O2", "HO2", "N2", "O", "O2", "OH", "T",
                 "Tu", "U", "Xi", "c", "epsilon", "fH", "k", "omega", "p", "tau"]))
        self.assertTrue(os.path.isfile(os.path.join(out, "ddtFoam", "constant", "tignTable")))
        self.assertFalse(os.path.exists(os.path.join(out, "pddtFoam", "constant", "tignTable")))
        # control dicts
        cd = _read(os.path.join(out, "pddtFoam", "system", "controlDict"))
        self.assertIn("endTime             0.00067;", cd)
        cd = _read(os.path.join(out, "ddtFoam", "system", "controlDict"))
        self.assertIn("endTime             0.001;", cd)
        self.assertIn("writeInterval       1e-05;", cd)
        # nonuniform kernel in c
        c = _read(os.path.join(out, "pddtFoam", "0.000000000", "c"))
        self.assertIn("nonuniform List<scalar> 320", c)
        n_one = [ln for ln in c.splitlines() if ln.strip() == "1"]
        self.assertTrue(10 <= len(n_one) <= 40)
        # solid wall and empty BCs
        T = _read(os.path.join(out, "pddtFoam", "0.000000000", "T"))
        self.assertIn("frontAndBack", T)
        self.assertIn("type empty;", T)
        U = _read(os.path.join(out, "pddtFoam", "0.000000000", "U"))
        self.assertIn("fixedValue; value uniform (0 0 0);", U)
        # shell scripts parse
        for f in ("Allrun", "Allclean"):
            r = subprocess.call(["bash", "-n", os.path.join(out, f)])
            self.assertEqual(r, 0)

    def test_single_solver_modes(self):
        self.make_case("solver = 'ddtFoam'\n")
        self.run_cli()
        out = self.path("foam")
        self.assertEqual(sorted(os.listdir(out)), ["Allclean", "Allrun", "ddtFoam"])
        self.assertTrue(os.path.isdir(os.path.join(out, "ddtFoam", "0.000000000")))
        self.assertNotIn("mapFields", _read(os.path.join(out, "Allrun")))
        shutil.rmtree(out)
        self.make_case("solver = 'pddtFoam'\n")
        self.run_cli()
        self.assertEqual(sorted(os.listdir(out)), ["Allclean", "Allrun", "pddtFoam"])

    def test_triangles_phi_inviscid_gravity_nprocs(self):
        self.make_case("phi = 0.8\ninviscid = True\ngravity = (0, -9.81, 0)\n"
                       "n_procs = 4\n", tri=True)
        self.run_cli()
        c = os.path.join(self.path("foam"), "ddtFoam")
        self.assertIn("inviscid        on;", _read(os.path.join(c, "constant", "additionalProperties")))
        self.assertIn("(0 -9.81 0)", _read(os.path.join(c, "constant", "g")))
        self.assertIn("numberOfSubdomains 4;", _read(os.path.join(c, "system", "decomposeParDict")))
        self.assertIn("NPROCS=4", _read(os.path.join(self.path("foam"), "Allrun")))

    def test_allrun_tolerates_exit_abort_after_end(self):
        """A solver that prints 'End' and then aborts (seen on aarch64) must not fail Allrun."""
        import subprocess
        out = self.path("foam")
        os.makedirs(os.path.join(out, "pddtFoam"))
        bindir = self.path("bin")
        os.makedirs(bindir)
        solvers = {"fakeEnd": 'echo "Time = 1"; echo; echo End; echo; exit 134',
                   "fakeBad": 'echo "Time = 1"; echo "FOAM FATAL ERROR"; exit 134'}
        results = {}
        for name in sorted(solvers):
            _write(os.path.join(bindir, name), "#!/bin/sh\n" + solvers[name] + "\n")
            os.chmod(os.path.join(bindir, name), 0o755)
            body = casegen.BODY_ONE % dict(solver="pddtFoam")
            script = casegen.ALLRUN % dict(nprocs=1, body=body.replace(
                "run_solver pddtFoam pddtFoam", "run_solver pddtFoam " + name))
            _write(os.path.join(out, "Allrun"), script)
            env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
            with open(os.devnull, "w") as dn:
                results[name] = subprocess.call(["bash", os.path.join(out, "Allrun")], env=env,
                                                stdout=dn, stderr=subprocess.STDOUT)
        self.assertEqual(results["fakeEnd"], 0)
        self.assertNotEqual(results["fakeBad"], 0)

    def test_composition_reaches_fields(self):
        self.make_case("x_H2 = 0.30\n")
        self.run_cli()
        fh = open(os.path.join(self.path("foam"), "pddtFoam", "0.000000000", "fH")).read()
        self.assertIn("internalField   uniform 0.0290", fh)
        h2 = open(os.path.join(self.path("foam"), "pddtFoam", "0.000000000", "H2")).read()
        self.assertIn("0.0290", h2)

    def test_ignition_missed_cells_is_an_error(self):
        self.make_case(ign="dict(center=(0.01, 0.004, 0), radius=1e-6, T=2500)")
        self.assertEqual(self.run_cli(), 2)
        self.assertFalse(os.path.exists(self.path("foam")))

    def test_existing_output_requires_force(self):
        self.make_case()
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.run_cli(), 2)
        self.assertEqual(self.run_cli("--force"), 0)

    def test_info_writes_nothing(self):
        self.make_case()
        self.assertEqual(self.run_cli("--info"), 0)
        self.assertFalse(os.path.exists(self.path("foam")))

    def test_error_exit_codes(self):
        self.make_case("mixture = 'CH4-air'\n")
        self.assertEqual(self.run_cli(), 2)


if __name__ == "__main__":
    unittest.main()
