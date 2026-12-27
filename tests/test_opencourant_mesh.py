"""Check conforming subdivision and exercise the optional Gmsh reader."""

import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/opencourant-assistant/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import volume_mesh as mesh

FACES = [
    (0, 3, 2, 1),
    (4, 5, 6, 7),
    (0, 1, 5, 4),
    (1, 2, 6, 5),
    (2, 3, 7, 6),
    (3, 0, 4, 7),
]
POINTS = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0), 4: (0, 0, 1), 5: (0, 0, -1)}


def cube(length, opened=False):
    nodes = [
        (length * x, length * y, length * z)
        for z in (0, 1)
        for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))
    ]
    lines = ["solid cube"]
    for a, b, c, d in FACES[int(opened) :]:
        for tri in ((a, b, c), (a, c, d)):
            lines.extend(["facet normal 0 0 0", "outer loop"])
            lines.extend("vertex " + " ".join(map(str, nodes[i])) for i in tri)
            lines.extend(["endloop", "endfacet"])
    return "\n".join([*lines, "endsolid cube", ""])


class Mesh(unittest.TestCase):
    def test_shared_faces_and_child_volumes(self):
        result = mesh.subdivide(POINTS, [(1, 2, 3, 4), (1, 3, 2, 5)])
        self.assertEqual(len(result["bricks"]), 8)
        self.assertEqual(len(result["nodes_m"]), 23)
        faces = Counter()
        for ids in result["bricks"]:
            self.assertEqual(len(set(ids)), 8)
            faces.update(tuple(sorted(ids[i] for i in side)) for side in FACES)
            points = [result["nodes_m"][tag - 1] for tag in ids]
            # Reintegrate each brick about its body diagonal.
            ring = (1, 2, 3, 7, 4, 5, 1)
            volume = (
                sum(
                    mesh.determinant(points[0], points[i], points[j], points[6])
                    for i, j in zip(ring, ring[1:])
                )
                / 6
            )
            self.assertAlmostEqual(volume, 1 / 24)
        self.assertEqual(Counter(faces.values()), {1: 18, 2: 15})
        self.assertAlmostEqual(result["quality"]["volume_m3"], 1 / 3)

    def test_invalid_tets_and_shell(self):
        positive = (1, 2, 3, 4)
        for tets in [[], [(1, 3, 2, 4)], [(1, 2, 1, 4)], [positive, positive]]:
            with self.assertRaises(ValueError):
                mesh.subdivide(POINTS, tets)
        faces = [(1, 3, 2), (1, 2, 4), (1, 4, 3), (2, 3, 4)]
        self.assertAlmostEqual(mesh.shell_volume(POINTS, faces), 1 / 6)
        for broken in (
            faces[1:],
            faces + [faces[0]],
            [(1, 2, 3), *faces[1:]],
            [(1, 1, 2)],
        ):
            with self.assertRaises(ValueError):
                mesh.shell_volume(POINTS, broken)
        other = [tuple(k + 5 for k in tri) for tri in faces]
        points = {**POINTS, **{k + 5: (x + 3, y, z) for k, (x, y, z) in POINTS.items()}}
        with self.assertRaisesRegex(ValueError, "connected"):
            mesh.shell_volume(points, faces + other)


@unittest.skipUnless(importlib.util.find_spec("gmsh"), "requires Gmsh")
class MeshImport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def cli(self, source, target, *options, code=0):
        output = self.work / target
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                SCRIPTS / "volume_mesh.py",
                source,
                output,
                *options,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        if code:
            self.assertIn("error:", p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            return p.stderr
        result = json.loads((output / "mesh.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(p.stdout)["quality"], result["quality"])
        self.assertEqual(len(result["bricks"]), result["quality"]["brick_count"])
        return result

    def test_step_plate_with_bore(self):
        import gmsh

        source = self.work / "plate.step"
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("plate")
            occ = gmsh.model.occ
            base = occ.addBox(0, 0, 0, 20, 16, 8)
            hole = occ.addCylinder(10, 8, -1, 0, 0, 10, 3)
            occ.cut([(3, base)], [(3, hole)])
            occ.synchronize()
            gmsh.write(str(source))
        finally:
            gmsh.finalize()
        result = self.cli(source, "holed", "--size-m", ".006", "--min-quality", ".01")
        expected = (20 * 16 - 9 * math.pi) * 8 * 1e-9
        self.assertAlmostEqual(result["reference_volume_m3"] / expected, 1, places=9)
        self.assertLessEqual(abs(result["quality"]["volume_m3"] / expected - 1), 0.02)
        self.assertGreaterEqual(
            result["quality"]["min_scaled_corner_jacobian"],
            result["initial"].get("min_scaled_corner_jacobian", 0),
        )
        self.cli(
            source, "bad", "--size-m", ".006", "--max-volume-error", ".00001", code=2
        )
        self.assertFalse((self.work / "bad").exists())

    def test_stl_units_and_rejection(self):
        source = self.work / "cube.stl"
        for unit, scale in (("m", 0.01), ("mm", 10)):
            source.write_text(cube(scale), encoding="ascii")
            result = self.cli(source, unit, "--stl-unit", unit, "--size-m", ".004")
            self.assertAlmostEqual(result["quality"]["volume_m3"] * 1e6, 1)
            self.assertAlmostEqual(max(x for x, y, z in result["nodes_m"]), 0.01)
        args = ["--stl-unit", "mm", "--size-m", ".004"]
        self.cli(source, "mm", *args, code=2)
        self.cli(source, "bad", "--size-m", ".001", code=2)
        self.cli(source, "bad", *args, "--min-quality", "1", code=2)
        self.cli(source, "bad", *args, "--max-bricks", "4", code=2)
        source.write_text(cube(10, opened=True), encoding="ascii")
        self.assertIn("open STL", self.cli(source, "bad", *args, code=2))
        self.assertFalse((self.work / "bad").exists())
