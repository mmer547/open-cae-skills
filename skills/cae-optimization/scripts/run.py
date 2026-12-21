import argparse
import csv
import json
import math
from pathlib import Path

p = argparse.ArgumentParser(
    description="Rank measured designs by Pareto dominance and suggest midpoint refinements."
)

p.add_argument("source", type=Path)
for arg in ("min", "max", "axis"):
    p.add_argument("--" + arg, action="append", default=[])
p.add_argument("--limit", nargs=2, action="append", default=[])
a = p.parse_args()
keys = a.min + a.max
if not keys or len(set(keys)) != len(keys):
    p.error("distinct objectives required")


def num(x):
    y = float(x)
    if not math.isfinite(y):
        p.error("nonfinite")
    return y


items = []
seen = set()
known = set()
with a.source.open() as f:
    for row in csv.DictReader(f):
        k = row["case_id"]
        if not k or k in seen:
            p.error("invalid case_id")
        seen.add(k)
        x = tuple(num(row[t]) for t in a.axis)
        known.add(x)
        if any(num(row[t]) > num(v) for t, v in a.limit):
            continue
        items.append(
            (tuple(num(row[t]) * (1 if t in a.min else -1) for t in keys), k, x)
        )
front = []
for v, k, x in sorted(items):
    if not any(w != v and all(i <= j for i, j in zip(w, v)) for w, _, _ in front):
        front.append((v, k, x))
proposals = []
for left, right in zip(front, front[1:]):
    x = tuple(i / 2 + j / 2 for i, j in zip(left[2], right[2]))
    if x and x not in known:
        proposals.append(dict(zip(a.axis, x)))
        known.add(x)
print(
    json.dumps(
        dict(feasible=len(items), pareto=[k for _, k, _ in front], untested=proposals)
    )
)
