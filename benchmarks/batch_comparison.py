"""Compare equal evaluation budgets on a constrained analytical front."""

import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills/cae-optimization/scripts")
)
import numpy as np
from batch import pick

pool = np.array(
    [(x, y) for x in np.linspace(0, 1, 41) for y in np.linspace(0, 1, 11) if x + y <= 1]
)


def goals(v):
    x, y = v.T
    return np.column_stack((x * x + y * y, (1 - x) ** 2 + y * y))


ref = goals(pool[pool[:, 1] == 0])


def igd(v):
    y = goals(v)
    front = np.array(
        [r for r in y if not np.any(np.all(y <= r, axis=1) & np.any(y < r, axis=1))]
    )
    return float(np.linalg.norm(ref[:, None] - front, axis=2).min(axis=1).mean())


runs = []
for seed in range(5):
    order = np.random.default_rng(seed).permutation(pool)
    initial = order[:6]
    rest = order[6:]
    batch = pick(initial, goals(initial), rest, 4)
    runs.append(
        dict(
            seed=seed, adaptive=igd(np.vstack((initial, batch))), random=igd(order[:10])
        )
    )
print(json.dumps(runs))
