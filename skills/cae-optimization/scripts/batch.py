"""Batch lower confidence bound selection on candidates with known constraints."""

import numpy as np
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern


def pick(x, y, candidates, size, beta=1.0):
    if (
        not 1 <= size <= len(candidates)
        or len(x) < 3
        or not np.isfinite(beta)
        or beta < 0
    ):
        raise ValueError("invalid size or beta")
    scale = np.ptp(np.vstack((x, candidates)), axis=0)
    if np.any(scale == 0):
        raise ValueError("constant axis")
    gp = GaussianProcessRegressor(
        kernel=Matern(0.4, nu=2.5), normalize_y=True, optimizer=None, alpha=1e-8
    )
    mu, sig = gp.fit(x / scale, y).predict(candidates / scale, return_std=True)
    score = (
        (
            mu.reshape(len(candidates), -1)
            - beta * sig.reshape(len(candidates), -1)
            - y.min(0)
        )
        / np.maximum(np.ptp(y, axis=0), 1e-12)
    ).max(1)
    selected = []
    for _ in range(size):
        i = int(np.argmin(score))
        selected.append(i)
        dist = np.linalg.norm((candidates - candidates[i]) / scale, axis=1)
        score += np.exp(-0.5 * (dist / 0.15) ** 2)
        score[i] = np.inf
    return candidates[selected]


if __name__ == "__main__":
    import argparse
    import csv
    import json

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations")
    p.add_argument("pool")
    p.add_argument("--axes", nargs="+", required=True)
    p.add_argument("--minimize", nargs="+", required=True)
    p.add_argument("--limit", nargs=2, action="append", required=True)
    p.add_argument("--size", type=int, required=True)
    a = p.parse_args()

    def vec(r, keys):
        return tuple(float(r[k]) for k in keys)

    with open(a.observations) as f:
        rows = list(csv.DictReader(f))
    x = [vec(r, a.axes) for r in rows]
    known = set(x)
    with open(a.pool) as f:
        pool = sorted(
            {
                vec(r, a.axes)
                for r in csv.DictReader(f)
                if all(float(r[k]) <= float(v) for k, v in a.limit)
            }
            - known
        )
    proposals = pick(
        np.array(x),
        np.array([vec(r, a.minimize) for r in rows]),
        np.array(pool),
        a.size,
    )
    print(json.dumps([dict(zip(a.axes, row.tolist())) for row in proposals]))
