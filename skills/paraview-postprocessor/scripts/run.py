import argparse
import json
from pathlib import Path

from paraview import simple as pv

p = argparse.ArgumentParser(
    description="Use pvpython to extract a plane, isosurface or streamlines and export data with optional PNG."
)

p.add_argument("source")
p.add_argument("out", type=Path)
p.add_argument("--png", type=Path)
p.add_argument("--mode", choices=["slice", "contour", "stream"], required=True)
p.add_argument("--point", type=float, nargs=3)
p.add_argument("--direction", type=float, nargs=3)
p.add_argument("--field")
p.add_argument("--value", type=float)
a = p.parse_args()
if (
    a.out.suffix != ".vtp"
    or (a.png and a.png.suffix != ".png")
    or any(x and (x.exists() or x.is_symlink()) for x in [a.out, a.png])
):
    p.error("use new VTP/PNG paths")
if Path(a.source).suffix.lower() not in (".vtk", ".vtu", ".vti"):
    p.error("unsupported input")
src = pv.OpenDataFile(a.source)
src.UpdatePipeline()
if a.mode != "slice" and (not a.field or a.field not in src.PointData.keys()):
    p.error("missing point array")
if a.mode != "contour" and (not a.point or not a.direction):
    p.error("supply point and direction")
if a.mode == "slice":
    obj = pv.Slice(Input=src)
    obj.SliceType = "Plane"
    obj.SliceType.Origin = a.point
    obj.SliceType.Normal = a.direction
elif a.mode == "contour":
    if a.value is None:
        p.error("missing isovalue")
    obj = pv.Contour(Input=src)
    obj.ContourBy = ["POINTS", a.field]
    obj.Isosurfaces = [a.value]
else:
    obj = pv.StreamTracer(Input=src, SeedType="Line")
    obj.Vectors = ["POINTS", a.field]
    obj.SeedType.Point1 = a.point
    obj.SeedType.Point2 = a.direction
obj.UpdatePipeline()
n = obj.GetDataInformation().GetNumberOfPoints()
if not n:
    p.error("empty output")
pv.SaveData(str(a.out), proxy=obj)
if a.png:
    view = pv.GetActiveViewOrCreate("RenderView")
    display = pv.Show(obj, view)
    if a.field:
        pv.ColorBy(display, ("POINTS", a.field))
        display.RescaleTransferFunctionToDataRange(True, False)
    view.ResetCamera()
    pv.SaveScreenshot(str(a.png), view)
print(json.dumps({"points": n}))
