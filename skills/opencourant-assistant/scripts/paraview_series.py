"""Verify an OpenCourant series in pvpython, save an interactive state and PNG."""

import argparse
import json
import math
import re
from pathlib import Path

from visualize import read_frame

STATUS = "3DELEM_Element_status"
FIELDS = {
    "plastic": ("CELLS", "3DELEM_Plastic_Strain", "Equivalent plastic strain"),
    "mises": ("CELLS", "3DELEM_Von_Mises", "von Mises stress (Pa)"),
    "status": ("CELLS", STATUS, "Element status"),
    "displacement": ("POINTS", "Displacement", "Displacement (m)"),
}


def series(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    files = data["files"]
    if (
        not path.name.endswith(".vtk.series")
        or data["file-series-version"] != "1.0"
        or not isinstance(files, list)
        or len(files) < 2
    ):
        raise ValueError("expected a multi-frame OpenCourant .vtk.series")
    previous = -1
    for f in files:
        name, t = f["name"], f["time"]
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]+\.vtk", name)
            or (path.parent / name).resolve().parent != path.parent.resolve()
            or not (path.parent / name).is_file()
            or type(t) not in (float, int)
            or not math.isfinite(t)
            or t < 0
            or t <= previous
        ):
            raise ValueError(
                "expected local VTK files and increasing nonnegative times"
            )
        previous = t
    return files


def measure(grid):
    cells = grid.GetCellData()
    ids = cells.GetArray("ELEMENT_ID")
    active = cells.GetArray(STATUS)
    vect = grid.GetPointData().GetArray("Displacement")
    strain = cells.GetArray("3DELEM_Plastic_Strain")
    stress = cells.GetArray("3DELEM_Von_Mises")
    tensor = cells.GetArray("3DELEM_Stress")
    if (
        any(a is None for a in (ids, active, vect, strain, stress, tensor))
        or tensor.GetNumberOfComponents() != 9
        or vect.GetNumberOfComponents() != 3
    ):
        raise ValueError("missing or invalid ParaView field")
    solid = [i for i in range(grid.GetNumberOfCells()) if grid.GetCellType(i) == 12]
    numbers = {ids.GetValue(i) for i in solid}
    if not solid or len(numbers) != len(solid):
        raise ValueError("missing solids or duplicated element IDs")
    deleted = {ids.GetValue(i) for i in solid if active.GetValue(i) == 0}
    peaks = {
        "peak_plastic_strain": max(strain.GetValue(i) for i in solid),
        "peak_von_mises_Pa": max(stress.GetValue(i) for i in solid),
        "peak_displacement_m": max(
            math.hypot(*vect.GetTuple(i)) for i in range(grid.GetNumberOfPoints())
        ),
    }
    return grid.GetFieldData().GetArray("TIME").GetValue(0), numbers, deleted, peaks


def verify(src, path, files, fetch):
    times = [f["time"] for f in files]
    if list(src.TimestepValues) != times:
        raise ValueError("ParaView did not preserve the requested time axis")
    frames = []
    expected = None
    inactive = set()
    for f in files:
        t = f["time"]
        src.UpdatePipeline(time=t)
        actual = measure(fetch(src))
        raw = read_frame(path.parent / f["name"])
        if (
            actual[:3] != raw[:3]
            or t != raw[0]
            or not all(
                math.isclose(actual[3][k], v, rel_tol=1e-6) for k, v in raw[3].items()
            )
        ):
            raise ValueError(f"reader mismatch for {f['name']}")
        if (expected is not None and raw[1] != expected) or not inactive <= raw[2]:
            raise ValueError("changed element set or reactivation")
        expected, inactive = raw[1:3]
        frames.append({"time_s": t, "deactivated": len(inactive), **actual[3]})
    return {
        "frames": frames,
        "solids": len(expected),
        "final_inactive_ids": sorted(inactive),
    }


