"""Screen a time,value CSV for periodicity, correlation and insufficient data."""

import argparse
import csv
import json
import math

import numpy as np
from scipy.signal import correlate, detrend, periodogram

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source")
a = p.parse_args()
x = []
y = []
warnings = []
with open(a.source) as f:
    for row in csv.DictReader(f):
        try:
            t, v = float(row["time"]), float(row["value"])
        except (ValueError, TypeError):
            warnings.append("missing")
            continue
        if not math.isfinite(t + v):
            warnings.append("missing")
            continue
        while x and x[-1] >= t:
            x.pop()
            y.pop()
            warnings.append("restart")
        x.append(t)
        y.append(v)
if len(x) < 8:
    print(
        json.dumps(
            dict(
                warnings=sorted(set(warnings + ["undersampled"])), period=None, tau=None
            )
        )
    )
    raise SystemExit
gaps = np.diff(x)
step = np.median(gaps)
if gaps.max() > 3 * step:
    warnings.append("large_gap")
n = min(200000, int(round((x[-1] - x[0]) / step)) + 1)
grid = np.linspace(x[0], x[-1], n)
dt = grid[1] - grid[0]
v = detrend(np.interp(grid, x, y))
period = tau = None
if np.std(v) > 1e-12 * max(1, np.max(np.abs(y))):
    freq, power = periodogram(v, fs=1 / dt, window="hann")
    idx = 1 + np.argmax(power[1:])
    if power[idx] / power.sum() > 0.2:
        period = float(1 / freq[idx])
        if period < 5 * dt or idx < 4:
            warnings.append("undersampled")
    ac = correlate(v, v, mode="full", method="fft")[n - 1 :]
    ac /= ac[0]
    stop = next((i for i in range(1, n) if ac[i] <= 0), n)
    tau = float(dt * (0.5 + ac[1:stop].sum()))
    if 20 * tau > x[-1] - x[0]:
        warnings.append("few_independent_samples")
else:
    warnings.append("no_fluctuation")
print(
    json.dumps(
        dict(period=period, tau=tau, warnings=sorted(set(warnings)), samples=len(x))
    )
)
