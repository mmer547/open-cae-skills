"""OpenCourant animation checks with an optional native converter regression."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/opencourant-assistant/scripts"
LISTING = (ROOT / "examples/opencourant.out").read_text(encoding="ascii")
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]), patch.dict(sys.modules):
    import visualize


def frame(time):
    # One rigid plane patch (no element ID) and one deactivated solid.
    rows = [
        "# vtk DataFile Version 3.0",
        "mock",
        "ASCII",
        "DATASET UNSTRUCTURED_GRID",
        "FIELD FieldData 2",
        "TIME 1 1 double",
        str(time),
        "CYCLE 1 1 int",
        "0",
        "POINTS 8 float",
        "0 0 0",
        "1 0 0",
        "1 1 0",
        "0 1 0",
        "0 0 1",
        "1 0 1",
        "1 1 1",
        "0 1 1",
        "CELLS 2 14",
        "4 0 1 2 3",
        "8 0 1 2 3 4 5 6 7",
        "CELL_TYPES 2",
        "9",
        "12",
        "POINT_DATA 8",
        "SCALARS NODE_ID int 1",
        "LOOKUP_TABLE default",
        *map(str, range(1, 9)),
        "VECTORS Displacement float",
        *(["0 0 0"] * 7),
        "3 4 0",
        "CELL_DATA 2",
    ]
    for field, val in [
        ("ELEMENT_ID", "42"),
        ("PART_ID", "1"),
        ("EROSION_STATUS", "0"),
        ("3DELEM_Element_status", "0"),
        ("3DELEM_Von_Mises", "0"),
        ("3DELEM_Plastic_Strain", "0.01"),
    ]:
        rows.extend([f"SCALARS {field} float 1", "LOOKUP_TABLE default", "0", val])
    rows.extend(["TENSORS 3DELEM_Stress float", *(["0 0 0"] * 6)])
    return "\n".join(rows) + "\n"


class Visualization(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def test_animation_does_not_interrupt_cycle_table(self):
        path = self.work / "example.out"
        path.write_text(
            LISTING.replace(
                "    1 1.200",
                " ANIMATION FILE: testA001 WRITTEN\n\n"
                " RESTART FILES: test_0001_[0001-0001].rst WRITTEN\n"
                " -------------\n\n    1 1.200",
            )
        )
        result = visualize.inspect(path, "engine")
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["animation_frames"], 1)
        self.assertEqual(result["status"], "completed")

    def test_native_frame_and_corrupt_arrays(self):
        path = self.work / "snapshot.vtk"
        data = frame(0.04)
        path.write_text(data)
        time, solid, deleted, metrics = visualize.read_frame(path)
        self.assertEqual((time, solid, deleted), (0.04, {42}, {42}))
        self.assertEqual(metrics["peak_displacement_m"], 5)
        self.assertEqual(metrics["peak_plastic_strain"], 0.01)
        for invalid in (
            data.replace("3 4 0", "3 4 NaN"),
            data.replace("5 6 7", "5 6 8"),
            data[:-7],
            data.replace("CELL_DATA 2", "CELL_DATA 3"),
        ):
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                visualize.read_frame(path)

    def test_incomplete_or_overlapping_frames(self):
        listing = LISTING.replace(
            "NORMAL TERMINATION",
            "ANIMATION FILE: barA001 WRITTEN\nANIMATION FILE: barA002 WRITTEN\nNORMAL TERMINATION",
        )
        (self.work / "bar_0001.out").write_text(listing)
        (self.work / "barA001").write_bytes(b"a")
        with self.assertRaisesRegex(ValueError, "missing or empty"):
            visualize.convert(self.work, "bar", None)
        (self.work / "barA002").write_bytes(b"b")
        tools = {"th_to_csv": Path(sys.executable)}

        def convert(cmd, stdout, **kwargs):
            stdout.write(frame(0).encode())

        with (
            patch.object(visualize.run, "installation", return_value=(tools, {})),
            patch.object(subprocess, "run", convert),
            self.assertRaisesRegex(ValueError, "increase"),
        ):
            visualize.convert(self.work, "bar", None)
        self.assertFalse((self.work / "vtk/bar.vtk.series").exists())

    def test_restart_uses_names_in_segment_listings(self):
        segments = []
        for i, name in enumerate(("barA001", "barA002", "barA001")):
            directory = self.work / str(i)
            directory.mkdir()
            path = directory / "engine.out"
            path.write_text(f"ANIMATION FILE: {name} WRITTEN\n")
            (directory / name).write_bytes(frame(i).encode())
            segments.append((directory, visualize.inspect(path, "engine")))
        tools = {"th_to_csv": Path(sys.executable)}

        def convert(cmd, cwd, stdout, **kwargs):
            stdout.write((cwd / cmd[1]).read_bytes())

        with (
            patch.object(visualize.run, "installation", return_value=(tools, {})),
            patch.object(subprocess, "run", convert),
        ):
            view = visualize.convert_frames(self.work, "bar", None, segments)
        self.assertEqual(view["frames"], 3)
        self.assertEqual(view["final_time_s"], 2)
        path.write_text(path.read_text() * 2)
        segments[-1] = (directory, visualize.inspect(path, "engine"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            visualize.convert_frames(self.work, "bar", None, segments)

    def cli(self, script, *args, code=0):
        trial = subprocess.run(
            [sys.executable, "-B", SCRIPTS / script, *args],
            cwd=self.work,
            capture_output=True,
            timeout=300,
            text=True,
            check=False,
        )
        self.assertEqual(trial.returncode, code, trial.stderr + trial.stdout)
        if code == 0:
            return json.loads(trial.stdout)
        self.assertNotIn("Traceback", trial.stderr)

    def test_generation_source_validation_and_fresh_output(self):
        self.cli("run.py", "src", "--case", "drop")
        path = self.work / "src/drop_0001.rad"
        original = path.read_bytes()
        result = self.cli(
            "visualize.py", "src", "out", "--frames", "10", "--start-s", ".044"
        )
        self.assertEqual(result["status"], "generated")
        self.assertNotIn("visualization", result)
        self.assertEqual(path.read_bytes(), original)
        self.assertIn("/ANIM/DT", (self.work / "out/drop_0001.rad").read_text())
        self.cli("visualize.py", "src", "out", code=2)
        self.cli("visualize.py", "src", "bad", "--frames", "1", code=2)
        self.cli("visualize.py", "src", "bad", "--start-s", "1", code=2)
        path.write_text("changed")
        self.cli("visualize.py", "src", "bad", code=2)
        self.assertFalse((self.work / "bad").exists())

    @unittest.skipUnless(
        os.getenv("OPENCOURANT_TEST_ROOT"), "set OPENCOURANT_TEST_ROOT"
    )
    def test_real_failure_series(self):
        self.cli("run.py", "src", "--case", "failure")
        root = Path(os.environ["OPENCOURANT_TEST_ROOT"]).resolve()
        result = self.cli(
            "visualize.py", "src", "run", "--frames", "12", "--execute", "--root", root
        )
        info = result["visualization"]
        self.assertEqual(info["deactivated_count"], 1)
        self.assertEqual(info["deactivated_ids"], [1])
        self.assertEqual(info["solids"], 2)
        self.assertGreater(info["peak_von_mises_Pa"], 250e6)
        self.assertGreater(info["peak_plastic_strain"], 0.01)
        index = self.work / "run" / info["collection"]
        items = json.loads(index.read_text())["files"]
        self.assertEqual(len(items), result["engine"]["animation_frames"])
        self.assertEqual(items[0]["time"], 0)
        self.assertEqual(visualize.read_frame(index.parent / items[-1]["name"])[2], {1})
        self.assertGreater(items[-1]["time"], result["observed"]["deactivated_s"])
        for item in items:
            self.assertEqual(
                visualize.read_frame(index.parent / item["name"])[0], item["time"]
            )
