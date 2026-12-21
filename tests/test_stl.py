import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/stl-geometry-inspector/scripts/inspect_stl.py"
POINTS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (0, -1, 0)]
TETRA = ["021", "013", "032", "123"]


class STLTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sample.stl"

    def write(self, faces):
        with self.path.open("wb") as f:
            f.write(struct.pack("<80sI", b"solid binary", len(faces)))
            for face in faces:
                xyz = [x for i in face for x in POINTS[int(i)]]
                f.write(struct.pack("<12fH", 0, 0, 0, *xyz, 0))

    def run_cli(self, code=0, *options):
        before = self.path.read_bytes()
        r = subprocess.run([sys.executable, CLI, self.path, *options],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stderr)
        self.assertEqual(before, self.path.read_bytes())
        if code != 2:
            return json.loads(r.stdout)

    def test_ascii(self):
        self.path = ROOT / "examples/tetrahedron.stl"
        data = self.run_cli(0, "--strict")
        self.assertEqual(data["unit"], "unknown")
        self.assertEqual(data["dimensions"], [1, 1, 1])
        self.assertAlmostEqual(data["surface_area"], (3 + math.sqrt(3)) / 2)

    def test_binary_solid_header(self):
        self.write(TETRA)
        data = self.run_cli(0, "--unit", "mm", "--strict")
        self.assertEqual(data["format"], "binary")
        self.assertEqual(data["unit"], "mm")
        self.assertEqual(data["vertices"], 4)

    def test_defects(self):
        for faces, key, expected in [
            (TETRA[:-1], "boundary_edges", 3),
            (TETRA + ["120"], "duplicate_faces", 1),
            (TETRA + ["010"], "degenerate_faces", 1),
            (TETRA + ["014"], "non_manifold_edges", 1),
            (TETRA[:-1] + ["321"], "winding_conflicts", 3),
        ]:
            with self.subTest(key=key):
                self.write(faces)
                data = self.run_cli(1, "--strict")
                self.assertEqual(data["issues"][key], expected)
                self.assertEqual(data["status"], "review")

    def test_bad_inputs(self):
        self.write(TETRA)
        example = (ROOT / "examples/tetrahedron.stl").read_bytes()
        for raw in [b"", self.path.read_bytes()[:-1], b"solid x",
                    example.replace(b"vertex 0", b"vertex nan", 1)]:
            self.path.write_bytes(raw)
            self.run_cli(2)
