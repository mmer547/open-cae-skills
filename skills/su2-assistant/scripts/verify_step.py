"""One design variable, steady discrete adjoint. Use a trusted SU2 configuration."""

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--previous", type=Path)
p.add_argument("config", type=Path)
p.add_argument("mesh", type=Path)
p.add_argument("out", type=Path)
p.add_argument("--delta", type=float, default=0.0001)
p.add_argument("--step", type=float, default=0.0005)
p.add_argument("--rtol", type=float, default=0.05)
p.add_argument("--execute", action="store_true", required=True)
a = p.parse_args()
if not (0 < a.delta < 1 and 0 < a.step < 1 and 0 < a.rtol < 1):
    p.error("invalid step or tolerance")
base = a.config.read_text()
import hashlib

stamp = hashlib.sha256(
    a.mesh.read_bytes() + base.encode() + str((a.delta, a.step)).encode()
).hexdigest()
if a.previous and (a.previous / "inputs").read_text() != stamp:
    p.error("different SU2 inputs")
a.out.mkdir()
(a.out / "inputs").write_text(stamp)


def config(folder, **updates):
    s = base
    for k, v in updates.items():
        s, n = re.subn(r"(?m)^" + k + r"\s*=.*$", k + "= " + str(v), s)
        if n != 1:
            p.error("expected one " + k)
    (folder / "case.cfg").write_text(s)


def run(d, tool):
    with (d / (tool + ".log")).open("x") as f:
        subprocess.run(
            [tool, "case.cfg"], cwd=d, stdout=f, stderr=subprocess.STDOUT, check=True
        )


def result(d, adj=False):
    with (d / ("adj.csv" if adj else "history.csv")).open() as f:
        row = list(csv.DictReader(f, skipinitialspace=True))[-1]
    row = {k.strip(): float(v) for k, v in row.items()}
    rho = next(v for k, v in row.items() if k.lower().startswith("rms["))
    if not all(map(math.isfinite, row.values())) or rho > -10:
        p.error("insufficient residual reduction in " + str(d))
    return {} if adj else {k: row[k] for k in ["CL", "CD"]}


def solve(name, change=0):
    d = a.out / name
    if a.previous:
        prior = a.previous / name
        if (prior / "finished").is_file() and (prior / "finished").read_text() == str(
            change
        ):
            shutil.copytree(prior, d)
            return result(d)
    d.mkdir()
    shutil.copyfile(a.mesh, d / "grid.su2")
    if change:
        config(d, DV_VALUE=change)
        run(d, "SU2_DEF")
    config(d, MESH_FILENAME="deformed.su2" if change else "grid.su2")
    run(d, "SU2_CFD")
    values = result(d)
    if name != "base":
        (d / "finished").write_text(str(change))
    return values


data = {"baseline": solve("base")}
if data["baseline"]["CD"] < 0:
    data["status"] = "negative_drag"
    (a.out / "comparison.json").write_text(json.dumps(data))
    raise SystemExit(1)
d = a.out / "base"
if not (d / "finished").exists():
    config(d, MATH_PROBLEM="DISCRETE_ADJOINT", CONV_FILENAME="adj")
    run(d, "SU2_CFD_AD")
    result(d, True)
    run(d, "SU2_DOT_AD")
    (d / "finished").write_text("0")
g = float((d / "gradient.dat").read_text().strip().splitlines()[-1])
if not math.isfinite(g):
    p.error("invalid derivative")
fd = (solve("plus", a.delta)["CD"] - solve("minus", -a.delta)["CD"]) / (2 * a.delta)
err = abs(g - fd) / max(abs(fd), 1e-15)
data.update(projected=g, finite_difference=fd, relative_error=err)
if err <= a.rtol and g * fd > 0:
    dx = -math.copysign(a.step, g)
    new = solve("trial", dx)
    data.update(change=dx, trial=new, improved=0 <= new["CD"] < data["baseline"]["CD"])
else:
    data["status"] = "gradient_mismatch"
(a.out / "comparison.json").write_text(json.dumps(data, indent=2))
print(json.dumps(data))
if not data.get("improved"):
    raise SystemExit(1)
