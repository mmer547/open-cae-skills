"""Inspect existing inputs and incomplete or failed analyses without running them."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/calculix-assistant/scripts"))
from inspect_inp import inspect

MESH = """*Node, nset=N
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
*Element,type=C3D4, elset=V
1,1,2,
3,4
"""
INP = """** sample
*include, input=mesh.inc
*NSET,NSET=A,GENERATE
1,4,1
*NSET,NSET=B
A,N
*MATERIAL,NAME=M
*ELASTIC
200000,0.3
*SOLID SECTION,ELSET=V,MATERIAL=M
*BOUNDARY
B,1,2
*STEP
*STATIC
*CLOAD
2,3,10
*END STEP
"""


class InputDiagnostics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.main = self.d / "part.inp"
        self.mesh = self.d / "mesh.inc"
        self.main.write_text(INP)
        self.mesh.write_text(MESH)

    def codes(self):
        return {i["code"] for i in inspect(self.main)["issues"]}

    def test_read_only(self):
        before = {p: p.read_bytes() for p in self.d.iterdir()}
        result = inspect(self.main)
        self.assertEqual(result["status"], "screened", result)
        self.assertEqual(result["nodes"], 4)
        self.assertEqual({p: p.read_bytes() for p in self.d.iterdir()}, before)

    def test_bad_input(self):
        self.mesh.write_text(MESH.replace("2,1,0,0", "1,1,0,0").replace("3,4", "3,3,7"))
        self.main.write_text(INP.replace("0.3", "nan").replace("MATERIAL=M", "MATERIAL=X")
                             .replace("B,1,2", "C,1,2").replace("*END STEP", ""))
        issues = inspect(self.main)["issues"]
        self.assertEqual((issues[0]["file"], issues[0]["line"]), ("mesh.inc", 3))
        self.assertTrue({"undefined_node", "duplicate_node", "repeated_node", "connectivity_size",
                         "undefined_material", "unclosed_step", "invalid_data", "undefined_nset"}
                        .issubset(self.codes()))

    def test_limits_and_unknowns(self):
        for name in ("../a.inp", "/tmp/a.inp", r"C:\part.inp", r"\\server\test", "part.inp", "missing"):
            self.main.write_text("*INCLUDE,INPUT=" + name)
            self.assertIn("include", self.codes())
        self.main.write_text(INP.replace("1,4,1", "1,9999999999,1").replace("STATIC", "DYNAMIC") +
                             "*UNKNOWN\n")
        self.assertEqual(self.codes(), {"range_limit", "missing_density", "unsupported_keyword"})
        self.main.write_text("*RESTART,READ,STEP=1\n*STEP\n*STATIC\n*BOUNDARY\nA,1\n*END STEP\n")
        self.assertEqual(self.codes(), {"external_state"})

    def test_log_and_sta(self):
        log, sta = self.d / "job.log", self.d / "job.sta"
        sta.write_text("1 1 1U 8 0 0 1\n1 1 2 4 1 1 1\n")
        log.write_text("no convergence\nJob finished\n")
        result = inspect(self.main, log, sta)
        self.assertEqual(result["status"], "screened")
        self.assertEqual(result["solver"]["unsuccessful"], 1)
        log.write_text("*WARNING in input\nzero pivot\n*ERROR: too many cutbacks\n")
        sta.write_text(sta.read_text() + "1 2 1 3 nan 0 1\n")
        result = inspect(self.main, log, sta)
        self.assertEqual(result["solver"]["last_accepted"]["increment"], 1)
        self.assertEqual({i["code"] for i in result["issues"]},
                         {"singular", "unfinished", "solver_warning", "nonconvergence", "invalid_sta"})

    def test_truncated_step_and_missing_material_data(self):
        self.main.write_text(INP.replace("200000,0.3", "").replace("*STATIC", "*STATIC\n.1,2"))
        sta = self.d / "job.sta"
        sta.write_text("1 1 1 4 1 1 1\n")
        result = inspect(self.main, sta=sta)
        self.assertEqual({i["code"] for i in result["issues"]}, {"incomplete_sta", "missing_data"})

    def test_initial_stress_uses_element_id(self):
        self.mesh.write_text(MESH.replace("1,1,2,", "20,1,2,"))
        initial = "*INITIAL CONDITIONS,TYPE=STRESS\n20,1,10.,0.,0.,0.,0.,0.\n"
        self.main.write_text(INP.replace("*STEP", initial + "*STEP"))
        self.assertEqual(self.codes(), set())
        self.main.write_text(INP.replace("*STEP", initial.replace("20,", "2,") + "*STEP")
                             .replace("*STATIC", "*STATIC\noops,1"))
        self.assertEqual(self.codes(), {"undefined_element", "invalid_data"})
