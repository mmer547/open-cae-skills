"""Segmented restart, damaged checkpoints and partition changes."""

import csv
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
    import recovery


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def cli(self, *args, script="recovery.py", code=0):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPTS / script, *args],
            cwd=self.work,
            capture_output=True,
            text=True,
            timeout=390,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return None
        return json.loads(proc.stdout)

    def test_plan_checks_inputs_without_starting(self):
        self.cli("input", script="run.py")
        data = self.cli("input", "planned", "--segments", "3", "--until", "2")
        self.assertEqual(data["segment_count"], 3)
        self.assertEqual(data["mode"], "start")
        self.assertFalse((self.work / "planned").exists())
        for key, val in (
            ("--segments", "1"),
            ("--until", "0"),
            ("--until", "5"),
            ("--ranks", "0"),
        ):
            self.cli("input", key, val, code=2)
        self.cli("input", "input/nested", "--execute", code=2)
        (self.work / "input/bar_0001.rad").write_text("changed")
        self.cli("input", code=2)

    def test_segment_time_and_integrity(self):
        self.cli("input", "--ranks", "2", script="run.py")
        base = self.work / "input"
        plan, starter = recovery.prepare(base, 3)
        plan["programs"] = {"engine": "example"}
        recovery.write_json(base / "plan.json", plan)
        previous = recovery.checkpoint.digest(base / "plan.json")
        for i in range(1, 4):
            folder = base / f"step-{i:02d}"
            folder.mkdir()
            deck, end = recovery.segment_deck(plan, i)
            self.assertAlmostEqual(end, i * 1e-4)
            self.assertIn(f"/RUN/bar/{i}", deck)
            if i == 1:
                (folder / "bar_0000.rad").write_text(starter)
                (folder / "bar_0000.out").write_text(
                    "NORMAL TERMINATION\n0 ERROR(S)\n0 WARNING(S)\n"
                )
            (folder / f"bar_{i:04d}.rad").write_text(deck)
            (folder / f"bar_{i:04d}.out").write_text(
                "NUMBER OF SPMD DOMAINS 2\nNUMBER OF HMPP PROCESSES 2\n"
                f"FINAL TIME {end}\nPRINTOUT CYCLE FREQUENCY 1\n"
                "CYCLE TIME TIME-STEP ELEMENT ERROR I-ENERGY K-ENERGY T K-ENERGY R EXT-WORK\n"
                f"0 {(i - 1) * 1e-4} 1e-4 SOLID 1 0% 0 .398 0 0\n"
                "NORMAL TERMINATION\nTOTAL NUMBER OF CYCLES : 1\n"
            )
            (folder / f"barT{i:02d}.csv").write_text(
                f"time,INTERNAL ENERGY,KINETIC ENERGY,MASS\n{(i - 1) * 1e-4},0,.398,.8\n"
            )
            for name in recovery.parts("bar", i, 2):
                (folder / name).write_bytes(b"data")
            record = recovery.segment_record(folder, plan, i, previous)
            recovery.write_json(folder / "checkpoint.json", record)
            previous = recovery.checkpoint.digest(folder / "checkpoint.json")
        self.assertEqual(self.cli("input")["valid_segments"], 3)
        self.cli("input", "--segments", "4", code=2)
        second = base / "step-02/bar_0002_0002.rst"
        second.unlink()
        data = self.cli("input")
        self.assertEqual(data["reused_segments"], 1)
        self.assertEqual(data["invalid"]["segment"], 2)
        second.write_bytes(b"Data")
        self.assertEqual(self.cli("input")["valid_segments"], 1)
        second.write_bytes(b"data")
        (base / "step-01/barT01.csv").write_text("truncated")
        self.assertEqual(self.cli("input")["mode"], "recompute_from_zero")

    def test_repartition_checks_all_rows(self):
        a, b = self.work / "a.csv", self.work / "b.csv"
        values = "time,x\n0,0\n1,2\n2,1\n"
        a.write_text(values)
        b.write_text(values)
        self.assertEqual(recovery.compare_segments(a, b), 3)
        for text in (
            values.replace("1,2", "1,3"),
            values + "3,0\n",
            values.replace("1,2", "1,nan"),
        ):
            b.write_text(text)
            with self.assertRaises(ValueError):
                recovery.compare_segments(a, b)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_rollback(self):
        opts = [
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
            "--execute",
        ]
        self.cli("baseline", "--case", "failure", *opts, script="run.py")
        saved = self.cli("baseline", "stopped", "--until", "3", *opts)
        self.assertEqual(saved["status"], "checkpointed")
        self.assertNotIn("observed", saved)
        last = self.work / "stopped/step-03/failure_0003_0001.rst"
        last.write_bytes(last.read_bytes()[:-1])
        before = recovery.checkpoint.digest(last)
        done = self.cli("stopped", "repaired", *opts)
        self.assertEqual(done["reused_segments"], 2)
        self.assertEqual(done["invalid"]["segment"], 3)
        self.assertEqual(done["status"], "within_limits")
        self.assertEqual(before, recovery.checkpoint.digest(last))
        self.assertFalse((self.work / "repaired/step-01/starter.log").exists())
        with (
            (self.work / "repaired/history.csv").open() as a,
            (self.work / "baseline/failureT01.csv").open() as b,
        ):
            self.assertEqual(list(csv.reader(a)), list(csv.reader(b)))

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT") and os.getenv("OPENCOURANT_TEST_MPI") == "1",
        "set OPENCOURANT_TEST_ROOT and OPENCOURANT_TEST_MPI=1",
    )
    def test_real_repartition(self):
        opts = [
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
            "--execute",
        ]
        self.cli("input", script="run.py")
        first = self.cli("input", "one", "--segments", "3", *opts)
        changed = self.cli("one", "two", "--ranks", "2", *opts)
        self.assertEqual(changed["mode"], "repartition_from_zero")
        self.assertEqual(changed["reused_segments"], 0)
        self.assertEqual(changed["compared_samples"], first["samples"])
        self.assertEqual(changed["engine"]["processes"], 2)
        self.assertTrue((self.work / "two/step-01/starter.log").exists())
