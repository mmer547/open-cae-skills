import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manager = root / "skills/cae-execution-manager/scripts"
sys.path.insert(0, str(manager))
import checkpoints

ext = unittest.skipUnless(os.environ.get("CAE_EXTENDED"), "analysis dependencies")


class Operations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def run_script(self, path, *args):
        return subprocess.check_output(
            [sys.executable, path, *map(str, args)], text=True
        )

    def test_rollback(self):
        case = self.d / "case"
        for rank in ["processor0", "processor1"]:
            for t in ["0", "1", "2"]:
                folder = case / rank / t
                (folder / "polyMesh").mkdir(parents=True)
                for field in ["U", "p", "alpha.water", "k", "polyMesh/points"]:
                    (folder / field).write_text(field + "\n// ***** //\n")
        args = (
            case,
            2,
            ["alpha.water", "polyMesh/points", "k", "U", "p"],
            lambda path, data: path.write_text(json.dumps(data)),
        )
        checkpoints.index(*args)
        (case / "processor1/2/polyMesh/points").write_text("bad")
        self.assertEqual(checkpoints.index(*args, restore=True), "1")
        self.assertFalse((case / "processor0/2").exists())

    def test_scheduler(self):
        self.assertIn(
            "sbatch",
            self.run_script(
                manager / "cluster.py", "submit", "a b.json", "out", "--ranks", 3
            ),
        )
        self.assertIn(
            "scancel 12", self.run_script(manager / "cluster.py", "cancel", 12)
        )

    def test_plan(self):
        self.assertEqual(
            json.loads(
                self.run_script(manager / "run.py", root / "examples/calculix.json", "out")
            ),
            dict(bar8="ccx", press="ccx", mode1="ccx"),
        )
        self.assertEqual(
            json.loads(
                self.run_script(
                    manager / "run.py", root / "examples/plasticity.json", "out"
                )
            ),
            dict(cycle="ccx"),
        )
        self.assertEqual(
            json.loads(
                self.run_script(
                    manager / "run.py", root / "examples/transient.json", "out"
                )
            ),
            dict(body="pimpleFoam"),
        )

    @ext
    def test_cycles(self):
        path = self.d / "data"
        for drift in [0, 0.05]:
            path.write_text(
                "time,value\n"
                + "".join(
                    f"{i},99\n{i},{math.sin(i * math.pi / 10) + i * drift}\n"
                    for i in range(201)
                )
            )
            result = json.loads(
                self.run_script(
                    root / "skills/cfd-convergence-analyzer/scripts/cycles.py",
                    path,
                    "--period",
                    20,
                    "--half-width",
                    0.01,
                )
            )
            self.assertEqual(result["stop"], not drift)
            self.assertEqual(result["samples"], 201)

    @ext
    def test_mapping(self):
        import vtk

        src = vtk.vtkPlaneSource()
        src.Update()
        w = vtk.vtkXMLPolyDataWriter()
        w.SetInputData(src.GetOutput())
        w.SetFileName(str(self.d / "input.vtp"))
        w.Write()
        for k, s in [
            ("boundary", "body { nFaces 1; startFace 1; }"),
            ("addr", "2 (2 -42)"),
            ("failed", "1 (1)"),
        ]:
            (self.d / k).write_text(s)
        result = self.run_script(
            root / "skills/mesh-quality-inspector/scripts/section.py",
            self.d / "input.vtp",
            self.d / "out.vtp",
            "--address",
            self.d / "addr",
            "--boundary",
            self.d / "boundary",
            "--bad",
            self.d / "failed",
            "--patch",
            "body",
            "--normal",
            1,
            1,
            0,
        )
        self.assertEqual(json.loads(result)["original_failed_faces"], [41])
