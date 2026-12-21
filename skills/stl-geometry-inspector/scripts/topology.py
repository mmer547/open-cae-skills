"""Classify triangle intersections, contained closed components and tagged opening loops."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import pymeshlab as ml
import trimesh as tm
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("before")
p.add_argument("--after")
p.add_argument("--png", required=True, type=Path)
p.add_argument(
    "--opening",
    action="append",
    type=float,
    nargs=4,
    default=[],
    metavar=("X", "Y", "Z", "TOL"),
)
a = p.parse_args()
if a.png.exists() or a.png.is_symlink():
    p.error("new PNG required")
models = [
    tm.load_mesh(path, file_type="stl", process=True)
    for path in [a.before, a.after]
    if path
]
fig = plt.figure(figsize=(6 * len(models), 5))
result = []
lo = np.min([m.bounds[0] for m in models], axis=0)
hi = np.max([m.bounds[1] for m in models], axis=0)
for i, m in enumerate(models):
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=m.vertices, face_matrix=m.faces.astype("int32")))
    ms.compute_selection_by_self_intersections_per_face()
    hit = np.flatnonzero(ms.current_mesh().face_selection_array())
    shells = [
        s for s in m.split(only_watertight=False, repair=False) if s.is_watertight
    ]
    nested = []
    if not len(hit):
        for j, s in enumerate(shells):
            for k, o in enumerate(shells):
                if (
                    k != j
                    and np.all(s.bounds[0] > o.bounds[0])
                    and np.all(s.bounds[1] < o.bounds[1])
                    and o.contains(s.vertices[:1])[0]
                ):
                    nested.append([j, k])
    boundary = m.edges_unique[np.bincount(m.edges_unique_inverse) == 1]
    g = nx.Graph()
    g.add_edges_from(boundary)
    ax = fig.add_subplot(1, len(models), i + 1, projection="3d")
    ax.add_collection3d(
        Poly3DCollection(
            m.triangles,
            facecolor="#7596aa",
            edgecolor="#284764",
            linewidth=0.25,
            alpha=0.22,
        )
    )
    if len(hit):
        ax.add_collection3d(
            Poly3DCollection(m.triangles[hit], color="crimson", alpha=0.7)
        )
    openings = []
    for nodes in nx.connected_components(g):
        center = m.vertices[list(nodes)].mean(axis=0)
        loop = all(g.degree[n] == 2 for n in nodes)
        tagged = loop and any(np.linalg.norm(center - v[:3]) <= v[3] for v in a.opening)
        for u, v in g.subgraph(nodes).edges:
            ax.plot(*m.vertices[[u, v]].T, color="green" if tagged else "orange", lw=3)
        openings.append(
            dict(
                center=center.tolist(),
                kind="tagged" if tagged else "unclassified" if loop else "branched",
            )
        )
    ax.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2]))
    ax.set_box_aspect(np.maximum(hi - lo, 1e-10))
    ax.set_title(("Input" if not i else "After") + f" | {len(hit)} intersecting faces")
    result.append(
        dict(
            intersections=hit.tolist(),
            nested_pairs=nested if not len(hit) else None,
            closed_shells=len(shells),
            openings=openings,
        )
    )
fig.tight_layout()
fig.savefig(a.png, dpi=140)
print(json.dumps(result))
