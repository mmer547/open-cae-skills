import argparse
import csv
import json
import math
import re
from pathlib import Path

p = argparse.ArgumentParser(
    description="Screen a steady run using the last consecutive steps in a solver log and a monitored quantity CSV."
)

p.add_argument("log", type=Path)
p.add_argument("monitor", type=Path)
p.add_argument("--window", type=int, required=True)
for name in ("residual", "continuity", "span"):
    p.add_argument("--" + name, type=float, required=True)
a = p.parse_args()
if a.window < 2 or any(
    not math.isfinite(x) or x < 0 for x in [a.residual, a.continuity, a.span]
):
    p.error("invalid window or limits")
steps = []
bad = False
with a.log.open(errors="replace") as log:
    for line in log:
        if re.search(
            r"FOAM FATAL|floating point exception(?! trapping enabled)|\b(?:nan|inf)\b",
            line,
            re.I,
        ):
            bad = True
        if m := re.match(r"^\s*Time\s*=\s*(\S+)", line):
            t = float(m[1])
            if steps and t <= steps[-1][0]:
                steps = []
            steps.append((t, {}, []))
            steps = steps[-a.window :]
        if not steps:
            continue
        if m := re.search(
            r"Solving for ([^,]+),\s*Initial residual\s*=\s*([^,]+)", line
        ):
            field = m[1]
            d = steps[-1][1]
            value = abs(float(m[2]))
            if not math.isfinite(value):
                bad = True
                continue
            d[field] = max(value, d.get(field, 0))
        if "continuity errors" in line and (
            m := re.search(r"\bglobal\s*=\s*([^,]+)", line)
        ):
            value = abs(float(m[1]))
            if not math.isfinite(value):
                bad = True
                continue
            steps[-1][2].append(value)
values = {}
with a.monitor.open() as f:
    for row in csv.DictReader(f):
        t = float(row["time"])
        v = float(row["value"])
        if not math.isfinite(v) or t in values:
            p.error("duplicate time or nonfinite monitor")
        values[t] = v
if len(steps) < a.window or any(
    t not in values or not d or not c or d.keys() != steps[0][1].keys()
    for t, d, c in steps
):
    print(json.dumps({"status": "insufficient_data"}))
    raise SystemExit
v = [values[t] for t, d, c in steps]
r = max(max(d.values()) for t, d, c in steps)
cmax = max(max(c) for t, d, c in steps)
span = max(v) - min(v)
print(
    json.dumps(
        dict(
            status="within_limits"
            if not bad and r <= a.residual and cmax <= a.continuity and span <= a.span
            else "review",
            residual=r,
            continuity=cmax,
            span=span,
            error_marker=bad,
        ),
        allow_nan=False,
    )
)
