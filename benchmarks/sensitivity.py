"""Quarantine unreliable SU2 sensitivities and chart central difference errors."""

import argparse
import itertools
import json
import subprocess
import sys
from pathlib import Path

import matplotlib
from airfoil import mesh

matplotlib.use("Agg")
from matplotlib import pyplot as plt

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("out", type=Path)
p.add_argument("--execute", action="store_true", required=True)
a = p.parse_args()
a.out.mkdir()
here = Path(__file__).resolve().parent
script = here.parent / "skills/su2-assistant/scripts/verify_step.py"
results = []
for n, l in [(64, 16), (96, 28)]:
    grid = a.out / f"{n}.su2"
    mesh(grid, n, l)
    for pos, h in itertools.product([0.2, 0.5], [0.0001, 0.0002]):
        key = f"g{n}_x{pos}_h{h}"
        cfg = a.out / (key + ".cfg")
        cfg.write_text(
            (here / "naca.cfg")
            .read_text()
            .replace("DV_PARAM= ( 1, 0.2 )", f"DV_PARAM= ( 1, {pos} )")
        )
        folder = a.out / key
        with (a.out / (key + ".log")).open("x") as log:
            r = subprocess.run(
                [
                    sys.executable,
                    script,
                    cfg,
                    grid,
                    folder,
                    "--delta",
                    str(h),
                    "--execute",
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        f = folder / "comparison.json"
        row = json.loads(f.read_text()) if f.exists() else {"status": "solver_error"}
        ok = (
            r.returncode == 0
            and row.get("improved")
            and row["baseline"]["CD"] >= 0
            and row["trial"]["CD"] >= 0
        )
        if not ok and folder.exists():
            quarantine = a.out / "quarantine"
            quarantine.mkdir(exist_ok=True)
            folder.rename(quarantine / key)
        results.append(dict(grid=n, position=pos, delta=h, accepted=bool(ok), **row))
        (a.out / "summary.json").write_text(json.dumps(results, indent=2))
for pos in [0.2, 0.5]:
    fig, ax = plt.subplots()
    for n in [64, 96]:
        group = [
            r
            for r in results
            if r["grid"] == n and r["position"] == pos and "relative_error" in r
        ]
        if group:
            ax.plot(
                [r["delta"] for r in group],
                [100 * r["relative_error"] for r in group],
                "o-",
                label=str(n),
            )
    ax.axhline(5, color="red", ls="--", label="5% limit")
    ax.legend()
    ax.set(
        xlabel="Central step", ylabel="Relative error (%)", title=f"Hicks-Henne x={pos}"
    )
    fig.savefig(a.out / f"errors-{pos}.png")
if any(x.get("status") == "solver_error" for x in results) or not any(
    x["accepted"] for x in results
):
    raise SystemExit(1)
