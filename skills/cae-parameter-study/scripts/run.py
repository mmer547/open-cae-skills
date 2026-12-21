import argparse
import csv
import itertools
import json
import math
import random
import re
from pathlib import Path

p = argparse.ArgumentParser(
    description="Write reproducible full factorial or Latin hypercube design tables."
)

p.add_argument("output", type=Path)
p.add_argument("--axis", nargs=4, action="append", required=True)
p.add_argument("--lhs", action="store_true")
p.add_argument("--seed", type=int, default=42)
a = p.parse_args()
rng = random.Random(a.seed)
axes = {}
for name, l, h, n in a.axis:
    l, h, n = float(l), float(h), int(n)
    if (
        name in axes
        or name == "case_id"
        or not re.fullmatch("[A-Za-z][A-Za-z0-9_]*", name)
        or not math.isfinite(h - l)
        or l >= h
        or not 2 <= n <= 100000
    ):
        p.error("invalid axis")
    axes[name] = (l, h, n)
counts = [v[2] for v in axes.values()]
if a.lhs and len(set(counts)) != 1:
    p.error("use equal sample counts")
size = counts[0] if a.lhs else math.prod(counts)
if size > 100000:
    p.error("reduce design size")
cols = []
for l, h, n in axes.values():
    col = [
        l + (h - l) * ((i + rng.random()) / n if a.lhs else i / (n - 1))
        for i in range(n)
    ]
    if a.lhs:
        rng.shuffle(col)
    cols.append(col)
with a.output.open("x", newline="") as f:
    w = csv.writer(f)
    w.writerow(["case_id", *axes])
    for i, row in enumerate(zip(*cols) if a.lhs else itertools.product(*cols), 1):
        w.writerow([i, *row])
print(json.dumps(dict(cases=size, seed=a.seed if a.lhs else None)))
