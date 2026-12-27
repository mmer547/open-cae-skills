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
from frd_to_pyvista import elements, export, field, frames
from nonlinear import Stretch

HAS_PV = importlib.util.find_spec("pyvista") is not None


def node(i, xyz):
    return f" -1{i:10}" + "".join(f"{x:12.5E}" for x in xyz) + "\n"


def connectivity(ids):
    return " -2" + "".join(f"{i:10}" for i in ids) + "\n"


def sample():
    # Nonconsecutive mesh IDs and a different order in the result table.
    ids = (1, 3, 9, 7)
    text = "    1C\n    2C                             4                                     1\n"
    text += "".join(node(i, p) for i, p in zip(ids, [(0,0,0), (1,0,0), (0,1,0), (0,0,1)]))
    text += " -3\n    3C                             1                                     1\n"
    text += " -1        10    3    0    1\n" + connectivity(ids) + " -3\n"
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

    def test_ccx_222_solid_connectivity(self):
        # ASCII records from CalculiX 2.22 src/frd.c, numbered in INP order.
        # Use descending IDs so sorting cannot accidentally pass this check.
        cases = [
            (2, 13, [range(1, 7)]),
            (6, 24, [range(1, 11)]),
            (4, 25, [range(1, 11), [11, 12, 17, 18, 19, 20, 13, 14, 15, 16]]),
            (5, 26, [[1, 2, 3, 4, 5, 6, 7, 8, 9, 13], [14, 15, 10, 11, 12]]),
        ]
        for kind, vtk, rows in cases:
            with self.subTest(kind=kind):
                ids = [100 - i for i in range(1, sum(map(len, rows)) + 1)]
                text = f" -1        35{kind:5}    0    1\n"
                text += "".join(connectivity(100 - i for i in row) for row in rows)
                cells = elements(StringIO(text + " -3\n"), 1, set(ids))
                self.assertEqual(cells, {35: (vtk, ids)})

    def test_invalid_brick_continuation(self):
        header = " -1        35    4    0    1\n"
        first = connectivity(range(1, 11))
        second = connectivity(range(11, 21))
        for rows in (first, first + first, first + second + second,
                     first + second.replace("20", "21"), first + connectivity(range(11, 20)),
                     connectivity(range(1, 21)),
                     connectivity(range(1, 10)) + connectivity(range(10, 21))):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                elements(StringIO(header + rows + " -3\n"), 1, set(range(1, 21)))

    def test_reject_corrupt_or_unsupported_data(self):
        text = sample()
        for old, new in [("9999", ""), ("10    3    0", "10    7    0"),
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
    def test_ccx_mixed_solids_to_vtu(self):
        import pyvista as pv
        from vtkmodules.vtkCommonDataModel import (
            vtkQuadraticHexahedron, vtkQuadraticTetra, vtkQuadraticWedge, vtkWedge,
        )

        # Stretch separated VTK reference cells by 0.1% in Z. The inclined
        # face of the tetrahedron also needs its midside displacements imposed.
        cases = [("C3D6", vtkWedge()), ("C3D10", vtkQuadraticTetra()),
                 ("C3D20", vtkQuadraticHexahedron()), ("C3D20R", vtkQuadraticHexahedron()),
                 ("C3D15", vtkQuadraticWedge())]
        deck, boundary = [], ["ALL,1,2"]
        for elem, (name, cell) in enumerate(cases, 1):
            deck.append("*NODE,NSET=ALL")
            coords = cell.GetParametricCoords()
            ids = []
            for i, (x, y, z) in enumerate(zip(coords[::3], coords[1::3], coords[2::3]), 1):
                n = 100 * elem + i
                ids.append(str(n))
                deck.append(f"{n},{x + 2 * elem},{y},{z}")
                if z != .5 or name == "C3D10":
                    boundary.append(f"{n},3,3,{z * .001}")
            deck.append(f"*ELEMENT,TYPE={name},ELSET=ALL")
            deck.append(f"{elem}," + ",".join(ids[:15]) + ("," if len(ids) > 15 else ""))
            if len(ids) > 15:
                deck.append(",".join(ids[15:]))
        deck += ["*MATERIAL,NAME=MAT", "*ELASTIC", "200000,0.",
                 "*SOLID SECTION,ELSET=ALL,MATERIAL=MAT", "*STEP", "*STATIC",
                 "*BOUNDARY", *boundary, "*NODE FILE", "U", "*EL FILE", "S", "*END STEP"]
        (self.d / "test.inp").write_text("\n".join(deck) + "\n")
        solve(self.d, executable(os.environ["CAE_CCX"]))
        export(self.d / "test.frd", self.d / "grids")
        grid = pv.read(self.d / "grids/frame_00001.vtu")
        self.assertEqual(list(grid["element_id"]), [1, 2, 3, 4, 5])
        for elem, (name, expected) in enumerate(cases, 1):
            with self.subTest(name=name):
                cell = grid.get_cell(elem - 1)
                self.assertEqual(cell.type, expected.GetCellType())
                ids = [100 * elem + i + 1 for i in range(expected.GetNumberOfPoints())]
                self.assertEqual(list(grid["node_id"][cell.point_ids]), ids)
                for edge in cell.edges:
                    if edge.n_points == 3:
                        self.assertEqual(list(edge.points[2]), list(edge.points[:2].mean(axis=0)))
        self.assertLess(abs(grid["DISP"][:, 2] - .001 * grid.points[:, 2]).max(), 1e-8)
        self.assertLess(abs(grid["von_Mises"] / 200 - 1).max(), .001)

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
