"""Standalone checks and opt-in regression against a trusted OpenCourant package."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/opencourant-assistant/scripts"
LISTING = (ROOT / "examples/opencourant.out").read_text(encoding="ascii")
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import run as oc


STARTER = "NORMAL TERMINATION\n0 ERROR(S)\n0 WARNING(S)\n"
HISTORY = """time,INTERNAL ENERGY,KINETIC ENERGY,Free end 404 tip var 24,Free end 404 tip var 25
0,0,.398,0,-1
.00008,.158,.240,-.00008,-1
.00012,.240,.158,-.00012,-1
.00019,.385,.013,-.00019,-.5
.00021,.385,.013,-.00019,.5
.00030,.190,.208,-.00010,1
"""


class OpenCourant(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def cli(self, *args, script="run.py", code=0):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPTS / script, *args],
            check=False,
            capture_output=True,
            text=True,
            cwd=self.work,
            timeout=390,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        if code == 2:
            self.assertIn("error:", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            return
        return json.loads(proc.stdout)

    def test_generation_and_reference(self):
        data = self.cli("input", "--root", "unused")
        case = self.work / "input"
        self.assertEqual(json.loads((case / "result.json").read_text()), data)
        self.assertEqual(data["status"], "generated")
        self.assertNotIn("observed", data)
        self.assertEqual(data["reference"]["wave_speed_m_s"], 5000)
        self.assertAlmostEqual(data["reference"]["initial_kinetic_J"], 0.398)
        self.assertAlmostEqual(data["reference"]["arrival_s"], 2e-4)
        self.assertAlmostEqual(data["reference"]["free_ux_halfway_m"], -1e-4)
        deck = (case / "bar_0000.rad").read_text().splitlines()
        rows = deck[deck.index("/NODE") + 1 : deck.index("/BRICK/1")]
        nodes = {
            int(s[:10]): tuple(float(s[i : i + 20]) for i in (10, 30, 50)) for s in rows
        }
        self.assertEqual(len(nodes), 404)
        self.assertEqual(nodes[403], (1.0, 0.01, 0.01))
        bricks = deck[deck.index("/BRICK/1") + 1 : deck.index("/GRNOD/GENE/1")]
        self.assertEqual(len(bricks), 100)
        for i, row in enumerate(bricks):
            self.assertEqual(
                list(map(int, row.split())), [i + 1, *range(4 * i + 1, 4 * i + 9)]
            )
        engine = (case / "bar_0001.rad").read_text().splitlines()
        self.assertAlmostEqual(float(engine[1]), 3e-4)
        self.assertEqual({p.suffix for p in case.iterdir()}, {".json", ".rad"})

    def test_alternate_inputs_and_no_overwrite(self):
        data = self.cli("custom", "--length", ".5", "--speed", "2", "--cells", "50")
        self.assertAlmostEqual(data["reference"]["arrival_s"], 1e-4)
        self.assertAlmostEqual(data["reference"]["initial_kinetic_J"], 0.792)
        self.cli("custom", code=2)
        self.assertEqual(
            json.loads((self.work / "custom/result.json").read_text()), data
        )

    def test_invalid_inputs_and_missing_solver(self):
        for args in (
            "--cells 0",
            "--density nan",
            "--length inf",
            "--speed -1",
            "--speed 6",
            "--side 0",
            "--tolerance nan",
            "--young 0",
            "--root missing --execute",
            "--exe",
        ):
            with self.subTest(args=args):
                self.cli("bad", *args.split(), code=2)
                self.assertFalse((self.work / "bad").exists())

    def listing(self, stage, text, code):
        path = self.work / "model.out"
        path.write_text(text)
        data = self.cli(stage, path, script="inspect_out.py", code=code)
        self.assertEqual(path.read_text(), text)
        return data

    def test_starter(self):
        self.assertEqual(self.listing("starter", STARTER, 0)["errors"], 0)
        for text in (
            "ABNORMAL TERMINATION",
            STARTER.replace("0 ERROR", "1 ERROR"),
            STARTER.replace("0 WARNING", "3 WARNING"),
            "NORMAL TERMINATION",
        ):
            self.assertTrue(self.listing("starter", text, 1)["issues"])

    def test_engine_with_repeated_headers(self):
        data = self.listing("engine", LISTING, 0)
        self.assertEqual(data["cycles"], 3)
        self.assertEqual(data["last_cycle"], 2)
        self.assertAlmostEqual(data["min_step"], 0.00009)
        self.assertAlmostEqual(data["max_abs_energy_error_percent"], 0.2)

    def test_incomplete_or_corrupt_engine(self):
        for text in (
            LISTING.replace("NORMAL TERMINATION", ""),
            LISTING + "FATAL ERROR",
            LISTING.replace("0.3000E-03", "0.6000E-03"),
            LISTING.replace("0.2372", "*****"),
            LISTING.replace("-0.2%", "NaN%"),
            LISTING.replace("9.000E-05", "0"),
            LISTING.replace("2 2.100E-04", "4 2.100E-04"),
            "NORMAL TERMINATION",
        ):
            self.assertEqual(self.listing("engine", text, 1)["status"], "review")

    def simulate(self, starter=STARTER, listing=LISTING, history=HISTORY):
        result = {
            "reference": oc.reference(1, 0.01, 2e11, 8000, 1, 100),
            "inputs_si": {"cells": 100},
            "tolerance": 0.02,
        }
        commands = []

        def stub(command, cwd, **kwargs):
            commands.append(command)
            if command[0] == "starter":
                (cwd / "bar_0000.out").write_text(starter)
                (cwd / "bar_0000_0001.rst").write_bytes(b"restart")
            elif command[0] == "engine":
                (cwd / "bar_0001.out").write_text(listing)
                (cwd / "barT01").write_bytes(b"binary")
            else:
                (cwd / "barT01.csv").write_text(history)

        tools = {name: name for name in ("starter", "engine", "th_to_csv")}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(subprocess, "run", stub),
        ):
            try:
                oc.solve(Path(folder), result, tools, {})
            finally:
                self.commands = commands
        return result

    def test_stages_and_interpolation(self):
        data = self.simulate()
        self.assertEqual(
            self.commands,
            [
                ["starter", "-i", "bar_0000.rad", "-np", "1"],
                ["engine", "-i", "bar_0001.rad"],
                ["th_to_csv", "barT01"],
            ],
        )
        self.assertEqual(data["status"], "within_limits")
        self.assertAlmostEqual(data["observed"]["arrival_s"], 0.0002)
        self.assertAlmostEqual(data["observed"]["free_ux_halfway_m"], -0.0001)
        data = self.simulate(history=HISTORY.replace(".158,.240", ".258,.240"))
        self.assertEqual(data["status"], "review")
        self.assertEqual(data["exceeded"], ["energy_drift"])

    def test_failed_stages_stop_pipeline(self):
        with self.assertRaises(ValueError):
            self.simulate(starter="1 ERROR(S)")
        self.assertEqual(len(self.commands), 1)
        with self.assertRaises(ValueError):
            self.simulate(listing="ABNORMAL TERMINATION")
        self.assertEqual(len(self.commands), 2)

    def test_malformed_history(self):
        for bad in (
            HISTORY.replace(".00012,", ".00008,"),
            HISTORY.replace(".385", "NaN"),
            HISTORY.replace("404", "403"),
            HISTORY.split(".00021,")[0],
            "",
        ):
            with self.assertRaises(ValueError):
                self.simulate(history=bad)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_solver(self):
        root = Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()
        data = self.cli("real", "--execute", "--root", root)
        self.assertEqual(data["status"], "within_limits")
        self.assertLess(data["relative_errors"]["arrival_s"], 0.01)
        self.assertLess(data["relative_errors"]["energy_drift"], 0.005)
        self.assertGreater(data["engine"]["cycles"], 100)
