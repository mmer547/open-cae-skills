import argparse
import json
import math
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(
    description="Generate and optionally run a CalculiX C3D8 uniaxial tensile benchmark."
)

p.add_argument("out", type=Path)
p.add_argument("--execute", action="store_true")
for t in ["length", "width", "height", "force", "young", "poisson"]:
    p.add_argument("--" + t, type=float, required=True)
a = p.parse_args()
l, w, h, F, E, v = a.length, a.width, a.height, a.force, a.young, a.poisson
if (
    not all(map(math.isfinite, [l, w, h, F, E, v]))
    or min(l, w, h, E, F) <= 0
    or not -1 < v < 0.5
):
    p.error("invalid material or load")
a.out.mkdir()
coords = [
    (0, 0, 0),
    (l, 0, 0),
    (l, w, 0),
    (0, w, 0),
    (0, 0, h),
    (l, 0, h),
    (l, w, h),
    (0, w, h),
]
nodes = "\n".join(f"{i},{x},{y},{z}" for i, (x, y, z) in enumerate(coords, 1))
deck = f"""*HEADING
Uniaxial test
*NODE
{nodes}
*ELEMENT,TYPE=C3D8,ELSET=ALLVOL
1,1,2,3,4,5,6,7,8
*NSET,NSET=LEFT
1,4,5,8
*NSET,NSET=RIGHT
2,3,6,7
*NSET,NSET=BASEY
1,2,5,6
*NSET,NSET=BASEZ
1,2,3,4
*MATERIAL,NAME=MAT
*ELASTIC
{E},{v}
*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT
*BOUNDARY
LEFT,1,1
BASEY,2,2
BASEZ,3,3
*STEP
*STATIC
*CLOAD
RIGHT,1,{F / 4}
*NODE PRINT,NSET=RIGHT
U
*EL PRINT,ELSET=ALLVOL
S
*END STEP
"""
(a.out / "test.inp").write_text(deck)
ref = F * l / (E * w * h)
r = dict(reference_stress_MPa=F / (w * h), reference_u_mm=ref)
if a.execute:
    subprocess.run(["ccx", "test"], cwd=a.out, check=True)
    rows = [line.split() for line in (a.out / "test.dat").read_text().splitlines()]
    u = [
        float(row[1])
        for row in rows
        if len(row) == 4 and row[0] in ("2", "3", "6", "7")
    ]
    if len(u) != 4:
        p.error("check displacement table")
    r.update(u_mm=u, max_relative_error=max(abs(x / ref - 1) for x in u))
print(json.dumps(r))
