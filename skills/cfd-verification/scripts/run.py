"""Power-law Richardson extrapolation on a possibly nonuniform grid sequence."""

import argparse, math, json

p = argparse.ArgumentParser(description=__doc__)
for key in ("h", "values"):
    p.add_argument("--" + key, nargs=3, type=float, required=True)
a = p.parse_args()
x, y, z = a.h
f, m, c = a.values
if not all(map(math.isfinite, a.h + a.values)) or not 0 < x < y < z:
    p.error("positive spacings fine to coarse required")
if m == f or c == m:
    p.error("stagnant differences")
q = (c - m) / (m - f)
if q < 0:
    p.error("oscillatory sequence: signed differences reverse, GCI withheld")
u, v = math.log(y / x), math.log(z / y)
if q <= v / u or not f or not m:
    p.error("no positive order or undefined relative GCI")
# q=(exp(p*v)-1)/(1-exp(-p*u)), strictly increasing for p>0.
lo, hi = 0, 64


def ratio(t):
    if t * v > 700:
        return math.inf
    return math.expm1(t * v) / -math.expm1(-t * u)


if ratio(hi) < q:
    p.error("order beyond search range")
for _ in range(100):
    mid = (lo + hi) / 2
    if ratio(mid) < q:
        lo = mid
    else:
        hi = mid
order = hi
corr = (f - m) / math.expm1(order * u)
print(
    json.dumps(
        dict(
            order=order,
            ratio=y / x,
            coarse_ratio=z / y,
            extrapolated=f + corr,
            gci_fine_percent=125 * abs(corr / f),
            gci_medium_percent=125 * abs((m - c) / math.expm1(order * v) / m),
        ),
        allow_nan=False,
    )
)