def render(pv, src, result, args):
    scene = pv.GetAnimationScene()
    scene.UpdateAnimationUsingDataTimeSteps()
    frames = result["frames"]
    row = frames[args.frame - 1]
    t = row["time_s"]
    scene.AnimationTime = t
    solids = pv.ExtractCellsByType(registrationName="Solid elements", Input=src)
    solids.CellTypes = ["Hexahedron"]
    obj = solids
    if args.field != "status":
        obj = pv.Threshold(registrationName="Active solids", Input=solids)
        obj.Scalars = ["CELLS", STATUS]
        obj.LowerThreshold = 1e-30
        obj.UpperThreshold = 1.0
        obj.ThresholdMethod = "Between"
    obj.UpdatePipeline(time=t)
    count = obj.GetDataInformation().GetNumberOfCells()
    if not count or count != result["solids"] - (
        row["deactivated"] if obj != solids else 0
    ):
        raise ValueError("empty or inconsistent visible geometry, try --field status")
    view = pv.GetActiveViewOrCreate("RenderView")
    view.ViewSize = [1100, 850]
    view.UseColorPaletteForBackground = 0
    view.Background = [0.15, 0.19, 0.25]
    view.ViewTime = t
    view.CameraPosition = [1, -2, 0.65]
    view.CameraViewUp = [0, 0, 1]
    view.CameraParallelProjection = 1
    display = pv.Show(obj, view)
    display.Representation = "Surface With Edges"
    display.LineWidth = 1
    display.EdgeColor = [0.42, 0.47, 0.53]
    display.Ambient = 0.38
    display.Diffuse = 0.62
    association, name, title = FIELDS[args.field]
    pv.ColorBy(display, (association, name))
    display.SetScalarBarVisibility(view, True)
    lut = pv.GetColorTransferFunction(name)
    # Sequential scale with fixed RGB stops, independent of GUI preset names.
    lut.ColorSpace = "RGB"
    lut.RGBPoints = [
        0,
        0.267,
        0.005,
        0.329,
        0.25,
        0.230,
        0.322,
        0.546,
        0.5,
        0.128,
        0.567,
        0.551,
        0.75,
        0.369,
        0.789,
        0.383,
        1,
        0.993,
        0.906,
        0.144,
    ]
    key = {
        "plastic": "peak_plastic_strain",
        "mises": "peak_von_mises_Pa",
        "displacement": "peak_displacement_m",
    }.get(args.field)
    upper = max(f[key] for f in frames) if key else 1.0
    maximum = args.maximum if args.maximum is not None else upper or 1.0
    lut.RescaleTransferFunction(0, maximum)
    lut.AutomaticRescaleRangeMode = "Never"
    bar = pv.GetScalarBar(lut, view)
    bar.Title = title
    bar.ComponentTitle = ""
    bar.WindowLocation = "Any Location"
    bar.Position = [0.83, 0.22]
    bar.ScalarBarLength = 0.56
    bar.TitleFontSize = 17
    bar.LabelFontSize = 15
    clock = pv.AnnotateTimeFilter(Input=src)
    clock.Format = "Time: {time:.7g} s"
    label = pv.Show(clock, view)
    label.WindowLocation = "Upper Left Corner"
    pv.SetActiveSource(obj)
    pv.Render(view)
    view.ResetCamera()
    view.CameraParallelScale *= 1.16
    pv.Render(view)
    pv.SaveScreenshot(str(args.out / "view.png"), view, ImageResolution=[1100, 850])
    pv.SaveState(str(args.out / "view.pvsm"))
    for name in ("view.png", "view.pvsm"):
        if not (args.out / name).stat().st_size:
            raise ValueError("empty ParaView output")
    result.update(
        frame=args.frame,
        time_s=t,
        visible_solids=count,
        field=args.field,
        maximum=maximum,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--frame", type=int, help="1-based frame number (default last)")
    parser.add_argument("--field", choices=FIELDS, default="plastic")
    parser.add_argument("--maximum", type=float, help="fixed upper color limit, in SI")
    args = parser.parse_args()
    try:
        args.source = args.source.resolve(strict=True)
        files = series(args.source)
        if args.frame is None:
            args.frame = len(files)
        if not 1 <= args.frame <= len(files) or args.out.exists():
            raise ValueError("use a valid frame and a new output directory")
        if args.maximum is not None and (
            args.field == "status"
            or not math.isfinite(args.maximum)
            or args.maximum <= 0
        ):
            raise ValueError("use a positive finite color limit, except for status")
        from paraview import servermanager
        from paraview import simple as pv

        src = pv.OpenDataFile(str(args.source))
        src.UpdatePipeline()
        result = verify(src, args.source, files, servermanager.Fetch)
        result["paraview"] = str(pv.GetParaViewVersion())
        args.out = args.out.resolve()
        args.out.mkdir(parents=True)
        render(pv, src, result, args)
        (args.out / "view.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        print(json.dumps(result, allow_nan=False))
    except (
        ImportError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        IndexError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
