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
BRICK = """*NODE,NSET=N
1,0,0,0
2,1,0,0
3,1,1,0
4,0,1,0
5,0,0,1
6,1,0,1
7,1,1,1
8,0,1,1
*ELEMENT,TYPE=C3D8,ELSET=V
15,1,2,3,4,5,6,7,8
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

    def test_tetrahedron_volume_and_element_location(self):
        for height, sign in (("0", "zero"), ("-1", "negative")):
            with self.subTest(height=height):
                self.mesh.write_text(MESH.replace("4,0,0,1", f"4,.25,.25,{height}"))
                result = inspect(self.main)
                self.assertEqual(result["status"], "invalid")
                issue, = result["issues"]
                self.assertEqual(issue["code"], "nonpositive_volume")
                self.assertEqual((issue["file"], issue["line"]), ("mesh.inc", 7))
                self.assertIn(sign, issue["detail"])
                self.assertIn("element 1", issue["detail"])

    def test_quadratic_tetrahedron_only_warns_about_corners(self):
        midsides = "5,.5,0,0\n6,.5,.5,0\n7,0,.5,0\n8,0,0,.5\n9,.5,0,.5\n10,0,.5,.5\n"
        mesh = (MESH.replace("*Element", midsides + "*Element").replace("C3D4", "C3D10")
                .replace("3,4\n", "3,4,5,6,7,8,9,10\n"))
        self.mesh.write_text(mesh)
        self.assertEqual(self.codes(), set())
        self.mesh.write_text(mesh.replace("4,0,0,1", "4,0,0,-1"))
        result = inspect(self.main)
        self.assertEqual(result["status"], "review")
        issue, = result["issues"]
        self.assertEqual(issue["code"], "nonpositive_volume")
        self.assertIn("corner approximation", issue["detail"])

    def test_local_brick_inversion_with_positive_center_jacobian(self):
        for kind in ("C3D8", "C3D8I", "C3D8R"):
            with self.subTest(kind=kind):
                mesh = BRICK.replace("C3D8", kind)
                self.mesh.write_text(mesh)
                self.assertEqual(self.codes(), set())
                # The top face height is 1 - 2*x*y, still positive at the center.
                self.mesh.write_text(mesh.replace("7,1,1,1", "7,1,1,-1"))
                result = inspect(self.main)
                self.assertEqual(result["status"], "invalid")
                issue, = result["issues"]
                self.assertEqual(issue["code"], "nonpositive_jacobian")
                self.assertIn(f"{kind} element 15", issue["detail"])

    def test_scaled_and_deferred_coordinates(self):
        nodes, elements = MESH.split("*Element")
        for size in ("1D-120", "1D120"):
            xyz = nodes.replace("2,1,", f"2,{size},").replace("3,0,1,", f"3,0,{size},")
            self.mesh.write_text("*Element" + elements + xyz.replace("4,0,0,1", f"4,0,0,{size}"))
            self.assertEqual(self.codes(), set())
        self.mesh.write_text("*Element" + elements + nodes.replace("4,0,0,1", "4,0,0,-1"))
        self.assertEqual(self.codes(), {"nonpositive_volume"})

    def test_skip_geometry_with_uncertain_coordinates(self):
        inverted = MESH.replace("4,0,0,1", "4,0,0,-1")
        for mesh in (inverted.replace("*Node", "*Node,SYSTEM=C"), "*SYSTEM\n0,0,0\n" + inverted):
            self.mesh.write_text(mesh)
            self.assertEqual(self.codes(), {"unsupported_coordinates"})
        self.mesh.write_text(inverted.replace("4,0,0,-1", "4,0,0,-1\n4,0,0,-2"))
        self.assertEqual(self.codes(), {"duplicate_node"})
        self.mesh.write_text(inverted.replace("3,4", "3,9"))
        self.assertEqual(self.codes(), {"undefined_node"})

    def test_solid_section_membership(self):
        mesh = MESH + """*ELEMENT,TYPE=C3D4
2,1,2,3,4
3,1,2,3,4
4,1,2,3,4
*ELSET,ELSET=EVEN,GENERATE
2,4,2
*ELSET,ELSET=Part
v,even
*ELSET,ELSET=ALL
part
"""
        self.main.write_text(INP.replace("ELSET=V", "ELSET=all"))
        self.mesh.write_text(mesh + "*ELSET,ELSET=ALL\n3\n")
        self.assertEqual(self.codes(), set())
        # Reopening the child later does not retroactively add 3 to ALL.
        self.mesh.write_text(mesh + "*ELSET,ELSET=Part\n3\n")
        issue, = inspect(self.main)["issues"]
        self.assertEqual(issue["code"], "unassigned_solid")
        self.assertEqual((issue["file"], issue["line"]), ("mesh.inc", 11))
        self.assertIn("element 3", issue["detail"])
        self.main.write_text(INP.replace("ELSET=V", "ELSET=ALL") +
                             "*SOLID SECTION,ELSET=Part,MATERIAL=M\n")
        self.assertEqual(self.codes(), set())

    def test_incomplete_section_membership_does_not_claim_missing_assignments(self):
        self.main.write_text(INP.replace("ELSET=V", "ELSET=A"))
        for extra, code in (("A,GENERATE\n1,9999999999", "range_limit"),
                            ("A,INPUT=external.inc", "external_input"),
                            ("A\nMISSING", "undefined_elset")):
            self.mesh.write_text(MESH + "*ELSET,ELSET=" + extra + "\n")
            self.assertEqual(self.codes(), {code})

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

    def test_material_axes_reference(self):
        deck = INP.replace("MATERIAL=M", "MATERIAL=M,ORIENTATION=xyz")
        self.main.write_text(deck)
        self.assertEqual(self.codes(), {"undefined_orientation"})
        self.main.write_text(deck.replace("*SOLID", "*ORIENTATION,NAME=XYZ\n1,0,0,0,1,0\n*SOLID"))
        self.assertFalse(self.codes())
