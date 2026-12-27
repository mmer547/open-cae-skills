"""Summarize pinned regression checks for CI artifacts."""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
refs = {
    "ccx": (
        "2.20",
        {
            "u_mm": (1 / 105, 1e-5 / 105),
            "residual_u_mm": (0.5, 5e-6),
            "residual_peeq": (0.005, 5e-8),
            "contact.peak_reaction_N": (280000 / 11, 0.26),
            "contact.max_imbalance_N": (0.0, 0.26),
            "contact.final_gap_mm": (0.022, 5e-7),
            "transient.max_displacement_error_fraction": (0.0, 0.01),
            "transient.max_velocity_error_fraction": (0.0, 0.01),
        },
    ),
    "elmer": ("26.2", {"center_K": (325, 1e-5)}),
    "su2": (
        "8.3.0",
        {
            "baseline.CD": (0.004458752656, 4.458752656e-7),
            "baseline.CL": (0.2243292062, 2.243292062e-5),
        },
    ),
}
for key in ["1912", "2412"]:
    refs[key] = (key, {"final_time": (0.5, 0), "stopped_before_solver": (1, 0)})
table = {}
for key, (version, metrics) in refs.items():
    path = root / key / "result.json"
    row = {"version": version, "pass": path.is_file()}
    table[key] = row
    if not row["pass"]:
        continue
    data = json.loads(path.read_text())
    for name, (ref, tol) in metrics.items():
        val = data
        for part in name.split("."):
            val = val[part]
        if isinstance(val, list):
            val = max(val, key=lambda x: abs(x - ref))
        row[name] = dict(value=val, reference=ref, delta=val - ref, tolerance=tol)
        row["pass"] &= abs(val - ref) <= tol
(root / "deltas.json").write_text(json.dumps(table, indent=2))
if not all(r["pass"] for r in table.values()):
    raise SystemExit(1)
