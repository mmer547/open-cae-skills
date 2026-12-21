"""Area weighted patch design and measured prism coverage."""

import argparse
import csv
import json
import math

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source")
for k in ("target", "thickness", "growth"):
    p.add_argument("--" + k, required=True, type=float)
for k in ("cap", "base", "actual"):
    p.add_argument("--" + k, required=True, type=int)
a = p.parse_args()
if min(a.target, a.thickness, a.base, a.cap, a.actual) <= 0 or a.growth < 1:
    p.error("invalid layer settings")
patches = {}
with open(a.source) as f:
    for r in csv.DictReader(f):
        area, y, h = float(r["area"]), float(r["yplus"]), float(r["first"])
        layers = int(r["layers"])
        if not all(0 < x < math.inf for x in (area, y, h)) or layers < 0:
            p.error("invalid measurement")
        patches.setdefault(r["patch"], []).append((area, a.target * h / y, layers))
if not patches:
    p.error("no samples")
out = {}
total = a.base
for key, rows in patches.items():
    area = sum(r[0] for r in rows)
    first = sum(w * h for w, h, _ in rows) / area
    n = 0
    thickness = 0
    while thickness < a.thickness and n < 1000:
        thickness += first * a.growth**n
        n += 1
    if thickness < a.thickness:
        p.error("too many layers")
    total += n * len(rows)
    out[key] = dict(
        first_m=first,
        target_layers=n,
        missing_area_fraction=sum(w for w, h, l in rows if not l) / area,
        short_area_fraction=sum(w for w, h, l in rows if l < n) / area,
    )
print(
    json.dumps(
        dict(
            patches=out,
            actual_cells=a.actual,
            actual_over_cap=a.actual > a.cap,
            proposed_cells=total,
            proposed_over_cap=total > a.cap,
        ),
        allow_nan=False,
    )
)
