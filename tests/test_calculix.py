"""C3D8 checks. Set CAE_CCX to a trusted executable for the optional solver test."""

import csv
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/calculix-assistant/scripts"
sys.path.insert(0, str(SCRIPTS))
from ccx_io import digest, executable, solve
from ccx_results import evaluate, increments, tables
from frd_to_pyvista import frames
from restart_state import check_state
from tension import Bar

ELASTIC = "--length 100 --width 10 --height 10 --force 30000 --young 200000 --poisson .3".split()
PLASTIC = [*ELASTIC, "--yield-stress", "250", "--hardening", "10000"]
BAR = Bar(100, 10, 10, 30000, 200000, 0.3, 250, 10000)


def synthetic(time, u, stress, peeq):
    return (
        f"displacements (vx,vy,vz) for set RIGHT and time {time}\n\n"
        + "".join(f"{n} {u} 0 0\n" for n in (2, 3, 6, 7))
        + f"\nstresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set ALLVOL and time {time}\n\n"
        + "".join(f"1 {i} {stress} 0 0 0 0 0\n" for i in range(1, 9))
        + f"\nequivalent plastic strain (elem, integ.pnt.,pe)for set ALLVOL and time {time}\n\n"
        + "".join(f"1 {i} {peeq}\n" for i in range(1, 9))
        + "\n"
    )


