"""Match user-approved planar opening contours and preserve them across hole filling."""

import argparse
import json
from pathlib import Path

import networkx as nx
import numpy as np
import trimesh as tm
from scipy.spatial.distance import cdist

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("mesh")
p.add_argument("reference", type=Path)
p.add_argument("out", type=Path)
p.add_argument("--tolerance", type=float, required=True)
a = p.parse_args()
refs = [np.asarray(r, float) for r in json.loads(a.reference.read_text())]
if not refs or not a.tolerance > 0:
    p.error("need reference loops and tolerance")


def geometry(v):
    vec = np.cross(v - v.mean(0), np.roll(v, -1, axis=0) - v.mean(0)).sum(0) / 2
    area = np.linalg.norm(vec)
    if not area > 0:
        p.error("degenerate loop")
    return area, vec / area


def match(m):
    edges = m.edges_unique[np.bincount(m.edges_unique_inverse) == 1]
    g = nx.Graph()
    g.add_edges_from(edges)
    if any(g.degree[i] != 2 for i in g):
        p.error("branched contour")
    protected = set()
    matched = set()
    for cycle in nx.cycle_basis(g):
        v = m.vertices[cycle]
        area, n = geometry(v)
        for i, ref in enumerate(refs):
            other, u = geometry(ref)
            dist = cdist(v, ref)
            if (
                abs(area / other - 1) <= 0.01
                and abs(n @ u) >= 0.999
                and max(dist.min(0).max(), dist.min(1).max()) <= a.tolerance
            ):
                if i in matched or protected.intersection(cycle):
                    p.error("ambiguous opening")
                matched.add(i)
                protected.update(cycle)
    if len(matched) != len(refs):
        p.error("not all opening contours match")
    return protected


m = tm.load_mesh(a.mesh, process=True)
protected = match(m)
before = len(m.faces)
tm.repair.fill_holes(m)
keep = [i < before or not protected.issuperset(f) for i, f in enumerate(m.faces)]
m.update_faces(keep)
tm.repair.fix_winding(m)
match(m)
blob = m.export(file_type="stl")
import io

match(tm.load_mesh(io.BytesIO(blob), file_type="stl"))
with a.out.open("xb") as f:
    f.write(blob)
print(json.dumps(dict(preserved=len(refs), added_faces=len(m.faces) - before)))
