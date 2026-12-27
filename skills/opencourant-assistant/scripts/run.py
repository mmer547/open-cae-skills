"""Generate the OpenCourant elastic wave benchmark and optionally solve it."""

import argparse
import csv
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path

from bar import decks, measure, reference
from inspect_out import inspect, reached


def installation(root):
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


def solve(out, result, tools, env):
    def invoke(stage, *args):
        result["stage"] = stage
        with (out / f"{stage}.log").open("xb") as log:
            subprocess.run(
                [tools[stage], *args],
                cwd=out,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=120,
            )

    invoke("starter", "-i", "bar_0000.rad", "-np", "1")
    result["starter"] = inspect(out / "bar_0000.out", "starter")
    if result["starter"]["issues"] or not (out / "bar_0000_0001.rst").stat().st_size:
        raise ValueError("check Starter listing and restart file")
    invoke("engine", "-i", "bar_0001.rad")
    engine = result["engine"] = inspect(out / "bar_0001.out", "engine")
    ref = result["reference"]
    if engine["issues"]:
        raise ValueError("check Engine listing")
    if engine["cycles"] != engine["last_cycle"] + 1 or not reached(
        engine, ref["end_s"]
    ):
        raise ValueError("Engine did not reach the requested end time")
    if not (out / "barT01").stat().st_size:
        raise ValueError("empty time history")
    invoke("th_to_csv", "barT01")
    result["stage"] = "comparison"
    observed, errors = measure(
        out / "barT01.csv", ref, result["inputs_si"]["cells"], engine["last_step"]
    )
    result.update(observed=observed, relative_errors=errors)
    result["exceeded"] = [k for k, v in errors.items() if v > result["tolerance"]]
    result["status"] = "review" if result["exceeded"] else "within_limits"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("out", type=Path, help="new output directory")
    parser.add_argument("--length", type=float, default=1.0, help="bar length [m]")
    parser.add_argument("--side", type=float, default=0.01, help="square side [m]")
    parser.add_argument(
        "--young", type=float, default=2e11, help="Young's modulus [Pa]"
    )
    parser.add_argument("--density", type=float, default=8000, help="density [kg/m^3]")
    parser.add_argument(
        "--speed", type=float, default=1, help="initial speed toward x=0 [m/s]"
    )
    parser.add_argument("--cells", type=int, default=100, help="axial bricks (20-2000)")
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
    inputs = {
        k: vars(args)[k]
        for k in ("length", "side", "young", "density", "speed", "cells")
    }
    try:
        if not math.isfinite(args.tolerance) or args.tolerance < 0:
            raise ValueError("tolerance must be finite and non-negative")
        ref = reference(**inputs)
        starter, engine = decks(**inputs, arrival=ref["arrival_s"])
        if args.execute:
            tools, env = installation(args.root)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "bar_0000.rad").write_text(starter, encoding="ascii")
        (args.out / "bar_0001.rad").write_text(engine, encoding="ascii")
    except (OSError, ValueError, ArithmeticError) as error:
        parser.error(str(error))
    result = {
        "status": "generated",
        "inputs_si": inputs,
        "reference": ref,
        "tolerance": args.tolerance,
    }
    if args.execute:
        try:
            solve(args.out, result, tools, env)
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as error:
            result.update(status="failed", error=str(error))
    try:
        with (args.out / "result.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, allow_nan=False)
            stream.write("\n")
    except OSError as error:
        parser.error(str(error))
    print(json.dumps(result, allow_nan=False))
    return int(result["status"] in ("review", "failed"))


if __name__ == "__main__":
    raise SystemExit(main())
