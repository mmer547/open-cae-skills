import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

manager = Path(__file__).resolve().parents[1] / "skills/cae-execution-manager/scripts"
sys.path.insert(0, str(manager))
import checkpoints

SST = ["U", "p", "k", "omega", "nut"]


def write_fields(folder, fields=SST):
    folder.mkdir(parents=True, exist_ok=True)
    for field in fields:
        (folder / field).write_text(field + "\n// ***** //\n")


class Checkpoints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.case = self.out / "case"
        self.catalog = self.out / "checkpoints.json"

    def index(self, ranks=1, **kwargs):
        def save(path, data):
            path.write_text(json.dumps(data))

        return checkpoints.index(self.case, ranks, SST, save, **kwargs)

    def test_incomplete_and_unindexed_times(self):
        write_fields(self.case / "0", ["U", "p"])
        write_fields(self.case / "1")
        write_fields(self.case / "2", ["U", "p", "k", "nut"])
        write_fields(self.case / "3")
        (self.case / "3/k").write_text("partial")
        self.index()
        self.assertEqual(set(json.loads(self.catalog.read_text())), {"0", "1"})
        write_fields(self.case / "4")
        self.assertEqual(self.index(restore=True), "1")
        self.assertEqual(checkpoints.times(self.case), {"0", "1"})
        self.assertTrue(next(self.out.glob("rollback-*/case-4/U")).is_file())

    def test_one_rank_missing_and_another_modified(self):
        for rank in ("processor0", "processor1"):
            for t in ("1", "2", "3"):
                write_fields(self.case / rank / t)
        self.index(2)
        (self.case / "processor1/3/nut").unlink()
        (self.case / "processor0/2/k").write_text("changed\n// ***** //\n")
        write_fields(self.case / "processor0/4")
        write_fields(self.case / "3")
        with self.assertRaisesRegex(ValueError, "changed checkpoint"):
            checkpoints.verify(self.case, 2, SST, "3")
        self.assertEqual(self.index(2, restore=True), "1")
        for root in checkpoints.rank_roots(self.case, 2):
            self.assertEqual(checkpoints.times(root), {"1"})
        self.assertFalse((self.case / "3").exists())

    def test_no_valid_checkpoint_preserves_evidence(self):
        write_fields(self.case / "0")
        self.index()
        original = self.catalog.read_bytes()
        (self.case / "0/U").write_text("changed")
        write_fields(self.case / "1")
        with self.assertRaisesRegex(ValueError, "no intact"):
            self.index(restore=True)
        self.assertEqual(self.catalog.read_bytes(), original)
        self.assertEqual(checkpoints.times(self.case), {"0", "1"})

    def test_verify_checks_optional_files_without_refreshing_hashes(self):
        write_fields(self.case / "1")
        extra = self.case / "1/phi"
        extra.write_text("original")
        self.index()
        extra.write_text("changed")
        self.index()
        with self.assertRaisesRegex(ValueError, "changed checkpoint"):
            checkpoints.verify(self.case, 1, SST, "1")
        extra.write_text("original")
        checkpoints.verify(self.case, 1, SST, "1")
        self.catalog.unlink()
        with self.assertRaisesRegex(ValueError, "missing checkpoint index"):
            checkpoints.verify(self.case, 1, SST, "1")

    @unittest.skipUnless(os.name == "posix", "execution manager requires fcntl")
    def test_retry_and_resume_through_manager(self):
        import run

        src = self.out / "source"
        write_fields(src / "0")
        (src / "constant/polyMesh").mkdir(parents=True)
        (src / "system").mkdir()
        (src / "system/controlDict").write_text(
            "application pimpleFoam; startFrom startTime; startTime 0; endTime 3; deltaT 1;"
        )
        case = self.out / "job/case"
        job = dict(name="job", case=str(src), retries=1, required_fields=SST[2:])

        def diverge():
            yield "Time = 1\n"
            write_fields(case / "1")
            yield "Time = 2\n"
            write_fields(case / "2", ["U", "p", "k", "nut"])
            yield "Solving for p, Initial residual = 1e9, Final residual = 1\n"

        def retry():
            self.assertFalse((case / "2").exists())
            control = (case / "system/controlDict").read_text()
            self.assertEqual(run.single(control, "startTime"), "1")
            self.assertEqual(run.single(control, "deltaT"), "0.5")
            yield "Time = 3\n"
            write_fields(case / "3")
            yield "End\n"

        def report(cmd, **kwargs):
            cmd[2].mkdir()
            (cmd[2] / "report.md").touch()
            return Mock(returncode=0)

        outputs = [["cells: 10\n", "Mesh OK.\n", "End\n"], diverge(), retry()]
        processes = [Mock(stdout=lines, returncode=0) for lines in outputs + [retry()]]
        with patch.object(run.subprocess, "Popen", side_effect=processes), patch.object(
            run.subprocess, "run", side_effect=report
        ), patch("finish.finish"):
            state = run.execute(job, self.out, run.identify(job), False)
            self.assertEqual(state["status"], "complete")
            self.assertEqual(run.execute(job, self.out, "pimpleFoam", True), state)
            (case / "3/omega").write_text("changed\n// ***** //\n")
            with self.assertRaisesRegex(ValueError, "changed checkpoint"):
                run.execute(job, self.out, "pimpleFoam", True)
            self.assertTrue((case / "3").exists())
            recovered = run.execute(job, self.out, "pimpleFoam", True, recover=True)
            self.assertEqual(recovered["status"], "complete")
            self.assertNotEqual(recovered["attempt"], state["attempt"])
            self.assertTrue(next(case.parent.glob("rollback-*/case-3/omega")).is_file())
