"""End-to-end and numerical checks for paired impact comparisons and ParaView."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/opencourant-assistant/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import drop_study as study
    import paraview_series as viewer


class Assessment(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_integrate_tapered_bricks(self):
        xyz, bricks, total, _ = study.drop_test.specimen(20)
        volumes = [study.volume([xyz[k - 1] for k in ids]) for ids in bricks]
        self.assertAlmostEqual(sum(volumes) / total, 1)
        self.assertGreater(volumes[-1], volumes[0])
        self.assertAlmostEqual(sum(volumes[:4]) / total, 0.01755, delta=0.0001)
        with self.assertRaises(ValueError):
            study.volume([(x, y, -z) for x, y, z in study.NATURAL])

    def test_zero_and_nonmonotonic_spread(self):
        self.assertEqual(study.spread([0, 0, 0]), 0)
        self.assertEqual(study.spread([0, 0.01, 0.01]), 1)
        self.assertAlmostEqual(study.spread([1, 0.8, 0.97]), 0.2)
        rows = []
        for value in [1, 1.5, 1]:
            a = {
                "wall_impulse_N_s": 1,
                "plastic_work_J": 0,
                "deleted_volume_fraction": 0,
            }
            rows.append({"control": a, "failure": {**a, "wall_impulse_N_s": value}})
        r = study.compare(rows, 0.05)
        self.assertEqual(r["exceeded"], ["failure.wall_impulse_N_s"])
        self.assertEqual(study.compare(rows, 0.4)["status"], "within_spread")

    def test_common_time(self):
        path = self.work / "trace.csv"
        original = "time,PLASTIC WORK,TIME STEP,Z-MOMENTUM,Wall 1 Floor var 4\n0,0,.1,0,0\n.1,3,.1,7,-8\n.2,6,.1,8,-10\n"
        ref = {
            "interval_s": 0.1,
            "end_s": 0.2,
            "mass_kg": 1,
            "impact_speed_m_s": 10,
            "impact_kinetic_J": 50,
        }
        path.write_text(original)
        data = study.sample(path, 0.15, ref, {"last_step": 0.1}, 10)
        self.assertAlmostEqual(data["wall_impulse_N_s"], 9)
        self.assertAlmostEqual(data["plastic_work_J"], 4.5)
        for bad in (original.replace("7,-8", "7,-6"), original.replace(".2,6", ".2,2")):
            path.write_text(bad)
            with self.assertRaises(ValueError):
                study.sample(path, 0.15, ref, {"last_step": 0.1}, 10)

    def test_series_index(self):
        path = self.work / "model.vtk.series"
        a, b = [{"name": f"model{i}.vtk", "time": i} for i in (0, 1)]
        for row in (a, b):
            (self.work / row["name"]).touch()

        def index(second):
            path.write_text(
                json.dumps({"file-series-version": "1.0", "files": [a, second]})
            )
            return viewer.series(path)

        self.assertEqual(index(b), [a, b])
        for bad in (
            {"time": 0},
            {"time": float("nan")},
            {"name": "../model1.vtk"},
            {"name": "absent.vtk"},
        ):
            with self.assertRaises(ValueError):
                index({**b, **bad})

    def cli(self, script, *args, code=0, python=sys.executable):
        p = subprocess.run(
            [python, SCRIPTS / script, *args],
            cwd=self.work,
            text=True,
            timeout=300,
            capture_output=True,
            check=False,
        )
        self.assertEqual(p.returncode, code, (p.stdout + p.stderr)[-1800:])
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def solve(self, folder, layers, frames):
        self.cli(
            "drop_test.py",
            folder,
            "--layers",
            str(layers),
            "--approach",
            ".005",
            "--frames",
            str(frames),
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
            "--execute",
        )

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_variation_and_changed_deck(self):
        folders = ["low", "middle", "high"]
        for folder, n in zip(folders, (10, 20, 40)):
            self.solve(folder, n, 0)
        output = json.loads(
            self.cli("drop_study.py", *folders, "--out", "study.json", code=1)
        )
        self.assertIn("failure.wall_impulse_N_s", output["exceeded"])
        self.assertTrue(output["all_histories_fingerprinted"])
        self.assertNotIn("control.wall_impulse_N_s", output["exceeded"])
        self.assertEqual(output, json.loads((self.work / "study.json").read_bytes()))
        self.cli("drop_study.py", *reversed(folders), code=2)
        path = self.work / "high/failure/impactT01.csv"
        previous = path.read_bytes()
        path.write_bytes(previous.replace(b"0.000000e+00", b"0.0000000e+00", 1))
        self.cli("drop_study.py", *folders, code=2)
        path.write_bytes(previous)
        (self.work / "middle/control/impact_0000.rad").write_text("changed")
        self.cli("drop_study.py", *folders, code=2)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT") and os.getenv("OPENCOURANT_TEST_PVPYTHON"),
        "set OPENCOURANT_TEST_ROOT and OPENCOURANT_TEST_PVPYTHON",
    )
    def test_native_paraview(self):
        self.solve("src", 20, 12)
        self.cli(
            "paraview_series.py",
            "src/failure/vtk/impact.vtk.series",
            "render",
            "--maximum",
            ".1",
            python=os.environ["OPENCOURANT_TEST_PVPYTHON"],
        )
        out = self.work / "render"
        result = json.loads((out / "view.json").read_bytes())
        run = json.loads((self.work / "src/result.json").read_bytes())["runs"][
            "failure"
        ]
        self.assertEqual(result["final_inactive_ids"], run["observed"]["deleted_ids"])
        self.assertEqual(
            result["visible_solids"], 80 - len(result["final_inactive_ids"])
        )
        self.assertEqual(result["time_s"], run["visualization"]["final_time_s"])
        self.assertTrue((out / "view.png").read_bytes().startswith(b"\x89PNG"))
        self.assertIn(
            "ServerManagerState", (out / "view.pvsm").read_text(encoding="utf-8")
        )
