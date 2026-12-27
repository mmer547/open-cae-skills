"""Generate and optionally solve OpenCourant benchmarks in SI units."""

import argparse
import csv
import json
import math
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import bar
import checkpoint
import coupon
import impact
from inspect_out import inspect, reached

ROD = {"length": 1.0, "side": 0.01, "cells": 100}
IMPACT = {**ROD, "young": 1e9, "density": 1000.0}
TENSION = {
    "side": 0.01,
    "young": 2e11,
    "density": 7800.0,
    "poisson": 0.3,
    "yield_stress": 250e6,
    "hardening": 1e9,
    "strain": 0.02,
}
DEFAULTS = {
    "bar": {**ROD, "young": 2e11, "density": 8000.0, "speed": 1.0},
    "contact": {**IMPACT, "speed": 1.0},
    "drop": {**IMPACT, "height": 0.01, "gravity": 9.80665},
    "plastic": TENSION,
    "failure": {**TENSION, "failure_strain": 0.01},
}


def prepare(case, options, ranks):
    inputs = DEFAULTS[case].copy()
    for key, value in options.items():
        if key not in inputs:
            raise ValueError(f"--{key.replace('_', '-')} does not apply to {case}")
        if not math.isfinite(value) or value < 0 or (value == 0 and key != "hardening"):
            raise ValueError(f"invalid {key}")
        inputs[key] = value
    if ranks < 1 or ranks > inputs.get("cells", 1):
        raise ValueError("use one rank for tension or 1 to cells ranks for a rod")
    if case == "bar":
        ref = bar.reference(**inputs)
        starter, engine = bar.decks(**inputs, arrival=ref["arrival_s"])
    else:
        model = impact if case in ("contact", "drop") else coupon
        ref, starter, engine = model.prepare(case, inputs)
    if not all(math.isfinite(x) and x != 0 for x in ref.values()):
        raise ValueError("reference outside numeric range")
    return inputs, ref, starter, engine


def installation(root, ranks=1):
    if not root:
        raise ValueError("provide --root or OPENCOURANT_PATH for --execute")
    root = Path(root).resolve()
    if os.name == "nt":
        arch, suffix = "win64", "win64.exe"
    elif sys.platform == "linux":
        arch = "linuxa64" if platform.machine() == "aarch64" else "linux64"
        suffix = arch + "_gf"
    else:
        raise ValueError("use the Windows or Linux OpenCourant package")
    tools = {
        name: root / "exec" / f"{name}_{suffix}"
        for name in ("starter", "engine", "th_to_csv")
    }
    if ranks > 1:
        if os.name == "nt":
            tools["mpi"] = root / "extlib/intelOneAPI_runtime/win64/mpiexec.exe"
            tools["engine"] = root / "exec/engine_win64_impi.exe"
        else:
            launcher = shutil.which("mpiexec") or "/opt/openmpi/bin/mpiexec"
            tools["mpi"] = Path(launcher).absolute()
            tools["engine"] = root / "exec" / f"engine_{suffix}_ompi"
    for path in tools.values():
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"missing or non-executable program: {path}")
    cfg = root / "hm_cfg_files"
    if not cfg.is_dir():
        raise ValueError(f"missing input configuration: {cfg}")
    h3d = root / "extlib/h3d/lib" / arch
    libs = [root / "extlib/hm_reader" / arch, h3d]
    env = dict(
        os.environ,
        OPENCOURANT_PATH=str(root),
        RAD_CFG_PATH=str(cfg),
        RAD_H3D_PATH=str(h3d),
        OMP_NUM_THREADS="1",
        OMP_STACKSIZE="400m",
    )
    key = "LD_LIBRARY_PATH"
    if os.name == "nt":
        key = "PATH"
        libs.append(root / "extlib/intelOneAPI_runtime/win64")
        env["KMP_STACKSIZE"] = "400m"
    if env.get(key):
        libs.append(env[key])
    env[key] = os.pathsep.join(map(str, libs))
    return tools, env


def launcher(out, result, tools, env):
    ranks = result.get("ranks", 1)

    def invoke(stage, *args):
        result["stage"] = stage
        command = [tools[stage], *args]
        if stage == "engine" and ranks > 1:
            local = (
                ["-localonly"] if os.name == "nt" else ["--host", f"localhost:{ranks}"]
            )
            command = [tools["mpi"], *local, "-np", str(ranks), *command]
        with (out / f"{stage}.log").open("xb") as log:
            subprocess.run(
                command,
                cwd=out,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=120,
            )

    return invoke


def start(out, result, invoke):
    case = result.get("case", "bar")
    ranks = result.get("ranks", 1)
    invoke("starter", "-i", f"{case}_0000.rad", "-np", str(ranks))
    result["starter"] = inspect(out / f"{case}_0000.out", "starter")
    if result["starter"]["issues"]:
        raise ValueError("check Starter listing")
    for rank in range(1, ranks + 1):
        if not (out / f"{case}_0000_{rank:04d}.rst").stat().st_size:
            raise ValueError(f"empty restart for domain {rank}")


