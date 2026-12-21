import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

p = argparse.ArgumentParser(
    description="Coordinate inspection stages, record a manifest and build a Markdown report from local results."
)

p.add_argument("out", type=Path)
for name in ("stl", "case", "mesh", "log", "monitor"):
    p.add_argument("--" + name, type=Path)
for name in ("window", "residual", "continuity", "span"):
    p.add_argument("--" + name)
p.add_argument("--resume", action="store_true")
p.add_argument("--figure", type=Path)
a = p.parse_args()
if not any((a.stl, a.case, a.mesh, a.log)):
    p.error("select at least one check")
if a.monitor and not all((a.log, a.window, a.residual, a.continuity, a.span)):
    p.error("supply log, window and all limits")
root = Path(__file__).resolve().parents[2]
if a.case and (
    a.case.resolve() in a.out.resolve().parents or a.case.resolve() == a.out.resolve()
):
    p.error("keep outputs outside case")
history = a.out / "history.jsonl"
if a.resume:
    if not history.is_file():
        p.error("missing history")
else:
    a.out.mkdir()


lock = (a.out / ".lock").open("a")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    p.error("inspection already running")


def digest(path):
    h = hashlib.sha256()
    if path.is_symlink():
        p.error("symlink input")
    for sub in sorted(path.rglob("*")) if path.is_dir() else [path]:
        if sub.is_symlink():
            p.error("symlink input")
        h.update(str(sub.relative_to(path)).encode() + b"\0")
        if sub.is_file():
            part = hashlib.sha256()
            with sub.open("rb") as src:
                for buf in iter(lambda: src.read(1048576), b""):
                    part.update(buf)
            h.update(part.digest())
    return h.hexdigest()


def save(path, data):
    with tempfile.NamedTemporaryFile("w", dir=a.out, delete=False) as f:
        json.dump(data, f, indent=2)
    Path(f.name).replace(path)


settings = {
    k: ({"path": str(v.resolve()), "hash": digest(v)} if isinstance(v, Path) else v)
    for k, v in vars(a).items()
    if k not in ("out", "resume")
}
previous = {}
if a.resume:
    entries = history.read_bytes().splitlines(keepends=True)
    for index, line in enumerate(entries):
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            if index != len(entries) - 1:
                raise
            (a.out / ("damaged-" + uuid.uuid4().hex)).write_bytes(line)
            history.write_bytes(b"".join(entries[:-1]))
            break
        if "settings" in event:
            previous = event["settings"]
changes = (
    {k: [previous.get(k), v] for k, v in settings.items() if previous.get(k) != v}
    if a.resume
    else {}
)


if a.resume and history.stat().st_size and not history.read_bytes().endswith(b"\n"):
    with history.open("ab") as tail:
        tail.write(b"\n")


def event(data):
    with history.open("a") as f:
        f.write(json.dumps(data) + "\n")


event(dict(settings=settings, changes=changes))
cache = a.out / "cache"
cache.mkdir(exist_ok=True)
reused = []

reports = []
manifest = []


def run(skill, *args):
    script = root / skill / "scripts/run.py"
    if skill == "openfoam-case-inspector":
        script = script.with_name("inspect_cfd.py")
    if skill == "stl-geometry-inspector":
        script = script.with_name("inspect_stl.py")
    name = skill + ("-" + str(args[0]) if skill == "openfoam-case-inspector" else "")
    keyfile = cache / (name + ".json")
    log_stage = name == "openfoam-case-inspector-log"
    csvfile = a.out / "residuals.csv"
    key = [
        digest(script),
        digest(Path(__file__)),
        *[
            settings[k]
            for k in {
                "stl-geometry-inspector": ["stl"],
                "openfoam-case-inspector-cases": ["case"],
                "openfoam-case-inspector-log": ["log"],
                "mesh-quality-inspector": ["mesh"],
                "cfd-convergence-analyzer": [
                    "log",
                    "monitor",
                    "window",
                    "residual",
                    "continuity",
                    "span",
                ],
            }.get(name, [])
        ],
    ]
    if a.resume and keyfile.is_file() and skill != "cae-report-generator":
        try:
            cached = json.loads(keyfile.read_text())
            if (
                cached.get("checksum")
                != hashlib.sha256(
                    json.dumps(cached["data"], sort_keys=True).encode()
                ).hexdigest()
            ):
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError):
            event(dict(rebuilding=name))
            cached = {"key": None}
        if key == cached.get("key") and (
            not log_stage
            or (csvfile.is_file() and digest(csvfile) == cached.get("csv"))
        ):
            reused.append(name)
            event(dict(reused=name))
            return cached["data"]
    if log_stage:
        tmp = cache / (uuid.uuid4().hex + ".csv")
        args = (*args[:-1], tmp)
    cmd = [sys.executable, "-B", str(script), *map(str, args)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        (a.out / "failure.txt").write_text(proc.stderr)
        p.error("failed stage: " + skill)
    data = json.loads(proc.stdout)
    if log_stage:
        tmp.replace(csvfile)
    save(
        keyfile,
        dict(
            key=key,
            data=data,
            checksum=hashlib.sha256(
                json.dumps(data, sort_keys=True).encode()
            ).hexdigest(),
            csv=digest(csvfile) if log_stage else None,
        ),
    )
    event(dict(completed=name))
    return data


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
                r"FOAM FATAL|floating point exception(?! trapping enabled)|segmentation fault|\b(?:nan|inf)\b",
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
result.update(reused=reused, changes=changes)
notes = []
for key, pair in changes.items():
    notes.extend(["--note", key + " " + json.dumps(pair, ensure_ascii=False)])
tmp_report = cache / (uuid.uuid4().hex + ".md")
run(
    "cae-report-generator",
    tmp_report,
    *reports,
    "--title",
    "Open CAE inspection",
    *notes,
    *(["--figure", a.figure] if a.figure else []),
)
tmp_report.replace(a.out / "report.md")
save(a.out / "manifest.json", result)
(a.out / "failure.txt").unlink(missing_ok=True)
event(dict(finished=result["status"]))
print(json.dumps(result))
if result["status"] == "review":
    raise SystemExit(1)
