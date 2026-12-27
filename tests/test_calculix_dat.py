"""Postprocess solver results independently of the benchmark generators."""

import csv
from io import StringIO
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/calculix-assistant/scripts"
sys.path.insert(0, str(SCRIPTS))
from ccx_io import executable, solve
from frd_to_pyvista import frames
from inspect_inp import inspect
from summarize_dat import summarize

EXAMPLE = ROOT / "examples/calculix-assembly.inp"
S = "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set WEB and time 1.D0\n\n"
RF = "forces (fx,fy,fz) for set FOOT and time 1.D0\n\n"
TOTAL = RF.replace("forces", "total force")
NODES = RF + "39 1.D1 -3 2\n1 -5 4 0\n\n"
STRESS = S + "87 3 100 100 100 0 0 0\n7 4 0 0 0 0 0 20 XYZ\n\n"


class DatSummary(unittest.TestCase):
    def test_invariant_and_location(self):
        result, = summarize(StringIO(STRESS))
        self.assertIsNone(result["step"])
        self.assertAlmostEqual(result["max_mises"], 20*math.sqrt(3))
        self.assertEqual((result["element"], result["integration_point"]), (7, 4))
        self.assertEqual(result["count"], 2)

    def test_total_and_selection(self):
        total = TOTAL + "5 1 2\n\n"
        for text in (NODES + total, total + NODES):
            item, = summarize(StringIO(STRESS + text), nsets=["foot"])
            self.assertEqual([item[k] for k in ("fx", "fy", "fz")], [5, 1, 2])
            self.assertEqual(item["source"], "nodes_checked_against_total")
            self.assertEqual(item["count"], 2)
        item, = summarize(StringIO(total))
        self.assertEqual(item["source"], "total")
        self.assertIsNone(item["count"])
        with self.assertRaises(ValueError):
            summarize(StringIO(STRESS), elsets=["PLATE"])

    def test_reject_incomplete_or_ambiguous(self):
        for text in (S, STRESS + STRESS, STRESS.replace("7 4", "87 3"), NODES + TOTAL + "5 1 3\n",
                     NODES.replace("1 -5", "39 -5"), NODES.replace("1.D1", "NaN"),
                     STRESS.replace("sxx", "syy"), S + "7 1 1 2 3\n",
                     NODES + RF.replace("1.D0", "2.D0") + "39 10 -3 2\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                summarize(StringIO(text))

    def test_cli_read_only_and_new_csv(self):
        with tempfile.TemporaryDirectory() as d:
            dat, out = Path(d) / "job.dat", Path(d) / "report.csv"
            dat.write_text("S T E P   2\n INCREMENT  8\n" + NODES + STRESS)
            before = dat.read_bytes()
            command = [sys.executable, "-B", SCRIPTS / "summarize_dat.py", dat,
                       "--elset", "web", "--csv", out]
            proc = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            row, = json.loads(proc.stdout)["records"]
            self.assertEqual((row["step"], row["increment"]), (2, 8))
            with out.open(newline="") as stream:
                saved, = csv.DictReader(stream)
            self.assertEqual(saved["set"], "WEB")
            self.assertEqual(float(saved["max_mises"]), row["max_mises"])
            previous = out.read_bytes()
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
            self.assertEqual(out.read_bytes(), previous)
            self.assertEqual(dat.read_bytes(), before)

    def test_example_and_missing_material_assignment(self):
        result = inspect(EXAMPLE)
        self.assertEqual(result["status"], "screened", result)
        self.assertEqual((result["nodes"], result["elements"]), (18, 4))
        with tempfile.TemporaryDirectory() as d:
            broken = Path(d) / "part.inp"
            broken.write_text(EXAMPLE.read_text().replace("*SOLID SECTION,ELSET=STRIP_B,MATERIAL=B", ""))
            issues = inspect(broken)["issues"]
            self.assertEqual([i["code"] for i in issues], ["unassigned_solid"]*2)

    @unittest.skipUnless(os.getenv("CAE_CCX"), "requires CAE_CCX")
    def test_parallel_strips(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            shutil.copyfile(EXAMPLE, folder / "test.inp")
            solve(folder, executable(os.environ["CAE_CCX"]))
            with (folder / "test.dat").open() as stream:
                rows = summarize(stream)
            with (folder / "test.frd").open() as stream:
                grids = list(frames(stream))
        self.assertEqual((len(rows), len(grids)), (8, 2))
        for time, extension in ((1., .05), (2., .1)):
            groups = {r["set"]: r for r in rows if r["time"] == time}
            for name, young in (("STRIP_A", 200000), ("STRIP_B", 70000)):
                self.assertEqual(groups[name]["count"], 16)
                self.assertAlmostEqual(groups[name]["max_mises"], young * extension / 100)
            points, _, meta, fields = grids[int(time)-1]
            self.assertEqual(meta["value"], time)
            for name, end, sign in (("FIXED", 0, -1), ("DRIVEN", 100, 1)):
                force = groups[name]
                self.assertEqual(force["source"], "nodes_checked_against_total")
                self.assertEqual(force["count"], 6)
                self.assertAlmostEqual(force["fx"], sign*(200000+70000)*extension)
                self.assertLess(math.hypot(force["fy"], force["fz"]), 1e-6)
                nodal = zip(points.values(), fields["FORC"])
                self.assertAlmostEqual(sum(f[0] for xyz, f in nodal if xyz[0] == end), force["fx"])
