"""Duration-weighted batch means with restart handling."""

import argparse
import csv
import json
import math

import numpy as np
from scipy.stats import t

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("csv")
p.add_argument("--block", type=float, required=True, help="block duration or period")
p.add_argument("--start", type=float)
a = p.parse_args()
times = []
values = []
dropped = 0
with open(a.csv) as file:
    for row in csv.DictReader(file):
        x, y = float(row["time"]), float(row["value"])
        if not math.isfinite(x + y):
            p.error("invalid sample")
        while times and times[-1] >= x:
            times.pop()
            values.pop()
            dropped += 1
        times.append(x)
        values.append(y)
if len(times) < 3 or not 0 < a.block < math.inf:
    p.error("need samples and a positive duration")
start = times[0] if a.start is None else a.start
n = math.floor((times[-1] - start) / a.block + 1e-10)
if start < times[0] or not 3 <= n <= 100000:
    p.error("need 3 to 100000 complete blocks")
edges = start + a.block * np.arange(n + 1)
grid = np.union1d(edges, times)
v = np.interp(grid, times, values)
integrals = np.r_[0, np.cumsum(np.diff(grid) * (v[1:] + v[:-1]) / 2)]
means = np.diff(integrals[np.searchsorted(grid, edges)]) / a.block
avg = float(means.mean())
delta = float(t.ppf(0.975, n - 1) * means.std(ddof=1) / math.sqrt(n))
print(
    json.dumps(
        dict(
            mean=avg,
            ci95=[avg - delta, avg + delta],
            blocks=n,
            dropped=dropped,
            start=start,
            end=float(edges[-1]),
            max_gap=float(max(np.diff(times))),
            block_means=means.tolist(),
        ),
        allow_nan=False,
    )
)
