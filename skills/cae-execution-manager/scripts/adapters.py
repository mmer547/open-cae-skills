"""Run supported non-OpenFOAM templates in isolated child environments."""

import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from checkpoints import manifest

templates = {
    "tension": ("ccx", "calculix-assistant", "length width height force young poisson"),
    "plasticity": (
        "ccx",
        "calculix-assistant",
        "length width height force young poisson yield_stress hardening",
    ),
    "ccx_contact": (
        "ccx",
        "calculix-assistant",
        "width height young gap stroke penalty",
    ),
    "ccx_transient": (
        "ccx",
        "calculix-assistant",
        "length width young density velocity elements samples",
    ),
    "heat": ("elmer", "elmer-fem-assistant", "length height hot cold k"),
    "airfoil": ("su2", "su2-assistant", "mesh config"),
    "opencourant": ("opencourant", "opencourant-assistant", ""),
}


def template(job):
    profile, skill, fields = templates[job["analysis"]]
    if job["analysis"] in ("tension", "plasticity") and "elements" in job:
        fields += " elements"
    return profile, skill, fields


def courant_args(job):
    if (
        set(job)
        - {"analysis", "name", "model", "parameters", "ranks", "tolerance", "halfway"}
        or type(job.get("halfway", False)) is not bool
        or not isinstance(job.get("model"), str)
        or not isinstance(job.get("parameters", {}), dict)
    ):
        raise ValueError("expected an OpenCourant model and numeric parameters")
    args = ["--case", job["model"]]
    for key, value in job.get("parameters", {}).items():
        if (
            not key.replace("_", "").isalpha()
            or key
            in {"case", "ranks", "root", "tolerance", "execute", "checkpoint", "plan"}
            or type(value) not in (int, float)
        ):
            raise ValueError("invalid OpenCourant parameter")
        args.extend(["--" + key.replace("_", "-"), str(value)])
    for key in ("ranks", "tolerance"):
        if key in job:
            if type(job[key]) not in (int, float):
                raise ValueError(key)
            args.extend(["--" + key, str(job[key])])
    return args


def plan(job):
    profile, skill, fields = template(job)
    if profile == "opencourant":
        script = Path(__file__).resolve().parents[2] / skill / "scripts/run.py"
        check = subprocess.run(
            [sys.executable, "-B", script, "--plan", *courant_args(job)],
            check=False,
            capture_output=True,
            text=True,
        )
        if (
            check.returncode
            or not check.stdout.startswith("{")
            or json.loads(check.stdout)["status"] != "planned"
        ):
            raise ValueError(check.stderr.strip() or "invalid OpenCourant options")
        return profile
    if set(job) != {"analysis", "name", *fields.split()}:
        raise ValueError("expected " + fields)
    for k in fields.split():
        if profile == "su2":
            if not Path(job[k]).is_file():
                raise ValueError("missing " + k)
        elif (
            type(job[k]) not in (int, float)
            or not math.isfinite(job[k])
            or (not -1 < job[k] < 0.5 if k == "poisson" else job[k] <= 0)
        ):
            raise ValueError(k)
    if profile == "elmer" and job["hot"] <= job["cold"]:
        raise ValueError("temperature order")
    if "elements" in job:
        minimum = 2 if job["analysis"] == "ccx_transient" else 1
        if type(job["elements"]) is not int or not minimum <= job["elements"] <= 100:
            raise ValueError("invalid axial element count")
    if job["analysis"] == "ccx_transient":
        if type(job["samples"]) is not int or not 20 <= job["samples"] <= 400:
            raise ValueError("expected 20 to 400 time increments")
    if job["analysis"] == "ccx_contact" and job["gap"] >= job["stroke"]:
        raise ValueError("stroke must close the initial gap")
    if job["analysis"] == "plasticity":
        stress = job["force"] / job["width"] / job["height"]
        plastic = (stress - job["yield_stress"]) / job["hardening"]
        if plastic <= 0 or stress / job["young"] + plastic > 0.01:
            raise ValueError("expected yielding and at most 1% axial strain")
    return profile


