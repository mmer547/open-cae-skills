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
            ("--threads", "0"),
            ("--target-prefix", "input"),
        ):
            self.cli("input", key, val, code=2)
        self.cli("input", "input/nested", "--execute", code=2)
        (self.work / "input/bar_0001.rad").write_text("changed")
        self.cli("input", code=2)

    def test_standalone_decks_and_animation_cards(self):
        self.cli("drop", script="drop_test.py")
        source = self.work / "drop/failure"
        starter = source / "impact_0000.rad"
        engine = source / "impact_0001.rad"
        expected = self.cli(source)
        self.assertTrue(expected["standalone"])
        self.assertEqual(expected, self.cli(starter))
        self.cli("drop", code=2)
        self.cli(starter, source / "nested", "--execute", code=2)
        self.cli(starter, "--ranks", str(expected["mesh"]["solids"] + 1), code=2)
        self.cli(starter, "--continuous", "drop/control", code=2)
        lines = engine.read_text().splitlines()
        lines[1] = "0.2"
        engine.write_text("# /RUN/impact/1\n" + "\n".join(lines))
        plan, _ = recovery.prepare(starter, 4)
        text, end = recovery.segment_deck(plan, 2)
        self.assertEqual(end, 0.1)
        self.assertTrue(text.startswith("# /RUN/impact/1\n/RUN/impact/2\n"))
        self.assertEqual(float(text.splitlines()[2]), end)
        self.assertEqual(text.splitlines()[3:], lines[2:])
        plan["programs"] = {"engine": "example"}
        recovery.write_json(source / "plan.json", plan)
        self.assertEqual(self.cli(source)["mode"], "recompute_from_zero")
        starter.write_text(starter.read_text() + "\n# modified\n")
        self.cli(source, code=2)

    def test_target_checks_inputs_schedule_and_programs(self):
        self.cli("input", script="run.py")
        self.cli("target", "--ranks", "2", script="run.py")
        source, _ = recovery.prepare(self.work / "input", 3)
        source["programs"] = {"starter": "s", "engine": "serial", "th_to_csv": "th"}
        target = self.work / "target"
        plan, _ = recovery.prepare(target, 3)
        plan["programs"] = dict(source["programs"], engine="parallel", mpi="launcher")
        recovery.write_json(target / "plan.json", plan)
        self.assertEqual(recovery.target_plan(source, target, 2), plan)
        for changed in (
            dict(source, segments=2),
            dict(source, tolerance=0.1),
            dict(source, programs=dict(source["programs"], th_to_csv="other")),
            dict(source, ranks=4, programs=dict(plan["programs"], mpi="other")),
        ):
            with self.assertRaises(ValueError):
                recovery.target_plan(changed, target, 2)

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
                "NUMBER OF THREADS PER DOMAIN 1\n"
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
        self.cli("input", "--threads", "2", code=2)
        log = base / "step-01/bar_0001.out"
        text = log.read_text()
        log.write_text(text.replace("DOMAIN 1", "DOMAIN 2"))
        with self.assertRaisesRegex(ValueError, "inconsistent segment"):
            recovery.validate_segment(log.parent, plan, 1, None)
        log.write_text(text)
        self.cli("input", "--segments", "4", code=2)
        second = base / "step-02/bar_0002_0002.rst"
        second.unlink()
        data = self.cli("input")
        self.assertEqual(data["reused_segments"], 1)
        self.assertEqual(data["prior_threads"], 1)
        self.assertEqual(self.cli("input", "--threads", "2")["threads"], 2)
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

    def test_single_sample_converter_padding(self):
        path = self.work / "sparse.csv"
        text = 'time,x,"(null) var 2"\n0,1,'
        path.write_text(text)
        self.assertEqual(list(recovery.samples(path)), [["time", "x"], ["0", "1"]])
        for extra in ("2", "\n1,2,\n"):
            path.write_text(text + extra)
            with self.assertRaises(ValueError):
                list(recovery.samples(path))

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
        done = self.cli(
            "stopped", "repaired", "--threads", "2", "--continuous", "baseline", *opts
        )
        self.assertEqual(done["reused_segments"], 2)
        self.assertEqual([s["threads"] for s in done["segments"]], [1, 1, 2, 2])
        self.assertEqual(done["continuous"]["compared_samples"], done["samples"])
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
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_standalone_drop(self):
        opts = [
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
            "--execute",
        ]
        self.cli("drop", "--approach", ".003", "--frames", "6", script="drop_test.py")
        for key, ids in (("control", []), ("failure", [1, 2, 3, 4])):
            with self.subTest(key=key):
                starter = f"drop/{key}/impact_0000.rad"
                baseline = f"{key}-continuous"
                code = int(bool(ids))
                ref = self.cli(
                    starter, "--out", baseline, *opts, script="case.py", code=code
                )
                first = self.cli(
                    starter if ids else f"drop/{key}", key, "--until", "3", *opts
                )
                self.assertEqual(first["status"], "checkpointed")
                frame = next((self.work / key / "step-03").glob("impactA[0-9]*"))
                self.assertGreater(frame.stat().st_size, 0)
                frame.write_bytes(b"corrupted")
                done = self.cli(
                    key,
                    f"{key}-fixed",
                    "--continuous",
                    baseline,
                    "--vtk",
                    *opts,
                    code=code,
                )
                self.assertEqual(done["reused_segments"], 2)
                self.assertEqual(done["invalid"]["segment"], 3)
                self.assertEqual(frame.read_bytes(), b"corrupted")
                self.assertEqual(done["status"], ref["status"])
                self.assertEqual(done["deleted_ids"], ids)
                self.assertEqual(done["continuous"]["compared_samples"], ref["samples"])
                self.assertEqual(done["samples"], ref["samples"])
                frames = list((self.work / f"{key}-fixed").glob("step-*/impactA*"))
                self.assertEqual(len(frames), done["animation_frames"])
                view = done["visualization"]
                self.assertEqual(view["frames"], len(frames))
                self.assertEqual(view["deactivated_ids"], ids)
                index = self.work / f"{key}-fixed" / view["collection"]
                items = json.loads(index.read_bytes())["files"]
                self.assertEqual(len({r["name"] for r in items}), len(frames))
                self.assertTrue(
                    all((index.parent / r["name"]).is_file() for r in items)
                )
                self.assertGreaterEqual(len(frames), ref["engine"]["animation_frames"])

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
        target = ["--ranks", "2", "--target-prefix", "two"]
        plan = self.cli("one", *target)
        self.assertEqual(plan["mode"], "target_reassemble")
        self.assertEqual(plan["compared_samples"], first["samples"])
        self.cli("one", "two/nested", *target, *opts, code=2)
        (self.work / "two/step-03/bar_0003_0002.rst").write_bytes(b"corrupt")
        repaired = self.cli("one", "resumed", *target, "--threads", "2", *opts)
        self.assertEqual(repaired["mode"], "target_resume")
        self.assertEqual(repaired["reused_segments"], 2)
        self.assertEqual(repaired["target_invalid"]["segment"], 3)
        self.assertEqual(repaired["compared_samples"], first["samples"])
        self.assertEqual([s["domains"] for s in repaired["segments"]], [2, 2, 2])
        self.assertEqual([s["threads"] for s in repaired["segments"]], [1, 1, 2])
        self.assertEqual([s["processes"] for s in repaired["segments"]], [2, 2, 4])
        self.assertFalse((self.work / "resumed/step-01/starter.log").exists())
        self.assertTrue((self.work / "resumed/step-03/engine.log").exists())
        self.cli("one", "--ranks", "3", "--target-prefix", "two", code=2)
        (self.work / "two/step-01/barT01.csv").write_text("truncated")
        self.cli("one", *target, code=2)
