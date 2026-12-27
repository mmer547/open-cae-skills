"""Check the paired drop, analytical approach and optional solver runs."""

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/opencourant-assistant/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import drop_test as drop
    import volume_mesh


class DropTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def cli(self, name, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPTS / "drop_test.py", name, *args],
            cwd=self.work,
            check=False,
            capture_output=True,
            text=True,
            timeout=360,
        )
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return
        result = json.loads(proc.stdout)
        self.assertEqual(
            result, json.loads((self.work / name / "result.json").read_text())
        )
        return result

    def test_matched_conditions_and_reference(self):
        out = self.cli("pair")
        self.assertEqual(out["status"], "generated")
        self.assertEqual(out["mesh"]["solids"], 80)
        ref = out["reference"]
        self.assertAlmostEqual(ref["mass_kg"], 0.01832)
        self.assertAlmostEqual(ref["contact_s"], math.sqrt(0.2 / 9.80665))
        self.assertAlmostEqual(
            ref["impact_kinetic_J"], 0.5 * 0.01832 * ref["impact_speed_m_s"] ** 2
        )
        a, b = (self.work / "pair" / k for k in ("control", "failure"))
        control = (a / "impact_0000.rad").read_text()
        failed = (b / "impact_0000.rad").read_text()
        self.assertNotIn("/INIVEL", control)
        self.assertNotIn("/BCS", control)
        self.assertIn("/RWALL/PLANE", control)
        self.assertIn("/GRAV", control)
        self.assertEqual(
            failed[: failed.index("/FAIL/JOHNSON")] + failed[failed.index("/PROP") :],
            control,
        )
        engine = (a / "impact_0001.rad").read_bytes()
        self.assertIn(b"/ANIM/BRICK/OFF", engine)
        self.assertEqual(engine, (b / "impact_0001.rad").read_bytes())
        for bad in (
            engine.replace(b"/ANIM/BRICK/OFF", b"/SOMETHING"),
            engine.replace(b"/ANIM/DT", b"/ANIM/DT\n 0 0"),
        ):
            with self.assertRaises(ValueError):
                drop.deck.check("impact", failed, bad.decode("ascii"))
        self.cli("pair", code=2)
        self.assertEqual((a / "impact_0000.rad").read_text(), control)

    def test_import_and_analytical_free_fall(self):
        points = {1: (0, 0, -1), 2: (0.01, 0, -1), 3: (0, 0.01, -1), 4: (0, 0, -0.99)}
        mesh = volume_mesh.subdivide(points, [(1, 2, 3, 4)])
        path = self.work / "mesh.json"
        path.write_text(json.dumps(mesh))
        out = self.cli(
            "model",
            "--mesh",
            path,
            "--approach",
            ".001",
            "--post-time",
            ".002",
            "--frames",
            "0",
        )
        ref = out["reference"]
        self.assertAlmostEqual(ref["mass_kg"], 0.001 / 6)
        self.assertAlmostEqual(
            ref["contact_s"] + ref["time_offset_s"], math.sqrt(0.2 / 9.80665)
        )
        self.assertAlmostEqual(ref["end_s"] - ref["contact_s"], 0.002)
        self.assertGreater(ref["initial_speed_m_s"], 0)
        starter = (self.work / "model/control/impact_0000.rad").read_text()
        self.assertIn("/INIVEL/TRA", starter)
        self.assertAlmostEqual(
            float(starter.split("/NODE\n")[1].splitlines()[0][50:70]), 0.001
        )
        mesh["bricks"][0][0] = 0
        path.write_text(json.dumps(mesh))
        self.cli("bad", "--mesh", path, code=2)
        self.assertFalse((self.work / "bad").exists())

    def test_invalid_settings(self):
        for key, value in [
            ("height", "nan"),
            ("approach", ".2"),
            ("poisson", ".5"),
            ("ranks", "81"),
            ("post-time", "0"),
            ("frames", "1"),
            ("layers", "4"),
        ]:
            with self.subTest(key=key):
                self.cli("invalid", "--" + key, value, code=2)
        self.assertFalse((self.work / "invalid").exists())

    def test_variable_cycle_history(self):
        path = self.work / "history.csv"
        ref = {"interval_s": 0.0001, "end_s": 0.0012}

        def read(lines):
            path.write_text("time,TIME STEP\n" + lines)
            return list(
                drop.history(path, ref, {"last_step": 0.0001}, ["TIME STEP"], [])
            )

        self.assertEqual(len(read("0,.001\n.001,.0001\n.0012,.0001\n")), 3)
        with self.assertRaisesRegex(ValueError, "missing"):
            read("0,.0001\n.001,.0001\n.0012,.0001\n")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            read("0,.001\n.0008,.0001\n")

    def test_final_frame_compares_ids_even_when_counts_match(self):
        params = dict(drop.DEFAULTS, approach=0.1)
        result, _, _ = drop.prepare(drop.specimen(20), params, 1, 12)

        def measure(folder, *args):
            return {
                "issues": [],
                "observed": {
                    "mass_kg": 0.01832,
                    "contact_s": 0.1428,
                    "precontact_speed_m_s": 1.4,
                    "precontact_kinetic_J": 0.018,
                    "plastic_work_J": 0.01,
                    "deleted_ids": [1] if folder.name == "failure" else [],
                },
            }

        def advance(folder, part, *args):
            part["engine"] = {}

        views = [{"solids": 80, "deactivated_ids": ids} for ids in ([], [2])]
        with (
            patch.object(drop.run, "start"),
            patch.object(drop.run, "advance", advance),
            patch.object(drop, "measure", measure),
            patch.object(drop.visualize, "convert", side_effect=views),
        ):
            drop.solve(self.work, result, {}, {}, None)
        self.assertEqual(result["status"], "review")
        view = result["runs"]["failure"]["visualization"]
        self.assertEqual(view["not_yet_inactive_ids"], [1])
        self.assertEqual(view["unreported_inactive_ids"], [2])

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_impact_and_mpi(self):
        root = Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()
        args = ["--execute", "--root", root, "--frames", "12"]
        result = self.cli("impact", *args)
        self.assertEqual(result["status"], "within_limits")
        self.assertEqual(result["response"], "element_deletion")
        for key, ids in [("control", []), ("failure", [1, 2, 3, 4])]:
            run = result["runs"][key]
            observed = run["observed"]
            self.assertGreater(observed["plastic_work_J"], 0)
            self.assertEqual(observed["deleted_ids"], ids)
            self.assertEqual(run["visualization"]["deactivated_ids"], ids)
            self.assertAlmostEqual(
                observed["precontact_speed_m_s"], 1.400475, delta=0.002
            )
        if os.getenv("OPENCOURANT_TEST_MPI") == "1":
            parallel = self.cli("mpi", *args, "--ranks", "2")
            for name, run in result["runs"].items():
                other = parallel["runs"][name]["observed"]
                self.assertEqual(other["deleted_ids"], run["observed"]["deleted_ids"])
                self.assertAlmostEqual(
                    other["wall_impulse_N_s"],
                    run["observed"]["wall_impulse_N_s"],
                    delta=1e-6,
                )
