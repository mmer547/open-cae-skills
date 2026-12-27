"""Check tensile inversion, specimen separation and an actual LAW2 coupon."""

import csv
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/opencourant-assistant/scripts"


def record(path, multiplier=1, percent=False):
    # Uniaxial bilinear law with a known elastic-to-plastic transition.
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["strain", "stress"])
        for i in range(501):
            e = i * 0.00005
            log = math.log1p(e)
            p = max(0, (log - 0.00125) / 1.005)
            true = min(200e9 * log, 250e6 + 1e9 * p)
            stress = multiplier * true / (1 + e)
            writer.writerow([e * 100, stress / 1e6] if percent else [e, stress])


class Calibration(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.train = self.work / "fit.csv"
        self.check = self.work / "check.csv"
        record(self.train)
        record(self.check, 1.02)

    def cli(self, name, *other, percent=False, code=0):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                SCRIPTS / "calibrate.py",
                self.train,
                self.check,
                name,
                "--elastic",
                ".0002",
                ".0009",
                "--plastic",
                ".005",
                ".02",
                "--density",
                "7800",
                "--limit",
                ".05",
                "--strain-unit",
                "percent" if percent else "ratio",
                "--stress-unit",
                "MPa" if percent else "Pa",
                *other,
            ],
            cwd=self.work,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return
        data = json.loads(proc.stdout)
        self.assertEqual(
            data, json.loads((self.work / name / "result.json").read_text())
        )
        return data

    def test_recover_known_law_and_units(self):
        base = self.cli("first")
        self.assertEqual(base["status"], "generated")
        self.assertNotIn("observed", base)
        self.assertNotIn("failure_strain", base["inputs_si"])
        self.assertNotIn("solver_vs_check", base["stress_errors"])
        rows = self.comparison("first")
        measured = [float(r["check_true_Pa"]) for r in rows]
        residuals = [float(r["analytical_Pa"]) - x for r, x in zip(rows, measured)]
        self.assertAlmostEqual(
            base["stress_errors"]["analytical_vs_check"]["nrmse"],
            math.hypot(*residuals) / math.sqrt(len(rows)) / max(measured),
        )
        record(self.train, percent=True)
        record(self.check, 1.02, percent=True)
        converted = self.cli("second", percent=True)
        for k, expected in (
            ("young", 200e9),
            ("yield_stress", 250e6),
            ("hardening", 1e9),
        ):
            self.assertAlmostEqual(base["inputs_si"][k] / expected, 1, delta=1e-5)
            self.assertAlmostEqual(converted["inputs_si"][k] / expected, 1, delta=1e-5)
        self.cli("first", percent=True, code=2)
        self.assertEqual(
            base, json.loads((self.work / "first/result.json").read_text())
        )

    def comparison(self, name):
        with (self.work / name / "comparison.csv").open() as stream:
            return list(csv.DictReader(stream))

    def test_isolated_validation_and_optional_failure(self):
        old = self.cli("ok")
        record(self.check, 1.25)
        revised = self.cli("changed", code=1)
        self.assertEqual(old["inputs_si"], revised["inputs_si"])
        self.assertEqual(revised["status"], "review")
        self.assertIn("analytical_vs_check", revised["issues"])
        record(self.check, 1.02)
        data = self.cli("onset", "--onset-plastic", ".01", ".014", code=1)
        self.assertIn("fracture_onset", data["issues"])
        self.assertAlmostEqual(data["fracture"]["relative_error"], 2 / 7)
        self.assertIn(
            "/FAIL/JOHNSON", (self.work / "onset/failure_0000.rad").read_text()
        )

    def test_bad_histories(self):
        record(self.check)
        self.cli("bad", code=2)
        record(self.check, 1.02)
        original = self.train.read_text().splitlines()
        for replacement in ("nan,1", "0.01,inf", ",", "0.0001,1", "0.006,1e10"):
            modified = original.copy()
            modified[121] = replacement
            self.train.write_text("\n".join(modified))
            self.cli("bad", code=2)
        self.train.write_text("\n".join(original[:140] + original[310:]))
        self.cli("bad", code=2)
        self.assertFalse((self.work / "bad").exists())

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_solver_checks_independent_stresses(self):
        root = Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()
        for name, extra in [
            ("plastic", []),
            ("failure", ["--onset-plastic", ".01", ".0102"]),
        ]:
            data = self.cli(name, "--execute", "--root", root, *extra)
            self.assertEqual(data["status"], "within_limits")
            rows = self.comparison(name)
            self.assertEqual(len(rows), 100)
            delta = [
                float(row["solver_Pa"]) - float(row["check_true_Pa"]) for row in rows
            ]
            score = data["stress_errors"]["solver_vs_check"]
            self.assertAlmostEqual(score["rmse_Pa"], math.hypot(*delta) / 10, places=5)
            self.assertGreater(score["nrmse"], 0.01)
            self.assertLess(score["nrmse"], 0.03)
            if name == "failure":
                self.assertEqual(data["engine"]["deleted_solids"], 1)
                self.assertEqual(
                    data["fracture"]["predicted"], data["observed"]["failure_strain"]
                )
