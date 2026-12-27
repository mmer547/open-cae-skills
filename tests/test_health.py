import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

skills = Path(__file__).resolve().parents[1] / "skills"
manager = skills / "cae-execution-manager/scripts"
sys.path.insert(0, str(manager))
import health

LIMITS = dict(speed=2, pressure=5, continuity=0.01)


class Health(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.events = []

    def fields(self, rank, u, p):
        root = self.folder / rank
        (root / "1").mkdir(parents=True, exist_ok=True)
        for name, value in [("U", u), ("p", p)]:
            (root / "1" / name).write_text(
                "FoamFile { format ascii; }\ninternalField " + value + ";"
            )
        return root

    def check(self, roots, error=0):
        return health.check(
            roots, "1", error, LIMITS, lambda **kw: self.events.append(kw)
        )

    def test_rank_peaks(self):
        first = self.fields("processor0", "uniform (0 0 0)", "uniform -5")
        second = self.fields(
            "processor1", "nonuniform List<vector> 2 ((0 0 0)(3 4 0))",
            "nonuniform List<scalar> 2 (0 -6)",
        )
        self.assertTrue(self.check([first], 0.01))
        self.assertFalse(self.check([first, second]))
        self.assertEqual(self.events[-1]["metrics"], dict(continuity=0, speed=5, pressure=6))

    def test_continuity_without_written_fields(self):
        for local, glob in [("0.02", "0"), ("0", "-0.02"), ("nan", "0")]:
            error = health.continuity(
                f"time step continuity errors : sum local = {local}, global = {glob}, cumulative = 0"
            )
            self.assertFalse(self.check([], error))
        with self.assertRaises(ValueError):
            self.check([], None)

    def test_malformed_and_nonfinite(self):
        rank = self.fields("r", "uniform (0 0 nan)", "uniform -inf")
        self.assertFalse(self.check([rank]))
        self.assertEqual(self.events[-1]["exceeded"], ["speed", "pressure"])
        json.dumps(self.events, allow_nan=False)
        for data in ["uniform (0 0)", "nonuniform List<vector> 2 ((0 0 0))"]:
            with self.assertRaises(ValueError):
                self.check([self.fields("r", data, "uniform 0")])
        with self.assertRaises(ValueError):
            health.validate(dict(LIMITS, pressure=float("nan")))

    @unittest.skipUnless(os.getenv("CAE_HEALTH_2606") == "1", "requires OpenFOAM v2606")
    def test_real_divergence(self):
        import run

        case = self.folder / "input"
        subprocess.run([
            sys.executable, skills / "openfoam-case-generator/scripts/run.py", case,
            "--length", "0.1", "--speed", "1", "--nu", "0.0001",
            "--end", "0.6", "--cells", "20",
        ], check=True)
        run.edit(case / "system/controlDict", "deltaT", 0.04)
        job = dict(name="cavity", case="input", checkpoint=1, retries=2,
                   max_co=10, checkpoint_limits=LIMITS)
        batch = self.folder / "batch.json"
        for strict in (False, True):
            out = self.folder / ("strict" if strict else "normal")
            if strict:
                job["checkpoint_limits"] = dict(LIMITS, speed=0.46)
            batch.write_text(json.dumps(dict(jobs=[job])))
            cmd = [sys.executable, manager / "run.py", batch, out, "--execute"]
            result = subprocess.run(cmd, capture_output=True, text=True)
            events = [json.loads(x) for x in (out / "events.jsonl").read_text().splitlines()]
            rejected = [e for e in events if e.get("stage") == "checkpoint_rejected"]
            self.assertEqual(rejected[0]["step"], "0.16")
            self.assertEqual(set(rejected[0]["exceeded"]), set(LIMITS))
            starts = [e["checkpoint"] for e in events if e.get("stage") == "restart"]
            self.assertEqual(starts, ["0.12", "0.08"] if strict else ["0.12"])
            d = out / "cavity"
            self.assertTrue(list(d.glob("rollback-*/case-0.16/U")))
            catalog = json.loads((d / "checkpoints.json").read_text())
            if strict:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("retry budget exhausted", result.stderr)
                self.assertNotIn("0.13", catalog)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("0.6", catalog)
                self.assertEqual(json.loads((d / "state.json").read_text())["status"], "complete")
                subprocess.run(cmd + ["--resume"], check=True)
