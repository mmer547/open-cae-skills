import argparse
import json
import math
import re
from pathlib import Path

p = argparse.ArgumentParser(
    description="Review the latest checkMesh section for failed checks, skewness and non-orthogonality."
)

p.add_argument("log", type=Path)
p.add_argument("--max-skew", type=float)
p.add_argument("--max-angle", type=float)
a = p.parse_args()
s = re.split(r"(?m)^\s*Time\s*=", a.log.read_text(errors="replace"))[-1]
metrics = {}
flags = []
for k, pat, lim in [
    ("cells", r"^\s*cells:\s*", None),
    ("skew", r"Max skewness\s*=\s*", a.max_skew),
    ("angle_deg", r"non-orthogonality Max:\s*", a.max_angle),
    ("aspect_ratio", r"Max aspect ratio\s*[=:]\s*", None),
    ("min_volume", r"Min volume\s*=\s*", None),
]:
    if lim is not None and (not math.isfinite(lim) or lim < 0):
        p.error("invalid limit")
    m = re.search(pat + r"(\S+)", s, re.I | re.M)
    if m:
        x = float(m[1].rstrip(".,"))
        if not math.isfinite(x):
            flags.append(k + " nonfinite")
            continue
        metrics[k] = x
        if (lim is not None and x > lim) or (k == "min_volume" and x <= 0):
            flags.append(k)
    elif lim is not None:
        flags.append("missing " + k)
errors = [
    x.strip()
    for x in s.splitlines()
    if re.search(r"Failed [1-9]\d* mesh checks?|FOAM FATAL|^\s*\*\*\*", x, re.I)
]
ok = bool(re.search(r"(?m)^\s*Mesh OK\.?\s*$", s))
print(
    json.dumps(
        dict(
            metrics=metrics,
            issues=flags + errors,
            status="review" if flags or errors else "mesh_ok" if ok else "incomplete",
        )
    )
)
