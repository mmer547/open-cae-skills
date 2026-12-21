"""Select an untested point by optimistic distance to the ideal point."""

import argparse
import csv
import json

import numpy as np
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("measured")
p.add_argument("candidates")
p.add_argument("--axes", nargs="+", required=True)
p.add_argument("--minimize", nargs="+", required=True)
p.add_argument("--beta", type=float, default=1.0)
a = p.parse_args()


def read(path, names):
    with open(path) as f:
        arr = np.array([[float(r[n]) for n in names] for r in csv.DictReader(f)])
    if not len(arr) or not np.isfinite(arr).all():
        p.error("empty or nonfinite data")
    return arr


x = read(a.measured, a.axes)
y = read(a.measured, a.minimize)
candidates = read(a.candidates, a.axes)
if len(x) < 3 or len(np.unique(x, axis=0)) != len(x) or not 0 <= a.beta < np.inf:
    p.error("need unique observations and nonnegative beta")
known = set(map(tuple, x))
pool = np.unique([row for row in candidates if tuple(row) not in known], axis=0)
if not len(pool):
    p.error("no untested candidates")
scale = np.ptp(np.vstack([x, pool]), axis=0)
if np.any(scale == 0):
    p.error("constant design axis")
gp = GaussianProcessRegressor(
    kernel=Matern(length_scale=0.4, nu=2.5),
    alpha=1e-8,
    normalize_y=True,
    optimizer=None,
)
mu, std = gp.fit(x / scale, y).predict(pool / scale, return_std=True)
mu = mu.reshape(len(pool), -1)
std = std.reshape(mu.shape)
score = ((mu - a.beta * std) - y.min(axis=0)) / np.where(
    np.ptp(y, axis=0) > 0, np.ptp(y, axis=0), 1
)
idx = int(np.argmin(score.max(axis=1)))
print(
    json.dumps(
        dict(
            untested=dict(zip(a.axes, pool[idx].tolist())),
            mean=dict(zip(a.minimize, mu[idx].tolist())),
            std=dict(zip(a.minimize, std[idx].tolist())),
            beta=a.beta,
        )
    )
)
