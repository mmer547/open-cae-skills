"""Reproduce high aspect ratio cells from the 2412 good benchmark."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("good", type=Path)
p.add_argument("out", type=Path)
a = p.parse_args()
a.out.mkdir()
for d in ("0", "system"):
    shutil.copytree(a.good / d, a.out / d)
(a.out / "constant").mkdir()
shutil.copyfile(
    a.good / "constant/transportProperties", a.out / "constant/transportProperties"
)
f = a.out / "system/blockMeshDict"
s = f.read_text().replace("simpleGrading (1 1 1)", "simpleGrading (200000 1 1)")
f.write_text(s)
for name, opts in [("blockMesh", []), ("checkMesh", []), ("foamToVTK", ["-with-ids"])]:
    with (a.out / ("log." + name)).open("x") as log:
        subprocess.run(
            [name, *opts], cwd=a.out, stdout=log, stderr=subprocess.STDOUT, check=True
        )
script = (
    Path(__file__).resolve().parents[1]
    / "skills/mesh-quality-inspector/scripts/overlay.py"
)
vtu = next((a.out / "VTK").rglob("internal.vtu"))
r = json.loads(
    subprocess.check_output(
        [
            sys.executable,
            script,
            vtu,
            a.out / "constant/polyMesh/sets/highAspectRatioCells",
            a.out / "overlay.png",
        ]
    )
)
if r != {"flagged": 100, "total": 400}:
    p.error("cell count regression")
print(json.dumps(r))
