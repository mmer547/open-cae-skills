"""Submit a trusted batch, cancel a job or repartition reconstructed fields."""

import argparse
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("action", choices=["submit", "cancel", "split", "compare"])
p.add_argument("source")
p.add_argument("target", nargs="?", type=Path)
p.add_argument("--ranks", type=int, default=2)
p.add_argument("--end", type=float)
p.add_argument("--tol", type=float, default=1e-5)
p.add_argument("--execute", action="store_true")
a = p.parse_args()
if a.action != "cancel" and not a.target:
    p.error("missing target")
if a.action == "split" and Path(a.source).resolve() in a.target.resolve().parents:
    p.error("target inside source")
if a.ranks < 1:
    p.error("positive ranks")
if a.action == "submit":
    cmd = [
        "sbatch",
        "--parsable",
        "-N",
        "1",
        "-n",
        str(a.ranks),
        "--wrap",
        shlex.join(
            [
                sys.executable,
                str(Path(__file__).with_name("run.py").resolve()),
                a.source,
                str(a.target),
                "--execute",
            ]
        ),
    ]
elif a.action == "cancel":
    if not a.source.isdigit():
        p.error("numeric job ID")
    cmd = ["scancel", a.source]
elif a.action == "split":
    cmd = ["decomposePar", "-case", str(a.target), "-latestTime"]
    if a.execute:
        shutil.copytree(
            a.source,
            a.target,
            ignore=shutil.ignore_patterns(
                "processor[0-9]*", "attempt-*", "postProcessing"
            ),
        )
        if a.end is not None:
            from run import edit, snapshot

            t = snapshot(a.target, 1)
            if not float(t) < a.end < float("inf"):
                p.error("invalid end time")
            control = a.target / "system/controlDict"
            edit(control, "startFrom", "startTime")
            edit(control, "startTime", t)
            edit(control, "endTime", a.end)
        (a.target / "system/decomposeParDict").write_text(
            "FoamFile { version 2.0; format ascii; class dictionary; object decomposeParDict; }\nnumberOfSubdomains %d; method simple; simpleCoeffs { n (%d 1 1); delta 0.001; }"
            % (a.ranks, a.ranks)
        )
else:
    import numpy as np

    def read(path):
        raw = re.search(
            r"internalField\s+nonuniform\s+List<vector>\s+(\d+)\s*\((.*?)\)\s*;",
            Path(path).read_text(),
            re.S,
        )
        return np.fromstring(
            raw[2].replace("(", " ").replace(")", " "), sep=" "
        ).reshape(int(raw[1]), 3)

    x, y = read(a.source), read(a.target)
    if x.shape != y.shape:
        p.error("different mesh sizes")
    error = np.max(abs(x - y))
    print("max |delta U|", error)
    sys.exit(0 if error <= a.tol else 1)
print(shlex.join(cmd))
if a.execute:
    subprocess.run(cmd, check=True)
