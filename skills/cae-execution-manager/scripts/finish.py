import csv
import json
import subprocess
import sys


def finish(case, work, job, state, root, call):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy

    review = work / "review"
    with (review / "residuals.csv").open() as f:
        rows = list(csv.DictReader(f))
    fields = {}
    for row in rows:
        fields.setdefault(row["field"], []).append(float(row["initial"]))
    call(["foamToVTK", "-latestTime", "-name", work.name], "export")
    path = next((case / work.name).rglob("internal.vtu"))
    reader = vtk.vtkXMLUnstructuredGridReader()
    reader.SetFileName(str(path))
    reader.Update()
    mesh = reader.GetOutput()
    centers = vtk.vtkCellCenters()
    centers.SetInputData(mesh)
    centers.Update()
    pts = vtk_to_numpy(centers.GetOutput().GetPoints().GetData())
    speed = np.linalg.norm(vtk_to_numpy(mesh.GetCellData().GetArray("U")), axis=1)
    if not np.isfinite(speed).all():
        raise ValueError("nonfinite velocity")
    z = job.get("slice_z", float((pts[:, 2].min() + pts[:, 2].max()) / 2))
    idx = np.abs(pts[:, 2] - z)
    mask = idx <= idx.min() + 1e-7
    fig, (vel, res) = plt.subplots(2, 1, figsize=(9, 8), layout="constrained")
    sc = vel.scatter(pts[mask, 0], pts[mask, 1], c=speed[mask], s=10, cmap="viridis")
    vel.set(
        aspect="equal",
        xlabel="x (m)",
        ylabel="y (m)",
        title="Cell centres nearest z = %g m" % z,
    )
    fig.colorbar(sc, ax=vel, label="Speed (m/s)")
    for name, vs in fields.items():
        res.semilogy(np.maximum(vs, 1e-16), label=name)
    res.set(
        xlabel="Linear solve per field",
        ylabel="Initial residual",
        title="Last solver invocation",
    )
    if fields:
        res.legend()
    fig.savefig(work / "flow.png", dpi=125)
    plt.close(fig)
    metrics = {
        "last_initial": {k: v[-1] for k, v in fields.items()},
        "max_speed_m_s": float(speed.max()),
        "status": "not_assessed",
    }
    if "limits" in job:
        limits = job["limits"]
        w = limits["window"]
        import re

        log = work / state["log"]
        cont = [
            abs(float(x))
            for x in re.findall(
                r"continuity errors.*?global = ([^,]+)", log.read_text()
            )
        ]
        ok = (
            fields
            and len(cont) >= w
            and max(cont[-w:]) <= limits["continuity"]
            and all(
                len(v) >= w and max(v[-w:]) <= limits["residual"]
                for v in fields.values()
            )
        )
        metrics["status"] = "within_limits" if ok else "review"
        metrics["limits"] = limits
    if "stl" in job:
        files = list((case / "postProcessing/coeff").glob("*/coefficient.dat"))
        coeff = max(files, key=lambda x: float(x.parent.name)).read_text().splitlines()
        labels = next(line[1:].split() for line in coeff if line.startswith("# Time"))
        values = [
            dict(zip(labels, map(float, line.split())))
            for line in coeff
            if line.strip() and not line.startswith("#")
        ]
        metrics.update({k: values[-1][k] for k in ["Cd", "Cl"]})
        if "limits" in job and "cd_span" in limits:
            tail = [row["Cd"] for row in values[-w:]]
            metrics["cd_span"] = max(tail) - min(tail)
            if len(tail) < w or metrics["cd_span"] > limits["cd_span"]:
                metrics["status"] = "review"
    if metrics["status"] == "review":
        state["status"] = "review"
    (work / "metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False))
    subprocess.run(
        [
            sys.executable,
            root / "cae-report-generator/scripts/run.py",
            work / "summary.md",
            work / "metrics.json",
            *sorted(review.glob("*.json")),
            "--figure",
            work / "flow.png",
            "--bundle",
            "--title",
            job["name"],
        ],
        check=True,
    )
