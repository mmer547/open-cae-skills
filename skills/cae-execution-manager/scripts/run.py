"""Plan or execute a sequential, isolated batch of CAE cases."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import adapters
import checkpoints
import health
from external import transient, write_case

root = Path(__file__).resolve().parents[2]


def save(path, obj):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(obj, f, indent=2, allow_nan=False)
    Path(f.name).replace(path)


def single(s, key):
    vals = re.findall(
        r"(?<!\w)" + key + r"\s+([^;]+);",
        re.sub(r"/\*.*?\*/|//[^\n]*", "", s, flags=re.S),
    )
    if len(vals) != 1:
        raise ValueError("expected single " + key)
    return vals[0].strip()


def edit(path, key, value):
    text = path.read_text()
    single(text, key)
    text, n = re.subn(
        r"(?<!\w)" + key + r"\s+[^;]+;", lambda m: key + " " + str(value) + ";", text
    )
    if n != 1:
        raise ValueError("ambiguous " + key)
    path.write_text(text)


def identify(job):
    n = job["name"]
    if not re.fullmatch("[a-zA-Z0-9_-]+", n):
        raise ValueError("invalid name")
    if "analysis" in job:
        return adapters.plan(job)
    common = set(
        "name ranks retries checkpoint solver limits max_co residual_ceiling extend slice_z cap required_fields checkpoint_limits".split()
    )
    specific = (
        {"case"}
        if "case" in job
        else set(
            "stl speed nu end spacing target area layer_height layers dt sst intensity mixing_length".split()
        )
        if "stl" in job
        else set("speed nu end cells length".split())
    )
    if "checkpoint_limits" in job:
        health.validate(job["checkpoint_limits"])
        if "k" in job["checkpoint_limits"] and not (job.get("sst") or "case" in job):
            raise ValueError("SST limits require an SST job or an existing case")
    if set(job) - common - specific:
        raise ValueError("unknown job options " + str(set(job) - common - specific))
    if "layer_height" in job and (
        not job.get("sst")
        or not 0 < job["layer_height"] < math.inf
        or type(job["layers"]) is not int
        or not 1 <= job["layers"] <= 100
    ):
        raise ValueError("invalid layer controls")
    if "dt" in job and not 0 < job["dt"] < math.inf:
        raise ValueError("invalid dt")
    if job.get("sst") and (
        "dt" not in job
        or not 0 < job["intensity"] < 1
        or not 0 < job["mixing_length"] < math.inf
    ):
        raise ValueError("incomplete SST inputs")
    if "cd_span" in job.get("limits", {}) and "stl" not in job:
        raise ValueError("Cd requires generated external case")
    for k, default, lo, hi in [
        ("ranks", 1, 1, 256),
        ("retries", 0, 0, 4),
        ("checkpoint", 1, 1, 10**9),
    ]:
        if type(job.get(k, default)) is not int or not lo <= job.get(k, default) <= hi:
            raise ValueError(k)
    if "case" in job and "stl" in job:
        raise ValueError("choose case or stl")
    if "case" in job:
        case = Path(job["case"])
        solver = single((case / "system/controlDict").read_text(), "application")
        if not all((case / d).is_dir() for d in ["system", "constant", "0"]):
            raise ValueError("incomplete source case")
        if solver not in ["icoFoam", "simpleFoam", "pimpleFoam"]:
            raise ValueError("unsupported application")
    elif "stl" in job:
        solver = "pimpleFoam" if "dt" in job else "simpleFoam"
        if not Path(job["stl"]).is_file():
            raise ValueError("missing STL")
        if type(job["end"]) is not int or type(job["cap"]) is not int:
            raise ValueError("integer iterations and cell cap")
    else:
        solver = "icoFoam"
    for k in (
        ["speed", "nu", "end", "spacing", "target", "area", "cap"]
        if "stl" in job
        else []
        if "case" in job
        else ["speed", "nu", "end", "cells", "length"]
    ):
        if not 0 < job[k] < math.inf:
            raise ValueError(k)
    if job.get("solver", solver) != solver:
        raise ValueError("conflicting solver")
    if "limits" in job:
        v = job["limits"]
        if (
            type(v["window"]) is not int
            or v["window"] < 2
            or not all(
                0 <= x < math.inf
                for x in (v["residual"], v["continuity"], v.get("cd_span", 0))
            )
        ):
            raise ValueError("invalid limits")
    if (
        not 0 < job.get("max_co", 1) < math.inf
        or not 0 < job.get("residual_ceiling", 1e6) < math.inf
    ):
        raise ValueError("invalid residual ceiling")
    return solver


def snapshot(case, n, required=("U", "p")):
    """Locate written fields for reconstruction or repartition, not for restart."""
    roots = checkpoints.rank_roots(case, n)
    common = set.intersection(*(checkpoints.times(r) for r in roots))
    for t in sorted(common, key=float, reverse=True):
        if all(checkpoints.complete(r / t, required) for r in roots):
            return t
    raise ValueError("no common complete checkpoint")


def digest(paths, base):
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(str(path.relative_to(base)).encode() + b"\0")
        with path.open("rb") as stream:
            sub = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                sub.update(chunk)
        h.update(sub.digest())
    return h.hexdigest()


def source_hash(job):
    if "case" in job:
        src = Path(job["case"])
        return digest(
            [
                p
                for k in ["0", "constant", "system"]
                for p in (src / k).rglob("*")
                if p.is_file()
            ],
            src,
        )
    if "stl" in job:
        src = Path(job["stl"])
        return digest([src], src.parent)
    return ""


def execute(job, out, solver, resume, recover=False):
    name = job["name"]
    d = out / name
    case = d / "case"
    n = job.get("ranks", 1)
    stamp = d / "state.json"

    limits = job.get("checkpoint_limits")
    required = ["U", "p"] + job.get("required_fields", [])
    sst = bool(
        job.get("sst") or (limits and "k" in limits) or set(health.SST) <= set(required)
    )
    if sst:
        required.extend(k for k in health.SST if k not in required)

    def event(**kw):
        msg = dict(at=time.time(), job=name, **kw)
        with (out / "events.jsonl").open("a") as f:
            f.write(json.dumps(msg) + "\n")
        if "stage" in kw:
            print(json.dumps(msg), flush=True)

    roots = checkpoints.rank_roots(case, n)

    def screen(t, error):
        if not re.fullmatch(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", t):
            raise ValueError("invalid checkpoint time")
        written = all(checkpoints.complete(r / t, required) for r in roots)
        if not health.check(roots if written else [], t, error, limits, event, sst):
            return False
        if written:
            checkpoints.index(case, n, required, save, only=t)
        elif not float(t):
            raise ValueError("missing initial fields")
        return True

    last_step = None

    def call(cmd, label, watch=False):
        nonlocal last_step
        log = work / (label + ".log")
        event(stage=label, log=str(log))
        passed = False
        diverged = False
        last = None
        error = None
        with log.open("x") as f:
            proc = subprocess.Popen(
                cmd,
                cwd=case,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                start_new_session=True,
            )
            try:
                for line in proc.stdout:
                    f.write(line)
                    if re.fullmatch(r"End(?::.*)?", line.strip()):
                        passed = True
                    if watch:
                        if m := re.match(r"^\s*Time = (\S+)", line):
                            last_step = float(m[1])
                            if limits and last:
                                if not screen(last, error):
                                    diverged = True
                                    break
                            elif (
                                not limits and last
                                and (case if n == 1 else case / "processor0")
                                .joinpath(last, "U")
                                .is_file()
                            ):
                                checkpoints.index(
                                    case, n, required, save, before=last_step
                                )
                            last = m[1]
                            error = None
                            event(step=last)
                            f.flush()
                        if limits and last and "continuity errors" in line:
                            error = max(error or 0, health.continuity(line))
                        if m := re.search(
                            r"Solving for ([^,]+), Initial residual = ([^,]+)", line
                        ):
                            v = float(m[2])
                            if math.isfinite(v):
                                event(field=m[1], initial=v, step=last)
                            if not math.isfinite(v) or abs(v) > job.get(
                                "residual_ceiling", 1e6
                            ):
                                diverged = True
                        if re.search(
                            r"floating point exception(?! trapping enabled)|\bnan\b|SIGFPE\b(?!\))",
                            line,
                            re.I,
                        ):
                            diverged = True
                        if m := re.search(r"Courant Number.*max:\s*(\S+)", line):
                            co = float(m[1])
                            if math.isfinite(co):
                                event(max_co=co, step=last)
                            if not math.isfinite(co) or co > job.get(
                                "max_co", math.inf
                            ):
                                diverged = True
                        if diverged:
                            break
            finally:
                if not passed and proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
        if diverged:
            return False
        if proc.returncode or not passed:
            raise RuntimeError("failed " + str(log))
        if watch and limits and last:
            return screen(last, error)
        return True

    fingerprint = hashlib.sha256(
        json.dumps(
            {
                k: v
                for k, v in job.items()
                if k not in ("extend", "retries", "residual_ceiling")
            },
            sort_keys=True,
        ).encode()
        + source_hash(job).encode()
        + (b"sst-health-v1" if limits and sst else b"")
        + os.getenv("WM_PROJECT_VERSION", "").encode()
    ).hexdigest()
    if n > 1 and (
        not shutil.which("mpirun")
        or "/openfoam/lib/dummy" in os.environ.get("LD_LIBRARY_PATH", "")
    ):
        raise ValueError("use an MPI-enabled profile and mpirun")

    def checkpoint_hash(t):
        roots = [case / f"processor{i}" for i in range(n)] if n > 1 else [case]
        return digest([folder / t / k for folder in roots for k in ("U", "p")], case)

    staged = d / "prepared"
    if not resume:
        if recover and d.exists() and not staged.exists():
            d.rename(Path(tempfile.mkdtemp(dir=out, prefix="incomplete-")) / "job")
        if recover and staged.exists():
            if (d / "input").read_text() != fingerprint:
                raise ValueError("mesh input changed")
            if case.exists():
                case.rename(Path(tempfile.mkdtemp(dir=d, prefix="failed-")) / "case")
            shutil.copytree(staged, case)
        else:
            d.mkdir()
    control = case / "system/controlDict"
    if resume:
        state = json.loads(stamp.read_text())
        if (
            state["input"] != fingerprint
            or state["solver"] != solver
            or state["ranks"] != n
        ):
            raise ValueError("restart layout mismatch")
        if recover or state["status"] == "running":
            before = (
                float(single(control.read_text(), "endTime"))
                if state["status"] == "running"
                else math.inf
            )
            t = checkpoints.index(case, n, required, save, restore=True, before=before)
            if t != state.get("latest_written"):
                state["status"] = "running"
            event(stage="restored", checkpoint=t)
        if state["status"] in ("complete", "review", "solved"):
            t = state["latest_written"]
            checkpoints.verify(case, n, required, t)
            if checkpoint_hash(t) != state["fields"]:
                raise ValueError("changed checkpoint")
        if state["status"] in ("complete", "review") and "extend" not in job:
            return state
        if (
            "extend" in job
            and state["status"] == "solved"
            and job["extend"] != float(single(control.read_text(), "endTime"))
        ):
            raise ValueError("finish pending report before extending")
        if "extend" in job and state["status"] != "solved":
            end = float(single(control.read_text(), "endTime"))
            if job["extend"] == end and state["status"] in ("complete", "review"):
                return state
            if not end <= job["extend"] < math.inf:
                raise ValueError("extend must increase endTime")
            edit(control, "endTime", job["extend"])
        work = Path(tempfile.mkdtemp(prefix="attempt-", dir=d))
    else:
        work = Path(tempfile.mkdtemp(prefix="attempt-", dir=d))
        if staged.exists():
            pass
        elif "case" in job:
            src = Path(job["case"])
            for folder in ["0", "constant", "system"]:
                if (src / folder).is_symlink() or any(
                    p.is_symlink() for p in (src / folder).rglob("*")
                ):
                    raise ValueError("use self-contained inputs")
                shutil.copytree(src / folder, case / folder)
        elif "stl" in job:
            write_case(case, job, root)
            if "dt" in job:
                transient(case, job)
            if "layer_height" in job:
                from layers import configure

                configure(case, job["layer_height"], job["layers"])
        else:
            args = [
                str(x)
                for k in ["length", "speed", "nu", "cells", "end"]
                for x in ("--" + k, job[k])
            ]
            subprocess.run(
                [
                    sys.executable,
                    root / "openfoam-case-generator/scripts/run.py",
                    case,
                    *args,
                ],
                check=True,
            )
        if "checkpoint" in job and "stl" not in job:
            edit(control, "writeControl", "timeStep")
            edit(control, "writeInterval", job["checkpoint"])

        def stage(key):
            temp = work / ("saved-" + key)
            shutil.copytree(case, temp)
            temp.rename(d / key)

        if not staged.exists():
            (d / "input").write_text(fingerprint)
            stage("prepared")
        for key in ["snapped", "blocked"]:
            if (d / key).exists():
                shutil.copytree(d / key, case, dirs_exist_ok=True)
                break
        if not (case / "constant/polyMesh").exists():
            call(["blockMesh"], "blockMesh")
            stage("blocked")
        if (case / "system/snappyHexMeshDict").exists() and not (
            d / "snapped"
        ).exists():
            call(["snappyHexMesh", "-overwrite"], "snappyHexMesh")
            stage("snapped")
        call(["checkMesh"], "checkMesh")
        chk = (work / "checkMesh.log").read_text()
        if "Mesh OK." not in chk or "Failed " in chk:
            raise ValueError("mesh quality rejected")
        count = int(re.search(r"cells:\s*(\d+)", chk)[1])
        if count > job.get("cap", math.inf):
            raise ValueError("cell budget exceeded")
        shutil.copyfile(work / "checkMesh.log", d / "mesh.log")
        if n > 1:
            (case / "system/decomposeParDict").write_text(
                "FoamFile { version 2.0; format ascii; class dictionary; object decomposeParDict; }\nnumberOfSubdomains "
                + str(n)
                + "; method simple; simpleCoeffs { n ("
                + str(n)
                + " 1 1); delta 0.001; }\n"
            )
            call(["decomposePar"], "decomposePar")
        state = dict(input=fingerprint, solver=solver, ranks=n, cells=count)
    if state.get("status") == "solved":
        log = work / state["log"]
        shutil.copyfile(d / state["attempt"] / state["log"], log)
        state["attempt"] = work.name
    else:
        if not resume and limits:
            if not screen("0", None):
                raise ValueError("initial fields exceed checkpoint limits")
        elif not resume:
            checkpoints.index(case, n, required, save)
        state.update(status="running", attempt=work.name)
        save(stamp, state)
        previous_restart = None
        for i in range(job.get("retries", 0) + 1):
            if i:
                before = float(single(control.read_text(), "endTime"))
                if limits and previous_restart:
                    before = previous_restart
                t = checkpoints.index(
                    case,
                    n,
                    required,
                    save,
                    restore=True,
                    before=before,
                )
                previous_restart = float(t)
            if resume or i:
                edit(control, "startFrom", "startTime")
                edit(control, "startTime", t)
                event(stage="restart", checkpoint=t)
            label = solver + str(i)
            last_step = None
            if call(
                ["mpirun", "-np", str(n), solver, "-parallel"] if n > 1 else [solver],
                label,
                True,
            ):
                break
            if i >= job.get("retries", 0):
                raise RuntimeError("divergence: retry budget exhausted")
            if solver == "simpleFoam":
                path = case / "system/fvSolution"
                text = path.read_text()

                def relax(m):
                    return m[1] + str(float(m[2]) * 0.5) + ";"

                new, k = re.subn(r"(\b(?:p|U)\s+)(0?\.\d+);", relax, text)
                if not k:
                    raise ValueError("no simple relaxation controls")
                path.write_text(new)
                event(stage="retry", relaxation_factor=0.5)
            else:
                dt = float(single(control.read_text(), "deltaT")) * 0.5
                edit(control, "deltaT", dt)
                event(stage="retry", deltaT=dt)
        if n > 1:
            call(["reconstructPar", "-latestTime"], "reconstructPar")
        log = work / (label + ".log")
        if not limits:
            checkpoints.index(case, n, required, save)
        state["latest_written"] = snapshot(case, 1, required)
        checkpoints.verify(case, n, required, state["latest_written"])
        if float(state["latest_written"]) <= float(
            single(control.read_text(), "startTime")
        ):
            raise RuntimeError("no new written solution")
        if last_step is None or not math.isclose(
            float(state["latest_written"]), last_step, rel_tol=1e-6
        ):
            raise RuntimeError(
                "final step not written; choose a matching checkpoint interval"
            )
        state.update(
            status="solved",
            fields=checkpoint_hash(state["latest_written"]),
            log=log.name,
        )
        save(stamp, state)
    cmd = [
        sys.executable,
        root / "open-cae-orchestrator/scripts/run.py",
        work / "review",
        "--case",
        case,
        "--log",
        log,
        "--mesh",
        d / "mesh.log",
    ]
    if "stl" in job:
        cmd += ["--stl", job["stl"]]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode not in [0, 1] or not (work / "review/report.md").exists():
        raise RuntimeError(result.stderr)
    state.update(status="review" if result.returncode else "complete")
    state["log"] = log.name
    from finish import finish

    finish(case, work, job, state, root, call)
    event(stage=state["status"])
    save(stamp, state)
    return state


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--execute", action="store_true")
    p.add_argument(
        "--prefix",
        type=Path,
        help="trusted setup prefix for tension, plasticity, heat, airfoil",
    )
    p.add_argument("--resume", action="store_true")
    p.add_argument("--recover", action="store_true")
    a = p.parse_args()
    if a.recover:
        a.resume = True
    out = a.out.resolve()
    jobs = json.loads(a.batch.read_text())["jobs"]
    if (
        not isinstance(jobs, list)
        or not jobs
        or len({j["name"] for j in jobs}) != len(jobs)
    ):
        p.error("empty batch or duplicate name")
    for job in jobs:
        for k in ["case", "stl", "config", "mesh"]:
            if k in job:
                path = (a.batch.parent / job[k]).resolve()
                if k == "case" and (path == out or path in out.parents):
                    p.error("keep output outside source case")
                job[k] = str(path)
    if not a.resume and any("extend" in j for j in jobs):
        p.error("extend requires --resume")
    plan = {j["name"]: identify(j) for j in jobs}
    if not a.execute:
        print(json.dumps(plan))
        return
    if not a.resume:
        out.mkdir(parents=True)
    with (out / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        statuses = {}
        for job in jobs:
            name = job["name"]
            try:
                if "extend" in job and not (out / name / "state.json").exists():
                    raise ValueError("missing restart state")
                statuses[name] = (
                    adapters.run(job, out, a.prefix, a.resume, root, save)
                    if "analysis" in job
                    else execute(
                        job,
                        out,
                        plan[name],
                        a.resume and (out / name / "state.json").exists(),
                        a.recover,
                    )
                )
                save(out / "batch.json", statuses)
            except Exception as exc:
                save(out / "failure.json", dict(job=name, error=str(exc)))
                raise
        (out / "failure.json").unlink(missing_ok=True)
        if any(v["status"] == "review" for v in statuses.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
