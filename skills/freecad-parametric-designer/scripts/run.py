import argparse
import json
import math
from pathlib import Path

import FreeCAD as App
import Part

p = argparse.ArgumentParser(
    description="Create a parametric plate with an optional central through-hole and verify a STEP round trip."
)

p.add_argument("out", type=Path)
p.add_argument("--xyz", type=float, nargs=3, required=True)
p.add_argument("--bore", type=float, default=0)
a = p.parse_args()
x, y, z = a.xyz
d = a.bore
if (
    not all(map(math.isfinite, [x, y, z, d]))
    or min(x, y, z) <= 0
    or not 0 <= d < min(x, y)
    or a.out.suffix.lower() not in (".step", ".stp")
    or a.out.exists()
    or a.out.is_symlink()
):
    p.error("invalid dimensions or output")
shape = Part.makeBox(x, y, z)
if d:
    shape = shape.cut(Part.makeCylinder(d / 2, z + 2, App.Vector(x / 2, y / 2, -1)))
ref = (x * y - math.pi * d * d / 4) * z


def check(s):
    if (
        not s.isValid()
        or len(s.Solids) != 1
        or not math.isclose(s.Volume, ref, rel_tol=1e-7)
    ):
        p.error("solid or volume check failed")


check(shape)
shape.exportStep(str(a.out))
s = Part.read(str(a.out))
check(s)
print(
    json.dumps(
        dict(dimensions_mm=a.xyz, bore_mm=d, volume_mm3=s.Volume, expected_mm3=ref)
    )
)
