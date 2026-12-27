"""FRD screening and optional real PyVista/VTK readback."""

import importlib.util
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/calculix-assistant/scripts"))
from ccx_io import executable, solve
from frd_to_pyvista import export, field, frames
from nonlinear import Stretch

HAS_PV = importlib.util.find_spec("pyvista") is not None


def node(i, xyz):
    return f" -1{i:10}" + "".join(f"{x:12.5E}" for x in xyz) + "\n"


def sample():
    # Nonconsecutive mesh IDs and a different order in the result table.
    ids = (1, 3, 9, 7)
    text = "    1C\n    2C                             4                                     1\n"
    text += "".join(node(i, p) for i, p in zip(ids, [(0,0,0), (1,0,0), (0,1,0), (0,0,1)]))
    text += " -3\n    3C                             1                                     1\n"
    text += " -1        10    3    0    1\n -2" + "".join(f"{i:10}" for i in ids) + "\n -3\n"
    for i in (1, 2):
        text += f"""    1PSTEP                         {i}           {i}           1
  100CL  10{i} {i}.00000E-01           4                     0    {i}           1
 -4  DISP        4    1
 -5  D1          1    2    1    0
 -5  D2          1    2    2    0
 -5  D3          1    2    3    0
 -5  ALL         1    2    0    0    1ALL
"""
        text += "".join(node(n, (n*i, -n, n)) for n in reversed(ids)) + " -3\n"
    return text + " 9999\n"


class Conversion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def test_fixed_width_and_order(self):
        first, last = frames(StringIO(sample()))
        self.assertEqual(last[3]["DISP"][1], [6, -3, 3])
        self.assertEqual(first[2]["value"], .1)
        self.assertEqual(first[1][10], (10, [1, 3, 9, 7]))

    def test_reject_corrupt_or_unsupported_data(self):
        text = sample()
        for old, new in [("9999", ""), ("10    3    0", "10    6    0"),
                         ("10    3    0", "10    1    0"), ("-3.00000E+00", "         NaN"),
                         ("-2         1", "-2         2"), ("D1 ", "DZ "),
                         ("DISP", "WHAT"), (" -1         9", " -1         3")]:
            damaged = text.replace(old, new)
            self.assertNotEqual(damaged, text)
            with self.assertRaises(ValueError):
                list(frames(StringIO(damaged)))

    def test_missing_position_or_mislabeled_scalar(self):
        text = sample()
        second = [s for s in text.splitlines() if "1PSTEP" in s][-1]
        for raw in (text.replace(second, ""), text.replace("9999", second + "\n 9999")):
            with self.assertRaises(ValueError):
                list(frames(StringIO(raw)))
        raw = " -4  PE  1  1\n -5  STR(%)  1  1  0  0\n" + node(1, [1.]) + " -3\n"
        with self.assertRaises(ValueError):
            field(StringIO(raw), {1: [0, 0, 0]})

    @unittest.skipUnless(HAS_PV, "requires pyvista")
    def test_selected_frame(self):
        import pyvista as pv
        frd = self.d / "sample.frd"
        frd.write_text(sample())
        out = self.d / "grids"
        data = export(frd, out, 2)
        self.assertEqual(len(data["frames"]), 1)
        grid = pv.read(out / "frame_00002.vtu")
        self.assertEqual(list(grid["node_id"]), [1, 3, 9, 7])
        self.assertEqual(list(grid["element_id"]), [10])
        self.assertEqual(list(grid["DISP"][1]), [6, -3, 3])
        self.assertEqual(list(grid.cells), [4, 0, 1, 2, 3])
        with self.assertRaises(FileExistsError):
            export(frd, out)
        frd.write_text(sample().replace("9999", ""))
        with self.assertRaises(ValueError):
            export(frd, self.d / "bad")
        self.assertFalse((self.d / "bad").exists())

    @unittest.skipUnless(os.getenv("CAE_CCX") and HAS_PV, "requires CAE_CCX and pyvista")
    def test_ccx_to_vtu(self):
        import pyvista as pv
        bar = Stretch(100, 10, 200000, .2, 8)
        (self.d / "test.inp").write_text(bar.deck())
        solve(self.d, executable(os.environ["CAE_CCX"]))
        result = export(self.d / "test.frd", self.d / "grids")
        self.assertEqual(len(result["frames"]), 10)
        grid = pv.read(self.d / "grids" / result["frames"][-1]["file"])
        self.assertEqual((grid.n_points, grid.n_cells), (36, 8))
        self.assertEqual(grid["DISP"][grid["node_id"] == 2][0, 0], 20)
        self.assertLess(abs(grid["von_Mises"].max() / 52800 - 1), .001)
        self.assertEqual(grid.field_data["value"][0], 1.)
