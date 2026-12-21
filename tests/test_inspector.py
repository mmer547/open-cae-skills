import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/openfoam-case-inspector/scripts/inspect_cfd.py"


class InspectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def invoke(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], text=True,
                              capture_output=True)

    def test_layout(self):
        for folder in ["a/0.orig", "a/constant", "a/system",
                       "processor0/system", "processor0/constant"]:
            (self.root / folder).mkdir(parents=True)
        (self.root / "a/system/controlDict").touch()
        case, = json.loads(self.invoke("cases", self.root).stdout)
        self.assertEqual(case["initial"], ["0.orig"])
        self.assertEqual(case["missing"], ["system/fvSchemes", "system/fvSolution"])

    def test_csv_and_no_overwrite(self):
        target = self.root / "data.csv"
        args = ("log", ROOT / "examples/solver.log", "--csv", target)
        data = json.loads(self.invoke(*args).stdout)
        self.assertEqual(data["records"], {"Ux": 1, "p": 2})
        with target.open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["line"] for r in rows], ["2", "3", "4"])
        target.write_text("keep")
        self.assertNotEqual(self.invoke(*args).returncode, 0)
        self.assertEqual(target.read_text(), "keep")

    def test_failure(self):
        log = self.root / "log"
        log.write_text("Time = 1e-4\nFOAM FATAL ERROR\n")
        data = json.loads(self.invoke("log", log).stdout)
        self.assertEqual(data["selected_events"], [[2, "FOAM FATAL ERROR"]])
        self.assertEqual(data["records"], {})
