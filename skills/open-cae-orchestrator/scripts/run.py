import argparse
import json
import subprocess
import sys
from pathlib import Path

p = argparse.ArgumentParser(
    description="Coordinate inspection stages, record a manifest and build a Markdown report from local results."
)

p.add_argument("out", type=Path)
for name in ("stl", "case", "mesh", "log", "monitor"):
    p.add_argument("--" + name, type=Path)
for name in ("window", "residual", "continuity", "span"):
    p.add_argument("--" + name)
a = p.parse_args()
if not any((a.stl, a.case, a.mesh, a.log)):
    p.error("select at least one check")
if a.monitor and not all((a.log, a.window, a.residual, a.continuity, a.span)):
    p.error("supply log, window and all limits")
root = Path(__file__).resolve().parents[2]
a.out.mkdir()
reports = []
manifest = []


def run(skill, *args):
    script = root / skill / "scripts/run.py"
    if skill == "openfoam-case-inspector":
        script = script.with_name("inspect_cfd.py")
    if skill == "stl-geometry-inspector":
        script = script.with_name("inspect_stl.py")
    cmd = [sys.executable, "-B", str(script), *map(str, args)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        (a.out / "failure.txt").write_text(proc.stderr)
        p.error("failed stage: " + skill)
    return json.loads(proc.stdout)


def record(name, data, ok):
    path = a.out / (name + ".json")
    status = "no_flags" if ok else "review"
    path.write_text(json.dumps(dict(status=status, result=data), indent=2))
    reports.append(path)
    manifest.append(dict(stage=name, status=status))


if a.stl:
    d = run("stl-geometry-inspector", a.stl)
    record("surface", d, d["status"] == "no_flagged_issues")
if a.case:
    d = run("openfoam-case-inspector", "cases", a.case)
    record("layout", d, bool(d) and all(not c["missing"] and c["initial"] for c in d))
if a.mesh:
    d = run("mesh-quality-inspector", a.mesh)
    record("mesh", d, d["status"] == "mesh_ok")
if a.log:
    d = run("openfoam-case-inspector", "log", a.log, "--csv", a.out / "residuals.csv")
    import re

    with a.log.open(errors="replace") as f:
        failed = any(
            re.search(
                r"FOAM FATAL|floating point exception|segmentation fault|\b(?:nan|inf)\b",
                line,
                re.I,
            )
            for line in f
        )
    record(
        "log",
        d,
        bool(d["records"])
        and not failed
        and any(line.strip() == "End" for _, line in d["selected_events"]),
    )
if a.monitor:
    d = run(
        "cfd-convergence-analyzer",
        a.log,
        a.monitor,
        "--window",
        a.window,
        "--residual",
        a.residual,
        "--continuity",
        a.continuity,
        "--span",
        a.span,
    )
    record("steady", d, d["status"] == "within_limits")
result = dict(
    stages=manifest,
    status="review" if any(x["status"] == "review" for x in manifest) else "no_flags",
)
(a.out / "manifest.json").write_text(json.dumps(result, indent=2))
run(
    "cae-report-generator",
    a.out / "report.md",
    *reports,
    "--title",
    "Open CAE inspection",
)
print(json.dumps(result))
if result["status"] == "review":
    raise SystemExit(1)
