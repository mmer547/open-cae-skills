import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
EXT = unittest.skipUnless(
    os.getenv("CAE_EXTENDED") == "1", "requires extended analysis libraries"
)


class Extended(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def cli(self, skill, script, *args, code=0):
        env = os.environ.copy()
        python = sys.executable
        if skill.startswith("freecad"):
            python = os.getenv("FREECAD_PYTHON", python)
            if "FREECAD_LIB" in env:
                env["PYTHONPATH"] = env["FREECAD_LIB"]
        r = subprocess.run(
            [
                python,
                ROOT / "skills" / skill / "scripts" / (script + ".py"),
                *map(str, args),
            ],
            cwd=self.d,
            env=env,
            text=True,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(r.returncode, code, r.stderr + r.stdout)
        if code:
            return r.stderr
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_unequal_gci(self):
        args = ["cfd-verification", "run", "--h", 1, 2, 5, "--values"]
        r = self.cli(*args, 3, 6, 27)
        self.assertAlmostEqual(r["order"], 2)
        self.assertAlmostEqual(r["extrapolated"], 2)
        self.assertIn("oscillatory", self.cli(*args, 3, 6, 4, code=2))

    def test_layers(self):
        r = self.cli(
            "cfd-boundary-designer",
            "layers",
            EX / "yplus.csv",
            "--first",
            0.001,
            "--target",
            1,
            "--growth",
            1,
            "--thickness",
            0.001,
            "--faces",
            100,
            "--base",
            500,
            "--cap",
            900,
        )
        self.assertAlmostEqual(r["first_m"], 0.0002)
        self.assertEqual(r["layers"], 5)
        self.assertEqual(r["status"], "over_budget")

    def test_patch(self):
        (self.d / "yPlus").write_text(
            "wall { value nonuniform List<scalar> 3 (1 2 6); }"
        )
        r = self.cli(
            "cfd-boundary-designer",
            "layers",
            "yPlus",
            "--patch",
            "wall",
            "--first",
            0.001,
            "--target",
            3,
            "--growth",
            1.2,
            "--thickness",
            0.001,
            "--faces",
            3,
            "--base",
            20,
            "--cap",
            40,
        )
        self.assertEqual(r["yplus_p95"], 6)

    def test_interrupted(self):
        cmd = [
            "open-cae-orchestrator",
            "run",
            "attempt",
            "--mesh",
            EX / "checkMesh.log",
            "--log",
            EX / "steady.log",
            "--monitor",
            EX / "monitor.csv",
            "--window",
            3,
            "--continuity",
            0.001,
            "--residual",
            0.001,
            "--span",
        ]
        self.cli(*cmd, -1, code=2)
        r = self.cli(*cmd, 0.1, "--resume")
        self.assertEqual(
            r["reused"], ["mesh-quality-inspector", "openfoam-case-inspector-log"]
        )

    def test_resume(self):
        cmd = [
            "open-cae-orchestrator",
            "run",
            "review",
            "--log",
            EX / "steady.log",
            "--monitor",
            EX / "monitor.csv",
            "--window",
            3,
            "--continuity",
            0.001,
            "--residual",
            0.001,
            "--span",
        ]
        self.cli(*cmd, 0.1)
        (self.d / "review/residuals.csv").write_text("corrupted")
        r = self.cli(*cmd, 0.2, "--resume")
        self.assertEqual(r["reused"], [])
        self.assertEqual(r["changes"]["span"], ["0.1", "0.2"])
        self.assertEqual(len(self.cli(*cmd, 0.2, "--resume")["reused"]), 2)

    @EXT
    def test_statistics(self):
        r = self.cli(
            "cfd-convergence-analyzer",
            "statistics_window",
            EX / "periods.csv",
            "--block",
            1,
        )
        self.assertEqual(r["dropped"], 2)
        self.assertAlmostEqual(r["mean"], 0)
        self.assertEqual(r["blocks"], 3)
        f = self.d / "drift.csv"
        f.write_text("time,value\n0,0\n1,1\n2,2\n3,3\n")
        r = self.cli("cfd-convergence-analyzer", "statistics_window", f, "--block", 1)
        self.assertAlmostEqual(r["mean"], 1.5)
        self.assertAlmostEqual(r["ci95"][1], 3.98414, places=4)

    @EXT
    def test_topology(self):
        import trimesh as tm

        outer = tm.creation.box(extents=[4] * 3)
        inner = tm.creation.box()
        (outer + inner).export(self.d / "nested.stl")
        shifted = inner.copy()
        shifted.apply_translation([0.2, 0.25, 0.3])
        (inner + shifted).export(self.d / "cross.stl")
        cmd = ["stl-geometry-inspector", "topology"]
        a, b = self.cli(*cmd, "nested.stl", "--after", "cross.stl", "--png", "diff.png")
        self.assertEqual(len(a["nested_pairs"]), 1)
        self.assertGreater(len(b["intersections"]), 0)
        s = (EX / "tetrahedron.stl").read_text()
        (self.d / "open.stl").write_text(
            s[: s.rindex("  facet normal")] + "endsolid tetrahedron\n"
        )
        self.cli(
            "stl-geometry-repair", "run", "open.stl", "fixed.stl", "--fill-small-holes"
        )
        a, b = self.cli(
            *cmd,
            "open.stl",
            "--opening",
            0.333,
            0.333,
            0.333,
            0.01,
            "--after",
            "fixed.stl",
            "--png",
            "repair.png",
        )
        self.assertEqual(a["openings"][0]["kind"], "tagged")
        self.assertFalse(b["openings"])
        self.cli(
            "open-cae-orchestrator",
            "run",
            "fig",
            "--stl",
            "fixed.stl",
            "--figure",
            "repair.png",
        )
        self.assertIn("data:image/png;base64,", (self.d / "fig/report.md").read_text())

    @EXT
    def test_assembly(self):
        r = self.cli(
            "freecad-parametric-designer",
            "assembly",
            EX / "assembly.json",
            "parts.step",
        )
        self.assertAlmostEqual(
            r["interferences"][0]["volume_mm3"], 440.78539816, places=5
        )
        s = json.loads((EX / "assembly.json").read_text())
        s[1]["origin"][2] = 10
        (self.d / "gap.json").write_text(json.dumps(s))
        self.assertEqual(
            self.cli("freecad-parametric-designer", "assembly", "gap.json", "gap.step")[
                "status"
            ],
            "clear",
        )

    @EXT
    def test_overlay(self):
        import vtk

        grid = vtk.vtkUnstructuredGrid()
        points = vtk.vtkPoints()
        for xyz in [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]:
            points.InsertNextPoint(*xyz)
        grid.SetPoints(points)
        grid.InsertNextCell(vtk.VTK_TETRA, 4, [0, 1, 2, 3])
        ids = vtk.vtkIntArray()
        ids.SetName("cellID")
        ids.InsertNextValue(15)
        grid.GetCellData().AddArray(ids)
        w = vtk.vtkXMLUnstructuredGridWriter()
        w.SetFileName(str(self.d / "test.vtu"))
        w.SetInputData(grid)
        w.Write()
        (self.d / "bad").write_text("FoamFile {class cellSet;}\n1(15)")
        r = self.cli("mesh-quality-inspector", "overlay", "test.vtu", "bad", "out.png")
        self.assertEqual(r["flagged"], 1)

    @EXT
    def test_surrogate(self):
        subprocess.run(
            [sys.executable, ROOT / "benchmarks/pareto.py"], check=True, timeout=120
        )

    def test_plan(self):
        args = ["cae-execution-manager", "run"]
        self.assertEqual(
            self.cli(*args, EX / "batch.json", "trial"),
            {"serial": "icoFoam", "parallel": "icoFoam"},
        )
        self.assertEqual(
            self.cli(*args, EX / "external.json", "trial"), {"body": "simpleFoam"}
        )
        self.assertFalse((self.d / "trial").exists())
        self.cli(*args, EX / "extend.json", "trial", code=2)

    def test_repair_history(self):
        import fcntl

        args = [
            "open-cae-orchestrator",
            "run",
            "inspection",
            "--mesh",
            EX / "checkMesh.log",
        ]
        self.cli(*args)
        d = self.d / "inspection"
        with (d / ".lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertIn("already running", self.cli(*args, "--resume", code=2))
        (d / "cache/mesh-quality-inspector.json").write_text("{")
        with (d / "history.jsonl").open("a") as f:
            f.write('{"start":')
        self.assertEqual(self.cli(*args, "--resume")["reused"], [])
        for line in (d / "history.jsonl").read_text().splitlines():
            json.loads(line)

    def test_area(self):
        r = self.cli(
            "cfd-boundary-designer",
            "patch_budget",
            EX / "patches.csv",
            "--target",
            1,
            "--growth",
            1.2,
            "--thickness",
            0.002,
            "--base",
            500,
            "--cap",
            1000,
            "--actual",
            1001,
        )
        self.assertTrue(r["actual_over_cap"])
        self.assertEqual(r["patches"]["top"]["missing_area_fraction"], 0.25)
        self.assertAlmostEqual(r["patches"]["top"]["first_m"], 0.000875)

    @EXT
    def test_period(self):
        import math

        csv = self.d / "trace.csv"
        csv.write_text(
            "time,value\n"
            + "".join(f"{i},{math.sin(i * math.pi / 5)}\n" for i in range(100))
            + "100,\n"
        )
        result = self.cli("cfd-convergence-analyzer", "period", csv)
        self.assertIn("missing", result["warnings"])
        self.assertAlmostEqual(result["period"], 10)

    @EXT
    def test_selection(self):
        (self.d / "data").write_text("x,f\n0,1\n1,2\n2,3\n")
        (self.d / "pool").write_text("x,g\n1,0\n3,1\n4,0\n5,0\n")
        r = self.cli(
            "cae-optimization",
            "batch",
            "data",
            "pool",
            "--axes",
            "x",
            "--minimize",
            "f",
            "--limit",
            "g",
            0,
            "--size",
            2,
        )
        self.assertEqual(sorted(row["x"] for row in r), [4, 5])

    @EXT
    def test_protected(self):
        s = (EX / "tetrahedron.stl").read_text()
        (self.d / "open.stl").write_text(
            s[: s.rindex("  facet normal")] + "endsolid tetrahedron\n"
        )
        (self.d / "loops").write_text("[[[1,0,0],[0,1,0],[0,0,1]]]")
        r = self.cli(
            "stl-geometry-repair",
            "protect",
            "open.stl",
            "loops",
            "out.stl",
            "--tolerance",
            0.001,
        )
        self.assertEqual(r, {"preserved": 1, "added_faces": 0})

    @EXT
    def test_labels(self):
        import vtk

        items = []
        for kind in ["cell", "face"]:
            src = vtk.vtkPlaneSource()
            src.Update()
            m = src.GetOutput()
            ids = vtk.vtkIntArray()
            ids.SetName(kind + "ID")
            ids.InsertNextValue(7)
            m.GetCellData().AddArray(ids)
            writer = vtk.vtkXMLPolyDataWriter()
            writer.SetInputData(m)
            writer.SetFileName(str(self.d / (kind + ".vtp")))
            self.assertTrue(writer.Write())
            (self.d / kind).write_text("class " + kind + "Set; 1 (7)")
            items.append(dict(region=kind, set=kind, pieces=[kind + ".vtp"]))
        (self.d / "spec").write_text(json.dumps(items))
        r = self.cli(
            "mesh-quality-inspector", "partitions", "spec", "image.png", "--z", 0
        )
        self.assertEqual(r, [["cell", "cell", 7], ["face", "face", 7]])
        (self.d / "values.json").write_text('{"value": 1}')
        self.cli(
            "cae-report-generator",
            "run",
            "test.md",
            "values.json",
            "--figure",
            "image.png",
            "--bundle",
        )
        self.assertIn("test-0.png", (self.d / "test.md").read_text())
        self.assertIn("data:image/png;base64,", (self.d / "test.html").read_text())

    @EXT
    def test_touch(self):
        s = json.loads((EX / "assembly.json").read_text())
        s[0]["name"] = "plate"
        s[1]["origin"][2] = 5
        (self.d / "pair").write_text(json.dumps(s))
        result = self.cli(
            "freecad-parametric-designer", "assembly", "pair", "touch.step"
        )
        self.assertEqual(result["pairs"][0]["kind"], "contact")
        self.assertIn(
            "MANIFOLD_SOLID_BREP('plate'", (self.d / "touch.step").read_text()
        )
