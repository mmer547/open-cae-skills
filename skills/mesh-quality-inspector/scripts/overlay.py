"""Highlight a serial ASCII OpenFOAM cellSet on an ID-preserving VTU."""

import argparse
import json
import re
from pathlib import Path

import matplotlib
import vtk

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("vtu")
p.add_argument("cellset", type=Path)
p.add_argument("png", type=Path)
p.add_argument("--axes", choices=["xy", "xz", "yz"], default="xy")
p.add_argument("--assume-order", action="store_true")
a = p.parse_args()
s = re.sub(r"/\*.*?\*/|//[^\n]*", "", a.cellset.read_text(), flags=re.S)
found = re.search(r"(\d+)\s*\(([\d\s]*)\)\s*$", s)
if not found or not re.search(r"class\s+cellSet\s*;", s):
    p.error("ASCII cellSet required")
bad = set(map(int, found[2].split()))
if len(bad) != int(found[1]):
    p.error("label count mismatch")
reader = vtk.vtkXMLUnstructuredGridReader()
reader.SetFileName(a.vtu)
reader.Update()
mesh = reader.GetOutput()
ids = mesh.GetCellData().GetArray("cellID")
if ids is None and not a.assume_order:
    p.error("export cellID or explicitly confirm preserved order")
lines = [[], []]
seen = set()
for i in range(mesh.GetNumberOfCells()):
    idx = int(ids.GetTuple1(i)) if ids is not None else i
    if idx in seen:
        p.error("duplicate cell ID")
    seen.add(idx)
    cell = mesh.GetCell(i)
    for j in range(cell.GetNumberOfEdges()):
        edge = cell.GetEdge(j)
        lines[int(idx in bad)].append(
            [
                [edge.GetPoints().GetPoint(k)["xyz".index(c)] for c in a.axes]
                for k in range(2)
            ]
        )
if not seen or not bad <= seen:
    p.error("unmapped cell IDs or empty mesh")
fig, ax = plt.subplots(figsize=(8, 6))
for group, color, width in zip(lines, ["#8fa7b9", "#bf1935"], [0.4, 2]):
    ax.add_collection(LineCollection(group, colors=color, linewidths=width))
ax.autoscale()
ax.set_aspect("equal")
ax.set(
    title=f"{len(bad)} flagged / {len(seen)} cells", xlabel=a.axes[0], ylabel=a.axes[1]
)
with a.png.open("xb") as f:
    fig.savefig(f, format="png", dpi=140)
print(json.dumps(dict(flagged=len(bad), total=len(seen))))
