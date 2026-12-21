"""Estimate prism-layer geometry and incremental cell budget."""

import argparse
import csv
import json
import math
import re

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("data")
p.add_argument("--patch")
for key in ["first", "target", "growth", "thickness"]:
    p.add_argument("--" + key, type=float, required=True)
for key in ["faces", "base", "cap"]:
    p.add_argument("--" + key, type=int, required=True)
a = p.parse_args()
with open(a.data) as f:
    if a.patch:
        text = re.sub(r"/\*.*?\*/|//[^\n]*", "", f.read(), flags=re.S)
        block = re.search(r"(?m)^\s*" + re.escape(a.patch) + r"\s*\{([^{}]*)\}", text)
        values = (
            re.search(
                r"value\s+nonuniform\s+List<scalar>\s+(\d+)\s*\(([^)]*)\)", block[1]
            )
            if block
            else None
        )
        if not values:
            p.error("expected a nonuniform ASCII patch")
        ys = sorted(map(float, values[2].split()))
        if len(ys) != int(values[1]):
            p.error("wrong patch length")
    else:
        ys = sorted(float(r["yplus"]) for r in csv.DictReader(f))
if (
    not ys
    or not all(
        0 < x < math.inf
        for x in ys + [a.first, a.target, a.growth, a.thickness, a.faces, a.base, a.cap]
    )
    or a.growth < 1
):
    p.error("positive values and growth >=1 required")
q = ys[math.ceil(len(ys) * 0.95) - 1]
h = a.first * a.target / q
total = 0
n = 0
while total < a.thickness and n < 1000:
    total += h * a.growth**n
    n += 1
if total < a.thickness:
    p.error("more than 1000 layers")
cells = a.base + a.faces * n
print(
    json.dumps(
        dict(
            sample_count=len(ys),
            yplus_p95=q,
            first_m=h,
            layers=n,
            thickness_m=total,
            estimated_cells=cells,
            max_affordable_layers=max(0, (a.cap - a.base) // a.faces),
            status="within_estimate" if cells <= a.cap else "over_budget",
        ),
        allow_nan=False,
    )
)
