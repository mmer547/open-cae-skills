"""Parametric plates with off-centre holes and rounded vertical edges. All units mm."""

import argparse
import itertools
import json
import math
import re
from pathlib import Path

import FreeCAD as App
import Part

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("spec", type=Path)
p.add_argument("step", type=Path)
p.add_argument("--tol", type=float, default=1e-6)
a = p.parse_args()
if not 0 <= a.tol < math.inf:
    p.error("invalid tolerance")
names = []
if a.step.exists() or a.step.is_symlink():
    p.error("use a new STEP path")
parts = []
for spec in json.loads(a.spec.read_text()):
    name = spec.get("name", "part" + str(len(parts)))
    if not re.fullmatch(r"[a-zA-Z0-9_ -]+", name) or name in names:
        p.error("unique ASCII part names required")
    names.append(name)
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
text = a.step.read_text()
labels = iter(names)
text, count = re.subn(
    "MANIFOLD_SOLID_BREP\\(''",
    lambda _: "MANIFOLD_SOLID_BREP('" + next(labels) + "'",
    text,
)
if count != len(names):
    p.error("unexpected STEP structure")
a.step.write_text(text)
solids = Part.read(str(a.step)).Solids
if len(parts) != len(solids) or not all(s.isValid() for s in solids):
    p.error("STEP round trip failed")
for s, original in zip(solids, parts):
    if (
        s.CenterOfMass - original.Solids[0].CenterOfMass
    ).Length > 1e-6 or not math.isclose(s.Volume, original.Volume, rel_tol=1e-6):
        p.error("unexpected solid order")
hits = []
pairs = []
for i, j in itertools.combinations(range(len(solids)), 2):
    volume = solids[i].common(solids[j]).Volume
    gap = solids[i].distToShape(solids[j])[0]
    interfering = volume > max(1e-7, a.tol**3)
    pairs.append(
        dict(
            parts=[names[i], names[j]],
            gap_mm=gap,
            overlap_mm3=volume,
            kind="interference"
            if interfering
            else "contact"
            if gap <= a.tol
            else "clearance",
        )
    )
    if interfering:
        hits.append(dict(step_indices=[i, j], volume_mm3=volume))
print(
    json.dumps(
        dict(
            pairs=pairs,
            parts=len(parts),
            interferences=hits,
            status="review" if hits else "clear",
        )
    )
)
