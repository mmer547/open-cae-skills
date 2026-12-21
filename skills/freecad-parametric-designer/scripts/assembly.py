"""Parametric plates with off-centre holes and rounded vertical edges. All units mm."""

import argparse
import itertools
import json
import math
from pathlib import Path

import FreeCAD as App
import Part

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("spec", type=Path)
p.add_argument("step", type=Path)
a = p.parse_args()
if a.step.exists() or a.step.is_symlink():
    p.error("use a new STEP path")
parts = []
for spec in json.loads(a.spec.read_text()):
    x, y, z = spec["size"]
    r = spec["fillet"]
    if min(x, y, z) <= 0 or not 0 <= 2 * r < min(x, y):
        p.error("invalid size or fillet")
    s = Part.makeBox(x, y, z)
    if r:
        s = s.makeFillet(r, [e for e in s.Edges if e.BoundBox.ZLength > z * 0.99])
    for u, v, d in spec["holes"]:
        if d <= 0:
            p.error("positive diameter required")
        b = s.cut(Part.makeCylinder(d / 2, z + 2, App.Vector(u, v, -1)))
        if not math.isclose(s.Volume - b.Volume, math.pi * z * d * d / 4, rel_tol=1e-6):
            p.error("hole overlaps edge or another hole")
        s = b
    s.translate(App.Vector(*spec["origin"]))
    if not s.isValid() or len(s.Solids) != 1:
        p.error("invalid part")
    parts.append(s)
if len(parts) < 2:
    p.error("need two or more parts")
Part.Compound(parts).exportStep(str(a.step))
solids = Part.read(str(a.step)).Solids
if len(parts) != len(solids) or not all(s.isValid() for s in solids):
    p.error("STEP round trip failed")
hits = []
for i, j in itertools.combinations(range(len(solids)), 2):
    volume = solids[i].common(solids[j]).Volume
    if volume > 1e-7:
        hits.append(dict(step_indices=[i, j], volume_mm3=volume))
print(
    json.dumps(
        dict(parts=len(parts), interferences=hits, status="review" if hits else "clear")
    )
)
