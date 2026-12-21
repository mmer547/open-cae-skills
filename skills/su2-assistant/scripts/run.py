import argparse
import csv
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(
    description="Generate a SU2 inviscid airfoil configuration and a discrete adjoint restart configuration for drag."
)

p.add_argument("out", type=Path)
p.add_argument("--mesh", type=Path, required=True)
for key in ["wall", "far"]:
    p.add_argument("--" + key, required=True)
for key in ["mach", "aoa"]:
    p.add_argument("--" + key, type=float, required=True)
p.add_argument("--execute", action="store_true")
p.add_argument("--adjoint", action="store_true")
a = p.parse_args()
if (
    not 0 < a.mach < 1
    or not math.isfinite(a.aoa)
    or a.wall == a.far
    or not all(re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in (a.wall, a.far))
):
    p.error("invalid markers or flow")
txt = a.mesh.read_text()
tags = set(re.findall(r"(?m)^\s*MARKER_TAG\s*=\s*(\S+)", txt))
if tags != {a.wall, a.far} or not re.search(r"(?m)^\s*NDIME\s*=\s*2\b", txt):
    p.error("need exactly wall and far markers in 2D")
a.out.mkdir()
shutil.copyfile(a.mesh, a.out / "grid.su2")
cfg = f"""SOLVER= EULER
MACH_NUMBER= {a.mach}
AOA= {a.aoa}
FREESTREAM_PRESSURE= 101325
FREESTREAM_TEMPERATURE= 288.15
REF_LENGTH= 1
REF_AREA= 1
MARKER_EULER= ( {a.wall} )
MARKER_FAR= ( {a.far} )
MARKER_MONITORING= ( {a.wall} )
MARKER_DESIGNING= ( {a.wall} )
OBJECTIVE_FUNCTION= DRAG
MESH_FILENAME= grid.su2
MESH_FORMAT= SU2
CONV_NUM_METHOD_FLOW= ROE
TIME_DISCRE_FLOW= EULER_IMPLICIT
CFL_NUMBER= 1.0
ITER= 500
SOLUTION_FILENAME= restart_flow.dat
RESTART_FILENAME= restart_flow.dat
TABULAR_FORMAT= CSV
"""
(a.out / "direct.cfg").write_text(
    cfg + "MATH_PROBLEM= DIRECT\nCONV_FILENAME= history\n"
)
(a.out / "adjoint.cfg").write_text(
    cfg + "MATH_PROBLEM= DISCRETE_ADJOINT\nCONV_FILENAME= history_adj\n"
)
r = {"markers": sorted(tags), "executed": False}
if a.execute:
    subprocess.run(["SU2_CFD", "direct.cfg"], cwd=a.out, check=True)
    with (a.out / "history.csv").open() as f:
        row = list(csv.DictReader(f, skipinitialspace=True))[-1]
    r.update(
        executed=True,
        last={
            k.strip(): v
            for k, v in row.items()
            if k.strip() in ("CL", "CD", "Inner_Iter")
        },
    )
    if a.adjoint:
        if not (a.out / "restart_flow.dat").is_file():
            p.error("missing restart")
        subprocess.run(["SU2_CFD_AD", "adjoint.cfg"], cwd=a.out, check=True)
        r["adjoint_executed"] = True
print(json.dumps(r))
