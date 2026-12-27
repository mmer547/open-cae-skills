"""Standalone checks and opt-in regression against a trusted OpenCourant package."""

import csv
import json
import math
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
    import checkpoint
    import deck
    import grid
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

    def test_plan_and_preflight(self):
        planned = self.cli("--plan", "--case", "contact", "--checkpoint")
        self.assertEqual(planned["stop_s"], planned["reference"]["end_s"] / 2)
        self.assertFalse(list(self.work.iterdir()))
        self.cli("--execute", "--plan", code=2)
        for name in oc.DEFAULTS:
            _, _, starter, engine = oc.prepare(name, {}, 1)
            report = deck.check(name, starter, engine)
            self.assertAlmostEqual(report["min_scaled_corner_jacobian"], 1)
            self.assertEqual(
                report["solids"], {"failure": 2, "plastic": 1}.get(name, 100)
            )
        self.cli("input")
        path = self.work / "input/bar_0000.rad"
        original = path.read_bytes()
        self.assertEqual(self.cli(path, script="case.py")["mesh"]["nodes"], 404)
        self.cli(
            path,
            "--execute",
            "--out",
            "bad",
            "--root",
            "missing",
            script="case.py",
            code=2,
        )
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((self.work / "bad").exists())

    def test_preflight_rejects_broken_decks(self):
        ints, reals = oc.bar.ints, oc.bar.reals
        _, _, s, e = oc.prepare("contact", {}, 1)
        first = ints(1, *range(1, 9))
        for old, new in [
            (first, ints(1, 2, 1, 3, 4, 5, 6, 7, 8)),
            (first, ints(1, 1, 2, 3, 4, 5, 6, 7, 999)),
            (first, ints(1, 1, 1, 3, 4, 5, 6, 7, 8)),
            ("/END", "#include other.rad\n/END"),
            ("/BRICK/1", "/BRICK/9"),
            ("011 000" + ints(0, 3), "011 000" + ints(7, 3)),
            (reals(-1, 0, 0), reals(math.nan, 0, 0)),
            ("FNX", "INVALID"),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                deck.check("contact", s.replace(old, new), e)
        with self.assertRaises(ValueError):
            deck.check("contact", s, e.replace("/contact/", "/other/"))
        _, _, s, e = oc.prepare("drop", {}, 1)
        with self.assertRaisesRegex(ValueError, "missing function"):
            deck.check(
                "drop", s.replace(ints(0) + "         X", ints(7) + "         X"), e
            )

    def test_live_cycles_thresholds_and_csv(self):
        path = self.work / "engine.out"
        path.write_text(LISTING.split("NORMAL TERMINATION")[0])
        self.assertEqual(
            self.cli("engine", path, "--live", script="inspect_out.py")["status"],
            "partial",
        )
        path.write_text(LISTING)
        args = [
            "engine",
            path,
            "--min-step",
            "1e-4",
            "--max-error-percent",
            ".15",
            "--csv",
            "cycles.csv",
        ]
        data = self.cli(*args, script="inspect_out.py", code=1)
        self.assertEqual(data["first_violations"]["step"]["cycle"], 1)
        self.assertEqual(data["first_violations"]["error_percent"]["line"], 6)
        with (self.work / "cycles.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 3)
        self.assertEqual(float(rows[1]["internal"]), 0.2372)
        self.cli(*args, script="inspect_out.py", code=2)
        self.cli(
            "engine", path, "--max-added-mass", "nan", script="inspect_out.py", code=2
        )
        path.write_text(LISTING.replace("0.800      0.000", "0.800      0.100"))
        data = self.cli(
            "engine", path, "--max-added-mass", ".05", script="inspect_out.py", code=1
        )
        self.assertEqual(data["max_abs_added_mass"], 0.1)
        self.assertIn("events", self.listing("engine", LISTING + "NEGATIVE VOLUME", 1))
        self.listing("engine", LISTING.replace("CYCLES  : 3", "CYCLES  : 4"), 1)

    def test_grid_requires_comparable_monotonic_results(self):
        result = grid.estimate([1.16, 1.04, 1.01], 2)
        self.assertAlmostEqual(result["order"], 2)
        self.assertAlmostEqual(result["extrapolated"], 1)
        self.assertAlmostEqual(result["gci_fine_percent"], 1.25 / 1.01)
        for values in ([3, 2, 3], [3, 2, 2], [4, 3, 1]):
            self.assertNotIn("gci_fine_percent", grid.estimate(values, 2))
        runs = [
            {"case": "bar", "ranks": 1, "inputs_si": {"cells": n}}
            for n in (50, 100, 200)
        ]
        runs[1]["ranks"] = 2
        with self.assertRaisesRegex(ValueError, "keep case"):
            grid.study(runs)

    def test_checkpoint_files_and_seam(self):
        data = {"case": "bar", "ranks": 2}
        for name in (
            "bar_0000.rad",
            "bar_0001.rad",
            "bar_0000.out",
            "bar_0001.out",
            "barT01.csv",
            "bar_0001_0001.rst",
        ):
            (self.work / name).write_text("abc")
        with self.assertRaisesRegex(ValueError, "domains"):
            checkpoint.fingerprint(self.work, data)
        last = self.work / "bar_0001_0002.rst"
        last.write_text("123")
        original = checkpoint.fingerprint(self.work, data)
        last.write_text("124")
        self.assertNotEqual(original, checkpoint.fingerprint(self.work, data))
        last.write_text("")
        with self.assertRaisesRegex(ValueError, "empty"):
            checkpoint.fingerprint(self.work, data)
        f = self.work / "first"
        f.write_text("time,v\n0,1\n1,2\n")
        before = {"last_time": 1, "last_step": 1, "target_time": 2}
        after = {"first_time": 2, "last_step": 1, "target_time": 4}
        for i, rows in enumerate(
            ("time,v\n1,2\n3,3\n", "time,v\n4,1\n", "time,x\n2,1\n", "time,v\n")
        ):
            last.write_text(rows)
            with self.assertRaises(ValueError):
                checkpoint.join_history(
                    f, last, self.work / str(i), {"interval_s": 0.5}, before, after
                )
        with self.assertRaisesRegex(ValueError, "continue"):
            checkpoint.join_history(
                f,
                last,
                self.work / "bad",
                {"interval_s": 0.5},
                before,
                dict(after, first_time=3),
            )

    def test_batch_arguments_and_protected_resume(self):
        manager = ROOT / "skills/cae-execution-manager/scripts"
        with (
            patch.object(sys, "path", [str(manager), *sys.path]),
            patch.dict(sys.modules),
        ):
            import adapters
        job = {
            "name": "job",
            "analysis": "opencourant",
            "model": "drop",
            "ranks": 2,
            "parameters": {"height": 0.01},
        }
        self.assertEqual(adapters.plan(job), "opencourant")
        for bad in ({"help": 1}, {"execute": 1}, {"height": -1}, {"time": 1}):
            with self.assertRaises(ValueError):
                adapters.plan(dict(job, parameters=bad))
        with self.assertRaises(ValueError):
            adapters.plan(dict(job, model="plastic", parameters={}))
        import hashlib

        stamp = self.work / "job/state.json"
        stamp.parent.mkdir()
        state = {
            "status": "solved",
            "input": hashlib.sha256(
                json.dumps(job, sort_keys=True).encode()
            ).hexdigest(),
            "attempt": "attempt-x",
            "files": {"missing": "expected"},
        }
        stamp.write_text(json.dumps(state))
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "modified solver output"):
                adapters.run(job, self.work, None, True, ROOT / "skills", self.fail)
            self.assertEqual(json.loads(stamp.read_text()), state)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_restart_and_tamper(self):
        opts = [
            "--execute",
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
        ]
        mpi = os.getenv("OPENCOURANT_TEST_MPI") == "1"
        for name, ranks in (("contact", 2 if mpi else 1), ("failure", 1)):
            full = self.real(name, ranks)
            saved = self.work / (name + "-stop")
            result = self.cli(
                saved, "--case", name, "--ranks", str(ranks), "--checkpoint", *opts
            )
            self.assertEqual(result["status"], "checkpointed")
            self.assertNotIn("observed", result)
            self.assertEqual(self.cli(saved, script="resume.py")["status"], "ready")
            target = self.work / (name + "-resume")
            done = self.cli(saved, target, *opts, script="resume.py")
            self.assertEqual(done["total_cycles"], full["engine"]["cycles"])
            self.assertEqual(done["observed"], full["observed"])
            with (
                (self.work / f"{name}-{ranks}" / f"{name}T01.csv").open() as a,
                (target / "history.csv").open() as b,
            ):
                self.assertEqual(list(csv.reader(a)), list(csv.reader(b)))
            part = saved / f"{name}_0001_{ranks:04d}.rst"
            raw = part.read_bytes()
            part.write_bytes(raw[:-1])
            self.cli(saved, "reject", *opts, script="resume.py", code=2)
            self.assertFalse((self.work / "reject").exists())
            part.write_bytes(raw)
            csvpath = saved / f"{name}T01.csv"
            csvpath.write_text("\n".join(csvpath.read_text().splitlines()[:2]) + "\n")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                checkpoint.check_samples(saved, result)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_existing_case_and_grid(self):
        opts = [
            "--execute",
            "--root",
            Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve(),
        ]
        for n in ("50", "100", "200"):
            self.cli(n, "--cells", n, *opts)
        info = self.cli("50", "100", "200", script="grid.py")
        self.assertEqual(info["status"], "estimated")
        self.assertLess(info["gci_fine_percent"], 0.2)
        d = self.cli("100/bar_0000.rad", "--out", "copied", *opts, script="case.py")
        self.assertEqual(d["status"], "completed")
        self.assertGreater(d["samples"], 100)
        self.assertNotIn("relative_errors", d)
        (self.work / "50/bar_0000.rad").write_text("changed")
        self.cli("50", "100", "200", script="grid.py", code=2)

    @unittest.skipUnless(
        sys.platform == "linux" and os.getenv("OPENCOURANT_TEST_ROOT"),
        "requires Linux manager and OPENCOURANT_TEST_ROOT",
    )
    def test_real_interrupted_batch_restart(self):
        manager = ROOT / "skills/cae-execution-manager/scripts"
        with (
            patch.object(sys, "path", [str(manager), *sys.path]),
            patch.dict(sys.modules),
        ):
            import adapters
        job = {
            "analysis": "opencourant",
            "model": "bar",
            "name": "sample",
            "halfway": True,
            "tolerance": 0,
        }
        stamp = self.work / "sample/state.json"

        def save(path, data):
            path.write_text(json.dumps(data))

        def solve():
            return adapters.run(job, self.work, None, True, ROOT / "skills", save)

        def stop(path, data):
            save(path, data)
            if path == stamp and data["status"] == "checkpointed":
                raise InterruptedError

        with patch.dict(
            os.environ,
            OPENCOURANT_PATH=str(Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()),
        ):
            with self.assertRaises(InterruptedError):
                adapters.run(job, self.work, None, False, ROOT / "skills", stop)
            first = json.loads(stamp.read_text())
            final = solve()
            self.assertEqual(final["checkpoint"], first["attempt"])
            self.assertNotEqual(final["attempt"], first["attempt"])
            self.assertEqual(final["status"], "review")
            self.assertEqual(solve(), final)
            folder = stamp.parent / final["attempt"]
            self.assertFalse((folder / "case/starter.log").exists())
            self.assertTrue((folder / "case/history.csv").is_file())
            (folder / "summary.md").write_text("changed")
            with self.assertRaisesRegex(ValueError, "modified OpenCourant"):
                solve()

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
            "reference": oc.bar.reference(1, 0.01, 2e11, 8000, 1, 100),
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

    def test_impact_decks(self):
        contact = self.cli("hit", "--case", "contact", "--ranks", "2")
        drop = self.cli("fall", "--case", "drop", "--height", ".02", "--gravity", "10")
        self.assertAlmostEqual(contact["reference"]["wall_impulse_N_s"], 0.2)
        self.assertAlmostEqual(drop["reference"]["contact_s"], math.sqrt(0.004))
        self.assertAlmostEqual(drop["reference"]["impact_kinetic_J"], 0.02)
        for folder, name, load, other in [
            ("hit", "contact", "/INIVEL/TRA/1", "/GRAV/1"),
            ("fall", "drop", "/GRAV/1", "/INIVEL/TRA/1"),
        ]:
            deck = (self.work / folder / f"{name}_0000.rad").read_text()
            self.assertIn("/RWALL/PLANE/1", deck)
            self.assertIn(load, deck)
            self.assertNotIn(other, deck)
            self.assertFalse((self.work / folder / "engine.log").exists())

    def test_tension_reference_and_control(self):
        plastic = self.cli("p", "--case", "plastic")
        failure = self.cli("f", "--case", "failure", "--failure-strain", ".012")
        ref = plastic["reference"]
        self.assertAlmostEqual(
            ref["plastic_strain"] + ref["axial_stress_Pa"] / 2e11, math.log(1.02)
        )
        self.assertAlmostEqual(
            ref["axial_stress_Pa"], 250e6 + ref["plastic_strain"] * 1e9
        )
        self.assertLess(failure["reference"]["failure_s"], ref["end_s"])
        deck = (self.work / "f/failure_0000.rad").read_text()
        self.assertEqual(deck.count("/BRICK/"), 2)
        self.assertIn("/FAIL/JOHNSON/1", deck)
        self.assertNotIn("/FAIL/JOHNSON/2", deck)
        self.assertNotIn("/FAIL/", (self.work / "p/plastic_0000.rad").read_text())

    def test_invalid_case_options(self):
        for args in (
            "--case drop --height 0",
            "--case drop --speed 2",
            "--case contact --height 1",
            "--case contact --cells 20",
            "--case plastic --strain .0001",
            "--case failure --failure-strain .02",
            "--case plastic --ranks 2",
            "--ranks 0",
            "--ranks 101",
        ):
            with self.subTest(args=args):
                self.cli("invalid", *args.split(), code=2)
                self.assertFalse((self.work / "invalid").exists())

    def test_deletion_does_not_end_cycle_table(self):
        listing = LISTING.replace(
            "    1 1.200", " DELETE SOLID ELEMENT NUMBER    7\n    1 1.200"
        )
        result = self.listing("engine", listing, 0)
        self.assertEqual(result["first_deleted_solid"], 7)
        self.assertEqual(result["last_cycle"], 2)
        self.assertEqual(result["max_abs_energy_error_percent"], 0.2)

    def test_impact_requires_contact_rebound_and_impulse_balance(self):
        path = self.work / "impact.csv"
        text = """time,MASS,X-MOMENTUM,KINETIC ENERGY,Wall 1 Ground var 4,Nose 1 nose var 5,Nose 1 nose var 6
0,1,-1,.5,0,0,-1
1,1,0,0,-1,-1,0
2,1,1,.5,-2,0,1
"""
        ref = {"end_s": 2, "interval_s": 1, "approach_m": 1}

        def check(data):
            path.write_text(data)
            return oc.impact.measure(path, ref, {}, {"last_step": 0.1})

        self.assertEqual(check(text)[1]["momentum_balance"], 0)
        self.assertGreater(
            check(text.replace(",-2,", ",-3,"))[1]["momentum_balance"], 0.3
        )
        for bad in (
            text.replace(",-1,-1,0", ",0,-1,0").replace(",-2,", ",0,"),
            text.replace("2,1,1,.5", "2,1,-1,.5"),
            text.replace("var 4", "var 9"),
            text.replace("2,1,1,", "4,1,1,"),
        ):
            with self.assertRaises(ValueError):
                check(bad)

    def test_failure_needs_both_deactivation_and_engine_event(self):
        path = self.work / "failure.csv"
        text = """time,PLASTIC WORK,INTERNAL ENERGY,KINETIC ENERGY,EXTERNAL WORK,Grip 5 grip var 5,Gauge 1 coupon var 6,Gauge 1 coupon var 7,Gauge 1 coupon var 8,Gauge 2 control var 9,Gauge 2 control var 10,Gauge 2 control var 11
0,0,0,0,0,0,1,0,0,1,0,0
1,1,2,0,2,.1,.8,2,.01,1,2,.01
2,2,3,0,3,.2,0,0,.01,1,3,.02
"""

        def check(data, deleted):
            path.write_text(data)
            return oc.coupon.measure(
                path,
                {"end_s": 2, "interval_s": 1},
                {"failure_strain": 0.01},
                {"last_step": 0.1, "deleted_solids": 1, "first_deleted_solid": deleted},
            )

        observed = check(text, 1)[0]
        self.assertEqual(observed["failure_s"], 1)
        self.assertEqual(observed["deactivated_s"], 2)
        self.assertEqual(observed["stress_zero_s"], 2)
        with self.assertRaises(ValueError):
            check(text, 2)
        for bad in (
            text.replace(".2,0,0", ".2,1,0"),
            text.replace(".01,1,3", ".01,0,3"),
            text.replace(".2,0,0", ".2,0,3"),
            text.replace("2,2,3,0", "1.5,2,3,0,3,.15,1,0,.01,1,3,.02\n2,2,3,0"),
        ):
            with self.assertRaises(ValueError):
                check(bad, 1)

    def test_mpi_comparison_checks_interior_samples_and_inputs(self):
        header = "time,INTERNAL ENERGY,KINETIC ENERGY,X-MOMENTUM,Free end 404 tip var 4,Free end 404 tip var 5"
        rows = header + "\n0,0,.4,-.8,0,-1\n1,.2,.2,0,-1,0\n2,0,.4,.8,0,1\n"
        for folder, ranks in (("serial", 1), ("mpi", 2)):
            case = self.work / folder
            case.mkdir()
            result = {
                "case": "bar",
                "ranks": ranks,
                "status": "within_limits",
                "inputs_si": {"cells": 100},
                "reference": {"arrival_s": 1, "end_s": 2},
                "engine": {
                    "status": "completed",
                    "domains": ranks,
                    "processes": ranks,
                    "cycles": 3,
                    "last_step": 1,
                },
                "observed": {"arrival_s": 1},
            }
            (case / "result.json").write_text(json.dumps(result))
            (case / "bar_0000.rad").write_text("model")
            (case / "bar_0001.rad").write_text("controls")
            (case / "barT01.csv").write_text(rows)

        def compare(code):
            return self.cli("serial", "mpi", script="compare_mpi.py", code=code)

        self.assertEqual(compare(0)["samples"], 3)
        (case / "barT01.csv").write_text(rows.replace("1,.2,.2", "1,.3,.2"))
        self.assertEqual(compare(1)["first_mismatch_s"], {"internal_J": 1})
        (case / "barT01.csv").write_text(rows.split("2,0,.4")[0])
        compare(2)
        (case / "barT01.csv").write_text(rows)
        (case / "bar_0001.rad").write_text("different end time")
        compare(2)
        self.cli("mpi", "serial", script="compare_mpi.py", code=2)

    def test_mpi_requires_complete_restarts_and_confirmed_ranks(self):
        result = {"ranks": 2, "reference": {"end_s": 0.0003}}
        (self.work / "bar_0000.out").write_text(STARTER)
        (self.work / "bar_0000_0001.rst").write_bytes(b"restart")
        (self.work / "bar_0001.out").write_text(
            "NUMBER OF SPMD DOMAINS 2\nNUMBER OF HMPP PROCESSES 1\n" + LISTING
        )
        tools = {"starter": "starter", "engine": "mpi-engine", "mpi": "mpiexec"}
        with patch.object(subprocess, "run") as invoke:
            with self.assertRaises(FileNotFoundError):
                oc.solve(self.work, result, tools, {})
            self.assertEqual(invoke.call_count, 1)
            self.assertEqual(invoke.call_args.args[0][-2:], ["-np", "2"])
            (self.work / "starter.log").unlink()
            (self.work / "bar_0000_0002.rst").write_bytes(b"restart")
            with self.assertRaisesRegex(ValueError, "MPI ranks"):
                oc.solve(self.work, result, tools, {})
            self.assertEqual(
                invoke.call_args.args[0][-5:],
                ["-np", "2", "mpi-engine", "-i", "bar_0001.rad"],
            )

    def real(self, case, ranks=1):
        root = Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()
        data = self.cli(
            f"{case}-{ranks}",
            "--case",
            case,
            "--execute",
            "--root",
            root,
            "--ranks",
            str(ranks),
        )
        self.assertEqual(data["status"], "within_limits")
        self.assertEqual(data["engine"]["domains"], ranks)
        self.assertEqual(data["engine"]["processes"], ranks)
        return data

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_solver(self):
        data = self.real("bar")
        self.assertLess(data["relative_errors"]["arrival_s"], 0.01)
        self.assertLess(data["relative_errors"]["energy_drift"], 0.005)
        self.assertGreater(data["engine"]["cycles"], 100)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_contact_and_drop(self):
        for case in ("contact", "drop"):
            with self.subTest(case=case):
                data = self.real(case)
                self.assertLess(data["relative_errors"]["momentum_balance"], 1e-4)
                self.assertGreater(data["observed"]["rebound_momentum_kg_m_s"], 0)
                if case == "drop":
                    self.assertLess(data["relative_errors"]["impact_speed_m_s"], 0.001)

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_plastic_and_failure(self):
        plastic, failure = self.real("plastic"), self.real("failure")
        self.assertEqual(failure["engine"]["deleted_solids"], 1)
        self.assertEqual(failure["observed"]["failed_stress_Pa"], 0)
        times = failure["observed"]
        self.assertLess(times["failure_s"], times["deactivated_s"])
        self.assertLessEqual(times["deactivated_s"], times["stress_zero_s"])
        self.assertLess(failure["relative_errors"]["failure_s"], 0.01)
        for key in ("axial_stress_Pa", "plastic_strain"):
            self.assertAlmostEqual(
                plastic["observed"][key] / failure["observed"][key], 1, places=4
            )

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT") and os.getenv("OPENCOURANT_TEST_MPI") == "1",
        "set OPENCOURANT_TEST_ROOT and OPENCOURANT_TEST_MPI=1",
    )
    def test_real_mpi_matches_serial(self):
        for case in ("bar", "contact", "drop"):
            with self.subTest(case=case):
                serial, mpi = self.real(case), self.real(case, 2)
                comparison = self.cli(f"{case}-1", f"{case}-2", script="compare_mpi.py")
                self.assertEqual(comparison["status"], "matched")
                self.assertGreater(comparison["samples"], 100)
                self.assertEqual(serial["engine"]["cycles"], mpi["engine"]["cycles"])
                for key, value in serial["observed"].items():
                    self.assertTrue(
                        math.isclose(
                            mpi["observed"][key], value, rel_tol=1e-5, abs_tol=1e-12
                        ),
                        key,
                    )
