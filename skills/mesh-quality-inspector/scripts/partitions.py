"""Overlay serial or partitioned face/cell labels, preserving region-specific IDs."""

import argparse
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import vtk
from matplotlib.collections import PolyCollection

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("spec", type=Path)
p.add_argument("out", type=Path)
p.add_argument("--z", type=float)
p.add_argument("--alpha", type=float, default=0.4)
a = p.parse_args()
fig, ax = plt.subplots(figsize=(8, 6))
found = set()
wanted = set()
poly = [[], []]
for item in json.loads(a.spec.read_text()):
    region = item["region"]
    path = a.spec.parent / item["set"]
    s = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(), flags=re.S)
    kind = re.search(r"class\s+(face|cell)Set\s*;", s)[1]
    ids = re.search(r"(\d+)\s*\(([\d\s]*)\)\s*$", s)
    labels = set(map(int, ids[2].split()))
    if len(labels) != int(ids[1]):
        p.error("invalid label count")
    wanted.update((region, kind, k) for k in labels)
    for piece in item["pieces"]:
        reader = (
            vtk.vtkXMLUnstructuredGridReader()
            if piece.endswith(".vtu")
            else vtk.vtkXMLPolyDataReader()
        )
        reader.SetFileName(str(a.spec.parent / piece))
        reader.Update()
        m = reader.GetOutput()
        orig = m.GetCellData().GetArray(kind + "ID")
        if orig is None:
            p.error("missing original " + kind + "ID")
        for i in range(m.GetNumberOfCells()):
            k = int(orig.GetTuple1(i))
            cell = m.GetCell(i)
            if k in labels:
                found.add((region, kind, k))
            if (
                a.z is not None
                and not cell.GetBounds()[4] <= a.z <= cell.GetBounds()[5]
            ):
                continue
            for face in [cell.GetFace(j) for j in range(cell.GetNumberOfFaces())] or [
                cell
            ]:
                poly[int(k in labels)].append(
                    [
                        face.GetPoints().GetPoint(j)[:2]
                        for j in range(face.GetNumberOfPoints())
                    ]
                )
if wanted - found:
    p.error("unmapped original IDs")
for group, c, alpha in zip(poly, ["#7693ab", "#cc2244"], [a.alpha * 0.16, a.alpha]):
    ax.add_collection(PolyCollection(group, facecolors=c, edgecolors=c, alpha=alpha))
ax.autoscale()
ax.set_aspect("equal")
ax.set_title("XY projection | highlighted original IDs: " + str(len(found)))
with a.out.open("xb") as f:
    fig.savefig(f, format="png")
print(json.dumps(sorted(found)))