def courant_restart(job, scripts, work, state, commit):
    """Publish a reusable first segment before starting the second Engine."""
    if "checkpoint" not in state:
        folder = work / "half"
        with (work / "half.log").open("x") as log:
            subprocess.run(
                [
                    sys.executable,
                    scripts / "run.py",
                    folder,
                    *courant_args(job),
                    "--checkpoint",
                    "--execute",
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        raw = (folder / "result.json").read_bytes()
        if json.loads(raw)["status"] != "checkpointed":
            raise ValueError("missing halfway checkpoint")
        state["checkpoint"] = work.name
        state["checkpoint_hash"] = hashlib.sha256(raw).hexdigest()
    else:
        folder = work.parent / state["checkpoint"] / "half"
    state["status"] = "checkpointed"
    commit()
    return [sys.executable, scripts / "resume.py", folder, work / "case"]


def run(job, out, prefix, resume, root, save):
    profile, skill, fields = template(job)
    d = out / job["name"]
    stamp = d / "state.json"
    h = hashlib.sha256(json.dumps(job, sort_keys=True).encode())
    cmd = []
    if prefix and profile != "opencourant":
        script = prefix.resolve() / (profile + ".sh")
        h.update(script.read_bytes())
        cmd = [
            "bash",
            "-ec",
            'source "$1" && shift && exec "$@"',
            "environment",
            str(script),
        ]
    if profile == "su2":
        for key in ["config", "mesh"]:
            h.update(hashlib.sha256(Path(job[key]).read_bytes()).digest())
    previous = None
    if resume and stamp.is_file():
        prev = json.loads(stamp.read_text())
        previous = d / prev["attempt"] / "case"
        if prev["input"] != h.hexdigest():
            raise ValueError("changed analysis")
        if profile == "opencourant" and "checkpoint" in prev:
            path = d / prev["checkpoint"] / "half/result.json"
            if hashlib.sha256(path.read_bytes()).hexdigest() != prev["checkpoint_hash"]:
                raise ValueError("changed checkpoint record")
        if prev["status"] == "solved" and (
            manifest(previous, []) != prev["files"]
            or hashlib.sha256((previous.parent / "solver.log").read_bytes()).hexdigest()
            != prev["loghash"]
        ):
            raise ValueError("modified solver output")
        if prev["status"] in ["complete", "review"]:
            if profile == "opencourant" and (
                manifest(previous, ["result.json"]) != prev["files"]
                or hashlib.sha256(
                    (previous.parent / "solver.log").read_bytes()
                ).hexdigest()
                != prev["loghash"]
                or manifest_reports(previous.parent) != prev["reports"]
            ):
                raise ValueError("modified OpenCourant result or report")
            return prev
    else:
        d.mkdir()
    work = Path(tempfile.mkdtemp(prefix="attempt-", dir=d))
    state = {
        "input": h.hexdigest(),
        "attempt": work.name,
        "solver": profile,
        "status": "running",
    }
    if previous and profile == "opencourant" and "checkpoint" in prev:
        state.update(
            checkpoint=prev["checkpoint"], checkpoint_hash=prev["checkpoint_hash"]
        )
    save(stamp, state)

    def record():
        with (out / "events.jsonl").open("a") as stream:
            print(
                json.dumps(
                    {
                        "job": job["name"],
                        "stage": state["status"],
                        "log": str(work / "solver.log"),
                    }
                ),
                file=stream,
            )

    record()
    scripts = root / skill / "scripts"
    cmd.append(sys.executable)
    if (
        profile == "opencourant"
        and job.get("halfway")
        and not (previous and prev["status"] == "solved")
    ):

        def commit():
            save(stamp, state)
            record()

        cmd = courant_restart(job, scripts, work, state, commit)
    elif profile == "su2":
        cmd.extend(
            [scripts / "verify_step.py", job["config"], job["mesh"], work / "case"]
        )
    else:
        if job["analysis"] in ("ccx_contact", "ccx_transient"):
            cmd.extend([scripts / "response.py", job["analysis"][4:], work / "case"])
        else:
            cmd.extend([scripts / "run.py", work / "case"])
        if profile == "opencourant":
            cmd.extend(courant_args(job))
        for key in fields.split():
            cmd.extend(["--" + key.replace("_", "-"), str(job[key])])
    if profile == "su2" and previous and (previous / "inputs").exists():
        cmd.extend(["--previous", previous])
    if previous and prev.get("status") == "solved":
        shutil.copytree(previous, work / "case")
        shutil.copyfile(previous.parent / "solver.log", work / "solver.log")
    else:
        with (work / "solver.log").open("x") as log:
            proc = subprocess.run(
                cmd + ["--execute"], check=False, stdout=log, stderr=subprocess.STDOUT
            )
        if proc.returncode:
            path = work / "case/result.json"
            if not (
                profile in ("ccx", "opencourant")
                and proc.returncode == 1
                and path.is_file()
                and json.loads(path.read_text()).get("status") == "review"
            ):
                proc.check_returncode()
    state.update(
        status="solved",
        files=manifest(work / "case", []),
        loghash=hashlib.sha256((work / "solver.log").read_bytes()).hexdigest(),
    )
    save(stamp, state)
    data = json.loads((work / "solver.log").read_text().strip().splitlines()[-1])
    status = "complete"
    if profile == "opencourant":
        if data["status"] not in ("within_limits", "review"):
            raise ValueError("unverified OpenCourant output")
        status = "review" if data["status"] == "review" else "complete"
    if profile == "elmer":
        import vtk

        reader = vtk.vtkXMLUnstructuredGridReader()
        reader.SetFileName(str(next((work / "case/mesh").glob("temperature*.vtu"))))
        reader.Update()
        output = reader.GetOutput()
        i = output.FindPoint(job["length"] / 2, job["height"] / 2, 0)
        if (
            i < 0
            or math.dist(output.GetPoint(i), (job["length"] / 2, job["height"] / 2, 0))
            > 1e-6
        ):
            raise ValueError("centre missing")
        data["computed_mid_K"] = (
            output.GetPointData().GetArray("temperature").GetTuple1(i)
        )
        if abs(data["computed_mid_K"] - data["reference_mid_K"]) > 1e-5:
            status = "review"
    if job["analysis"] in ("ccx_contact", "ccx_transient"):
        if data["status"] != "within_limits":
            status = "review"
    elif profile == "ccx" and (
        data.get("status", "within_limits") != "within_limits"
        or len(data["u_mm"]) != 4
        or not all(
            math.isclose(x, data["reference_u_mm"], rel_tol=1e-5) for x in data["u_mm"]
        )
    ):
        status = "review"
    if profile == "su2" and not data["improved"]:
        status = "review"
    save(work / "metrics.json", data)
    save(work / "input.json", job)
    subprocess.run(
        [
            sys.executable,
            root / "cae-report-generator/scripts/run.py",
            work / "summary.md",
            work / "metrics.json",
            work / "input.json",
            "--bundle",
            "--title",
            job["name"],
        ],
        check=True,
    )
    state.update(status=status)
    if profile == "opencourant":
        state["reports"] = manifest_reports(work)
    save(stamp, state)
    record()
    return state


def manifest_reports(work):
    return {
        name: hashlib.sha256((work / name).read_bytes()).hexdigest()
        for name in ("metrics.json", "input.json", "summary.md", "summary.html")
    }
