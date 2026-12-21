"""Map OpenFOAM face labels or interpolate a planar VTK section."""

import argparse
import json
import re
from pathlib import Path

import vtk

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("mesh", type=Path)
p.add_argument("out", type=Path)
p.add_argument("--origin", type=float, nargs=3, default=[0] * 3)
p.add_argument("--normal", type=float, nargs=3)
p.add_argument("--boundary", type=Path)
p.add_argument("--patch")
p.add_argument("--address", type=Path)
p.add_argument("--bad", type=Path)
a = p.parse_args()
if a.out.exists():
    p.error("new output required")


def labels(path):
    s = re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(), flags=re.S)
    m = re.search(r"(\d+)\s*\(([\s\d+-]*)\)\s*$", s)
    ids = list(map(int, m[2].split()))
    if len(ids) != int(m[1]):
        p.error("label count")
    return ids


r = (
    vtk.vtkXMLPolyDataReader()
    if a.mesh.suffix == ".vtp"
    else vtk.vtkXMLUnstructuredGridReader()
)
r.SetFileName(str(a.mesh))
r.Update()
mesh = r.GetOutput()
if not mesh.GetNumberOfCells():
    p.error("empty input")
if a.boundary:
    if not a.patch or a.mesh.suffix != ".vtp":
        p.error("one ordered patch VTP required")
    block = re.search(
        r"\b" + re.escape(a.patch) + r"\s*\{([^}]+)", a.boundary.read_text()
    )[1]
    start = int(re.search(r"startFace\s+(\d+)", block)[1])
    n = int(re.search(r"nFaces\s+(\d+)", block)[1])
    if n != mesh.GetNumberOfCells():
        p.error("patch size mismatch")
    addr = labels(a.address) if a.address else None
    bad = set(labels(a.bad)) if a.bad else set()
    ids = vtk.vtkIdTypeArray()
    ids.SetName("faceID")
    flags = vtk.vtkIntArray()
    flags.SetName("failed")
    found = []
    for i in range(start, start + n):
        value = abs(addr[i]) - 1 if addr else i
        ids.InsertNextValue(value)
        flags.InsertNextValue(int(i in bad))
        if i in bad:
            found.append(value)
    mesh.GetCellData().AddArray(ids)
    mesh.GetCellData().AddArray(flags)
    print(json.dumps(dict(original_failed_faces=found)))
if a.normal:
    if not any(a.normal):
        p.error("zero normal")
    interp = vtk.vtkCellDataToPointData()
    interp.SetInputData(mesh)
    interp.PassCellDataOn()
    interp.ProcessAllArraysOff()
    for i in range(mesh.GetCellData().GetNumberOfArrays()):
        name = mesh.GetCellData().GetArrayName(i)
        if name not in ["faceID", "cellID", "failed"]:
            interp.AddCellDataArray(name)
    plane = vtk.vtkPlane()
    plane.SetOrigin(*a.origin)
    plane.SetNormal(*a.normal)
    cutter = vtk.vtkCutter()
    cutter.SetInputConnection(interp.GetOutputPort())
    cutter.SetCutFunction(plane)
    cutter.Update()
    mesh = cutter.GetOutput()
    if not mesh.GetNumberOfCells():
        p.error("no intersection")
elif not a.boundary:
    p.error("provide normal or patch")
w = vtk.vtkXMLPolyDataWriter()
w.SetFileName(str(a.out))
w.SetInputData(mesh)
if not w.Write():
    p.error("write failed")