def advance(out, result, invoke, index, end):
    case = result.get("case", "bar")
    ranks = result.get("ranks", 1)
    invoke("engine", "-i", f"{case}_{index:04d}.rad")
    engine = result["engine"] = inspect(out / f"{case}_{index:04d}.out", "engine")
    if engine["issues"]:
        raise ValueError("check Engine listing")
    # HMPP includes all OpenMP threads across the MPI domains.
    threads = result.get("threads", 1)
    if (ranks > 1 or "ranks" in result) and (
        engine.get("domains") != ranks
        or engine.get("processes") != ranks * threads
        or ("threads" in result and engine.get("threads") != threads)
    ):
        raise ValueError(
            "Engine domain/process counts do not confirm requested MPI ranks and threads"
        )
    if "reference" in result and case != "failure" and engine.get("deleted_solids"):
        raise ValueError("unexpected element deletion")
    if engine["cycles"] != engine["last_cycle"] + 1 or not reached(engine, end):
        raise ValueError("Engine did not reach the requested end time")
    th = f"{case}T{index:02d}"
    if not (out / th).stat().st_size:
        raise ValueError("empty time history")
    invoke("th_to_csv", th)
    path = out / (th + ".csv")
    if not path.stat().st_size:
        raise ValueError("empty CSV history")
    return path


def evaluate(path, result):
    result["stage"] = "comparison"
    case = result.get("case", "bar")
    ref = result["reference"]
    engine = result["engine"]
    inputs = result["inputs_si"]
    if case == "bar":
        observed, errors = bar.measure(path, ref, inputs["cells"], engine["last_step"])
    else:
        model = impact if case in ("contact", "drop") else coupon
        observed, errors = model.measure(path, ref, inputs, engine)
    if not all(math.isfinite(x) for x in errors.values()):
        raise ValueError("non-finite comparison")
    result.update(observed=observed, relative_errors=errors)
    result["exceeded"] = [k for k, v in errors.items() if v > result["tolerance"]]
    result["status"] = "review" if result["exceeded"] else "within_limits"


def solve(out, result, tools, env):
    invoke = launcher(out, result, tools, env)
    start(out, result, invoke)
    end = result["reference"]["end_s"]
    path = advance(out, result, invoke, 1, result.get("stop_s", end))
    if "stop_s" in result:
        result["stage"] = "checkpoint"
        checkpoint.save(out, result, tools)
    else:
        evaluate(path, result)


def publish(out, result):
    with (out / "result.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(result, allow_nan=False))
    return int(result["status"] in ("review", "failed"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("out", type=Path, nargs="?", help="new output directory")
    parser.add_argument(
        "--plan", action="store_true", help="validate parameters without creating files"
    )
    parser.add_argument("--case", choices=DEFAULTS, default="bar")
    parser.add_argument(
        "--checkpoint",
        action="store_true",
        help="stop at half the target time for resume.py",
    )
    parser.add_argument(
        "--ranks", type=int, default=1, help="local MPI ranks for rods (1 = SMP)"
    )
    params = {
        "length": "rod length [m]",
        "side": "square or cube side [m]",
        "young": "Young's modulus [Pa]",
        "density": "density [kg/m^3]",
        "speed": "bar/contact approach speed [m/s]",
        "cells": "axial brick count",
        "height": "drop height [m]",
        "gravity": "drop acceleration [m/s^2]",
        "yield_stress": "initial yield stress [Pa]",
        "hardening": "isotropic hardening [Pa]",
        "strain": "imposed engineering strain",
        "failure_strain": "failure plastic strain",
    }
    for key, help_text in params.items():
        parser.add_argument(
            "--" + key.replace("_", "-"),
            type=int if key == "cells" else float,
            help=help_text,
            default=argparse.SUPPRESS,
        )
    parser.add_argument(
        "--tolerance", type=float, default=0.02, help="relative limit (default 0.02)"
    )
    parser.add_argument(
        "--execute", action="store_true", help="run Starter, Engine and th_to_csv"
    )
    parser.add_argument(
        "--root",
        default=os.environ.get("OPENCOURANT_PATH"),
        help="trusted package directory containing exec/ and hm_cfg_files/",
    )
    args = parser.parse_args()
    options = {key: value for key, value in vars(args).items() if key in params}
    try:
        if not math.isfinite(args.tolerance) or args.tolerance < 0:
            raise ValueError("tolerance must be finite and non-negative")
        inputs, ref, starter, engine = prepare(args.case, options, args.ranks)
        if args.plan:
            if args.execute:
                raise ValueError("choose --plan or --execute")
            print(
                json.dumps(
                    {
                        "status": "planned",
                        "case": args.case,
                        "inputs_si": inputs,
                        "reference": ref,
                        "ranks": args.ranks,
                        "stop_s": ref["end_s"] / (2 if args.checkpoint else 1),
                    },
                    allow_nan=False,
                )
            )
            return 0
        if not args.out:
            raise ValueError("missing output directory")
        if args.checkpoint:
            engine = checkpoint.half(engine, ref["end_s"])
        if args.execute:
            tools, env = installation(args.root, args.ranks)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / f"{args.case}_0000.rad").write_text(starter, encoding="ascii")
        (args.out / f"{args.case}_0001.rad").write_text(engine, encoding="ascii")
    except (OSError, ValueError, ArithmeticError) as error:
        parser.error(str(error))
    result = {
        "status": "generated",
        "case": args.case,
        "ranks": args.ranks,
        "inputs_si": inputs,
        "reference": ref,
        "tolerance": args.tolerance,
    }
    if args.checkpoint:
        result["stop_s"] = ref["end_s"] / 2
    if args.execute:
        try:
            solve(args.out, result, tools, env)
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as error:
            result.update(status="failed", error=str(error))
    try:
        return publish(args.out, result)
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
