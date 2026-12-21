"""Compare adaptive observations with the exact quadratic Pareto curve."""

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

script = (
    Path(__file__).resolve().parents[1] / "skills/cae-optimization/scripts/acquire.py"
)


def objectives(x, y):
    return (x * x + y * y, (1 - x) ** 2 + y * y)


def write(path, header, rows):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    known = [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0), (0.25, 0.5), (0.75, 0.5)]
    write(
        root / "pool.csv",
        ["x", "y"],
        [(x, y) for x in np.linspace(0, 1, 41) for y in (0, 0.25, 0.5, 0.75, 1)],
    )
    truth = np.array([objectives(x, 0) for x in np.linspace(0, 1, 201)])

    def distance():
        arr = np.array([objectives(*pt) for pt in known])
        front = np.array(
            [
                r
                for r in arr
                if not np.any(np.all(arr <= r, axis=1) & np.any(arr < r, axis=1))
            ]
        )
        return float(np.linalg.norm(truth[:, None] - front, axis=-1).min(axis=1).mean())

    initial = distance()
    for _ in range(4):
        write(
            root / "train.csv",
            ["x", "y", "f", "g"],
            [(x, y, *objectives(x, y)) for x, y in known],
        )
        r = subprocess.check_output(
            [
                sys.executable,
                script,
                root / "train.csv",
                root / "pool.csv",
                "--axes",
                "x",
                "y",
                "--minimize",
                "f",
                "g",
            ]
        )
        d = json.loads(r)["untested"]
        known.append((d["x"], d["y"]))
    final = distance()
    print(json.dumps(dict(initial_igd=initial, final_igd=final, selected=known[5:])))
    if not final < initial:
        raise SystemExit(1)
