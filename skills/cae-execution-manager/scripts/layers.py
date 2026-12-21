"""Bounded SST wall refinement using OpenFOAM surface layer fields."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy


def configure(case, height, n):
    path = case / "system/snappyHexMeshDict"
    text = path.read_text().replace(
        "addLayers false;", "addLayers true; writeFlags (layerFields);"
    )
    old = "addLayersControls { relativeSizes true; layers {}; }"
    if old not in text:
        raise ValueError("need generated external dictionary")
    path.write_text(
        text.replace(
            old,
            f"""addLayersControls {{
 relativeSizes false; layers {{ "body.*" {{ nSurfaceLayers {n}; }} }}
 expansionRatio 1.2; firstLayerThickness {height}; minThickness {height * 0.15};
 nGrow 0; featureAngle 60; nRelaxIter 5; nSmoothSurfaceNormals 1;
 nSmoothNormals 3; nSmoothThickness 10; maxFaceThicknessRatio 0.5;
 maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 30;
}}""",
        )
    )
    path = case / "system/controlDict"
    path.write_text(
        path.read_text().replace(
            "functions {",
            'functions { yp { type yPlus; libs ("libfieldFunctionObjects.so"); writeControl writeTime; }',
        )
    )


def measure(folder):
    state = json.loads((folder / "state.json").read_text())
    case = folder / "case"
    r = vtk.vtkXMLPolyDataReader()
    r.SetFileName(str(next((case / state["attempt"]).rglob("body.vtp"))))
    size = vtk.vtkCellSizeFilter()
    size.SetInputConnection(r.GetOutputPort())
    size.Update()
    area = vtk_to_numpy(size.GetOutput().GetCellData().GetArray("Area"))

    def values(path):
        text = re.search(r"\bbody\s*\{([^}]+)", path.read_text())[1]
        m = re.search(r"value\s+uniform\s+([^;]+)", text)
        if m:
            return np.full(len(area), float(m[1]))
        v = np.fromstring(text.split("(")[1].split(")")[0], sep=" ")
        if len(v) != len(area) or not np.all(np.isfinite(v)):
            raise ValueError("patch mismatch")
        return v

    y = values(case / state["latest_written"] / "yPlus")
    n = values(case / "0/nSurfaceLayers")
    np.savetxt(
        folder / "faces.csv",
        np.column_stack([area, y, n]),
        delimiter=",",
        header="area,yplus,layers",
        comments="",
    )
    return dict(
        cells=state["cells"],
        mean_yplus=float(np.average(y, weights=area)),
        missing=float(area[n == 0].sum() / area.sum()),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("batch", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--target", type=float, required=True)
    p.add_argument("--rounds", type=int, required=True)
    p.add_argument("--missing", type=float, default=0.1)
    p.add_argument("--execute", required=True, action="store_true")
    a = p.parse_args()
    (job,) = json.loads(a.batch.read_text())["jobs"]
    if (
        not job.get("sst")
        or not 1 <= a.rounds <= 20
        or not a.target > 0
        or not 0 <= a.missing <= 1
    ):
        p.error("invalid settings")
    job["stl"] = str((a.batch.parent / job["stl"]).resolve())
    job.update(layer_height=job.get("layer_height", 0.005), layers=job.get("layers", 2))
    a.out.mkdir(parents=True)
    for i in range(a.rounds):
        spec = a.out / f"{i}.json"
        folder = a.out / str(i)
        spec.write_text(json.dumps(dict(jobs=[job])))
        subprocess.run(
            [
                sys.executable,
                Path(__file__).with_name("run.py"),
                spec,
                folder,
                "--execute",
            ],
            check=True,
        )
        result = measure(folder / job["name"])
        print(json.dumps(result), flush=True)
        with (a.out / "history.jsonl").open("a") as f:
            print(json.dumps(result), file=f)
        ratio = a.target / max(result["mean_yplus"], 1e-10)
        if 0.9 <= ratio <= 1.1 and result["missing"] <= a.missing:
            break
        if result["missing"] > a.missing and result["cells"] * 3 < job["cap"]:
            job["target"] *= 0.5
        job["layer_height"] *= float(np.clip(ratio, 0.5, 2))
    else:
        raise SystemExit("review: layer budget exhausted")