class Calculix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def cli(self, target, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPTS / "run.py", self.d / target, *args],
            capture_output=True, text=True, timeout=130,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        if code == 2:
            self.assertIn("error:", proc.stderr)
            return proc.stderr
        data = json.loads(proc.stdout)
        self.assertEqual(data, json.loads((self.d / target / "result.json").read_text()))
        return data

    def test_cycle_plan(self):
        data = self.cli("cycle", *PLASTIC, "--ccx", "absent")
        self.assertFalse(data["executed"])
        self.assertNotIn("observed", data)
        self.assertAlmostEqual(data["reference_u_mm"], 0.65)
        self.assertAlmostEqual(data["reference_residual_u_mm"], 0.5)
        self.assertAlmostEqual(data["reference_peeq"], 0.005)
        deck = (self.d / "cycle/test.inp").read_text()
        self.assertEqual(deck.count("*STEP,NLGEOM=NO"), 2)
        self.assertIn("250.0,0.\n450.0,0.02", deck)
        self.assertIn("RIGHT,1,7500.0", deck)
        self.assertIn("RIGHT,1,0.0", deck)
        self.assertNotIn("*RESTART", deck)
        self.cli("cycle", *ELASTIC, code=2)
        self.assertEqual((self.d / "cycle/test.inp").read_text(), deck)

    def test_invalid_model(self):
        for args in [
            [*ELASTIC, "--yield-stress", "250"],
            [*ELASTIC, "--hardening", "10000"],
            [*ELASTIC, "--stop-after-load"],
            [*PLASTIC, "--restart-from", "unknown"],
            [*PLASTIC, "--hardening", "0"],
            [*PLASTIC, "--yield-stress", "300"],
            [*PLASTIC, "--hardening", "100"],
            [*PLASTIC, "--width", "nan"],
            [*PLASTIC, "--hardening", "inf"],
        ]:
            with self.subTest(args=args):
                self.cli("invalid", *args, code=2)
                self.assertFalse((self.d / "invalid").exists())

    def test_history_checks_each_point_and_increment(self):
        (self.d / "test.sta").write_text(
            "1 1 1 2 0.50 0.50 0.50\n1 2 1 2 1 1 .50\n2 1 1 2 2 1 1\n"
        )
        # Perturb two points in opposite directions, leaving the mean unchanged.
        early = synthetic(0.5, 0.075, 150, 0).replace("2 0.075", "2 0.070")
        early = early.replace("3 0.075", "3 0.080")
        (self.d / "test.dat").write_text(
            early + synthetic(1, 0.65, 300, 0.005) + synthetic(2, 0.5, 0, 0.005)
        )
        result = evaluate(self.d, BAR, (1, 2))
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["failed_fields"], ["u_mm"])
        with (self.d / "history.csv").open() as f:
            records = list(csv.DictReader(f))
        self.assertEqual(len(records), 3)
        self.assertAlmostEqual(float(records[0]["max_error_u_mm"]), 0.005)
        self.assertEqual(result["observed"]["unload"]["peeq"], [0.005] * 8)

    def test_multiple_elements_share_nodes_and_all_points_are_checked(self):
        self.cli("bar", *PLASTIC, "--elements", "8")
        text = (self.d / "bar/test.inp").read_text()
        rows = text.split("*ELEMENT,TYPE=C3D8,ELSET=ALLVOL\n")[1].split("*NSET")[0]
        mesh = [set(r.split(",")[1:]) for r in rows.splitlines()]
        self.assertEqual(len(mesh), 8)
        self.assertEqual(len(set.union(*mesh)), 36)
        self.assertTrue(all(len(a & b) == 4 for a, b in zip(mesh, mesh[1:])))
        self.cli("bad", *ELASTIC, "--elements", "0", code=2)
        text = synthetic(1, 0.65, 300, 0.005)
        with self.assertRaises(ValueError):
            list(tables(text, 2))
        data = "equivalent plastic strain (elem, integ.pnt.,pe)for set ALLVOL and time 1\n"
        data += "".join(f"{e} {i} {e/1000}\n" for e in (2, 1) for i in range(8, 0, -1))
        self.assertEqual(next(tables(data, 2))[2], [0.001]*8 + [0.002]*8)
        with self.assertRaises(ValueError):
            list(tables(data.replace("2 7 ", "2 8 "), 2))

    def test_restart_state_in_all_integration_points(self):
        def entry(data):
            size = struct.pack("<I", len(data))
            return size + data + size

        sample = struct.pack("<13d", 0.005, 0.005, -0.0025, -0.0025, *([0.0]*9))
        file = self.d / "test.rout"
        header = entry(b"Version 2.22") + entry(bytes(8*6*8))*2
        tail = (entry(bytes(52*8)) + entry(bytes(16)) + entry(b"asc")
                + entry(struct.pack("<d", 1.0)) + entry(bytes(8)))
        file.write_bytes(header + entry(sample*8) + tail)
        self.assertEqual(check_state(file, BAR), 8)
        for invalid in [b"", entry(sample*7), entry(sample*7 + bytes(len(sample)))]:
            file.write_bytes(header + invalid + tail)
            with self.assertRaises(ValueError):
                check_state(file, BAR)
        file.write_bytes(header + entry(sample*8) + tail[:-1])
        with self.assertRaises(ValueError):
            check_state(file, BAR)

    def test_unloading_lost_history(self):
        (self.d / "test.sta").write_text("2 1 1 2 2 1 1\n")
        (self.d / "test.dat").write_text(synthetic(2, 0.2, 0, 0.002))
        result = evaluate(self.d, BAR, (2,))
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["failed_fields"], ["peeq", "u_mm"])

    def test_reject_incomplete_or_ambiguous_data(self):
        text = synthetic(2, 0.5, 0, 0.005)
        for bad in [
            text.replace("2 0.5", "3 0.5"),
            text.replace("1 8 0.005", ""),
            text.replace("1 8 0.005", "1 8 NaN"),
            text.replace("RIGHT", "LEFT"),
            text.replace("sxx,syy", "syy,sxx"),
        ]:
            with self.assertRaises(ValueError):
                list(tables(bad))
        (self.d / "test.sta").write_text("2 1 1 2 2 1 1\n")
        for bad in [text + text, text.replace("time 2", "time 1"), text.split("stresses")[0]]:
            (self.d / "test.dat").write_text(bad)
            with self.assertRaises(ValueError):
                evaluate(self.d, BAR, (2,))

    def test_cutback_and_print_precision(self):
        sta = (
            "2 1 1U 4 1 0 .5\n2 1 2 2 1.32812 .328125 .328125\n"
            "2 2 1 2 2 1 .671875\n"
        )
        rows, retries = increments(sta, (2,))
        self.assertEqual(retries, 1)
        self.assertEqual(rows, [(2, 1, 1.328125), (2, 2, 2.0)])
        for bad in [sta.splitlines()[0], "\n".join(sta.splitlines()[:2]), sta + sta]:
            with self.assertRaises(ValueError):
                increments(bad, (2,))

    def test_restart_output_depends_on_saved_axes(self):
        self.assertIn("*ORIENTATION,NAME=GLOBALXYZ", BAR.deck((1,)))
        for steps in ((1, 2), (1,), (2,)):
            self.assertIn("*EL FILE\nS", BAR.deck(steps))
        self.assertNotIn("ORIENTATION", BAR.deck((1,), legacy=True))
        resumed = BAR.deck((2,), legacy=True)
        self.assertNotIn("*EL FILE", resumed)
        self.assertIn("*EL PRINT,ELSET=ALLVOL\nS\nPEEQ", resumed)
        self.assertIn("*NODE FILE\nU", resumed)

    def test_restore_rejects_modified_files_before_solving(self):
        self.cli("load", *PLASTIC, "--stop-after-load")
        folder = self.d / "load"
        self.assertFalse((folder / "checkpoint.json").exists())
        self.assertIn("*RESTART,WRITE", (folder / "test.inp").read_text())
        (folder / "test.rout").write_bytes(b"unexpected")
        (folder / "checkpoint.json").write_text("{}")
        restart = ["--execute", "--ccx", sys.executable, "--restart-from", folder]
        self.assertIn("restart file or solver", self.cli("bad", *PLASTIC, *restart, code=2))
        self.assertIn(
            "changed load input",
            self.cli("changed", *PLASTIC, "--force", "30100", *restart, code=2),
        )
        self.assertFalse((self.d / "bad").exists())
        self.assertFalse((self.d / "changed").exists())

    @unittest.skipUnless(os.getenv("CAE_CCX") and os.getenv("CAE_CCX_EXPECT_MISSING_STATE") != "1",
                         "requires CAE_CCX with plastic state")
    def test_legacy_checkpoint_uses_dat(self):
        solver = executable(os.environ["CAE_CCX"])
        folder = self.d / "old"
        folder.mkdir()
        bar = Bar(100., 10., 10., 30000., 200000., .3, 250., 10000.)
        (folder / "test.inp").write_bytes(bar.deck((1,), legacy=True).encode("ascii"))
        solve(folder, solver)
        state = dict(input_sha256=digest(folder / "test.inp"),
                     restart_sha256=digest(folder / "test.rout"), solver_sha256=digest(solver))
        (folder / "checkpoint.json").write_text(json.dumps(state))
        args = [*PLASTIC, "--execute", "--ccx", solver, "--restart-from", folder]
        result = self.cli("oldresume", *args)
        self.assertEqual(result["stress_output"], "dat")
        self.assertEqual(result["observed"]["unload"]["u_mm"], [.5]*4)
        self.assertNotIn("*EL FILE", (self.d / "oldresume/test.inp").read_text())
        (folder / "test.inp").write_bytes(bar.deck((1,)).encode("ascii"))
        self.cli("mismatch", *args, code=2)
        self.assertFalse((self.d / "mismatch").exists())

    @unittest.skipUnless(os.getenv("CAE_CCX"), "requires CAE_CCX")
    def test_solver_cycle_and_restart(self):
        args = [*PLASTIC, "--elements", "8", "--execute", "--ccx", os.environ["CAE_CCX"]]
        full = self.cli("continuous", *args)
        self.assertEqual(full["status"], "within_limits")
        self.assertEqual(full["observed"]["unload"]["peeq"], [0.005] * 64)
        stock = os.environ.get("CAE_CCX_EXPECT_MISSING_STATE") == "1"
        load = self.cli("load", *args, "--stop-after-load", code=1 if stock else 0)
        self.assertEqual(load["observed"]["load"]["u_mm"], [0.65] * 4)
        folder = self.d / "load"
        if stock:
            self.assertEqual(load["failed_fields"], ["restart_state"])
            self.assertFalse(load["restart_ready"])
            self.assertFalse((folder / "checkpoint.json").exists())
            self.cli("invalid", *args, "--restart-from", folder, code=2)
            self.assertFalse((self.d / "invalid").exists())
            return
        self.assertEqual(load["checked_state_points"], 64)
        resumed = self.cli("resumed", *args, "--restart-from", folder)
        self.assertEqual(resumed["status"], "within_limits")
        self.assertEqual(resumed["stress_output"], "dat+frd")

        def stresses(name):
            with (self.d / name / "test.frd").open() as stream:
                return [(meta["value"], values["STRESS"]) for _, _, meta, values in frames(stream)]

        reference = stresses("continuous")
        joined = stresses("load") + stresses("resumed")
        self.assertEqual(len(joined), 20)
        self.assertEqual(len(reference), len(joined))
        for (t, actual), (expected_t, expected) in zip(joined, reference):
            self.assertEqual(t, expected_t)
            self.assertEqual(len(actual), 36)
            for a, b in zip(actual, expected):
                for x, y in zip(a, b):
                    self.assertAlmostEqual(x, y, delta=1e-6)
                self.assertAlmostEqual(a[0], 300 * min(t, 2 - t), delta=.02)
        for key in ("u_mm", "peeq"):
            self.assertEqual(
                full["observed"]["unload"][key], resumed["observed"]["unload"][key]
            )
        with (folder / "test.rout").open("ab") as stream:
            stream.write(b"x")
        self.cli("damaged", *args, "--restart-from", folder, code=2)
        self.assertFalse((self.d / "damaged/solver.log").exists())
