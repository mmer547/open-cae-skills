"""CLI tests. External tool checks are opt-in via CAE_EXTERNAL=1."""

import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
CAVITY = (
    "openfoam-case-generator cavity --length .1 --speed 1 --nu .01 --cells 20 --end .5"
)
LIMITS = "--window 3 --residual 1e-4 --continuity 1e-5 --span .01"


class Suite(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.d = Path(work.name)
        shutil.copytree(EX, self.d / "examples")

    def call(self, command, status=0, python=None, env=None):
        name, *args = command.split()
        r = subprocess.run(
            [
                python or sys.executable,
                ROOT / "skills" / name / "scripts/run.py",
                *args,
            ],
            cwd=self.d,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(r.returncode, status, r.stderr + r.stdout)
        if status == 2:
            self.assertIn("error:", r.stderr)
            return
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_mesh(self):
        cmd = "mesh-quality-inspector examples/checkMesh.log"
        self.assertEqual(self.call(cmd)["status"], "mesh_ok")
        self.assertEqual(self.call(cmd + " --max-skew .1")["status"], "review")
        log = self.d / "examples/checkMesh.log"
        log.write_text(log.read_text() + "\nTime = 5\n")
        self.assertEqual(self.call(cmd)["status"], "incomplete")

    def test_convergence(self):
        cmd = (
            "cfd-convergence-analyzer examples/steady.log examples/monitor.csv "
            + LIMITS
        )
        self.assertEqual(self.call(cmd)["status"], "within_limits")
        self.assertEqual(self.call(cmd.replace(".01", ".0001"))["status"], "review")
        self.assertEqual(
            self.call(cmd.replace("window 3", "window 4"))["status"],
            "insufficient_data",
        )

    def test_gci(self):
        cmd = "cfd-verification --h 1 2 4 --values "
        data = self.call(cmd + "1.01 1.04 1.16")
        self.assertAlmostEqual(data["order"], 2)
        self.assertAlmostEqual(data["extrapolated"], 1)
        self.assertAlmostEqual(data["gci_fine_percent"], 1.25 / 1.01)
        self.call(cmd + "1 2 1", 2)
        self.call(cmd.replace("2 4", "2 5") + "1 2 3", 2)

    def test_snappy(self):
        cmd = "snappyhexmesh-assistant part.stl --base .04 --target .005 --cells 500000 --inside 1 1 1 --out dict"
        self.assertEqual(self.call(cmd)["level"], 3)
        self.assertIn("level (3 3)", (self.d / "dict").read_text())
        self.call(cmd.replace("part.stl", "../part.stl"), 2)

    def test_cavity(self):
        r = self.call(CAVITY)
        self.assertEqual(r["Re"], 10)
        self.assertLessEqual(r["nominal_Co"], 0.400001)
        cmd = "openfoam-solver-assistant cavity --solver icoFoam --block"
        self.assertEqual(self.call(cmd)["plan"], ["blockMesh", "checkMesh", "icoFoam"])
        self.call(cmd.replace("icoFoam", "simpleFoam"), 2)
        (self.d / "fatal").write_text("FOAM FATAL IO ERROR")
        self.assertIn(
            "check dictionary or missing field",
            self.call("openfoam-solver-assistant --diagnose fatal"),
        )

    def test_boundary(self):
        d = self.call(
            "cfd-boundary-designer --u 10 --length 1 --nu .00001 --intensity .05 --scale .07 --cf .005 --yplus 1"
        )
        self.assertAlmostEqual(d["first_layer_m"], 0.00004)
        self.assertAlmostEqual(d["k_m2_s2"], 0.375)

    def test_doe(self):
        cmd = "cae-parameter-study inputs.csv --axis x 0 1 3 --axis y 1 2 3"
        self.assertEqual(self.call(cmd)["cases"], 9)
        self.assertEqual(self.call(cmd.replace("inputs", "lhs") + " --lhs")["cases"], 3)
        self.call(cmd.replace("inputs", "repeat") + " --lhs")
        self.assertEqual(
            (self.d / "lhs.csv").read_bytes(), (self.d / "repeat.csv").read_bytes()
        )
        with (self.d / "lhs.csv").open() as f:
            self.assertEqual(
                sorted(int(float(row["x"]) * 3) for row in csv.DictReader(f)), [0, 1, 2]
            )

    def test_pareto(self):
        r = self.call(
            "cae-optimization examples/results.csv --min drag --max lift --limit mass 5 --axis angle_deg"
        )
        self.assertEqual(r["pareto"], ["A", "B"])
        self.assertEqual(r["untested"], [{"angle_deg": 2}])

    def test_tension(self):
        r = self.call(
            "calculix-assistant bar --length 100 --width 10 --height 5 --force 1000 --young 210000 --poisson .3"
        )
        self.assertEqual(r["reference_stress_MPa"], 20)
        self.assertAlmostEqual(r["reference_u_mm"], 100 / 10500)
        self.assertIn("RIGHT,1,250.0", (self.d / "bar/test.inp").read_text())

    def test_heat(self):
        r = self.call(
            "elmer-fem-assistant heat --length 2 --height 1 --hot 350 --cold 300 --k 10"
        )
        self.assertEqual(r["reference_flux_W_m2"], 250)
        self.assertEqual(r["reference_mid_K"], 325)
        self.assertEqual(
            len((self.d / "heat/mesh/mesh.nodes").read_text().splitlines()), 5
        )
        self.assertEqual(
            len((self.d / "heat/mesh/mesh.elements").read_text().splitlines()), 4
        )

    def test_su2(self):
        cmd = "su2-assistant air --mesh examples/ring.su2 --wall airfoil --far farfield --mach .3 --aoa 2"
        self.call(cmd.replace("airfoil", "other"), 2)
        self.assertFalse(self.call(cmd)["executed"])
        self.assertIn("DISCRETE_ADJOINT", (self.d / "air/adjoint.cfg").read_text())

    def test_design_step(self):
        r = subprocess.run(
            [
                sys.executable,
                ROOT / "skills/su2-assistant/scripts/design_step.py",
                EX / "gradients.csv",
            ],
            check=True,
            text=True,
            capture_output=True,
        )
        d = json.loads(r.stdout)
        self.assertLess(d["linearized_drag_change"], 0)
        self.assertTrue(0 <= d["untested_design"]["camber"] < 0.02)
        self.assertTrue(0.12 < d["untested_design"]["thickness"] <= 0.16)

    def test_pipeline(self):
        self.call(CAVITY)
        r = self.call(
            "open-cae-orchestrator review --case cavity --stl examples/tetrahedron.stl --mesh examples/checkMesh.log --log examples/steady.log --monitor examples/monitor.csv "
            + LIMITS
        )
        self.assertEqual(len(r["stages"]), 5)
        self.assertIn("SHA-256", (self.d / "review/report.md").read_text())
        self.assertTrue((self.d / "review/residuals.csv").exists())
        (self.d / "bad.log").write_text("Failed 2 mesh checks.")
        self.assertEqual(
            self.call("open-cae-orchestrator issue --mesh bad.log", 1)["status"],
            "review",
        )

    @unittest.skipUnless(os.getenv("CAE_EXTERNAL") == "1", "requires trimesh")
    def test_repair(self):
        s = (EX / "tetrahedron.stl").read_text()
        (self.d / "open.stl").write_text(
            s[: s.rindex("  facet normal")] + "endsolid tetrahedron\n"
        )
        r = self.call("stl-geometry-repair open.stl closed.stl --fill-small-holes")
        self.assertFalse(r["before"]["closed"])
        self.assertTrue(r["after"]["closed"])

    @unittest.skipUnless(os.getenv("CAE_EXTERNAL") == "1", "requires FreeCAD and Gmsh")
    def test_plate(self):
        env = os.environ.copy()
        if "FREECAD_LIB" in env:
            env["PYTHONPATH"] = env["FREECAD_LIB"]
        r = self.call(
            "freecad-parametric-designer p.step --xyz 80 40 5 --bore 10",
            python=os.getenv("FREECAD_PYTHON"),
            env=env,
        )
        self.assertAlmostEqual(r["volume_mm3"], r["expected_mm3"])
        r = self.call("gmsh-mesh-generator p.msh --step p.step --size 5")
        self.assertGreater(r["volume_elements"], 0)

    @unittest.skipUnless(os.getenv("CAE_EXTERNAL") == "1", "requires pvpython")
    def test_paraview(self):
        for mode in ["slice", "contour", "stream"]:
            field = "U" if mode == "stream" else "pressure"
            r = self.call(
                f"paraview-postprocessor examples/field.vtk {mode}.vtp --mode {mode} --point .1 .2 .3 --direction 1 0 0 --value .5 --field {field}",
                python="pvpython",
            )
            self.assertGreater(r["points"], 0)
            self.assertTrue((self.d / (mode + ".vtp")).stat().st_size)
