import argparse
import json
from pathlib import Path

import trimesh as tm

p = argparse.ArgumentParser(
    description="Repair triangle soups on a copy and report before and after metrics."
)

p.add_argument("source", type=Path)
p.add_argument("output", type=Path)
p.add_argument("--fill-small-holes", action="store_true")
a = p.parse_args()


def read(path):
    m = tm.load_mesh(path, file_type="stl", process=False)
    m.merge_vertices(digits_vertex=12)
    return m


def stats(m):
    return dict(
        faces=len(m.faces),
        closed=bool(m.is_watertight),
        consistent=bool(m.is_winding_consistent),
        dimensions=m.extents.tolist(),
    )


m = read(a.source)
before = stats(m)
m.update_faces(m.nondegenerate_faces())
m.update_faces(m.unique_faces())
m.remove_unreferenced_vertices()
if not len(m.faces):
    p.error("no usable faces")
if a.fill_small_holes:
    tm.repair.fill_holes(m)
tm.repair.fix_normals(m, multibody=True)
blob = m.export(file_type="stl")
with a.output.open("xb") as f:
    f.write(blob)
print(
    json.dumps(
        dict(before=before, after=stats(read(a.output)), merge_decimal_places=12)
    )
)
