"""Check conforming subdivision and exercise the optional Gmsh reader."""

import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/opencourant-assistant/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import drop_test as drop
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

    def test_part_ranges_and_face_connectivity(self):
        b = mesh.subdivide(POINTS, [(1, 2, 3, 4), (1, 3, 2, 5)])["bricks"]
        parts = [
            {"id": 1, "first_solid": 1, "last_solid": 4},
            {"id": 2, "first_solid": 5, "last_solid": 8},
        ]
        self.assertEqual(
            mesh.interfaces(b, parts, "bonded"),
            [{"parts": [1, 2], "shared_nodes": 7, "shared_faces": 3}],
        )
        with self.assertRaisesRegex(ValueError, "separated"):
            mesh.interfaces(b, parts, "independent")
        for changed in (
            {"id": 1},
            {"first_solid": 4},
            {"last_solid": 9},
            {"last_solid": 7},
        ):
            with self.assertRaises(ValueError):
                mesh.interfaces(b, [parts[0], {**parts[1], **changed}], "bonded")
        detached = b[:4] + [[n + 30 for n in brick] for brick in b[4:]]
        self.assertEqual(mesh.interfaces(detached, parts, "independent"), [])
        with self.assertRaisesRegex(ValueError, "shared faces"):
            mesh.interfaces(detached, parts, "bonded")
        with self.assertRaisesRegex(ValueError, "disconnected"):
            mesh.interfaces(detached, [{**parts[0], "last_solid": 8}], "bonded")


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

    def boxes(self, filename, *origins):
        import gmsh

        source = self.work / filename
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.add("boxes")
            for origin in origins:
                gmsh.model.occ.addBox(*origin, 10, 10, 10)
            gmsh.model.occ.synchronize()
            gmsh.write(str(source))
        finally:
            gmsh.finalize()
        return source

    def test_bonded_assembly_and_decks(self):
        source = self.boxes("stack.step", (0, 0, 0), (0, 0, 10))
        self.assertIn(
            "--assembly", self.cli(source, "implicit", "--size-m", ".01", code=2)
        )
        result = self.cli(source, "stack", "--size-m", ".01", "--assembly", "bonded")
        self.assertEqual(
            result["source_sha256"], hashlib.sha256(source.read_bytes()).hexdigest()
        )
        assembly = result["assembly"]
        a, b = assembly["parts"]
        self.assertEqual([a["id"], b["id"]], [1, 2])
        self.assertEqual([a["solid_index"], b["solid_index"]], [1, 2])
        for part in (a, b):
            self.assertEqual(part["source_sha256"], result["source_sha256"])
            self.assertAlmostEqual(part["quality"]["volume_m3"] * 1e6, 1)
            self.assertAlmostEqual(part["reference_volume_m3"] * 1e6, 1)
        (link,) = assembly["interfaces"]
        self.assertGreater(link["shared_faces"], 0)
        self.assertEqual(
            a["quality"]["node_count"]
            + b["quality"]["node_count"]
            - link["shared_nodes"],
            len(result["nodes_m"]),
        )
        path = self.work / "stack/mesh.json"
        out, decks, _ = drop.prepare(
            drop.imported(path), dict(drop.DEFAULTS, approach=0.0005), 1, 0
        )
        self.assertEqual(out["mesh"]["parts"], 2)
        self.assertAlmostEqual(out["reference"]["mass_kg"], 0.002)
        for deck in decks.values():
            for part in (a, b):
                self.assertIn(f"/PART/{part['id']}\n", deck)
                section = deck.split(f"/BRICK/{part['id']}\n")[1].split("/")[0]
                self.assertEqual(
                    [int(row[:10]) for row in section.splitlines()],
                    list(range(part["first_solid"], part["last_solid"] + 1)),
                )
        for record, field in (
            (link, "shared_faces"),
            (b, "first_solid"),
            (a["quality"], "volume_m3"),
        ):
            record[field] += 1
            path.write_text(json.dumps(result))
            with self.assertRaises(ValueError):
                drop.imported(path)
            record[field] -= 1

    def test_chain_with_partial_faces(self):
        a = self.boxes("low.step", (0, 0, 0))
        b = self.boxes("high.step", (0, 0, 20))
        c = self.boxes("middle.step", (5, 0, 10))
        result = self.cli(
            a,
            "chain",
            "--size-m",
            ".008",
            "--add-step",
            b,
            "--add-step",
            c,
            "--assembly",
            "bonded",
        )
        assembly = result["assembly"]
        self.assertEqual([s["parts"] for s in assembly["interfaces"]], [[1, 3], [2, 3]])
        self.assertEqual([s["source_index"] for s in assembly["parts"]], [1, 2, 3])
        self.assertAlmostEqual(result["quality"]["volume_m3"] * 1e6, 3)
        xyz, bricks, _, _ = drop.imported(self.work / "chain/mesh.json")
        nodes = [
            {i for b in bricks[p["first_solid"] - 1 : p["last_solid"]] for i in b}
            for p in assembly["parts"]
        ]
        for i, height in enumerate((0.01, 0.02)):
            shared = nodes[i] & nodes[2]
            self.assertEqual(len(shared), assembly["interfaces"][i]["shared_nodes"])
            for k in shared:
                x, _, z = xyz[k - 1]
                self.assertAlmostEqual(z, height)
                self.assertTrue(0.005 - 1e-10 <= x <= 0.01 + 1e-10)

    def test_multiple_inputs_and_independent_exports(self):
        a = self.boxes("a.stp", (0, 0, 0))
        b = self.boxes("b.step", (0, 0, 20))
        args = ["--size-m", ".01", "--add-step", b, "--assembly"]
        self.assertIn("shared faces", self.cli(a, "bad", *args, "bonded", code=2))
        result = self.cli(a, "detached", *args, "independent")
        digests = [hashlib.sha256(p.read_bytes()).digest() for p in (a, b)]
        self.assertEqual(
            result["source_sha256"], hashlib.sha256(b"".join(digests)).hexdigest()
        )
        self.assertEqual(result["assembly"]["interfaces"], [])
        path = self.work / "detached/mesh.json"
        with self.assertRaisesRegex(ValueError, "separately"):
            drop.imported(path)
        del result["assembly"]
        path.write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "disconnected"):
            drop.imported(path)
        for i, digest in enumerate(digests, 1):
            imported = drop.imported(self.work / f"detached/part-{i}/mesh.json")
            self.assertEqual(imported[3]["source_part"], i)
            self.assertEqual(imported[3]["source_sha256"], digest.hex())
            out, _, _ = drop.prepare(
                imported, dict(drop.DEFAULTS, approach=0.0005), 1, 0
            )
            self.assertAlmostEqual(out["reference"]["mass_kg"], 0.001)
            self.assertEqual(out["mesh"]["parts"], 1)

    def test_reject_ambiguous_interfaces(self):
        for mode, origin, reason in (
            ("bonded", (0, 0, 5), "overlapping"),
            ("bonded", (10, 10, 0), "edge or vertex"),
            ("independent", (0, 0, 10), "separated"),
        ):
            with self.subTest(origin=origin):
                source = self.boxes("input.step", (0, 0, 0), origin)
                self.assertIn(
                    reason,
                    self.cli(
                        source, "bad", "--size-m", ".01", "--assembly", mode, code=2
                    ),
                )
                self.assertFalse((self.work / "bad").exists())

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_bonded_drop(self):
        source = self.boxes("pair.step", (0, 0, 0), (0, 0, 10))
        mesh = self.cli(source, "pair", "--size-m", ".01", "--assembly", "bonded")
        folder = self.work / "drop"
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                SCRIPTS / "drop_test.py",
                folder,
                "--mesh",
                self.work / "pair/mesh.json",
                "--execute",
                "--root",
                os.environ["OPENCOURANT_TEST_ROOT"],
                "--frames",
                "8",
                "--approach",
                ".0005",
                "--failure-strain",
                ".025",
            ],
            text=True,
            capture_output=True,
            check=False,
            timeout=360,
        )
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        out = json.loads(p.stdout)
        self.assertEqual(out["status"], "within_limits")
        self.assertEqual(out["response"], "element_deletion")
        self.assertFalse(out["runs"]["control"]["observed"]["deleted_ids"])
        expected = {
            i: part["id"]
            for part in mesh["assembly"]["parts"]
            for i in range(part["first_solid"], part["last_solid"] + 1)
        }
        for name, run in out["runs"].items():
            self.assertAlmostEqual(run["observed"]["mass_kg"], 0.002)
            self.assertEqual(
                run["observed"]["deleted_ids"], run["visualization"]["deactivated_ids"]
            )
            vtk = next((folder / name / "vtk").glob("*.vtk")).read_text()

            def field(key, vtk=vtk):
                section = vtk.split(f"SCALARS {key} int 1")[1].split(
                    "LOOKUP_TABLE default"
                )[1]
                return map(int, section.split("SCALARS")[0].split())

            # The two floor quads have element number zero.
            self.assertEqual(
                {i: j for i, j in zip(field("ELEMENT_ID"), field("PART_ID")) if i},
                expected,
            )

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
            self.assertEqual(
                result["source_sha256"], hashlib.sha256(source.read_bytes()).hexdigest()
            )
            self.assertAlmostEqual(result["quality"]["volume_m3"] * 1e6, 1)
            self.assertAlmostEqual(max(x for x, y, z in result["nodes_m"]), 0.01)
        args = ["--stl-unit", "mm", "--size-m", ".004"]
        self.assertIn(
            "STEP inputs only",
            self.cli(source, "bad", *args, "--assembly", "bonded", code=2),
        )
        self.cli(source, "mm", *args, code=2)
        self.cli(source, "bad", "--size-m", ".001", code=2)
        self.cli(source, "bad", *args, "--min-quality", "1", code=2)
        self.cli(source, "bad", *args, "--max-bricks", "4", code=2)
        source.write_text(cube(10, opened=True), encoding="ascii")
        self.assertIn("open STL", self.cli(source, "bad", *args, code=2))
        self.assertFalse((self.work / "bad").exists())
