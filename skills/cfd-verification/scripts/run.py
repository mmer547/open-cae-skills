import argparse
import json
import math

p = argparse.ArgumentParser(
    description="Estimate grid convergence for three monotonically converging solutions at a constant refinement ratio."
)
for x in ("h", "values"):
    p.add_argument("--" + x, type=float, nargs=3, required=True)
a = p.parse_args()
x, y, z = a.h
f, m, c = a.values
if (
    not all(map(math.isfinite, a.h + a.values))
    or not 0 < x < y < z
    or not math.isclose(y / x, z / y, rel_tol=1e-4)
):
    p.error("require equal refinement ratios, fine to coarse")
if m == f or (c - m) / (m - f) <= 1 or f == 0 or m == 0:
    p.error("monotone convergence and nonzero fine and medium values required")
r = y / x
q = (c - m) / (m - f)
order = math.log(q) / math.log(r)
correction = (f - m) / (q - 1)
print(
    json.dumps(
        dict(
            order=order,
            ratio=r,
            extrapolated=f + correction,
            gci_fine_percent=125 * abs(correction / f),
            gci_medium_percent=125 * abs((m - c) / (q - 1) / m),
        ),
        allow_nan=False,
    )
)
