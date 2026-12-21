import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(
    description="Plan or run a trusted classic OpenFOAM case and diagnose common log failures."
)

p.add_argument("case", type=Path, nargs="?")
p.add_argument("--diagnose", type=Path)
p.add_argument("--solver", choices=["icoFoam", "simpleFoam", "pimpleFoam"])
p.add_argument("--block", action="store_true")
p.add_argument("--execute", action="store_true")
a = p.parse_args()


def issues(txt):
    return [
        tip
        for pat, tip in [
            (r"FOAM FATAL IO", "check dictionary or missing field"),
            (r"FOAM FATAL", "inspect fatal context"),
            (
                r"floating point exception(?! trapping enabled)|\bnan\b",
                "check fields, mesh and time step",
            ),
            (r"Failed [1-9]\d* mesh checks?", "review failed mesh sets"),
            (r"segmentation fault", "check build and libraries"),
        ]
        if re.search(pat, txt, re.I)
    ]


if a.diagnose:
    print(json.dumps(issues(a.diagnose.read_text(errors="replace"))))
    raise SystemExit
if not a.case or not a.solver:
    p.error("case and solver required")
control = (a.case / "system/controlDict").read_text()
if not re.search(r"(?m)^\s*application\s+" + a.solver + r"\s*;", control):
    p.error("application not confirmed")
plan = (["blockMesh"] if a.block else []) + ["checkMesh", a.solver]
if not a.execute:
    print(json.dumps(dict(plan=plan)))
    raise SystemExit
if a.block and (a.case / "constant/polyMesh").exists():
    p.error("existing mesh")
if any(not shutil.which(tool) for tool in plan):
    p.error("missing OpenFOAM utilities")
for tool in plan:
    path = a.case / ("log." + tool)
    with path.open("x") as f:
        result = subprocess.run([tool], cwd=a.case, stdout=f, stderr=subprocess.STDOUT)
    txt = path.read_text(errors="replace")
    if (
        result.returncode
        or issues(txt)
        or (tool == "checkMesh" and "Mesh OK" not in txt)
        or not re.search(r"(?m)^\s*End\s*$", txt)
    ):
        p.error(str(path) + " check status " + str(issues(txt)))
print(json.dumps(dict(completed=plan)))
