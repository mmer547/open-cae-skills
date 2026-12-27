"""Run isolated solver regressions. A missing tool or failed comparison exits nonzero."""

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

from airfoil import mesh

here = Path(__file__).resolve().parent
root = here.parent / "skills"
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("profile", choices=["1912", "2412", "ccx", "elmer", "su2"])
p.add_argument("out", type=Path)
a = p.parse_args()
out = a.out.resolve()
out.mkdir()
result = {"profile": a.profile}


def require(value, msg):
    if not value:
        raise RuntimeError(msg)


def cli(name, *args, script="run.py", fail=False):
    r = subprocess.run(
        [sys.executable, root / name / "scripts" / script, *map(str, args)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    with (out / "commands.log").open("a") as f:
        f.write(r.stdout)
    require((r.returncode == 2 if fail else r.returncode == 0), r.stdout[-800:])
    if not fail:
        return json.loads(r.stdout.strip().splitlines()[-1])


def version(cmd, pattern):
    r = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    require(re.search(pattern, r.stdout), "unexpected version " + cmd[0])


if a.profile.isnumeric():
    c = out / "good"
    cli(
        "openfoam-case-generator",
        c,
        "--length",
        0.1,
        "--speed",
        1,
        "--nu",
        0.01,
        "--cells",
        20,
        "--end",
        0.5,
    )
    cli("openfoam-solver-assistant", c, "--solver", "icoFoam", "--block", "--execute")
    require("OPENFOAM=" + a.profile in (c / "log.blockMesh").read_text(), "wrong build")
    require((c / "0.5/U").is_file(), "missing final field")
    bad = out / "distorted"
    for d in ("constant", "0", "system"):
        shutil.copytree(c / d, bad / d)
    f = bad / "constant/polyMesh/points"
    txt = f.read_text()
    require("(0.05 0.05 0)" in txt, "unexpected vertex list")
    f.write_text(txt.replace("(0.05 0.05 0)", "(0.069 0.05 0)"))
    cli("openfoam-solver-assistant", bad, "--solver", "icoFoam", "--execute", fail=True)
    require(
        re.search(r"Failed [1-9]\d* mesh checks?", (bad / "log.checkMesh").read_text())
        and not (bad / "log.icoFoam").exists(),
        "quality gate not demonstrated",
    )
    result.update(final_time=0.5, stopped_before_solver=True)
elif a.profile == "ccx":
    version(["ccx", "-v"], r"Version 2\.20\b")
    data = cli(
        "calculix-assistant",
        out / "bar",
        "--length",
        100,
        "--width",
        10,
        "--height",
        5,
        "--force",
        1000,
        "--young",
        210000,
        "--poisson",
        0.3,
        "--execute",
    )
    require(
        all(math.isclose(u, 1 / 105, rel_tol=1e-5) for u in data["u_mm"]),
        "displacement mismatch",
    )
    result.update(data)
    jobs = json.loads((root.parent / "examples/calculix.json").read_text())["jobs"]
    histories = {}
    for job in jobs:
        kind = job["analysis"]
        args = [out / job["name"]]
        script = "run.py"
        if kind.startswith("ccx_"):
            args.insert(0, kind[4:])
            script = "response.py"
        for key, value in job.items():
            if key not in {"analysis", "name"}:
                args.extend(["--" + key.replace("_", "-"), value])
        data = cli("calculix-assistant", *args, "--execute", script=script)
        require(data["status"] == "within_limits", kind + " history mismatch")
        histories[kind] = data
    plastic = histories["plasticity"]
    result["residual_u_mm"] = plastic["observed"]["unload"]["u_mm"]
    result["residual_peeq"] = plastic["observed"]["unload"]["peeq"]
    result["contact"] = histories["ccx_contact"]["observed"]
    result["transient"] = histories["ccx_transient"]["observed"]
elif a.profile == "elmer":
    import vtk

    cli(
        "elmer-fem-assistant",
        out / "heat",
        "--length",
        2,
        "--height",
        1,
        "--hot",
        350,
        "--cold",
        300,
        "--k",
        10,
        "--execute",
    )
    require(
        "ELMER SOLVER (v 26.2)" in (out / "commands.log").read_text(),
        "wrong Elmer version",
    )
    r = vtk.vtkXMLUnstructuredGridReader()
    r.SetFileName(str(next((out / "heat/mesh").glob("temperature*.vtu"))))
    r.Update()
    o = r.GetOutput()
    vals = [
        o.GetPointData().GetArray("temperature").GetValue(i)
        for i in range(o.GetNumberOfPoints())
        if math.dist(o.GetPoint(i), (1, 0.5, 0)) < 1e-7
    ]
    require(len(vals) == 1 and abs(vals[0] - 325) < 1e-5, "temperature mismatch")
    result["center_K"] = vals[0]
else:
    for exe in ("SU2_CFD", "SU2_CFD_AD"):
        version([exe, "-h"], r"v8\.3\.0")
    mesh(out / "grid.su2")
    data = cli(
        "su2-assistant",
        here / "naca.cfg",
        out / "grid.su2",
        out / "run",
        "--execute",
        script="verify_step.py",
    )
    for f in ("base/SU2_DOT_AD.log", "trial/SU2_DEF.log"):
        require(
            "Release 8.3.0" in (out / "run" / f).read_text(), "wrong AD or DEF build"
        )
    for k, val in [("CD", 0.004458752656), ("CL", 0.2243292062)]:
        require(math.isclose(data["baseline"][k], val, rel_tol=1e-4), "regression " + k)
    result.update(data)
(out / "result.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result))
