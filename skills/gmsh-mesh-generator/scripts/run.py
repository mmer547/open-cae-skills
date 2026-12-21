import argparse
import json
import math
from pathlib import Path

import gmsh

p = argparse.ArgumentParser(
    description="Generate a 3D MSH mesh with volume and surface physical groups from a box or STEP model."
)

p.add_argument("output", type=Path)
p.add_argument("--size", type=float, required=True)
g = p.add_mutually_exclusive_group(required=True)
g.add_argument("--box", type=float, nargs=3)
g.add_argument("--step", type=Path)
a = p.parse_args()
if any(not math.isfinite(x) or x <= 0 for x in [a.size] + (a.box or [])):
    p.error("positive lengths required")
if a.output.suffix != ".msh" or a.output.exists() or a.output.is_symlink():
    p.error("use a new .msh file")
gmsh.initialize([], readConfigFiles=False)
try:
    gmsh.option.setNumber("General.Terminal", 0)
    m = gmsh.model
    m.add("domain")
    if a.box:
        m.occ.addBox(0, 0, 0, *a.box)
    else:
        m.occ.importShapes(str(a.step), format="step")
    m.occ.synchronize()
    if not m.getEntities(3):
        p.error("no volume")
    for dim, label in [(3, "domain"), (2, "surfaces")]:
        m.addPhysicalGroup(dim, [t for _, t in m.getEntities(dim)], name=label)
    for end in ("Min", "Max"):
        gmsh.option.setNumber("Mesh.MeshSize" + end, a.size)
    m.mesh.generate(3)
    elements = m.mesh.getElements(3)[1]
    count = sum(map(len, elements))
    if not count:
        p.error("empty mesh")
    gmsh.write(str(a.output))
    print(json.dumps(dict(volume_elements=count, bounds=m.getBoundingBox(-1, -1))))
finally:
    gmsh.finalize()
