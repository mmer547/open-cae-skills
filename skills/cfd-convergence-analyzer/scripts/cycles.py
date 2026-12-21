"""Per-time last samples and a Student interval across complete cycles."""

import argparse
import csv
import json
import math

import numpy as np
from scipy.stats import t

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("file")
p.add_argument("--period", type=float, required=True)
p.add_argument("--half-width", type=float, required=True)
p.add_argument("--min-cycles", type=int, default=8)
a = p.parse_args()
if not a.period > 0 or not a.half_width > 0 or a.min_cycles < 3:
    p.error("invalid criteria")
rows = {}
with open(a.file) as f:
    for row in csv.DictReader(f):
        x, y = float(row["time"]), float(row["value"])
        if not math.isfinite(x + y):
            p.error("nonfinite sample")
        if rows and x < next(reversed(rows)):
            p.error("split restart traces")
        rows[x] = y
x = np.array(list(rows))
y = np.array(list(rows.values()))
if len(x) < 2 or np.diff(x).max() > a.period / 8:
    p.error("insufficient resolution")
means = []
for i in range(int((x[-1] - x[0]) / a.period)):
    lo = x[0] + i * a.period
    hi = lo + a.period
    z = np.r_[lo, x[(x > lo) & (x < hi)], hi]
    means.append(np.trapezoid(np.interp(z, x, y), z) / a.period)
n = len(means)
result = dict(cycles=n, samples=len(x), stop=False)
if n >= a.min_cycles:
    w = float(t.ppf(0.975, n - 1) * np.std(means, ddof=1) / np.sqrt(n))
    avg = float(np.mean(means))
    result.update(
        mean=avg,
        interval95=[avg - w, avg + w],
        stop=w <= a.half_width
        and abs(np.mean(means[: n // 2]) - np.mean(means[n // 2 :]))
        <= 2 * a.half_width,
    )
    result["stop"] = bool(result["stop"])
print(json.dumps(result))
