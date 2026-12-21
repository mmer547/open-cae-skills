"""Bounded descent step using verified discrete-adjoint design derivatives."""

import argparse
import csv
import json
import math
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("gradients", type=Path)
p.add_argument("--fraction", type=float, default=0.02)
args = p.parse_args()
if not 0 < args.fraction <= 1:
    p.error("fraction must be in (0,1]")
design = {}
with args.gradients.open() as f:
    for row in csv.DictReader(f):
        key = row["variable"]
        x, g, lo, hi = [float(row[k]) for k in ("value", "dCd", "lower", "upper")]
        if (
            not key
            or key in design
            or not lo <= x <= hi
            or lo == hi
            or not all(map(math.isfinite, [x, g, lo, hi, g * (hi - lo)]))
        ):
            p.error("invalid value, gradient or bounds")
        design[key] = x, g, lo, hi
if not design:
    p.error("no variables")
norm = math.hypot(*(g * (hi - lo) for x, g, lo, hi in design.values()))
candidate = {}
delta = 0.0
for key, (x, g, lo, hi) in design.items():
    step = (hi - lo) * args.fraction * (g * (hi - lo) / norm) if norm else 0
    candidate[key] = max(lo, min(hi, x - step))
    delta += g * (candidate[key] - x)
print(
    json.dumps(
        dict(untested_design=candidate, linearized_drag_change=delta), allow_nan=False
    )
)
