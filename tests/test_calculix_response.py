"""Exercise contact and vibration with and without an external solver."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/calculix-assistant/scripts"
sys.path.insert(0, str(SCRIPTS))
from contact import Contact
from inspect_inp import inspect
from nonlinear import Friction, Stretch
from response import evaluate
from spectrum import Buckling, Frequency, modes
from transient import Transient

CONTACT = Contact(10, 10, 200000, 0.022, 0.05, 100000)
MODE = Transient(100, 10, 200000, 8e-9, 1000, 16, 80)
SLIDE = Friction(10, 10, 200000, 0.022, 0.05, 100000, .2, 100000, .01)
STRETCH = Stretch(100, 10, 200000, .2, 8)
FREQUENCY = Frequency(100, 10, 200000, 8e-9, 16)
COLUMN = Buckling(500, 10, 12, 200000, 16)


class Response(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def cli(self, name, model, *options, code=0):
        analysis = type(model).__name__.lower()
        args = [s for k, v in vars(model).items() for s in ("--" + k, str(v))]
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPTS / "response.py", analysis, self.d / name,
             *args, *options],
            capture_output=True, text=True, timeout=130,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_plans(self):
        contact = self.cli("contact", CONTACT, "--ccx", "absent")
        self.assertFalse(contact["executed"])
        self.assertAlmostEqual(contact["reference"]["peak_reaction_N"], 280000/11)
        self.assertIn("*CONTACT PAIR", (self.d / "contact/test.inp").read_text())
        mode = self.cli("mode", MODE)
        self.assertAlmostEqual(mode["reference"]["period_s"], 80e-6)
        self.assertAlmostEqual(mode["reference"]["amplitude_mm"], .04 / math.pi)
        self.assertIn("*DYNAMIC,DIRECT", (self.d / "mode/test.inp").read_text())
        self.assertFalse((self.d / "mode/history.csv").exists())
        self.cli("contact", CONTACT, code=2)
        for model, key, bad in [
            (CONTACT, "gap", ".05"), (CONTACT, "penalty", "0"),
            (MODE, "samples", "1"), (MODE, "density", "nan"), (MODE, "velocity", "1e6"),
        ]:
            self.cli("invalid", model, "--" + key, bad, code=2)
            self.assertFalse((self.d / "invalid").exists())

    def test_contact_force_and_gap_are_independent(self):
        p = 2800 / 11
        u = [0]*4 + [-p/20000]*4 + [-.05+p/20000]*4 + [-.05]*4
        rf = [25*p]*4 + [0]*8 + [-25*p]*4
        fields = dict(u=u, rf=rf)
        failed = set()
        row = CONTACT.measure(2, fields, failed)
        self.assertFalse(failed)
        self.assertTrue(row["closed"])
        # A wrong force pair can be perfectly balanced.
        rf[0] += 1
        rf[-1] -= 1
        CONTACT.measure(2, fields, failed)
        self.assertEqual(failed, {"reaction"})
        rf[0] -= 1
        u[4] += 0.001
        CONTACT.measure(2, fields, failed)
        self.assertTrue({"force_balance", "gap"}.issubset(failed))

    def test_nonlinear_and_spectral_inputs(self):
        for model, key, bad in [(SLIDE, "slide", "1e-5"), (STRETCH, "strain", "2"),
                                (FREQUENCY, "density", "0"), (COLUMN, "height", "30")]:
            name = type(model).__name__
            self.cli(name, model)
            result = inspect(self.d / name / "test.inp")
            self.assertEqual(result["status"], "screened", result)
            self.cli("invalid", model, "--" + key, bad, code=2)
            self.cli("invalid", model, "--stop-at-checkpoint", code=2)
        self.assertAlmostEqual(STRETCH.force(1), 5280000)
        self.assertAlmostEqual(COLUMN.reference()["critical_load_N"][0], math.pi**2 * 200)
        self.assertEqual(FREQUENCY.reference()["frequency_Hz"], [12500, 37500, 62500])
        self.assertAlmostEqual(SLIDE.reference()["slip_threshold_mm"], .000509090909)

    def test_invalid_spectrum_and_nonlinear_reactions(self):
        for row in ("1 1 1 1 0", "1 1 1 0.15915494 2", "2 1 1 0.15915494 0"):
            with self.assertRaises(ValueError):
                modes("EIGENVALUE OUTPUT\n" + row, True)
        for row in ("1 NaN", "1 12\n2 11", "1 -1"):
            with self.assertRaises(ValueError):
                modes("BUCKLING FACTOR OUTPUT\n" + row, False)
        failed = set()
        STRETCH.measure(1., {"u": [20]*4, "rf": [1e6]*4}, failed)
        self.assertEqual(failed, {"reaction"})
        SLIDE.measure(3., {"u": [[0]*3]*16, "rf": [[0]*3]*16}, failed)
        self.assertTrue({"normal_force", "tangential_force", "imposed_motion"} <= failed)

    @unittest.skipUnless(os.getenv("CAE_CCX"), "requires CAE_CCX")
    def test_nonlinear_and_spectral_runs(self):
        args = ["--execute", "--ccx", os.environ["CAE_CCX"]]
        for model in (SLIDE, STRETCH, FREQUENCY, COLUMN):
            with self.subTest(model=model):
                name = type(model).__name__
                result = self.cli(name, model, *args)
                self.assertEqual(result["status"], "within_limits", result)
                self.assertIn("DISP", (self.d / name / "test.frd").read_text())
                if model == SLIDE:
                    self.assertAlmostEqual(result["observed"]["sliding_ratio"], .2, places=4)
        coarse = self.cli("coarse", FREQUENCY, *args, "--elements", "8", code=1)
        self.assertEqual(coarse["failed_fields"], ["frequency_Hz"])

    def test_velocity_and_zero_crossing(self):
        failed = set()
        fields = dict(u=[MODE.amplitude]*4, v=[0]*4)
        MODE.measure(MODE.duration / 4, fields, failed)
        self.assertFalse(failed)
        fields["v"][1] = 20
        MODE.measure(MODE.duration / 4, fields, failed)
        self.assertEqual(failed, {"velocity"})
        with self.assertRaises(ValueError):
            MODE.summarize([{"time": MODE.duration}], set())

    def test_missing_time_or_node(self):
        (self.d / "test.sta").write_text("1 1 1 2 8e-5 8e-5 8e-5\n")
        first = "displacements (vx,vy,vz) for set RIGHT and time 8.e-5\n\n"
        second = "velocities (vx,vy,vz) for set RIGHT and time 8.e-5\n\n"
        values = "".join(f"{i} 0 0 0\n" for i in [2, 3, 6, 7]) + "\n"
        for raw in [first + values, first + values + second + values.replace("7 0", "2 0"),
                    first + values + second.replace("8.e-5", "7.e-5") + values]:
            (self.d / "test.dat").write_text(raw)
            with self.assertRaises(ValueError):
                evaluate(self.d, MODE)
        self.assertFalse((self.d / "history.csv").exists())

    def test_restart_inputs(self):
        self.cli("odd", MODE, "--stop-at-checkpoint", "--samples", "81", code=2)
        self.cli("bad", CONTACT, "--restart-from", self.d, code=2)
        self.assertFalse((self.d / "bad").exists())

    @unittest.skipUnless(os.getenv("CAE_CCX"), "requires CAE_CCX")
    def test_response_restart(self):
        import csv
        args = ["--execute", "--ccx", os.environ["CAE_CCX"]]
        for prefix, model in (("press", CONTACT), ("mode", MODE)):
            with self.subTest(model=prefix):
                start = self.d / prefix
                full = self.cli(prefix + "-full", model, *args)
                first = self.cli(prefix, model, *args, "--stop-at-checkpoint")
                self.assertTrue(first["restart_ready"])
                resume = [*args, "--restart-from", start]
                result = self.cli(prefix + "-resume", model, *resume)
                self.assertEqual(result["increments"], full["increments"])
                self.assertEqual(result["status"], "within_limits")
                def rows(suffix):
                    with (self.d / (prefix + suffix) / "history.csv").open() as stream:
                        return list(csv.DictReader(stream))
                for a, b in zip(rows("-full"), rows("-resume")):
                    for key in a.keys() - {"step", "increment"}:
                        if key == "closed":
                            self.assertEqual(a[key], b[key])
                        else:
                            self.assertTrue(math.isclose(float(a[key]), float(b[key]),
                                            rel_tol=2e-6, abs_tol=1e-8), (key, a[key], b[key]))
                self.cli("changed", model, *resume, "--young", "199999", code=2)
                for ext in ("dat", "sta", "rout"):
                    path = start / ("test." + ext)
                    original = path.read_bytes()
                    path.write_bytes(original + b"!")
                    self.cli("corrupt", model, *resume, code=2)
                    self.assertFalse((self.d / "corrupt").exists())
                    path.write_bytes(original)

    @unittest.skipUnless(os.getenv("CAE_CCX"), "requires CAE_CCX")
    def test_actual_histories(self):
        args = ["--execute", "--ccx", os.environ["CAE_CCX"]]
        press = self.cli("contact", CONTACT, *args)
        self.assertEqual(press["status"], "within_limits")
        self.assertAlmostEqual(press["observed"]["final_gap_mm"], 0.022)
        self.assertLess(press["observed"]["max_imbalance_N"], 0.01)
        mode = self.cli("mode", MODE, *args)
        self.assertEqual(mode["increments"], 80)
        self.assertLess(mode["observed"]["max_velocity_error_fraction"], .01)
        coarse = self.cli("coarse", MODE, *args, "--elements", "2", code=1)
        self.assertEqual(coarse["status"], "review")
        self.assertIn("displacement", coarse["failed_fields"])
